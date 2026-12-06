from datetime import date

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
