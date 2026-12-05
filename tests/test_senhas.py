from app.servicos.senhas import (
    ALFABETO_SENHA_TEMPORARIA,
    gerar_hash_senha,
    gerar_senha_temporaria,
    verificar_senha,
)


def test_hash_nao_e_a_senha_e_verifica_corretamente():
    hash_senha = gerar_hash_senha("senha-de-teste-123")

    assert hash_senha != "senha-de-teste-123"
    assert verificar_senha("senha-de-teste-123", hash_senha) is True
    assert verificar_senha("senha-errada-123", hash_senha) is False


def test_senha_temporaria_tem_12_caracteres_do_alfabeto_sem_ambiguos():
    senha = gerar_senha_temporaria()

    assert len(senha) == 12
    assert set(senha) <= set(ALFABETO_SENHA_TEMPORARIA)
    assert not set("0O1lI") & set(ALFABETO_SENHA_TEMPORARIA)
    assert gerar_senha_temporaria() != senha
