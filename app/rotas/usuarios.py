from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.usuarios import DadosNovoUsuario, RespostaUsuarioCriado, UsuarioPublico
from app.modelos import Usuario
from app.rotas.dependencias import Identificador, exigir_administrador
from app.servicos.usuarios import (
    ContaProtegida,
    DesativacaoPropriaConta,
    EmailJaCadastrado,
    EmailReservado,
    UsuarioNaoEncontrado,
    criar_usuario,
    desativar_usuario,
    listar_usuarios,
)

roteador = APIRouter(
    prefix="/api/usuarios",
    tags=["usuários"],
    dependencies=[Depends(exigir_administrador)],
)


@roteador.get("", response_model=list[UsuarioPublico])
def listar(sessao: Annotated[Session, Depends(obter_sessao)]) -> list[UsuarioPublico]:
    return [UsuarioPublico.model_validate(usuario) for usuario in listar_usuarios(sessao)]


@roteador.post("", status_code=201, response_model=RespostaUsuarioCriado)
def criar(
    dados: DadosNovoUsuario,
    resposta: Response,
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> RespostaUsuarioCriado:
    # A resposta traz a senha temporária: nada de guardar em cache.
    resposta.headers["Cache-Control"] = "no-store"
    try:
        usuario, senha_temporaria = criar_usuario(sessao, dados)
    except EmailReservado:
        raise HTTPException(
            status_code=409, detail="Este e-mail é reservado para a apresentação."
        ) from None
    except EmailJaCadastrado:
        raise HTTPException(status_code=409, detail="Já existe um usuário com este e-mail.") from None
    return RespostaUsuarioCriado(
        usuario=UsuarioPublico.model_validate(usuario),
        senha_temporaria=senha_temporaria,
    )


@roteador.post("/{usuario_id}/desativar", response_model=UsuarioPublico)
def desativar(
    usuario_id: Identificador,
    administrador: Annotated[Usuario, Depends(exigir_administrador)],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> UsuarioPublico:
    try:
        usuario = desativar_usuario(sessao, usuario_id, administrador)
    except UsuarioNaoEncontrado:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.") from None
    except ContaProtegida:
        raise HTTPException(
            status_code=403,
            detail="Contas da demonstração são protegidas e não podem ser desativadas.",
        ) from None
    except DesativacaoPropriaConta:
        raise HTTPException(
            status_code=403, detail="Você não pode desativar a sua própria conta."
        ) from None
    return UsuarioPublico.model_validate(usuario)
