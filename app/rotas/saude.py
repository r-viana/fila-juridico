from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.servicos.saude import verificar_banco

roteador = APIRouter(prefix="/api", tags=["saúde"])


class RespostaSaude(BaseModel):
    status: Literal["ok", "erro"]
    banco: Literal["conectado", "indisponivel"]


@roteador.get(
    "/saude",
    response_model=RespostaSaude,
    responses={503: {"model": RespostaSaude}},
)
def consultar_saude(sessao: Annotated[Session, Depends(obter_sessao)]):
    if verificar_banco(sessao):
        return RespostaSaude(status="ok", banco="conectado")
    # Resposta genérica: nenhum detalhe da exceção vai para o cliente, só para o log.
    return JSONResponse(
        status_code=503,
        content=RespostaSaude(status="erro", banco="indisponivel").model_dump(),
    )
