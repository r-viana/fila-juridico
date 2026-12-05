import http.client
import logging
import re
import ssl
import traceback
import urllib.error
import urllib.request
from email.message import Message

import pytest
from pydantic import SecretStr

from app.servicos.armazenamento import (
    ArmazenamentoNaoConfigurado,
    ArmazenamentoSupabase,
    ErroArmazenamento,
    gerar_caminho_objeto,
    obter_armazenamento,
)
from conftest import PDF_MINIMO, URL_BANCO_FALSA

# Constantes do módulo (e não literais na linha que dispara a exceção): o
# format_exception imprime as linhas de código dos quadros.
URL_SUPABASE = "https://abcdefghijklmnopqrst.supabase.co"
CHAVE_SENTINELA = "chave-sentinela-0123456789abcdef"
CAMINHO = "pedidos/abc.pdf"
URL_OBJETO = f"{URL_SUPABASE}/storage/v1/object/anexos/{CAMINHO}"
MENSAGEM_ERRO_INTERNA = "mensagem-interna-que-nao-pode-ir-para-o-log"


class RespostaFalsa:
    def __init__(self, status=200, url=URL_OBJETO, corpo=b""):
        self.status = status
        self._url = url
        self._corpo = corpo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self._url

    def read(self, tamanho=-1):
        return self._corpo if tamanho < 0 else self._corpo[:tamanho]


class UrlopenFalso:
    def __init__(self, resultado):
        self.resultado = resultado
        self.chamadas = []

    def __call__(self, requisicao, timeout=None, context=None):
        self.chamadas.append({"requisicao": requisicao, "timeout": timeout, "context": context})
        if isinstance(self.resultado, BaseException):
            raise self.resultado
        return self.resultado


@pytest.fixture
def instalar_urlopen(monkeypatch):
    def instalar(resultado):
        falso = UrlopenFalso(resultado)
        monkeypatch.setattr(urllib.request, "urlopen", falso)
        return falso

    return instalar


@pytest.fixture
def armazenamento():
    return ArmazenamentoSupabase(URL_SUPABASE, SecretStr(CHAVE_SENTINELA))


def _erro_http(codigo):
    return urllib.error.HTTPError(URL_OBJETO, codigo, MENSAGEM_ERRO_INTERNA, Message(), None)


def test_enviar_monta_requisicao_com_chave_so_em_cabecalhos_nao_redirecionaveis(
    armazenamento, instalar_urlopen
):
    falso = instalar_urlopen(RespostaFalsa(status=200))

    armazenamento.enviar(CAMINHO, PDF_MINIMO, "application/pdf")

    chamada = falso.chamadas[0]
    requisicao = chamada["requisicao"]
    assert requisicao.full_url == URL_OBJETO
    assert requisicao.get_method() == "POST"
    assert requisicao.data == PDF_MINIMO
    assert requisicao.get_header("Content-type") == "application/pdf"
    assert requisicao.get_header("X-upsert") == "false"
    assert requisicao.get_header("Apikey") == CHAVE_SENTINELA
    assert requisicao.get_header("Authorization") == "Bearer " + CHAVE_SENTINELA
    assert "Apikey" not in requisicao.headers
    assert "Authorization" not in requisicao.headers
    assert "Apikey" in requisicao.unredirected_hdrs
    assert "Authorization" in requisicao.unredirected_hdrs
    assert all(CHAVE_SENTINELA not in valor for valor in requisicao.headers.values())
    assert isinstance(chamada["context"], ssl.SSLContext)
    assert chamada["timeout"] == 15


def test_baixar_devolve_os_bytes(armazenamento, instalar_urlopen):
    falso = instalar_urlopen(RespostaFalsa(corpo=PDF_MINIMO))

    assert armazenamento.baixar(CAMINHO) == PDF_MINIMO
    assert falso.chamadas[0]["requisicao"].get_method() == "GET"


def test_remover_usa_delete_e_204_e_sucesso(armazenamento, instalar_urlopen):
    falso = instalar_urlopen(RespostaFalsa(status=204))

    assert armazenamento.remover(CAMINHO) == 204
    assert falso.chamadas[0]["requisicao"].get_method() == "DELETE"


def test_remover_com_404_nao_lanca(armazenamento, instalar_urlopen):
    instalar_urlopen(_erro_http(404))

    assert armazenamento.remover(CAMINHO) == 404


@pytest.mark.parametrize("status", [302, 304])
def test_status_fora_de_2xx_da_erro(armazenamento, instalar_urlopen, status):
    instalar_urlopen(RespostaFalsa(status=status))

    with pytest.raises(ErroArmazenamento):
        armazenamento.enviar(CAMINHO, PDF_MINIMO, "application/pdf")


def test_redirecionamento_seguido_da_erro(armazenamento, instalar_urlopen):
    instalar_urlopen(RespostaFalsa(url="https://outro.exemplo.com/objeto"))

    with pytest.raises(ErroArmazenamento):
        armazenamento.baixar(CAMINHO)


def test_http_403_da_erro_com_codigo(armazenamento, instalar_urlopen):
    instalar_urlopen(_erro_http(403))

    with pytest.raises(ErroArmazenamento) as erro:
        armazenamento.enviar(CAMINHO, PDF_MINIMO, "application/pdf")

    assert str(erro.value) == "Falha no armazenamento (enviar, HTTP 403)."
    assert erro.value.codigo_http == 403


@pytest.mark.parametrize(
    "excecao",
    [
        urllib.error.URLError(ConnectionRefusedError(MENSAGEM_ERRO_INTERNA)),
        http.client.RemoteDisconnected(MENSAGEM_ERRO_INTERNA),
        TimeoutError(MENSAGEM_ERRO_INTERNA),
        ValueError(MENSAGEM_ERRO_INTERNA),
    ],
    ids=["URLError", "RemoteDisconnected", "TimeoutError", "ValueError"],
)
def test_falhas_de_rede_viram_erro_armazenamento(armazenamento, instalar_urlopen, excecao):
    instalar_urlopen(excecao)

    with pytest.raises(ErroArmazenamento) as erro:
        armazenamento.baixar(CAMINHO)

    assert str(erro.value) == "Armazenamento sem resposta (baixar)."


def test_log_registra_so_as_classes_do_url_error(armazenamento, instalar_urlopen, caplog):
    instalar_urlopen(urllib.error.URLError(ConnectionRefusedError(MENSAGEM_ERRO_INTERNA)))
    caplog.set_level(logging.WARNING)

    with pytest.raises(ErroArmazenamento):
        armazenamento.enviar(CAMINHO, PDF_MINIMO, "application/pdf")

    assert "URLError" in caplog.text
    assert "ConnectionRefusedError" in caplog.text
    assert MENSAGEM_ERRO_INTERNA not in caplog.text


@pytest.mark.parametrize(
    "excecao",
    [_erro_http(403), urllib.error.URLError(ConnectionRefusedError(MENSAGEM_ERRO_INTERNA))],
    ids=["HTTPError-403", "URLError"],
)
def test_chave_e_url_nao_vazam_no_traceback_nem_no_log(
    armazenamento, instalar_urlopen, caplog, excecao
):
    instalar_urlopen(excecao)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ErroArmazenamento) as captura:
        armazenamento.enviar(CAMINHO, PDF_MINIMO, "application/pdf")

    erro = captura.value
    texto = "".join(traceback.format_exception(erro))
    assert CHAVE_SENTINELA not in texto
    assert "supabase.co/storage" not in texto
    assert MENSAGEM_ERRO_INTERNA not in texto
    assert erro.__suppress_context__ is True

    textos_log = [caplog.text] + [logging.Formatter().format(registro) for registro in caplog.records]
    for texto_log in textos_log:
        assert CHAVE_SENTINELA not in texto_log
        assert "supabase.co/storage" not in texto_log


def test_repr_nao_expoe_a_chave(armazenamento):
    assert CHAVE_SENTINELA not in repr(armazenamento)


def test_sem_variaveis_devolve_armazenamento_nao_configurado(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)

    resultado = obter_armazenamento()

    assert isinstance(resultado, ArmazenamentoNaoConfigurado)
    with pytest.raises(ErroArmazenamento):
        resultado.enviar(CAMINHO, PDF_MINIMO, "application/pdf")


def test_com_variaveis_devolve_armazenamento_supabase(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)
    monkeypatch.setenv("SUPABASE_URL", URL_SUPABASE)
    monkeypatch.setenv("SUPABASE_CHAVE_SECRETA", CHAVE_SENTINELA)

    assert isinstance(obter_armazenamento(), ArmazenamentoSupabase)


def test_gerar_caminho_objeto():
    caminho = gerar_caminho_objeto("pdf")

    assert re.fullmatch(r"pedidos/[0-9a-f]{32}\.pdf", caminho)
    assert gerar_caminho_objeto("pdf") != caminho
