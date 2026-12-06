"""Confere a chave da Groq e a maior chamada real de cada funcionalidade de IA.

Uso local, pelo usuário:
    python -m app.verificar_ia               (sugestão de preenchimento)
    python -m app.verificar_ia conferencia   (maior parte da conferência da minuta)
Cada execução faz uma chamada real, que consome cota; as duas seguidas tenderiam a passar do
limite de tokens por minuto, então espere um minuto entre elas. Não acessa o banco e nunca
imprime a chave.
"""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from itertools import count

from app.configuracoes import obter_configuracoes
from app.servicos import comparacao_minuta, limites_ia, sugestao_pedido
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
    RespostaEstrita,
    RespostaInutilizavel,
    serializar_esquema,
)
from app.tipos_demanda import obter_tipo

SUGESTAO = "sugestao"
CONFERENCIA = "conferencia"
# O único tipo conferível hoje.
CODIGO_TIPO_CONFERIDO = "contrato_fornecedor"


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


def montar_texto_conferencia(tamanho: int) -> str:
    """Minuta fictícia com exatamente `tamanho` caracteres, como a maior parte de um PDF."""
    partes = [
        "MINUTA DE CONTRATO DE PRESTAÇÃO DE SERVIÇOS (documento fictício)\n"
        "Contratante: Empresa Exemplo Ltda. Contratada: Empresa Fictícia de Testes Ltda., "
        "CNPJ 12.345.678/0001-95.\n"
        "O valor total do contrato é de R$ 120.000,00. A vigência é de 12 meses.\n"
    ]
    acumulado = len(partes[0])
    for numero in count(1):
        if acumulado >= tamanho:
            break
        paragrafo = (
            f"Cláusula {numero}: a contratada manterá cópia de segurança diária, comunicará "
            "falhas à contratante em até uma hora e tratará os dados recebidos com "
            "confidencialidade durante toda a execução dos serviços.\n"
        )
        partes.append(paragrafo)
        acumulado += len(paragrafo)
    return "".join(partes)[:tamanho]


@dataclass(frozen=True)
class _Chamada:
    """A maior chamada de uma funcionalidade, com o esquema e o teto de saída reais."""

    descricao: str
    operacao: str
    instrucoes: str
    mensagem: str
    modelo_resposta: type[RespostaEstrita]
    max_saida: int
    resumir: Callable[[RespostaEstrita], str]


def _montar_chamada_sugestao() -> _Chamada:
    return _Chamada(
        descricao=(
            "Sugestão de preenchimento com texto fictício de "
            f"{sugestao_pedido.TAMANHO_MAXIMO_TEXTO} caracteres."
        ),
        operacao=sugestao_pedido.OPERACAO,
        instrucoes=sugestao_pedido.INSTRUCOES,
        mensagem=sugestao_pedido.montar_mensagem(montar_texto()),
        modelo_resposta=sugestao_pedido.RespostaSugestao,
        max_saida=limites_ia.MAX_SAIDA_SUGESTAO,
        resumir=lambda dados: (
            f"tipo {dados.tipo}, com {len(dados.campos) + len(dados.selecoes)} item(ns)"
        ),
    )


def _montar_chamada_conferencia() -> _Chamada:
    tipo = obter_tipo(CODIGO_TIPO_CONFERIDO)
    tamanho = comparacao_minuta.calcular_tamanho_parte(tipo)
    return _Chamada(
        descricao=f"Conferência da minuta com uma parte fictícia de {tamanho} caracteres.",
        operacao=comparacao_minuta.OPERACAO,
        instrucoes=comparacao_minuta.montar_instrucoes(tipo),
        mensagem=comparacao_minuta.montar_mensagem(montar_texto_conferencia(tamanho)),
        modelo_resposta=comparacao_minuta.RespostaConferencia,
        max_saida=limites_ia.MAX_SAIDA_CONFERENCIA,
        resumir=lambda dados: f"com {len(dados.ocorrencias)} ocorrência(s)",
    )


_MONTADORES = {SUGESTAO: _montar_chamada_sugestao, CONFERENCIA: _montar_chamada_conferencia}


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


def executar(funcionalidade: str = SUGESTAO) -> None:
    chave = obter_configuracoes().groq_api_key
    if chave is None:
        print(descrever_falha(IANaoConfigurada()), file=sys.stderr)
        sys.exit(1)

    chamada = _MONTADORES[funcionalidade]()
    estimativa = limites_ia.estimar_tokens(
        chamada.instrucoes,
        serializar_esquema(chamada.modelo_resposta),
        chamada.mensagem,
    )
    print(f"Modelo: {MODELO}. {chamada.descricao}")

    try:
        resposta = ProvedorGroq(chave).gerar(
            operacao=chamada.operacao,
            instrucoes=chamada.instrucoes,
            texto=chamada.mensagem,
            modelo_resposta=chamada.modelo_resposta,
            max_saida=chamada.max_saida,
        )
    except ErroIA as erro:
        print(f"Falhou: {descrever_falha(erro)}", file=sys.stderr)
        if erro.consumo is not None:
            _imprimir_consumo(erro.consumo, estimativa, chamada.max_saida)
        sys.exit(1)

    _imprimir_consumo(resposta.consumo, estimativa, chamada.max_saida)
    print(f"Motivo de término: {resposta.motivo_termino}")
    print(f"IA OK: saída estruturada válida, {chamada.resumir(resposta.dados)}.")


def principal(argumentos: list[str] | None = None) -> None:
    analisador = argparse.ArgumentParser(prog="python -m app.verificar_ia")
    analisador.add_argument(
        "funcionalidade", nargs="?", choices=tuple(_MONTADORES), default=SUGESTAO
    )
    executar(analisador.parse_args(argumentos).funcionalidade)


if __name__ == "__main__":
    principal()
