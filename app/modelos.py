from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, MetaData, String, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.perfis import AREAS, PERFIS

# Nomes previsíveis para as restrições: a migração escrita à mão usa os mesmos nomes,
# e o alembic check compara as duas coisas.
CONVENCAO_NOMES = {
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "ix": "ix_%(column_0_label)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO_NOMES)


def _montar_lista_sql(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{valor}'" for valor in valores)


class Usuario(Base):
    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint(f"perfil IN ({_montar_lista_sql(PERFIS)})", name="perfil_valido"),
        CheckConstraint(f"area IN ({_montar_lista_sql(AREAS)})", name="area_valida"),
        CheckConstraint(
            "(perfil = 'solicitante') = (area IS NOT NULL)", name="area_conforme_perfil"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    # Gravado sempre normalizado em minúsculas, para a unicidade valer sem diferenciar maiúsculas.
    email: Mapped[str] = mapped_column(String(254), unique=True)
    hash_senha: Mapped[str] = mapped_column(String(255))
    perfil: Mapped[str] = mapped_column(String(20))
    area: Mapped[str | None] = mapped_column(String(20))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    protegido: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    desativado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
