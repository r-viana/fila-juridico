"""Gravação no banco de algo que leva um anexo: cota, upload e compensação."""

import logging
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modelos import Anexo
from app.servicos import validacao_arquivo
from app.servicos.armazenamento import Armazenamento, gerar_caminho_objeto
from app.servicos.validacao_arquivo import AnexoValidado

logger = logging.getLogger(__name__)


class CotaArmazenamentoAtingida(Exception):
    pass


def _desfazer(sessao: Session) -> None:
    # Nunca troca a exceção original que está subindo.
    try:
        sessao.rollback()
    except Exception as erro_rollback:
        logger.warning("Falha no rollback: %s", type(erro_rollback).__name__)


def gravar_com_anexo[Resultado](
    sessao: Session,
    anexo: AnexoValidado,
    armazenamento: Armazenamento,
    preparar: Callable[[str], Resultado],
) -> Resultado:
    """Envia o anexo e grava o que `preparar(caminho)` acrescentar à sessão.

    ATENÇÃO: faz rollback antes do upload. Quem chama guarda antes os ids de que vai
    precisar, e não pode ter escrita pendente na sessão.
    """
    usado = sessao.scalar(select(func.coalesce(func.sum(Anexo.tamanho_bytes), 0)))
    if usado + anexo.tamanho_bytes > validacao_arquivo.COTA_TOTAL_BYTES:
        raise CotaArmazenamentoAtingida()

    # Devolve a conexão ao pooler antes do upload (até 15 s): sem isso, a transação aberta
    # por obter_usuario_atual seguraria uma conexão do servidor durante todo o envio.
    sessao.rollback()

    # O objeto é gravado antes da linha: o banco nunca aponta para um objeto inexistente.
    # ErroArmazenamento aqui sobe direto, sem nada gravado no banco.
    caminho = gerar_caminho_objeto(anexo.extensao)
    armazenamento.enviar(caminho, anexo.conteudo, anexo.tipo_mime)

    try:
        resultado = preparar(caminho)
        sessao.flush()
    except Exception:
        # Falha antes do commit: o banco certamente não gravou nada, então o objeto é
        # removido.
        _desfazer(sessao)
        try:
            armazenamento.remover(caminho)
        except Exception:
            logger.warning("Objeto órfão no armazenamento: %s", caminho)
        raise

    try:
        sessao.commit()
    except Exception:
        # Resultado ambíguo: o servidor pode ter confirmado antes de a conexão cair.
        # Por isso o objeto NÃO é removido; o caminho fica no log.
        _desfazer(sessao)
        logger.warning("Possível objeto órfão no armazenamento: %s", caminho)
        raise
    return resultado
