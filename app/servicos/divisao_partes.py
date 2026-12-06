"""Divide as páginas de um PDF em partes que cabem em uma chamada à IA. Funções puras.

A divisão é determinística: cada chamada do POST extrai e divide de novo e precisa chegar às
mesmas partes.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.servicos.texto_pdf import MENSAGEM_DOCUMENTO_LONGO, DocumentoRecusado, PaginaPdf

MAXIMO_PARTES = 3
# Já com o separador que vem depois dela.
TAMANHO_SOBREPOSICAO = 500
# Vizinhança que não é enviada à IA: serve só para ver se um qualificador ("mil", "por mês")
# ficou do outro lado da borda da parte.
TAMANHO_CONTEXTO = 100
SEPARADOR = "\n"

MENSAGEM_PAGINA_GRANDE = "A página {pagina} tem texto demais para a conferência."


@dataclass(frozen=True)
class Parte:
    # Exatamente o que vai para a IA.
    texto: str
    # (posição em `texto`, número da página) de cada pedaço, em ordem.
    inicios: tuple[tuple[int, int], ...]
    # Páginas que entraram inteiras (sem contar a da sobreposição).
    paginas: tuple[int, ...]
    contexto_antes: str
    contexto_depois: str

    def pagina_na_posicao(self, posicao: int) -> int:
        pagina = self.inicios[0][1]
        for inicio, numero in self.inicios:
            if inicio > posicao:
                break
            pagina = numero
        return pagina

    def segmentos(self) -> list[tuple[int, str]]:
        """(página, texto) de cada pedaço."""
        fins = [inicio for inicio, _ in self.inicios[1:]] + [len(self.texto)]
        return [
            (pagina, self.texto[inicio:fim].rstrip(SEPARADOR))
            for (inicio, pagina), fim in zip(self.inicios, fins, strict=True)
        ]


def cauda_da_pagina(texto: str) -> str:
    """O fim da página repetido na parte seguinte. Começa depois de um espaço, para não criar
    palavra ou número cortado.
    """
    maximo = TAMANHO_SOBREPOSICAO - len(SEPARADOR)
    if len(texto) <= maximo:
        return texto
    cauda = texto[-maximo:]
    if not texto[-maximo - 1].isspace():
        posicao = next((i for i, caractere in enumerate(cauda) if caractere.isspace()), None)
        cauda = "" if posicao is None else cauda[posicao:]
    return cauda.lstrip()


def _juntar(paginas: Sequence[PaginaPdf]) -> str:
    return SEPARADOR.join(pagina.texto for pagina in paginas if pagina.texto)


def _montar_parte(
    paginas: Sequence[PaginaPdf], primeira: int, ultima: int, cauda: str
) -> Parte:
    """Parte com as páginas de índice `primeira` a `ultima` (inclusive)."""
    pedacos: list[tuple[int, str]] = []
    if cauda:
        pedacos.append((paginas[primeira - 1].numero, cauda))
    proprias = paginas[primeira : ultima + 1]
    pedacos.extend((pagina.numero, pagina.texto) for pagina in proprias if pagina.texto)

    inicios: list[tuple[int, int]] = []
    posicao = 0
    for numero, texto in pedacos:
        inicios.append((posicao, numero))
        posicao += len(texto) + len(SEPARADOR)

    anterior = _juntar(paginas[:primeira])
    if cauda:
        antes = anterior[: len(anterior) - len(cauda)][-TAMANHO_CONTEXTO:]
    else:
        antes = anterior[-TAMANHO_CONTEXTO:] + SEPARADOR if anterior else ""
    seguinte = _juntar(paginas[ultima + 1 :])[:TAMANHO_CONTEXTO]

    return Parte(
        texto=SEPARADOR.join(texto for _, texto in pedacos),
        inicios=tuple(inicios),
        paginas=tuple(pagina.numero for pagina in proprias),
        contexto_antes=antes,
        contexto_depois=SEPARADOR + seguinte if seguinte else "",
    )


def dividir_em_partes(paginas: Sequence[PaginaPdf], tamanho_parte: int) -> list[Parte]:
    """Empacota páginas inteiras em partes de até `tamanho_parte` caracteres. Nada é
    truncado: o que não cabe é recusado.
    """
    for pagina in paginas:
        if len(pagina.texto) > tamanho_parte - TAMANHO_SOBREPOSICAO:
            raise DocumentoRecusado(MENSAGEM_PAGINA_GRANDE.format(pagina=pagina.numero))

    partes: list[Parte] = []
    primeira = 0
    cauda = ""
    tamanho = 0
    tem_pagina = False
    for indice, pagina in enumerate(paginas):
        if not pagina.texto:
            continue
        acrescimo = len(pagina.texto) + (len(SEPARADOR) if tamanho else 0)
        if tem_pagina and tamanho + acrescimo > tamanho_parte:
            partes.append(_montar_parte(paginas, primeira, indice - 1, cauda))
            primeira = indice
            cauda = cauda_da_pagina(paginas[indice - 1].texto)
            tamanho = len(cauda)
            acrescimo = len(pagina.texto) + (len(SEPARADOR) if tamanho else 0)
        tamanho += acrescimo
        tem_pagina = True
    if tem_pagina:
        partes.append(_montar_parte(paginas, primeira, len(paginas) - 1, cauda))

    # Contado depois do empacotamento: o total de caracteres sozinho não diz quantas são.
    if len(partes) > MAXIMO_PARTES:
        raise DocumentoRecusado(MENSAGEM_DOCUMENTO_LONGO)
    return partes
