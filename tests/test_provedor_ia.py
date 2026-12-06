import io
import json
import logging
import urllib.error
import urllib.request
from email.message import Message
from typing import Literal

import pytest
from pydantic import SecretStr, ValidationError

from app.servicos import provedor_ia
from app.servicos.provedor_ia import (
    ChaveOuModeloRecusado,
    Consumo,
    ConteudoGrandeDemais,
    EsquemaRecusado,
    IANaoConfigurada,
    LimiteDoProvedor,
    ProvedorGroq,
    ProvedorInstavel,
    ProvedorNaoConfigurado,
    RespostaEstrita,
    RespostaInutilizavel,
    montar_esquema,
    obter_provedor_ia,
)

CHAVE_FALSA = "chave-falsa_de-teste-0123456789"
TEXTO_SENTINELA = "texto-colado-sentinela"
TRECHO_SENTINELA = "trecho-sentinela"
RESERVA = 5_000


class Item(RespostaEstrita):
    campo: Literal["a", "b"]
    trecho: str


class Resposta(RespostaEstrita):
    itens: list[Item]
    titulo: str | None


def montar_envelope(conteudo=None, *, motivo="stop", uso=True):
    if conteudo is None:
        conteudo = {"itens": [{"campo": "a", "trecho": TRECHO_SENTINELA}], "titulo": None}
    if not isinstance(conteudo, str):
        conteudo = json.dumps(conteudo)
    envelope = {"choices": [{"finish_reason": motivo, "message": {"content": conteudo}}]}
    if uso:
        envelope["usage"] = {
            "prompt_tokens": 300,
            "completion_tokens": 120,
            "completion_tokens_details": {"reasoning_tokens": 70},
        }
    return json.dumps(envelope).encode()


class RespostaHttpFalsa:
    def __init__(self, corpo, status=200, url=provedor_ia.URL_CHAT):
        self._corpo = io.BytesIO(corpo)
        self.status = status
        self.headers = Message()
        self._url = url

    def geturl(self):
        return self._url

    def read(self, quantidade):
        return self._corpo.read(quantidade)

    def __enter__(self):
        return self

    def __exit__(self, *argumentos):
        return False


@pytest.fixture
def simular_urlopen(monkeypatch):
    chamadas = []

    def simular(resultado):
        def urlopen_falso(requisicao, **argumentos):
            chamadas.append((requisicao, argumentos))
            if isinstance(resultado, BaseException):
                raise resultado
            return resultado

        monkeypatch.setattr(urllib.request, "urlopen", urlopen_falso)
        return chamadas

    return simular


def gerar():
    return ProvedorGroq(SecretStr(CHAVE_FALSA)).gerar(
        operacao="teste",
        instrucoes="Instruções.",
        texto=TEXTO_SENTINELA,
        modelo_resposta=Resposta,
        max_saida=2_000,
    )


def erro_http(codigo, cabecalhos=None, url=provedor_ia.URL_CHAT):
    mensagem = Message()
    for nome, valor in (cabecalhos or {}).items():
        mensagem[nome] = valor
    return urllib.error.HTTPError(
        url, codigo, "motivo", mensagem, io.BytesIO(TRECHO_SENTINELA.encode())
    )


def conferir_log_sem_dados(caplog):
    texto = caplog.text
    for proibido in (CHAVE_FALSA, TEXTO_SENTINELA, TRECHO_SENTINELA):
        assert proibido not in texto
    assert all(registro.exc_info is None for registro in caplog.records)


def test_sucesso_envia_o_pedido_esperado_e_devolve_consumo(simular_urlopen):
    chamadas = simular_urlopen(RespostaHttpFalsa(montar_envelope()))

    resposta = gerar()

    assert resposta.dados.itens[0].trecho == TRECHO_SENTINELA
    assert resposta.consumo == Consumo(entrada=300, saida=120, raciocinio=70)
    assert resposta.consumo.total == 420
    assert resposta.motivo_termino == "stop"

    [(requisicao, argumentos)] = chamadas
    assert requisicao.full_url == provedor_ia.URL_CHAT
    assert requisicao.get_method() == "POST"
    assert argumentos["timeout"] == 30
    assert requisicao.unredirected_hdrs["Authorization"] == "Bearer " + CHAVE_FALSA
    assert "Authorization" not in requisicao.headers
    assert requisicao.headers["User-agent"] == "cliente-http/1.0"

    corpo = json.loads(requisicao.data)
    assert corpo["model"] == "openai/gpt-oss-120b"
    assert corpo["reasoning_effort"] == "low"
    assert corpo["max_completion_tokens"] == 2_000
    assert corpo["stream"] is False
    assert "tools" not in corpo
    assert corpo["response_format"]["type"] == "json_schema"
    assert corpo["response_format"]["json_schema"]["strict"] is True
    assert corpo["response_format"]["json_schema"]["schema"] == montar_esquema(Resposta)


def test_esquema_fecha_todos_os_objetos_e_exige_todos_os_campos():
    esquema = montar_esquema(Resposta)

    for objeto in (esquema, esquema["$defs"]["Item"]):
        assert objeto["additionalProperties"] is False
        assert sorted(objeto["required"]) == sorted(objeto["properties"])
    assert {"type": "null"} in esquema["properties"]["titulo"]["anyOf"]


@pytest.mark.parametrize(
    ("codigo", "classe", "tokens"),
    [
        (401, ChaveOuModeloRecusado, 0),
        (403, ChaveOuModeloRecusado, 0),
        (404, ChaveOuModeloRecusado, 0),
        (400, EsquemaRecusado, 0),
        (413, ConteudoGrandeDemais, 0),
        (429, LimiteDoProvedor, 0),
        (500, ProvedorInstavel, RESERVA),
        (503, ProvedorInstavel, RESERVA),
        (302, ProvedorInstavel, RESERVA),
        (422, ProvedorInstavel, RESERVA),
    ],
)
def test_codigos_http(simular_urlopen, caplog, codigo, classe, tokens):
    chamadas = simular_urlopen(erro_http(codigo))

    with pytest.raises(classe) as erro:
        gerar()

    assert erro.value.codigo_http == codigo
    assert erro.value.tokens_a_registrar(RESERVA) == tokens
    assert erro.value.__suppress_context__
    assert len(chamadas) == 1  # sem repetição automática
    conferir_log_sem_dados(caplog)


@pytest.mark.parametrize(
    ("cabecalhos", "espera"),
    [({"retry-after": "7.66"}, 8), ({}, 60), ({"retry-after": "amanhã"}, 60)],
)
def test_429_informa_a_espera(simular_urlopen, cabecalhos, espera):
    simular_urlopen(erro_http(429, cabecalhos))

    with pytest.raises(LimiteDoProvedor) as erro:
        gerar()

    assert erro.value.aguardar_segundos == espera


@pytest.mark.parametrize(
    "falha",
    [
        TimeoutError(),
        urllib.error.URLError(TimeoutError()),
        ConnectionResetError(),
        ValueError("Invalid header value " + CHAVE_FALSA),
        erro_http(401, url="https://outro.example.com/"),
    ],
    ids=["timeout", "rede", "conexao", "cabecalho", "erro-apos-redirecionamento"],
)
def test_falhas_sem_resposta_mantem_a_reserva(simular_urlopen, caplog, falha):
    simular_urlopen(falha)

    with pytest.raises(ProvedorInstavel) as erro:
        gerar()

    assert erro.value.tokens_a_registrar(RESERVA) == RESERVA
    conferir_log_sem_dados(caplog)


def test_redirecionamento_seguido_vira_erro(simular_urlopen):
    simular_urlopen(RespostaHttpFalsa(montar_envelope(), url="https://outro.example.com/"))

    with pytest.raises(ProvedorInstavel):
        gerar()


@pytest.mark.parametrize(
    "corpo",
    [
        montar_envelope(motivo="length"),
        montar_envelope("{" + TRECHO_SENTINELA),
        montar_envelope({"itens": [{"campo": TRECHO_SENTINELA, "trecho": "x"}], "titulo": None}),
        montar_envelope({"itens": [], "titulo": None, TRECHO_SENTINELA: 1}),
        montar_envelope({"itens": []}),
        montar_envelope({"itens": [], "titulo": TRECHO_SENTINELA + "\x00"}),
        montar_envelope({"itens": [], "titulo": TRECHO_SENTINELA + "\ud800"}),
        montar_envelope("[" * 100_000),
    ],
    ids=["cortada", "json", "fora-do-enum", "campo-extra", "faltando", "nulo", "substituto",
         "aninhada"],
)
def test_resposta_inutilizavel_registra_o_consumo(simular_urlopen, caplog, corpo):
    simular_urlopen(RespostaHttpFalsa(corpo))

    with pytest.raises(RespostaInutilizavel) as erro:
        gerar()

    assert erro.value.tokens_a_registrar(RESERVA) == 420
    assert erro.value.__suppress_context__
    conferir_log_sem_dados(caplog)


@pytest.mark.parametrize(
    "corpo",
    [
        b"nao e json " + TRECHO_SENTINELA.encode(),
        b"{}",
        montar_envelope(motivo="length", uso=False),
        b" " * (provedor_ia.LIMITE_BYTES_RESPOSTA + 1),
    ],
    ids=["nao-json", "sem-choices", "sem-uso", "grande-demais"],
)
def test_resposta_inutilizavel_sem_consumo_mantem_a_reserva(simular_urlopen, caplog, corpo):
    simular_urlopen(RespostaHttpFalsa(corpo))

    with pytest.raises(RespostaInutilizavel) as erro:
        gerar()

    assert erro.value.tokens_a_registrar(RESERVA) == RESERVA
    conferir_log_sem_dados(caplog)


def test_erro_do_pydantic_nao_mostra_a_entrada():
    with pytest.raises(ValidationError) as erro:
        Resposta.model_validate({"itens": TRECHO_SENTINELA, "titulo": None})

    assert TRECHO_SENTINELA not in str(erro.value)


def test_sem_chave_o_provedor_fica_indisponivel(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:s@h:6543/postgres")
    caplog.set_level(logging.WARNING)

    provedor = obter_provedor_ia()

    assert isinstance(provedor, ProvedorNaoConfigurado)
    assert provedor.disponivel is False
    with pytest.raises(IANaoConfigurada) as erro:
        provedor.gerar(
            operacao="teste",
            instrucoes="",
            texto=TEXTO_SENTINELA,
            modelo_resposta=Resposta,
            max_saida=1,
        )
    assert erro.value.tokens_a_registrar(RESERVA) == 0
    assert TEXTO_SENTINELA not in caplog.text


def test_chave_com_caractere_de_controle_desliga_a_ia(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:s@h:6543/postgres")
    monkeypatch.setenv("GROQ_API_KEY", CHAVE_FALSA[:10] + "\x07" + CHAVE_FALSA[10:])

    assert obter_provedor_ia().disponivel is False


def test_com_chave_o_provedor_nao_a_mostra(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:s@h:6543/postgres")
    monkeypatch.setenv("GROQ_API_KEY", CHAVE_FALSA)

    provedor = obter_provedor_ia()

    assert provedor.disponivel is True
    assert CHAVE_FALSA not in repr(provedor)
