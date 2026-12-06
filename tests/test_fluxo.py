import pytest

from app.servicos.fluxo import acoes_permitidas

# Tabela escrita à mão, de propósito: não deriva da implementação.
# (status, perfil, eh_responsavel) -> ações
TABELA = [
    ("recebida", "juridico", False, {"assumir", "cancelar", "ajustar_prioridade", "comentar"}),
    ("recebida", "juridico", True, {"assumir", "cancelar", "ajustar_prioridade", "comentar"}),
    ("recebida", "solicitante", False, {"cancelar", "comentar"}),
    ("recebida", "solicitante", True, {"cancelar", "comentar"}),
    ("recebida", "administrador", False, set()),
    ("recebida", "administrador", True, set()),
    (
        "em_analise",
        "juridico",
        False,
        {"assumir_de_outro", "pedir_complemento", "concluir", "cancelar", "ajustar_prioridade", "comentar"},
    ),
    (
        "em_analise",
        "juridico",
        True,
        {"pedir_complemento", "concluir", "cancelar", "ajustar_prioridade", "comentar"},
    ),
    ("em_analise", "solicitante", False, {"cancelar", "comentar"}),
    ("em_analise", "solicitante", True, {"cancelar", "comentar"}),
    ("em_analise", "administrador", False, set()),
    ("em_analise", "administrador", True, set()),
    (
        "aguardando_solicitante",
        "juridico",
        False,
        {"assumir_de_outro", "retomar_analise", "cancelar", "ajustar_prioridade", "comentar"},
    ),
    (
        "aguardando_solicitante",
        "juridico",
        True,
        {"retomar_analise", "cancelar", "ajustar_prioridade", "comentar"},
    ),
    ("aguardando_solicitante", "solicitante", False, {"responder", "cancelar", "comentar"}),
    ("aguardando_solicitante", "solicitante", True, {"responder", "cancelar", "comentar"}),
    ("aguardando_solicitante", "administrador", False, set()),
    ("aguardando_solicitante", "administrador", True, set()),
    ("concluida", "juridico", False, set()),
    ("concluida", "juridico", True, set()),
    ("concluida", "solicitante", False, set()),
    ("concluida", "solicitante", True, set()),
    ("concluida", "administrador", False, set()),
    ("concluida", "administrador", True, set()),
    ("cancelada", "juridico", False, set()),
    ("cancelada", "juridico", True, set()),
    ("cancelada", "solicitante", False, set()),
    ("cancelada", "solicitante", True, set()),
    ("cancelada", "administrador", False, set()),
    ("cancelada", "administrador", True, set()),
]


def test_a_tabela_cobre_todas_as_combinacoes():
    assert len({linha[:3] for linha in TABELA}) == 5 * 3 * 2


@pytest.mark.parametrize(("status", "perfil", "eh_responsavel", "esperadas"), TABELA)
def test_acoes_permitidas(status, perfil, eh_responsavel, esperadas):
    acoes = acoes_permitidas(status, perfil, eh_responsavel)

    assert len(acoes) == len(set(acoes))
    assert set(acoes) == esperadas


@pytest.mark.parametrize(("status", "perfil", "eh_responsavel", "esperadas"), TABELA)
def test_conta_da_apresentacao_so_perde_o_cancelar(status, perfil, eh_responsavel, esperadas):
    acoes = acoes_permitidas(status, perfil, eh_responsavel, eh_apresentacao=True)

    removidas = {"cancelar"} if perfil == "solicitante" else set()
    assert set(acoes) == esperadas - removidas
