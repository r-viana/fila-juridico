from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.dominio_pedidos import AJUSTES_NOVOS, AJUSTES_PRIORIDADE, STATUS_PEDIDO, TIPOS_EVENTO
from app.perfis import AREAS, PERFIS
from app.tipos_demanda import CODIGOS_FAIXA_VALOR

FUNCIONALIDADE_SUGESTAO_PEDIDO = "sugestao_pedido"
FUNCIONALIDADE_CONFERENCIA_MINUTA = "conferencia_minuta"
# Mudar esta lista exige uma migração que recrie ck_usos_ia_funcionalidade_valida.
FUNCIONALIDADES_IA = (FUNCIONALIDADE_SUGESTAO_PEDIDO, FUNCIONALIDADE_CONFERENCIA_MINUTA)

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


# Tipo base de produção (JSONB), com JSON no SQLite dos testes: o alembic check compara
# JSONB com JSONB.
TipoJson = JSONB().with_variant(JSON(), "sqlite")
# Aqui None vira NULL do SQL, e não o "null" do JSON: é o que marca a parte em andamento.
TipoJsonAnulavel = JSONB(none_as_null=True).with_variant(JSON(none_as_null=True), "sqlite")


class Apresentacao(Base):
    """Estado da demonstração ao vivo. Uma única linha (id=1), inserida pela migração.

    A linha é também a trava das escritas da conta da apresentação: quem for travar
    `apresentacao` e `pedidos` trava `apresentacao` primeiro, como o restaurar.
    """

    __tablename__ = "apresentacao"
    __table_args__ = (
        CheckConstraint("id = 1", name="linha_unica"),
        CheckConstraint("limite_pedidos BETWEEN 1 AND 200", name="limite_pedidos_valido"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    ligada: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    codigo: Mapped[str | None] = mapped_column(String(64))
    # Sobe a cada rodada: o cookie da conta só vale na geração em que foi emitido.
    geracao: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    limite_pedidos: Mapped[int] = mapped_column(Integer, server_default=text("30"))
    # Início da rodada atual: delimita a contagem dos limites e o que a conta enxerga.
    ligada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ControleIA(Base):
    """Trava das reservas de uso da IA. Uma única linha (id=1), inserida pela migração.

    Sem a linha, a IA fica fechada.
    """

    __tablename__ = "controle_ia"
    __table_args__ = (CheckConstraint("id = 1", name="linha_unica"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


class UsoIA(Base):
    """Uma linha por tentativa de chamada. O restaurar não a apaga."""

    __tablename__ = "usos_ia"
    __table_args__ = (
        CheckConstraint(
            f"funcionalidade IN ({_montar_lista_sql(FUNCIONALIDADES_IA)})",
            name="funcionalidade_valida",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Sem chave estrangeira: a cota gasta continua contando depois de o usuário ser apagado.
    usuario_id: Mapped[int] = mapped_column(Integer)
    funcionalidade: Mapped[str] = mapped_column(String(30))
    tokens: Mapped[int] = mapped_column(Integer)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Pedido(Base):
    __tablename__ = "pedidos"
    # Sem CHECK em `tipo`: tipo de demanda é configuração (app/tipos_demanda.py).
    __table_args__ = (
        CheckConstraint(f"status IN ({_montar_lista_sql(STATUS_PEDIDO)})", name="status_valido"),
        CheckConstraint(
            f"faixa_valor IN ({_montar_lista_sql(CODIGOS_FAIXA_VALOR)})",
            name="faixa_valor_valida",
        ),
        CheckConstraint(
            "justificativa_prazo_curto IS NULL OR data_limite_solicitada IS NOT NULL",
            name="justificativa_exige_data",
        ),
        CheckConstraint(
            f"ajuste_prioridade IN ({_montar_lista_sql(AJUSTES_PRIORIDADE)})",
            name="ajuste_prioridade_valido",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tipo: Mapped[str] = mapped_column(String(40))
    titulo: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(30))
    solicitante_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    responsavel_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    # Respostas {codigo: texto}, só as preenchidas e sem campos "arquivo" (que vão em anexos).
    dados: Mapped[dict[str, Any]] = mapped_column(TipoJson)
    # Textos confirmados na abertura: fotografia que resiste a mudanças na configuração.
    checklist: Mapped[list[str]] = mapped_column(TipoJson)
    faixa_valor: Mapped[str | None] = mapped_column(String(30))
    data_limite_solicitada: Mapped[date | None] = mapped_column(Date)
    justificativa_prazo_curto: Mapped[str | None] = mapped_column(Text)
    # Data-limite efetiva, congelada na abertura.
    data_limite: Mapped[date] = mapped_column(Date)
    # Só o estado atual do ajuste manual; motivo, autor e data vêm do último evento
    # prioridade_ajustada.
    ajuste_prioridade: Mapped[str | None] = mapped_column(String(10))
    # Maior id de evento que o solicitante já viu; nulo = nenhum. Sem chave estrangeira: é
    # só uma marca de leitura, e uma FK criaria um ciclo entre pedidos e eventos.
    ultimo_evento_visto_id: Mapped[int | None] = mapped_column(Integer)
    # Quem participou da demonstração ao vivo (a conta é compartilhada). Nulos nos demais.
    nome_informado: Mapped[str | None] = mapped_column(String(60))
    empresa_informada: Mapped[str | None] = mapped_column(String(60))
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    solicitante: Mapped[Usuario] = relationship(foreign_keys=[solicitante_id])
    responsavel: Mapped[Usuario | None] = relationship(foreign_keys=[responsavel_id])
    eventos: Mapped[list["Evento"]] = relationship(
        back_populates="pedido",
        order_by="(Evento.criado_em, Evento.id)",
        cascade="all, delete-orphan",
    )
    anexos: Mapped[list["Anexo"]] = relationship(
        back_populates="pedido",
        order_by="Anexo.id",
        cascade="all, delete-orphan",
    )

    @property
    def prazo_curto(self) -> bool:
        return self.justificativa_prazo_curto is not None


class Evento(Base):
    __tablename__ = "eventos"
    # Append-only por convenção: no uso normal, nada altera ou apaga eventos. A única
    # exceção é o restaurar da demonstração, que apaga tudo.
    __table_args__ = (
        CheckConstraint(f"tipo IN ({_montar_lista_sql(TIPOS_EVENTO)})", name="tipo_valido"),
        CheckConstraint(
            f"status_novo IN ({_montar_lista_sql(STATUS_PEDIDO)})", name="status_novo_valido"
        ),
        CheckConstraint(
            f"ajuste_novo IN ({_montar_lista_sql(AJUSTES_NOVOS)})", name="ajuste_novo_valido"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pedido_id: Mapped[int] = mapped_column(
        ForeignKey("pedidos.id", ondelete="CASCADE"), index=True
    )
    autor_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    tipo: Mapped[str] = mapped_column(String(30))
    status_novo: Mapped[str | None] = mapped_column(String(30))
    mensagem: Mapped[str | None] = mapped_column(Text)
    ajuste_novo: Mapped[str | None] = mapped_column(String(10))
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    pedido: Mapped[Pedido] = relationship(back_populates="eventos")
    autor: Mapped[Usuario] = relationship()
    anexos: Mapped[list["Anexo"]] = relationship(back_populates="evento", order_by="Anexo.id")


class Anexo(Base):
    __tablename__ = "anexos"
    __table_args__ = (CheckConstraint("tamanho_bytes > 0", name="tamanho_positivo"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pedido_id: Mapped[int] = mapped_column(
        ForeignKey("pedidos.id", ondelete="CASCADE"), index=True
    )
    evento_id: Mapped[int] = mapped_column(ForeignKey("eventos.id", ondelete="CASCADE"))
    # Código do campo "arquivo" do tipo; nulo para os anexos de complemento (Bloco 3).
    campo: Mapped[str | None] = mapped_column(String(40))
    nome_original: Mapped[str] = mapped_column(String(255))
    # pedidos/<uuid>.<ext>: nunca deriva do nome enviado e nunca sai na API.
    caminho: Mapped[str] = mapped_column(String(200), unique=True)
    tipo_mime: Mapped[str] = mapped_column(String(100))
    tamanho_bytes: Mapped[int] = mapped_column(Integer)
    enviado_por_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    pedido: Mapped[Pedido] = relationship(back_populates="anexos")
    evento: Mapped[Evento] = relationship(back_populates="anexos")
    enviado_por: Mapped[Usuario] = relationship()


class ParteConferencia(Base):
    """Uma parte da conferência da minuta: nasce como reivindicação e recebe a extração uma
    única vez. O texto do PDF não é gravado.
    """

    __tablename__ = "partes_conferencia"

    anexo_id: Mapped[int] = mapped_column(
        ForeignKey("anexos.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    indice: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    total: Mapped[int] = mapped_column(Integer)
    # Muda com o modelo, as instruções, o esquema, a divisão ou o pypdf.
    assinatura: Mapped[str] = mapped_column(String(64))
    paginas: Mapped[list[int]] = mapped_column(TipoJson)
    paginas_sem_texto: Mapped[list[int]] = mapped_column(TipoJson)
    # Nulo: parte em andamento.
    extracao: Mapped[dict[str, Any] | None] = mapped_column(TipoJsonAnulavel)
    reivindicacao: Mapped[str] = mapped_column(String(36))
    reivindicada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    modelo: Mapped[str] = mapped_column(String(60))
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
