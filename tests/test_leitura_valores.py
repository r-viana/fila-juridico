from datetime import date
from decimal import Decimal

import pytest

from app.servicos.leitura_valores import (
    achar_cnpjs,
    faixa_da_quantia,
    ler_data,
    ler_quantia,
    quantia_tem_qualificador_cortado,
    vigencia_tem_qualificador_cortado,
)
from app.servicos.verificacao_trechos import localizar_trecho


@pytest.mark.parametrize(
    ("trecho", "quantia"),
    [
        ("R$ 84.000,00", "84000"),
        ("R$84000", "84000"),
        ("85.000,00", "85000"),
        ("50 mil reais", "50000"),
        ("R$ 1,5 milhão", "1500000"),
        ("R$ 2 milhões", "2000000"),
        ("R$ 1.200 mil", "1200000"),
        ("R$ 120.000,00 (cento e vinte mil reais)", "120000"),
        ("até R$ 80 mil", "80000"),
    ],
)
def test_le_a_quantia(trecho, quantia):
    assert ler_quantia(trecho) == Decimal(quantia)


@pytest.mark.parametrize(
    "trecho",
    [
        "R$ 5 mil por mês",
        "R$ 5.000 mensais",
        "R$ 5.000/mês",
        "mensalidade de R$ 5.000",
        "12 parcelas de R$ 1.000",
        "parcela de R$ 1.000",
        "5% do faturamento",
        "5 por cento",
        # Expressões quebradas entre linhas e "a.m." também contam.
        "R$ 5 mil por\nmês",
        "R$ 5.000 a.m.",
        "acima\nde R$ 100 mil",
        "US$ 50 mil",
        "50 mil euros",
        "acima de R$ 100 mil",
        "entre 50 e 80 mil reais",
        "R$ 1 milhão e meio",
        "R$ 2 mil e quinhentos",
        "cinquenta mil reais",
        "R$ 1.5 milhão",
        "R$ 12,345",
        "R$ 50k",
        "24",
        "2027",
        "R$ 0,00",
        "a combinar",
    ],
)
def test_quantia_mensal_percentual_ambigua_ou_ilegivel_nao_e_lida(trecho):
    assert ler_quantia(trecho) is None


@pytest.mark.parametrize(
    ("quantia", "faixa"),
    [
        ("1", "ate_100_mil"),
        ("100000.00", "ate_100_mil"),
        ("100000.01", "de_100_mil_a_1_milhao"),
        ("1000000.00", "de_100_mil_a_1_milhao"),
        ("1000000.01", "acima_1_milhao"),
    ],
)
def test_bordas_das_faixas(quantia, faixa):
    assert faixa_da_quantia(Decimal(quantia)) == faixa


def cortado(funcao, texto, trecho):
    [intervalo] = localizar_trecho(texto, trecho)
    return funcao(texto, intervalo.inicio, intervalo.fim)


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("O valor é R$ 50 mil.", "R$ 50"),
        ("O valor é R$ 2 milhões.", "R$ 2"),
        ("O valor é R$ 2 bilhões.", "R$ 2"),
        ("São R$ 5.000 mensais.", "R$ 5.000"),
        ("São R$ 5.000 por mês.", "R$ 5.000"),
        ("São R$ 5.000,00 (cinco mil reais) por mês.", "R$ 5.000,00"),
        ("São R$ 5.000, pagos mensalmente.", "R$ 5.000"),
        ("São R$ 5.000\npor mês", "R$ 5.000"),
        ("São R$ 5.000 por\nmês", "R$ 5.000"),
        ("São R$ 5.000 a.m. sem reajuste", "R$ 5.000"),
        ("São R$ 5.000 a.m.", "R$ 5.000"),
        ("Mensalidade de R$ 5.000.", "R$ 5.000"),
        ("Valor mensal: R$ 5.000.", "R$ 5.000"),
        ("Em 12 parcelas de R$ 1.000.", "R$ 1.000"),
        ("Cobramos 1 % ao ano.", "1"),
        ("Cobramos 5% de R$ 1.000.000.", "R$ 1.000.000"),
        ("São 2 milhões e 500 reais.", "500 reais"),
        ("São R$ 2 milhões e 500 mil.", "R$ 2 milhões"),
        ("São R$ 1 milhão e meio.", "R$ 1 milhão"),
    ],
)
def test_qualificador_da_quantia_cortado(texto, trecho):
    assert cortado(quantia_tem_qualificador_cortado, texto, trecho)


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("O valor total é de R$ 84.000,00.", "R$ 84.000,00"),
        ("O valor total é de R$ 84.000,00. O pagamento é mensal.", "R$ 84.000,00"),
        ("Pagamento mensal. Valor total: R$ 84.000,00", "R$ 84.000,00"),
        ("O valor é R$ 50 mil, com vigência de um ano.", "R$ 50 mil"),
        ("O valor é R$ 50.000,00 (cinquenta mil reais).", "R$ 50.000,00"),
    ],
)
def test_quantia_inteira_nao_e_marcada_como_cortada(texto, trecho):
    assert not cortado(quantia_tem_qualificador_cortado, texto, trecho)


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("Vigência de 12 meses.", "12"),
        ("Vigência de 12 (doze) meses.", "12"),
        ("Vigência de 12 (doze) meses.", "12 (doze)"),
        ("Vigência de 12 meses.", "meses"),
        ("Vigência de 1 ano e 6 meses.", "1 ano"),
        ("Vigência de 1 ano e 6 meses.", "6 meses"),
        ("Vigência de 1 ano e meio.", "1 ano"),
    ],
)
def test_qualificador_da_vigencia_cortado(texto, trecho):
    assert cortado(vigencia_tem_qualificador_cortado, texto, trecho)


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("Vigência de 12 meses.", "12 meses"),
        ("Vigência de 12 meses, com renovação.", "12 meses"),
        ("Vigência por prazo indeterminado.", "prazo indeterminado"),
        ("Vigência de 1 ano e 6 meses.", "1 ano e 6 meses"),
    ],
)
def test_vigencia_inteira_nao_e_marcada_como_cortada(texto, trecho):
    assert not cortado(vigencia_tem_qualificador_cortado, texto, trecho)


@pytest.mark.parametrize(
    "trecho",
    [
        "15/03/2027",
        "até 15-03-2027",
        "15.03.2027",
        "2027-03-15",
        "dia 15 de março de 2027",
        "15 de Marco de 2027",
    ],
)
def test_le_data_completa(trecho):
    assert ler_data(trecho) == date(2027, 3, 15)


@pytest.mark.parametrize(
    "trecho",
    [
        "15/03",
        "15 de março",
        "março de 2027",
        "15/03/27",
        "31/02/2027",
        "entre 10 e 15/03/2027",
        "10/03/2027 ou 15/03/2027",
        "semana que vem",
    ],
)
def test_data_incompleta_ou_ambigua_nao_e_lida(trecho):
    assert ler_data(trecho) is None


@pytest.mark.parametrize(
    ("texto", "achados"),
    [
        ("CNPJ 12.345.678/0001-95.", ["12.345.678/0001-95"]),
        ("CNPJ:12345678000195", ["12345678000195"]),
        ("CNPJ 12.ABC.345/01DE-35", ["12.ABC.345/01DE-35"]),
        ("a 12.345.678/0001-95 b 98765432000110", ["12.345.678/0001-95", "98765432000110"]),
        ("Protocolo 123456780001950", []),
        ("Processo 1.12345678000195", []),
        ("CNPJ 12345678000195-1", []),
        ("Código abcdefghijkl12", []),
    ],
)
def test_acha_cnpjs_com_fronteiras(texto, achados):
    assert achar_cnpjs(texto) == achados


# ---------------------------------------------------------------- valor anual


@pytest.mark.parametrize(
    "trecho",
    [
        "R$ 90 mil por ano",
        "R$ 90 mil ao ano",
        "R$ 90 mil a cada ano",
        "R$ 90.000,00 anuais",
        "R$ 90.000,00 anualmente",
        "valor anual de R$ 90.000,00",
        "anuidade de R$ 90.000,00",
        "R$ 90 mil/ano",
        "R$ 90 mil por exercício",
        "R$ 90.000 a.a.",
        "R$ 90 mil por\nano",
    ],
)
def test_valor_anual_so_e_lido_onde_a_faixa_e_anual(trecho):
    assert ler_quantia(trecho) is None
    assert ler_quantia(trecho, aceita_anual=True) == Decimal("90000")


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("São R$ 90 mil por ano.", "R$ 90 mil"),
        ("São R$ 90 mil ao ano.", "R$ 90 mil"),
        ("São R$ 90.000,00 (noventa mil reais) anuais.", "R$ 90.000,00"),
        ("São R$ 90 mil, pagos anualmente.", "R$ 90 mil"),
        ("São R$ 90 mil/ano.", "R$ 90 mil"),
        ("São R$ 90 mil por exercício.", "R$ 90 mil"),
        ("São R$ 90.000 a.a.", "R$ 90.000"),
        ("O valor anual de R$ 90.000,00 foi aprovado.", "R$ 90.000,00"),
        ("Valor anual: R$ 90.000,00", "R$ 90.000,00"),
        ("Anuidade de R$ 90.000,00.", "R$ 90.000,00"),
        ("Reajuste pelo IPCA, valor anual de R$ 90.000,00.", "R$ 90.000,00"),
        # A expressão partida pela borda do trecho.
        ("São R$ 90 mil por ano.", "R$ 90 mil por"),
    ],
)
def test_qualificador_anual_fora_do_trecho(texto, trecho):
    assert cortado(quantia_tem_qualificador_cortado, texto, trecho)
    [intervalo] = localizar_trecho(texto, trecho)
    if not trecho.endswith("por"):
        assert not quantia_tem_qualificador_cortado(
            texto, intervalo.inicio, intervalo.fim, aceita_anual=True
        )


@pytest.mark.parametrize(
    "texto",
    [
        "São R$ 120.000,00 pelo prazo de 1 ano.",
        "São R$ 120.000,00 por um ano de serviço.",
        "Vigência de 1 ano, no total de R$ 120.000,00.",
        "Contrato anual no total de R$ 120.000,00.",
        "A vigência anual custa R$ 120.000,00 no total.",
        "São R$ 120.000,00, com reajuste anual pelo IPCA.",
        "São R$ 120.000,00, com renovação automática anual.",
        "São R$ 120.000,00 e reajuste de 5% ao ano.",
        "São R$ 120.000,00. O relatório é anual.",
    ],
)
def test_prazo_ou_reajuste_na_frase_nao_torna_o_valor_anual(texto):
    assert not cortado(quantia_tem_qualificador_cortado, texto, "R$ 120.000,00")
    assert ler_quantia("R$ 120.000,00 pelo prazo de um ano") == Decimal("120000")
