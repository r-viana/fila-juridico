import json

import pytest
from sqlalchemy import func, select

from app.modelos import Usuario
from conftest import entrar


def entrar_como_administrador(cliente, criar_usuario):
    administrador = criar_usuario("administrador")
    assert entrar(cliente, administrador.email).status_code == 200
    return administrador


def test_listar_usuarios_sem_login_da_401(cliente_com_banco):
    assert cliente_com_banco.get("/api/usuarios").status_code == 401


@pytest.mark.parametrize("perfil", ["juridico", "solicitante"])
def test_listar_usuarios_sem_ser_administrador_da_403(cliente_com_banco, criar_usuario, perfil):
    usuario = criar_usuario(perfil)
    entrar(cliente_com_banco, usuario.email)

    resposta = cliente_com_banco.get("/api/usuarios")

    assert resposta.status_code == 403
    assert resposta.json() == {"detail": "Você não tem permissão para esta ação."}


def test_administrador_lista_usuarios_sem_hash(cliente_com_banco, criar_usuario):
    criar_usuario("juridico")
    criar_usuario("solicitante")
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.get("/api/usuarios")

    assert resposta.status_code == 200
    usuarios = resposta.json()
    assert len(usuarios) == 3
    assert all("hash_senha" not in item for item in usuarios)


def test_criar_usuario_devolve_senha_temporaria_que_funciona(
    cliente_com_banco, criar_usuario, sessao_banco
):
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post(
        "/api/usuarios",
        json={
            "nome": "  Nova Pessoa  ",
            "email": "Nova.Pessoa@Teste.Example.com",
            "perfil": "solicitante",
            "area": "rh",
        },
    )

    assert resposta.status_code == 201
    assert resposta.headers["cache-control"] == "no-store"
    dados = resposta.json()
    assert dados["usuario"]["nome"] == "Nova Pessoa"
    assert dados["usuario"]["email"] == "nova.pessoa@teste.example.com"
    assert dados["usuario"]["ativo"] is True
    assert dados["usuario"]["protegido"] is False
    assert "hash_senha" not in dados["usuario"]
    assert len(dados["senha_temporaria"]) == 12

    gravado = sessao_banco.get(Usuario, dados["usuario"]["id"])
    assert gravado.email == "nova.pessoa@teste.example.com"
    assert gravado.hash_senha != dados["senha_temporaria"]

    login = entrar(cliente_com_banco, "nova.pessoa@teste.example.com", dados["senha_temporaria"])
    assert login.status_code == 200
    assert login.json()["usuario"]["perfil"] == "solicitante"


def test_email_repetido_com_outras_maiusculas_da_409(cliente_com_banco, criar_usuario):
    criar_usuario("juridico", email="repetido@teste.example.com", ativo=False)
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post(
        "/api/usuarios",
        json={"nome": "Outra Pessoa", "email": "REPETIDO@teste.example.com", "perfil": "juridico"},
    )

    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Já existe um usuário com este e-mail."}


@pytest.mark.parametrize(
    "corpo",
    [
        {"nome": "Pessoa", "email": "a@teste.example.com", "perfil": "solicitante"},
        {"nome": "Pessoa", "email": "a@teste.example.com", "perfil": "juridico", "area": "rh"},
        {"nome": "Pessoa", "email": "a@teste.example.com", "perfil": "diretor"},
        {
            "nome": "Pessoa",
            "email": "a@teste.example.com",
            "perfil": "juridico",
            "protegido": True,
        },
    ],
    ids=["solicitante_sem_area", "juridico_com_area", "perfil_invalido", "campo_extra_protegido"],
)
def test_criar_usuario_com_dados_invalidos_da_422(cliente_com_banco, criar_usuario, corpo):
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post("/api/usuarios", json=corpo)

    assert resposta.status_code == 422


def test_criar_usuario_sem_ser_administrador_da_403(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("juridico")
    entrar(cliente_com_banco, usuario.email)

    resposta = cliente_com_banco.post(
        "/api/usuarios",
        json={"nome": "Pessoa", "email": "b@teste.example.com", "perfil": "juridico"},
    )

    assert resposta.status_code == 403


def test_desativar_usuario_comum_corta_o_login(cliente_com_banco, criar_usuario):
    alvo = criar_usuario("solicitante")
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post(f"/api/usuarios/{alvo.id}/desativar")

    assert resposta.status_code == 200
    assert resposta.json()["ativo"] is False
    assert entrar(cliente_com_banco, alvo.email).status_code == 401


def test_desativar_conta_protegida_da_403(cliente_com_banco, criar_usuario, sessao_banco):
    protegida = criar_usuario("juridico", protegido=True)
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post(f"/api/usuarios/{protegida.id}/desativar")

    assert resposta.status_code == 403
    assert resposta.json() == {
        "detail": "Contas da demonstração são protegidas e não podem ser desativadas."
    }
    assert sessao_banco.get(Usuario, protegida.id).ativo is True


def test_administrador_nao_desativa_a_si_mesmo(cliente_com_banco, criar_usuario, sessao_banco):
    administrador = entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post(f"/api/usuarios/{administrador.id}/desativar")

    assert resposta.status_code == 403
    assert resposta.json() == {"detail": "Você não pode desativar a sua própria conta."}
    assert sessao_banco.get(Usuario, administrador.id).ativo is True


def test_desativar_id_inexistente_da_404(cliente_com_banco, criar_usuario):
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post("/api/usuarios/9999/desativar")

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Usuário não encontrado."}


def contar_usuarios(sessao):
    return sessao.scalar(select(func.count()).select_from(Usuario))


@pytest.mark.parametrize(
    "campo, valor",
    [("nome", "Pessoa\x00Nova"), ("email", "nova\x00@teste.example.com")],
    ids=["nome", "email"],
)
def test_caractere_nulo_na_criacao_da_422_sem_criar(
    cliente_com_banco, criar_usuario, sessao_banco, campo, valor
):
    entrar_como_administrador(cliente_com_banco, criar_usuario)
    corpo = {"nome": "Pessoa", "email": "nova@teste.example.com", "perfil": "juridico"}
    corpo[campo] = valor

    resposta = cliente_com_banco.post("/api/usuarios", json=corpo)

    # O SQLite aceita o caractere: só o 422 prova que a recusa acontece antes do banco.
    assert resposta.status_code == 422
    assert contar_usuarios(sessao_banco) == 1


@pytest.mark.parametrize("campo", ["nome", "email"])
@pytest.mark.parametrize("sem_perfil", [False, True], ids=["completo", "sem_perfil"])
def test_substituto_isolado_na_criacao_da_422_sem_ecoar(
    cliente_com_banco, criar_usuario, sessao_banco, campo, sem_perfil
):
    entrar_como_administrador(cliente_com_banco, criar_usuario)
    corpo = {"nome": "Pessoa", "email": "nova@teste.example.com", "perfil": "juridico"}
    corpo[campo] = "marcador\ud800@teste.example.com"
    if sem_perfil:
        # O erro de campo ausente ecoa o corpo inteiro.
        del corpo["perfil"]

    resposta = cliente_com_banco.post(
        "/api/usuarios", content=json.dumps(corpo), headers={"Content-Type": "application/json"}
    )

    assert resposta.status_code == 422
    assert "marcador" not in resposta.text
    assert contar_usuarios(sessao_banco) == 1


@pytest.mark.parametrize("usuario_id", [0, -1, 2147483648])
def test_desativar_id_fora_do_intervalo_da_422(cliente_com_banco, criar_usuario, usuario_id):
    entrar_como_administrador(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.post(f"/api/usuarios/{usuario_id}/desativar")

    assert resposta.status_code == 422
