"""criar tabelas pedidos eventos e anexos

Revision ID: 8ed3f0b907cb
Revises: f2673487735c
Create Date: 2026-12-05 09:14:47.994995

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '8ed3f0b907cb'
down_revision: Union[str, Sequence[str], None] = 'f2673487735c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Listas escritas literalmente, sem importar app.dominio_pedidos nem app.tipos_demanda:
    # a migração é uma fotografia congelada. Mudar status, tipos de evento ou faixas de valor
    # exige uma migração nova que recrie os CHECK; nem os testes (create_all) nem o
    # alembic check detectam a divergência.
    op.create_table(
        "pedidos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.String(length=40), nullable=False),
        sa.Column("titulo", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("solicitante_id", sa.Integer(), nullable=False),
        sa.Column("responsavel_id", sa.Integer(), nullable=True),
        sa.Column("dados", postgresql.JSONB(), nullable=False),
        sa.Column("checklist", postgresql.JSONB(), nullable=False),
        sa.Column("faixa_valor", sa.String(length=30), nullable=True),
        sa.Column("data_limite_solicitada", sa.Date(), nullable=True),
        sa.Column("justificativa_prazo_curto", sa.Text(), nullable=True),
        sa.Column("data_limite", sa.Date(), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('recebida', 'em_analise', 'aguardando_solicitante', 'concluida', "
            "'cancelada')",
            name=op.f("ck_pedidos_status_valido"),
        ),
        sa.CheckConstraint(
            "faixa_valor IN ('ate_100_mil', 'de_100_mil_a_1_milhao', 'acima_1_milhao')",
            name=op.f("ck_pedidos_faixa_valor_valida"),
        ),
        sa.CheckConstraint(
            "justificativa_prazo_curto IS NULL OR data_limite_solicitada IS NOT NULL",
            name=op.f("ck_pedidos_justificativa_exige_data"),
        ),
        sa.ForeignKeyConstraint(
            ["solicitante_id"],
            ["usuarios.id"],
            name=op.f("fk_pedidos_solicitante_id_usuarios"),
        ),
        sa.ForeignKeyConstraint(
            ["responsavel_id"],
            ["usuarios.id"],
            name=op.f("fk_pedidos_responsavel_id_usuarios"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedidos")),
    )
    op.create_index(op.f("ix_pedidos_solicitante_id"), "pedidos", ["solicitante_id"])

    op.create_table(
        "eventos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("pedido_id", sa.Integer(), nullable=False),
        sa.Column("autor_id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.String(length=30), nullable=False),
        sa.Column("status_novo", sa.String(length=30), nullable=True),
        sa.Column("mensagem", sa.Text(), nullable=True),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tipo IN ('criado', 'status_alterado', 'responsavel_alterado', "
            "'prioridade_ajustada', 'complemento_solicitado', 'complemento_respondido', "
            "'comentario')",
            name=op.f("ck_eventos_tipo_valido"),
        ),
        sa.CheckConstraint(
            "status_novo IN ('recebida', 'em_analise', 'aguardando_solicitante', 'concluida', "
            "'cancelada')",
            name=op.f("ck_eventos_status_novo_valido"),
        ),
        sa.ForeignKeyConstraint(
            ["pedido_id"],
            ["pedidos.id"],
            name=op.f("fk_eventos_pedido_id_pedidos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["autor_id"],
            ["usuarios.id"],
            name=op.f("fk_eventos_autor_id_usuarios"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_eventos")),
    )
    op.create_index(op.f("ix_eventos_pedido_id"), "eventos", ["pedido_id"])

    op.create_table(
        "anexos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("pedido_id", sa.Integer(), nullable=False),
        sa.Column("evento_id", sa.Integer(), nullable=False),
        sa.Column("campo", sa.String(length=40), nullable=True),
        sa.Column("nome_original", sa.String(length=255), nullable=False),
        sa.Column("caminho", sa.String(length=200), nullable=False),
        sa.Column("tipo_mime", sa.String(length=100), nullable=False),
        sa.Column("tamanho_bytes", sa.Integer(), nullable=False),
        sa.Column("enviado_por_id", sa.Integer(), nullable=False),
        sa.Column(
            "criado_em",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("tamanho_bytes > 0", name=op.f("ck_anexos_tamanho_positivo")),
        sa.ForeignKeyConstraint(
            ["pedido_id"],
            ["pedidos.id"],
            name=op.f("fk_anexos_pedido_id_pedidos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evento_id"],
            ["eventos.id"],
            name=op.f("fk_anexos_evento_id_eventos"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["enviado_por_id"],
            ["usuarios.id"],
            name=op.f("fk_anexos_enviado_por_id_usuarios"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_anexos")),
        sa.UniqueConstraint("caminho", name=op.f("uq_anexos_caminho")),
    )
    op.create_index(op.f("ix_anexos_pedido_id"), "anexos", ["pedido_id"])

    # RLS sem políticas, como em usuarios: se a Data API for ligada, anon e authenticated
    # ficam bloqueados; o app conecta como dono das tabelas e não é afetado.
    op.execute("ALTER TABLE pedidos ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE eventos ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE anexos ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    # Não apaga os objetos do Storage: usar só com as tabelas vazias. Não toca em usuarios.
    op.drop_index(op.f("ix_anexos_pedido_id"), table_name="anexos")
    op.drop_index(op.f("ix_eventos_pedido_id"), table_name="eventos")
    op.drop_index(op.f("ix_pedidos_solicitante_id"), table_name="pedidos")
    op.drop_table("anexos")
    op.drop_table("eventos")
    op.drop_table("pedidos")
