import io
import json
import logging
import urllib.request

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, func, select

from app.main import app
from app.modelos import FUNCIONALIDADE_SUGESTAO_PEDIDO, ControleIA, Pedido, UsoIA
from app.servicos import limites_ia, provedor_ia
from app.servicos.provedor_ia import (
    ChaveOuModeloRecusado,
    Consumo,
    ConteudoGrandeDemais,
    EsquemaRecusado,
    LimiteDoProvedor,
    ProvedorGroq,
    ProvedorInstavel,
    ProvedorNaoConfigurado,
    RespostaInutilizavel,
    obter_provedor_ia,
)
from app.servicos.sugestao_pedido import (
    CampoExtraido,
    RespostaSugestao,
    calcular_reserva_sugestao,
    montar_mensagem,
)
from conftest import (
    CABECALHO_APP,
    URL_BANCO_FALSA,
    entrar,
    enviar_pedido,
    montar_pedido_valido,
)

# A recusa da conta do QR está em test_rotas_apresentacao.py.
SITUACAO = "/api/ia/situacao"


def entrar_como(cliente, usuario):
    assert entrar(cliente, usuario.email).status_code == 200


def test_sem_login_responde_401(cliente_com_banco, provedor_ia_falso):
    assert cliente_com_banco.get(SITUACAO).status_code == 401


def test_administrador_nao_usa_ia(cliente_com_banco, criar_usuario, provedor_ia_falso):
    entrar_como(cliente_com_banco, criar_usuario("administrador"))

    assert cliente_com_banco.get(SITUACAO).status_code == 403


@pytest.mark.parametrize("perfil", ["solicitante", "juridico"])
def test_disponivel_para_quem_pode_usar(
    cliente_com_banco, criar_usuario, provedor_ia_falso, perfil
):
    entrar_como(cliente_com_banco, criar_usuario(perfil))

    resposta = cliente_com_banco.get(SITUACAO)

    assert resposta.status_code == 200
    assert resposta.json() == {"disponivel": True}
    assert provedor_ia_falso.chamadas == []


def test_sem_a_linha_de_controle_fica_indisponivel_e_pedido_segue(
    cliente_com_banco, criar_usuario, provedor_ia_falso, fabrica_teste, armazenamento_falso
):
    with fabrica_teste() as sessao:
        sessao.execute(delete(ControleIA))
        sessao.commit()
    entrar_como(cliente_com_banco, criar_usuario("solicitante"))

    assert cliente_com_banco.get(SITUACAO).json() == {"disponivel": False}
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201


def test_sem_chave_fica_indisponivel_e_pedido_segue(
    cliente_com_banco, criar_usuario, armazenamento_falso, monkeypatch
):
    # Sem override do provedor: vale a configuração real, sem GROQ_API_KEY.
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)
    assert isinstance(obter_provedor_ia(), ProvedorNaoConfigurado)
    entrar_como(cliente_com_banco, criar_usuario("solicitante"))

    assert cliente_com_banco.get(SITUACAO).json() == {"disponivel": False}
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201


# ---------------------------------------------------------------- sugestão de preenchimento

SUGESTAO = "/api/ia/sugestao-pedido"
CHAVE_FALSA = "chave-falsa_de-teste-0123456789"
SENTINELA = "sentinela-confidencial"
TEXTO_COLADO = f"Contrato com a {SENTINELA} para limpeza, no valor de R$ 90.000,00."


def resposta_da_ia():
    return RespostaSugestao(
        tipo="contrato_fornecedor",
        titulo="Contrato de limpeza",
        campos=[CampoExtraido(campo="razao_social", trecho=SENTINELA)],
        selecoes=[],
        trecho_valor="R$ 90.000,00",
        trecho_data=None,
    )


def pedir_sugestao(cliente, texto=TEXTO_COLADO, cabecalhos=CABECALHO_APP):
    return cliente.post(SUGESTAO, json={"texto": texto}, headers=cabecalhos)


def listar_usos(fabrica):
    with fabrica() as sessao:
        return list(sessao.scalars(select(UsoIA).order_by(UsoIA.id)))


def contar_pedidos(fabrica):
    with fabrica() as sessao:
        return sessao.scalar(select(func.count()).select_from(Pedido))


@pytest.fixture
def solicitante(cliente_com_banco, criar_usuario, relogio_fixo):
    usuario = criar_usuario("solicitante")
    entrar_como(cliente_com_banco, usuario)
    return usuario


def test_sugestao_sem_login_responde_401(cliente_com_banco, provedor_ia_falso):
    assert pedir_sugestao(cliente_com_banco).status_code == 401
    assert provedor_ia_falso.chamadas == []


@pytest.mark.parametrize("perfil", ["juridico", "administrador"])
def test_sugestao_so_para_solicitante(
    cliente_com_banco, criar_usuario, provedor_ia_falso, perfil
):
    entrar_como(cliente_com_banco, criar_usuario(perfil))

    assert pedir_sugestao(cliente_com_banco).status_code == 403
    assert provedor_ia_falso.chamadas == []


def test_sugestao_exige_o_cabecalho_do_app(
    cliente_com_banco, solicitante, provedor_ia_falso, fabrica_teste
):
    assert pedir_sugestao(cliente_com_banco, cabecalhos={}).status_code == 403
    assert provedor_ia_falso.chamadas == []
    assert listar_usos(fabrica_teste) == []


def test_sugestao_chama_uma_vez_e_grava_so_o_uso(
    cliente_com_banco, solicitante, provedor_ia_falso, fabrica_teste
):
    provedor_ia_falso.dados = resposta_da_ia()

    resposta = pedir_sugestao(cliente_com_banco)

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    assert resposta.json() == {
        "tipo": "contrato_fornecedor",
        "titulo": "Contrato de limpeza",
        "campos": [{"campo": "razao_social", "valor": SENTINELA, "trecho": SENTINELA}],
        "faixa_valor": {"valor": "ate_100_mil", "trecho": "R$ 90.000,00"},
        "data_limite": None,
    }
    [chamada] = provedor_ia_falso.chamadas
    assert chamada["texto"] == montar_mensagem(TEXTO_COLADO)
    assert chamada["max_saida"] == limites_ia.MAX_SAIDA_SUGESTAO
    [uso] = listar_usos(fabrica_teste)
    assert (uso.usuario_id, uso.funcionalidade, uso.tokens) == (
        solicitante.id,
        FUNCIONALIDADE_SUGESTAO_PEDIDO,
        150,
    )
    assert contar_pedidos(fabrica_teste) == 0


@pytest.mark.parametrize("texto", ["curto", "a" * 6001, "a" * 30 + "\x00"])
def test_texto_recusado_nao_gasta_cota(
    cliente_com_banco, solicitante, provedor_ia_falso, fabrica_teste, texto
):
    resposta = pedir_sugestao(cliente_com_banco, texto)

    assert resposta.status_code == 422
    assert "texto" in resposta.json()["detail"]["erros"]
    assert provedor_ia_falso.chamadas == []
    assert listar_usos(fabrica_teste) == []


def test_substituto_isolado_e_recusado(cliente_com_banco, solicitante, provedor_ia_falso):
    resposta = cliente_com_banco.post(
        SUGESTAO,
        content=b'{"texto": "um texto com \\ud800 no meio dele"}',
        headers={**CABECALHO_APP, "Content-Type": "application/json"},
    )

    assert resposta.status_code == 422
    assert provedor_ia_falso.chamadas == []


def test_corpo_acima_do_limite_e_recusado(cliente_com_banco, solicitante, provedor_ia_falso):
    assert pedir_sugestao(cliente_com_banco, "a" * 40_001).status_code == 413
    assert provedor_ia_falso.chamadas == []


def test_sugestao_sem_chave_responde_503_e_pedido_segue(
    cliente_com_banco, solicitante, armazenamento_falso, fabrica_teste, monkeypatch
):
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)

    resposta = pedir_sugestao(cliente_com_banco)

    assert resposta.status_code == 503
    assert listar_usos(fabrica_teste) == []
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201


def test_sugestao_sem_a_linha_de_controle_responde_503_sem_chamar(
    cliente_com_banco, solicitante, provedor_ia_falso, armazenamento_falso, fabrica_teste
):
    with fabrica_teste() as sessao:
        sessao.execute(delete(ControleIA))
        sessao.commit()

    assert pedir_sugestao(cliente_com_banco).status_code == 503
    assert provedor_ia_falso.chamadas == []
    assert listar_usos(fabrica_teste) == []
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201


def test_limite_estourado_responde_429_com_a_espera(
    cliente_com_banco, solicitante, provedor_ia_falso, fabrica_teste
):
    with fabrica_teste() as sessao:
        limites_ia.reservar(sessao, solicitante.id, FUNCIONALIDADE_SUGESTAO_PEDIDO, 7_000)

    resposta = pedir_sugestao(cliente_com_banco)

    assert resposta.status_code == 429
    assert resposta.json()["detail"]["aguardar_segundos"] == 60
    assert resposta.json()["detail"]["mensagem"]
    assert provedor_ia_falso.chamadas == []
    assert len(listar_usos(fabrica_teste)) == 1


def test_trava_nao_obtida_responde_503(
    cliente_com_banco, solicitante, provedor_ia_falso, monkeypatch
):
    def travar(*argumentos):
        raise limites_ia.TravaNaoObtida()

    monkeypatch.setattr(limites_ia, "reservar", travar)

    assert pedir_sugestao(cliente_com_banco).status_code == 503
    assert provedor_ia_falso.chamadas == []


# tokens None: fica a reserva inteira.
@pytest.mark.parametrize(
    ("erro", "codigo", "tokens"),
    [
        (ChaveOuModeloRecusado(codigo_http=401), 503, 0),
        (EsquemaRecusado(codigo_http=400), 502, 0),
        (ConteudoGrandeDemais(codigo_http=413), 413, 0),
        (RespostaInutilizavel(), 502, None),
        (RespostaInutilizavel(consumo=Consumo(300, 40, None)), 502, 340),
        (LimiteDoProvedor(codigo_http=429, aguardar_segundos=7), 429, 0),
        (ProvedorInstavel(classe_erro="TimeoutError"), 503, None),
    ],
)
def test_cada_erro_da_groq(
    cliente_com_banco, solicitante, provedor_ia_falso, fabrica_teste, erro, codigo, tokens
):
    provedor_ia_falso.erro = erro

    resposta = pedir_sugestao(cliente_com_banco)

    assert resposta.status_code == codigo
    assert resposta.headers["cache-control"] == "no-store"
    if codigo == 429:
        assert resposta.json()["detail"]["aguardar_segundos"] == 7
    # Sem repetição automática, e a tentativa conta mesmo quando falha.
    assert len(provedor_ia_falso.chamadas) == 1
    [uso] = listar_usos(fabrica_teste)
    reserva = calcular_reserva_sugestao(montar_mensagem(TEXTO_COLADO))
    assert uso.tokens == (reserva if tokens is None else tokens)


def envelope(conteudo):
    return json.dumps(
        {"choices": [{"finish_reason": "stop", "message": {"content": conteudo}}]}
    ).encode()


@pytest.mark.parametrize(
    "resultado",
    [
        envelope("{" + SENTINELA),
        envelope(json.dumps({"tipo": SENTINELA, "extra": SENTINELA})),
        TimeoutError(SENTINELA),
        ValueError(f"Bearer {CHAVE_FALSA}"),
    ],
)
def test_falha_nao_leva_chave_nem_texto_ao_log(
    cliente_com_banco, solicitante, monkeypatch, caplog, resultado
):
    class RespostaHttp(io.BytesIO):
        status = 200
        headers = {}

        def geturl(self):
            return provedor_ia.URL_CHAT

    def urlopen_falso(*argumentos, **opcoes):
        if isinstance(resultado, BaseException):
            raise resultado
        return RespostaHttp(resultado)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen_falso)
    app.dependency_overrides[obter_provedor_ia] = lambda: ProvedorGroq(SecretStr(CHAVE_FALSA))
    caplog.set_level(logging.DEBUG)

    resposta = pedir_sugestao(cliente_com_banco)

    assert resposta.status_code in (502, 503)
    for segredo in (SENTINELA, CHAVE_FALSA):
        assert segredo not in caplog.text
        assert segredo not in resposta.text
