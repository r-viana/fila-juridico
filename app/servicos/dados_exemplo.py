from sqlalchemy import select
from sqlalchemy.orm import Session

from app.demonstracao import CONTAS_DEMONSTRACAO, SENHA_DEMONSTRACAO
from app.modelos import Usuario
from app.servicos.senhas import gerar_hash_senha


def _garantir_usuario(
    sessao: Session,
    *,
    nome: str,
    email: str,
    perfil: str,
    area: str | None,
    hash_senha: str,
) -> Usuario:
    # Upsert pelo e-mail: rodar de novo restaura a conta (reativa e redefine a senha).
    usuario = sessao.scalar(select(Usuario).where(Usuario.email == email))
    if usuario is None:
        usuario = Usuario(email=email)
        sessao.add(usuario)
    usuario.nome = nome
    usuario.perfil = perfil
    usuario.area = area
    usuario.hash_senha = hash_senha
    usuario.ativo = True
    usuario.protegido = True
    usuario.desativado_em = None
    return usuario


class ContaNaoProtegida(Exception):
    pass


def aplicar_contas_demonstracao(sessao: Session, hash_senha: str) -> int:
    """Cria ou restaura as contas na sessão, sem commit.

    O hash vem pronto para quem chama poder calculá-lo fora de uma transação.
    """
    for conta in CONTAS_DEMONSTRACAO:
        _garantir_usuario(
            sessao,
            nome=conta.nome,
            email=conta.email,
            perfil=conta.perfil,
            area=conta.area,
            hash_senha=hash_senha,
        )
    return len(CONTAS_DEMONSTRACAO)


def garantir_contas_demonstracao(sessao: Session) -> int:
    # Um único hash por execução, reaproveitado em todas as contas: cada hash argon2 custa CPU.
    quantidade = aplicar_contas_demonstracao(sessao, gerar_hash_senha(SENHA_DEMONSTRACAO))
    sessao.commit()
    return quantidade


def garantir_administrador_inicial(sessao: Session, nome: str, email: str, senha: str) -> Usuario:
    # Uma conta não protegida foi criada por um visitante, que pode ter sessão aberta nela:
    # promovê-la entregaria a ele a conta que pode restaurar a demonstração.
    existente = sessao.scalar(select(Usuario).where(Usuario.email == email))
    if existente is not None and not existente.protegido:
        raise ContaNaoProtegida()
    usuario = _garantir_usuario(
        sessao,
        nome=nome,
        email=email,
        perfil="administrador",
        area=None,
        hash_senha=gerar_hash_senha(senha),
    )
    sessao.commit()
    return usuario
