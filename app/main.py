from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.configuracoes import DIRETORIO_STATIC
from app.rotas import paginas, saude

app = FastAPI()

app.include_router(saude.roteador)
app.include_router(paginas.roteador)

# Tudo em static/ é público e servido pela CDN, sem middleware nem Depends;
# por isso a proteção de dados fica sempre na API, nunca nos arquivos estáticos.
app.mount("/static", StaticFiles(directory=DIRETORIO_STATIC), name="static")
