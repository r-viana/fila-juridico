from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.modelos import Usuario
from app.rotas.dependencias import exigir_perfil
from app.servicos import limites_ia
from app.servicos.apresentacao import eh_conta_apresentacao
from app.servicos.provedor_ia import ProvedorIA, obter_provedor_ia

roteador = APIRouter(prefix="/api", tags=["ia"])


class SituacaoIA(BaseModel):
    disponivel: bool


@roteador.get("/ia/situacao", response_model=SituacaoIA)
def consultar_situacao(
    usuario: Annotated[Usuario, Depends(exigir_perfil("solicitante", "juridico"))],
    sessao: Annotated[Session, Depends(obter_sessao)],
    provedor: Annotated[ProvedorIA, Depends(obter_provedor_ia)],
) -> SituacaoIA:
    # A conta do QR é a entrada sem senha: nunca usa IA.
    disponivel = (
        not eh_conta_apresentacao(usuario)
        and provedor.disponivel
        and limites_ia.ia_aberta(sessao)
    )
    return SituacaoIA(disponivel=disponivel)
