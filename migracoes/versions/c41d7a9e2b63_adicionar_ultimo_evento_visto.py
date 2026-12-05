"""adicionar ultimo evento visto

Revision ID: c41d7a9e2b63
Revises: 8bae8e91b56f
Create Date: 2026-12-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c41d7a9e2b63"
down_revision: Union[str, Sequence[str], None] = "8bae8e91b56f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Roda com o código anterior no ar: coluna nula, sem padrão e sem FK, que ele ignora
    # tanto na leitura quanto na inserção.
    # O ALTER TABLE pede trava exclusiva em pedidos, e quem espera por ela enfileira atrás
    # de si as consultas periódicas das telas. Com o limite, a migração desiste (nada muda,
    # é só rodar de novo) em vez de parar o app.
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.add_column("pedidos", sa.Column("ultimo_evento_visto_id", sa.Integer(), nullable=True))
    # O que já existe conta como visto: sem isto, todo pedido antigo apareceria como novidade.
    op.execute(
        "UPDATE pedidos SET ultimo_evento_visto_id = "
        "(SELECT max(eventos.id) FROM eventos WHERE eventos.pedido_id = pedidos.id)"
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_column("pedidos", "ultimo_evento_visto_id")
