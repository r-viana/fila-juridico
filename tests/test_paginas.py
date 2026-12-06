import re

from app.configuracoes import DIRETORIO_STATIC
from app.servicos import sugestao_pedido


def test_pagina_inicial_devolve_html(cliente):
    resposta = cliente.get("/")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/html")
    assert "/static/vendor/alpine.min.js" in resposta.text


def test_arquivos_estaticos_sao_servidos(cliente):
    for caminho in ("/static/estilo.css", "/static/vendor/alpine.min.js"):
        assert cliente.get(caminho).status_code == 200, caminho


def test_fontes_e_licenca_sao_servidas(cliente):
    for peso in ("400", "700"):
        for subconjunto in ("latin", "latin-ext"):
            caminho = f"/static/vendor/fontes/atkinson-hyperlegible-{peso}-{subconjunto}.woff2"
            resposta = cliente.get(caminho)

            assert resposta.status_code == 200, caminho
            assert resposta.content.startswith(b"wOF2"), caminho
    licenca = cliente.get("/static/vendor/fontes/OFL.txt")

    assert licenca.status_code == 200
    assert "SIL OPEN FONT LICENSE" in licenca.text


def test_front_nao_depende_do_google_fonts():
    # Inclui static/vendor/: a fonte precisa sair do próprio servidor.
    arquivos = [
        arquivo
        for arquivo in DIRETORIO_STATIC.rglob("*")
        if arquivo.suffix in {".html", ".js", ".css"}
    ]
    assert arquivos
    for arquivo in arquivos:
        conteudo = arquivo.read_text(encoding="utf-8")
        assert "googleapis" not in conteudo, arquivo.name
        assert "gstatic" not in conteudo, arquivo.name


def test_paginas_do_bloco_devolvem_html(cliente):
    for caminho in (
        "/login",
        "/admin",
        "/juridico",
        "/solicitante",
        "/solicitante/novo",
        "/apresentacao",
    ):
        resposta = cliente.get(caminho)

        assert resposta.status_code == 200, caminho
        assert resposta.headers["content-type"].startswith("text/html"), caminho


def test_scripts_das_paginas_sao_servidos(cliente):
    for caminho in (
        "/static/js/sessao.js",
        "/static/js/login.js",
        "/static/js/admin.js",
        "/static/js/meus_pedidos.js",
        "/static/js/novo_pedido.js",
        "/static/js/juridico.js",
        "/static/js/apresentacao.js",
    ):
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
        "novo_pedido.html",
        "js/meus_pedidos.js",
        "js/novo_pedido.js",
        "js/juridico.js",
        "apresentacao.html",
        "js/apresentacao.js",
    } <= lidos


def _arquivos_do_front():
    diretorio_vendor = DIRETORIO_STATIC / "vendor"
    for arquivo in sorted(DIRETORIO_STATIC.rglob("*")):
        if arquivo.suffix not in {".html", ".js"} or diretorio_vendor in arquivo.parents:
            continue
        yield arquivo.relative_to(DIRETORIO_STATIC).as_posix(), arquivo.read_text(encoding="utf-8")


def test_front_nao_vincula_dados_em_href_ou_src():
    proibidos = (":href", ":src", "x-bind:href", "x-bind:src", "window.open")
    lidos = set()
    for nome, conteudo in _arquivos_do_front():
        for proibido in proibidos:
            assert proibido not in conteudo, f"{proibido} em {nome}"
        lidos.add(nome)

    assert {
        "novo_pedido.html",
        "solicitante.html",
        "js/meus_pedidos.js",
        "juridico.html",
        "js/juridico.js",
    } <= lidos


def test_atribuicao_de_url_so_em_baixar_anexo():
    padrao_href_src = re.compile(r"\.(href|src)\s*=(?!=)")
    padrao_href = re.compile(r"\.href\s*=(?!=)")
    padrao_src = re.compile(r"\.src\s*=(?!=)")
    padrao_location_href = re.compile(r"location\.href")
    padrao_object_url = re.compile(r"URL\.createObjectURL")

    for nome, conteudo in _arquivos_do_front():
        if nome == "js/sessao.js":
            continue
        assert not padrao_href_src.search(conteudo), nome
        assert not padrao_location_href.search(conteudo), nome
        assert not padrao_object_url.search(conteudo), nome

    sessao = (DIRETORIO_STATIC / "js" / "sessao.js").read_text(encoding="utf-8")
    assert len(padrao_href.findall(sessao)) == 1
    assert len(padrao_object_url.findall(sessao)) == 1
    assert not padrao_src.search(sessao)
    assert not padrao_location_href.search(sessao)
    # As duas ocorrências ficam dentro de baixarAnexo.
    inicio = sessao.index("async function baixarAnexo(")
    trecho = sessao[inicio:]
    assert padrao_href.search(trecho)
    assert padrao_object_url.search(trecho)


def test_colar_o_pedido_tem_aviso_e_os_limites_do_servidor():
    pagina = (DIRETORIO_STATIC / "novo_pedido.html").read_text(encoding="utf-8")
    script = (DIRETORIO_STATIC / "js" / "novo_pedido.js").read_text(encoding="utf-8")

    assert (
        "O conteúdo será enviado a um serviço externo (Groq). Use somente dados fictícios."
        in pagina
    )
    minimo = sugestao_pedido.TAMANHO_MINIMO_TEXTO
    maximo = sugestao_pedido.TAMANHO_MAXIMO_TEXTO
    assert f"const TAMANHO_MINIMO_TEXTO_COLADO = {minimo};" in script
    assert f"const TAMANHO_MAXIMO_TEXTO_COLADO = {maximo};" in script
