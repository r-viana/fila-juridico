from datetime import timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError

from app.modelos import (
    FUNCIONALIDADE_CONFERENCIA_MINUTA,
    FUNCIONALIDADE_SUGESTAO_PEDIDO,
    ControleIA,
    UsoIA,
)
from app.servicos import limites_ia
from app.servicos.limites_ia import (
    IAFechada,
    LimiteExcedido,
    RegistroUso,
    TravaNaoObtida,
    calcular_espera,
)
from app.servicos.provedor_ia import (
    ChaveOuModeloRecusado,
    Consumo,
    ProvedorInstavel,
    RespostaIA,
    RespostaInutilizavel,
)
from conftest import AGORA_FIXO

USUARIO = 1
OUTRO = 2


def uso(tokens, ha_segundos, usuario_id=OUTRO):
    return RegistroUso(usuario_id, tokens, AGORA_FIXO - timedelta(seconds=ha_segundos))


# ---------------------------------------------------------------- orçamento


@pytest.mark.parametrize("sobrecarga", [0, 900, 3_000, 6_000, 9_001])
def test_maior_parte_cabe_no_teto_e_no_limite_por_minuto(sobrecarga):
    instrucoes = "i" * sobrecarga

    texto = "t" * limites_ia.calcular_caracteres_parte(instrucoes, "")
    reserva = limites_ia.calcular_reserva(
        instrucoes, "", texto, limites_ia.MAX_SAIDA_CONFERENCIA
    )

    assert len(texto) <= 4_500 * 3
    assert reserva <= limites_ia.TETO_POR_CHAMADA
    assert reserva <= limites_ia.LIMITE_TOKENS_MINUTO
    assert calcular_espera([], USUARIO, reserva, AGORA_FIXO) == 0


def test_parte_usa_o_maximo_quando_ha_folga_e_encolhe_com_a_sobrecarga():
    assert limites_ia.calcular_caracteres_parte("", "") == 4_500 * 3
    assert limites_ia.calcular_caracteres_parte("i" * 6_000, "") == 3_500 * 3
    with pytest.raises(ValueError):
        limites_ia.calcular_caracteres_parte("i" * 16_500, "")


def test_maior_texto_colado_cabe_no_teto():
    # Folga de 3.000 tokens para instruções e esquema da sugestão (Fase B).
    reserva = limites_ia.calcular_reserva(
        "i" * 9_000,
        "",
        "t" * limites_ia.MAXIMO_CARACTERES_TEXTO_COLADO,
        limites_ia.MAX_SAIDA_SUGESTAO,
    )

    assert reserva == limites_ia.TETO_POR_CHAMADA
    assert calcular_espera([], USUARIO, reserva, AGORA_FIXO) == 0


# ---------------------------------------------------------------- três limites


def test_limite_por_minuto_espera_o_necessario_sair_da_janela():
    usos = [uso(1_000, 10), uso(3_000, 50), uso(3_000, 30)]

    assert calcular_espera(usos, USUARIO, 500, AGORA_FIXO) == 0
    # 7.000 + 3.500: basta o registro mais antigo sair (daqui a 10 s).
    assert calcular_espera(usos, USUARIO, 3_500, AGORA_FIXO) == 10
    # Aqui precisam sair os dois mais antigos (o segundo, daqui a 30 s).
    assert calcular_espera(usos, USUARIO, 6_000, AGORA_FIXO) == 30


def test_janela_do_minuto_e_deslizante():
    assert calcular_espera([uso(7_500, 59)], USUARIO, 1, AGORA_FIXO) == 1
    assert calcular_espera([uso(7_500, 60)], USUARIO, 1, AGORA_FIXO) == 0


def test_limite_diario_de_tokens():
    usos = [uso(7_500, 3_600 + indice) for indice in range(24)]

    assert calcular_espera(usos, USUARIO, 1, AGORA_FIXO) == 86_400 - 3_623
    assert calcular_espera(usos[:-1], USUARIO, 1, AGORA_FIXO) == 0


def test_limite_de_chamadas_por_usuario_conta_tentativas_sem_tokens():
    usos = [uso(0, 100 + indice, USUARIO) for indice in range(30)]

    assert calcular_espera(usos[:29], USUARIO, 1, AGORA_FIXO) == 0
    assert calcular_espera(usos, USUARIO, 1, AGORA_FIXO) == 86_400 - 129
    assert calcular_espera(usos, OUTRO, 1, AGORA_FIXO) == 0


def test_chamada_acima_do_teto_e_erro_de_programacao():
    with pytest.raises(ValueError):
        calcular_espera([], USUARIO, limites_ia.TETO_POR_CHAMADA + 1, AGORA_FIXO)


# ---------------------------------------------------------------- reserva no banco


def listar_usos(sessao):
    sessao.expire_all()
    return list(sessao.scalars(select(UsoIA).order_by(UsoIA.id)))


def reservar(sessao, tokens=5_000, usuario_id=USUARIO):
    return limites_ia.reservar(sessao, usuario_id, FUNCIONALIDADE_SUGESTAO_PEDIDO, tokens)


def test_reserva_grava_e_encerra_a_transacao(sessao_banco, relogio_fixo):
    uso_id = reservar(sessao_banco)

    assert not sessao_banco.in_transaction()
    [registro] = listar_usos(sessao_banco)
    assert (registro.id, registro.usuario_id, registro.tokens) == (uso_id, USUARIO, 5_000)
    assert registro.funcionalidade == FUNCIONALIDADE_SUGESTAO_PEDIDO


def test_reserva_recusada_nao_grava(sessao_banco, relogio_fixo):
    reservar(sessao_banco)

    with pytest.raises(LimiteExcedido) as erro:
        reservar(sessao_banco, usuario_id=OUTRO)

    assert erro.value.aguardar_segundos == 60
    assert len(listar_usos(sessao_banco)) == 1


def test_reserva_volta_a_caber_depois_da_janela(sessao_banco, monkeypatch):
    monkeypatch.setattr("app.servicos.datas.agora_utc", lambda: AGORA_FIXO)
    reservar(sessao_banco)
    monkeypatch.setattr(
        "app.servicos.datas.agora_utc", lambda: AGORA_FIXO + timedelta(seconds=61)
    )

    reservar(sessao_banco)

    assert len(listar_usos(sessao_banco)) == 2


def test_sem_a_linha_de_controle_a_ia_fica_fechada(sessao_banco):
    assert limites_ia.ia_aberta(sessao_banco) is True
    sessao_banco.execute(delete(ControleIA))
    sessao_banco.commit()

    assert limites_ia.ia_aberta(sessao_banco) is False
    with pytest.raises(IAFechada):
        reservar(sessao_banco)
    assert listar_usos(sessao_banco) == []


def test_comando_de_trava_no_postgresql(sessao_banco):
    # O SQLite não tem lock_timeout nem FOR UPDATE: confere-se o SQL do PostgreSQL.
    consulta = str(
        limites_ia.consulta_controle_travado().compile(dialect=postgresql.dialect())
    )

    assert consulta.rstrip().endswith("FOR UPDATE")
    assert "controle_ia" in consulta
    assert limites_ia.COMANDOS_TRAVA_POSTGRESQL == ("SET LOCAL lock_timeout = '2s'",)
    assert limites_ia.montar_comandos_trava(sessao_banco) == ()


class ErroDoDriver(Exception):
    def __init__(self, sqlstate):
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("sqlstate", "esperado"), [("55P03", TravaNaoObtida), ("08006", OperationalError)]
)
def test_trava_nao_obtida_e_traduzida(sessao_banco, monkeypatch, sqlstate, esperado):
    def falhar(sessao):
        raise OperationalError("SELECT", {}, ErroDoDriver(sqlstate))

    monkeypatch.setattr(limites_ia, "travar_controle", falhar)

    with pytest.raises(esperado):
        reservar(sessao_banco)


# ---------------------------------------------------------------- acerto depois da chamada


def test_sucesso_troca_a_reserva_pelo_consumo(sessao_banco, relogio_fixo):
    uso_id = reservar(sessao_banco)
    resposta = RespostaIA(
        dados=None, consumo=Consumo(entrada=900, saida=100, raciocinio=40), motivo_termino="stop"
    )

    devolvida = limites_ia.chamar_com_reserva(sessao_banco, uso_id, 5_000, lambda: resposta)

    assert devolvida is resposta
    assert listar_usos(sessao_banco)[0].tokens == 1_000


def test_sucesso_sem_consumo_mantem_a_reserva(sessao_banco, relogio_fixo):
    uso_id = reservar(sessao_banco)
    resposta = RespostaIA(dados=None, consumo=None, motivo_termino="stop")

    limites_ia.chamar_com_reserva(sessao_banco, uso_id, 5_000, lambda: resposta)

    assert listar_usos(sessao_banco)[0].tokens == 5_000


@pytest.mark.parametrize(
    ("erro", "tokens"),
    [
        (ChaveOuModeloRecusado(codigo_http=401), 0),
        (RespostaInutilizavel(consumo=Consumo(entrada=900, saida=100, raciocinio=None)), 1_000),
        (RespostaInutilizavel(), 5_000),
        (ProvedorInstavel(codigo_http=500), 5_000),
        (RuntimeError("inesperado"), 5_000),
    ],
    ids=["chave", "cortada-com-consumo", "cortada-sem-consumo", "instavel", "inesperado"],
)
def test_falha_conta_como_chamada_e_registra_o_custo(sessao_banco, relogio_fixo, erro, tokens):
    uso_id = reservar(sessao_banco)

    def falhar():
        raise erro

    with pytest.raises(type(erro)):
        limites_ia.chamar_com_reserva(sessao_banco, uso_id, 5_000, falhar)

    [registro] = listar_usos(sessao_banco)
    assert registro.tokens == tokens


def test_funcionalidade_desconhecida_e_recusada_pelo_banco(sessao_banco, relogio_fixo):
    with pytest.raises(IntegrityError, match="funcionalidade_valida"):
        limites_ia.reservar(sessao_banco, USUARIO, "outra", 100)

    limites_ia.reservar(sessao_banco, USUARIO, FUNCIONALIDADE_CONFERENCIA_MINUTA, 100)
    assert len(listar_usos(sessao_banco)) == 1
