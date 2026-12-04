from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DIRETORIO_RAIZ = Path(__file__).resolve().parent.parent
DIRETORIO_STATIC = DIRETORIO_RAIZ / "static"


def normalizar_url_banco(url: str) -> str:
    url_limpa = url.strip()
    for prefixo in ("postgresql://", "postgres://"):
        if url_limpa.startswith(prefixo):
            url_limpa = "postgresql+psycopg://" + url_limpa[len(prefixo):]
            break
    if not url_limpa.startswith("postgresql+psycopg://"):
        # Mensagem fixa: a URL recebida pode conter a senha e nunca deve aparecer em erros.
        raise ValueError(
            "DATABASE_URL deve usar o esquema postgresql://, postgres:// ou postgresql+psycopg://"
        )
    return url_limpa


class Configuracoes(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=DIRETORIO_RAIZ / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    url_banco: SecretStr = Field(validation_alias="DATABASE_URL")

    @field_validator("url_banco", mode="before")
    @classmethod
    def validar_url_banco(cls, valor: object) -> str:
        if not isinstance(valor, str):
            raise ValueError("DATABASE_URL deve ser um texto")
        return normalizar_url_banco(valor)


@lru_cache
def obter_configuracoes() -> Configuracoes:
    return Configuracoes()
