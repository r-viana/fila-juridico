"""Cliente da Groq para saída estruturada.

Regras de segurança deste módulo (as mesmas de armazenamento.py, mais as da IA):
- urlopen é chamado pelo módulo (urllib.request.urlopen), para o bloqueio de rede dos
  testes alcançar a chamada.
- A chave entra só por add_unredirected_header.
- Logs e erros levam só a operação, o código HTTP e o nome da classe da exceção. Nunca
  str(erro), corpo da resposta, texto enviado ou trechos: por isso todo erro é convertido
  com `from None`.
- Sem repetição automática, streaming ou ferramentas.
"""

import http.client
import json
import logging
import math
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import certifi
from pydantic import BaseModel, ConfigDict, SecretStr

from app.configuracoes import obter_configuracoes

logger = logging.getLogger(__name__)

MODELO = "openai/gpt-oss-120b"
URL_CHAT = "https://api.groq.com/openai/v1/chat/completions"
ESFORCO_RACIOCINIO = "low"
AGENTE_USUARIO = "cliente-http/1.0"
# Vale para cada operação de socket, não para a chamada inteira.
TEMPO_LIMITE_SEGUNDOS = 30
LIMITE_BYTES_RESPOSTA = 200_000

ESPERA_PADRAO_429_SEGUNDOS = 60
ESPERA_MAXIMA_429_SEGUNDOS = 86_400

MOTIVO_TERMINO_NORMAL = "stop"
MOTIVOS_TERMINO_CONHECIDOS = (MOTIVO_TERMINO_NORMAL, "length", "tool_calls", "function_call")


class RespostaEstrita(BaseModel):
    """Base de todo modelo de resposta da IA, inclusive os aninhados.

    O esquema enviado é gerado do próprio modelo. O modo estrito exige todos os campos
    obrigatórios: não declarar valor padrão (opcional é `tipo | None`, sem `= None`).
    """

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


@dataclass(frozen=True)
class Consumo:
    entrada: int
    # Já inclui o raciocínio.
    saida: int
    raciocinio: int | None

    @property
    def total(self) -> int:
        return self.entrada + self.saida


@dataclass(frozen=True)
class RespostaIA[Modelo: RespostaEstrita]:
    dados: Modelo
    consumo: Consumo | None
    motivo_termino: str


class ErroIA(Exception):
    """Uma subclasse para cada linha da tabela de erros do plano."""

    def __init__(
        self,
        *,
        codigo_http: int | None = None,
        classe_erro: str | None = None,
        consumo: Consumo | None = None,
        motivo_termino: str | None = None,
        aguardar_segundos: int | None = None,
    ) -> None:
        super().__init__(type(self).__name__)
        self.codigo_http = codigo_http
        self.classe_erro = classe_erro
        self.consumo = consumo
        self.motivo_termino = motivo_termino
        self.aguardar_segundos = aguardar_segundos

    def tokens_a_registrar(self, reserva: int) -> int:
        """Quanto fica em usos_ia depois desta falha."""
        return 0


class IANaoConfigurada(ErroIA):
    pass


class ChaveOuModeloRecusado(ErroIA):
    """401, 403 ou 404."""


class EsquemaRecusado(ErroIA):
    """400."""


class ConteudoGrandeDemais(ErroIA):
    """413."""


class LimiteDoProvedor(ErroIA):
    """429."""


class RespostaInutilizavel(ErroIA):
    """Resposta cortada, inválida ou fora do esquema."""

    def tokens_a_registrar(self, reserva: int) -> int:
        return reserva if self.consumo is None else self.consumo.total


class ProvedorInstavel(ErroIA):
    """5xx, timeout, rede ou redirecionamento: não há como saber o que foi consumido."""

    def tokens_a_registrar(self, reserva: int) -> int:
        return reserva


class ProvedorIA(Protocol):
    disponivel: bool

    def gerar[Modelo: RespostaEstrita](
        self,
        *,
        operacao: str,
        instrucoes: str,
        texto: str,
        modelo_resposta: type[Modelo],
        max_saida: int,
    ) -> RespostaIA[Modelo]:
        """`operacao` nomeia o esquema e os logs: só letras, números, _ e -."""
        ...


def montar_esquema(modelo_resposta: type[RespostaEstrita]) -> dict:
    return modelo_resposta.model_json_schema()


def serializar_esquema(modelo_resposta: type[RespostaEstrita]) -> str:
    """Texto do esquema usado na estimativa de tokens."""
    return json.dumps(
        montar_esquema(modelo_resposta), ensure_ascii=False, separators=(",", ":")
    )


def _montar_corpo(
    operacao: str,
    instrucoes: str,
    texto: str,
    modelo_resposta: type[RespostaEstrita],
    max_saida: int,
) -> bytes:
    # Único lugar com os nomes de parâmetros da API. Conferidos em
    # console.groq.com/docs/api-reference e /docs/reasoning.
    corpo = {
        "model": MODELO,
        "messages": [
            {"role": "system", "content": instrucoes},
            {"role": "user", "content": texto},
        ],
        "reasoning_effort": ESFORCO_RACIOCINIO,
        # Teto de saída. O orçamento conta o raciocínio dentro dele.
        "max_completion_tokens": max_saida,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": operacao,
                "strict": True,
                "schema": montar_esquema(modelo_resposta),
            },
        },
        "stream": False,
    }
    # ensure_ascii (padrão): um substituto isolado no texto não quebra a codificação.
    return json.dumps(corpo).encode("ascii")


@lru_cache
def _contexto_tls() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


def _ler_espera(cabecalhos) -> int:
    try:
        segundos = math.ceil(float(cabecalhos.get("retry-after")))
        return min(max(segundos, 1), ESPERA_MAXIMA_429_SEGUNDOS)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return ESPERA_PADRAO_429_SEGUNDOS


def _erro_por_codigo(codigo: int, cabecalhos) -> ErroIA:
    if codigo in (401, 403, 404):
        return ChaveOuModeloRecusado(codigo_http=codigo)
    if codigo == 400:
        return EsquemaRecusado(codigo_http=codigo)
    if codigo == 413:
        return ConteudoGrandeDemais(codigo_http=codigo)
    if codigo == 429:
        return LimiteDoProvedor(codigo_http=codigo, aguardar_segundos=_ler_espera(cabecalhos))
    # 5xx, redirecionamento e códigos fora da tabela: na dúvida, a reserva é mantida.
    return ProvedorInstavel(codigo_http=codigo)


def _ler_contagem(valor: object) -> int:
    if type(valor) is not int or valor < 0:
        raise ValueError("contagem inválida")
    return valor


def _ler_consumo(envelope: object) -> Consumo | None:
    try:
        uso = envelope["usage"]
        detalhes = uso.get("completion_tokens_details")
        raciocinio = None
        if isinstance(detalhes, dict) and detalhes.get("reasoning_tokens") is not None:
            raciocinio = _ler_contagem(detalhes["reasoning_tokens"])
        return Consumo(
            entrada=_ler_contagem(uso["prompt_tokens"]),
            saida=_ler_contagem(uso["completion_tokens"]),
            raciocinio=raciocinio,
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _recusar_caracteres_invalidos(valor: object) -> None:
    # O PostgreSQL não grava o caractere nulo, e um substituto isolado não vira UTF-8.
    if isinstance(valor, str):
        if any(caractere == "\x00" or "\ud800" <= caractere <= "\udfff" for caractere in valor):
            raise ValueError("caractere não permitido")
    elif isinstance(valor, dict):
        for chave, item in valor.items():
            _recusar_caracteres_invalidos(chave)
            _recusar_caracteres_invalidos(item)
    elif isinstance(valor, list):
        for item in valor:
            _recusar_caracteres_invalidos(item)


_ERROS_DE_CONTEUDO = (
    AttributeError,
    IndexError,
    KeyError,
    RecursionError,
    TypeError,
    ValueError,
)


def _interpretar[Modelo: RespostaEstrita](
    operacao: str, bruto: bytes, modelo_resposta: type[Modelo]
) -> RespostaIA[Modelo]:
    consumo: Consumo | None = None
    motivo: str | None = None
    try:
        envelope = json.loads(bruto)
        consumo = _ler_consumo(envelope)
        escolha = envelope["choices"][0]
        recebido = escolha.get("finish_reason")
        motivo = recebido if recebido in MOTIVOS_TERMINO_CONHECIDOS else "desconhecido"
        if motivo != MOTIVO_TERMINO_NORMAL:
            raise ValueError("resposta incompleta")
        conteudo = escolha["message"]["content"]
        _recusar_caracteres_invalidos(json.loads(conteudo))
        dados = modelo_resposta.model_validate_json(conteudo, strict=True)
    except _ERROS_DE_CONTEUDO as erro:
        classe = type(erro).__name__
        logger.warning("IA: %s com resposta inutilizável (%s)", operacao, classe)
        raise RespostaInutilizavel(
            classe_erro=classe, consumo=consumo, motivo_termino=motivo
        ) from None
    return RespostaIA(dados=dados, consumo=consumo, motivo_termino=motivo)


class ProvedorGroq:
    disponivel = True

    def __init__(self, chave: SecretStr) -> None:
        self._chave = chave

    def __repr__(self) -> str:
        return f"ProvedorGroq(modelo={MODELO!r})"

    def _enviar(self, operacao: str, corpo: bytes) -> bytes:
        requisicao = urllib.request.Request(URL_CHAT, data=corpo, method="POST")
        requisicao.add_header("Content-Type", "application/json")
        requisicao.add_header("User-Agent", AGENTE_USUARIO)
        requisicao.add_unredirected_header(
            "Authorization", "Bearer " + self._chave.get_secret_value()
        )

        try:
            with urllib.request.urlopen(
                requisicao, timeout=TEMPO_LIMITE_SEGUNDOS, context=_contexto_tls()
            ) as resposta:
                codigo = resposta.status
                if resposta.geturl() != URL_CHAT:
                    logger.warning("IA: %s seguiu um redirecionamento", operacao)
                    raise ProvedorInstavel(codigo_http=codigo)
                if not 200 <= codigo <= 299:
                    logger.warning("IA: %s respondeu HTTP %s", operacao, codigo)
                    raise _erro_por_codigo(codigo, resposta.headers)
                bruto = resposta.read(LIMITE_BYTES_RESPOSTA + 1)
        except urllib.error.HTTPError as erro:
            codigo = erro.code
            # Um erro vindo do destino de um redirecionamento não diz nada sobre a chave.
            redirecionado = erro.geturl() != URL_CHAT
            cabecalhos = erro.headers
            erro.close()
            logger.warning("IA: %s respondeu HTTP %s", operacao, codigo)
            if redirecionado:
                raise ProvedorInstavel(codigo_http=codigo) from None
            raise _erro_por_codigo(codigo, cabecalhos) from None
        except urllib.error.URLError as erro:
            classe = type(erro.reason).__name__
            logger.warning("IA: %s sem resposta (URLError, %s)", operacao, classe)
            raise ProvedorInstavel(classe_erro=classe) from None
        # ValueError: o http.client pode citar o valor do cabeçalho (a chave) no erro.
        except (TimeoutError, http.client.HTTPException, ssl.SSLError, OSError, ValueError) as erro:
            classe = type(erro).__name__
            logger.warning("IA: %s sem resposta (%s)", operacao, classe)
            raise ProvedorInstavel(classe_erro=classe) from None

        if len(bruto) > LIMITE_BYTES_RESPOSTA:
            logger.warning("IA: %s passou do limite de tamanho", operacao)
            raise RespostaInutilizavel()
        return bruto

    def gerar[Modelo: RespostaEstrita](
        self,
        *,
        operacao: str,
        instrucoes: str,
        texto: str,
        modelo_resposta: type[Modelo],
        max_saida: int,
    ) -> RespostaIA[Modelo]:
        corpo = _montar_corpo(operacao, instrucoes, texto, modelo_resposta, max_saida)
        return _interpretar(operacao, self._enviar(operacao, corpo), modelo_resposta)


class ProvedorNaoConfigurado:
    disponivel = False

    def gerar[Modelo: RespostaEstrita](
        self,
        *,
        operacao: str,
        instrucoes: str,
        texto: str,
        modelo_resposta: type[Modelo],
        max_saida: int,
    ) -> RespostaIA[Modelo]:
        logger.warning("IA não configurada (%s)", operacao)
        raise IANaoConfigurada()


def obter_provedor_ia() -> ProvedorIA:
    chave = obter_configuracoes().groq_api_key
    if chave is None:
        return ProvedorNaoConfigurado()
    return ProvedorGroq(chave)
