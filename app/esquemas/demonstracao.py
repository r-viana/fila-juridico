from typing import Literal

from pydantic import BaseModel, ConfigDict


class DadosRestaurar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmacao: Literal["RESTAURAR"]


class SituacaoDemonstracao(BaseModel):
    pode_restaurar: bool


class RespostaRestauracao(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pedidos_apagados: int
    pedidos_criados: int
    usuarios_removidos: int
    objetos_removidos: int
    objetos_restantes: int
    pdf_criado: bool
