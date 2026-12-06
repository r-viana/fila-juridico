"""adicionar controle e usos de ia

Revision ID: d92b4f6a1c35
Revises: a7f3c9d15e42
Create Date: 2026-12-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d92b4f6a1c35"
down_revision: Union[str, Sequence[str], None] = "a7f3c9d15e42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Roda com o código anterior no ar: só tabelas novas, que ele ignora.
    op.execute("SET LOCAL lock_timeout = '3s'")

    op.create_table(
        "controle_ia",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_controle_ia_linha_unica")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_controle_ia")),
    )
    # Sem esta linha a IA fica fechada; o app só a trava.
    op.execute("INSERT INTO controle_ia (id) VALUES (1)")

    op.create_table(
        "usos_ia",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("funcionalidade", sa.String(length=30), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "funcionalidade IN ('sugestao_pedido', 'conferencia_minuta')",
            name=op.f("ck_usos_ia_funcionalidade_valida"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usos_ia")),
    )
    op.create_index(op.f("ix_usos_ia_criado_em"), "usos_ia", ["criado_em"])

    # RLS sem políticas, como nas outras tabelas: a Data API não enxerga nada.
    op.execute("ALTER TABLE controle_ia ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE usos_ia ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_index(op.f("ix_usos_ia_criado_em"), table_name="usos_ia")
    op.drop_table("usos_ia")
    op.drop_table("controle_ia")
