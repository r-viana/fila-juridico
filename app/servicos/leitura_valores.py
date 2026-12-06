"""Leitura de quantia, vigência, data, CNPJ e nome a partir de um trecho verificado. Funções
puras.

Na dúvida, nada é lido: um campo vazio a pessoa preenche; um valor errado pode passar.
"""

import re
import unicodedata
from datetime import date
from decimal import Decimal
from typing import Literal

from app.tipos_demanda import FaixaValor

LIMITE_FAIXA_BAIXA = Decimal("100000")
LIMITE_FAIXA_MEDIA = Decimal("1000000")

# Quanto do texto é olhado de cada lado de um trecho, em caracteres.
_JANELA = 60
_FIM_DE_FRASE = re.compile(r"[.!?;](?=\s)|\n\s*\n")
_HIFENIZACAO = re.compile(r"(?<=[^\W\d_])-[ \t]*\r?\n\s*(?=[^\W\d_])")

# Os padrões abaixo valem sobre o texto simplificado (sem acentos e em minúsculas).
# "a.m" sem o último ponto: ele é cortado quando parece fim de frase.
_PERIODICO = r"(?:\bmensa(?:l|is)\w*|\bpor\s+mes\b|\bao\s+mes\b|/\s*mes\b|\ba\.m\b|\bparcela\w*)"
_ESCALA = r"(?:milhao|milhoes|mil|mi|bilhao|bilhoes|bi)\b"
_FATORES = {
    "mil": Decimal(1_000),
    "mi": Decimal(1_000_000),
    "milhao": Decimal(1_000_000),
    "milhoes": Decimal(1_000_000),
    "bi": Decimal(1_000_000_000),
    "bilhao": Decimal(1_000_000_000),
    "bilhoes": Decimal(1_000_000_000),
}
# "mil e quinhentos", "milhão e meio": o resto do valor está escrito por extenso.
_COMPLEMENTO_POR_EXTENSO = (
    r"e\s+(?:meio|meia|cem|cento|duzent|trezent|quatrocent|quinhent|seiscent|setecent|"
    r"oitocent|novecent|vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa)"
)
# Trecho com algum destes não vira faixa: periódico, percentual, outra moeda ou só um piso.
_QUANTIA_RECUSADA = re.compile(
    _PERIODICO + r"|%|\bpor\s+cento\b|us\$|\busd\b|\beur\b|€|\bdolar|\beuro|"
    r"\bacima\s+de\b|\bmais\s+de\b|\bsuperior\s+a\b|\ba\s+partir\s+de\b|"
    r"\bpelo\s+menos\b|\bno\s+minimo\b"
)
_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")

_POR_ANO = r"(?:\b(?:por|ao|a\s+cada|cada)\s+(?:ano|exercicio)\b|/\s*ano\b|\ba\.a\b)"
_ANUAL = r"\b(?:anua(?:l|is)\w*|anuidades?)\b"
_PERIODO_ANUAL = re.compile(rf"{_ANUAL}|{_POR_ANO}")
# O que é anual aqui não é o valor: "reajuste de 5% ao ano", "vigência anual".
_ANUAL_DE_OUTRA_COISA = re.compile(
    r"\b(?:reajust|renova|correc|corrigid|revis)\w*"
    r"(?:\s+(?:e|de|sera|automatic\w+|\d+(?:,\d+)?\s*%))*"
    rf"\s+(?:{_ANUAL}|{_POR_ANO})"
    rf"|\b(?:contrato|vigencia|prazo)\s+{_ANUAL}"
)

_QUALIFICADOR_PERIODICO = re.compile(_PERIODICO)
_QUALIFICADOR_DEPOIS = re.compile(
    r"^[\s\"')\]]*(?:\([^)]*\)\s*)?"
    rf"(?:{_ESCALA}|%|por\s+cento\b|{_COMPLEMENTO_POR_EXTENSO}|e\s+\d+\s*mil\b)"
)
_QUALIFICADOR_ANTES = re.compile(
    r"(?:(?:%|\bpor\s+cento)\s*(?:de|do|da|sobre)?|\b(?:mil|milhao|milhoes|bilhao|bilhoes)(?:\s+e)?)"
    r"\s*(?:r\$)?\s*$"
)

_UNIDADE_TEMPO = r"(?:dias?|semanas?|meses|mes|anos?)\b"

_DURACAO = re.compile(
    rf"(?<![\d.,])(\d{{1,4}})(?:\s*\))?\s*(?:\([^)]*\)\s*)?({_UNIDADE_TEMPO})"
)
_INDETERMINADO = re.compile(r"\bindeterminad[oa]\b")
# "1 ano e seis meses": a segunda parte do prazo, mesmo escrita por extenso.
_DURACAO_COMPOSTA = re.compile(
    r"\be\s+mei[oa]\b|\b(?:anos?|meses|mes)\s+e\s+(?:\w+\s+){0,3}(?:\([^)]*\)\s*)?"
    r"(?:meses|mes|dias?|semanas?)\b"
)
VIGENCIA_INDETERMINADA = "indeterminado"

_MESES = (
    "janeiro",
    "fevereiro",
    "marco",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
_DATA_NUMERICA = re.compile(r"(?<!\d)(\d{1,2})([/.-])(\d{1,2})\2(\d{4})(?!\d)")
_DATA_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_DATA_POR_EXTENSO = re.compile(
    rf"(?<!\d)(\d{{1,2}})o?\s*(?:de\s+)?\b({'|'.join(_MESES)})\b\s*(?:de\s+)?(\d{{4}})(?!\d)"
)

# 14 dígitos corridos ou o formato pontuado, que também pode ser alfanumérico.
_CNPJ = re.compile(
    r"(?<![A-Za-z0-9])(?<![0-9][./-])"
    r"(?:\d{14}|[A-Za-z0-9]{2}\.[A-Za-z0-9]{3}\.[A-Za-z0-9]{3}/[A-Za-z0-9]{4}-\d{2})"
    r"(?![A-Za-z0-9])(?![./-]\d)"
)


def _simplificar(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", _HIFENIZACAO.sub("", texto))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def _vizinhanca(texto: str, inicio: int, fim: int) -> tuple[str, str]:
    """O que vem logo antes e logo depois do intervalo, sem passar do fim da frase."""
    antes = _FIM_DE_FRASE.split(texto[max(0, inicio - _JANELA) : inicio])[-1]
    depois = _FIM_DE_FRASE.split(texto[fim : fim + _JANELA])[0]
    return _simplificar(antes), _simplificar(depois)


# ---------------------------------------------------------------- quantia
# `aceita_anual` vem do tipo de demanda (faixa_valor_anual). Onde se pede o total, um valor
# por ano não serve.


def _fala_de_valor_anual(simplificado: str) -> bool:
    return _PERIODO_ANUAL.search(_ANUAL_DE_OUTRA_COISA.sub(" ", simplificado)) is not None


def quantia_tem_qualificador_cortado(
    texto: str, inicio: int, fim: int, *, aceita_anual: bool = False
) -> bool:
    """O texto original, ao redor do trecho, muda o sentido do número que ficou nele?"""
    antes, depois = _vizinhanca(texto, inicio, fim)
    # Junto com o trecho: a expressão pode ter sido partida pela borda dele.
    if not aceita_anual and _fala_de_valor_anual(
        antes + _simplificar(texto[inicio:fim]) + depois
    ):
        return True
    return bool(
        _QUALIFICADOR_DEPOIS.search(depois)
        or _QUALIFICADOR_PERIODICO.search(depois)
        or _QUALIFICADOR_PERIODICO.search(antes)
        or _QUALIFICADOR_ANTES.search(antes)
    )


def ler_quantia(trecho: str, *, aceita_anual: bool = False) -> Decimal | None:
    """Quantia em reais; None se for mensal, percentual, ambígua ou ilegível, ou anual
    quando se espera o total.
    """
    simplificado = _simplificar(trecho)
    if _QUANTIA_RECUSADA.search(simplificado):
        return None
    if not aceita_anual and _fala_de_valor_anual(simplificado):
        return None
    numeros = list(_NUMERO.finditer(simplificado))
    if len(numeros) != 1:
        return None
    numero = numeros[0].group()
    resto = simplificado[numeros[0].end() :]

    escala = re.match(rf"\s*({_ESCALA})", resto)
    if escala is not None:
        resto = resto[escala.end() :]
    elif resto[:1].isalpha():
        return None
    if re.match(rf"\s*{_COMPLEMENTO_POR_EXTENSO}", resto):
        return None

    # Sem escala, no máximo dois decimais; ponto só como separador de milhar.
    decimais = r"(?:,\d+)?" if escala is not None else r"(?:,\d{1,2})?"
    if re.fullmatch(rf"(?:\d{{1,3}}(?:\.\d{{3}})+|\d+){decimais}", numero) is None:
        return None
    # Um número solto ("24", "2027") não é necessariamente dinheiro.
    eh_dinheiro = (
        escala is not None
        or re.search(r"r\$|\breais\b|\breal\b", simplificado) is not None
        or re.search(r",\d{2}$", numero) is not None
    )
    if not eh_dinheiro:
        return None

    quantia = Decimal(numero.replace(".", "").replace(",", "."))
    if escala is not None:
        quantia *= _FATORES[escala.group(1)]
    return quantia if quantia > 0 else None


def faixa_da_quantia(quantia: Decimal) -> FaixaValor:
    if quantia <= LIMITE_FAIXA_BAIXA:
        return "ate_100_mil"
    if quantia <= LIMITE_FAIXA_MEDIA:
        return "de_100_mil_a_1_milhao"
    return "acima_1_milhao"


# ---------------------------------------------------------------- vigência


def vigencia_tem_qualificador_cortado(texto: str, inicio: int, fim: int) -> bool:
    """Ficou de fora a unidade do número, ou uma parte do prazo ("1 ano e 6 meses")?"""
    trecho = _simplificar(texto[inicio:fim]).strip()
    antes, depois = _vizinhanca(texto, inicio, fim)

    if trecho.endswith(tuple("0123456789)")) and re.match(
        rf"\s*(?:\([^)]*\)\s*)?{_UNIDADE_TEMPO}", depois
    ):
        return True
    if re.match(_UNIDADE_TEMPO, trecho) and re.search(r"[\d)]\s*$", antes):
        return True
    if re.match(rf"\s*e\s+(?:meio\b|meia\b|\d+\s*(?:\([^)]*\)\s*)?{_UNIDADE_TEMPO})", depois):
        return True
    return re.search(rf"\d\s*(?:\([^)]*\)\s*)?{_UNIDADE_TEMPO}\s+e\s*$", antes) is not None


def ler_vigencia(trecho: str) -> int | Literal["indeterminado"] | None:
    """Prazo em meses (de um número em algarismos, em meses ou anos) ou "indeterminado".
    None se for ambíguo, ilegível ou em outra unidade.
    """
    simplificado = _simplificar(trecho)
    duracoes = _DURACAO.findall(simplificado)
    if _INDETERMINADO.search(simplificado):
        return None if duracoes else VIGENCIA_INDETERMINADA
    if len(duracoes) != 1 or _DURACAO_COMPOSTA.search(simplificado):
        return None
    numero, unidade = duracoes[0]
    meses = int(numero)
    if unidade.startswith("ano"):
        meses *= 12
    elif not unidade.startswith("mes"):
        return None
    return meses if meses > 0 else None


# ---------------------------------------------------------------- nome

_SOCIEDADE_ANONIMA = re.compile(r"\bs\s*[./]\s*a\b\.?|\bsociedade\s+anonima\b")


def normalizar_razao_social(nome: str) -> str:
    """Forma de comparação: sem acentos, caixa e pontuação; "Limitada" e "Sociedade Anônima"
    como "ltda" e "sa".
    """
    simplificado = _SOCIEDADE_ANONIMA.sub(" sa ", _simplificar(nome))
    simplificado = re.sub(r"\blimitada\b", "ltda", simplificado)
    return " ".join(re.findall(r"[^\W_]+", simplificado))


# ---------------------------------------------------------------- data


def ler_data(trecho: str) -> date | None:
    """Uma data com dia, mês e ano. Qualquer outro número no trecho a torna ambígua."""
    simplificado = _simplificar(trecho)
    achados: list[tuple[int, int, int]] = []

    def guardar(ano: str, mes: int | str, dia: str) -> str:
        achados.append((int(ano), int(mes), int(dia)))
        return " "

    resto = _DATA_NUMERICA.sub(lambda m: guardar(m[4], m[3], m[1]), simplificado)
    resto = _DATA_ISO.sub(lambda m: guardar(m[1], m[2], m[3]), resto)
    resto = _DATA_POR_EXTENSO.sub(
        lambda m: guardar(m[3], _MESES.index(m[2]) + 1, m[1]), resto
    )
    if len(achados) != 1 or re.search(r"\d", resto):
        return None
    try:
        return date(*achados[0])
    except ValueError:
        return None


# ---------------------------------------------------------------- CNPJ


def achar_cnpjs(texto: str) -> list[str]:
    """CNPJs presentes no texto, como escritos."""
    return _CNPJ.findall(texto)
