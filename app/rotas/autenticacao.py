from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.demonstracao import CONTAS_DEMONSTRACAO, SENHA_DEMONSTRACAO
from app.esquemas.usuarios import ContaDemonstracao, DadosLogin, RespostaSessao, UsuarioPublico
from app.modelos import Usuario
from app.rotas.dependencias import obter_usuario_atual
from app.servicos.apresentacao import eh_conta_apresentacao
from app.servicos.autenticacao import autenticar
from app.sessao_login import apagar_sessao_login, gravar_sessao_login

roteador = APIRouter(prefix="/api", tags=["autenticação"])


@roteador.post("/sessao", response_model=RespostaSessao)
def entrar(
    dados: DadosLogin,
    resposta: Response,
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> RespostaSessao:
    usuario = autenticar(sessao, dados.email, dados.senha)
    if usuario is None:
        # Mesma mensagem para qualquer falha, para não revelar se o e-mail existe.
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos.")
    gravar_sessao_login(resposta, usuario.id)
    return _montar_resposta_sessao(usuario)


def _montar_resposta_sessao(usuario: Usuario) -> RespostaSessao:
    return RespostaSessao(
        usuario=UsuarioPublico.model_validate(usuario),
        apresentacao=eh_conta_apresentacao(usuario),
    )


@roteador.get("/sessao", response_model=RespostaSessao)
def consultar_sessao(
    resposta: Response,
    usuario: Annotated[Usuario, Depends(obter_usuario_atual)],
) -> RespostaSessao:
    resposta.headers["Cache-Control"] = "no-store"
    return _montar_resposta_sessao(usuario)


@roteador.delete("/sessao", status_code=204, response_class=Response)
def sair() -> Response:
    resposta = Response(status_code=204)
    apagar_sessao_login(resposta)
    return resposta


@roteador.get("/contas-demonstracao", response_model=list[ContaDemonstracao])
def listar_contas_demonstracao() -> list[ContaDemonstracao]:
    return [
        ContaDemonstracao(
            nome=conta.nome,
            email=conta.email,
            perfil=conta.perfil,
            senha=SENHA_DEMONSTRACAO,
        )
        for conta in CONTAS_DEMONSTRACAO
        if conta.exibir_no_login
    ]
