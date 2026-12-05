from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.dominio_pedidos import AjusteNovo

# Só forma e tipo. Os textos têm padrão vazio de propósito: a falta deles é recusada em
# app/servicos/acoes.py, com o 422 no formato {mensagem, erros}.


class DadosAssumir(BaseModel):
    model_config = ConfigDict(extra="forbid")

    de_outro: StrictBool


class DadosMudancaStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["em_analise", "aguardando_solicitante", "concluida"]
    mensagem: str = ""


class DadosAjustePrioridade(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ajuste: AjusteNovo
    motivo: str = ""


class DadosCancelamento(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mensagem: str = ""


class DadosComentario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mensagem: str = ""


class DadosVisto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # O maior id de evento que a tela mostrou. O teto é o do INTEGER do PostgreSQL.
    ultimo_evento_id: StrictInt = Field(ge=1, le=2147483647)
