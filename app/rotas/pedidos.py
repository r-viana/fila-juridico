from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.pedidos import DadosNovoPedido, PedidoDetalhe, RespostaTiposDemanda
from app.modelos import Usuario
from app.rotas.dependencias import (
    Identificador,
    exigir_perfil,
    exigir_solicitante,
    obter_geracao_sessao,
    verificar_cabecalho_app,
)
from app.servicos import datas, validacao_arquivo
from app.servicos.apresentacao import LimiteDePedidosDaApresentacao, eh_conta_apresentacao
from app.servicos.armazenamento import Armazenamento, ErroArmazenamento, obter_armazenamento
from app.servicos.pedidos import (
    CotaArmazenamentoAtingida,
    PedidoNaoEncontrado,
    buscar_pedido_permitido,
    criar_pedido,
    detalhar_pedido,
    listar_pedidos_do_solicitante,
    montar_tipos_publicos,
)
from app.servicos.validacao_pedido import ArquivoRecebido, PedidoInvalido

roteador = APIRouter(prefix="/api", tags=["pedidos"])

MENSAGEM_PEDIDO_INVALIDO = "Confira os campos destacados."
MENSAGEM_COTA_ATINGIDA = "Limite de armazenamento da demonstração atingido."
MENSAGEM_FALHA_ENVIO_ANEXO = "Não foi possível enviar o anexo agora. Tente novamente em instantes."
MENSAGEM_PEDIDO_NAO_ENCONTRADO = "Pedido não encontrado."
MENSAGEM_LIMITE_PEDIDOS_APRESENTACAO = "Esta apresentação chegou ao limite de pedidos."

LIMITES_FORMULARIO_COM_ANEXO = {
    "max_files": 1,
    "max_fields": 1,
    "max_part_size": validacao_arquivo.LIMITE_BYTES_PARTE_PEDIDO,
}


def ler_arquivo_enviado(arquivo: UploadFile | None) -> ArquivoRecebido | None:
    if arquivo is None:
        return None
    conteudo = arquivo.file.read(validacao_arquivo.LIMITE_BYTES_ANEXO + 1)
    # Parte "arquivo" vazia (sem nome e sem bytes) conta como ausente.
    if not arquivo.filename and not conteudo:
        return None
    return ArquivoRecebido(nome_enviado=arquivo.filename or "", conteudo=conteudo)


@roteador.get("/tipos-demanda", response_model=RespostaTiposDemanda)
def listar_tipos_demanda(
    usuario: Annotated[Usuario, Depends(exigir_perfil("solicitante", "juridico"))],
) -> RespostaTiposDemanda:
    return montar_tipos_publicos(
        datas.data_local(datas.agora_utc()), sem_anexo=eh_conta_apresentacao(usuario)
    )


# Limites declarados na própria rota: o Starlette lê o corpo inteiro antes das
# dependências de login, e nem o uvicorn local nem o plano B (Render) têm o corte de
# 4,5 MB da Vercel. A conta do max_body_size está em validacao_arquivo.py.
@roteador.post(
    "/pedidos",
    status_code=201,
    response_model=PedidoDetalhe,
    max_body_size=validacao_arquivo.LIMITE_BYTES_CORPO_PEDIDO,
    form_limits=LIMITES_FORMULARIO_COM_ANEXO,
)
def abrir_pedido(
    solicitante: Annotated[Usuario, Depends(exigir_solicitante)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    armazenamento: Annotated[Armazenamento, Depends(obter_armazenamento)],
    geracao: Annotated[int | None, Depends(obter_geracao_sessao)],
    pedido: Annotated[str, Form()],
    arquivo: Annotated[UploadFile | None, File()] = None,
) -> PedidoDetalhe:
    try:
        entrada = DadosNovoPedido.model_validate_json(pedido)
    except ValidationError as erro:
        raise RequestValidationError(
            erro.errors(include_input=False, include_url=False, include_context=False)
        ) from None

    arquivo_recebido = ler_arquivo_enviado(arquivo)

    try:
        novo_pedido = criar_pedido(
            sessao, solicitante, entrada, arquivo_recebido, armazenamento, geracao=geracao
        )
    except LimiteDePedidosDaApresentacao:
        raise HTTPException(status_code=409, detail=MENSAGEM_LIMITE_PEDIDOS_APRESENTACAO) from None
    except PedidoInvalido as erro:
        raise HTTPException(
            status_code=422,
            detail={"mensagem": MENSAGEM_PEDIDO_INVALIDO, "erros": erro.erros},
        ) from None
    except CotaArmazenamentoAtingida:
        raise HTTPException(status_code=503, detail=MENSAGEM_COTA_ATINGIDA) from None
    except ErroArmazenamento:
        raise HTTPException(status_code=503, detail=MENSAGEM_FALHA_ENVIO_ANEXO) from None
    return detalhar_pedido(novo_pedido, solicitante)


@roteador.get("/meus-pedidos", response_model=list[PedidoDetalhe])
def listar_meus_pedidos(
    resposta: Response,
    solicitante: Annotated[Usuario, Depends(exigir_solicitante)],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> list[PedidoDetalhe]:
    # Dados pessoais: nada de cache, como em GET /api/sessao.
    resposta.headers["Cache-Control"] = "no-store"
    return [
        detalhar_pedido(pedido, solicitante)
        for pedido in listar_pedidos_do_solicitante(sessao, solicitante)
    ]


@roteador.get("/pedidos/{pedido_id}", response_model=PedidoDetalhe)
def obter_pedido(
    pedido_id: Identificador,
    resposta: Response,
    usuario: Annotated[Usuario, Depends(exigir_perfil("solicitante", "juridico"))],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> PedidoDetalhe:
    resposta.headers["Cache-Control"] = "no-store"
    try:
        pedido = buscar_pedido_permitido(sessao, pedido_id, usuario)
    except PedidoNaoEncontrado:
        raise HTTPException(status_code=404, detail=MENSAGEM_PEDIDO_NAO_ENCONTRADO) from None
    return detalhar_pedido(pedido, usuario)
