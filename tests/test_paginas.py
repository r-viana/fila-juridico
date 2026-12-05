from app.configuracoes import DIRETORIO_STATIC


def test_pagina_inicial_devolve_html(cliente):
    resposta = cliente.get("/")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/html")
    assert "/static/vendor/alpine.min.js" in resposta.text


def test_arquivos_estaticos_sao_servidos(cliente):
    for caminho in ("/static/estilo.css", "/static/vendor/alpine.min.js"):
        assert cliente.get(caminho).status_code == 200, caminho


def test_paginas_do_bloco_devolvem_html(cliente):
    for caminho in ("/login", "/admin", "/juridico", "/solicitante"):
        resposta = cliente.get(caminho)

        assert resposta.status_code == 200, caminho
        assert resposta.headers["content-type"].startswith("text/html"), caminho


def test_scripts_das_paginas_sao_servidos(cliente):
    for caminho in ("/static/js/sessao.js", "/static/js/login.js", "/static/js/admin.js"):
        assert cliente.get(caminho).status_code == 200, caminho


def test_front_nao_insere_html_vindo_do_servidor():
    # Todo texto do servidor deve ir por x-text/textContent. Por isso estes nomes não
    # podem aparecer nem em comentários dos arquivos do front (fora de static/vendor/).
    proibidos = ("x-html", "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write")
    diretorio_vendor = DIRETORIO_STATIC / "vendor"
    lidos = set()
    for arquivo in sorted(DIRETORIO_STATIC.rglob("*")):
        if arquivo.suffix not in {".html", ".js"} or diretorio_vendor in arquivo.parents:
            continue
        conteudo = arquivo.read_text(encoding="utf-8")
        for nome in proibidos:
            assert nome not in conteudo, f"{nome} em {arquivo.relative_to(DIRETORIO_STATIC)}"
        lidos.add(arquivo.relative_to(DIRETORIO_STATIC).as_posix())

    assert {
        "index.html",
        "login.html",
        "admin.html",
        "juridico.html",
        "solicitante.html",
        "js/sessao.js",
        "js/login.js",
        "js/admin.js",
    } <= lidos
