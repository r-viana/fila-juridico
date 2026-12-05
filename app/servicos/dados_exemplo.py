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


def garantir_contas_demonstracao(sessao: Session) -> int:
    # Um único hash por execução, reaproveitado em todas as contas: cada hash argon2 custa CPU.
    hash_senha = gerar_hash_senha(SENHA_DEMONSTRACAO)
    for conta in CONTAS_DEMONSTRACAO:
        _garantir_usuario(
            sessao,
            nome=conta.nome,
            email=conta.email,
            perfil=conta.perfil,
            area=conta.area,
            hash_senha=hash_senha,
        )
    sessao.commit()
    return len(CONTAS_DEMONSTRACAO)


def garantir_administrador_inicial(sessao: Session, nome: str, email: str, senha: str) -> Usuario:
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
