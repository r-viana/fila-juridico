"""Comentários, marca de "visto" e o 422 que ecoa texto não codificável."""

import json

import pytest
from sqlalchemy import event, func, select

from app.esquemas.pedidos import PedidoDetalhe
from app.modelos import Evento, Pedido
from app.servicos import acoes as servico_acoes
from app.servicos.dados_exemplo import garantir_contas_demonstracao
from app.servicos.pedidos_exemplo import criar_pedidos_exemplo
from conftest import CABECALHO_APP, entrar

pytestmark = pytest.mark.usefixtures("relogio_fixo")


@pytest.fixture
def cenario(criar_usuario, inserir_pedido):
    dono = criar_usuario("solicitante")
    juridico = criar_usuario("juridico")
    pedido_id = inserir_pedido(dono, status="em_analise", responsavel=juridico, aberto_ha=6)
    return dono, juridico, pedido_id


def logar(cliente, usuario):
    cliente.cookies.clear()
    assert entrar(cliente, usuario.email).status_code == 200


def comentar(cliente, pedido_id, mensagem="Um comentário.", cabecalho=CABECALHO_APP):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/comentarios", json={"mensagem": mensagem}, headers=cabecalho
    )


def marcar_visto(cliente, pedido_id, evento_id, cabecalho=CABECALHO_APP):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/visto",
        json={"ultimo_evento_id": evento_id},
        headers=cabecalho,
    )


def detalhe(cliente, pedido_id):
    return cliente.get(f"/api/pedidos/{pedido_id}").json()


def contar_eventos(fabrica):
    with fabrica() as sessao:
        return sessao.scalar(select(func.count()).select_from(Evento))


def visto_gravado(fabrica, pedido_id):
    with fabrica() as sessao:
        return sessao.get(Pedido, pedido_id).ultimo_evento_visto_id


# ---------------------------------------------------------------- comentar


@pytest.mark.parametrize("quem", ["dono", "juridico"])
@pytest.mark.parametrize("status", ["recebida", "em_analise", "aguardando_solicitante"])
def test_comentar_em_pedido_aberto_nao_muda_o_status(
    cliente_com_banco, criar_usuario, inserir_pedido, quem, status
):
    usuarios = {"dono": criar_usuario("solicitante"), "juridico": criar_usuario("juridico")}
    pedido_id = inserir_pedido(usuarios["dono"], status=status)
    logar(cliente_com_banco, usuarios[quem])

    resposta = comentar(cliente_com_banco, pedido_id, "  Primeira linha.\r\nSegunda.  ")

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    corpo = resposta.json()
    assert corpo["status"] == status
    assert "comentar" in corpo["acoes"]
    ultimo = corpo["eventos"][-1]
    assert ultimo["tipo"] == "comentario"
    assert ultimo["status_novo"] is None
    assert ultimo["mensagem"] == "Primeira linha.\nSegunda."
    assert ultimo["autor_nome"] == usuarios[quem].nome


@pytest.mark.parametrize("tamanho", [1, 4000])
def test_limites_de_tamanho_aceitos(cliente_com_banco, cenario, tamanho):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)

    assert comentar(cliente_com_banco, pedido_id, "a" * tamanho).status_code == 200


@pytest.mark.parametrize(
    "mensagem",
    ["", "  \r\n\t ", "a" * 4001, "com \x00 nulo", "com \ud800 substituto"],
    ids=["vazio", "so-espacos", "longo", "nulo", "substituto"],
)
def test_texto_invalido_da_422(cliente_com_banco, fabrica_teste, cenario, mensagem):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)
    # json= do cliente não codifica o substituto: o corpo vai escapado, como o navegador manda.
    corpo = '{"mensagem": ' + json.dumps(mensagem) + "}"

    resposta = cliente_com_banco.post(
        f"/api/pedidos/{pedido_id}/comentarios",
        content=corpo,
        headers={**CABECALHO_APP, "Content-Type": "application/json"},
    )

    assert resposta.status_code == 422
    assert list(resposta.json()["detail"]["erros"]) == ["mensagem"]
    assert contar_eventos(fabrica_teste) == 1


def test_sem_cabecalho_do_app_da_403(cliente_com_banco, fabrica_teste, cenario):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)

    assert comentar(cliente_com_banco, pedido_id, cabecalho={}).status_code == 403
    assert marcar_visto(cliente_com_banco, pedido_id, 1, cabecalho={}).status_code == 403
    assert contar_eventos(fabrica_teste) == 1
    assert visto_gravado(fabrica_teste, pedido_id) is None


def test_pedido_alheio_da_404_e_administrador_403(
    cliente_com_banco, fabrica_teste, cenario, criar_usuario
):
    _, _, pedido_id = cenario

    logar(cliente_com_banco, criar_usuario("solicitante"))
    assert comentar(cliente_com_banco, pedido_id).status_code == 404

    logar(cliente_com_banco, criar_usuario("administrador"))
    assert comentar(cliente_com_banco, pedido_id).status_code == 403
    assert contar_eventos(fabrica_teste) == 1


@pytest.mark.parametrize("status", ["concluida", "cancelada"])
def test_pedido_encerrado_da_409(
    cliente_com_banco, fabrica_teste, criar_usuario, inserir_pedido, status
):
    dono = criar_usuario("solicitante")
    juridico = criar_usuario("juridico")
    pedido_id = inserir_pedido(dono, status=status)

    for usuario in (dono, juridico):
        logar(cliente_com_banco, usuario)
        assert comentar(cliente_com_banco, pedido_id).status_code == 409
        assert "comentar" not in detalhe(cliente_com_banco, pedido_id)["acoes"]
    assert contar_eventos(fabrica_teste) == 1


def test_limite_de_comentarios_vale_por_pedido_e_para_os_dois_lados(
    cliente_com_banco, fabrica_teste, cenario, inserir_pedido, monkeypatch
):
    dono, juridico, pedido_id = cenario
    outro = inserir_pedido(dono)
    assert servico_acoes.MAXIMO_COMENTARIOS_POR_PEDIDO == 100
    monkeypatch.setattr(servico_acoes, "MAXIMO_COMENTARIOS_POR_PEDIDO", 2)
    logar(cliente_com_banco, dono)
    assert comentar(cliente_com_banco, pedido_id).status_code == 200
    logar(cliente_com_banco, juridico)
    assert comentar(cliente_com_banco, pedido_id).status_code == 200

    for usuario in (juridico, dono):
        logar(cliente_com_banco, usuario)
        resposta = comentar(cliente_com_banco, pedido_id)
        assert resposta.status_code == 409
        assert "limite" in resposta.json()["detail"]
    assert comentar(cliente_com_banco, outro).status_code == 200
    # As outras ações continuam valendo no pedido cheio.
    assert (
        cliente_com_banco.post(
            f"/api/pedidos/{pedido_id}/cancelar",
            json={"mensagem": "Não é mais necessário."},
            headers=CABECALHO_APP,
        ).status_code
        == 200
    )


def test_comentario_nao_zera_os_dias_parado(cliente_com_banco, cenario):
    dono, juridico, pedido_id = cenario
    for usuario in (dono, juridico):
        logar(cliente_com_banco, usuario)
        assert comentar(cliente_com_banco, pedido_id).status_code == 200

    fila = cliente_com_banco.get("/api/fila").json()

    cartao = fila["secoes"][0]["pedidos"][0]
    assert cartao["dias_parado"] == 6
    assert any("ajustar a prioridade e comentar não" in frase for frase in fila["regra"])


# ---------------------------------------------------------------- novidade e visto


def test_o_proprio_evento_nao_e_novidade(cliente_com_banco, cenario):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)

    corpo = comentar(cliente_com_banco, pedido_id).json()

    assert corpo["novidade"] is False
    assert corpo["ultimo_evento_id"] > 0


def test_evento_do_juridico_vira_novidade_ate_ser_visto(
    cliente_com_banco, fabrica_teste, cenario
):
    dono, juridico, pedido_id = cenario
    logar(cliente_com_banco, juridico)
    # Para quem não é o dono, nunca há novidade.
    assert comentar(cliente_com_banco, pedido_id).json()["novidade"] is False
    logar(cliente_com_banco, dono)
    lista = cliente_com_banco.get("/api/meus-pedidos").json()
    assert lista[0]["novidade"] is True
    ultimo = lista[0]["ultimo_evento_id"]
    # Ler não marca.
    assert detalhe(cliente_com_banco, pedido_id)["novidade"] is True
    assert visto_gravado(fabrica_teste, pedido_id) is None

    resposta = marcar_visto(cliente_com_banco, pedido_id, ultimo)

    assert resposta.status_code == 204
    assert resposta.headers["cache-control"] == "no-store"
    assert resposta.content == b""
    assert visto_gravado(fabrica_teste, pedido_id) == ultimo
    assert detalhe(cliente_com_banco, pedido_id)["novidade"] is False
    assert contar_eventos(fabrica_teste) == 2

    logar(cliente_com_banco, juridico)
    comentar(cliente_com_banco, pedido_id)
    logar(cliente_com_banco, dono)
    assert detalhe(cliente_com_banco, pedido_id)["novidade"] is True


def test_visto_nao_anda_para_tras_nem_passa_do_ultimo_do_pedido(
    cliente_com_banco, fabrica_teste, cenario, inserir_pedido
):
    dono, juridico, pedido_id = cenario
    logar(cliente_com_banco, juridico)
    primeiro = comentar(cliente_com_banco, pedido_id).json()["ultimo_evento_id"]
    ultimo = comentar(cliente_com_banco, pedido_id).json()["ultimo_evento_id"]
    # Evento de outro pedido, com id maior: não entra no teto deste.
    outro = inserir_pedido(dono)
    logar(cliente_com_banco, dono)

    marcar_visto(cliente_com_banco, pedido_id, primeiro)
    assert visto_gravado(fabrica_teste, pedido_id) == primeiro
    assert detalhe(cliente_com_banco, pedido_id)["novidade"] is True

    marcar_visto(cliente_com_banco, pedido_id, 2147483647)
    assert visto_gravado(fabrica_teste, pedido_id) == ultimo

    # Aba atrasada.
    marcar_visto(cliente_com_banco, pedido_id, primeiro)
    assert visto_gravado(fabrica_teste, pedido_id) == ultimo
    assert visto_gravado(fabrica_teste, outro) is None


def test_visto_e_um_unico_update_sem_leitura_do_pedido(
    cliente_com_banco, motor_teste, cenario
):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)
    comandos = []

    def registrar(_conexao, _cursor, comando, *_resto):
        comandos.append(comando)

    event.listen(motor_teste, "before_cursor_execute", registrar)
    assert marcar_visto(cliente_com_banco, pedido_id, 1).status_code == 204
    event.remove(motor_teste, "before_cursor_execute", registrar)

    do_pedido = [comando for comando in comandos if "pedidos" in comando]
    assert len(do_pedido) == 1
    assert do_pedido[0].startswith("UPDATE pedidos SET ultimo_evento_visto_id=")


def test_visto_so_do_dono(cliente_com_banco, fabrica_teste, cenario, criar_usuario):
    _, juridico, pedido_id = cenario

    logar(cliente_com_banco, criar_usuario("solicitante"))
    assert marcar_visto(cliente_com_banco, pedido_id, 1).status_code == 404

    logar(cliente_com_banco, juridico)
    assert marcar_visto(cliente_com_banco, pedido_id, 1).status_code == 403
    assert visto_gravado(fabrica_teste, pedido_id) is None


@pytest.mark.parametrize(
    "corpo",
    [{}, {"ultimo_evento_id": 0}, {"ultimo_evento_id": "1"}, {"ultimo_evento_id": 2147483648}],
    ids=["ausente", "zero", "texto", "grande"],
)
def test_visto_com_corpo_invalido_da_422(cliente_com_banco, cenario, corpo):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)

    resposta = cliente_com_banco.post(
        f"/api/pedidos/{pedido_id}/visto", json=corpo, headers=CABECALHO_APP
    )

    assert resposta.status_code == 422


def test_detalhe_tem_os_campos_novos():
    assert {"ultimo_evento_id", "novidade"} <= set(PedidoDetalhe.model_fields)


def test_exemplos_nascem_ja_vistos(cliente_com_banco, sessao_banco):
    garantir_contas_demonstracao(sessao_banco)
    criar_pedidos_exemplo(sessao_banco)
    sessao_banco.expire_all()

    for pedido in sessao_banco.scalars(select(Pedido)):
        assert pedido.ultimo_evento_visto_id == max(evento.id for evento in pedido.eventos)


# ---------------------------------------------------------------- 422 com substituto isolado


@pytest.mark.parametrize(
    "corpo",
    [
        rb'{"mensagem": "ok", "extra": "\ud800"}',
        rb'{"mensagem": ["\ud800"]}',
        rb'{"mensagem": "ok", "\ud800": 1}',
        rb'{"mensagem": {"\udfff": "\ud800"}}',
    ],
    ids=["campo-extra", "tipo-errado", "chave", "aninhado"],
)
@pytest.mark.parametrize("rota", ["comentarios", "cancelar"])
def test_422_que_ecoaria_substituto_isolado(cliente_com_banco, cenario, corpo, rota):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)

    resposta = cliente_com_banco.post(
        f"/api/pedidos/{pedido_id}/{rota}",
        content=corpo,
        headers={**CABECALHO_APP, "Content-Type": "application/json"},
    )

    assert resposta.status_code == 422
    # Mesmo formato de antes: lista de erros do FastAPI.
    assert isinstance(resposta.json()["detail"], list)
    assert {"type", "loc", "msg", "input"} <= set(resposta.json()["detail"][0])


def test_422_comum_continua_igual_ao_do_fastapi(cliente_com_banco, cenario):
    dono, _, pedido_id = cenario
    logar(cliente_com_banco, dono)

    resposta = comentar_corpo(cliente_com_banco, pedido_id, {"mensagem": 5, "extra": "ção"})

    assert resposta.status_code == 422
    assert resposta.json() == {
        "detail": [
            {
                "type": "string_type",
                "loc": ["body", "mensagem"],
                "msg": "Input should be a valid string",
                "input": 5,
            },
            {
                "type": "extra_forbidden",
                "loc": ["body", "extra"],
                "msg": "Extra inputs are not permitted",
                "input": "ção",
            },
        ]
    }


def comentar_corpo(cliente, pedido_id, corpo):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/comentarios", json=corpo, headers=CABECALHO_APP
    )
