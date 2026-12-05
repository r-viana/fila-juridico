import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.perfis import Area, Perfil

TAMANHO_MAXIMO_EMAIL = 254
# Regex simples de propósito, sem EmailStr, para não trazer mais uma dependência.
_PADRAO_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalizar_email(texto: str) -> str:
    return texto.strip().lower()


def email_tem_formato_valido(texto: str) -> bool:
    return len(texto) <= TAMANHO_MAXIMO_EMAIL and _PADRAO_EMAIL.fullmatch(texto) is not None


class DadosLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=TAMANHO_MAXIMO_EMAIL)
    senha: str = Field(min_length=1, max_length=256)

    @field_validator("email", mode="before")
    @classmethod
    def normalizar_email_login(cls, valor: object) -> object:
        if isinstance(valor, str):
            return normalizar_email(valor)
        return valor


class DadosNovoUsuario(BaseModel):
    # extra="forbid": o cliente não consegue mandar `protegido` ou `ativo` na criação.
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=2, max_length=120)
    email: str
    perfil: Perfil
    area: Area | None = None

    @field_validator("nome", mode="before")
    @classmethod
    def limpar_nome(cls, valor: object) -> object:
        if isinstance(valor, str):
            return valor.strip()
        return valor

    @field_validator("email", mode="before")
    @classmethod
    def normalizar_e_validar_email(cls, valor: object) -> object:
        if not isinstance(valor, str):
            return valor
        email = normalizar_email(valor)
        if not email_tem_formato_valido(email):
            raise ValueError("E-mail em formato inválido.")
        return email

    @model_validator(mode="after")
    def validar_area_conforme_perfil(self) -> "DadosNovoUsuario":
        if self.perfil == "solicitante" and self.area is None:
            raise ValueError("A área é obrigatória para solicitante.")
        if self.perfil != "solicitante" and self.area is not None:
            raise ValueError("A área só se aplica a solicitante.")
        return self


class UsuarioPublico(BaseModel):
    # Nunca incluir hash_senha aqui.
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    email: str
    perfil: Perfil
    area: Area | None
    ativo: bool
    protegido: bool


class RespostaSessao(BaseModel):
    usuario: UsuarioPublico


class RespostaUsuarioCriado(BaseModel):
    usuario: UsuarioPublico
    senha_temporaria: str


class ContaDemonstracao(BaseModel):
    nome: str
    email: str
    perfil: Perfil
    senha: str
