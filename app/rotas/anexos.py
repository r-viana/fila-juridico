from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.modelos import Usuario
from app.rotas.dependencias import Identificador, exigir_perfil
from app.servicos.armazenamento import Armazenamento, ErroArmazenamento, obter_armazenamento
from app.servicos.pedidos import AnexoNaoEncontrado, buscar_anexo_permitido

roteador = APIRouter(prefix="/api", tags=["anexos"])


# Download por proxy: a permissão é checada a cada chamada e o front nunca recebe uma URL
# externa. GET sem efeito colateral.
@roteador.get("/anexos/{anexo_id}", response_class=Response)
def baixar_anexo(
    anexo_id: Identificador,
    usuario: Annotated[Usuario, Depends(exigir_perfil("solicitante", "juridico"))],
    sessao: Annotated[Session, Depends(obter_sessao)],
    armazenamento: Annotated[Armazenamento, Depends(obter_armazenamento)],
) -> Response:
    try:
        anexo = buscar_anexo_permitido(sessao, anexo_id, usuario)
    except AnexoNaoEncontrado:
        # 404 também para anexo de outro solicitante: não revela que o id existe.
        raise HTTPException(status_code=404, detail="Anexo não encontrado.") from None

    try:
        conteudo = armazenamento.baixar(anexo.caminho)
    except ErroArmazenamento:
        raise HTTPException(status_code=503, detail="Não foi possível baixar o anexo agora.") from None

    extensao = anexo.caminho.rsplit(".", 1)[-1]
    # filename ASCII fixo, derivado só do id; o nome original vai codificado em filename*.
    disposicao = (
        f'attachment; filename="anexo-{anexo.id}.{extensao}"; '
        f"filename*=UTF-8''{quote(anexo.nome_original, safe='')}"
    )
    return Response(
        content=conteudo,
        media_type=anexo.tipo_mime,
        headers={
            "Content-Disposition": disposicao,
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "no-store",
        },
    )
