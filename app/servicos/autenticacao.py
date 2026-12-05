from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modelos import Usuario
from app.servicos.senhas import obter_hash_ficticio, verificar_senha


def autenticar(sessao: Session, email: str, senha: str) -> Usuario | None:
    """Recebe o e-mail já normalizado. Devolve None em qualquer falha, sem dizer qual."""
    usuario = sessao.scalar(select(Usuario).where(Usuario.email == email))
    if usuario is None:
        # Verificação contra um hash fictício para o tempo de resposta não revelar
        # quais e-mails existem.
        verificar_senha(senha, obter_hash_ficticio())
        return None
    if not verificar_senha(senha, usuario.hash_senha):
        return None
    # A senha é verificada antes de olhar `ativo`, pelo mesmo motivo de tempo.
    if not usuario.ativo:
        return None
    return usuario
