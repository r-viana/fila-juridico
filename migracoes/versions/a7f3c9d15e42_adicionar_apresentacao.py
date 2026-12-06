"""adicionar apresentacao

Revision ID: a7f3c9d15e42
Revises: c41d7a9e2b63
Create Date: 2026-12-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7f3c9d15e42"
down_revision: Union[str, Sequence[str], None] = "c41d7a9e2b63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Roda com o código anterior no ar: uma tabela que ele ignora e duas colunas nulas, sem
    # padrão, que ele não lê nem preenche.
    # O ALTER TABLE pede trava exclusiva em pedidos; com o limite, a migração desiste (nada
    # muda, é só rodar de novo) em vez de enfileirar as consultas das telas atrás dela.
    op.execute("SET LOCAL lock_timeout = '3s'")

    op.create_table(
        "apresentacao",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("ligada", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("codigo", sa.String(length=64), nullable=True),
        sa.Column("geracao", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("limite_pedidos", sa.Integer(), server_default=sa.text("30"), nullable=False),
        sa.Column("ligada_em", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_apresentacao_linha_unica")),
        sa.CheckConstraint(
            "limite_pedidos BETWEEN 1 AND 200",
            name=op.f("ck_apresentacao_limite_pedidos_valido"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_apresentacao")),
    )
    # A linha única nasce desligada; o app só a atualiza.
    op.execute("INSERT INTO apresentacao (id) VALUES (1)")
    # RLS sem políticas, como nas outras tabelas: a Data API não enxerga o código.
    op.execute("ALTER TABLE apresentacao ENABLE ROW LEVEL SECURITY")

    op.add_column("pedidos", sa.Column("nome_informado", sa.String(length=60), nullable=True))
    op.add_column("pedidos", sa.Column("empresa_informada", sa.String(length=60), nullable=True))


def downgrade() -> None:
    # Antes de voltar o código: desligar a apresentação (o código antigo trata a conta como
    # um solicitante comum).
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.drop_column("pedidos", "empresa_informada")
    op.drop_column("pedidos", "nome_informado")
    op.drop_table("apresentacao")
