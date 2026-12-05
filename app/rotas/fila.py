from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.fila import RespostaFila
from app.modelos import Usuario
from app.rotas.dependencias import exigir_perfil
from app.servicos.fila import montar_fila

roteador = APIRouter(prefix="/api", tags=["fila"])


@roteador.get("/fila", response_model=RespostaFila)
def obter_fila(
    resposta: Response,
    usuario: Annotated[Usuario, Depends(exigir_perfil("juridico"))],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> RespostaFila:
    resposta.headers["Cache-Control"] = "no-store"
    return montar_fila(sessao, usuario)
