"""Conferência da minuta: uma parte do PDF por chamada, guardada em partes_conferencia.

Cada parte é reivindicada com controle_ia travada, na mesma transação da reserva de uso, e só
é gravada se a reivindicação ainda for a mesma. Se a função morrer no meio, a reivindicação
expira e outra chamada assume.

O texto extraído não é gravado: baixar e extrair o PDF de novo a cada parte é intencional.
"""

import hashlib
import json
import logging
import math
import uuid
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pypdf
from sqlalchemy import delete, select, text, update
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.esquemas.ia import ConferenciaPublica, ResultadoConferencia
from app.modelos import (
    FUNCIONALIDADE_CONFERENCIA_MINUTA,
    Anexo,
    ParteConferencia,
    Usuario,
)
from app.servicos import comparacao_minuta, datas, divisao_partes, limites_ia, texto_pdf
from app.servicos.armazenamento import Armazenamento
from app.servicos.pedidos import AnexoNaoEncontrado, anexo_conferivel, buscar_anexo_permitido
from app.servicos.provedor_ia import (
    MODELO,
    IANaoConfigurada,
    ProvedorIA,
    serializar_esquema,
)
from app.tipos_demanda import TipoDemanda, obter_tipo

logger = logging.getLogger(__name__)

VALIDADE_REIVINDICACAO = timedelta(seconds=90)
# Sugestão de quando consultar de novo uma parte que outra chamada está processando.
ESPERA_MAXIMA_EM_ANDAMENTO_SEGUNDOS = 15


class AnexoNaoConferivel(Exception):
    pass


@dataclass(frozen=True)
class AnexoAlvo:
    """Cópia do que a conferência usa: sobrevive aos rollbacks."""

    anexo_id: int
    caminho: str
    de_complemento: bool
    tipo: TipoDemanda
    dados: dict[str, str]
    faixa_valor: str | None


def buscar_alvo(sessao: Session, anexo_id: int, usuario: Usuario) -> AnexoAlvo:
    anexo = buscar_anexo_permitido(sessao, anexo_id, usuario)
    pedido = anexo.pedido
    if not anexo_conferivel(pedido.tipo, anexo.tipo_mime):
        raise AnexoNaoConferivel()
    return AnexoAlvo(
        anexo_id=anexo.id,
        caminho=anexo.caminho,
        de_complemento=anexo.campo is None,
        tipo=obter_tipo(pedido.tipo),
        dados=dict(pedido.dados),
        faixa_valor=pedido.faixa_valor,
    )


def calcular_assinatura(tipo: TipoDemanda) -> str:
    """Muda quando um resultado guardado deixa de valer. Mudanças só nas regras de
    verificação não entram.
    """
    componentes = [
        MODELO,
        comparacao_minuta.montar_instrucoes(tipo),
        serializar_esquema(comparacao_minuta.RespostaConferencia),
        comparacao_minuta.ABERTURA,
        comparacao_minuta.FECHAMENTO,
        comparacao_minuta.calcular_tamanho_parte(tipo),
        divisao_partes.TAMANHO_SOBREPOSICAO,
        divisao_partes.MAXIMO_PARTES,
        texto_pdf.MINIMO_CARACTERES_PAGINA,
        pypdf.__version__,
    ]
    return hashlib.sha256(json.dumps(componentes, ensure_ascii=False).encode()).hexdigest()


def calcular_reserva_minima(tipo: TipoDemanda) -> int:
    """A menor reserva que uma parte pode pedir: o texto de uma única página com o mínimo
    para contar. Se nem isso cabe nos limites, o PDF nem é baixado.
    """
    mensagem = comparacao_minuta.montar_mensagem("x" * texto_pdf.MINIMO_CARACTERES_PAGINA)
    return comparacao_minuta.calcular_reserva_conferencia(tipo, mensagem)


# ---------------------------------------------------------------- estado


def _com_fuso(momento: datetime) -> datetime:
    # O SQLite devolve datetime sem fuso; ele é tratado como UTC.
    return momento if momento.tzinfo is not None else momento.replace(tzinfo=UTC)


def _ler_linhas(sessao: Session, anexo_id: int) -> Sequence[Row]:
    return sessao.execute(
        select(
            ParteConferencia.indice,
            ParteConferencia.total,
            ParteConferencia.assinatura,
            ParteConferencia.paginas_sem_texto,
            ParteConferencia.extracao,
            ParteConferencia.reivindicacao,
            ParteConferencia.reivindicada_em,
        )
        .where(ParteConferencia.anexo_id == anexo_id)
        .order_by(ParteConferencia.indice)
    ).all()


def _expirada(linha: Row, agora: datetime) -> bool:
    return (
        linha.extracao is None
        and _com_fuso(linha.reivindicada_em) + VALIDADE_REIVINDICACAO <= agora
    )


def consultar_conferencia(
    sessao: Session, usuario_id: int, alvo: AnexoAlvo
) -> ConferenciaPublica:
    """Só leitura: linhas de assinatura antiga ou reivindicação expirada não contam, mas
    também não são apagadas.
    """
    assinatura = calcular_assinatura(alvo.tipo)
    agora = datas.agora_utc()
    linhas = [
        linha
        for linha in _ler_linhas(sessao, alvo.anexo_id)
        if linha.assinatura == assinatura and not _expirada(linha, agora)
    ]
    concluidas = [linha for linha in linhas if linha.extracao is not None]
    andamento = [linha for linha in linhas if linha.extracao is None]
    total = linhas[0].total if linhas else None

    aguardar = 0
    resultado = None
    if not linhas:
        estado = "nao_iniciada"
    elif andamento:
        estado = "em_andamento"
        restante = _com_fuso(andamento[0].reivindicada_em) + VALIDADE_REIVINDICACAO - agora
        aguardar = max(
            1, min(math.ceil(restante.total_seconds()), ESPERA_MAXIMA_EM_ANDAMENTO_SEGUNDOS)
        )
    elif {linha.indice for linha in concluidas} == set(range(total)) and all(
        linha.total == total for linha in concluidas
    ):
        estado = "concluida"
        resultado = ResultadoConferencia(
            itens=comparacao_minuta.comparar(
                alvo.tipo,
                alvo.dados,
                alvo.faixa_valor,
                [linha.extracao for linha in concluidas],
            ),
            paginas_sem_texto=sorted(
                {pagina for linha in concluidas for pagina in linha.paginas_sem_texto}
            ),
        )
    else:
        estado = "parcial"
        # O tamanho da próxima parte só se sabe depois de extrair: supõe o maior possível.
        aguardar = limites_ia.calcular_espera_atual(
            sessao, usuario_id, limites_ia.TETO_POR_CHAMADA
        )

    return ConferenciaPublica(
        estado=estado,
        partes_concluidas=len(concluidas),
        partes_total=total,
        aguardar_segundos=aguardar,
        anexo_de_complemento=alvo.de_complemento,
        resultado=resultado,
    )


# ---------------------------------------------------------------- processamento


@dataclass(frozen=True)
class _Reivindicacao:
    indice: int
    identificador: str
    mensagem: str
    reserva: int
    uso_id: int


@contextmanager
def _traduzir_trava(sessao: Session):
    """Desfaz a transação em qualquer erro; trava não obtida (o restaurar, ou outra reserva)
    vira TravaNaoObtida.
    """
    try:
        yield
    except OperationalError as erro:
        sessao.rollback()
        if getattr(erro.orig, "sqlstate", None) != limites_ia.SQLSTATE_TRAVA_NAO_OBTIDA:
            raise
        raise limites_ia.TravaNaoObtida() from None
    except Exception:
        sessao.rollback()
        raise


def _aplicar_limite_de_espera(sessao: Session) -> None:
    # SET LOCAL: vale até o fim da transação.
    for comando in limites_ia.montar_comandos_trava(sessao):
        sessao.execute(text(comando))


def _existe_anexo(sessao: Session, anexo_id: int) -> bool:
    return sessao.scalar(select(Anexo.id).where(Anexo.id == anexo_id)) is not None


def _apagar_linha(sessao: Session, anexo_id: int, linha: Row, *, so_em_andamento: bool) -> None:
    comando = delete(ParteConferencia).where(
        ParteConferencia.anexo_id == anexo_id,
        ParteConferencia.indice == linha.indice,
        ParteConferencia.reivindicacao == linha.reivindicacao,
    )
    if so_em_andamento:
        # Se ela foi concluída entre a leitura e aqui, o resultado é preservado.
        comando = comando.where(ParteConferencia.extracao.is_(None))
    sessao.execute(comando, execution_options={"synchronize_session": False})


def _reivindicar(
    sessao: Session,
    usuario_id: int,
    alvo: AnexoAlvo,
    assinatura: str,
    partes: list[divisao_partes.Parte],
    paginas_sem_texto: tuple[int, ...],
) -> _Reivindicacao | None:
    """Em uma transação: limpa o que não vale, escolhe a próxima parte, reserva o uso e grava
    a reivindicação. None se não há o que processar agora. Faz commit.
    """
    sessao.rollback()
    total = len(partes)
    try:
        with _traduzir_trava(sessao):
            # Já aplica o lock_timeout, que vale também para partes_conferencia.
            limites_ia.travar_controle(sessao)
            if not _existe_anexo(sessao, alvo.anexo_id):
                raise AnexoNaoEncontrado()

            agora = datas.agora_utc()
            for linha in _ler_linhas(sessao, alvo.anexo_id):
                # Total diferente: a divisão mudou sem a assinatura mudar.
                if linha.assinatura != assinatura or linha.total != total:
                    _apagar_linha(sessao, alvo.anexo_id, linha, so_em_andamento=False)
                elif _expirada(linha, agora):
                    _apagar_linha(sessao, alvo.anexo_id, linha, so_em_andamento=True)

            # O índice é escolhido aqui, dentro da trava.
            restantes = _ler_linhas(sessao, alvo.anexo_id)
            feitos = {linha.indice for linha in restantes}
            indice = next((i for i in range(total) if i not in feitos), None)
            if indice is None or any(linha.extracao is None for linha in restantes):
                sessao.commit()
                return None

            parte = partes[indice]
            mensagem = comparacao_minuta.montar_mensagem(parte.texto)
            reserva = comparacao_minuta.calcular_reserva_conferencia(alvo.tipo, mensagem)
            limites_ia.conferir_limites(sessao, usuario_id, reserva)
            uso_id = limites_ia.registrar_uso(
                sessao, usuario_id, FUNCIONALIDADE_CONFERENCIA_MINUTA, reserva
            )
            identificador = str(uuid.uuid4())
            sessao.add(
                ParteConferencia(
                    anexo_id=alvo.anexo_id,
                    indice=indice,
                    total=total,
                    assinatura=assinatura,
                    paginas=list(parte.paginas),
                    paginas_sem_texto=[p for p in parte.paginas if p in paginas_sem_texto],
                    extracao=None,
                    reivindicacao=identificador,
                    reivindicada_em=agora,
                    modelo=MODELO,
                    criado_em=agora,
                )
            )
            sessao.flush()
            sessao.commit()
    except IntegrityError:
        # Outra chamada chegou antes, ou o anexo foi apagado. Nada ficou gravado.
        if not _existe_anexo(sessao, alvo.anexo_id):
            raise AnexoNaoEncontrado() from None
        return None
    return _Reivindicacao(indice, identificador, mensagem, reserva, uso_id)


def _gravar(sessao: Session, anexo_id: int, minha: _Reivindicacao, extracao: dict) -> bool:
    """Grava só se a reivindicação ainda for a minha. Faz commit."""
    sessao.rollback()
    with _traduzir_trava(sessao):
        _aplicar_limite_de_espera(sessao)
        resultado = sessao.execute(
            update(ParteConferencia)
            .where(
                ParteConferencia.anexo_id == anexo_id,
                ParteConferencia.indice == minha.indice,
                ParteConferencia.reivindicacao == minha.identificador,
                ParteConferencia.extracao.is_(None),
            )
            .values(extracao=extracao),
            execution_options={"synchronize_session": False},
        )
        sessao.commit()
    return resultado.rowcount == 1


def _liberar(sessao: Session, anexo_id: int, minha: _Reivindicacao) -> None:
    """Apaga a própria reivindicação depois de uma falha. Nunca troca o erro que está
    subindo: se não der, ela expira.
    """
    try:
        sessao.rollback()
        _aplicar_limite_de_espera(sessao)
        sessao.execute(
            delete(ParteConferencia).where(
                ParteConferencia.anexo_id == anexo_id,
                ParteConferencia.indice == minha.indice,
                ParteConferencia.reivindicacao == minha.identificador,
                ParteConferencia.extracao.is_(None),
            ),
            execution_options={"synchronize_session": False},
        )
        sessao.commit()
    except SQLAlchemyError as erro:
        logger.warning("IA: falha ao liberar a parte (%s)", type(erro).__name__)
        sessao.rollback()


def processar_proxima_parte(
    sessao: Session,
    usuario_id: int,
    alvo: AnexoAlvo,
    provedor: ProvedorIA,
    armazenamento: Armazenamento,
) -> ConferenciaPublica:
    """Processa a próxima parte pendente, no máximo uma chamada à IA, e devolve o estado.

    ATENÇÃO: faz rollback e commit. Quem chama não pode ter escrita pendente.
    """
    situacao = consultar_conferencia(sessao, usuario_id, alvo)
    if situacao.estado in ("concluida", "em_andamento"):
        return situacao

    if not provedor.disponivel:
        raise IANaoConfigurada()
    if not limites_ia.ia_aberta(sessao):
        raise limites_ia.IAFechada()
    limites_ia.conferir_limites(sessao, usuario_id, calcular_reserva_minima(alvo.tipo))
    # Devolve a conexão antes de baixar, extrair e chamar a IA.
    sessao.rollback()

    # As recusas do documento acontecem aqui, antes de qualquer reserva de cota.
    conteudo = armazenamento.baixar(alvo.caminho)
    tamanho = comparacao_minuta.calcular_tamanho_parte(alvo.tipo)
    documento = texto_pdf.extrair_texto(conteudo, divisao_partes.MAXIMO_PARTES * tamanho)
    partes = divisao_partes.dividir_em_partes(documento.paginas, tamanho)

    minha = _reivindicar(
        sessao,
        usuario_id,
        alvo,
        calcular_assinatura(alvo.tipo),
        partes,
        documento.paginas_sem_texto,
    )
    if minha is None:
        return consultar_conferencia(sessao, usuario_id, alvo)

    try:
        resposta = limites_ia.chamar_com_reserva(
            sessao,
            minha.uso_id,
            minha.reserva,
            lambda: provedor.gerar(
                operacao=comparacao_minuta.OPERACAO,
                instrucoes=comparacao_minuta.montar_instrucoes(alvo.tipo),
                texto=minha.mensagem,
                modelo_resposta=comparacao_minuta.RespostaConferencia,
                max_saida=limites_ia.MAX_SAIDA_CONFERENCIA,
            ),
        )
        extracao = comparacao_minuta.verificar_parte(
            partes[minha.indice], alvo.tipo, resposta.dados
        )
        gravou = _gravar(sessao, alvo.anexo_id, minha, extracao)
    except Exception:
        _liberar(sessao, alvo.anexo_id, minha)
        raise

    if not gravou and not _existe_anexo(sessao, alvo.anexo_id):
        raise AnexoNaoEncontrado()
    return consultar_conferencia(sessao, usuario_id, alvo)
