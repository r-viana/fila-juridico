"""criar tabela usuarios

Revision ID: f2673487735c
Revises:
Create Date: 2026-12-04 23:25:51.096155

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2673487735c'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Listas escritas literalmente, sem importar app.perfis: a migração é uma fotografia congelada.
    # Mudar estas listas exige uma migração nova que recrie ck_usuarios_perfil_valido/ck_usuarios_area_valida;
    # nem os testes (create_all) nem o alembic check detectam a divergência.
    op.create_table(
        "usuarios",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nome", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("hash_senha", sa.String(length=255), nullable=False),
        sa.Column("perfil", sa.String(length=20), nullable=False),
        sa.Column("area", sa.String(length=20), nullable=True),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("protegido", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("desativado_em", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "perfil IN ('administrador', 'juridico', 'solicitante')",
            name=op.f("ck_usuarios_perfil_valido"),
        ),
        sa.CheckConstraint(
            "area IN ('comercial', 'operacoes', 'financeiro', 'rh', 'compliance')",
            name=op.f("ck_usuarios_area_valida"),
        ),
        sa.CheckConstraint(
            "(perfil = 'solicitante') = (area IS NOT NULL)",
            name=op.f("ck_usuarios_area_conforme_perfil"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usuarios")),
        sa.UniqueConstraint("email", name=op.f("uq_usuarios_email")),
    )
    # RLS sem políticas: a Data API do Supabase está desligada, mas, se um dia for ligada,
    # os papéis anon e authenticated ficam bloqueados. O app e o Alembic conectam como
    # dono das tabelas e não são afetados. A alembic_version já existe neste ponto, porque
    # o Alembic a cria antes de rodar a migração (também no modo --sql); o RLS nela
    # resolve o aviso do Security Advisor do Supabase.
    op.execute("ALTER TABLE usuarios ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE alembic_version ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    # O RLS da alembic_version fica: é inofensivo, e repetir o ENABLE num novo upgrade não dá erro.
    op.drop_table("usuarios")
