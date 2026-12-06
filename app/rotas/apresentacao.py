from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.apresentacao import (
    DadosEntrarApresentacao,
    DadosLigarApresentacao,
    SituacaoApresentacao,
)
from app.modelos import Usuario
from app.rotas.dependencias import (
    exigir_administrador_inicial,
    identificar_usuario,
    verificar_cabecalho_app,
)
from app.servicos import apresentacao
from app.sessao_login import gravar_sessao_login

roteador = APIRouter(prefix="/api/apresentacao", tags=["apresentação"])

MENSAGEM_CODIGO_RECUSADO = "Este QR não vale mais. Leia o QR de novo."
MENSAGEM_OUTRA_SESSAO = "Há outra conta aberta neste navegador. Confirme para trocar."
MENSAGEM_EMAIL_OCUPADO = (
    f"Já existe um usuário comum com o e-mail {apresentacao.EMAIL_CONTA_APRESENTACAO}. "
    "Restaure a demonstração antes de ligar."
)
MENSAGEM_DESLIGADA = "A apresentação está desligada."
LIMITE_BYTES_CORPO_APRESENTACAO = 1_000


async def tratar_apresentacao_encerrada(
    _requisicao: Request, _erro: apresentacao.ApresentacaoEncerrada
) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": apresentacao.MENSAGEM_APRESENTACAO_ENCERRADA},
        headers={"Cache-Control": "no-store"},
    )


def _montar_situacao(sessao: Session) -> SituacaoApresentacao:
    ligada, limite_pedidos = apresentacao.consultar_situacao(sessao)
    return SituacaoApresentacao(ligada=ligada, limite_pedidos=limite_pedidos)


@roteador.get("", response_model=SituacaoApresentacao)
def consultar(
    resposta: Response,
    _administrador: Annotated[Usuario, Depends(exigir_administrador_inicial)],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> SituacaoApresentacao:
    resposta.headers["Cache-Control"] = "no-store"
    return _montar_situacao(sessao)


@roteador.post(
    "/ligar",
    response_model=SituacaoApresentacao,
    max_body_size=LIMITE_BYTES_CORPO_APRESENTACAO,
)
def ligar(
    resposta: Response,
    _administrador: Annotated[Usuario, Depends(exigir_administrador_inicial)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    entrada: DadosLigarApresentacao,
) -> SituacaoApresentacao:
    resposta.headers["Cache-Control"] = "no-store"
    try:
        apresentacao.ligar(sessao, entrada.limite_pedidos)
    except apresentacao.EmailDaContaOcupado:
        raise HTTPException(status_code=409, detail=MENSAGEM_EMAIL_OCUPADO) from None
    return _montar_situacao(sessao)


@roteador.post(
    "/desligar",
    response_model=SituacaoApresentacao,
    max_body_size=LIMITE_BYTES_CORPO_APRESENTACAO,
)
def desligar(
    resposta: Response,
    _administrador: Annotated[Usuario, Depends(exigir_administrador_inicial)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> SituacaoApresentacao:
    resposta.headers["Cache-Control"] = "no-store"
    apresentacao.desligar(sessao)
    return _montar_situacao(sessao)


@roteador.get("/qr.svg", response_class=Response)
def obter_qr(
    _administrador: Annotated[Usuario, Depends(exigir_administrador_inicial)],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> Response:
    try:
        conteudo = apresentacao.montar_qr_svg(sessao)
    except apresentacao.ApresentacaoDesligada:
        raise HTTPException(status_code=409, detail=MENSAGEM_DESLIGADA) from None
    # O QR é a credencial de entrada: sem cache.
    return Response(
        content=conteudo,
        media_type="image/svg+xml",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


# ROTA PÚBLICA: é a entrada sem senha. O cabeçalho próprio barra o login forçado por outro
# site (um formulário de fora não consegue enviá-lo).
@roteador.post(
    "/entrar",
    status_code=204,
    response_class=Response,
    max_body_size=LIMITE_BYTES_CORPO_APRESENTACAO,
)
def entrar(
    request: Request,
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    entrada: DadosEntrarApresentacao,
) -> Response:
    # O código é conferido primeiro: sem ele, a resposta não diz nada sobre a sessão atual.
    try:
        conta_id, geracao = apresentacao.conferir_codigo(sessao, entrada.codigo)
    except apresentacao.CodigoRecusado:
        raise HTTPException(status_code=401, detail=MENSAGEM_CODIGO_RECUSADO) from None

    if not entrada.substituir_sessao:
        try:
            atual = identificar_usuario(request, sessao)
        except apresentacao.ApresentacaoEncerrada:
            # Sessão de uma rodada anterior: pode ser substituída sem perguntar.
            atual = None
        if atual is not None and not apresentacao.eh_conta_apresentacao(atual):
            raise HTTPException(status_code=409, detail=MENSAGEM_OUTRA_SESSAO)

    resposta = Response(status_code=204, headers={"Cache-Control": "no-store"})
    gravar_sessao_login(resposta, conta_id, geracao)
    return resposta
