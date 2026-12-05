from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.modelos import Usuario
from app.perfis import Perfil
from app.servicos.usuarios import buscar_usuario_ativo
from app.sessao_login import ler_usuario_id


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
