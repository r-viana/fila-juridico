def test_pagina_inicial_devolve_html(cliente):
    resposta = cliente.get("/")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/html")
    assert "/static/vendor/alpine.min.js" in resposta.text


def test_arquivos_estaticos_sao_servidos(cliente):
    for caminho in ("/static/estilo.css", "/static/vendor/alpine.min.js"):
        assert cliente.get(caminho).status_code == 200, caminho
