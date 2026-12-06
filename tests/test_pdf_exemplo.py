import re

from app.servicos import comparacao_minuta, divisao_partes, texto_pdf
from app.servicos.comparacao_minuta import RespostaConferencia
from app.servicos.pdf_exemplo import NOME_PDF_EXEMPLO, gerar_pdf_exemplo
from app.servicos.pedidos_exemplo import EXEMPLOS, TITULO_COM_ANEXO
from app.servicos.texto_pdf import extrair_texto
from app.servicos.validacao_arquivo import validar_arquivo
from app.tipos_demanda import obter_tipo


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


# ---------------------------------------------------------------- a conferência do exemplo


def _ocorrencia(item, trecho):
    return comparacao_minuta.OcorrenciaExtraida(item=item, trecho=trecho)


def _conferir_exemplo():
    """O PDF de exemplo passa pela extração, pela divisão e pela comparação reais; só a
    resposta da IA é falsa (os trechos que ela apontaria).
    """
    exemplo = next(e for e in EXEMPLOS if e.titulo == TITULO_COM_ANEXO)
    tipo = obter_tipo(exemplo.tipo)
    documento = extrair_texto(gerar_pdf_exemplo(), divisao_partes.MAXIMO_PARTES * 100_000)
    partes = divisao_partes.dividir_em_partes(
        documento.paginas, comparacao_minuta.calcular_tamanho_parte(tipo)
    )
    resposta = RespostaConferencia(
        ocorrencias=[
            _ocorrencia("nome_parte", "Dados Exemplo Ltda."),
            _ocorrencia("vigencia", "24 meses"),
            _ocorrencia("valor_total", "R$ 850.000,00"),
        ]
    )
    extracoes = [comparacao_minuta.verificar_parte(parte, tipo, resposta) for parte in partes]
    itens = comparacao_minuta.comparar(tipo, exemplo.dados, exemplo.faixa_valor, extracoes)
    return documento, partes, {item.item: item for item in itens}


def test_pdf_tem_texto_suficiente_para_a_pagina_contar():
    documento, partes, _ = _conferir_exemplo()

    assert len(partes) == 1
    assert documento.paginas_sem_texto == ()
    assert len(documento.paginas[0].texto) > texto_pdf.MINIMO_CARACTERES_PAGINA


def test_conferencia_do_exemplo_confere_a_razao_social_e_diverge_nos_outros_itens():
    _, _, itens = _conferir_exemplo()

    assert {nome: item.situacao for nome, item in itens.items()} == {
        "nome_parte": "confere",
        "cnpj": "diverge",
        "vigencia": "diverge",
        "valor_total": "diverge",
    }


def test_conferencia_do_exemplo_aponta_o_que_o_pdf_diz():
    _, _, itens = _conferir_exemplo()

    assert [o.trecho for o in itens["cnpj"].ocorrencias] == ["12.345.678/0001-59"]
    assert [o.trecho for o in itens["vigencia"].ocorrencias] == ["24 meses"]
    assert [o.trecho for o in itens["valor_total"].ocorrencias] == ["R$ 850.000,00"]
    assert itens["cnpj"].valor_formulario == "12345678000195"
    assert itens["valor_total"].valor_formulario == "Acima de R$ 1 milhão"
