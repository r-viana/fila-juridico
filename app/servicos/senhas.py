import secrets
from functools import lru_cache

from pwdlib import PasswordHash

# Sem caracteres ambíguos (0, O, 1, l, I), porque a senha temporária é copiada à mão.
ALFABETO_SENHA_TEMPORARIA = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TAMANHO_SENHA_TEMPORARIA = 12

_calculadora_hash = PasswordHash.recommended()


def gerar_hash_senha(senha: str) -> str:
    return _calculadora_hash.hash(senha)


def verificar_senha(senha: str, hash_senha: str) -> bool:
    return _calculadora_hash.verify(senha, hash_senha)


@lru_cache
def obter_hash_ficticio() -> str:
    # Usado no login com e-mail inexistente, para o tempo de resposta ficar parecido com
    # o de um e-mail existente. Calculado no primeiro uso, e não na importação.
    return gerar_hash_senha(secrets.token_urlsafe(16))


def gerar_senha_temporaria() -> str:
    return "".join(
        secrets.choice(ALFABETO_SENHA_TEMPORARIA) for _ in range(TAMANHO_SENHA_TEMPORARIA)
    )
