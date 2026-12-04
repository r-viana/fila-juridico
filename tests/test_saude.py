import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import ArgumentError, OperationalError
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.main import app
from app.servicos.saude import verificar_banco


class ResultadoFalso:
    def scalar_one(self):
        return 1


class SessaoFalsa:
    def execute(self, *argumentos, **opcoes):
        return ResultadoFalso()


class SessaoComFalha:
    def execute(self, *argumentos, **opcoes):
        raise OperationalError("SELECT 1", None, Exception("senha-sentinela"))


class SessaoComErroDeProgramacao:
    def execute(self, *argumentos, **opcoes):
        raise ArgumentError("erro de programação simulado")


def test_verificar_banco_com_sessao_real_sqlite():
    # Uma sessão real pega o erro de chamar execute("SELECT 1") sem text().
    with Session(create_engine("sqlite://")) as sessao:
        assert verificar_banco(sessao) is True


def test_verificar_banco_nao_mascara_erro_de_programacao():
    with pytest.raises(ArgumentError):
        verificar_banco(SessaoComErroDeProgramacao())


def test_saude_responde_ok_com_banco_conectado(cliente):
    app.dependency_overrides[obter_sessao] = lambda: SessaoFalsa()

    resposta = cliente.get("/api/saude")

    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok", "banco": "conectado"}


def test_saude_responde_503_sem_vazar_detalhes(cliente):
    app.dependency_overrides[obter_sessao] = lambda: SessaoComFalha()

    resposta = cliente.get("/api/saude")

    assert resposta.status_code == 503
    assert resposta.json() == {"status": "erro", "banco": "indisponivel"}
    assert "senha-sentinela" not in resposta.text
