from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.demonstracao import eh_administrador_inicial
from app.modelos import Usuario
from app.perfis import Perfil
from app.servicos import apresentacao
from app.servicos.usuarios import buscar_usuario
from app.sessao_login import ler_sessao_login

# Limite do INTEGER do PostgreSQL: um id maior daria erro no banco em vez de 422.
Identificador = Annotated[int, Path(ge=1, le=2147483647)]


def identificar_usuario(request: Request, sessao: Session) -> Usuario | None:
    """Usuário da sessão, ou None. Levanta ApresentacaoEncerrada para a conta da apresentação
    cuja sessão não vale mais.
    """
    lida = ler_sessao_login(request)
    if lida is None:
        return None
    # O usuário é buscado a cada requisição: desativar corta o acesso na próxima chamada.
    usuario = buscar_usuario(sessao, lida.usuario_id)
    if usuario is None:
        return None
    if apresentacao.eh_conta_apresentacao(usuario):
        apresentacao.conferir_sessao(sessao, usuario, lida)
        return usuario
    return usuario if usuario.ativo else None


def obter_usuario_atual(
    request: Request, sessao: Annotated[Session, Depends(obter_sessao)]
) -> Usuario:
    usuario = identificar_usuario(request, sessao)
    if usuario is None:
        raise HTTPException(status_code=401, detail="Faça login para continuar.")
    return usuario


def obter_geracao_sessao(request: Request) -> int | None:
    # Usada pelas escritas, que a comparam de novo com a linha travada da apresentação.
    lida = ler_sessao_login(request)
    return lida.geracao if lida is not None else None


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
