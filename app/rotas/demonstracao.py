from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.demonstracao import eh_administrador_inicial
from app.esquemas.demonstracao import DadosRestaurar, RespostaRestauracao, SituacaoDemonstracao
from app.modelos import Usuario
from app.rotas.dependencias import (
    exigir_administrador,
    exigir_administrador_inicial,
    verificar_cabecalho_app,
)
from app.servicos.armazenamento import Armazenamento, obter_armazenamento
from app.servicos.restaurar_demonstracao import (
    ArmazenamentoAusente,
    FalhaRestauracao,
    RestauracaoNaoConfirmada,
    restaurar_demonstracao,
)

roteador = APIRouter(prefix="/api/demonstracao", tags=["demonstração"])

MENSAGEM_SEM_ARMAZENAMENTO = "O armazenamento não está configurado. Nada foi alterado."
MENSAGEM_NADA_ALTERADO = "Nada foi alterado."
MENSAGEM_NAO_CONFIRMADO = "Não foi possível confirmar. Atualize a tela."
LIMITE_BYTES_CORPO_RESTAURAR = 64_000


@roteador.get("", response_model=SituacaoDemonstracao)
def consultar(
    resposta: Response,
    administrador: Annotated[Usuario, Depends(exigir_administrador)],
) -> SituacaoDemonstracao:
    resposta.headers["Cache-Control"] = "no-store"
    return SituacaoDemonstracao(pode_restaurar=eh_administrador_inicial(administrador))


@roteador.post(
    "/restaurar",
    response_model=RespostaRestauracao,
    max_body_size=LIMITE_BYTES_CORPO_RESTAURAR,
)
def restaurar(
    administrador: Annotated[Usuario, Depends(exigir_administrador_inicial)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    armazenamento: Annotated[Armazenamento, Depends(obter_armazenamento)],
    # Só a validação importa: sem a palavra exata, a rota nem é executada.
    _entrada: DadosRestaurar,
) -> RespostaRestauracao:
    try:
        resultado = restaurar_demonstracao(sessao, administrador.id, armazenamento)
    except ArmazenamentoAusente:
        raise HTTPException(status_code=503, detail=MENSAGEM_SEM_ARMAZENAMENTO) from None
    except FalhaRestauracao:
        raise HTTPException(status_code=503, detail=MENSAGEM_NADA_ALTERADO) from None
    except RestauracaoNaoConfirmada:
        raise HTTPException(status_code=503, detail=MENSAGEM_NAO_CONFIRMADO) from None
    return RespostaRestauracao.model_validate(resultado)
