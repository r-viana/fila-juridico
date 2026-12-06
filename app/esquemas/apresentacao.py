from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.servicos.apresentacao import LIMITE_PEDIDOS_MAXIMO, LIMITE_PEDIDOS_PADRAO

# O código gerado tem 32 caracteres; o teto só barra entradas absurdas.
TAMANHO_MAXIMO_CODIGO = 64
# Alfabeto do token_urlsafe: só ASCII, o que a comparação em tempo constante exige.
PADRAO_CODIGO = r"^[A-Za-z0-9_-]+$"


class DadosLigarApresentacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limite_pedidos: StrictInt = Field(
        default=LIMITE_PEDIDOS_PADRAO, ge=1, le=LIMITE_PEDIDOS_MAXIMO
    )


class DadosEntrarApresentacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codigo: str = Field(min_length=1, max_length=TAMANHO_MAXIMO_CODIGO, pattern=PADRAO_CODIGO)
    # Confirmação para encerrar a sessão de outra conta aberta no mesmo navegador.
    substituir_sessao: StrictBool = False


class SituacaoApresentacao(BaseModel):
    # O código nunca sai em JSON: só dentro do QR.
    ligada: bool
    limite_pedidos: int
