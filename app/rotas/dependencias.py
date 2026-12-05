from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.demonstracao import eh_administrador_inicial
from app.modelos import Usuario
from app.perfis import Perfil
from app.servicos.usuarios import buscar_usuario_ativo
from app.sessao_login import ler_usuario_id

# Limite do INTEGER do PostgreSQL: um id maior daria erro no banco em vez de 422.
Identificador = Annotated[int, Path(ge=1, le=2147483647)]


def obter_usuario_atual(
    request: Request, sessao: Annotated[Session, Depends(obter_sessao)]
) -> Usuario:
    # O usuário é buscado a cada requisição: desativar corta o acesso na próxima chamada.
    usuario_id = ler_usuario_id(request)
    usuario = buscar_usuario_ativo(sessao, usuario_id) if usuario_id is not None else None
    if usuario is None:
        raise HTTPException(status_code=401, detail="Faça login para continuar.")
    return usuario


def exigir_perfil(*perfis: Perfil) -> Callable[..., Usuario]:
    def verificar_perfil(usuario: Annotated[Usuario, Depends(obter_usuario_atual)]) -> Usuario:
        if usuario.perfil not in perfis:
            raise HTTPException(status_code=403, detail="Você não tem permissão para esta ação.")
        return usuario

    return verificar_perfil


exigir_administrador = exigir_perfil("administrador")
exigir_solicitante = exigir_perfil("solicitante")


def exigir_administrador_inicial(
    usuario: Annotated[Usuario, Depends(exigir_administrador)],
) -> Usuario:
    if not eh_administrador_inicial(usuario):
        raise HTTPException(status_code=403, detail="Você não tem permissão para esta ação.")
    return usuario

NOME_CABECALHO_APP = "X-Requisicao-App"


def verificar_cabecalho_app(request: Request) -> None:
    # Segunda camada contra CSRF nas rotas multipart (a primeira é o SameSite=Lax): um
    # formulário de outro site não consegue mandar cabeçalho próprio, e o
    # strict_content_type não protege multipart. Declarada depois da dependência de
    # perfil, para que sem login a resposta continue sendo 401.
    if request.headers.get(NOME_CABECALHO_APP) != "1":
        raise HTTPException(status_code=403, detail="Requisição recusada.")
