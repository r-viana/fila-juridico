import json
import logging
import re
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.esquemas.pedidos import DadosNovoPedido
from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos.pedidos import criar_pedido
from app.servicos.validacao_arquivo import LIMITE_BYTES_CORPO_PEDIDO
from app.servicos.validacao_pedido import ArquivoRecebido
from app.tipos_demanda import TIPOS_DEMANDA
from conftest import (
    AGORA_FIXO,
    HOJE_FIXO,
    PDF_MINIMO,
    URL_BANCO_FALSA,
    ArmazenamentoFalso,
    entrar,
    enviar_pedido,
    montar_pedido_valido,
)

PADRAO_CAMINHO = re.compile(r"pedidos/[0-9a-f]{32}\.pdf")


def entrar_como(cliente, criar_usuario, perfil):
    usuario = criar_usuario(perfil)
    assert entrar(cliente, usuario.email).status_code == 200
    return usuario


def contar(sessao, modelo):
    return sessao.scalar(select(func.count()).select_from(modelo))


# ------------------------------------------------------------------ tipos-demanda


def test_tipos_demanda_para_solicitante(cliente_com_banco, criar_usuario, relogio_fixo):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = cliente_com_banco.get("/api/tipos-demanda")

    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["hoje"] == "2026-12-04"
    assert dados["data_limite_maxima"] == (HOJE_FIXO + timedelta(days=730)).isoformat()
    tipos = {tipo["codigo"]: tipo for tipo in dados["tipos"]}
    assert tipos["contrato_fornecedor"]["data_limite_padrao"] == "2026-12-14"
    assert dados["anexo"] == {"limite_bytes": 4194304, "extensoes": [".pdf", ".doc", ".docx"]}
    assert [faixa["codigo"] for faixa in dados["faixas_valor"]] == [
        "ate_100_mil",
        "de_100_mil_a_1_milhao",
        "acima_1_milhao",
    ]


def test_tipos_demanda_diz_quais_tipos_tem_conferencia_por_ia(
    cliente_com_banco, criar_usuario, relogio_fixo
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    tipos = cliente_com_banco.get("/api/tipos-demanda").json()["tipos"]

    # A tela usa isto para o aviso do anexo, sem repetir o código do tipo.
    assert {tipo["codigo"] for tipo in tipos if tipo["conferencia_por_ia"]} == {
        tipo.codigo for tipo in TIPOS_DEMANDA if tipo.parte_conferencia
    }
    assert any(tipo["conferencia_por_ia"] for tipo in tipos)


@pytest.mark.parametrize(("perfil", "status"), [("juridico", 200), ("administrador", 403)])
def test_tipos_demanda_por_perfil(cliente_com_banco, criar_usuario, relogio_fixo, perfil, status):
    entrar_como(cliente_com_banco, criar_usuario, perfil)

    assert cliente_com_banco.get("/api/tipos-demanda").status_code == status


# ------------------------------------------------------------------ POST /api/pedidos


def test_pedido_valido_com_pdf(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, sessao_banco
):
    solicitante = entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = enviar_pedido(
        cliente_com_banco,
        montar_pedido_valido(),
        arquivo=("../../segredo.pdf", PDF_MINIMO, "application/pdf"),
    )

    assert resposta.status_code == 201
    dados = resposta.json()
    assert dados["status"] == "recebida"
    assert dados["responsavel_nome"] is None
    assert dados["data_limite"] == "2026-12-14"
    assert dados["prazo_curto"] is False
    assert {"rotulo": "Já existe contrato anterior com este fornecedor?", "valor": "Não"} in dados[
        "respostas"
    ]
    assert len(dados["anexos"]) == 1
    anexo_publico = dados["anexos"][0]
    assert set(anexo_publico) == {"id", "campo_rotulo", "nome", "tamanho_bytes", "conferivel"}
    # O botão de conferir é só do Jurídico.
    assert anexo_publico["conferivel"] is False
    assert anexo_publico["campo_rotulo"] == "Minuta do contrato"
    assert anexo_publico["nome"] == "segredo.pdf"
    assert anexo_publico["tamanho_bytes"] == len(PDF_MINIMO)
    assert "caminho" not in resposta.text

    assert contar(sessao_banco, Pedido) == 1
    evento = sessao_banco.scalars(select(Evento)).one()
    assert evento.tipo == "criado"
    assert evento.status_novo == "recebida"
    assert evento.autor_id == solicitante.id
    anexo = sessao_banco.scalars(select(Anexo)).one()
    assert anexo.evento_id == evento.id
    assert anexo.campo == "minuta"
    assert anexo.tipo_mime == "application/pdf"
    assert anexo.enviado_por_id == solicitante.id
    assert armazenamento_falso.enviados == [anexo.caminho]
    assert PADRAO_CAMINHO.fullmatch(anexo.caminho)
    assert "segredo" not in anexo.caminho
    assert anexo.caminho not in resposta.text


def test_pedido_incompleto_da_422_sem_gravar_nem_enviar(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, sessao_banco
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    corpo = montar_pedido_valido()
    del corpo["dados"]["cnpj"]
    corpo["checklist"]["gestor_aprovou"] = False

    resposta = enviar_pedido(cliente_com_banco, corpo)

    assert resposta.status_code == 422
    detalhe = resposta.json()["detail"]
    assert detalhe["mensagem"] == "Confira os campos destacados."
    assert {"dados.cnpj", "checklist.gestor_aprovou"} <= set(detalhe["erros"])
    assert contar(sessao_banco, Pedido) == 0
    assert armazenamento_falso.enviados == []


def test_arquivo_exe_da_422_sem_upload(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, sessao_banco
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = enviar_pedido(
        cliente_com_banco,
        montar_pedido_valido(),
        arquivo=("programa.exe", b"MZ" + b"0" * 10, "application/octet-stream"),
    )

    assert resposta.status_code == 422
    assert resposta.json()["detail"]["erros"]["dados.minuta"] == (
        "Envie um arquivo PDF, DOC ou DOCX."
    )
    assert armazenamento_falso.enviados == []
    assert contar(sessao_banco, Pedido) == 0


def test_falha_no_upload_da_503_sem_gravar(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, sessao_banco
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    armazenamento_falso.falhar_enviar = True

    resposta = enviar_pedido(cliente_com_banco, montar_pedido_valido())

    assert resposta.status_code == 503
    assert resposta.json()["detail"] == (
        "Não foi possível enviar o anexo agora. Tente novamente em instantes."
    )
    assert contar(sessao_banco, Pedido) == 0
    assert contar(sessao_banco, Anexo) == 0


def test_sem_cabecalho_logado_da_403_sem_upload(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, sessao_banco
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = enviar_pedido(cliente_com_banco, montar_pedido_valido(), cabecalho=False)

    assert resposta.status_code == 403
    assert resposta.json() == {"detail": "Requisição recusada."}
    assert armazenamento_falso.enviados == []
    assert contar(sessao_banco, Pedido) == 0


def test_sem_login_e_sem_cabecalho_da_401(cliente_com_banco, armazenamento_falso):
    resposta = enviar_pedido(cliente_com_banco, montar_pedido_valido(), cabecalho=False)

    assert resposta.status_code == 401


def test_json_invalido_da_422_em_lista_sem_input_nem_ctx(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = cliente_com_banco.post(
        "/api/pedidos",
        files={"pedido": (None, "{isto não é json")},
        headers={"X-Requisicao-App": "1"},
    )

    assert resposta.status_code == 422
    detalhe = resposta.json()["detail"]
    assert isinstance(detalhe, list) and detalhe
    for item in detalhe:
        assert "input" not in item
        assert "ctx" not in item
    assert armazenamento_falso.enviados == []


@pytest.mark.parametrize(
    "substituicoes",
    [{"status": "concluida"}, {"responsavel_id": 1}, {"checklist": {"gestor_aprovou": "true"}}],
    ids=["status", "responsavel_id", "checklist-texto"],
)
def test_campos_proibidos_ou_mal_tipados_dao_422_em_lista(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, substituicoes
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = enviar_pedido(cliente_com_banco, montar_pedido_valido(**substituicoes))

    assert resposta.status_code == 422
    assert isinstance(resposta.json()["detail"], list)


def test_prazo_curto_de_ponta_a_ponta(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    sem_justificativa = enviar_pedido(
        cliente_com_banco,
        montar_pedido_valido(tipo="parecer", data_limite="2026-12-05"),
        arquivo=None,
    )
    com_justificativa = enviar_pedido(
        cliente_com_banco,
        montar_pedido_valido(
            tipo="parecer",
            data_limite="2026-12-05",
            justificativa_prazo_curto="Reunião com o banco amanhã cedo.",
        ),
        arquivo=None,
    )

    assert sem_justificativa.status_code == 422
    assert "justificativa_prazo_curto" in sem_justificativa.json()["detail"]["erros"]
    assert com_justificativa.status_code == 201
    assert com_justificativa.json()["prazo_curto"] is True
    assert com_justificativa.json()["data_limite"] == "2026-12-05"


@pytest.mark.parametrize(
    ("tipo", "campo", "valor"),
    [
        ("contrato_fornecedor", "titulo", "Contrato de\x00 limpeza"),
        ("contrato_fornecedor", "dados.razao_social", "Limpeza\x00 Brilho"),
        ("contrato_fornecedor", "dados.objeto", "Serviço de limpeza\x00 diária."),
        ("contrato_fornecedor", "dados.cnpj", "12.345.678/0001-95\x00"),
        ("contrato_fornecedor", "dados.contrato_anterior", "nao\x00"),
        ("parecer", "justificativa_prazo_curto", "Reunião com o banco\x00 amanhã."),
        # Fora do prazo curto a justificativa é descartada, mas o NUL é recusado igual.
        ("contrato_fornecedor", "justificativa_prazo_curto", "sobra\x00"),
    ],
    ids=[
        "titulo",
        "texto",
        "texto_longo",
        "cnpj",
        "selecao",
        "justificativa",
        "justificativa-descartada",
    ],
)
def test_caractere_nulo_da_422_sem_gravar_nem_enviar(
    cliente_com_banco,
    criar_usuario,
    relogio_fixo,
    armazenamento_falso,
    sessao_banco,
    tipo,
    campo,
    valor,
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    corpo = montar_pedido_valido(tipo=tipo)
    if campo.startswith("dados."):
        corpo["dados"][campo.removeprefix("dados.")] = valor
    else:
        corpo[campo] = valor
    if tipo == "parecer":
        corpo["data_limite"] = HOJE_FIXO.isoformat()
    arquivo = ("minuta.pdf", PDF_MINIMO, "application/pdf") if tipo != "parecer" else None

    resposta = enviar_pedido(cliente_com_banco, corpo, arquivo=arquivo)

    assert resposta.status_code == 422
    assert resposta.json()["detail"] == {
        "mensagem": "Confira os campos destacados.",
        "erros": {campo: "O texto tem caracteres inválidos."},
    }
    assert armazenamento_falso.enviados == []
    assert contar(sessao_banco, Pedido) == 0


def test_caractere_nulo_no_nome_do_arquivo_da_422_sem_upload(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, sessao_banco
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    # Corpo montado à mão: o httpx trocaria o NUL do nome por "%00".
    corpo = b"".join(
        [
            b'--limite\r\nContent-Disposition: form-data; name="pedido"\r\n\r\n',
            json.dumps(montar_pedido_valido()).encode(),
            b'\r\n--limite\r\nContent-Disposition: form-data; name="arquivo"; ',
            b'filename="minu\x00ta.pdf"\r\nContent-Type: application/pdf\r\n\r\n',
            PDF_MINIMO,
            b"\r\n--limite--\r\n",
        ]
    )

    resposta = cliente_com_banco.post(
        "/api/pedidos",
        content=corpo,
        headers={
            "Content-Type": "multipart/form-data; boundary=limite",
            "X-Requisicao-App": "1",
        },
    )

    assert resposta.status_code == 422
    assert resposta.json()["detail"]["erros"] == {"dados.minuta": "Nome de arquivo inválido."}
    assert armazenamento_falso.enviados == []
    assert contar(sessao_banco, Pedido) == 0


@pytest.mark.parametrize("perfil", ["juridico", "administrador"])
def test_so_solicitante_abre_pedido(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, perfil
):
    entrar_como(cliente_com_banco, criar_usuario, perfil)

    resposta = enviar_pedido(cliente_com_banco, montar_pedido_valido())

    assert resposta.status_code == 403
    assert armazenamento_falso.enviados == []


def test_corpo_acima_do_limite_da_413_sem_upload(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    grande = PDF_MINIMO + b"0" * (LIMITE_BYTES_CORPO_PEDIDO + 1 - len(PDF_MINIMO))

    resposta = enviar_pedido(
        cliente_com_banco,
        montar_pedido_valido(),
        arquivo=("grande.pdf", grande, "application/pdf"),
    )

    assert resposta.status_code == 413
    assert armazenamento_falso.enviados == []


def test_duas_partes_arquivo_da_400_sem_upload(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    resposta = cliente_com_banco.post(
        "/api/pedidos",
        files=[
            ("pedido", (None, json.dumps(montar_pedido_valido()))),
            ("arquivo", ("a.pdf", PDF_MINIMO, "application/pdf")),
            ("arquivo", ("b.pdf", PDF_MINIMO, "application/pdf")),
        ],
        headers={"X-Requisicao-App": "1"},
    )

    assert resposta.status_code == 400
    assert armazenamento_falso.enviados == []


def test_cota_total_de_armazenamento(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, monkeypatch
):
    monkeypatch.setattr("app.servicos.validacao_arquivo.COTA_TOTAL_BYTES", 2 * len(PDF_MINIMO))
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    primeiro = enviar_pedido(cliente_com_banco, montar_pedido_valido())
    segundo = enviar_pedido(cliente_com_banco, montar_pedido_valido())
    terceiro = enviar_pedido(cliente_com_banco, montar_pedido_valido())

    assert primeiro.status_code == 201
    assert segundo.status_code == 201  # exatamente na cota
    assert terceiro.status_code == 503
    assert terceiro.json()["detail"] == "Limite de armazenamento da demonstração atingido."
    assert len(armazenamento_falso.enviados) == 2


def test_armazenamento_nao_configurado(
    cliente_com_banco, criar_usuario, relogio_fixo, monkeypatch, sessao_banco
):
    # Sem a fixture armazenamento_falso: vale obter_armazenamento de verdade, sem SUPABASE_*.
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")

    com_arquivo = enviar_pedido(cliente_com_banco, montar_pedido_valido())
    sem_arquivo = enviar_pedido(
        cliente_com_banco, montar_pedido_valido(tipo="contrato_cliente"), arquivo=None
    )

    assert com_arquivo.status_code == 503
    assert sem_arquivo.status_code == 201
    assert sem_arquivo.json()["anexos"] == []
    assert contar(sessao_banco, Pedido) == 1


# ------------------------------------------------------------------ compensação


@pytest.fixture
def cenario_servico(criar_usuario, sessao_banco, relogio_fixo):
    usuario = criar_usuario("solicitante")
    solicitante = sessao_banco.get(Usuario, usuario.id)
    entrada = DadosNovoPedido.model_validate(montar_pedido_valido())
    arquivo = ArquivoRecebido("minuta.pdf", PDF_MINIMO)
    return solicitante, entrada, arquivo, ArmazenamentoFalso()


class FalhaDeBanco(SQLAlchemyError):
    pass


def _flush_que_falha_com_pendentes(sessao, monkeypatch):
    flush_original = sessao.flush

    def flush(*args, **kwargs):
        # Só falha no flush que grava o pedido; o autoflush da consulta da cota passa.
        if sessao.new:
            raise FalhaDeBanco("flush falhou")
        return flush_original(*args, **kwargs)

    monkeypatch.setattr(sessao, "flush", flush)


def test_flush_falhando_remove_o_objeto(sessao_banco, cenario_servico, monkeypatch):
    solicitante, entrada, arquivo, falso = cenario_servico
    _flush_que_falha_com_pendentes(sessao_banco, monkeypatch)

    with pytest.raises(FalhaDeBanco):
        criar_pedido(sessao_banco, solicitante, entrada, arquivo, falso)

    assert len(falso.enviados) == 1
    assert falso.removidos == falso.enviados


def test_flush_falhando_com_remocao_falhando_registra_orfao(
    sessao_banco, cenario_servico, monkeypatch, caplog
):
    solicitante, entrada, arquivo, falso = cenario_servico
    falso.falhar_remover = True
    _flush_que_falha_com_pendentes(sessao_banco, monkeypatch)
    caplog.set_level(logging.WARNING)

    with pytest.raises(FalhaDeBanco):
        criar_pedido(sessao_banco, solicitante, entrada, arquivo, falso)

    assert "Objeto órfão" in caplog.text
    assert falso.enviados[0] in caplog.text


def test_commit_falhando_nao_remove_e_registra_possivel_orfao(
    sessao_banco, cenario_servico, monkeypatch, caplog
):
    solicitante, entrada, arquivo, falso = cenario_servico

    def commit():
        raise FalhaDeBanco("commit falhou")

    monkeypatch.setattr(sessao_banco, "commit", commit)
    caplog.set_level(logging.WARNING)

    with pytest.raises(FalhaDeBanco):
        criar_pedido(sessao_banco, solicitante, entrada, arquivo, falso)

    assert len(falso.enviados) == 1
    assert falso.removidos == []
    assert "Possível objeto órfão" in caplog.text
    assert falso.enviados[0] in caplog.text


def test_rollback_falhando_preserva_a_excecao_original(
    sessao_banco, cenario_servico, monkeypatch, caplog
):
    solicitante, entrada, arquivo, falso = cenario_servico
    rollback_original = sessao_banco.rollback

    def commit():
        raise FalhaDeBanco("commit falhou")

    def rollback():
        # O rollback antes do upload precisa funcionar; só o da compensação falha.
        if falso.enviados:
            raise RuntimeError("rollback falhou")
        return rollback_original()

    monkeypatch.setattr(sessao_banco, "commit", commit)
    monkeypatch.setattr(sessao_banco, "rollback", rollback)
    caplog.set_level(logging.WARNING)

    with pytest.raises(FalhaDeBanco, match="commit falhou"):
        criar_pedido(sessao_banco, solicitante, entrada, arquivo, falso)

    assert "Falha no rollback: RuntimeError" in caplog.text


# ------------------------------------------------------------------ meus-pedidos


def test_perfil_juridico_nao_ve_meus_pedidos(cliente_com_banco, criar_usuario):
    entrar_como(cliente_com_banco, criar_usuario, "juridico")

    assert cliente_com_banco.get("/api/meus-pedidos").status_code == 403


def test_meus_pedidos_filtra_por_solicitante_e_traz_anexos(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, monkeypatch
):
    outro = criar_usuario("solicitante")
    entrar(cliente_com_banco, outro.email)
    enviar_pedido(cliente_com_banco, montar_pedido_valido(titulo="Pedido do outro"))

    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido(titulo="Primeiro meu")).status_code == 201
    monkeypatch.setattr(
        "app.servicos.datas.agora_utc", lambda: AGORA_FIXO + timedelta(hours=1)
    )
    assert (
        enviar_pedido(
            cliente_com_banco,
            montar_pedido_valido(tipo="parecer", titulo="Segundo meu"),
            arquivo=None,
        ).status_code
        == 201
    )

    resposta = cliente_com_banco.get("/api/meus-pedidos")

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    pedidos = resposta.json()
    assert [pedido["titulo"] for pedido in pedidos] == ["Segundo meu", "Primeiro meu"]
    assert pedidos[0]["anexos"] == []
    assert pedidos[1]["anexos"][0]["nome"] == "minuta.pdf"
    assert pedidos[1]["eventos"][0]["tipo"] == "criado"


def test_meus_pedidos_mostra_responsavel(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, fabrica_teste
):
    juridico = criar_usuario("juridico")
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    pedido_id = enviar_pedido(cliente_com_banco, montar_pedido_valido()).json()["id"]
    with fabrica_teste() as sessao:
        sessao.get(Pedido, pedido_id).responsavel_id = juridico.id
        sessao.commit()

    pedidos = cliente_com_banco.get("/api/meus-pedidos").json()

    assert pedidos[0]["responsavel_nome"] == juridico.nome


def test_acao_necessaria(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso, fabrica_teste
):
    juridico = criar_usuario("juridico")
    entrar_como(cliente_com_banco, criar_usuario, "solicitante")
    pedido_id = enviar_pedido(cliente_com_banco, montar_pedido_valido()).json()["id"]
    with fabrica_teste() as sessao:
        pedido = sessao.get(Pedido, pedido_id)
        pedido.status = "aguardando_solicitante"
        pedido.eventos.append(
            Evento(
                tipo="complemento_solicitado",
                autor_id=juridico.id,
                status_novo="aguardando_solicitante",
                mensagem="Envie a minuta atualizada.",
                criado_em=AGORA_FIXO + timedelta(hours=1),
            )
        )
        sessao.commit()

    pedido_aguardando = cliente_com_banco.get("/api/meus-pedidos").json()[0]

    assert pedido_aguardando["acao_necessaria"] == "Envie a minuta atualizada."
    assert len(pedido_aguardando["eventos"]) == 2
    assert pedido_aguardando["eventos"][1]["autor_nome"] == juridico.nome

    with fabrica_teste() as sessao:
        sessao.get(Pedido, pedido_id).status = "em_analise"
        sessao.commit()

    assert cliente_com_banco.get("/api/meus-pedidos").json()[0]["acao_necessaria"] is None
