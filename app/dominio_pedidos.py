from typing import Literal, get_args

# Atribuição simples de propósito: com a instrução `type` do Python 3.12, get_args devolve vazio.
# Mudar estas listas exige uma migração nova que recrie ck_pedidos_status_valido,
# ck_eventos_tipo_valido e ck_eventos_status_novo_valido; nem os testes (create_all)
# nem o alembic check detectam a divergência.
StatusPedido = Literal[
    "recebida", "em_analise", "aguardando_solicitante", "concluida", "cancelada"
]
TipoEvento = Literal[
    "criado",
    "status_alterado",
    "responsavel_alterado",
    "prioridade_ajustada",
    "complemento_solicitado",
    "complemento_respondido",
    "comentario",
]

# Ajuste manual de prioridade: o estado gravado no pedido (nulo = vale a regra) e a escolha
# gravada no evento. Mudar estas listas exige uma migração nova que recrie
# ck_pedidos_ajuste_prioridade_valido e ck_eventos_ajuste_novo_valido.
AjustePrioridade = Literal["topo", "fim"]
AjusteNovo = Literal["topo", "fim", "normal"]

STATUS_PEDIDO: tuple[str, ...] = get_args(StatusPedido)
TIPOS_EVENTO: tuple[str, ...] = get_args(TipoEvento)
AJUSTES_PRIORIDADE: tuple[str, ...] = get_args(AjustePrioridade)
AJUSTES_NOVOS: tuple[str, ...] = get_args(AjusteNovo)
