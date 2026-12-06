import pytest
from sqlalchemy import delete

from app.modelos import ControleIA
from app.servicos.provedor_ia import ProvedorNaoConfigurado, obter_provedor_ia
from conftest import URL_BANCO_FALSA, entrar, enviar_pedido, montar_pedido_valido

# A recusa da conta do QR está em test_rotas_apresentacao.py.
SITUACAO = "/api/ia/situacao"


def entrar_como(cliente, usuario):
    assert entrar(cliente, usuario.email).status_code == 200


def test_sem_login_responde_401(cliente_com_banco, provedor_ia_falso):
    assert cliente_com_banco.get(SITUACAO).status_code == 401


def test_administrador_nao_usa_ia(cliente_com_banco, criar_usuario, provedor_ia_falso):
    entrar_como(cliente_com_banco, criar_usuario("administrador"))

    assert cliente_com_banco.get(SITUACAO).status_code == 403


@pytest.mark.parametrize("perfil", ["solicitante", "juridico"])
def test_disponivel_para_quem_pode_usar(
    cliente_com_banco, criar_usuario, provedor_ia_falso, perfil
):
    entrar_como(cliente_com_banco, criar_usuario(perfil))

    resposta = cliente_com_banco.get(SITUACAO)

    assert resposta.status_code == 200
    assert resposta.json() == {"disponivel": True}
    assert provedor_ia_falso.chamadas == []


def test_sem_a_linha_de_controle_fica_indisponivel_e_pedido_segue(
    cliente_com_banco, criar_usuario, provedor_ia_falso, fabrica_teste, armazenamento_falso
):
    with fabrica_teste() as sessao:
        sessao.execute(delete(ControleIA))
        sessao.commit()
    entrar_como(cliente_com_banco, criar_usuario("solicitante"))

    assert cliente_com_banco.get(SITUACAO).json() == {"disponivel": False}
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201


def test_sem_chave_fica_indisponivel_e_pedido_segue(
    cliente_com_banco, criar_usuario, armazenamento_falso, monkeypatch
):
    # Sem override do provedor: vale a configuração real, sem GROQ_API_KEY.
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)
    assert isinstance(obter_provedor_ia(), ProvedorNaoConfigurado)
    entrar_como(cliente_com_banco, criar_usuario("solicitante"))

    assert cliente_com_banco.get(SITUACAO).json() == {"disponivel": False}
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201
