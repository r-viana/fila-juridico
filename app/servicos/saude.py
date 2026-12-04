import logging

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def verificar_banco(sessao: Session) -> bool:
    # Só falhas do driver significam "banco indisponível"; qualquer outro erro é bug
    # e precisa propagar como 500 visível em vez de ser mascarado como 503.
    try:
        resultado = sessao.execute(text("SELECT 1")).scalar_one()
    except DBAPIError:
        logger.exception("Falha ao consultar o banco na verificação de saúde")
        return False
    return resultado == 1
