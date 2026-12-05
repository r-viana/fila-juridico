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

STATUS_PEDIDO: tuple[str, ...] = get_args(StatusPedido)
TIPOS_EVENTO: tuple[str, ...] = get_args(TipoEvento)
