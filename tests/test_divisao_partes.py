import pytest

from app.servicos.divisao_partes import (
    MAXIMO_PARTES,
    TAMANHO_CONTEXTO,
    TAMANHO_SOBREPOSICAO,
    cauda_da_pagina,
    dividir_em_partes,
)
from app.servicos.texto_pdf import MENSAGEM_DOCUMENTO_LONGO, DocumentoRecusado, PaginaPdf
from pdf_de_teste import texto_de_pagina

TAMANHO = 2_000
MAIOR_PAGINA = TAMANHO - TAMANHO_SOBREPOSICAO


def montar(*textos):
    return [PaginaPdf(numero, texto) for numero, texto in enumerate(textos, start=1)]


def numerado(prefixo, quantidade):
    return " ".join(f"{prefixo}{indice:04d}" for indice in range(quantidade))


def test_cabe_em_uma_parte():
    [parte] = dividir_em_partes(montar("primeira", "segunda"), TAMANHO)

    assert parte.texto == "primeira\nsegunda"
    assert parte.paginas == (1, 2)
    assert parte.segmentos() == [(1, "primeira"), (2, "segunda")]
    assert (parte.contexto_antes, parte.contexto_depois) == ("", "")
    assert parte.pagina_na_posicao(0) == 1
    assert parte.pagina_na_posicao(len("primeira\n")) == 2


def test_paginas_inteiras_com_sobreposicao_da_pagina_anterior():
    paginas = montar(*(numerado(letra, 150) for letra in "abc"))

    partes = dividir_em_partes(paginas, TAMANHO)

    assert [parte.paginas for parte in partes] == [(1, 2), (3,)]
    primeira, segunda = partes
    assert len(primeira.texto) <= TAMANHO and len(segunda.texto) <= TAMANHO
    cauda = cauda_da_pagina(paginas[1].texto)
    assert segunda.texto == cauda + "\n" + paginas[2].texto
    assert 400 < len(cauda) < TAMANHO_SOBREPOSICAO
    # A sobreposição é da página 2 e começa numa palavra inteira.
    assert segunda.pagina_na_posicao(0) == 2
    assert segunda.pagina_na_posicao(len(cauda) + 1) == 3
    assert cauda.split()[0] in paginas[1].texto.split()
    # O que ficou de fora de cada borda serve de contexto.
    assert primeira.contexto_depois == "\n" + paginas[2].texto[:TAMANHO_CONTEXTO]
    assert (primeira.texto + "\n" + paginas[2].texto).startswith(
        primeira.texto + primeira.contexto_depois
    )
    anteriores = paginas[0].texto + "\n" + paginas[1].texto
    assert anteriores.endswith(segunda.contexto_antes + cauda)
    assert len(segunda.contexto_antes) == TAMANHO_CONTEXTO


def test_divisao_e_deterministica():
    paginas = montar(*(numerado(letra, 150) for letra in "abcd"))

    assert dividir_em_partes(paginas, TAMANHO) == dividir_em_partes(paginas, TAMANHO)


@pytest.mark.parametrize(
    ("texto", "esperada"),
    [
        ("curta", "curta"),
        # Sem nenhum espaço, não há sobreposição: não se cria palavra cortada.
        ("x" * 900, ""),
        ("y " + "x" * (TAMANHO_SOBREPOSICAO - 1), "x" * (TAMANHO_SOBREPOSICAO - 1)),
    ],
)
def test_bordas_da_sobreposicao(texto, esperada):
    assert cauda_da_pagina(texto) == esperada


def test_numero_nao_e_cortado_pela_sobreposicao():
    texto = "inicio R$ 850.000,00 " + "z" * (TAMANHO_SOBREPOSICAO - 8)

    cauda = cauda_da_pagina(texto)

    assert not cauda.startswith("000")
    assert cauda.startswith("z")


def test_pagina_no_limite_passa_e_acima_dele_e_recusada():
    cheia = "a " * (MAIOR_PAGINA // 2)
    assert len(cheia) == MAIOR_PAGINA
    assert len(dividir_em_partes(montar("inicio", cheia), TAMANHO)) == 1

    with pytest.raises(DocumentoRecusado) as erro:
        dividir_em_partes(montar("inicio", cheia + "a"), TAMANHO)

    assert "página 2" in erro.value.mensagem


def test_maior_pagina_com_sobreposicao_ainda_cabe():
    cheia = "a " * (MAIOR_PAGINA // 2 - 1) + "ab"

    partes = dividir_em_partes(montar(cheia, cheia), TAMANHO)

    assert len(partes) == 2
    assert len(partes[1].texto) <= TAMANHO


def test_soma_exata_fica_em_uma_parte():
    primeira = "a" * 999
    segunda = "b" * (TAMANHO - 999 - 1)

    assert len(dividir_em_partes(montar(primeira, segunda), TAMANHO)) == 1
    assert len(dividir_em_partes(montar(primeira, segunda + "b"), TAMANHO)) == 2


def test_quatro_partes_depois_do_empacotamento_sao_recusadas():
    # O total (4.400) caberia em três partes de 2.000; as páginas inteiras, não.
    paginas = montar(*[texto_de_pagina(1_100)] * 4)
    assert sum(len(pagina.texto) for pagina in paginas) < MAXIMO_PARTES * TAMANHO

    with pytest.raises(DocumentoRecusado) as erro:
        dividir_em_partes(paginas, TAMANHO)

    assert erro.value.mensagem == MENSAGEM_DOCUMENTO_LONGO


def test_pagina_vazia_e_contada_sem_entrar_no_texto():
    [parte] = dividir_em_partes(montar("primeira", "", "terceira"), TAMANHO)

    assert parte.texto == "primeira\nterceira"
    assert parte.paginas == (1, 2, 3)
    assert parte.pagina_na_posicao(len("primeira\n")) == 3
