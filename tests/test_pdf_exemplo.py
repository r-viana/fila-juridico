import re

from app.servicos.pdf_exemplo import NOME_PDF_EXEMPLO, gerar_pdf_exemplo
from app.servicos.validacao_arquivo import validar_arquivo


def test_passa_na_validacao_de_arquivo():
    arquivo = validar_arquivo(NOME_PDF_EXEMPLO, gerar_pdf_exemplo())

    assert arquivo.extensao == "pdf"
    assert arquivo.tipo_mime == "application/pdf"


def test_tem_poucos_kb_e_e_sempre_igual():
    documento = gerar_pdf_exemplo()

    assert len(documento) < 4 * 1024
    assert documento == gerar_pdf_exemplo()
    assert documento.startswith(b"%PDF-1.4\n")
    assert documento.endswith(b"%%EOF\n")


def test_posicoes_do_xref_estao_corretas():
    documento = gerar_pdf_exemplo()

    inicio_xref = int(re.search(rb"startxref\n(\d+)\n%%EOF", documento).group(1))
    assert documento[inicio_xref:].startswith(b"xref\n0 6\n")
    tabela = documento[inicio_xref + len(b"xref\n0 6\n") : documento.index(b"trailer")]
    entradas = [tabela[i : i + 20] for i in range(0, len(tabela), 20)]
    assert len(entradas) == 6
    assert entradas[0] == b"0000000000 65535 f \n"
    for numero, entrada in enumerate(entradas[1:], start=1):
        assert re.fullmatch(rb"\d{10} 00000 n \n", entrada)
        assert documento[int(entrada[:10]) :].startswith(b"%d 0 obj\n" % numero)


def test_tamanho_declarado_do_conteudo_confere_e_usa_win_ansi():
    documento = gerar_pdf_exemplo()

    achado = re.search(rb"/Length (\d+) >>\nstream\n(.*?)\nendstream", documento, re.DOTALL)
    assert int(achado.group(1)) == len(achado.group(2))
    assert "Vigência".encode("cp1252") in achado.group(2)
    assert b"/WinAnsiEncoding" in documento
