from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from app.configuracoes import DIRETORIO_STATIC
from app.erros_validacao import tratar_erro_de_validacao
from app.rotas import (
    acoes,
    anexos,
    autenticacao,
    demonstracao,
    fila,
    paginas,
    pedidos,
    saude,
    usuarios,
)

app = FastAPI()
app.add_exception_handler(RequestValidationError, tratar_erro_de_validacao)

app.include_router(saude.roteador)
app.include_router(autenticacao.roteador)
app.include_router(usuarios.roteador)
app.include_router(pedidos.roteador)
app.include_router(anexos.roteador)
app.include_router(fila.roteador)
app.include_router(acoes.roteador)
app.include_router(demonstracao.roteador)
app.include_router(paginas.roteador)

# Tudo em static/ é público e servido pela CDN, sem middleware nem Depends;
# por isso a proteção de dados fica sempre na API, nunca nos arquivos estáticos.
app.mount("/static", StaticFiles(directory=DIRETORIO_STATIC), name="static")
