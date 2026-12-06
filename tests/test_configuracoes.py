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


URL_BANCO_FALSA = "postgresql://u:s@h:6543/postgres"
VARIAVEIS_OPCIONAIS = (
    "SESSAO_SEGREDO",
    "DATABASE_URL_MIGRACOES",
    "ADMIN_NOME",
    "ADMIN_EMAIL",
    "ADMIN_SENHA",
    "SUPABASE_URL",
    "SUPABASE_CHAVE_SECRETA",
    "GROQ_API_KEY",
)


@pytest.fixture
def ambiente_sem_opcionais(monkeypatch):
    for nome in VARIAVEIS_OPCIONAIS:
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)


def test_linhas_vazias_no_env_viram_none(tmp_path, monkeypatch):
    # Reproduz exatamente uma linha "NOME=" vazia num arquivo .env.
    for nome in ("DATABASE_URL", *VARIAVEIS_OPCIONAIS):
        monkeypatch.delenv(nome, raising=False)
    arquivo_env = tmp_path / ".env"
    linhas_vazias = "".join(f"{nome}=\n" for nome in VARIAVEIS_OPCIONAIS)
    arquivo_env.write_text(f"DATABASE_URL={URL_BANCO_FALSA}\n{linhas_vazias}", encoding="utf-8")

    configuracoes = Configuracoes(_env_file=arquivo_env)

    assert configuracoes.segredo_sessao is None
    assert configuracoes.url_banco_migracoes is None
    assert configuracoes.admin_nome is None
    assert configuracoes.admin_email is None
    assert configuracoes.admin_senha is None
    assert configuracoes.supabase_url is None
    assert configuracoes.supabase_chave_secreta is None
    assert configuracoes.groq_api_key is None


def test_valores_so_com_espacos_viram_none(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("SESSAO_SEGREDO", "   ")
    monkeypatch.setenv("DATABASE_URL_MIGRACOES", "   ")

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.segredo_sessao is None
    assert configuracoes.url_banco_migracoes is None


def test_segredo_sessao_curto_falha_sem_expor_valor(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("SESSAO_SEGREDO", "curto-sentinela")

    with pytest.raises(ValidationError) as erro:
        Configuracoes(_env_file=None)

    assert "curto-sentinela" not in str(erro.value)


def test_segredo_sessao_longo_e_aceito_sem_espacos_em_volta(ambiente_sem_opcionais, monkeypatch):
    segredo = "x" * 40
    monkeypatch.setenv("SESSAO_SEGREDO", f"  {segredo}  ")

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.segredo_sessao.get_secret_value() == segredo


def test_url_de_migracoes_e_normalizada(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("DATABASE_URL_MIGRACOES", "postgresql://u:s@h:5432/postgres")

    configuracoes = Configuracoes(_env_file=None)

    assert (
        configuracoes.url_banco_migracoes.get_secret_value()
        == "postgresql+psycopg://u:s@h:5432/postgres"
    )


def test_sem_variaveis_opcionais_os_campos_ficam_none(ambiente_sem_opcionais):
    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.segredo_sessao is None
    assert configuracoes.url_banco_migracoes is None
    assert configuracoes.admin_nome is None
    assert configuracoes.admin_email is None
    assert configuracoes.admin_senha is None
    assert configuracoes.supabase_url is None
    assert configuracoes.supabase_chave_secreta is None


URL_SUPABASE_TESTE = "https://abcdefghijklmnopqrst.supabase.co"
CHAVE_SUPABASE_SENTINELA = "chave-sentinela-0123456789abcdef"


def test_supabase_url_e_normalizada(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", f"  {URL_SUPABASE_TESTE}/  ")

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.supabase_url == URL_SUPABASE_TESTE


@pytest.mark.parametrize(
    "url",
    [
        "http://abcdefghijklmnopqrst.supabase.co",
        "https://abcdefghijklmnopqrst.supabase.co/storage/v1",
        "https://exemplo.com",
        "https://abcdefghijklmnopqrst.supabase.co.exemplo.com",
        "https://abcdefghijklmnopqrst.supabase.co?x=1",
        "https://usuario:senha@abcdefghijklmnopqrst.supabase.co",
    ],
    ids=["http", "caminho", "outro-host", "sufixo-falso", "query", "credenciais"],
)
def test_supabase_url_invalida_da_mensagem_fixa(ambiente_sem_opcionais, monkeypatch, url):
    monkeypatch.setenv("SUPABASE_URL", url)

    with pytest.raises(ValidationError) as erro:
        Configuracoes(_env_file=None)

    assert "SUPABASE_URL deve ser https://<ref>.supabase.co" in str(erro.value)


def test_chave_supabase_curta_falha_sem_expor_valor(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("SUPABASE_CHAVE_SECRETA", "curta-sentinela")

    with pytest.raises(ValidationError) as erro:
        Configuracoes(_env_file=None)

    assert "curta-sentinela" not in str(erro.value)
    assert "SUPABASE_CHAVE_SECRETA parece incompleta" in str(erro.value)


def test_chave_supabase_nao_aparece_no_repr(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", URL_SUPABASE_TESTE)
    monkeypatch.setenv("SUPABASE_CHAVE_SECRETA", f"  {CHAVE_SUPABASE_SENTINELA}  ")

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.supabase_chave_secreta.get_secret_value() == CHAVE_SUPABASE_SENTINELA
    assert CHAVE_SUPABASE_SENTINELA not in repr(configuracoes)
    assert CHAVE_SUPABASE_SENTINELA not in str(configuracoes)


CHAVE_GROQ_FALSA = "chave-falsa_de-teste-0123456789"


def test_chave_groq_valida_e_aceita_sem_espacos_e_sem_aparecer(ambiente_sem_opcionais, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", f"  {CHAVE_GROQ_FALSA}\n")

    configuracoes = Configuracoes(_env_file=None)

    assert configuracoes.groq_api_key.get_secret_value() == CHAVE_GROQ_FALSA
    assert CHAVE_GROQ_FALSA not in repr(configuracoes)


@pytest.mark.parametrize(
    "chave",
    [
        "   ",
        "a" * 19,
        "a" * 201,
        "chave com espaco no meio 0123456789",
        "chave-com-controle\x07-0123456789",
        "chave-com-quebra\r\nX-Outro: 0123456789",
        "chave-com-acentuação-0123456789",
    ],
    ids=["espacos", "curta", "longa", "espaco", "controle", "quebra", "acento"],
)
def test_chave_groq_invalida_desliga_sem_erro(ambiente_sem_opcionais, monkeypatch, chave):
    monkeypatch.setenv("GROQ_API_KEY", chave)

    assert Configuracoes(_env_file=None).groq_api_key is None
