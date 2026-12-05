"""Cria ou restaura as contas de demonstração e o administrador inicial.

Uso local, pelo usuário: python -m app.criar_dados_exemplo
"""

import sys
from typing import NoReturn

from app.banco import obter_fabrica_sessao
from app.configuracoes import obter_configuracoes
from app.demonstracao import CONTAS_DEMONSTRACAO
from app.esquemas.usuarios import email_tem_formato_valido, normalizar_email
from app.servicos.dados_exemplo import (
    ContaNaoProtegida,
    garantir_administrador_inicial,
    garantir_contas_demonstracao,
)

TAMANHO_MINIMO_SENHA_ADMIN = 12


def _encerrar_com_erro(mensagem: str) -> NoReturn:
    # Mensagens fixas: nenhum valor do .env aparece na saída.
    print(mensagem, file=sys.stderr)
    sys.exit(1)


def executar() -> None:
    configuracoes = obter_configuracoes()
    nome_admin = configuracoes.admin_nome
    email_admin = configuracoes.admin_email
    senha_admin = configuracoes.admin_senha

    email_normalizado = normalizar_email(email_admin) if email_admin is not None else None
    if (
        nome_admin is None
        or email_normalizado is None
        or not email_tem_formato_valido(email_normalizado)
        or senha_admin is None
        or len(senha_admin.get_secret_value()) < TAMANHO_MINIMO_SENHA_ADMIN
    ):
        _encerrar_com_erro(
            "Defina no .env ADMIN_NOME, ADMIN_EMAIL (e-mail em formato válido) "
            "e ADMIN_SENHA (12 caracteres ou mais)."
        )

    # Sem esta recusa, o upsert trocaria a senha pública da conta de demonstração pela ADMIN_SENHA.
    if email_normalizado in {conta.email for conta in CONTAS_DEMONSTRACAO}:
        _encerrar_com_erro("ADMIN_EMAIL não pode ser o e-mail de uma conta de demonstração.")

    with obter_fabrica_sessao()() as sessao:
        quantidade = garantir_contas_demonstracao(sessao)
        print(f"Contas de demonstração garantidas: {quantidade}")
        try:
            garantir_administrador_inicial(
                sessao, nome_admin, email_normalizado, senha_admin.get_secret_value()
            )
        except ContaNaoProtegida:
            _encerrar_com_erro(
                "ADMIN_EMAIL já é de um usuário não protegido; ele não foi alterado. "
                "Use outro e-mail."
            )
        print("Administrador inicial garantido.")


if __name__ == "__main__":
    executar()
