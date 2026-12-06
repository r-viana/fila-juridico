import itertools
import logging

import pytest

from app.servicos import texto_pdf
from app.servicos.texto_pdf import DocumentoRecusado, extrair_texto
from pdf_de_teste import cifrar_pdf, gerar_pdf, texto_de_pagina

MAXIMO = 40_500


def recusa(conteudo, maximo=MAXIMO) -> str:
    with pytest.raises(DocumentoRecusado) as erro:
        extrair_texto(conteudo, maximo)
    return erro.value.mensagem


def test_extrai_pagina_a_pagina():
    primeira = texto_de_pagina(600, "primeira")
    segunda = texto_de_pagina(700, "segunda")

    documento = extrair_texto(gerar_pdf([primeira, segunda]), MAXIMO)

    assert [pagina.numero for pagina in documento.paginas] == [1, 2]
    assert " ".join(documento.paginas[0].texto.split()) == primeira
    assert " ".join(documento.paginas[1].texto.split()) == segunda
    assert documento.paginas_sem_texto == ()


def test_todas_sem_texto_parece_digitalizado():
    assert recusa(gerar_pdf(["", "curta"])) == texto_pdf.MENSAGEM_DIGITALIZADO


def test_algumas_sem_texto_sao_listadas_e_continuam_no_documento():
    documento = extrair_texto(
        gerar_pdf([texto_de_pagina(600), "", "Assinaturas", texto_de_pagina(600)]), MAXIMO
    )

    assert documento.paginas_sem_texto == (2, 3)
    assert len(documento.paginas) == 4
    assert documento.paginas[2].texto == "Assinaturas"


def test_limite_de_texto_suficiente_por_pagina():
    documento = extrair_texto(gerar_pdf(["a" * 90 + " " + "b" * 90, "c" * 90 * 3]), MAXIMO)

    assert documento.paginas_sem_texto == (1,)


@pytest.mark.parametrize("senha", ["segredo", ""])
def test_pdf_cifrado_e_recusado_mesmo_com_senha_vazia(senha):
    conteudo = cifrar_pdf(gerar_pdf([texto_de_pagina(600)]), senha)

    assert recusa(conteudo) == texto_pdf.MENSAGEM_PROTEGIDO


@pytest.mark.parametrize(
    "conteudo", [b"%PDF-1.4\nlixo sem estrutura", b"%PDF-1.4\n%%EOF\n", b"", gerar_pdf([])]
)
def test_pdf_corrompido_ou_vazio_e_ilegivel(conteudo):
    assert recusa(conteudo) == texto_pdf.MENSAGEM_ILEGIVEL


@pytest.mark.parametrize("classe", [RecursionError, MemoryError, ImportError, KeyError])
def test_qualquer_excecao_vira_ilegivel_sem_levar_conteudo_ao_log(monkeypatch, caplog, classe):
    def falhar(*argumentos, **opcoes):
        raise classe("sentinela-do-documento")

    monkeypatch.setattr(texto_pdf, "PdfReader", falhar)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(DocumentoRecusado) as erro:
        extrair_texto(b"%PDF-", MAXIMO)

    assert erro.value.mensagem == texto_pdf.MENSAGEM_ILEGIVEL
    assert erro.value.__suppress_context__
    assert classe.__name__ in caplog.text
    assert "sentinela-do-documento" not in caplog.text


def test_avisos_do_pypdf_sao_silenciados(caplog):
    caplog.set_level(logging.DEBUG)

    logging.getLogger("pypdf._reader").error("sentinela-do-documento")
    recusa(b"%PDF-1.4\nsentinela-do-documento\n%%EOF\n")

    assert "sentinela-do-documento" not in caplog.text


def test_paginas_demais_sao_recusadas_antes_de_extrair(monkeypatch):
    def nao_deveria(*argumentos):
        raise AssertionError("extraiu antes de contar as páginas")

    conteudo = gerar_pdf(["x"] * (texto_pdf.MAXIMO_PAGINAS + 1))
    monkeypatch.setattr("pypdf._page.PageObject.extract_text", nao_deveria)

    assert recusa(conteudo) == texto_pdf.MENSAGEM_PAGINAS_DEMAIS


def test_no_limite_de_paginas_passa():
    paginas = [texto_de_pagina(300)] * texto_pdf.MAXIMO_PAGINAS

    assert len(extrair_texto(gerar_pdf(paginas), MAXIMO).paginas) == texto_pdf.MAXIMO_PAGINAS


def test_pagina_com_conteudo_grande_demais_informa_a_pagina(monkeypatch):
    monkeypatch.setattr(texto_pdf, "MAXIMO_BYTES_CONTEUDO_PAGINA", 2_000)
    conteudo = gerar_pdf([texto_de_pagina(600), texto_de_pagina(3_000)])

    assert recusa(conteudo) == texto_pdf.MENSAGEM_PAGINA_COMPLEXA.format(pagina=2)


def test_para_de_extrair_quando_nao_cabe_mais_sem_informar_o_total():
    conteudo = gerar_pdf([texto_de_pagina(600)] * 4)

    mensagem = recusa(conteudo, maximo=1_000)

    assert mensagem == texto_pdf.MENSAGEM_DOCUMENTO_LONGO
    assert not any(caractere.isdigit() for caractere in mensagem)


def test_tempo_e_conferido_entre_paginas(monkeypatch):
    relogio = itertools.count(0, texto_pdf.TEMPO_LIMITE_EXTRACAO_SEGUNDOS - 1)
    monkeypatch.setattr(texto_pdf, "monotonic", lambda: next(relogio))

    assert recusa(gerar_pdf([texto_de_pagina(600)] * 3)) == texto_pdf.MENSAGEM_DEMORA


def test_caractere_nulo_e_substituto_sao_removidos():
    assert texto_pdf._limpar(" ab\x00c\ud800d ") == "abcd"
