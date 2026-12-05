from dataclasses import dataclass

from app.perfis import Area, Perfil

# Senha pública de propósito: aparece na tela de login para quem avalia o sistema.
# Não é um segredo vazado. A proteção dessas contas é a coluna `protegido` (não podem
# ser desativadas) e a ausência de qualquer rota de troca ou redefinição de senha.
SENHA_DEMONSTRACAO = "demo-fila-2026"


@dataclass(frozen=True)
class ContaExemplo:
    nome: str
    email: str
    perfil: Perfil
    area: Area | None
    exibir_no_login: bool


CONTAS_DEMONSTRACAO: tuple[ContaExemplo, ...] = (
    ContaExemplo("Marina Costa", "marina.costa@example.com", "administrador", None, True),
    ContaExemplo("Rafael Lima", "rafael.lima@example.com", "juridico", None, True),
    ContaExemplo("Camila Rocha", "camila.rocha@example.com", "juridico", None, False),
    ContaExemplo("Bruno Alves", "bruno.alves@example.com", "solicitante", "comercial", True),
    ContaExemplo("Diego Martins", "diego.martins@example.com", "solicitante", "financeiro", False),
    ContaExemplo("Fernanda Souza", "fernanda.souza@example.com", "solicitante", "rh", False),
    ContaExemplo(
        "Gustavo Pereira", "gustavo.pereira@example.com", "solicitante", "operacoes", False
    ),
    ContaExemplo(
        "Helena Ribeiro", "helena.ribeiro@example.com", "solicitante", "compliance", False
    ),
)
