import json

import pytest

from app.demonstracao import SENHA_DEMONSTRACAO
from app.modelos import Usuario
from conftest import entrar

MENSAGEM_LOGIN_INVALIDO = "E-mail ou senha inválidos."


def test_login_valido_devolve_usuario_sem_hash(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("juridico")

    resposta = entrar(cliente_com_banco, usuario.email)

    assert resposta.status_code == 200
    dados_usuario = resposta.json()["usuario"]
    assert dados_usuario["id"] == usuario.id
    assert dados_usuario["email"] == usuario.email
    assert dados_usuario["perfil"] == "juridico"
    assert "hash_senha" not in dados_usuario

    sessao_atual = cliente_com_banco.get("/api/sessao")
    assert sessao_atual.status_code == 200
    assert sessao_atual.json()["usuario"] == dados_usuario


@pytest.mark.parametrize("caso", ["senha_errada", "email_inexistente", "usuario_inativo"])
def test_falhas_de_login_dao_401_com_a_mesma_mensagem(cliente_com_banco, criar_usuario, caso):
    ativo = criar_usuario("juridico")
    inativo = criar_usuario("juridico", ativo=False)
    credenciais = {
        "senha_errada": (ativo.email, "senha-errada-123"),
        "email_inexistente": ("ninguem@teste.example.com", "senha-de-teste-123"),
        "usuario_inativo": (inativo.email, "senha-de-teste-123"),
    }[caso]

    resposta = entrar(cliente_com_banco, *credenciais)

    assert resposta.status_code == 401
    assert resposta.json() == {"detail": MENSAGEM_LOGIN_INVALIDO}
    assert "set-cookie" not in resposta.headers


def test_email_com_maiusculas_e_espacos_funciona(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("solicitante", email="maria.silva@teste.example.com")

    resposta = entrar(cliente_com_banco, "  Maria.Silva@Teste.Example.com ")

    assert resposta.status_code == 200
    assert resposta.json()["usuario"]["id"] == usuario.id


def test_desativar_no_banco_corta_a_sessao_na_hora(
    cliente_com_banco, criar_usuario, sessao_banco
):
    usuario = criar_usuario("juridico")
    entrar(cliente_com_banco, usuario.email)
    assert cliente_com_banco.get("/api/sessao").status_code == 200

    sessao_banco.get(Usuario, usuario.id).ativo = False
    sessao_banco.commit()

    assert cliente_com_banco.get("/api/sessao").status_code == 401


def test_contas_demonstracao_sao_publicas_uma_por_perfil(cliente):
    resposta = cliente.get("/api/contas-demonstracao")

    assert resposta.status_code == 200
    contas = resposta.json()
    assert len(contas) == 3
    assert sorted(conta["perfil"] for conta in contas) == [
        "administrador",
        "juridico",
        "solicitante",
    ]
    assert all(conta["senha"] == SENHA_DEMONSTRACAO for conta in contas)


def test_consultar_sessao_responde_sem_cache(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("juridico")
    entrar(cliente_com_banco, usuario.email)

    resposta = cliente_com_banco.get("/api/sessao")

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"


def test_login_sem_content_type_da_422_sem_cookie(cliente_com_banco, criar_usuario):
    # Segunda camada contra CSRF (D5): o strict_content_type padrão do FastAPI não lê
    # como JSON um corpo sem Content-Type, mesmo com credenciais corretas.
    usuario = criar_usuario("juridico")
    corpo = json.dumps({"email": usuario.email, "senha": "senha-de-teste-123"}).encode()

    resposta = cliente_com_banco.post("/api/sessao", content=corpo)

    assert resposta.status_code == 422
    assert "set-cookie" not in resposta.headers


def test_caractere_nulo_no_email_do_login_da_422(cliente_com_banco):
    resposta = entrar(cliente_com_banco, "pessoa\x00@teste.example.com")

    assert resposta.status_code == 422
    assert "set-cookie" not in resposta.headers


@pytest.mark.parametrize("campo", ["email", "senha"])
def test_substituto_isolado_no_login_da_422_sem_ecoar(cliente_com_banco, criar_usuario, campo):
    usuario = criar_usuario("juridico")
    corpo = {"email": usuario.email, "senha": "senha-de-teste-123"}
    corpo[campo] = "marcador\ud800@teste.example.com"

    # content: o json.dumps escapa o substituto; o parâmetro json= não conseguiria codificá-lo.
    resposta = cliente_com_banco.post(
        "/api/sessao", content=json.dumps(corpo), headers={"Content-Type": "application/json"}
    )

    assert resposta.status_code == 422
    assert "marcador" not in resposta.text
    assert "set-cookie" not in resposta.headers
