import pytest
from pydantic import ValidationError

from app.configuracoes import Configuracoes, normalizar_url_banco

URL_ESPERADA = "postgresql+psycopg://u:s@h:6543/postgres"


@pytest.mark.parametrize(
    "url_recebida",
    [
        "postgresql://u:s@h:6543/postgres",
        "postgres://u:s@h:6543/postgres",
        "postgresql+psycopg://u:s@h:6543/postgres",
    ],
    ids=["postgresql", "postgres", "postgresql+psycopg"],
)
def test_normalizar_url_banco_usa_esquema_psycopg(url_recebida):
    assert normalizar_url_banco(url_recebida) == URL_ESPERADA


def test_normalizar_url_banco_remove_espacos_em_volta():
    assert normalizar_url_banco("  postgresql://u:s@h:6543/postgres \n") == URL_ESPERADA


def test_esquema_invalido_nao_expoe_senha():
    with pytest.raises(ValueError) as erro:
        normalizar_url_banco("mysql://u:senha-sentinela@h/db")

    assert "senha-sentinela" not in str(erro.value)


def test_configuracoes_le_database_url_do_ambiente(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:senha-sentinela@h:6543/postgres")

    configuracoes = Configuracoes(_env_file=None)

    assert (
        configuracoes.url_banco.get_secret_value()
        == "postgresql+psycopg://u:senha-sentinela@h:6543/postgres"
    )
    assert "senha-sentinela" not in repr(configuracoes)


def test_configuracoes_invalida_nao_expoe_senha(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "mysql://u:senha-sentinela@h/db")

    with pytest.raises(ValidationError) as erro:
        Configuracoes(_env_file=None)

    assert "senha-sentinela" not in str(erro.value)
