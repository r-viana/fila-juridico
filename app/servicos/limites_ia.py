"""Orçamento de tokens e limites de uso da IA: uma conta só para todas as funcionalidades.

A reserva é gravada antes da chamada, com a linha de controle_ia travada, e acertada
depois com o consumo real. Local e produção compartilham os contadores.
"""

import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.modelos import ControleIA, UsoIA
from app.servicos import datas
from app.servicos.provedor_ia import ErroIA, RespostaEstrita, RespostaIA

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- orçamento

# Calibrar com python -m app.verificar_ia: o consumo real não pode passar da estimativa.
CARACTERES_POR_TOKEN = 3
TETO_POR_CHAMADA = 7_500

# O teto de saída inclui o raciocínio.
MAX_SAIDA_CONFERENCIA = 2_000
MAX_SAIDA_SUGESTAO = 2_500

MAXIMO_TOKENS_TEXTO_PARTE = 4_500
MAXIMO_CARACTERES_TEXTO_COLADO = 6_000

# ---------------------------------------------------------------- limites

LIMITE_TOKENS_MINUTO = 7_500
LIMITE_TOKENS_DIA = 180_000
LIMITE_CHAMADAS_USUARIO_DIA = 30
JANELA_MINUTO = timedelta(seconds=60)
JANELA_DIA = timedelta(hours=24)

ID_CONTROLE = 1
COMANDOS_TRAVA_POSTGRESQL = ("SET LOCAL lock_timeout = '2s'",)
# lock_not_available: a espera passou do lock_timeout.
SQLSTATE_TRAVA_NAO_OBTIDA = "55P03"


class IAFechada(Exception):
    """Sem a linha de controle_ia, nenhuma chamada é feita."""


class TravaNaoObtida(Exception):
    pass


class LimiteExcedido(Exception):
    def __init__(self, aguardar_segundos: int) -> None:
        super().__init__("limite de uso da IA")
        self.aguardar_segundos = aguardar_segundos


@dataclass(frozen=True)
class RegistroUso:
    usuario_id: int
    tokens: int
    criado_em: datetime


def estimar_tokens(*textos: str) -> int:
    return math.ceil(sum(len(texto) for texto in textos) / CARACTERES_POR_TOKEN)


def calcular_reserva(instrucoes: str, esquema: str, texto: str, max_saida: int) -> int:
    return estimar_tokens(instrucoes, esquema, texto) + max_saida


def calcular_caracteres_parte(instrucoes: str, esquema: str) -> int:
    """Tamanho máximo do texto de uma parte da conferência, já com a sobreposição.

    Delimitadores acrescentados em volta do texto devem entrar em `instrucoes` ou caber
    neste tamanho.
    """
    disponivel = TETO_POR_CHAMADA - estimar_tokens(instrucoes, esquema) - MAX_SAIDA_CONFERENCIA
    tokens = min(MAXIMO_TOKENS_TEXTO_PARTE, disponivel)
    if tokens <= 0:
        raise ValueError("Instruções e esquema não deixam espaço para o texto")
    return tokens * CARACTERES_POR_TOKEN


def _com_fuso(momento: datetime) -> datetime:
    # O SQLite devolve datetime sem fuso; ele é tratado como UTC.
    return momento if momento.tzinfo is not None else momento.replace(tzinfo=UTC)


def _espera_por_tokens(
    usos: list[RegistroUso], tokens: int, limite: int, janela: timedelta, agora: datetime
) -> timedelta:
    na_janela = [uso for uso in usos if uso.criado_em > agora - janela]
    total = sum(uso.tokens for uso in na_janela) + tokens
    espera = timedelta(0)
    for uso in na_janela:
        if total <= limite:
            break
        total -= uso.tokens
        espera = uso.criado_em + janela - agora
    return espera


def calcular_espera(
    usos: Iterable[RegistroUso], usuario_id: int, tokens: int, agora: datetime
) -> int:
    """Segundos até a chamada caber nos três limites; 0 se já cabe. Janelas deslizantes."""
    if tokens > min(TETO_POR_CHAMADA, LIMITE_TOKENS_MINUTO):
        # Nenhuma espera resolveria: é erro de quem montou a chamada.
        raise ValueError("Chamada acima do teto de tokens")
    ordenados = sorted(usos, key=lambda uso: uso.criado_em)
    espera = max(
        _espera_por_tokens(ordenados, tokens, LIMITE_TOKENS_MINUTO, JANELA_MINUTO, agora),
        _espera_por_tokens(ordenados, tokens, LIMITE_TOKENS_DIA, JANELA_DIA, agora),
    )
    do_usuario = [
        uso
        for uso in ordenados
        if uso.usuario_id == usuario_id and uso.criado_em > agora - JANELA_DIA
    ]
    excedentes = len(do_usuario) - LIMITE_CHAMADAS_USUARIO_DIA + 1
    if excedentes > 0:
        espera = max(espera, do_usuario[excedentes - 1].criado_em + JANELA_DIA - agora)
    if espera <= timedelta(0):
        return 0
    return math.ceil(espera.total_seconds())


# ---------------------------------------------------------------- banco


def ia_aberta(sessao: Session) -> bool:
    try:
        return sessao.get(ControleIA, ID_CONTROLE) is not None
    except SQLAlchemyError as erro:
        # Na dúvida, fechada: a IA indisponível não pode derrubar a tela.
        logger.warning("IA: falha ao ler o controle (%s)", type(erro).__name__)
        sessao.rollback()
        return False


def montar_comandos_trava(sessao: Session) -> tuple[str, ...]:
    # O SQLite dos testes não tem lock_timeout.
    if sessao.get_bind().dialect.name != "postgresql":
        return ()
    return COMANDOS_TRAVA_POSTGRESQL


def consulta_controle_travado():
    return select(ControleIA.id).where(ControleIA.id == ID_CONTROLE).with_for_update()


def travar_controle(sessao: Session) -> None:
    """Serializa as reservas até o fim da transação."""
    for comando in montar_comandos_trava(sessao):
        sessao.execute(text(comando))
    if sessao.scalar(consulta_controle_travado()) is None:
        raise IAFechada()


def calcular_espera_atual(sessao: Session, usuario_id: int, tokens: int) -> int:
    """calcular_espera sobre os usos gravados. Só lê."""
    agora = datas.agora_utc()
    linhas = sessao.execute(
        select(UsoIA.usuario_id, UsoIA.tokens, UsoIA.criado_em).where(
            UsoIA.criado_em > agora - JANELA_DIA
        )
    )
    usos = [
        RegistroUso(linha.usuario_id, linha.tokens, _com_fuso(linha.criado_em))
        for linha in linhas
    ]
    return calcular_espera(usos, usuario_id, tokens, agora)


def conferir_limites(sessao: Session, usuario_id: int, tokens: int) -> None:
    """Para reservar, chamar com controle_ia travada, senão duas reservas passam pela mesma
    soma.
    """
    espera = calcular_espera_atual(sessao, usuario_id, tokens)
    if espera > 0:
        raise LimiteExcedido(espera)


def registrar_uso(sessao: Session, usuario_id: int, funcionalidade: str, tokens: int) -> int:
    """Sem commit."""
    uso = UsoIA(
        usuario_id=usuario_id,
        funcionalidade=funcionalidade,
        tokens=tokens,
        criado_em=datas.agora_utc(),
    )
    sessao.add(uso)
    sessao.flush()
    return uso.id


def reservar(sessao: Session, usuario_id: int, funcionalidade: str, tokens: int) -> int:
    """Trava, confere, insere e faz commit. Devolve o id do uso.

    Quem chama não pode ter escrita pendente e deve copiar antes o que precisar dos objetos
    carregados: depois do commit, acessá-los abriria outra transação durante a chamada.
    """
    try:
        travar_controle(sessao)
        conferir_limites(sessao, usuario_id, tokens)
        uso_id = registrar_uso(sessao, usuario_id, funcionalidade, tokens)
        sessao.commit()
    except OperationalError as erro:
        sessao.rollback()
        if getattr(erro.orig, "sqlstate", None) != SQLSTATE_TRAVA_NAO_OBTIDA:
            raise
        raise TravaNaoObtida() from None
    except Exception:
        sessao.rollback()
        raise
    return uso_id


def acertar_uso(sessao: Session, uso_id: int, tokens: int) -> None:
    try:
        sessao.execute(update(UsoIA).where(UsoIA.id == uso_id).values(tokens=tokens))
        sessao.commit()
    except SQLAlchemyError as erro:
        # A reserva continua valendo, e o resultado da chamada já feita não se perde.
        logger.warning("IA: falha ao acertar o uso (%s)", type(erro).__name__)
        sessao.rollback()


def chamar_com_reserva[Modelo: RespostaEstrita](
    sessao: Session,
    uso_id: int,
    reserva: int,
    chamada: Callable[[], RespostaIA[Modelo]],
) -> RespostaIA[Modelo]:
    """Faz a chamada já reservada e deixa em usos_ia o que ela custou.

    Uma exceção que não seja ErroIA mantém a reserva.
    """
    try:
        resposta = chamada()
    except ErroIA as erro:
        acertar_uso(sessao, uso_id, erro.tokens_a_registrar(reserva))
        raise
    acertar_uso(sessao, uso_id, reserva if resposta.consumo is None else resposta.consumo.total)
    return resposta
