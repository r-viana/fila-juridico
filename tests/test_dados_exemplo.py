import pytest
from sqlalchemy import func, select

import app.criar_dados_exemplo as criar_dados_exemplo
from app.demonstracao import CONTAS_DEMONSTRACAO, SENHA_DEMONSTRACAO
from app.modelos import Usuario
from app.servicos.dados_exemplo import (
    ContaNaoProtegida,
    garantir_administrador_inicial,
    garantir_contas_demonstracao,
)
from app.servicos.senhas import verificar_senha
from conftest import entrar


def contar_usuarios(sessao):
    return sessao.scalar(select(func.count()).select_from(Usuario))


def test_contas_demonstracao_sao_idempotentes(sessao_banco):
    assert garantir_contas_demonstracao(sessao_banco) == 8
    assert garantir_contas_demonstracao(sessao_banco) == 8

    usuarios = sessao_banco.scalars(select(Usuario)).all()
    assert len(usuarios) == 8
    assert all(usuario.protegido and usuario.ativo for usuario in usuarios)


def test_rodar_de_novo_reativa_conta_desativada(sessao_banco):
    garantir_contas_demonstracao(sessao_banco)
    conta = sessao_banco.scalar(select(Usuario).where(Usuario.email == CONTAS_DEMONSTRACAO[1].email))
    conta.ativo = False
    sessao_banco.commit()

    garantir_contas_demonstracao(sessao_banco)

    sessao_banco.refresh(conta)
    assert conta.ativo is True
    assert conta.desativado_em is None


def test_conta_de_demonstracao_entra_com_a_senha_publica(cliente_com_banco, sessao_banco):
    garantir_contas_demonstracao(sessao_banco)

    resposta = entrar(cliente_com_banco, CONTAS_DEMONSTRACAO[0].email, SENHA_DEMONSTRACAO)

    assert resposta.status_code == 200
    assert resposta.json()["usuario"]["perfil"] == "administrador"


def test_administrador_inicial_e_unico_e_atualiza_a_senha(sessao_banco):
    garantir_administrador_inicial(
        sessao_banco, "Administrador do sistema", "admin@teste.example.com", "primeira-senha-123"
    )
    garantir_administrador_inicial(
        sessao_banco, "Administrador do sistema", "admin@teste.example.com", "segunda-senha-456"
    )

    administradores = sessao_banco.scalars(
        select(Usuario).where(Usuario.email == "admin@teste.example.com")
    ).all()
    assert contar_usuarios(sessao_banco) == 1
    assert len(administradores) == 1
    administrador = administradores[0]
    assert administrador.perfil == "administrador"
    assert administrador.area is None
    assert administrador.protegido is True
    assert verificar_senha("segunda-senha-456", administrador.hash_senha) is True
    assert verificar_senha("primeira-senha-123", administrador.hash_senha) is False


def test_comando_recusa_admin_email_de_conta_de_demonstracao(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:s@h:6543/postgres")
    monkeypatch.setenv("ADMIN_NOME", "Administrador do sistema")
    monkeypatch.setenv("ADMIN_EMAIL", "  Marina.Costa@Example.com ")
    monkeypatch.setenv("ADMIN_SENHA", "senha-de-teste-123")

    def abrir_sessao_proibido():
        pytest.fail("O comando não pode abrir sessão quando o ADMIN_EMAIL é recusado.")

    monkeypatch.setattr(criar_dados_exemplo, "obter_fabrica_sessao", abrir_sessao_proibido)

    with pytest.raises(SystemExit) as saida:
        criar_dados_exemplo.executar()

    assert saida.value.code == 1
    capturado = capsys.readouterr()
    assert capturado.out == ""
    assert capturado.err.strip() == (
        "ADMIN_EMAIL não pode ser o e-mail de uma conta de demonstração."
    )
    assert "marina" not in capturado.err.lower()


@pytest.mark.parametrize("perfil", ["administrador", "juridico"])
def test_conta_nao_protegida_nao_vira_administrador_inicial(sessao_banco, criar_usuario, perfil):
    existente = criar_usuario(perfil, email="visitante@teste.example.com")

    with pytest.raises(ContaNaoProtegida):
        garantir_administrador_inicial(
            sessao_banco, "Administrador", "visitante@teste.example.com", "outra-senha-123"
        )

    gravado = sessao_banco.get(Usuario, existente.id)
    assert (gravado.perfil, gravado.protegido) == (perfil, False)
    assert gravado.hash_senha == existente.hash_senha


def test_comando_recusa_admin_email_de_conta_nao_protegida(
    monkeypatch, capsys, fabrica_teste, criar_usuario, sessao_banco
):
    criar_usuario("juridico", email="visitante@teste.example.com")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:s@h:6543/postgres")
    monkeypatch.setenv("ADMIN_NOME", "Administrador do sistema")
    monkeypatch.setenv("ADMIN_EMAIL", "visitante@teste.example.com")
    monkeypatch.setenv("ADMIN_SENHA", "senha-de-teste-123")
    monkeypatch.setattr(criar_dados_exemplo, "obter_fabrica_sessao", lambda: fabrica_teste)

    with pytest.raises(SystemExit) as saida:
        criar_dados_exemplo.executar()

    assert saida.value.code == 1
    erro = capsys.readouterr().err
    assert "não protegido" in erro
    assert "@" not in erro
    usuario = sessao_banco.scalar(
        select(Usuario).where(Usuario.email == "visitante@teste.example.com")
    )
    assert (usuario.perfil, usuario.protegido) == ("juridico", False)
