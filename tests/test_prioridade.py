from datetime import UTC, date, datetime, timedelta

import pytest

from app.servicos import prioridade
from app.servicos.prioridade import (
    DadosPrioridade,
    avaliar,
    calcular_faixa,
    chave_ordenacao,
    descrever_regra,
    titulo_faixa,
)
from app.tipos_demanda import TIPOS_DEMANDA

HOJE = date(2026, 12, 4)


def montar_dados(**substituicoes):
    campos = {
        "data_limite": HOJE + timedelta(days=10),
        "tipo_rotulo": "Parecer / consulta jurídica",
        "risco": "baixo",
        "faixa_valor": None,
        "ultima_movimentacao": HOJE,
        "ajuste": None,
    }
    campos.update(substituicoes)
    return DadosPrioridade(**campos)


@pytest.mark.parametrize(
    ("dias", "faixa"),
    [
        (-1, "vencido"),
        (0, "vence_hoje"),
        (1, "critico"),
        (5, "critico"),
        (6, "em_breve"),
        (20, "em_breve"),
        (21, "longo_prazo"),
    ],
)
def test_faixas(dias, faixa):
    assert calcular_faixa(HOJE + timedelta(days=dias), HOJE) == faixa


@pytest.mark.parametrize(("dias", "esperado"), [(-1, False), (0, False), (1, True), (7, True), (8, False)])
def test_vence_na_semana(dias, esperado):
    avaliacao = avaliar(montar_dados(data_limite=HOJE + timedelta(days=dias)), HOJE)

    assert avaliacao.vence_na_semana is esperado
    assert avaliacao.dias_para_vencer == dias


@pytest.mark.parametrize(("risco", "pontos"), [("baixo", 10), ("medio", 20), ("alto", 30)])
def test_pontos_de_risco(risco, pontos):
    assert avaliar(montar_dados(risco=risco), HOJE).pontos == pontos


@pytest.mark.parametrize(
    ("faixa_valor", "pontos"),
    [(None, 0), ("ate_100_mil", 10), ("de_100_mil_a_1_milhao", 20), ("acima_1_milhao", 30)],
)
def test_pontos_de_valor(faixa_valor, pontos):
    avaliacao = avaliar(montar_dados(faixa_valor=faixa_valor), HOJE)

    assert avaliacao.pontos == 10 + pontos
    assert any(motivo.startswith("Valor") for motivo in avaliacao.motivos) is (pontos > 0)


@pytest.mark.parametrize(
    ("dias_parado", "pontos"), [(0, 0), (1, 2), (14, 28), (15, 30), (100, 30)]
)
def test_pontos_de_tempo_parado_tem_teto(dias_parado, pontos):
    dados = montar_dados(ultima_movimentacao=HOJE - timedelta(days=dias_parado))

    avaliacao = avaliar(dados, HOJE)

    assert avaliacao.dias_parado == dias_parado
    assert avaliacao.pontos == 10 + pontos


def test_dias_parado_nunca_e_negativo():
    avaliacao = avaliar(montar_dados(ultima_movimentacao=HOJE + timedelta(days=1)), HOJE)

    assert avaliacao.dias_parado == 0


def test_tipo_desconhecido_conta_como_risco_medio():
    avaliacao = avaliar(montar_dados(risco=None, tipo_rotulo="tipo_antigo"), HOJE)

    assert avaliacao.pontos == 20
    assert "Risco médio (tipo_antigo): +20" in avaliacao.motivos


def test_motivos_no_plural():
    dados = montar_dados(
        data_limite=HOJE - timedelta(days=3),
        tipo_rotulo="Societário / procuração",
        risco="alto",
        faixa_valor="acima_1_milhao",
        ultima_movimentacao=HOJE - timedelta(days=4),
    )

    assert avaliar(dados, HOJE).motivos == [
        "Vencido há 3 dias",
        "Risco alto (Societário / procuração): +30",
        "Valor acima de R$ 1 milhão: +30",
        "Parado há 4 dias: +8",
    ]


@pytest.mark.parametrize(
    ("dias", "texto"),
    [(-1, "Vencido há 1 dia"), (0, "Vence hoje"), (1, "Vence em 1 dia"), (4, "Vence em 4 dias")],
)
def test_motivo_do_prazo(dias, texto):
    avaliacao = avaliar(montar_dados(data_limite=HOJE + timedelta(days=dias)), HOJE)

    assert avaliacao.motivos[0] == texto


def test_motivo_de_um_dia_parado():
    dados = montar_dados(ultima_movimentacao=HOJE - timedelta(days=1))

    assert "Parado há 1 dia: +2" in avaliar(dados, HOJE).motivos


def test_riscos_dos_tipos():
    assert {tipo.codigo: tipo.risco for tipo in TIPOS_DEMANDA} == {
        "contrato_fornecedor": "medio",
        "contrato_cliente": "alto",
        "societario": "alto",
        "parecer": "baixo",
    }


def _chave(dias=10, risco="baixo", ajuste=None, criado=0, pedido_id=1):
    data_limite = HOJE + timedelta(days=dias)
    avaliacao = avaliar(montar_dados(data_limite=data_limite, risco=risco), HOJE)
    criado_em = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=criado)
    return chave_ordenacao(avaliacao, ajuste, data_limite, criado_em, pedido_id)


def test_ajuste_vence_faixa():
    assert _chave(dias=40, ajuste="topo") < _chave(dias=-5)
    assert _chave(dias=40) < _chave(dias=-5, ajuste="fim")


def test_faixa_vence_pontos():
    assert _chave(dias=-1, risco="baixo") < _chave(dias=0, risco="alto")


def test_pontos_vencem_data_dentro_da_faixa():
    assert _chave(dias=15, risco="alto") < _chave(dias=7, risco="baixo")


def test_desempates():
    assert _chave(dias=7, pedido_id=9) < _chave(dias=8, pedido_id=1)
    assert _chave(criado=1, pedido_id=9) < _chave(criado=2, pedido_id=1)
    assert _chave(pedido_id=1) < _chave(pedido_id=2)


def test_titulos_das_faixas():
    assert [titulo_faixa(faixa) for faixa in prioridade.ORDEM_FAIXAS] == [
        "Vencidos",
        "Vence hoje",
        "Crítico (1 a 5 dias)",
        "Vence em breve (6 a 20 dias)",
        "Longo prazo (mais de 20 dias)",
    ]


def test_regra_descreve_os_pesos():
    texto = "\n".join(descrever_regra())

    assert "2 por dia, no máximo 30" in texto
    assert "Societário / procuração: alto, +30" in texto
    assert "Acima de R$ 1 milhão: +30" in texto
    assert "Área e pessoa que pediu não somam pontos." in texto


@pytest.mark.parametrize(
    ("constante", "valor", "trecho"),
    [
        ("PONTOS_POR_DIA_PARADO", 7, "7 por dia"),
        ("MAXIMO_PONTOS_PARADO", 99, "no máximo 99"),
        ("DIAS_CRITICO", 3, "Crítico (1 a 3 dias)"),
        ("DIAS_SEMANA", 9, "próximos 9 dias"),
        ("PONTOS_RISCO", {"baixo": 11, "medio": 22, "alto": 33}, "alto, +33"),
    ],
)
def test_texto_da_regra_acompanha_as_constantes(monkeypatch, constante, valor, trecho):
    assert trecho not in "\n".join(descrever_regra())

    monkeypatch.setattr(prioridade, constante, valor)

    assert trecho in "\n".join(descrever_regra())
