import unicodedata

import pytest

from app.servicos.verificacao_trechos import localizar_trecho


def originais(texto, trecho):
    return [texto[item.inicio : item.fim] for item in localizar_trecho(texto, trecho)]


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        # Os três casos do plano: número ou palavra cortados.
        ("Valor de R$ 850.000,00 no total.", "50.000,00"),
        ("Valor de R$ 850.000,00 no total.", "000,00"),
        ("Vigência de 12 meses.", "2 meses"),
        # Outras bordas dentro de palavra ou número.
        ("Valor de R$ 850.000,00 no total.", "R$ 850"),
        ("Valor de R$ 850.000,00 no total.", "R$ 850.000"),
        ("Valor de R$ 850.000,00 no total.", ",00"),
        ("Taxa de 1,5% ao ano.", "5%"),
        ("Queremos até 15/03/2027.", "5/03/2027"),
        ("Queremos até 15/03/2027.", "15/03/20"),
        ("O contratante assina.", "contrata"),
        ("O contratante assina.", "tratante"),
        ("A contra-\ntante assina.", "tante"),
        ("Vigência de 12 meses.", "24 meses"),
    ],
)
def test_trecho_cortado_ou_inexistente_e_descartado(texto, trecho):
    assert localizar_trecho(texto, trecho) == []


@pytest.mark.parametrize(
    ("texto", "trecho", "original"),
    [
        ("Valor de R$ 850.000,00.", "R$ 850.000,00", "R$ 850.000,00"),
        ("Valor de R$ 850.000,00, pago hoje.", "850.000,00", "850.000,00"),
        ("A EMPRESA   Nuvem\nClara Ltda.", "empresa nuvem clara ltda", "EMPRESA   Nuvem\nClara Ltda"),
        ("O “Projeto Azul” começa.", '"projeto azul"', "“Projeto Azul”"),
        ("Contrato Rio–São Paulo.", "Rio-São Paulo", "Rio–São Paulo"),
        ("Nosso forne-\ncedor atual.", "fornecedor atual", "forne-\ncedor atual"),
        ("Nosso forne­cedor atual.", "fornecedor", "forne­cedor"),
        ("Taxa de １２ meses.", "12 meses", "１２ meses"),
    ],
)
def test_devolve_o_intervalo_do_texto_original(texto, trecho, original):
    assert originais(texto, trecho) == [original]


def test_acento_decomposto_no_original_casa_e_o_mapa_continua_certo():
    texto = unicodedata.normalize("NFD", "A razão social é Pão Ltda.")

    [achado] = originais(texto, "razão social")

    assert achado == unicodedata.normalize("NFD", "razão social")


def test_devolve_todas_as_ocorrencias_validas():
    texto = "R$ 50 mil agora e R$ 50 depois, nunca R$ 500."

    assert len(localizar_trecho(texto, "R$ 50")) == 2


@pytest.mark.parametrize("trecho", ["", "   ", "­"])
def test_trecho_vazio_nao_casa(trecho):
    assert localizar_trecho("Um texto qualquer.", trecho) == []
