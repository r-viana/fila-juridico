"""Regra de ordenação da fila do Jurídico.

Funções puras: sem banco, sem relógio e sem rede. "hoje" chega como parâmetro. Nada daqui
é gravado: faixa, pontos e motivos são calculados a cada leitura.

As constantes são lidas na hora de cada chamada, para o texto da regra (descrever_regra)
acompanhar qualquer mudança de peso.
"""

from dataclasses import dataclass
from datetime import date, datetime

from app.tipos_demanda import FAIXAS_VALOR, TIPOS_DEMANDA

# Limites das faixas, em dias corridos até a data-limite.
DIAS_CRITICO = 5
DIAS_EM_BREVE = 20
# "Nesta semana" são os próximos 7 dias corridos, e não a semana do calendário: na sexta,
# a semana do calendário esconderia o que vence na segunda.
DIAS_SEMANA = 7

PONTOS_RISCO: dict[str, int] = {"baixo": 10, "medio": 20, "alto": 30}
# Risco usado quando o tipo gravado no pedido não existe mais na configuração.
RISCO_PADRAO = "medio"
PONTOS_FAIXA_VALOR: dict[str, int] = {
    "ate_100_mil": 10,
    "de_100_mil_a_1_milhao": 20,
    "acima_1_milhao": 30,
}
PONTOS_POR_DIA_PARADO = 2
MAXIMO_PONTOS_PARADO = 30

ORDEM_FAIXAS: tuple[str, ...] = (
    "vencido",
    "vence_hoje",
    "critico",
    "em_breve",
    "longo_prazo",
)
ORDEM_AJUSTE: dict[str | None, int] = {"topo": 0, None: 1, "fim": 2}


@dataclass(frozen=True)
class DadosPrioridade:
    data_limite: date
    tipo_rotulo: str
    risco: str | None
    faixa_valor: str | None
    ultima_movimentacao: date
    ajuste: str | None


@dataclass(frozen=True)
class Avaliacao:
    faixa: str
    dias_para_vencer: int
    dias_parado: int
    vence_na_semana: bool
    pontos: int
    motivos: list[str]


def calcular_faixa(data_limite: date, hoje: date) -> str:
    dias = (data_limite - hoje).days
    if dias < 0:
        return "vencido"
    if dias == 0:
        return "vence_hoje"
    if dias <= DIAS_CRITICO:
        return "critico"
    if dias <= DIAS_EM_BREVE:
        return "em_breve"
    return "longo_prazo"


def titulo_faixa(faixa: str) -> str:
    titulos = {
        "vencido": "Vencidos",
        "vence_hoje": "Vence hoje",
        "critico": f"Crítico (1 a {DIAS_CRITICO} dias)",
        "em_breve": f"Vence em breve ({DIAS_CRITICO + 1} a {DIAS_EM_BREVE} dias)",
        "longo_prazo": f"Longo prazo (mais de {DIAS_EM_BREVE} dias)",
    }
    return titulos[faixa]


def _contar_dias(quantidade: int) -> str:
    return "1 dia" if quantidade == 1 else f"{quantidade} dias"


def _descrever_prazo(dias_para_vencer: int) -> str:
    if dias_para_vencer < 0:
        return f"Vencido há {_contar_dias(-dias_para_vencer)}"
    if dias_para_vencer == 0:
        return "Vence hoje"
    return f"Vence em {_contar_dias(dias_para_vencer)}"


def _descrever_faixa_valor(codigo: str) -> str:
    for faixa in FAIXAS_VALOR:
        if faixa.codigo == codigo:
            return "Valor " + faixa.rotulo[0].lower() + faixa.rotulo[1:]
    return "Valor " + codigo


def avaliar(dados: DadosPrioridade, hoje: date) -> Avaliacao:
    dias_para_vencer = (dados.data_limite - hoje).days
    dias_parado = max(0, (hoje - dados.ultima_movimentacao).days)
    motivos = [_descrever_prazo(dias_para_vencer)]

    risco = dados.risco if dados.risco in PONTOS_RISCO else RISCO_PADRAO
    pontos_risco = PONTOS_RISCO[risco]
    nome_risco = "médio" if risco == "medio" else risco
    motivos.append(f"Risco {nome_risco} ({dados.tipo_rotulo}): +{pontos_risco}")

    pontos_valor = PONTOS_FAIXA_VALOR.get(dados.faixa_valor or "", 0)
    if pontos_valor:
        motivos.append(f"{_descrever_faixa_valor(dados.faixa_valor)}: +{pontos_valor}")

    pontos_parado = min(dias_parado * PONTOS_POR_DIA_PARADO, MAXIMO_PONTOS_PARADO)
    if pontos_parado:
        motivos.append(f"Parado há {_contar_dias(dias_parado)}: +{pontos_parado}")

    return Avaliacao(
        faixa=calcular_faixa(dados.data_limite, hoje),
        dias_para_vencer=dias_para_vencer,
        dias_parado=dias_parado,
        vence_na_semana=1 <= dias_para_vencer <= DIAS_SEMANA,
        pontos=pontos_risco + pontos_valor + pontos_parado,
        motivos=motivos,
    )


def chave_ordenacao(
    avaliacao: Avaliacao,
    ajuste: str | None,
    data_limite: date,
    criado_em: datetime,
    pedido_id: int,
) -> tuple[int, int, int, date, datetime, int]:
    # Literalmente "ajuste manual, depois faixa, depois pontos"; o resto só desempata.
    return (
        ORDEM_AJUSTE[ajuste],
        ORDEM_FAIXAS.index(avaliacao.faixa),
        -avaliacao.pontos,
        data_limite,
        criado_em,
        pedido_id,
    )


def descrever_regra() -> list[str]:
    nomes_risco = {"baixo": "baixo", "medio": "médio", "alto": "alto"}
    riscos = "; ".join(
        f"{tipo.rotulo}: {nomes_risco[tipo.risco]}, +{PONTOS_RISCO[tipo.risco]}"
        for tipo in TIPOS_DEMANDA
    )
    valores = "; ".join(
        f"{faixa.rotulo}: +{PONTOS_FAIXA_VALOR[faixa.codigo]}" for faixa in FAIXAS_VALOR
    )
    faixas = ", ".join(titulo_faixa(faixa) for faixa in ORDEM_FAIXAS)
    return [
        "Primeiro o que o Jurídico decidiu, depois o prazo, depois risco, valor e tempo parado.",
        "Ajuste do Jurídico: os pedidos enviados ao topo vêm antes de todos e os enviados "
        "ao fim vêm depois de todos os ativos.",
        f"Prazo, nesta ordem: {faixas}.",
        f"\"Vence nesta semana\" marca o que vence nos próximos {DIAS_SEMANA} dias corridos, "
        "sem contar hoje.",
        "Dentro da mesma faixa, quem soma mais pontos vem primeiro.",
        f"Pontos por risco do tipo ({riscos}).",
        f"Pontos por faixa de valor ({valores}; sem faixa de valor: 0).",
        f"Pontos por tempo parado: {PONTOS_POR_DIA_PARADO} por dia, no máximo "
        f"{MAXIMO_PONTOS_PARADO}.",
        "Tempo parado conta os dias desde o último andamento. Assumir, mudar o status e "
        "responder são andamento e zeram a contagem; ajustar a prioridade e comentar não.",
        "Área e pessoa que pediu não somam pontos.",
        "Empate: data-limite mais próxima e, depois, pedido mais antigo.",
        "Pedidos aguardando o solicitante ficam em seção própria, por data-limite; "
        "o prazo continua correndo.",
    ]
