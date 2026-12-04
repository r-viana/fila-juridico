from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.configuracoes import obter_configuracoes

# NullPool: quem agrupa conexões é o pooler de transação do Supabase, e uma instância
# serverless congelada não pode guardar socket aberto entre invocações.
# prepare_threshold=None: o pooler em modo de transação pode mandar cada transação para uma
# conexão diferente do servidor, então prepared statements nomeados quebram.
# Não há lifespan nem conexão no startup, de propósito: o motor só nasce no primeiro uso.
# Não "consertar" isso seguindo a documentação genérica da Vercel.


@lru_cache
def obter_motor() -> Engine:
    configuracoes = obter_configuracoes()
    return create_engine(
        configuracoes.url_banco.get_secret_value(),
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"prepare_threshold": None, "connect_timeout": 5},
    )


@lru_cache
def obter_fabrica_sessao() -> sessionmaker[Session]:
    return sessionmaker(bind=obter_motor())


def obter_sessao() -> Iterator[Session]:
    with obter_fabrica_sessao()() as sessao:
        yield sessao
