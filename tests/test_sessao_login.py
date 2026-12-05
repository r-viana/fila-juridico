import json

from fastapi.testclient import TestClient
from itsdangerous.encoding import base64_encode

from app.main import app
from conftest import entrar


def test_login_grava_cookie_com_atributos_seguros(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("juridico")

    resposta = entrar(cliente_com_banco, usuario.email)

    assert resposta.status_code == 200
    partes = [parte.strip().lower() for parte in resposta.headers["set-cookie"].split(";")]
    assert partes[0].startswith("sessao=")
    assert "httponly" in partes
    assert "secure" in partes
    assert "samesite=lax" in partes
    assert "max-age=43200" in partes
    assert "path=/" in partes


def test_cookie_adulterado_da_401(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("juridico")
    administrador = criar_usuario("administrador")
    entrar(cliente_com_banco, usuario.email)
    valor_original = cliente_com_banco.cookies.get("sessao")

    # Troca o conteúdo assinado pelo id de outro usuário, mantendo a assinatura original.
    _, carimbo, assinatura = valor_original.split(".")
    conteudo_falso = base64_encode(json.dumps({"usuario_id": administrador.id})).decode()
    valor_adulterado = f"{conteudo_falso}.{carimbo}.{assinatura}"
    cliente_original = TestClient(
        app, base_url="https://testserver", cookies={"sessao": valor_original}
    )
    cliente_adulterado = TestClient(
        app, base_url="https://testserver", cookies={"sessao": valor_adulterado}
    )

    assert cliente_original.get("/api/sessao").status_code == 200
    assert cliente_adulterado.get("/api/sessao").status_code == 401


def test_sessao_expirada_da_401(cliente_com_banco, criar_usuario, monkeypatch):
    usuario = criar_usuario("juridico")
    entrar(cliente_com_banco, usuario.email)
    assert cliente_com_banco.get("/api/sessao").status_code == 200

    monkeypatch.setattr("app.sessao_login.DURACAO_SESSAO_SEGUNDOS", -1)

    assert cliente_com_banco.get("/api/sessao").status_code == 401


def test_depois_do_logout_a_sessao_da_401(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("juridico")
    entrar(cliente_com_banco, usuario.email)
    assert cliente_com_banco.get("/api/sessao").status_code == 200

    resposta = cliente_com_banco.delete("/api/sessao")

    assert resposta.status_code == 204
    assert cliente_com_banco.get("/api/sessao").status_code == 401
