r"""422 de validação com o mesmo formato do FastAPI, mas sempre codificável.

O erro padrão devolve o que foi recebido. O JSON aceita um substituto isolado ("\ud800"),
que não existe em UTF-8: ao ecoá-lo, a resposta quebraria com 500.
"""

import re

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_PADRAO_SUBSTITUTO = re.compile("[\ud800-\udfff]")


def _trocar_substitutos(valor: object) -> object:
    if isinstance(valor, str):
        return _PADRAO_SUBSTITUTO.sub("�", valor)
    if isinstance(valor, list):
        return [_trocar_substitutos(item) for item in valor]
    if isinstance(valor, dict):
        # As chaves também: o nome de um campo desconhecido volta em "loc".
        return {
            _trocar_substitutos(chave): _trocar_substitutos(item) for chave, item in valor.items()
        }
    return valor


async def tratar_erro_de_validacao(
    _requisicao: Request, erro: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": _trocar_substitutos(jsonable_encoder(erro.errors()))},
    )
