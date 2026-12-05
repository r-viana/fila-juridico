import zipfile
from io import BytesIO

import pytest

from app.servicos.validacao_arquivo import (
    LIMITE_BYTES_ANEXO,
    MENSAGEM_ARQUIVO_GRANDE,
    MENSAGEM_ARQUIVO_VAZIO,
    MENSAGEM_CONTEUDO_INVALIDO,
    MENSAGEM_EXTENSAO_INVALIDA,
    MENSAGEM_NOME_INVALIDO,
    ArquivoInvalido,
    validar_arquivo,
)
from conftest import DOC_MINIMO, DOCX_MINIMO, PDF_MINIMO


@pytest.mark.parametrize(
    ("nome", "conteudo", "mime"),
    [
        ("minuta.pdf", PDF_MINIMO, "application/pdf"),
        ("minuta.doc", DOC_MINIMO, "application/msword"),
        (
            "minuta.docx",
            DOCX_MINIMO,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
    ],
    ids=["pdf", "doc", "docx"],
)
def test_aceita_arquivos_minimos(nome, conteudo, mime):
    anexo = validar_arquivo(nome, conteudo)

    assert anexo.nome == nome
    assert anexo.tipo_mime == mime
    assert anexo.tamanho_bytes == len(conteudo)
    assert anexo.conteudo == conteudo


def test_caminho_do_navegador_fica_so_com_o_nome():
    assert validar_arquivo("C:\\fakepath\\minuta.pdf", PDF_MINIMO).nome == "minuta.pdf"


def test_caminho_relativo_fica_so_com_o_nome_e_extensao_em_minusculas():
    anexo = validar_arquivo("../../x/contrato.PDF", PDF_MINIMO)

    assert anexo.nome == "contrato.PDF"
    assert anexo.extensao == "pdf"


def test_caracteres_de_controle_sao_removidos():
    anexo = validar_arquivo("mi\x00nu\u200bta\x1f.pdf", PDF_MINIMO)

    assert anexo.nome == "minuta.pdf"


def test_nome_que_fica_vazio_da_erro():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("pasta/ \x00 ", PDF_MINIMO)

    assert erro.value.mensagem == MENSAGEM_NOME_INVALIDO


def test_nome_longo_demais_da_erro():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("a" * 252 + ".pdf", PDF_MINIMO)

    assert erro.value.mensagem == MENSAGEM_NOME_INVALIDO


def test_nome_sem_ponto_da_erro_de_extensao():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("minuta", PDF_MINIMO)

    assert erro.value.mensagem == MENSAGEM_EXTENSAO_INVALIDA


def test_extensao_fora_da_lista_da_erro():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("programa.exe", PDF_MINIMO)

    assert erro.value.mensagem == MENSAGEM_EXTENSAO_INVALIDA


def test_arquivo_vazio_da_erro():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("minuta.pdf", b"")

    assert erro.value.mensagem == MENSAGEM_ARQUIVO_VAZIO


def test_limite_exato_e_aceito_e_um_byte_a_mais_da_erro():
    no_limite = PDF_MINIMO + b"0" * (LIMITE_BYTES_ANEXO - len(PDF_MINIMO))
    assert validar_arquivo("grande.pdf", no_limite).tamanho_bytes == LIMITE_BYTES_ANEXO

    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("grande.pdf", no_limite + b"0")

    assert erro.value.mensagem == MENSAGEM_ARQUIVO_GRANDE


def test_pdf_com_conteudo_de_zip_da_erro():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("minuta.pdf", DOCX_MINIMO)

    assert erro.value.mensagem == MENSAGEM_CONTEUDO_INVALIDO


def test_doc_com_conteudo_de_pdf_da_erro():
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("minuta.doc", PDF_MINIMO)

    assert erro.value.mensagem == MENSAGEM_CONTEUDO_INVALIDO


def test_docx_sem_document_xml_da_erro():
    memoria = BytesIO()
    with zipfile.ZipFile(memoria, "w") as arquivo_zip:
        arquivo_zip.writestr("outro.xml", "<x/>")

    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("minuta.docx", memoria.getvalue())

    assert erro.value.mensagem == MENSAGEM_CONTEUDO_INVALIDO


@pytest.mark.parametrize(
    "conteudo",
    [
        DOCX_MINIMO[: len(DOCX_MINIMO) // 2],
        b"<html><script>x</script></html>" + DOCX_MINIMO,
        b"PK\x03\x04" + b"lixo" * 50,
    ],
    ids=["zip-truncado", "html-com-zip-no-fim", "assinatura-com-lixo"],
)
def test_docx_malformado_vira_arquivo_invalido(conteudo):
    with pytest.raises(ArquivoInvalido) as erro:
        validar_arquivo("minuta.docx", conteudo)

    assert erro.value.mensagem == MENSAGEM_CONTEUDO_INVALIDO
