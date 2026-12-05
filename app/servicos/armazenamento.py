import http.client
import logging
import ssl
import urllib.error
import urllib.request
from functools import lru_cache
from typing import Protocol
from urllib.parse import quote
from uuid import uuid4

import certifi
from pydantic import SecretStr

from app.configuracoes import obter_configuracoes
from app.servicos import validacao_arquivo

# Regras de segurança deste módulo:
# - urlopen é chamado pelo módulo (urllib.request.urlopen), para o bloqueio de rede dos
#   testes alcançar a chamada; build_opener/OpenerDirector/install_opener não são usados.
# - A chave entra só por add_unredirected_header: o urllib copia para um redirecionamento
#   apenas requisicao.headers, nunca os unredirected_hdrs.
# - Logs e mensagens de erro levam só a operação, o código HTTP, o nome da classe da
#   exceção e o caminho do objeto (aleatório). Nunca str(erro), reason, URL, cabeçalhos
#   ou corpo da resposta.

logger = logging.getLogger(__name__)

BUCKET_ANEXOS = "anexos"
TEMPO_LIMITE_SEGUNDOS = 15


class ErroArmazenamento(Exception):
    def __init__(
        self,
        mensagem: str,
        *,
        operacao: str,
        codigo_http: int | None = None,
        classe_erro: str | None = None,
    ) -> None:
        super().__init__(mensagem)
        self.operacao = operacao
        self.codigo_http = codigo_http
        self.classe_erro = classe_erro


class Armazenamento(Protocol):
    def enviar(self, caminho: str, conteudo: bytes, tipo_mime: str) -> None: ...

    def baixar(self, caminho: str) -> bytes: ...

    def remover(self, caminho: str) -> int:
        """Devolve o código HTTP da resposta; 404 conta como sucesso (idempotente)."""
        ...


@lru_cache
def _contexto_tls() -> ssl.SSLContext:
    # certifi deixa o TLS previsível na Vercel e no Windows, sem depender do
    # repositório de certificados de cada sistema.
    return ssl.create_default_context(cafile=certifi.where())


def _erro_http(operacao: str, codigo: int) -> ErroArmazenamento:
    return ErroArmazenamento(
        f"Falha no armazenamento ({operacao}, HTTP {codigo}).",
        operacao=operacao,
        codigo_http=codigo,
    )


def _erro_sem_resposta(operacao: str, classe_erro: str) -> ErroArmazenamento:
    return ErroArmazenamento(
        f"Armazenamento sem resposta ({operacao}).",
        operacao=operacao,
        classe_erro=classe_erro,
    )


class ArmazenamentoSupabase:
    def __init__(self, url: str, chave: SecretStr, bucket: str = BUCKET_ANEXOS) -> None:
        self._url = url
        self._chave = chave
        self._bucket = bucket

    def __repr__(self) -> str:
        return f"ArmazenamentoSupabase(bucket={self._bucket!r})"

    def _montar_url_objeto(self, caminho: str) -> str:
        return f"{self._url}/storage/v1/object/{self._bucket}/{quote(caminho, safe='/')}"

    def _executar(
        self,
        operacao: str,
        metodo: str,
        caminho: str,
        *,
        dados: bytes | None = None,
        tipo_mime: str | None = None,
        aceitar_404: bool = False,
    ) -> tuple[int, bytes]:
        url_objeto = self._montar_url_objeto(caminho)
        requisicao = urllib.request.Request(url_objeto, data=dados, method=metodo)
        if tipo_mime is not None:
            requisicao.add_header("Content-Type", tipo_mime)
        requisicao.add_header("x-upsert", "false")
        chave = self._chave.get_secret_value()
        requisicao.add_unredirected_header("apikey", chave)
        requisicao.add_unredirected_header("Authorization", "Bearer " + chave)

        try:
            with urllib.request.urlopen(
                requisicao, timeout=TEMPO_LIMITE_SEGUNDOS, context=_contexto_tls()
            ) as resposta:
                codigo = resposta.status
                if not 200 <= codigo <= 299:
                    logger.warning(
                        "Armazenamento: %s respondeu HTTP %s (%s)", operacao, codigo, caminho
                    )
                    raise _erro_http(operacao, codigo)
                if resposta.geturl() != url_objeto:
                    logger.warning(
                        "Armazenamento: %s seguiu um redirecionamento (%s)", operacao, caminho
                    )
                    raise ErroArmazenamento(
                        f"Falha no armazenamento ({operacao}, redirecionamento).",
                        operacao=operacao,
                        codigo_http=codigo,
                    )
                corpo = b""
                if metodo == "GET":
                    corpo = resposta.read(validacao_arquivo.LIMITE_BYTES_ANEXO + 1)
                return codigo, corpo
        except urllib.error.HTTPError as erro:
            codigo = erro.code
            erro.close()
            if aceitar_404 and codigo == 404:
                return codigo, b""
            logger.warning("Armazenamento: %s respondeu HTTP %s (%s)", operacao, codigo, caminho)
            raise _erro_http(operacao, codigo) from None
        except urllib.error.URLError as erro:
            classe_motivo = type(erro.reason).__name__
            logger.warning(
                "Armazenamento: %s sem resposta (URLError, %s) (%s)",
                operacao,
                classe_motivo,
                caminho,
            )
            raise _erro_sem_resposta(operacao, classe_motivo) from None
        except (TimeoutError, http.client.HTTPException, ssl.SSLError, OSError, ValueError) as erro:
            classe = type(erro).__name__
            logger.warning("Armazenamento: %s sem resposta (%s) (%s)", operacao, classe, caminho)
            raise _erro_sem_resposta(operacao, classe) from None

    def enviar(self, caminho: str, conteudo: bytes, tipo_mime: str) -> None:
        self._executar("enviar", "POST", caminho, dados=conteudo, tipo_mime=tipo_mime)

    def baixar(self, caminho: str) -> bytes:
        _, corpo = self._executar("baixar", "GET", caminho)
        if len(corpo) > validacao_arquivo.LIMITE_BYTES_ANEXO:
            logger.warning("Armazenamento: baixar passou do limite de tamanho (%s)", caminho)
            raise ErroArmazenamento(
                "Falha no armazenamento (baixar, tamanho).", operacao="baixar"
            )
        return corpo

    def remover(self, caminho: str) -> int:
        codigo, _ = self._executar("remover", "DELETE", caminho, aceitar_404=True)
        return codigo


class ArmazenamentoNaoConfigurado:
    def _recusar(self, operacao: str) -> ErroArmazenamento:
        logger.warning("Armazenamento não configurado (%s)", operacao)
        return ErroArmazenamento("Armazenamento não configurado.", operacao=operacao)

    def enviar(self, caminho: str, conteudo: bytes, tipo_mime: str) -> None:
        raise self._recusar("enviar")

    def baixar(self, caminho: str) -> bytes:
        raise self._recusar("baixar")

    def remover(self, caminho: str) -> int:
        raise self._recusar("remover")


def obter_armazenamento() -> Armazenamento:
    configuracoes = obter_configuracoes()
    if configuracoes.supabase_url is None or configuracoes.supabase_chave_secreta is None:
        return ArmazenamentoNaoConfigurado()
    return ArmazenamentoSupabase(configuracoes.supabase_url, configuracoes.supabase_chave_secreta)


def gerar_caminho_objeto(extensao: str) -> str:
    # O caminho nunca deriva do nome enviado pelo usuário.
    return f"pedidos/{uuid4().hex}.{extensao}"
