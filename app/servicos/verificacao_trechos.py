"""Confere se um trecho citado pela IA existe mesmo no texto enviado. Funções puras.

A busca ignora caixa, tipo de aspas e de hífen, hifenização de fim de linha e espaços, mas
devolve posições do texto original: o valor aproveitado sai sempre dele, nunca da versão
normalizada. Um trecho não pode começar nem terminar no meio de palavra ou número.
"""

import unicodedata
from dataclasses import dataclass

_TROCAS = str.maketrans(
    {
        **dict.fromkeys("“”„‟«»″", '"'),
        **dict.fromkeys("‘’‚‛′´`", "'"),
        **dict.fromkeys("‐‑‒–—―−", "-"),
    }
)
# Invisíveis que só servem à quebra de linha ou à composição: não separam palavras.
_INVISIVEIS = frozenset("­​‌‍⁠﻿")
_HIFENS_DE_QUEBRA = frozenset("-‐‑")
_QUEBRAS_DE_LINHA = frozenset("\n\r\v\f  ")


@dataclass(frozen=True)
class Intervalo:
    inicio: int
    fim: int


@dataclass(frozen=True)
class _Unidade:
    """Um caractere normalizado e o pedaço do original de onde veio."""

    caractere: str
    inicio: int
    fim: int


def _eh_marca(caractere: str) -> bool:
    return unicodedata.category(caractere).startswith("M")


def _eh_de_palavra(caractere: str) -> bool:
    return caractere.isalnum() or _eh_marca(caractere)


def _fim_da_hifenizacao(texto: str, posicao: int) -> int | None:
    """Se há em `posicao` um hífen que parte uma palavra no fim da linha, devolve onde a
    palavra continua.
    """
    if texto[posicao] not in _HIFENS_DE_QUEBRA:
        return None
    if posicao == 0 or not texto[posicao - 1].isalpha():
        return None
    seguinte = posicao + 1
    quebrou = False
    while seguinte < len(texto) and texto[seguinte].isspace():
        quebrou = quebrou or texto[seguinte] in _QUEBRAS_DE_LINHA
        seguinte += 1
    if not quebrou or seguinte == len(texto) or not texto[seguinte].isalpha():
        return None
    return seguinte


def _decompor(texto: str) -> list[_Unidade]:
    unidades: list[_Unidade] = []
    posicao = 0
    while posicao < len(texto):
        continuacao = _fim_da_hifenizacao(texto, posicao)
        if continuacao is not None:
            posicao = continuacao
            continue
        if texto[posicao] in _INVISIVEIS:
            posicao += 1
            continue
        # A letra e os acentos soltos que a seguem são normalizados juntos (texto de PDF).
        fim = posicao + 1
        while fim < len(texto) and _eh_marca(texto[fim]):
            fim += 1
        normalizado = unicodedata.normalize("NFKC", texto[posicao:fim]).casefold()
        for caractere in normalizado.translate(_TROCAS):
            unidades.append(_Unidade(caractere, posicao, fim))
        posicao = fim
    return unidades


def _dentro_de_token(unidades: list[_Unidade], corte: int) -> bool:
    """Um corte antes de unidades[corte] partiria uma palavra ou um número?"""

    def caractere(indice: int) -> str:
        return unidades[indice].caractere if 0 <= indice < len(unidades) else " "

    antes, depois = caractere(corte - 1), caractere(corte)
    if _eh_de_palavra(antes) and _eh_de_palavra(depois):
        return True
    # "." e "," entre dígitos fazem parte do número.
    if depois.isdigit() and antes in ".," and caractere(corte - 2).isdigit():
        return True
    return antes.isdigit() and depois in ".," and caractere(corte + 1).isdigit()


def localizar_trecho(texto: str, trecho: str) -> list[Intervalo]:
    """Todas as ocorrências válidas do trecho, como posições do texto original."""
    procurado = "".join(
        unidade.caractere for unidade in _decompor(trecho) if not unidade.caractere.isspace()
    )
    if not procurado:
        return []
    unidades = _decompor(texto)
    visiveis = [indice for indice, item in enumerate(unidades) if not item.caractere.isspace()]
    corrido = "".join(unidades[indice].caractere for indice in visiveis)

    intervalos: list[Intervalo] = []
    achado = corrido.find(procurado)
    while achado != -1:
        primeira = visiveis[achado]
        ultima = visiveis[achado + len(procurado) - 1]
        if not _dentro_de_token(unidades, primeira) and not _dentro_de_token(unidades, ultima + 1):
            intervalos.append(Intervalo(unidades[primeira].inicio, unidades[ultima].fim))
        achado = corrido.find(procurado, achado + 1)
    return intervalos
