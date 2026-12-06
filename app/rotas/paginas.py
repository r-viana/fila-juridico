from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

from app.configuracoes import DIRETORIO_STATIC

# Páginas públicas e sem dados: toda proteção fica na API. A checagem de login feita
# pelo JavaScript da página serve só para navegação.

roteador = APIRouter()


@roteador.get("/", include_in_schema=False)
def pagina_inicial() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "index.html")


@roteador.get("/login", include_in_schema=False)
def pagina_login() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "login.html")


# Destino do QR. O código vai no fragmento, que o navegador não envia ao servidor.
@roteador.get("/apresentacao", include_in_schema=False)
def pagina_apresentacao() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "apresentacao.html")


@roteador.get("/admin", include_in_schema=False)
def pagina_admin() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "admin.html")


@roteador.get("/juridico", include_in_schema=False)
def pagina_juridico() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "juridico.html")


@roteador.get("/usuario", include_in_schema=False)
def pagina_usuario() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "solicitante.html")


# Endereços antigos: continuam levando à página.
@roteador.get("/solicitante", include_in_schema=False)
def pagina_solicitante_antiga() -> RedirectResponse:
    return RedirectResponse("/usuario")


@roteador.get("/solicitante/novo", include_in_schema=False)
def pagina_novo_pedido_antiga() -> RedirectResponse:
    return RedirectResponse("/usuario/novo")


@roteador.get("/usuario/novo", include_in_schema=False)
def pagina_novo_pedido() -> FileResponse:
    return FileResponse(DIRETORIO_STATIC / "novo_pedido.html")
