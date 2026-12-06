import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.perfis import Area, Perfil
from app.servicos.validacao_pedido import MENSAGEM_CARACTERES_INVALIDOS, contem_caractere_nulo

TAMANHO_MAXIMO_EMAIL = 254
# Regex simples de propósito, sem EmailStr, para não trazer mais uma dependência.
_PADRAO_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalizar_email(texto: str) -> str:
    return texto.strip().lower()


def email_tem_formato_valido(texto: str) -> bool:
    return len(texto) <= TAMANHO_MAXIMO_EMAIL and _PADRAO_EMAIL.fullmatch(texto) is not None


def _tem_substituto_isolado(texto: str) -> bool:
    # O JSON aceita "\ud800" sozinho, mas esse texto não pode ser codificado em UTF-8.
    return any("\ud800" <= caractere <= "\udfff" for caractere in texto)


def _descartar_textos_nao_codificaveis(corpo: object, campos: tuple[str, ...]) -> object:
    # Levantar erro aqui não serve: o 422 do FastAPI ecoa o valor recebido, e codificar a
    # resposta quebraria com 500. Trocar por None gera o 422 sem ecoar o texto.
    if not isinstance(corpo, dict):
        return corpo
    return {
        chave: None
        if chave in campos and isinstance(valor, str) and _tem_substituto_isolado(valor)
        else valor
        for chave, valor in corpo.items()
    }


def _recusar_caractere_nulo(texto: str) -> str:
    if contem_caractere_nulo(texto):
        raise ValueError(MENSAGEM_CARACTERES_INVALIDOS)
    return texto


class DadosLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=TAMANHO_MAXIMO_EMAIL)
    senha: str = Field(min_length=1, max_length=256)

    @model_validator(mode="before")
    @classmethod
    def descartar_textos_invalidos(cls, corpo: object) -> object:
        return _descartar_textos_nao_codificaveis(corpo, ("email", "senha"))

    @field_validator("email")
    @classmethod
    def recusar_nulo_no_email(cls, valor: str) -> str:
        return _recusar_caractere_nulo(valor)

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

    @model_validator(mode="before")
    @classmethod
    def descartar_textos_invalidos(cls, corpo: object) -> object:
        return _descartar_textos_nao_codificaveis(corpo, ("nome", "email"))

    @field_validator("nome", "email")
    @classmethod
    def recusar_nulo(cls, valor: str) -> str:
        return _recusar_caractere_nulo(valor)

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
    # Verdadeiro só na conta da demonstração ao vivo: a tela esconde o que ela não pode fazer.
    apresentacao: bool = False


class RespostaUsuarioCriado(BaseModel):
    usuario: UsuarioPublico
    senha_temporaria: str


class ContaDemonstracao(BaseModel):
    nome: str
    email: str
    perfil: Perfil
    senha: str
