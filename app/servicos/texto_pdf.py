"""Extração do texto de um PDF, página a página, com tetos.

O PDF vem de quem abriu o pedido: é tratado como conteúdo hostil. Nenhum log ou erro leva
texto do documento, e os avisos do pypdf, que podem citá-lo, são silenciados.

Risco residual: o teto por página é medido depois da descompressão, e uma página que trave
não é interrompida. A proteção são os limites do próprio pypdf, o teto de páginas e a duração
máxima da função.
"""

import logging
from dataclasses import dataclass
from io import BytesIO
from time import monotonic

from pypdf import PdfReader

logger = logging.getLogger(__name__)
# Os loggers do pypdf são filhos deste; CRITICAL + 1 desliga todos os níveis.
logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)

MAXIMO_PAGINAS = 30
# Conteúdo descomprimido de uma página.
MAXIMO_BYTES_CONTEUDO_PAGINA = 1_000_000
TEMPO_LIMITE_EXTRACAO_SEGUNDOS = 20
# Abaixo disso a página conta como "sem texto suficiente".
MINIMO_CARACTERES_PAGINA = 200

MENSAGEM_ILEGIVEL = "Não foi possível ler este PDF."
MENSAGEM_PROTEGIDO = "O PDF está protegido por senha ou criptografia e não pode ser conferido."
MENSAGEM_PAGINAS_DEMAIS = (
    f"O PDF tem mais de {MAXIMO_PAGINAS} páginas e não pode ser conferido."
)
MENSAGEM_DIGITALIZADO = "O PDF parece digitalizado: não há texto suficiente para conferir."
MENSAGEM_PAGINA_COMPLEXA = "A página {pagina} é complexa demais para ser lida."
MENSAGEM_DEMORA = "A leitura do PDF demorou demais."
MENSAGEM_DOCUMENTO_LONGO = "O documento é longo demais para a conferência."


class DocumentoRecusado(Exception):
    """O PDF não pode ser conferido. A mensagem pode ser mostrada à pessoa."""

    def __init__(self, mensagem: str) -> None:
        super().__init__("documento recusado")
        self.mensagem = mensagem


@dataclass(frozen=True)
class PaginaPdf:
    numero: int
    texto: str


@dataclass(frozen=True)
class TextoPdf:
    paginas: tuple[PaginaPdf, ...]
    paginas_sem_texto: tuple[int, ...]


def _limpar(texto: str) -> str:
    # Caractere nulo e substituto isolado não podem ser gravados nem enviados em UTF-8.
    return "".join(
        caractere
        for caractere in texto
        if caractere != "\x00" and not "\ud800" <= caractere <= "\udfff"
    ).strip()


def _conferir_tempo(inicio: float) -> None:
    if monotonic() - inicio > TEMPO_LIMITE_EXTRACAO_SEGUNDOS:
        raise DocumentoRecusado(MENSAGEM_DEMORA)


def _extrair(conteudo: bytes, maximo_caracteres: int) -> list[PaginaPdf]:
    inicio = monotonic()
    leitor = PdfReader(BytesIO(conteudo))
    if leitor.is_encrypted:
        raise DocumentoRecusado(MENSAGEM_PROTEGIDO)
    if len(leitor.pages) > MAXIMO_PAGINAS:
        raise DocumentoRecusado(MENSAGEM_PAGINAS_DEMAIS)

    paginas: list[PaginaPdf] = []
    total = 0
    for numero, pagina in enumerate(leitor.pages, start=1):
        _conferir_tempo(inicio)
        fluxo = pagina.get_contents()
        if fluxo is not None and len(fluxo.get_data()) > MAXIMO_BYTES_CONTEUDO_PAGINA:
            raise DocumentoRecusado(MENSAGEM_PAGINA_COMPLEXA.format(pagina=numero))
        texto = _limpar(pagina.extract_text())
        total += len(texto)
        # Para assim que não cabe mais: a mensagem não informa o tamanho do documento.
        if total > maximo_caracteres:
            raise DocumentoRecusado(MENSAGEM_DOCUMENTO_LONGO)
        paginas.append(PaginaPdf(numero, texto))
    _conferir_tempo(inicio)
    return paginas


def extrair_texto(conteudo: bytes, maximo_caracteres: int) -> TextoPdf:
    """`maximo_caracteres` é o que cabe em todas as partes juntas."""
    try:
        paginas = _extrair(conteudo, maximo_caracteres)
    except DocumentoRecusado:
        raise
    # Qualquer falha do pypdf (inclusive RecursionError, MemoryError ou dependência de
    # criptografia ausente) vira "ilegível"; só a classe vai para o log.
    except Exception as erro:
        logger.warning("PDF ilegível (%s)", type(erro).__name__)
        raise DocumentoRecusado(MENSAGEM_ILEGIVEL) from None

    if not paginas:
        raise DocumentoRecusado(MENSAGEM_ILEGIVEL)
    sem_texto = tuple(
        pagina.numero for pagina in paginas if len(pagina.texto) < MINIMO_CARACTERES_PAGINA
    )
    if len(sem_texto) == len(paginas):
        raise DocumentoRecusado(MENSAGEM_DIGITALIZADO)
    return TextoPdf(paginas=tuple(paginas), paginas_sem_texto=sem_texto)
