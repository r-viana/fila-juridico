from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from app.configuracoes import DIRETORIO_STATIC
from app.erros_validacao import tratar_erro_de_validacao
from app.rotas import (
    acoes,
    anexos,
    apresentacao,
    autenticacao,
    demonstracao,
    fila,
    ia,
    paginas,
    pedidos,
    saude,
    usuarios,
)
from app.servicos.apresentacao import ApresentacaoEncerrada

app = FastAPI()
app.add_exception_handler(RequestValidationError, tratar_erro_de_validacao)
# Um tratador só: o 401 sai igual na checagem da sessão e na releitura feita nas escritas.
app.add_exception_handler(ApresentacaoEncerrada, apresentacao.tratar_apresentacao_encerrada)

app.include_router(saude.roteador)
app.include_router(autenticacao.roteador)
app.include_router(usuarios.roteador)
app.include_router(pedidos.roteador)
app.include_router(anexos.roteador)
app.include_router(fila.roteador)
app.include_router(acoes.roteador)
app.include_router(demonstracao.roteador)
app.include_router(apresentacao.roteador)
app.include_router(ia.roteador)
app.include_router(paginas.roteador)

# Tudo em static/ é público e servido pela CDN, sem middleware nem Depends;
# por isso a proteção de dados fica sempre na API, nunca nos arquivos estáticos.
app.mount("/static", StaticFiles(directory=DIRETORIO_STATIC), name="static")
