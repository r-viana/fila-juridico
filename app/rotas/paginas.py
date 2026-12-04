from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.configuracoes import DIRETORIO_STATIC

roteador = APIRouter()


@roteador.get("/", include_in_schema=False)
def pagina_inicial() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "index.html")
