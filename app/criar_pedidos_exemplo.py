"""Cria os pedidos de exemplo que ainda não existem. Não apaga nada.

Uso local, pelo usuário, depois de criar as contas de demonstração:
python -m app.criar_pedidos_exemplo
"""

import sys

from app.banco import obter_fabrica_sessao
from app.servicos.pedidos_exemplo import ContasDemonstracaoAusentes, criar_pedidos_exemplo

MENSAGEM_CONTAS_AUSENTES = (
    "Contas de demonstração ausentes ou com perfil inesperado. "
    "Rode antes: python -m app.criar_dados_exemplo"
)


def executar() -> None:
    with obter_fabrica_sessao()() as sessao:
        try:
            criados, pulados = criar_pedidos_exemplo(sessao)
        except ContasDemonstracaoAusentes:
            print(MENSAGEM_CONTAS_AUSENTES, file=sys.stderr)
            sys.exit(1)
    print(f"Pedidos de exemplo criados: {criados}. Já existentes (pulados): {pulados}.")


if __name__ == "__main__":
    executar()
