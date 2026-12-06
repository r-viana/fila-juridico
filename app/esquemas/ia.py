from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.tipos_demanda import FaixaValor


class SituacaoIA(BaseModel):
    disponivel: bool


class DadosSugestaoPedido(BaseModel):
    # Só forma e tipo; tamanho e caracteres são conferidos em app/servicos/sugestao_pedido.py.
    model_config = ConfigDict(extra="forbid")

    texto: str


class CampoSugerido(BaseModel):
    campo: str
    # Em campo de seleção, é o código da opção.
    valor: str
    trecho: str


class FaixaSugerida(BaseModel):
    valor: FaixaValor
    trecho: str


class DataSugerida(BaseModel):
    # Nulo: há um trecho sobre a data, mas a pessoa é quem escolhe.
    valor: date | None
    trecho: str


class SugestaoPedido(BaseModel):
    """O que a pessoa confere antes de aplicar. Nada disso é gravado."""

    # Nulo quando a IA não identificou o tipo; aí o resto vem vazio.
    tipo: str | None
    titulo: str | None
    campos: list[CampoSugerido]
    faixa_valor: FaixaSugerida | None
    data_limite: DataSugerida | None


EstadoConferencia = Literal["nao_iniciada", "parcial", "em_andamento", "concluida"]
ItemDaConferencia = Literal["nome_parte", "cnpj", "vigencia", "valor_total"]
SituacaoItem = Literal["confere", "diverge", "confira", "nao_encontrado", "nao_comparavel"]


class OcorrenciaConferida(BaseModel):
    # Texto do documento: a tela só o mostra com x-text.
    trecho: str
    paginas: list[int]


class ItemConferido(BaseModel):
    item: ItemDaConferencia
    rotulo: str
    valor_formulario: str | None
    situacao: SituacaoItem
    ocorrencias: list[OcorrenciaConferida]
    aviso: str | None


class ResultadoConferencia(BaseModel):
    itens: list[ItemConferido]
    # Não vazia: "concluída, com páginas não lidas".
    paginas_sem_texto: list[int]


class ConferenciaPublica(BaseModel):
    estado: EstadoConferencia
    partes_concluidas: int
    # Nulo enquanto nenhum PDF foi dividido.
    partes_total: int | None
    aguardar_segundos: int
    anexo_de_complemento: bool
    # Só em "concluida".
    resultado: ResultadoConferencia | None
