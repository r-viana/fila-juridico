from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, select

from app.modelos import Evento, Pedido
from conftest import AGORA_FIXO, CABECALHO_APP, entrar


@pytest.fixture
def cenario(cliente_com_banco, criar_usuario, relogio_fixo):
    solicitante = criar_usuario("solicitante")
    juridico = criar_usuario("juridico")
    assert entrar(cliente_com_banco, juridico.email).status_code == 200
    return cliente_com_banco, solicitante, juridico


def obter_fila(cliente):
    resposta = cliente.get("/api/fila")
    assert resposta.status_code == 200
    return resposta.json()


def titulos_por_secao(fila):
    return {secao["codigo"]: [c["titulo"] for c in secao["pedidos"]] for secao in fila["secoes"]}


def cartoes(fila):
    return {c["titulo"]: c for secao in fila["secoes"] for c in secao["pedidos"]}


def ajustar(cliente, pedido_id, ajuste):
    resposta = cliente.post(
        f"/api/pedidos/{pedido_id}/prioridade",
        json={"ajuste": ajuste, "motivo": "Motivo do ajuste de teste."},
        headers=CABECALHO_APP,
    )
    assert resposta.status_code == 200


@pytest.mark.parametrize("perfil", ["solicitante", "administrador"])
def test_so_o_juridico_ve_a_fila(cliente_com_banco, criar_usuario, perfil):
    entrar(cliente_com_banco, criar_usuario(perfil).email)

    assert cliente_com_banco.get("/api/fila").status_code == 403


def test_fila_vazia(cenario):
    cliente, _, _ = cenario

    fila = obter_fila(cliente)

    assert fila["secoes"] == []
    assert set(fila["contadores"].values()) == {0}
    assert fila["hoje"] == "2026-12-04"
    assert fila["regra"]


def test_secoes_ordem_e_contadores(cenario, inserir_pedido):
    cliente, solicitante, juridico = cenario
    inserir_pedido(solicitante, titulo="longo", dias=40)
    inserir_pedido(solicitante, titulo="breve", dias=7)
    inserir_pedido(solicitante, titulo="critico baixo", dias=2)
    inserir_pedido(solicitante, titulo="critico alto", dias=4, tipo="societario")
    inserir_pedido(solicitante, titulo="hoje", dias=0)
    inserir_pedido(
        solicitante, titulo="vencido", dias=-2, status="em_analise", responsavel=juridico
    )
    topo = inserir_pedido(solicitante, titulo="no topo", dias=30)
    fim = inserir_pedido(solicitante, titulo="adiado vencido", dias=-9)
    ajustar(cliente, topo, "topo")
    ajustar(cliente, fim, "fim")
    inserir_pedido(solicitante, titulo="aguarda vencido", dias=-1, status="aguardando_solicitante")
    inserir_pedido(solicitante, titulo="aguarda folgado", dias=9, status="aguardando_solicitante")
    inserir_pedido(solicitante, titulo="concluido", dias=-1, status="concluida")
    inserir_pedido(solicitante, titulo="cancelado", dias=-1, status="cancelada")

    fila = obter_fila(cliente)

    assert [secao["codigo"] for secao in fila["secoes"]] == [
        "priorizados",
        "vencido",
        "vence_hoje",
        "critico",
        "em_breve",
        "longo_prazo",
        "adiados",
        "aguardando",
    ]
    assert titulos_por_secao(fila) == {
        "priorizados": ["no topo"],
        "vencido": ["vencido"],
        "vence_hoje": ["hoje"],
        "critico": ["critico alto", "critico baixo"],
        "em_breve": ["breve"],
        "longo_prazo": ["longo"],
        "adiados": ["adiado vencido"],
        "aguardando": ["aguarda vencido", "aguarda folgado"],
    }
    assert fila["contadores"] == {
        "vencidos": 2,
        "vencem_hoje": 1,
        "vencem_na_semana": 3,
        "na_fila": 8,
        "aguardando": 2,
        "aguardando_vencidos": 1,
        "recebidos": 7,
        "recebidos_vencidos": 1,
        "em_atendimento": 3,
        "em_atendimento_vencidos": 2,
    }
    todos = cartoes(fila)
    assert todos["adiado vencido"]["faixa"] == "vencido"
    assert todos["aguarda vencido"]["faixa"] == "vencido"
    assert todos["vencido"]["responsavel_nome"] == juridico.nome
    assert todos["vencido"]["sou_responsavel"] is True
    assert todos["hoje"]["sou_responsavel"] is False
    assert todos["hoje"]["solicitante_nome"] == solicitante.nome
    assert todos["hoje"]["solicitante_area"] == "comercial"
    assert todos["no topo"]["ajuste"]["ajuste"] == "topo"
    assert todos["no topo"]["ajuste"]["autor_nome"] == juridico.nome
    assert todos["no topo"]["ajuste"]["motivo"] == "Motivo do ajuste de teste."
    assert todos["hoje"]["ajuste"] is None


@pytest.mark.parametrize(("dias", "faixa", "semana"), [(0, "vence_hoje", False), (3, "critico", True)])
def test_prazo_aparece_em_quem_aguarda_o_solicitante(
    cenario, inserir_pedido, dias, faixa, semana
):
    cliente, solicitante, _ = cenario
    inserir_pedido(solicitante, dias=dias, status="aguardando_solicitante")

    fila = obter_fila(cliente)

    cartao = fila["secoes"][0]["pedidos"][0]
    assert fila["secoes"][0]["codigo"] == "aguardando"
    assert cartao["dias_para_vencer"] == dias
    assert cartao["faixa"] == faixa
    assert cartao["vence_na_semana"] is semana
    # Os contadores do topo não incluem quem aguarda.
    assert fila["contadores"]["vencem_hoje"] == 0
    assert fila["contadores"]["vencem_na_semana"] == 0


def test_ajuste_nao_reordena_quem_aguarda(cenario, inserir_pedido):
    cliente, solicitante, _ = cenario
    inserir_pedido(solicitante, titulo="primeiro", dias=1, status="aguardando_solicitante")
    depois = inserir_pedido(solicitante, titulo="segundo", dias=2, status="aguardando_solicitante")
    ajustar(cliente, depois, "topo")

    fila = obter_fila(cliente)

    assert titulos_por_secao(fila) == {"aguardando": ["primeiro", "segundo"]}
    assert cartoes(fila)["segundo"]["ajuste"]["ajuste"] == "topo"


def test_virada_de_dia_usa_sao_paulo(cenario, inserir_pedido, monkeypatch):
    cliente, solicitante, _ = cenario
    inserir_pedido(solicitante, dias=0)  # data-limite 04/12
    # 02:00 UTC de 05/12 ainda é 04/12 em São Paulo.
    monkeypatch.setattr(
        "app.servicos.datas.agora_utc", lambda: datetime(2026, 12, 5, 2, 0, tzinfo=UTC)
    )

    fila = obter_fila(cliente)

    assert fila["hoje"] == "2026-12-04"
    assert fila["contadores"]["vencem_hoje"] == 1
    assert fila["contadores"]["vencidos"] == 0


def test_dias_parado_ignora_o_ajuste_de_prioridade(cenario, inserir_pedido):
    cliente, solicitante, _ = cenario
    pedido_id = inserir_pedido(solicitante, aberto_ha=6)
    ajustar(cliente, pedido_id, "topo")

    cartao = obter_fila(cliente)["secoes"][0]["pedidos"][0]

    assert cartao["dias_parado"] == 6
    assert "Parado há 6 dias: +12" in cartao["motivos"]
    assert cartao["pontos"] == 22


def test_assumir_zera_os_dias_parado(cenario, inserir_pedido):
    cliente, solicitante, _ = cenario
    pedido_id = inserir_pedido(solicitante, aberto_ha=6)
    cliente.post(
        f"/api/pedidos/{pedido_id}/assumir", json={"de_outro": False}, headers=CABECALHO_APP
    )

    assert obter_fila(cliente)["secoes"][0]["pedidos"][0]["dias_parado"] == 0


def test_tipo_que_saiu_da_configuracao_continua_na_fila(cenario, inserir_pedido):
    cliente, solicitante, _ = cenario
    inserir_pedido(solicitante, tipo="tipo_antigo")

    cartao = obter_fila(cliente)["secoes"][0]["pedidos"][0]

    assert cartao["tipo_rotulo"] == "tipo_antigo"
    assert cartao["pontos"] == 20


def test_get_nao_tem_efeito_e_nao_e_guardado_em_cache(cenario, inserir_pedido, sessao_banco):
    cliente, solicitante, _ = cenario
    inserir_pedido(solicitante)

    primeira = cliente.get("/api/fila")
    segunda = cliente.get("/api/fila")

    assert primeira.headers["cache-control"] == "no-store"
    assert primeira.json() == segunda.json()
    assert sessao_banco.scalar(select(func.count()).select_from(Evento)) == 1
    assert sessao_banco.scalar(select(Pedido.status)) == "recebida"


def test_numero_de_consultas_nao_cresce_com_a_fila(cenario, inserir_pedido, motor_teste):
    cliente, solicitante, juridico = cenario
    consultas = []

    def contar(*args):
        consultas.append(args[2])

    def medir():
        consultas.clear()
        event.listen(motor_teste, "before_cursor_execute", contar)
        obter_fila(cliente)
        event.remove(motor_teste, "before_cursor_execute", contar)
        return len(consultas)

    inserir_pedido(solicitante, status="em_analise", responsavel=juridico)
    com_um = medir()
    for numero in range(5):
        inserir_pedido(
            solicitante,
            status="em_analise",
            responsavel=juridico,
            aberto_ha=numero,
            dias=numero,
        )
    com_seis = medir()
    inserir_pedido(solicitante, status="aguardando_solicitante", responsavel=juridico)
    inserir_pedido(solicitante)
    com_outras_situacoes = medir()

    assert com_um == com_seis == com_outras_situacoes


def test_ordem_dentro_da_faixa_considera_o_tempo_parado(cenario, inserir_pedido):
    cliente, solicitante, _ = cenario
    inserir_pedido(solicitante, titulo="recente", dias=10)
    inserir_pedido(solicitante, titulo="parado", dias=12, aberto_ha=3)

    assert titulos_por_secao(obter_fila(cliente)) == {"em_breve": ["parado", "recente"]}


def instante(texto):
    # O SQLite dos testes devolve datetime sem fuso.
    return datetime.fromisoformat(texto).replace(tzinfo=None)


def test_cartao_informa_quando_foi_incluido_e_quando_pediram_informacoes(
    cenario, inserir_pedido, monkeypatch
):
    cliente, solicitante, juridico = cenario
    pedido_id = inserir_pedido(
        solicitante, status="em_analise", responsavel=juridico, aberto_ha=3
    )
    incluido_em = (AGORA_FIXO - timedelta(days=3)).replace(tzinfo=None)

    def mudar(status, momento):
        monkeypatch.setattr("app.servicos.datas.agora_utc", lambda: momento)
        resposta = cliente.post(
            f"/api/pedidos/{pedido_id}/status",
            json={"status": status, "mensagem": "Mensagem de teste da fila."},
            headers=CABECALHO_APP,
        )
        assert resposta.status_code == 200

    cartao = obter_fila(cliente)["secoes"][0]["pedidos"][0]
    assert instante(cartao["criado_em"]) == incluido_em
    assert cartao["informacoes_pedidas_em"] is None

    mudar("aguardando_solicitante", AGORA_FIXO)
    mudar("em_analise", AGORA_FIXO + timedelta(minutes=1))
    assert obter_fila(cliente)["secoes"][0]["pedidos"][0]["informacoes_pedidas_em"] is None

    mudar("aguardando_solicitante", AGORA_FIXO + timedelta(minutes=2))
    cartao = obter_fila(cliente)["secoes"][0]["pedidos"][0]
    assert instante(cartao["informacoes_pedidas_em"]) == (
        AGORA_FIXO + timedelta(minutes=2)
    ).replace(tzinfo=None)
    assert instante(cartao["criado_em"]) == incluido_em


def test_ultimo_evento_id_muda_so_quando_ha_evento_novo(cenario, inserir_pedido, sessao_banco):
    cliente, solicitante, _ = cenario
    pedido_id = inserir_pedido(solicitante, titulo="alterado")
    inserir_pedido(solicitante, titulo="parado")

    def ids_por_titulo():
        return {t: c["ultimo_evento_id"] for t, c in cartoes(obter_fila(cliente)).items()}

    def maior_id_no_banco():
        return sessao_banco.scalar(
            select(func.max(Evento.id)).where(Evento.pedido_id == pedido_id)
        )

    antes = ids_por_titulo()
    assert antes["alterado"] == maior_id_no_banco()
    assert ids_por_titulo() == antes

    ajustar(cliente, pedido_id, "topo")
    depois_do_ajuste = ids_por_titulo()
    assert depois_do_ajuste["alterado"] > antes["alterado"]
    assert depois_do_ajuste["alterado"] == maior_id_no_banco()
    assert depois_do_ajuste["parado"] == antes["parado"]

    resposta = cliente.post(
        f"/api/pedidos/{pedido_id}/assumir", json={"de_outro": False}, headers=CABECALHO_APP
    )
    assert resposta.status_code == 200
    assert ids_por_titulo()["alterado"] > depois_do_ajuste["alterado"]


def test_totais_dos_menus_separam_recebidos_de_em_atendimento(cenario, inserir_pedido):
    cliente, solicitante, juridico = cenario
    inserir_pedido(solicitante, dias=-1)
    inserir_pedido(solicitante, dias=-1)
    inserir_pedido(solicitante, dias=3)
    inserir_pedido(solicitante, dias=5, status="em_analise", responsavel=juridico)
    inserir_pedido(solicitante, dias=-4, status="aguardando_solicitante")
    inserir_pedido(solicitante, dias=-4, status="concluida")

    contadores = obter_fila(cliente)["contadores"]

    assert contadores["recebidos"] == 3
    assert contadores["recebidos_vencidos"] == 2
    assert contadores["em_atendimento"] == 2
    assert contadores["em_atendimento_vencidos"] == 1
    # A linha de totais da tela continua sem quem aguarda o solicitante.
    assert contadores["vencidos"] == 2
    assert contadores["na_fila"] == 4
