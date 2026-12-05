from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.configuracoes import Configuracoes
from app.modelos import Base

# As migrações rodam só localmente, pelo usuário, nunca no deploy.
# A URL nunca vai no alembic.ini (que é commitado): o motor é criado aqui, a partir
# da DATABASE_URL_MIGRACOES do .env local, apontando para o Session pooler, porque a
# conexão direta do Supabase é só IPv6. O modo --sql não lê configuração nem conecta.

configuracao_alembic = context.config

if configuracao_alembic.config_file_name is not None:
    fileConfig(configuracao_alembic.config_file_name)

# app.modelos não importa app.banco nem lê configuração.
target_metadata = Base.metadata


def executar_migracoes_offline() -> None:
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def executar_migracoes_online() -> None:
    configuracoes = Configuracoes()
    if configuracoes.url_banco_migracoes is None:
        raise RuntimeError(
            "Defina DATABASE_URL_MIGRACOES (Session pooler, porta 5432) no .env para rodar migrações."
        )

    motor = create_engine(
        configuracoes.url_banco_migracoes.get_secret_value(),
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
    )

    with motor.connect() as conexao:
        context.configure(
            connection=conexao,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    executar_migracoes_offline()
else:
    executar_migracoes_online()
