from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DIRETORIO_RAIZ = Path(__file__).resolve().parent.parent
DIRETORIO_STATIC = DIRETORIO_RAIZ / "static"

TAMANHO_MINIMO_SEGREDO_SESSAO = 32


def normalizar_url_banco(url: str, nome_variavel: str = "DATABASE_URL") -> str:
    url_limpa = url.strip()
    for prefixo in ("postgresql://", "postgres://"):
        if url_limpa.startswith(prefixo):
            url_limpa = "postgresql+psycopg://" + url_limpa[len(prefixo):]
            break
    if not url_limpa.startswith("postgresql+psycopg://"):
        # Mensagem fixa: a URL recebida pode conter a senha e nunca deve aparecer em erros.
        raise ValueError(
            f"{nome_variavel} deve usar o esquema postgresql://, postgres:// ou postgresql+psycopg://"
        )
    return url_limpa


def _vazio_para_none(valor: object) -> object:
    # Uma linha "NOME=" no .env chega como texto vazio, e não como ausente.
    if valor is None:
        return None
    if isinstance(valor, str) and not valor.strip():
        return None
    return valor


class Configuracoes(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=DIRETORIO_RAIZ / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    url_banco: SecretStr = Field(validation_alias="DATABASE_URL")
    # Os campos abaixo são opcionais para que a rota de saúde e as páginas sigam
    # funcionando sem eles; quem precisa de cada um falha no momento do uso.
    url_banco_migracoes: SecretStr | None = Field(
        default=None, validation_alias="DATABASE_URL_MIGRACOES"
    )
    segredo_sessao: SecretStr | None = Field(default=None, validation_alias="SESSAO_SEGREDO")
    admin_nome: str | None = Field(default=None, validation_alias="ADMIN_NOME")
    admin_email: str | None = Field(default=None, validation_alias="ADMIN_EMAIL")
    admin_senha: SecretStr | None = Field(default=None, validation_alias="ADMIN_SENHA")

    @field_validator("url_banco", mode="before")
    @classmethod
    def validar_url_banco(cls, valor: object) -> str:
        if not isinstance(valor, str):
            raise ValueError("DATABASE_URL deve ser um texto")
        return normalizar_url_banco(valor)

    @field_validator("url_banco_migracoes", mode="before")
    @classmethod
    def validar_url_banco_migracoes(cls, valor: object) -> str | None:
        valor = _vazio_para_none(valor)
        if valor is None:
            return None
        if not isinstance(valor, str):
            raise ValueError("DATABASE_URL_MIGRACOES deve ser um texto")
        return normalizar_url_banco(valor, "DATABASE_URL_MIGRACOES")

    @field_validator("segredo_sessao", mode="before")
    @classmethod
    def validar_segredo_sessao(cls, valor: object) -> str | None:
        valor = _vazio_para_none(valor)
        if valor is None:
            return None
        if not isinstance(valor, str):
            raise ValueError("SESSAO_SEGREDO deve ser um texto")
        valor_limpo = valor.strip()
        if len(valor_limpo) < TAMANHO_MINIMO_SEGREDO_SESSAO:
            raise ValueError("SESSAO_SEGREDO deve ter pelo menos 32 caracteres")
        return valor_limpo

    @field_validator("admin_nome", "admin_email", mode="before")
    @classmethod
    def limpar_texto_opcional(cls, valor: object) -> object:
        valor = _vazio_para_none(valor)
        if isinstance(valor, str):
            return valor.strip()
        return valor

    @field_validator("admin_senha", mode="before")
    @classmethod
    def validar_admin_senha(cls, valor: object) -> object:
        # Sem strip(): espaços fazem parte da senha e não podem ser alterados.
        return _vazio_para_none(valor)


@lru_cache
def obter_configuracoes() -> Configuracoes:
    return Configuracoes()
