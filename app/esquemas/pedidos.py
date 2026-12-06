from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, StrictBool

from app.dominio_pedidos import AjusteNovo, AjustePrioridade, StatusPedido, TipoEvento
from app.tipos_demanda import FaixaValor, TipoCampo


class DadosNovoPedido(BaseModel):
    # Só forma e tipo; as regras de conteúdo ficam em app/servicos/validacao_pedido.py.
    # extra="forbid": o cliente não consegue mandar status, responsavel_id ou solicitante_id.
    model_config = ConfigDict(extra="forbid")

    tipo: str
    titulo: str
    dados: dict[str, str]
    checklist: dict[str, StrictBool]
    faixa_valor: FaixaValor | None = None
    data_limite: date | None = None
    justificativa_prazo_curto: str | None = None
    # Só na demonstração ao vivo: obrigatórios nela e recusados fora dela.
    nome_informado: str | None = None
    empresa_informada: str | None = None


class OpcaoPublica(BaseModel):
    codigo: str
    rotulo: str


class CampoPublico(BaseModel):
    codigo: str
    rotulo: str
    tipo: TipoCampo
    obrigatorio: bool
    ajuda: str
    opcoes: list[OpcaoPublica]


class ItemChecklistPublico(BaseModel):
    codigo: str
    texto: str


class FaixaValorPublica(BaseModel):
    codigo: str
    rotulo: str


class TipoDemandaPublico(BaseModel):
    codigo: str
    rotulo: str
    descricao: str
    prazo_padrao_dias: int
    data_limite_padrao: date
    rotulo_data_limite: str
    usa_faixa_valor: bool
    rotulo_faixa_valor: str
    # O Jurídico pode conferir PDFs deste tipo com um serviço externo de IA: a tela do
    # solicitante avisa disso junto ao anexo, sem repetir o código do tipo.
    conferencia_por_ia: bool
    campos: list[CampoPublico]
    checklist: list[ItemChecklistPublico]


class RegrasAnexoPublicas(BaseModel):
    limite_bytes: int
    extensoes: list[str]


class RespostaTiposDemanda(BaseModel):
    hoje: date
    data_limite_maxima: date
    faixas_valor: list[FaixaValorPublica]
    tipos: list[TipoDemandaPublico]
    anexo: RegrasAnexoPublicas


class RespostaCampo(BaseModel):
    rotulo: str
    valor: str


class EventoPublico(BaseModel):
    tipo: TipoEvento
    status_novo: StatusPedido | None
    mensagem: str | None
    ajuste_novo: AjusteNovo | None
    autor_nome: str
    criado_em: datetime


class AjustePublico(BaseModel):
    ajuste: AjustePrioridade
    motivo: str
    autor_nome: str
    criado_em: datetime


class AnexoPublico(BaseModel):
    # Nunca incluir caminho nem tipo_mime: o download é sempre pela rota de proxy.
    id: int
    campo_rotulo: str | None
    nome: str
    tamanho_bytes: int
    # Só para o Jurídico: o servidor decide em qual anexo aparece o botão de conferir.
    conferivel: bool


class PedidoDetalhe(BaseModel):
    id: int
    tipo: str
    tipo_rotulo: str
    titulo: str
    status: StatusPedido
    criado_em: datetime
    data_limite: date
    data_limite_solicitada: date | None
    prazo_curto: bool
    justificativa_prazo_curto: str | None
    faixa_valor_rotulo: str | None
    responsavel_nome: str | None
    solicitante_nome: str
    solicitante_area: str | None
    # Pedido da demonstração ao vivo: a empresa informada entra no lugar da área.
    solicitante_empresa: str | None
    ajuste: AjustePublico | None
    # Calculadas pela máquina de estados para quem está vendo; cada ação é validada de novo.
    acoes: list[str]
    acao_necessaria: str | None
    respostas: list[RespostaCampo]
    checklist: list[str]
    eventos: list[EventoPublico]
    anexos: list[AnexoPublico]
    # Maior id de evento do pedido: é o que a tela devolve ao marcar como visto.
    ultimo_evento_id: int
    # Só para o solicitante dono: há evento de outra pessoa que ele ainda não viu.
    novidade: bool
