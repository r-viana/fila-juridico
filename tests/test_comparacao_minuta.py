import pytest

from app.servicos import comparacao_minuta, limites_ia
from app.servicos.comparacao_minuta import (
    OcorrenciaExtraida,
    RespostaConferencia,
    comparar,
    verificar_parte,
)
from app.servicos.conferencia_minuta import calcular_assinatura, calcular_reserva_minima
from app.servicos.divisao_partes import dividir_em_partes
from app.servicos.leitura_valores import ler_vigencia, normalizar_razao_social
from app.servicos.provedor_ia import montar_esquema, serializar_esquema
from app.servicos.texto_pdf import PaginaPdf
from app.tipos_demanda import obter_tipo

FORNECEDOR = obter_tipo("contrato_fornecedor")
DADOS = {
    "razao_social": "Dados Exemplo Ltda.",
    "cnpj": "12.345.678/0001-95",
    "vigencia": "12 meses",
}


def dividir(*textos, tamanho=13_500):
    paginas = [PaginaPdf(numero, texto) for numero, texto in enumerate(textos, start=1)]
    return dividir_em_partes(paginas, tamanho)


def resposta(*pares):
    return RespostaConferencia(
        ocorrencias=[OcorrenciaExtraida(item=item, trecho=trecho) for item, trecho in pares]
    )


def extrair(texto, *pares):
    [parte] = dividir(texto)
    return verificar_parte(parte, FORNECEDOR, resposta(*pares))


def conferir(extracoes, *, dados=DADOS, faixa="acima_1_milhao"):
    return {item.item: item for item in comparar(FORNECEDOR, dados, faixa, extracoes)}


def ocorrencia(item, trecho, pagina=1, cortado=False):
    return {"item": item, "trecho": trecho, "pagina": pagina, "cortado": cortado}


def extracao(*ocorrencias, cnpjs=()):
    return {
        "ocorrencias": list(ocorrencias),
        "cnpjs": [{"cnpj": cnpj, "pagina": pagina} for cnpj, pagina in cnpjs],
    }


# ---------------------------------------------------------------- esquema e orçamento


def test_esquema_e_estrito_e_o_modelo_nao_recebe_o_formulario():
    esquema = montar_esquema(RespostaConferencia)
    assert esquema["additionalProperties"] is False
    assert esquema["required"] == ["ocorrencias"]

    instrucoes = comparacao_minuta.montar_instrucoes(FORNECEDOR)
    assert "a contratada" in instrucoes
    assert "cnpj" not in instrucoes.casefold()


def test_maior_parte_cabe_no_teto_e_no_limite_por_minuto():
    tamanho = comparacao_minuta.calcular_tamanho_parte(FORNECEDOR)
    mensagem = comparacao_minuta.montar_mensagem("x" * tamanho)

    reserva = comparacao_minuta.calcular_reserva_conferencia(FORNECEDOR, mensagem)

    assert reserva <= limites_ia.TETO_POR_CHAMADA
    assert reserva <= limites_ia.LIMITE_TOKENS_MINUTO
    assert limites_ia.calcular_espera([], 1, reserva, limites_ia.datas.agora_utc()) == 0
    sobrecarga = limites_ia.estimar_tokens(
        comparacao_minuta.montar_instrucoes(FORNECEDOR),
        serializar_esquema(RespostaConferencia),
        comparacao_minuta.ABERTURA + comparacao_minuta.FECHAMENTO,
    )
    tokens = min(4_500, limites_ia.TETO_POR_CHAMADA - sobrecarga - 2_000)
    assert tamanho == tokens * limites_ia.CARACTERES_POR_TOKEN
    assert calcular_reserva_minima(FORNECEDOR) < reserva


def test_assinatura_muda_com_a_divisao_e_o_pypdf(monkeypatch):
    original = calcular_assinatura(FORNECEDOR)
    assert len(original) == 64 and calcular_assinatura(FORNECEDOR) == original

    monkeypatch.setattr("pypdf.__version__", "0.0.0")
    assert calcular_assinatura(FORNECEDOR) != original
    monkeypatch.undo()
    monkeypatch.setattr("app.servicos.divisao_partes.TAMANHO_SOBREPOSICAO", 400)
    assert calcular_assinatura(FORNECEDOR) != original


# ---------------------------------------------------------------- verificação


def test_so_guarda_trecho_que_existe_no_texto_enviado_com_a_pagina():
    [parte] = dividir("Contratada: Dados Exemplo Ltda.", "Vigência: 24 meses.")

    gravado = verificar_parte(
        parte,
        FORNECEDOR,
        resposta(
            ("nome_parte", "Dados Exemplo Ltda."),
            ("vigencia", "24 meses"),
            ("vigencia", "4 meses"),
            ("nome_parte", "Empresa Inventada S.A."),
            ("valor_total", "1"),
        ),
    )

    assert gravado["ocorrencias"] == [
        ocorrencia("nome_parte", "Dados Exemplo Ltda.", 1),
        ocorrencia("vigencia", "24 meses", 2),
    ]


def test_cnpj_vem_do_texto_e_nao_da_ia():
    [parte] = dividir(
        "CNPJ 11.222.333/0001-81 e 12345678000195.", "Alfanumérico 12.ABC.345/01DE-35"
    )

    gravado = verificar_parte(parte, FORNECEDOR, resposta())

    assert gravado["cnpjs"] == [
        {"cnpj": "11.222.333/0001-81", "pagina": 1},
        {"cnpj": "12345678000195", "pagina": 1},
        {"cnpj": "12.ABC.345/01DE-35", "pagina": 2},
    ]


@pytest.mark.parametrize(
    ("texto", "item", "trecho"),
    [
        ("O valor total é de R$ 5 milhões.", "valor_total", "R$ 5"),
        ("Pagamento mensal de R$ 5.000,00.", "valor_total", "R$ 5.000,00"),
        ("O valor é de R$ 850.000,00 por mês.", "valor_total", "R$ 850.000,00"),
        ("Vigência de 1 ano e 6 meses.", "vigencia", "1 ano"),
        ("Vigência de 12 meses.", "vigencia", "12"),
    ],
)
def test_qualificador_cortado_nao_e_comparado(texto, item, trecho):
    gravado = extrair(texto, (item, trecho))

    assert [o["cortado"] for o in gravado["ocorrencias"]] == [True]
    assert conferir([gravado])[item].situacao == "nao_comparavel"


@pytest.mark.parametrize(
    ("antes", "depois", "item", "trecho"),
    [
        ("O valor total é de R$ 5", "milhões, em parcela única.", "valor_total", "R$ 5"),
        ("A vigência é de 12", "meses a contar de hoje.", "vigencia", "12"),
    ],
)
def test_qualificador_do_outro_lado_da_borda_da_parte(antes, depois, item, trecho):
    # A primeira parte termina no número; a unidade só está na página seguinte.
    primeira, _ = dividir("x " * 700 + antes, depois + " y" * 700, tamanho=2_000)

    gravado = verificar_parte(primeira, FORNECEDOR, resposta((item, trecho)))

    assert [o["cortado"] for o in gravado["ocorrencias"]] == [True]


def test_qualificador_antes_do_comeco_da_sobreposicao():
    # A sobreposição começa exatamente no valor: "mensal" fica só no contexto.
    _, segunda = dividir(
        "y " * 400 + "pagamento mensal de R$ 9.000,00 " + "x " * 243,
        "z " * 700,
        tamanho=2_000,
    )
    assert segunda.texto.startswith("R$ 9.000,00")
    assert "mensal" in segunda.contexto_antes

    gravado = verificar_parte(segunda, FORNECEDOR, resposta(("valor_total", "R$ 9.000,00")))

    assert [o["cortado"] for o in gravado["ocorrencias"]] == [True]


# ---------------------------------------------------------------- comparação


def test_as_quatro_linhas_do_pdf_de_exemplo():
    gravado = extrair(
        "Contratada: Dados Exemplo Ltda., CNPJ 12.345.678/0001-59.\n"
        "Vigência: 24 meses.\nValor total: R$ 850.000,00.",
        ("nome_parte", "Dados Exemplo Ltda."),
        ("vigencia", "24 meses"),
        ("valor_total", "R$ 850.000,00"),
    )

    itens = conferir([gravado])

    assert {codigo: item.situacao for codigo, item in itens.items()} == {
        "nome_parte": "confere",
        "cnpj": "diverge",
        "vigencia": "diverge",
        "valor_total": "diverge",
    }
    assert itens["valor_total"].valor_formulario == "Acima de R$ 1 milhão"
    assert itens["valor_total"].rotulo == "Valor total do contrato"
    assert itens["cnpj"].valor_formulario == DADOS["cnpj"]
    assert itens["cnpj"].ocorrencias[0].trecho == "12.345.678/0001-59"
    assert itens["vigencia"].ocorrencias[0].paginas == [1]


def test_sem_nada_no_documento_e_nao_encontrado():
    itens = conferir([extracao()])

    assert {item.situacao for item in itens.values()} == {"nao_encontrado"}
    assert all(item.ocorrencias == [] for item in itens.values())


@pytest.mark.parametrize(
    ("trecho", "situacao"),
    [
        ("Dados Exemplo Ltda.", "confere"),
        ("DADOS EXEMPLO LIMITADA", "confere"),
        ("Dados  Exêmplo, Ltda", "confere"),
        ("Dados Exemplo S.A.", "confira"),
        ("Outra Empresa Ltda.", "confira"),
    ],
)
def test_razao_social(trecho, situacao):
    itens = conferir([extracao(ocorrencia("nome_parte", trecho))])

    assert itens["nome_parte"].situacao == situacao


@pytest.mark.parametrize(
    "nome", ["Banco Teste S.A.", "BANCO TESTE S/A", "Banco Teste Sociedade Anônima"]
)
def test_sociedade_anonima_normalizada(nome):
    assert normalizar_razao_social(nome) == "banco teste sa"


@pytest.mark.parametrize(
    ("trecho", "faixa", "situacao"),
    [
        ("R$ 100.000,00", "ate_100_mil", "confere"),
        ("R$ 100.000,01", "ate_100_mil", "diverge"),
        ("R$ 1.000.000,00", "de_100_mil_a_1_milhao", "confere"),
        ("R$ 1.000.000,01", "acima_1_milhao", "confere"),
        ("R$ 5.000,00 mensais", "ate_100_mil", "nao_comparavel"),
        ("R$ 90.000,00 por ano", "ate_100_mil", "nao_comparavel"),
        ("2% do patrimônio", "ate_100_mil", "nao_comparavel"),
        ("noventa mil reais", "ate_100_mil", "nao_comparavel"),
        ("R$ 90.000,00", None, "nao_comparavel"),
    ],
)
def test_valor_total(trecho, faixa, situacao):
    itens = conferir([extracao(ocorrencia("valor_total", trecho))], faixa=faixa)

    assert itens["valor_total"].situacao == situacao


@pytest.mark.parametrize(
    ("documento", "formulario", "situacao"),
    [
        ("12 (doze) meses", "12 meses, com renovação automática", "confere"),
        ("1 ano", "12 meses", "confere"),
        ("24 meses", "12 meses", "diverge"),
        ("prazo indeterminado", "Indeterminado", "confere"),
        ("prazo indeterminado", "12 meses", "diverge"),
        ("doze meses", "12 meses", "nao_comparavel"),
        ("90 dias", "3 meses", "nao_comparavel"),
        ("12 meses", "um ano", "nao_comparavel"),
    ],
)
def test_vigencia(documento, formulario, situacao):
    itens = conferir(
        [extracao(ocorrencia("vigencia", documento))], dados={**DADOS, "vigencia": formulario}
    )

    assert itens["vigencia"].situacao == situacao


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("12 meses", 12),
        ("doze (12) meses", 12),
        ("2 anos", 24),
        ("1 mês", 1),
        ("0 meses", None),
        ("2,5 anos", None),
        ("1 ano e 6 meses", None),
        ("1 ano e seis meses", None),
        ("1 ano e meio", None),
        ("12 meses, com aviso de 30 dias", None),
        ("indeterminado após 12 meses", None),
        ("sem prazo definido", None),
    ],
)
def test_ler_vigencia(texto, meses):
    assert ler_vigencia(texto) == meses


def test_junta_ocorrencias_iguais_entre_partes():
    # A repetida pela sobreposição vira uma só.
    itens = conferir(
        [
            extracao(ocorrencia("valor_total", "R$ 850.000,00", 2)),
            extracao(
                ocorrencia("valor_total", "R$ 850.000,00", 2),
                ocorrencia("valor_total", "R$ 850 mil", 5),
            ),
        ],
        faixa="de_100_mil_a_1_milhao",
    )

    assert itens["valor_total"].situacao == "confere"
    [unica] = itens["valor_total"].ocorrencias
    assert (unica.trecho, unica.paginas) == ("R$ 850.000,00", [2, 5])


def test_duas_informacoes_diferentes_ficam_para_a_pessoa_conferir():
    itens = conferir(
        [
            extracao(ocorrencia("vigencia", "12 meses", 1)),
            extracao(ocorrencia("vigencia", "24 meses", 4)),
        ]
    )

    assert itens["vigencia"].situacao == "confira"
    assert [(o.trecho, o.paginas) for o in itens["vigencia"].ocorrencias] == [
        ("12 meses", [1]),
        ("24 meses", [4]),
    ]


def test_uma_ocorrencia_cortada_contamina_o_mesmo_valor():
    itens = conferir(
        [
            extracao(
                ocorrencia("valor_total", "R$ 90.000,00", 1),
                ocorrencia("valor_total", "R$ 90.000,00", 3, cortado=True),
            )
        ],
        faixa="ate_100_mil",
    )

    assert itens["valor_total"].situacao == "nao_comparavel"


@pytest.mark.parametrize(
    ("cnpjs", "situacao", "aviso"),
    [
        ([("12345678000195", 1)], "confere", None),
        (
            [("11.222.333/0001-81", 1), ("12.345.678/0001-95", 2)],
            "confere",
            comparacao_minuta.AVISO_OUTROS_CNPJS,
        ),
        ([("11.222.333/0001-81", 1)], "diverge", None),
        ([], "nao_encontrado", None),
    ],
)
def test_cnpj(cnpjs, situacao, aviso):
    item = conferir([extracao(cnpjs=cnpjs)])["cnpj"]

    assert (item.situacao, item.aviso) == (situacao, aviso)
