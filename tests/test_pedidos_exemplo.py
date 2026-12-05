from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.esquemas.pedidos import DadosNovoPedido
from app.modelos import Anexo, Pedido, Usuario
from app.servicos import datas
from app.servicos.dados_exemplo import garantir_contas_demonstracao
from app.servicos.fila import montar_fila
from app.servicos.pedidos_exemplo import (
    EXEMPLOS,
    TITULO_COM_ANEXO,
    TITULO_ROTEIRO,
    AnexoEnviado,
    ContasDemonstracaoAusentes,
    acrescentar_pedidos_exemplo,
    criar_pedidos_exemplo,
)
from app.servicos.validacao_arquivo import validar_arquivo
from app.servicos.validacao_pedido import ArquivoRecebido, validar_novo_pedido
from app.tipos_demanda import obter_tipo
from conftest import AGORA_FIXO, HOJE_FIXO, PDF_MINIMO


@pytest.fixture
def contas(sessao_banco, relogio_fixo):
    garantir_contas_demonstracao(sessao_banco)


def contar_pedidos(sessao):
    return sessao.scalar(select(func.count()).select_from(Pedido))


def buscar_conta(sessao, email):
    return sessao.scalar(select(Usuario).where(Usuario.email == email))


def test_rodar_duas_vezes_nao_duplica(sessao_banco, contas):
    assert criar_pedidos_exemplo(sessao_banco) == (12, 0)
    assert criar_pedidos_exemplo(sessao_banco) == (0, 12)
    assert contar_pedidos(sessao_banco) == 12
    assert sessao_banco.scalar(select(func.count()).select_from(Anexo)) == 0


def test_cria_so_o_que_falta_e_com_um_unico_commit(sessao_banco, contas, monkeypatch):
    criar_pedidos_exemplo(sessao_banco)
    for pedido in sessao_banco.scalars(select(Pedido).limit(3)):
        sessao_banco.delete(pedido)
    sessao_banco.commit()
    commit_original = sessao_banco.commit
    commits = []

    def commit():
        commits.append(1)
        commit_original()

    monkeypatch.setattr(sessao_banco, "commit", commit)

    assert criar_pedidos_exemplo(sessao_banco) == (3, 9)
    assert len(commits) == 1


def test_fila_mostra_todas_as_situacoes(sessao_banco, contas):
    criar_pedidos_exemplo(sessao_banco)

    fila = montar_fila(sessao_banco, buscar_conta(sessao_banco, "rafael.lima@example.com"))

    secoes = {secao.codigo: secao.pedidos for secao in fila.secoes}
    assert list(secoes) == [
        "priorizados",
        "vencido",
        "vence_hoje",
        "critico",
        "em_breve",
        "longo_prazo",
        "aguardando",
    ]
    assert len(secoes["priorizados"]) == 1
    assert fila.contadores.aguardando == 2
    assert fila.contadores.aguardando_vencidos == 1
    assert fila.contadores.vencem_na_semana > 0
    assert sum(len(pedidos) for pedidos in secoes.values()) == 11  # a concluída fica fora
    assert len({cartao.dias_parado for pedidos in secoes.values() for cartao in pedidos}) > 3


def test_pedido_do_roteiro_e_recebido_e_do_bruno(sessao_banco, contas):
    criar_pedidos_exemplo(sessao_banco)

    pedido = sessao_banco.scalar(select(Pedido).where(Pedido.titulo == TITULO_ROTEIRO))

    assert pedido.status == "recebida"
    assert pedido.responsavel_id is None
    assert pedido.solicitante.email == "bruno.alves@example.com"


def test_dados_passam_na_validacao_da_data_de_abertura(sessao_banco, contas):
    criar_pedidos_exemplo(sessao_banco)

    assert len({(e.titulo, e.solicitante) for e in EXEMPLOS}) == len(EXEMPLOS)
    for exemplo in EXEMPLOS:
        pedido = sessao_banco.scalar(select(Pedido).where(Pedido.titulo == exemplo.titulo))
        tipo = obter_tipo(exemplo.tipo)
        abertura = datas.data_local(pedido.criado_em)
        data_limite = HOJE_FIXO + timedelta(days=exemplo.dias_para_vencer)
        data_padrao = abertura + timedelta(days=tipo.prazo_padrao_dias)
        entrada = DadosNovoPedido(
            tipo=exemplo.tipo,
            titulo=exemplo.titulo,
            dados=exemplo.dados,
            checklist={item.codigo: True for item in tipo.checklist},
            faixa_valor=exemplo.faixa_valor,
            data_limite=data_limite if data_limite != data_padrao else None,
            justificativa_prazo_curto=exemplo.justificativa or None,
        )
        campo_arquivo = tipo.campo_arquivo
        arquivo = (
            ArquivoRecebido("minuta.pdf", PDF_MINIMO)
            if campo_arquivo is not None and campo_arquivo.obrigatorio
            else None
        )

        validado = validar_novo_pedido(entrada, abertura, arquivo)

        assert pedido.data_limite == data_limite == validado.data_limite, exemplo.titulo
        assert pedido.data_limite_solicitada == validado.data_limite_solicitada, exemplo.titulo
        assert pedido.justificativa_prazo_curto == validado.justificativa_prazo_curto
        assert pedido.dados == validado.dados
        assert pedido.checklist == validado.checklist
        assert pedido.faixa_valor == validado.faixa_valor


def test_eventos_sao_coerentes(sessao_banco, contas):
    criar_pedidos_exemplo(sessao_banco)
    agora = AGORA_FIXO.replace(tzinfo=None)  # o SQLite devolve sem fuso

    for pedido in sessao_banco.scalars(select(Pedido)):
        # Na ordem em que foram gravados, os eventos também estão em ordem cronológica.
        eventos = sorted(pedido.eventos, key=lambda evento: evento.id)
        momentos = [evento.criado_em for evento in eventos]
        assert momentos == sorted(momentos), pedido.titulo
        assert eventos[0].tipo == "criado"
        assert eventos[0].autor_id == pedido.solicitante_id
        assert momentos[0] == pedido.criado_em
        assert max(momentos) <= agora
        for evento in eventos[1:]:
            assert evento.autor.perfil == "juridico", pedido.titulo
        status = [evento.status_novo for evento in eventos if evento.status_novo]
        assert status[-1] == pedido.status, pedido.titulo
        assert (pedido.responsavel_id is None) == (pedido.status == "recebida")


def test_fornecedor_avisa_que_nao_tem_anexo():
    for exemplo in EXEMPLOS:
        if exemplo.tipo == "contrato_fornecedor":
            assert "sem anexo nos dados de demonstração" in exemplo.dados["observacoes"]


def test_sem_as_contas_nada_e_criado(sessao_banco, relogio_fixo):
    with pytest.raises(ContasDemonstracaoAusentes):
        criar_pedidos_exemplo(sessao_banco)

    assert contar_pedidos(sessao_banco) == 0


def test_conta_com_perfil_inesperado_interrompe(sessao_banco, contas):
    rafael = buscar_conta(sessao_banco, "rafael.lima@example.com")
    rafael.perfil = "administrador"
    sessao_banco.commit()

    with pytest.raises(ContasDemonstracaoAusentes):
        criar_pedidos_exemplo(sessao_banco)

    assert contar_pedidos(sessao_banco) == 0


def montar_anexo_enviado():
    return AnexoEnviado(
        arquivo=validar_arquivo("minuta.pdf", PDF_MINIMO), caminho="pedidos/exemplo.pdf"
    )


def test_anexo_vai_so_para_um_pedido_e_ligado_a_abertura(sessao_banco, contas):
    assert acrescentar_pedidos_exemplo(sessao_banco, montar_anexo_enviado()) == (12, 0)
    sessao_banco.commit()

    anexo = sessao_banco.scalars(select(Anexo)).one()
    assert anexo.pedido.titulo == TITULO_COM_ANEXO
    assert anexo.pedido.solicitante.email == "bruno.alves@example.com"
    assert anexo.campo == obter_tipo(anexo.pedido.tipo).campo_arquivo.codigo
    assert anexo.evento.tipo == "criado"
    assert anexo.evento.pedido_id == anexo.pedido_id
    assert anexo.enviado_por_id == anexo.pedido.solicitante_id
    assert anexo.caminho == "pedidos/exemplo.pdf"
    assert anexo.tamanho_bytes == len(PDF_MINIMO)
    assert anexo.criado_em == anexo.evento.criado_em


def test_frase_sem_anexo_sai_so_do_pedido_com_anexo(sessao_banco, contas):
    acrescentar_pedidos_exemplo(sessao_banco, montar_anexo_enviado())
    sessao_banco.commit()

    consulta = select(Pedido).where(Pedido.tipo == "contrato_fornecedor")
    for pedido in sessao_banco.scalars(consulta):
        assert ("observacoes" in pedido.dados) == (pedido.titulo != TITULO_COM_ANEXO)
    # A lista de exemplos não é alterada.
    for exemplo in EXEMPLOS:
        if exemplo.tipo == "contrato_fornecedor":
            assert "observacoes" in exemplo.dados


def test_acrescentar_nao_faz_commit(sessao_banco, contas, monkeypatch):
    def commit_proibido():
        pytest.fail("acrescentar_pedidos_exemplo não pode fazer commit")

    monkeypatch.setattr(sessao_banco, "commit", commit_proibido)

    acrescentar_pedidos_exemplo(sessao_banco)
    sessao_banco.rollback()

    assert contar_pedidos(sessao_banco) == 0
