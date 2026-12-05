from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

# Quem precisa de "agora" importa o módulo (from app.servicos import datas) e chama
# datas.agora_utc(): assim um único monkeypatch controla o relógio em todos os testes.
FUSO_HORARIO = ZoneInfo("America/Sao_Paulo")


def agora_utc() -> datetime:
    return datetime.now(UTC)


def data_local(momento: datetime) -> date:
    # O SQLite devolve datetime sem fuso; ele é tratado como UTC.
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    return momento.astimezone(FUSO_HORARIO).date()
