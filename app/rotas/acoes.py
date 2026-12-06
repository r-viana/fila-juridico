from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.acoes import (
    DadosAjustePrioridade,
    DadosAssumir,
    DadosCancelamento,
    DadosComentario,
    DadosMudancaStatus,
    DadosVisto,
)
from app.esquemas.pedidos import PedidoDetalhe
from app.modelos import Usuario
from app.rotas.dependencias import (
    Identificador,
    exigir_perfil,
    exigir_solicitante,
    obter_geracao_sessao,
    verificar_cabecalho_app,
)
from app.rotas.pedidos import (
    LIMITES_FORMULARIO_COM_ANEXO,
    MENSAGEM_COTA_ATINGIDA,
    MENSAGEM_FALHA_ENVIO_ANEXO,
    MENSAGEM_PEDIDO_INVALIDO,
    MENSAGEM_PEDIDO_NAO_ENCONTRADO,
    ler_arquivo_enviado,
)
from app.servicos import acoes, validacao_arquivo
from app.servicos.apresentacao import LimiteDeComentariosDaApresentacao
from app.servicos.armazenamento import Armazenamento, ErroArmazenamento, obter_armazenamento
from app.servicos.pedidos import (
    CotaArmazenamentoAtingida,
    PedidoNaoEncontrado,
    detalhar_pedido,
    marcar_visto,
)

roteador = APIRouter(prefix="/api", tags=["acoes"])

MENSAGEM_PEDIDO_MUDOU = "Este pedido mudou de situação. Atualize a tela."
MENSAGEM_LIMITE_COMENTARIOS = (
    f"Este pedido chegou ao limite de {acoes.MAXIMO_COMENTARIOS_POR_PEDIDO} comentários."
)
MENSAGEM_LIMITE_COMENTARIOS_APRESENTACAO = "Esta apresentação chegou ao limite de comentários."
LIMITE_BYTES_CORPO_ACAO = 64_000

exigir_juridico = exigir_perfil("juridico")
exigir_juridico_ou_solicitante = exigir_perfil("juridico", "solicitante")


@contextmanager
def _traduzir_erros() -> Iterator[None]:
    try:
        yield
    except PedidoNaoEncontrado:
        raise HTTPException(status_code=404, detail=MENSAGEM_PEDIDO_NAO_ENCONTRADO) from None
    except acoes.PermissaoNegada:
        raise HTTPException(
            status_code=403, detail="Você não tem permissão para esta ação."
        ) from None
    except acoes.AcaoNaoPermitida:
        raise HTTPException(status_code=409, detail=MENSAGEM_PEDIDO_MUDOU) from None
    except acoes.LimiteDeComentarios:
        raise HTTPException(status_code=409, detail=MENSAGEM_LIMITE_COMENTARIOS) from None
    except LimiteDeComentariosDaApresentacao:
        raise HTTPException(
            status_code=409, detail=MENSAGEM_LIMITE_COMENTARIOS_APRESENTACAO
        ) from None
    except acoes.EntradaInvalida as erro:
        raise HTTPException(
            status_code=422,
            detail={"mensagem": MENSAGEM_PEDIDO_INVALIDO, "erros": erro.erros},
        ) from None
    except CotaArmazenamentoAtingida:
        raise HTTPException(status_code=503, detail=MENSAGEM_COTA_ATINGIDA) from None
    except ErroArmazenamento:
        raise HTTPException(status_code=503, detail=MENSAGEM_FALHA_ENVIO_ANEXO) from None


@roteador.post(
    "/pedidos/{pedido_id}/assumir",
    response_model=PedidoDetalhe,
    max_body_size=LIMITE_BYTES_CORPO_ACAO,
)
def assumir(
    pedido_id: Identificador,
    usuario: Annotated[Usuario, Depends(exigir_juridico)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    entrada: DadosAssumir,
) -> PedidoDetalhe:
    with _traduzir_erros():
        pedido = acoes.assumir_pedido(sessao, usuario, pedido_id, entrada.de_outro)
    return detalhar_pedido(pedido, usuario)


@roteador.post(
    "/pedidos/{pedido_id}/status",
    response_model=PedidoDetalhe,
    max_body_size=LIMITE_BYTES_CORPO_ACAO,
)
def mudar_status(
    pedido_id: Identificador,
    usuario: Annotated[Usuario, Depends(exigir_juridico)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    entrada: DadosMudancaStatus,
) -> PedidoDetalhe:
    with _traduzir_erros():
        pedido = acoes.mudar_status(sessao, usuario, pedido_id, entrada)
    return detalhar_pedido(pedido, usuario)


@roteador.post(
    "/pedidos/{pedido_id}/prioridade",
    response_model=PedidoDetalhe,
    max_body_size=LIMITE_BYTES_CORPO_ACAO,
)
def ajustar_prioridade(
    pedido_id: Identificador,
    usuario: Annotated[Usuario, Depends(exigir_juridico)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    entrada: DadosAjustePrioridade,
) -> PedidoDetalhe:
    with _traduzir_erros():
        pedido = acoes.ajustar_prioridade(sessao, usuario, pedido_id, entrada)
    return detalhar_pedido(pedido, usuario)


@roteador.post(
    "/pedidos/{pedido_id}/cancelar",
    response_model=PedidoDetalhe,
    max_body_size=LIMITE_BYTES_CORPO_ACAO,
)
def cancelar(
    pedido_id: Identificador,
    usuario: Annotated[Usuario, Depends(exigir_juridico_ou_solicitante)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    entrada: DadosCancelamento,
) -> PedidoDetalhe:
    with _traduzir_erros():
        pedido = acoes.cancelar_pedido(sessao, usuario, pedido_id, entrada.mensagem)
    return detalhar_pedido(pedido, usuario)


@roteador.post(
    "/pedidos/{pedido_id}/comentarios",
    response_model=PedidoDetalhe,
    max_body_size=LIMITE_BYTES_CORPO_ACAO,
)
def comentar(
    pedido_id: Identificador,
    resposta: Response,
    usuario: Annotated[Usuario, Depends(exigir_juridico_ou_solicitante)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    geracao: Annotated[int | None, Depends(obter_geracao_sessao)],
    entrada: DadosComentario,
) -> PedidoDetalhe:
    resposta.headers["Cache-Control"] = "no-store"
    with _traduzir_erros():
        pedido = acoes.comentar(sessao, usuario, pedido_id, entrada.mensagem, geracao=geracao)
    return detalhar_pedido(pedido, usuario)


@roteador.post(
    "/pedidos/{pedido_id}/visto",
    status_code=204,
    max_body_size=LIMITE_BYTES_CORPO_ACAO,
)
def registrar_visto(
    pedido_id: Identificador,
    resposta: Response,
    solicitante: Annotated[Usuario, Depends(exigir_solicitante)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    geracao: Annotated[int | None, Depends(obter_geracao_sessao)],
    entrada: DadosVisto,
) -> None:
    resposta.headers["Cache-Control"] = "no-store"
    with _traduzir_erros():
        marcar_visto(
            sessao, solicitante, pedido_id, entrada.ultimo_evento_id, geracao=geracao
        )


# Mesmos limites de POST /api/pedidos. `resposta` tem padrão vazio porque o FastAPI trata
# campo de formulário vazio como ausente, e o 422 precisa sair no formato {mensagem, erros}.
@roteador.post(
    "/pedidos/{pedido_id}/complemento",
    response_model=PedidoDetalhe,
    max_body_size=validacao_arquivo.LIMITE_BYTES_CORPO_PEDIDO,
    form_limits=LIMITES_FORMULARIO_COM_ANEXO,
)
def responder_complemento(
    pedido_id: Identificador,
    solicitante: Annotated[Usuario, Depends(exigir_solicitante)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    armazenamento: Annotated[Armazenamento, Depends(obter_armazenamento)],
    geracao: Annotated[int | None, Depends(obter_geracao_sessao)],
    resposta: Annotated[str, Form()] = "",
    arquivo: Annotated[UploadFile | None, File()] = None,
) -> PedidoDetalhe:
    arquivo_recebido = ler_arquivo_enviado(arquivo)
    with _traduzir_erros():
        pedido = acoes.responder_complemento(
            sessao,
            solicitante,
            pedido_id,
            resposta,
            arquivo_recebido,
            armazenamento,
            geracao=geracao,
        )
    return detalhar_pedido(pedido, solicitante)
