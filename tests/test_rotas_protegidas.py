import re

from fastapi.routing import APIRoute, iter_route_contexts

from app.main import app

# Únicas rotas da API que podem responder sem login. Qualquer rota nova em /api,
# deste bloco ou dos seguintes, precisa exigir login, ou este teste falha.
ROTAS_PUBLICAS = {
    ("GET", "/api/saude"),
    ("POST", "/api/sessao"),
    ("DELETE", "/api/sessao"),
    ("GET", "/api/contas-demonstracao"),
    # Entrada sem senha da demonstração ao vivo: protegida pelo código do QR, fechada com a
    # apresentação desligada (test_rotas_apresentacao.py).
    ("POST", "/api/apresentacao/entrar"),
}


def listar_rotas_api():
    # Nesta versão do FastAPI, app.routes guarda os roteadores incluídos como um item
    # só; iter_route_contexts os expande nas rotas efetivas, já com o prefixo.
    rotas = set()
    for contexto in iter_route_contexts(app.routes):
        if not isinstance(contexto.original_route, APIRoute):
            continue
        if not contexto.path.startswith("/api"):
            continue
        for metodo in contexto.methods:
            if metodo not in {"HEAD", "OPTIONS"}:
                rotas.add((metodo, contexto.path))
    return rotas


def test_lista_publica_so_tem_rotas_que_existem():
    assert ROTAS_PUBLICAS <= listar_rotas_api()


def test_toda_rota_da_api_fora_da_lista_publica_exige_login(cliente_com_banco):
    # cliente_com_banco: obter_sessao é resolvida antes da leitura do cookie e, sem
    # banco de teste, quebraria antes de chegar ao 401.
    verificadas = []
    for metodo, caminho in sorted(listar_rotas_api() - ROTAS_PUBLICAS):
        caminho_concreto = re.sub(r"\{[^}]+\}", "1", caminho)

        resposta = cliente_com_banco.request(metodo, caminho_concreto)

        assert resposta.status_code == 401, (metodo, caminho)
        verificadas.append((metodo, caminho))

    assert len(verificadas) >= 17
    assert ("GET", "/api/anexos/{anexo_id}") in verificadas
    assert ("GET", "/api/ia/situacao") in verificadas
    assert ("POST", "/api/ia/sugestao-pedido") in verificadas
    assert ("GET", "/api/anexos/{anexo_id}/conferencia") in verificadas
    assert ("POST", "/api/anexos/{anexo_id}/conferencia") in verificadas
    assert ("POST", "/api/demonstracao/restaurar") in verificadas
