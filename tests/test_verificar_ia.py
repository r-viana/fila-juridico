import pytest

from app import verificar_ia
from app.servicos import limites_ia, sugestao_pedido
from app.servicos.provedor_ia import (
    ChaveOuModeloRecusado,
    Consumo,
    ConteudoGrandeDemais,
    EsquemaRecusado,
    IANaoConfigurada,
    LimiteDoProvedor,
    ProvedorGroq,
    ProvedorInstavel,
    RespostaIA,
    RespostaInutilizavel,
)
from conftest import URL_BANCO_FALSA

CHAVE_FALSA = "chave-falsa_de-teste-0123456789"


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)
    monkeypatch.setenv("GROQ_API_KEY", CHAVE_FALSA)


def test_sem_chave_explica_e_sai_com_erro(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)

    with pytest.raises(SystemExit) as saida:
        verificar_ia.executar()

    assert saida.value.code == 1
    assert "GROQ_API_KEY ausente" in capsys.readouterr().err


def test_texto_tem_o_tamanho_maximo_aceito_pela_sugestao():
    texto = verificar_ia.montar_texto()

    assert len(texto) == limites_ia.MAXIMO_CARACTERES_TEXTO_COLADO
    assert len(sugestao_pedido.validar_texto_colado(texto)) <= len(texto)


def test_chama_com_esquema_e_saida_reais_e_mostra_consumo(ambiente, monkeypatch, capsys):
    dados = sugestao_pedido.RespostaSugestao(
        tipo="indefinido",
        titulo=None,
        campos=[],
        selecoes=[],
        trecho_valor=None,
        trecho_data=None,
    )
    resposta = RespostaIA(
        dados=dados,
        consumo=Consumo(entrada=99_999, saida=321, raciocinio=123),
        motivo_termino="stop",
    )
    chamadas = []

    def gerar(self, **argumentos):
        chamadas.append(argumentos)
        return resposta

    monkeypatch.setattr(ProvedorGroq, "gerar", gerar)

    verificar_ia.executar()

    [chamada] = chamadas
    assert chamada["instrucoes"] == sugestao_pedido.INSTRUCOES
    assert chamada["modelo_resposta"] is sugestao_pedido.RespostaSugestao
    assert chamada["max_saida"] == limites_ia.MAX_SAIDA_SUGESTAO
    assert chamada["texto"] == sugestao_pedido.montar_mensagem(verificar_ia.montar_texto())
    saida = capsys.readouterr()
    for esperado in ("99999", "321", "123", "Motivo de término: stop", "ATENÇÃO", "IA OK"):
        assert esperado in saida.out
    assert CHAVE_FALSA not in saida.out + saida.err


@pytest.mark.parametrize(
    ("erro", "trecho"),
    [
        (IANaoConfigurada(), "ausente"),
        (ChaveOuModeloRecusado(codigo_http=401), "HTTP 401"),
        (EsquemaRecusado(codigo_http=400), "esquema"),
        (ConteudoGrandeDemais(codigo_http=413), "grande demais"),
        (LimiteDoProvedor(codigo_http=429, aguardar_segundos=7), "7 s"),
        (RespostaInutilizavel(motivo_termino="length"), "length"),
        (ProvedorInstavel(classe_erro="TimeoutError"), "TimeoutError"),
    ],
)
def test_cada_erro_tem_mensagem_propria(ambiente, monkeypatch, capsys, erro, trecho):
    def falhar(self, **argumentos):
        raise erro

    monkeypatch.setattr(ProvedorGroq, "gerar", falhar)

    with pytest.raises(SystemExit):
        verificar_ia.executar()

    saida = capsys.readouterr()
    assert trecho in saida.err
    assert CHAVE_FALSA not in saida.out + saida.err
