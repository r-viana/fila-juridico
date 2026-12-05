import logging

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.main import app
from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos import acoes as servico_acoes
from app.servicos.armazenamento import obter_armazenamento
from app.servicos.validacao_arquivo import LIMITE_BYTES_CORPO_PEDIDO
from app.servicos.validacao_pedido import ArquivoRecebido
from conftest import (
    CABECALHO_APP,
    PDF_MINIMO,
    ArmazenamentoFalso,
    entrar,
)

TEXTO = "Segue a minuta atualizada."
PDF = ("resposta.pdf", PDF_MINIMO, "application/pdf")


@pytest.fixture
def cenario(criar_usuario, inserir_pedido, relogio_fixo):
    dono = criar_usuario("solicitante")
    juridico = criar_usuario("juridico")
    pedido_id = inserir_pedido(dono, status="aguardando_solicitante", responsavel=juridico)
    return dono, juridico, pedido_id


@pytest.fixture
def logado(cliente_com_banco, cenario, armazenamento_falso):
    dono, _, pedido_id = cenario
    assert entrar(cliente_com_banco, dono.email).status_code == 200
    return cliente_com_banco, pedido_id


def responder(cliente, pedido_id, texto=TEXTO, arquivo=None):
    partes = {"resposta": (None, texto)}
    if arquivo is not None:
        partes["arquivo"] = arquivo
    return cliente.post(
        f"/api/pedidos/{pedido_id}/complemento", files=partes, headers=CABECALHO_APP
    )


def estado_do_pedido(fabrica, pedido_id):
    with fabrica() as sessao:
        return (
            sessao.get(Pedido, pedido_id).status,
            sessao.scalar(select(func.count()).select_from(Evento)),
            sessao.scalar(select(func.count()).select_from(Anexo)),
        )


def test_resposta_sem_arquivo(logado, fabrica_teste, armazenamento_falso, sessao_banco):
    cliente, pedido_id = logado

    resposta = responder(cliente, pedido_id)

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "em_analise"
    assert resposta.json()["acao_necessaria"] is None
    assert resposta.json()["data_limite"] == "2026-12-14"
    ultimo = resposta.json()["eventos"][-1]
    assert ultimo["tipo"] == "complemento_respondido"
    assert ultimo["status_novo"] == "em_analise"
    assert ultimo["mensagem"] == TEXTO
    assert estado_do_pedido(fabrica_teste, pedido_id) == ("em_analise", 2, 0)
    assert armazenamento_falso.enviados == []


def test_resposta_com_arquivo(cenario, logado, armazenamento_falso, sessao_banco):
    dono, juridico, pedido_id = cenario
    cliente, _ = logado

    resposta = responder(cliente, pedido_id, arquivo=PDF)

    assert resposta.status_code == 200
    evento = sessao_banco.scalars(select(Evento).order_by(Evento.id.desc())).first()
    anexo = sessao_banco.scalars(select(Anexo)).one()
    assert anexo.evento_id == evento.id
    assert anexo.campo is None
    assert anexo.pedido_id == pedido_id
    assert anexo.enviado_por_id == dono.id
    assert anexo.criado_em == evento.criado_em
    assert armazenamento_falso.enviados == [anexo.caminho]
    assert armazenamento_falso.removidos == []
    publico = resposta.json()["anexos"][0]
    assert publico["campo_rotulo"] == "Complemento"
    assert "caminho" not in resposta.text
    assert anexo.caminho not in resposta.text

    cliente.cookies.clear()
    entrar(cliente, juridico.email)
    baixado = cliente.get(f"/api/anexos/{anexo.id}")
    assert baixado.status_code == 200
    assert baixado.content == PDF_MINIMO


@pytest.mark.parametrize(
    "texto",
    ["", "    \r\n    \t    ", "texto com \x00 caractere nulo", "curto", "1234\r\n5678"],
    ids=["vazio", "so-espacos", "nulo", "curto", "curto-com-crlf"],
)
def test_texto_invalido_da_422_sem_upload(logado, fabrica_teste, armazenamento_falso, texto):
    cliente, pedido_id = logado

    resposta = responder(cliente, pedido_id, texto=texto, arquivo=PDF)

    assert resposta.status_code == 422
    detalhe = resposta.json()["detail"]
    assert detalhe["mensagem"] == "Confira os campos destacados."
    assert list(detalhe["erros"]) == ["mensagem"]
    assert armazenamento_falso.enviados == []
    assert estado_do_pedido(fabrica_teste, pedido_id) == ("aguardando_solicitante", 1, 0)


def test_sem_a_parte_resposta_da_422_no_mesmo_formato(logado):
    cliente, pedido_id = logado

    resposta = cliente.post(
        f"/api/pedidos/{pedido_id}/complemento", files={"arquivo": PDF}, headers=CABECALHO_APP
    )

    assert resposta.status_code == 422
    assert "mensagem" in resposta.json()["detail"]["erros"]


@pytest.mark.parametrize("excesso", [0, 1])
def test_limite_medido_depois_de_normalizar(logado, sessao_banco, excesso):
    cliente, pedido_id = logado
    normalizado = "ab\n" + "c" * (4000 - 3 + excesso)

    resposta = responder(cliente, pedido_id, texto=normalizado.replace("\n", "\r\n"))

    if excesso:
        assert resposta.status_code == 422
    else:
        assert resposta.status_code == 200
        assert resposta.json()["eventos"][-1]["mensagem"] == normalizado


def test_arquivo_invalido_e_texto_invalido_juntos(logado, armazenamento_falso):
    cliente, pedido_id = logado

    resposta = responder(
        cliente, pedido_id, texto="", arquivo=("x.exe", b"MZ0000", "application/octet-stream")
    )

    assert resposta.status_code == 422
    assert set(resposta.json()["detail"]["erros"]) == {"mensagem", "arquivo"}
    assert armazenamento_falso.enviados == []


@pytest.mark.parametrize("status", ["recebida", "em_analise", "concluida", "cancelada"])
def test_situacao_errada_da_409_sem_upload(
    cliente_com_banco, cenario, inserir_pedido, armazenamento_falso, status
):
    dono, _, _ = cenario
    pedido_id = inserir_pedido(dono, status=status)
    entrar(cliente_com_banco, dono.email)

    resposta = responder(cliente_com_banco, pedido_id, arquivo=PDF)

    assert resposta.status_code == 409
    assert armazenamento_falso.enviados == []


def test_pedido_de_outro_da_404_sem_upload(
    cliente_com_banco, cenario, criar_usuario, armazenamento_falso
):
    _, _, pedido_id = cenario
    entrar(cliente_com_banco, criar_usuario("solicitante").email)

    resposta = responder(cliente_com_banco, pedido_id, arquivo=PDF)

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Pedido não encontrado."}
    assert armazenamento_falso.enviados == []


def test_upload_falhando_da_503_sem_mudar_a_situacao(logado, fabrica_teste, armazenamento_falso):
    cliente, pedido_id = logado
    armazenamento_falso.falhar_enviar = True

    resposta = responder(cliente, pedido_id, arquivo=PDF)

    assert resposta.status_code == 503
    assert resposta.json()["detail"] == (
        "Não foi possível enviar o anexo agora. Tente novamente em instantes."
    )
    assert estado_do_pedido(fabrica_teste, pedido_id) == ("aguardando_solicitante", 1, 0)


def test_cota_atingida_da_503(logado, fabrica_teste, armazenamento_falso, monkeypatch):
    cliente, pedido_id = logado
    monkeypatch.setattr("app.servicos.validacao_arquivo.COTA_TOTAL_BYTES", len(PDF_MINIMO) - 1)

    resposta = responder(cliente, pedido_id, arquivo=PDF)

    assert resposta.status_code == 503
    assert resposta.json()["detail"] == "Limite de armazenamento da demonstração atingido."
    assert armazenamento_falso.enviados == []
    assert estado_do_pedido(fabrica_teste, pedido_id) == ("aguardando_solicitante", 1, 0)


def test_corpo_acima_do_limite_da_413(logado, armazenamento_falso):
    cliente, pedido_id = logado
    grande = PDF_MINIMO + b"0" * (LIMITE_BYTES_CORPO_PEDIDO + 1 - len(PDF_MINIMO))

    resposta = responder(cliente, pedido_id, arquivo=("grande.pdf", grande, "application/pdf"))

    assert resposta.status_code == 413
    assert armazenamento_falso.enviados == []


def test_duas_partes_arquivo_da_400(logado, armazenamento_falso):
    cliente, pedido_id = logado

    resposta = cliente.post(
        f"/api/pedidos/{pedido_id}/complemento",
        files=[("resposta", (None, TEXTO)), ("arquivo", PDF), ("arquivo", PDF)],
        headers=CABECALHO_APP,
    )

    assert resposta.status_code == 400
    assert armazenamento_falso.enviados == []


@pytest.mark.parametrize("novo_status", ["cancelada", "em_analise"])
def test_situacao_muda_durante_o_upload(logado, fabrica_teste, novo_status):
    cliente, pedido_id = logado

    class ArmazenamentoComConcorrencia(ArmazenamentoFalso):
        def enviar(self, caminho, conteudo, tipo_mime):
            super().enviar(caminho, conteudo, tipo_mime)
            # Outra pessoa age no pedido enquanto o arquivo sobe.
            with fabrica_teste() as outra_sessao:
                outra_sessao.get(Pedido, pedido_id).status = novo_status
                outra_sessao.commit()

    falso = ArmazenamentoComConcorrencia()
    app.dependency_overrides[obter_armazenamento] = lambda: falso

    resposta = responder(cliente, pedido_id, arquivo=PDF)

    assert resposta.status_code == 409
    assert len(falso.enviados) == 1
    assert falso.removidos == falso.enviados
    assert estado_do_pedido(fabrica_teste, pedido_id) == (novo_status, 1, 0)


# ------------------------------------------------------------------ compensação


class FalhaDeBanco(SQLAlchemyError):
    pass


@pytest.fixture
def cenario_servico(cenario, sessao_banco):
    dono, _, pedido_id = cenario
    solicitante = sessao_banco.get(Usuario, dono.id)
    falso = ArmazenamentoFalso()

    def executar():
        return servico_acoes.responder_complemento(
            sessao_banco,
            solicitante,
            pedido_id,
            TEXTO,
            ArquivoRecebido("resposta.pdf", PDF_MINIMO),
            falso,
        )

    return executar, falso, pedido_id


def test_flush_falhando_remove_o_objeto(
    cenario_servico, sessao_banco, fabrica_teste, monkeypatch
):
    executar, falso, pedido_id = cenario_servico
    flush_original = sessao_banco.flush

    def flush(*args, **kwargs):
        if sessao_banco.new:
            raise FalhaDeBanco("flush falhou")
        return flush_original(*args, **kwargs)

    monkeypatch.setattr(sessao_banco, "flush", flush)

    with pytest.raises(FalhaDeBanco):
        executar()

    assert len(falso.enviados) == 1
    assert falso.removidos == falso.enviados
    assert estado_do_pedido(fabrica_teste, pedido_id) == ("aguardando_solicitante", 1, 0)


def test_releitura_falhando_remove_o_objeto(cenario_servico, sessao_banco, monkeypatch):
    executar, falso, _ = cenario_servico
    consulta_original = sessao_banco.scalar

    def consultar(consulta, *args, **kwargs):
        if falso.enviados:
            raise FalhaDeBanco("releitura falhou")
        return consulta_original(consulta, *args, **kwargs)

    monkeypatch.setattr(sessao_banco, "scalar", consultar)

    with pytest.raises(FalhaDeBanco):
        executar()

    assert len(falso.enviados) == 1
    assert falso.removidos == falso.enviados


def test_commit_falhando_nao_remove_e_registra_possivel_orfao(
    cenario_servico, sessao_banco, monkeypatch, caplog
):
    executar, falso, _ = cenario_servico

    def commit():
        raise FalhaDeBanco("commit falhou")

    monkeypatch.setattr(sessao_banco, "commit", commit)
    caplog.set_level(logging.WARNING)

    with pytest.raises(FalhaDeBanco):
        executar()

    assert len(falso.enviados) == 1
    assert falso.removidos == []
    assert "Possível objeto órfão" in caplog.text
    assert falso.enviados[0] in caplog.text
