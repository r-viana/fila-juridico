"""Confere o acesso ao Supabase Storage: envia, baixa e remove um PDF mínimo.

Uso local, pelo usuário: python -m app.verificar_armazenamento
Nunca imprime a chave nem a URL.
"""

import sys
from uuid import uuid4

from app.configuracoes import obter_configuracoes
from app.servicos.armazenamento import ArmazenamentoSupabase, ErroArmazenamento

PDF_VERIFICACAO = b"%PDF-1.4\n% verificacao do armazenamento\n%%EOF\n"


def _descrever_falha(erro: ErroArmazenamento) -> str:
    if erro.codigo_http is not None:
        return f"HTTP {erro.codigo_http}"
    if erro.classe_erro is not None:
        return f"sem resposta ({erro.classe_erro})"
    return "erro no armazenamento"


def _falhar(operacao: str, descricao: str) -> None:
    print(f"Falhou em {operacao}: {descricao}", file=sys.stderr)
    sys.exit(1)


def executar() -> None:
    configuracoes = obter_configuracoes()
    if configuracoes.supabase_url is None or configuracoes.supabase_chave_secreta is None:
        print("Defina SUPABASE_URL e SUPABASE_CHAVE_SECRETA no .env.", file=sys.stderr)
        sys.exit(1)

    armazenamento = ArmazenamentoSupabase(
        configuracoes.supabase_url, configuracoes.supabase_chave_secreta
    )
    caminho = f"verificacao/{uuid4().hex}.pdf"

    try:
        armazenamento.enviar(caminho, PDF_VERIFICACAO, "application/pdf")
    except ErroArmazenamento as erro:
        _falhar("enviar", _descrever_falha(erro))

    try:
        baixado = armazenamento.baixar(caminho)
    except ErroArmazenamento as erro:
        _falhar("baixar", _descrever_falha(erro))
    if baixado != PDF_VERIFICACAO:
        _falhar("baixar", "conteúdo diferente do enviado")

    try:
        armazenamento.remover(caminho)
    except ErroArmazenamento as erro:
        _falhar("remover", _descrever_falha(erro))

    # Passo 4 só de diagnóstico: o resultado é impresso, mas não altera o código de saída.
    # Se o código não for 2xx nem 404, ele deve ser tratado como "já removido" no remover.
    try:
        codigo = armazenamento.remover(caminho)
        print(f"remover de novo: HTTP {codigo}")
    except ErroArmazenamento as erro:
        print(f"remover de novo: {_descrever_falha(erro)}")

    print("Armazenamento OK: enviar, baixar e remover funcionaram.")


if __name__ == "__main__":
    executar()
