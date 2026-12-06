import time
from dataclasses import dataclass

from fastapi import Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.configuracoes import obter_configuracoes

# Cookie assinado com só o id do usuário (na conta da apresentação, também a geração da
# rodada), sem tabela de sessões: a checagem de `ativo`
# a cada requisição (na dependência obter_usuario_atual) já corta o acesso na hora, e
# um "logout geral" derrubaria todos os avaliadores que dividem as contas de demonstração.
# Limitação aceita: uma cópia roubada do cookie vale até expirar; trocar o
# SESSAO_SEGREDO derruba todas as sessões.

NOME_COOKIE = "sessao"
DURACAO_SESSAO_SEGUNDOS = 12 * 60 * 60
DURACAO_SESSAO_APRESENTACAO_SEGUNDOS = 3 * 60 * 60
SALT_SESSAO = "sessao-login"


def obter_segredo_sessao() -> str:
    segredo = obter_configuracoes().segredo_sessao
    if segredo is None:
        raise RuntimeError("SESSAO_SEGREDO não configurado")
    return segredo.get_secret_value()


def _criar_serializador() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(obter_segredo_sessao(), salt=SALT_SESSAO)


@dataclass(frozen=True)
class SessaoLida:
    usuario_id: int
    geracao: int | None
    # Tempo desde o carimbo assinado do cookie.
    idade_segundos: float


def gravar_sessao_login(resposta: Response, usuario_id: int, geracao: int | None = None) -> None:
    """`geracao` só é informada para a conta da apresentação, que tem sessão mais curta."""
    conteudo = {"usuario_id": usuario_id}
    duracao = DURACAO_SESSAO_SEGUNDOS
    if geracao is not None:
        conteudo["geracao"] = geracao
        duracao = DURACAO_SESSAO_APRESENTACAO_SEGUNDOS
    valor = _criar_serializador().dumps(conteudo)
    # SameSite=Lax declarado explicitamente: é a proteção contra CSRF de todas as rotas.
    resposta.set_cookie(
        NOME_COOKIE,
        valor,
        max_age=duracao,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )


def _eh_inteiro(valor: object) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool)


def ler_sessao_login(request: Request) -> SessaoLida | None:
    valor = request.cookies.get(NOME_COOKIE)
    if not valor:
        # Sem cookie, o segredo nem é lido: as rotas protegidas respondem 401
        # mesmo sem SESSAO_SEGREDO configurado.
        return None
    try:
        conteudo, carimbo = _criar_serializador().loads(
            valor, max_age=DURACAO_SESSAO_SEGUNDOS, return_timestamp=True
        )
    except BadData:
        # BadData cobre assinatura inválida, expiração e conteúdo que não decodifica.
        return None
    if not isinstance(conteudo, dict):
        return None
    usuario_id = conteudo.get("usuario_id")
    if not _eh_inteiro(usuario_id):
        return None
    geracao = conteudo.get("geracao")
    return SessaoLida(
        usuario_id=usuario_id,
        geracao=geracao if _eh_inteiro(geracao) else None,
        idade_segundos=time.time() - carimbo.timestamp(),
    )


def apagar_sessao_login(resposta: Response) -> None:
    resposta.delete_cookie(
        NOME_COOKIE,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
