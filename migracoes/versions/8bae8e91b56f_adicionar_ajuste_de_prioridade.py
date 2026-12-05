"""adicionar ajuste de prioridade

Revision ID: 8bae8e91b56f
Revises: 8ed3f0b907cb
Create Date: 2026-12-05 09:56:08.841193

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8bae8e91b56f'
down_revision: Union[str, Sequence[str], None] = '8ed3f0b907cb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Migração aditiva: colunas nulas, então o código já publicado continua funcionando
    # (por isso ela roda antes do push). Listas escritas literalmente, sem importar
    # app.dominio_pedidos: a migração é uma fotografia congelada. Os tipos de evento já
    # estão no CHECK existente, e as tabelas já têm RLS.
    op.add_column("pedidos", sa.Column("ajuste_prioridade", sa.String(length=10), nullable=True))
    op.add_column("eventos", sa.Column("ajuste_novo", sa.String(length=10), nullable=True))
    op.create_check_constraint(
        op.f("ck_pedidos_ajuste_prioridade_valido"),
        "pedidos",
        "ajuste_prioridade IN ('topo', 'fim')",
    )
    op.create_check_constraint(
        op.f("ck_eventos_ajuste_novo_valido"),
        "eventos",
        "ajuste_novo IN ('topo', 'fim', 'normal')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_eventos_ajuste_novo_valido"), "eventos", type_="check")
    op.drop_constraint(op.f("ck_pedidos_ajuste_prioridade_valido"), "pedidos", type_="check")
    op.drop_column("eventos", "ajuste_novo")
    op.drop_column("pedidos", "ajuste_prioridade")
