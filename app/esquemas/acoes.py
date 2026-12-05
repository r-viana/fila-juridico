from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool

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
