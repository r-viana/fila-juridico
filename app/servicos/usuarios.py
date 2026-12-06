from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.esquemas.usuarios import DadosNovoUsuario
from app.modelos import Usuario
from app.servicos.apresentacao import EMAIL_CONTA_APRESENTACAO
from app.servicos.senhas import gerar_hash_senha, gerar_senha_temporaria


class EmailJaCadastrado(Exception):
    pass


class EmailReservado(Exception):
    pass


class UsuarioNaoEncontrado(Exception):
    pass


class ContaProtegida(Exception):
    pass


class DesativacaoPropriaConta(Exception):
    pass


def buscar_usuario(sessao: Session, usuario_id: int) -> Usuario | None:
    return sessao.get(Usuario, usuario_id)


def listar_usuarios(sessao: Session) -> list[Usuario]:
    consulta = select(Usuario).order_by(Usuario.ativo.desc(), Usuario.nome)
    return list(sessao.scalars(consulta))


def criar_usuario(sessao: Session, dados: DadosNovoUsuario) -> tuple[Usuario, str]:
    # A conta da demonstração ao vivo é identificada pelo e-mail: ninguém mais pode usá-lo.
    if dados.email == EMAIL_CONTA_APRESENTACAO:
        raise EmailReservado()
    # A busca não filtra por `ativo`: o e-mail de um usuário desativado continua ocupado.
    if sessao.scalar(select(Usuario.id).where(Usuario.email == dados.email)) is not None:
        raise EmailJaCadastrado()

    senha_temporaria = gerar_senha_temporaria()
    usuario = Usuario(
        nome=dados.nome,
        email=dados.email,
        hash_senha=gerar_hash_senha(senha_temporaria),
        perfil=dados.perfil,
        area=dados.area,
        ativo=True,
        protegido=False,
    )
    sessao.add(usuario)
    try:
        sessao.commit()
    except IntegrityError:
        # Corrida entre duas criações com o mesmo e-mail. O rollback deixa a sessão
        # utilizável de novo antes de sinalizar o conflito.
        sessao.rollback()
        raise EmailJaCadastrado() from None
    return usuario, senha_temporaria


def desativar_usuario(sessao: Session, usuario_id: int, administrador: Usuario) -> Usuario:
    usuario = sessao.get(Usuario, usuario_id)
    if usuario is None:
        raise UsuarioNaoEncontrado()
    if usuario.protegido:
        raise ContaProtegida()
    if usuario.id == administrador.id:
        raise DesativacaoPropriaConta()
    if not usuario.ativo:
        return usuario
    usuario.ativo = False
    usuario.desativado_em = datetime.now(UTC)
    sessao.commit()
    return usuario
