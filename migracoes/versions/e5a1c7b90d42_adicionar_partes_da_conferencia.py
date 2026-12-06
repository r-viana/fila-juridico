"""adicionar partes da conferencia da minuta

Revision ID: e5a1c7b90d42
Revises: d92b4f6a1c35
Create Date: 2026-12-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "e5a1c7b90d42"
down_revision: Union[str, Sequence[str], None] = "d92b4f6a1c35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Roda com o código anterior no ar: só uma tabela nova, que ele ignora (a cascata cobre o
    # restaurar antigo). A chave estrangeira trava anexos por um instante.
    op.execute("SET LOCAL lock_timeout = '3s'")

    op.create_table(
        "partes_conferencia",
        sa.Column("anexo_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("indice", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("assinatura", sa.String(length=64), nullable=False),
        sa.Column("paginas", postgresql.JSONB(), nullable=False),
        sa.Column("paginas_sem_texto", postgresql.JSONB(), nullable=False),
        # Nulo: parte em andamento.
        sa.Column("extracao", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("reivindicacao", sa.String(length=36), nullable=False),
        sa.Column("reivindicada_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modelo", sa.String(length=60), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["anexo_id"],
            ["anexos.id"],
            name=op.f("fk_partes_conferencia_anexo_id_anexos"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("anexo_id", "indice", name=op.f("pk_partes_conferencia")),
    )

    # RLS sem políticas, como nas outras tabelas: a Data API não enxerga nada.
    op.execute("ALTER TABLE partes_conferencia ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_table("partes_conferencia")
