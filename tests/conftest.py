import itertools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.banco import obter_sessao
from app.configuracoes import Configuracoes, obter_configuracoes
from app.main import app
from app.modelos import Base, Usuario
from app.servicos.senhas import gerar_hash_senha

SEGREDO_SESSAO_TESTE = "segredo-de-teste-fixo-com-mais-de-32-caracteres"
SENHA_TESTE = "senha-de-teste-123"

# Cada hash argon2 custa CPU; nos testes, o mesmo hash é reaproveitado por senha.
_hashes_por_senha: dict[str, str] = {}


@pytest.fixture
def cliente():
    cliente_teste = TestClient(app)
    yield cliente_teste
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def bloquear_env(monkeypatch):
    # Nenhum teste lê o .env real, nem por acidente.
    monkeypatch.setitem(Configuracoes.model_config, "env_file", None)
    obter_configuracoes.cache_clear()
    yield
    obter_configuracoes.cache_clear()


@pytest.fixture(autouse=True)
def segredo_sessao_teste(monkeypatch):
    monkeypatch.setattr("app.sessao_login.obter_segredo_sessao", lambda: SEGREDO_SESSAO_TESTE)


@pytest.fixture
def motor_teste():
    # StaticPool: o TestClient roda a rota em outra thread, e o SQLite em memória
    # só existe enquanto a mesma conexão estiver aberta.
    motor = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(motor)
    yield motor
    motor.dispose()


@pytest.fixture
def fabrica_teste(motor_teste):
    return sessionmaker(bind=motor_teste)


@pytest.fixture
def sessao_banco(fabrica_teste):
    with fabrica_teste() as sessao:
        yield sessao


@pytest.fixture
def cliente_com_banco(fabrica_teste):
    def obter_sessao_teste():
        with fabrica_teste() as sessao:
            yield sessao

    app.dependency_overrides[obter_sessao] = obter_sessao_teste
    # https: o cookie Secure não é enviado por http.
    cliente_teste = TestClient(app, base_url="https://testserver")
    yield cliente_teste
    app.dependency_overrides.clear()


@pytest.fixture
def criar_usuario(fabrica_teste):
    contador = itertools.count(1)

    def criar(
        perfil,
        *,
        email=None,
        area=None,
        protegido=False,
        ativo=True,
        senha=SENHA_TESTE,
    ):
        numero = next(contador)
        if email is None:
            email = f"{perfil}.{numero}@teste.example.com"
        if area is None and perfil == "solicitante":
            area = "comercial"
        if senha not in _hashes_por_senha:
            _hashes_por_senha[senha] = gerar_hash_senha(senha)
        with fabrica_teste() as sessao:
            usuario = Usuario(
                nome=f"Pessoa {perfil} {numero}",
                email=email,
                hash_senha=_hashes_por_senha[senha],
                perfil=perfil,
                area=area,
                ativo=ativo,
                protegido=protegido,
            )
            sessao.add(usuario)
            sessao.commit()
            sessao.refresh(usuario)
            sessao.expunge(usuario)
        return usuario

    return criar


def entrar(cliente, email, senha=SENHA_TESTE):
    return cliente.post("/api/sessao", json={"email": email, "senha": senha})
