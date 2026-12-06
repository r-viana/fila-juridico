"""Confere a chave da Groq e a maior chamada real de cada funcionalidade de IA.

Uso local, pelo usuário: python -m app.verificar_ia
Faz uma chamada real, que consome cota. Não acessa o banco e nunca imprime a chave.
Hoje só existe a sugestão de preenchimento (instruções, esquema e teto de saída são os dela).
"""

import sys
from itertools import count

from app.configuracoes import obter_configuracoes
from app.servicos import limites_ia, sugestao_pedido
from app.servicos.provedor_ia import (
    MODELO,
    ChaveOuModeloRecusado,
    Consumo,
    ConteudoGrandeDemais,
    ErroIA,
    EsquemaRecusado,
    IANaoConfigurada,
    LimiteDoProvedor,
    ProvedorGroq,
    ProvedorInstavel,
    RespostaInutilizavel,
    serializar_esquema,
)


def montar_texto(tamanho: int = sugestao_pedido.TAMANHO_MAXIMO_TEXTO) -> str:
    """E-mail fictício com exatamente `tamanho` caracteres, como o texto colado."""
    partes = [
        "Olá, Jurídico. Precisamos revisar o contrato com a Empresa Fictícia de Testes "
        "Ltda., CNPJ 12.345.678/0001-95, para hospedagem dos sistemas internos. A vigência "
        "é de 12 meses. O valor total é de R$ 120.000,00. Não há contrato anterior. "
        "Queremos assinar até 15/03/2027.\n"
    ]
    acumulado = len(partes[0])
    for numero in count(1):
        if acumulado >= tamanho:
            break
        paragrafo = (
            f"Ponto de atenção {numero}: a área pede que o fornecedor mantenha cópia de "
            "segurança diária, avise falhas em até uma hora e trate os dados com "
            "confidencialidade durante todo o serviço.\n"
        )
        partes.append(paragrafo)
        acumulado += len(paragrafo)
    return "".join(partes)[:tamanho]


def descrever_falha(erro: ErroIA) -> str:
    http = f"HTTP {erro.codigo_http}" if erro.codigo_http is not None else None
    detalhe = http or erro.classe_erro or "sem detalhe"
    if isinstance(erro, IANaoConfigurada):
        return "GROQ_API_KEY ausente ou em formato inválido no .env."
    if isinstance(erro, ChaveOuModeloRecusado):
        return (
            f"Chave ou modelo recusado ({detalhe}). Confira se a chave está ativa e se o "
            f"projeto na Groq tem acesso ao modelo {MODELO}."
        )
    if isinstance(erro, EsquemaRecusado):
        return (
            f"A Groq recusou o pedido ({detalhe}): esquema ou parâmetro não aceito. "
            "Não adianta repetir; é preciso corrigir o código."
        )
    if isinstance(erro, ConteudoGrandeDemais):
        return (
            f"Pedido grande demais ({detalhe}). Compare os limites do console da Groq com o "
            "teto por chamada em limites_ia.py."
        )
    if isinstance(erro, LimiteDoProvedor):
        return (
            f"Limite da Groq atingido ({detalhe}). Aguarde {erro.aguardar_segundos} s "
            "antes de rodar de novo."
        )
    if isinstance(erro, RespostaInutilizavel):
        return (
            f"Resposta cortada, inválida ou fora do esquema (motivo de término: "
            f"{erro.motivo_termino or 'não informado'}). Não é repetida automaticamente."
        )
    if isinstance(erro, ProvedorInstavel):
        return (
            f"A Groq não respondeu como esperado ({detalhe}): erro no servidor, tempo "
            "esgotado, rede ou redirecionamento. Tente de novo mais tarde."
        )
    return f"Falha na IA ({detalhe})."


def _imprimir_consumo(consumo: Consumo | None, estimativa: int, max_saida: int) -> None:
    if consumo is None:
        print("Consumo: não informado pela Groq.")
        return
    raciocinio = "não informado" if consumo.raciocinio is None else consumo.raciocinio
    print(f"Entrada: {consumo.entrada} tokens (estimativa: {estimativa})")
    print(f"Saída: {consumo.saida} tokens (teto: {max_saida})")
    print(f"Raciocínio (dentro da saída): {raciocinio}")
    print(
        f"Total: {consumo.total} tokens (reserva: {estimativa + max_saida}; "
        f"teto por chamada: {limites_ia.TETO_POR_CHAMADA})"
    )
    if consumo.entrada > estimativa:
        print(
            "ATENÇÃO: a entrada real passou da estimativa. Reduza CARACTERES_POR_TOKEN em "
            "app/servicos/limites_ia.py antes de publicar."
        )


def executar() -> None:
    chave = obter_configuracoes().groq_api_key
    if chave is None:
        print(descrever_falha(IANaoConfigurada()), file=sys.stderr)
        sys.exit(1)

    mensagem = sugestao_pedido.montar_mensagem(montar_texto())
    max_saida = limites_ia.MAX_SAIDA_SUGESTAO
    estimativa = limites_ia.estimar_tokens(
        sugestao_pedido.INSTRUCOES,
        serializar_esquema(sugestao_pedido.RespostaSugestao),
        mensagem,
    )
    print(
        f"Modelo: {MODELO}. Sugestão de preenchimento com texto fictício de "
        f"{sugestao_pedido.TAMANHO_MAXIMO_TEXTO} caracteres."
    )

    try:
        resposta = ProvedorGroq(chave).gerar(
            operacao=sugestao_pedido.OPERACAO,
            instrucoes=sugestao_pedido.INSTRUCOES,
            texto=mensagem,
            modelo_resposta=sugestao_pedido.RespostaSugestao,
            max_saida=max_saida,
        )
    except ErroIA as erro:
        print(f"Falhou: {descrever_falha(erro)}", file=sys.stderr)
        if erro.consumo is not None:
            _imprimir_consumo(erro.consumo, estimativa, max_saida)
        sys.exit(1)

    _imprimir_consumo(resposta.consumo, estimativa, max_saida)
    print(f"Motivo de término: {resposta.motivo_termino}")
    itens = len(resposta.dados.campos) + len(resposta.dados.selecoes)
    print(f"IA OK: saída estruturada válida, tipo {resposta.dados.tipo}, com {itens} item(ns).")


if __name__ == "__main__":
    executar()
