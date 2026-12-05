from datetime import date

from pydantic import BaseModel

from app.dominio_pedidos import StatusPedido
from app.esquemas.pedidos import AjustePublico


class CartaoFila(BaseModel):
    id: int
    titulo: str
    tipo_rotulo: str
    status: StatusPedido
    solicitante_nome: str
    solicitante_area: str | None
    responsavel_nome: str | None
    sou_responsavel: bool
    data_limite: date
    dias_para_vencer: int
    faixa: str
    vence_na_semana: bool
    prazo_curto: bool
    faixa_valor_rotulo: str | None
    pontos: int
    motivos: list[str]
    dias_parado: int
    ajuste: AjustePublico | None


class SecaoFila(BaseModel):
    codigo: str
    titulo: str
    pedidos: list[CartaoFila]


class ContadoresFila(BaseModel):
    # Os quatro primeiros contam só os ativos (sem os que aguardam o solicitante).
    vencidos: int
    vencem_hoje: int
    vencem_na_semana: int
    na_fila: int
    aguardando: int
    aguardando_vencidos: int


class RespostaFila(BaseModel):
    hoje: date
    contadores: ContadoresFila
    secoes: list[SecaoFila]
    regra: list[str]
