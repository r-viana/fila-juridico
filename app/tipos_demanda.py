from dataclasses import dataclass
from typing import Literal, get_args

# Tipos de demanda são configuração: acrescentar um tipo não exige migração, porque
# pedidos.tipo não tem CHECK. Por isso mesmo, NUNCA remova nem renomeie o código de um
# tipo (ou de um campo) que já tenha pedidos gravados: a tela passaria a mostrar o código
# cru no lugar do rótulo.
# Cada tipo tem no máximo UM campo do tipo "arquivo" (o envio é multipart com uma única
# parte "arquivo").

TipoCampo = Literal["texto", "texto_longo", "cnpj", "selecao", "arquivo"]

# Mudar esta lista exige uma migração nova que recrie ck_pedidos_faixa_valor_valida.
FaixaValor = Literal["ate_100_mil", "de_100_mil_a_1_milhao", "acima_1_milhao"]

# Papel do campo na conferência da minuta (app/servicos/comparacao_minuta.py). O valor não
# tem papel: vem de usa_faixa_valor.
PapelConferencia = Literal["nome_parte", "cnpj", "vigencia"]

# Risco jurídico do tipo; os pontos de cada nível ficam em app/servicos/prioridade.py.
Risco = Literal["baixo", "medio", "alto"]


@dataclass(frozen=True)
class OpcaoSelecao:
    codigo: str
    rotulo: str


@dataclass(frozen=True)
class CampoDemanda:
    codigo: str
    rotulo: str
    tipo: TipoCampo
    obrigatorio: bool
    ajuda: str = ""
    opcoes: tuple[OpcaoSelecao, ...] = ()
    papel_conferencia: PapelConferencia | None = None


@dataclass(frozen=True)
class ItemChecklist:
    codigo: str
    texto: str


@dataclass(frozen=True)
class TipoDemanda:
    codigo: str
    rotulo: str
    descricao: str
    risco: Risco
    prazo_padrao_dias: int
    rotulo_data_limite: str
    usa_faixa_valor: bool
    rotulo_faixa_valor: str
    campos: tuple[CampoDemanda, ...]
    checklist: tuple[ItemChecklist, ...]
    # A faixa pede o valor de um ano, e não o total. Precisa concordar com o rótulo dela.
    faixa_valor_anual: bool = False
    # Qual parte do contrato a IA deve extrair na conferência da minuta. Vazio: o tipo não é
    # conferível.
    parte_conferencia: str = ""

    @property
    def campo_arquivo(self) -> CampoDemanda | None:
        for campo in self.campos:
            if campo.tipo == "arquivo":
                return campo
        return None


FAIXAS_VALOR: tuple[OpcaoSelecao, ...] = (
    OpcaoSelecao("ate_100_mil", "Até R$ 100 mil"),
    OpcaoSelecao("de_100_mil_a_1_milhao", "De R$ 100 mil a R$ 1 milhão"),
    OpcaoSelecao("acima_1_milhao", "Acima de R$ 1 milhão"),
)
CODIGOS_FAIXA_VALOR: tuple[str, ...] = get_args(FaixaValor)

OPCOES_SIM_NAO: tuple[OpcaoSelecao, ...] = (
    OpcaoSelecao("sim", "Sim"),
    OpcaoSelecao("nao", "Não"),
)

TIPOS_DEMANDA: tuple[TipoDemanda, ...] = (
    TipoDemanda(
        codigo="contrato_fornecedor",
        rotulo="Revisão de contrato com fornecedor",
        descricao="Uma empresa do grupo vai contratar um produto ou serviço.",
        risco="medio",
        prazo_padrao_dias=10,
        rotulo_data_limite="Data-limite para assinatura (opcional)",
        usa_faixa_valor=True,
        rotulo_faixa_valor="Valor total do contrato",
        parte_conferencia="a contratada (o fornecedor)",
        campos=(
            CampoDemanda(
                "razao_social",
                "Razão social do fornecedor",
                "texto",
                True,
                papel_conferencia="nome_parte",
            ),
            CampoDemanda(
                "cnpj", "CNPJ do fornecedor", "cnpj", True, papel_conferencia="cnpj"
            ),
            CampoDemanda(
                "objeto",
                "Objeto do contrato",
                "texto_longo",
                True,
                ajuda="O que o fornecedor vai entregar ou prestar, em poucas palavras. Ex.: licença de software, consultoria tributária, locação de sala",
            ),
            CampoDemanda(
                "vigencia",
                "Vigência",
                "texto",
                True,
                ajuda="Ex.: 12 meses, com renovação automática",
                papel_conferencia="vigencia",
            ),
            CampoDemanda(
                "contrato_anterior",
                "Já existe contrato anterior com este fornecedor?",
                "selecao",
                True,
                opcoes=OPCOES_SIM_NAO,
            ),
            CampoDemanda("minuta", "Minuta do contrato", "arquivo", True),
            CampoDemanda(
                "observacoes",
                "Pontos de atenção",
                "texto_longo",
                False,
                ajuda="Algo que o Jurídico deve olhar com cuidado. Ex.: multa, renovação automática, exclusividade, prazo de pagamento",
            ),
        ),
        checklist=(
            ItemChecklist("gestor_aprovou", "O gestor da minha área aprovou esta contratação."),
            ItemChecklist(
                "minuta_final", "A minuta anexada é a versão final negociada com o fornecedor."
            ),
        ),
    ),
    TipoDemanda(
        codigo="contrato_cliente",
        rotulo="Contrato com cliente",
        descricao="Contrato de prestação de serviços da Alocc para uma família ou cliente.",
        risco="alto",
        prazo_padrao_dias=7,
        rotulo_data_limite="Data desejada para assinatura (opcional)",
        usa_faixa_valor=True,
        rotulo_faixa_valor="Valor anual estimado do contrato",
        faixa_valor_anual=True,
        campos=(
            CampoDemanda("nome_cliente", "Nome do cliente", "texto", True),
            CampoDemanda(
                "tipo_servico",
                "Tipo de serviço contratado",
                "selecao",
                True,
                opcoes=(
                    OpcaoSelecao("gestao_patrimonial", "Gestão patrimonial"),
                    OpcaoSelecao("consultoria_investimentos", "Consultoria de investimentos"),
                    OpcaoSelecao("planejamento_sucessorio", "Planejamento sucessório"),
                    OpcaoSelecao("outro", "Outro"),
                ),
            ),
            CampoDemanda(
                "condicoes_comerciais",
                "Condições comerciais aprovadas",
                "texto_longo",
                True,
                ajuda="Taxa, prazo e forma de pagamento",
            ),
            CampoDemanda("assessor", "Assessor responsável", "texto", True),
            CampoDemanda("minuta", "Proposta ou minuta, se houver", "arquivo", False),
        ),
        checklist=(
            ItemChecklist(
                "condicoes_aprovadas",
                "As condições comerciais foram aprovadas pela alçada responsável.",
            ),
            ItemChecklist(
                "cadastro_concluido", "O cadastro do cliente (KYC) foi concluído com Compliance."
            ),
        ),
    ),
    TipoDemanda(
        codigo="parecer",
        rotulo="Parecer / consulta jurídica",
        descricao=(
            "Dúvida jurídica que precisa de orientação por escrito. "
            "Para contratos, use os tipos de contrato."
        ),
        risco="baixo",
        prazo_padrao_dias=15,
        rotulo_data_limite="Até quando você precisa da resposta? (opcional)",
        usa_faixa_valor=False,
        rotulo_faixa_valor="",
        campos=(
            CampoDemanda("pergunta", "Pergunta para o Jurídico", "texto_longo", True),
            CampoDemanda("contexto", "Contexto e fatos relevantes", "texto_longo", True),
            CampoDemanda("decisao", "Que decisão depende desta resposta?", "texto", True),
            CampoDemanda("empresa", "Empresa do grupo envolvida, se houver", "texto", False),
            CampoDemanda("documento", "Documento de apoio", "arquivo", False),
        ),
        checklist=(
            ItemChecklist("gestor_ciente", "Meu gestor está ciente desta consulta."),
            ItemChecklist(
                "nao_e_contrato",
                "Não se trata de revisão de contrato (para isso, use os tipos de contrato).",
            ),
        ),
    ),
    TipoDemanda(
        codigo="societario",
        rotulo="Societário / procuração",
        descricao=(
            "Procurações, atas, alterações de contrato social e outros atos das empresas do grupo."
        ),
        risco="alto",
        prazo_padrao_dias=10,
        rotulo_data_limite="Até quando o documento precisa estar pronto? (opcional)",
        usa_faixa_valor=False,
        rotulo_faixa_valor="",
        campos=(
            CampoDemanda(
                "tipo_ato",
                "O que é preciso",
                "selecao",
                True,
                opcoes=(
                    OpcaoSelecao("procuracao", "Procuração"),
                    OpcaoSelecao("ata", "Ata de reunião ou assembleia"),
                    OpcaoSelecao(
                        "alteracao_contrato_social", "Alteração de contrato social ou estatuto"
                    ),
                    OpcaoSelecao("outro", "Outro"),
                ),
            ),
            CampoDemanda("empresa", "Empresa do grupo", "texto", True),
            CampoDemanda(
                "descricao",
                "Descrição do ato",
                "texto_longo",
                True,
                ajuda="Poderes da procuração, deliberações da ata, o que muda no contrato social",
            ),
            CampoDemanda(
                "pessoas",
                "Pessoas envolvidas",
                "texto",
                True,
                ajuda="Outorgante e outorgados, sócios ou administradores que vão assinar",
            ),
            CampoDemanda(
                "finalidade",
                "Onde o documento será usado",
                "texto",
                True,
                ajuda="Banco, cartório, Junta Comercial, órgão público",
            ),
            CampoDemanda("documento", "Documento de referência", "arquivo", False),
        ),
        checklist=(
            ItemChecklist(
                "signatarios_cientes", "As pessoas que vão assinar estão cientes e disponíveis."
            ),
            ItemChecklist("gestor_aprovou", "O gestor da minha área aprovou este pedido."),
        ),
    ),
)

_TIPOS_POR_CODIGO = {tipo.codigo: tipo for tipo in TIPOS_DEMANDA}


def obter_tipo(codigo: str) -> TipoDemanda | None:
    return _TIPOS_POR_CODIGO.get(codigo)


def obter_rotulo_faixa_valor(codigo: str | None) -> str | None:
    if codigo is None:
        return None
    for faixa in FAIXAS_VALOR:
        if faixa.codigo == codigo:
            return faixa.rotulo
    return codigo
