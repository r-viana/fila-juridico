from datetime import timedelta

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.dialects import postgresql

from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos import acoes as servico_acoes
from app.servicos.pedidos import buscar_pedido
from conftest import AGORA_FIXO, CABECALHO_APP, HOJE_FIXO, PDF_MINIMO, entrar

TEXTO = "Texto de teste com tamanho suficiente."

# ação -> (rota, corpo válido, situação em que ela é permitida)
ACOES_JURIDICO = {
    "assumir": ("assumir", {"de_outro": False}, "recebida"),
    "pedir_complemento": (
        "status",
        {"status": "aguardando_solicitante", "mensagem": TEXTO},
        "em_analise",
    ),
    "retomar": ("status", {"status": "em_analise", "mensagem": TEXTO}, "aguardando_solicitante"),
    "concluir": ("status", {"status": "concluida", "mensagem": ""}, "em_analise"),
    "cancelar": ("cancelar", {"mensagem": TEXTO}, "em_analise"),
    "prioridade": ("prioridade", {"ajuste": "topo", "motivo": TEXTO}, "em_analise"),
}


@pytest.fixture
def pessoas(criar_usuario, relogio_fixo):
    return {
        "dono": criar_usuario("solicitante"),
        "outro": criar_usuario("solicitante"),
        "juridico": criar_usuario("juridico"),
        "colega": criar_usuario("juridico"),
        "administrador": criar_usuario("administrador"),
    }


@pytest.fixture
def novo_pedido(pessoas, inserir_pedido):
    """Pedido do dono na situação pedida, com a juridico como responsável se já houve análise."""

    def novo(status, **opcoes):
        responsavel = None if status == "recebida" else pessoas["juridico"]
        opcoes.setdefault("responsavel", responsavel)
        return inserir_pedido(pessoas["dono"], status=status, **opcoes)

    return novo


def logar(cliente, usuario):
    cliente.cookies.clear()
    assert entrar(cliente, usuario.email).status_code == 200


def postar(cliente, pedido_id, rota, corpo, cabecalho=True):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/{rota}",
        json=corpo,
        headers=CABECALHO_APP if cabecalho else {},
    )


def fotografar(fabrica, pedido_id):
    with fabrica() as sessao:
        pedido = sessao.get(Pedido, pedido_id)
        return (
            pedido.status,
            pedido.responsavel_id,
            pedido.ajuste_prioridade,
            pedido.data_limite,
            sessao.scalar(select(func.count()).select_from(Evento)),
            sessao.scalar(select(func.count()).select_from(Anexo)),
        )


def eventos_novos(fabrica, pedido_id):
    with fabrica() as sessao:
        consulta = (
            select(Evento).where(Evento.pedido_id == pedido_id).order_by(Evento.id).offset(1)
        )
        return [
            (e.tipo, e.status_novo, e.mensagem, e.ajuste_novo, e.autor_id)
            for e in sessao.scalars(consulta)
        ]


# ------------------------------------------------------------------ linhas do D7


@pytest.mark.parametrize(
    ("acao", "status_final", "eventos"),
    [
        (
            "assumir",
            "em_analise",
            [
                ("responsavel_alterado", None, None, None),
                ("status_alterado", "em_analise", None, None),
            ],
        ),
        (
            "pedir_complemento",
            "aguardando_solicitante",
            [("complemento_solicitado", "aguardando_solicitante", TEXTO, None)],
        ),
        ("retomar", "em_analise", [("status_alterado", "em_analise", TEXTO, None)]),
        ("concluir", "concluida", [("status_alterado", "concluida", None, None)]),
        ("cancelar", "cancelada", [("status_alterado", "cancelada", TEXTO, None)]),
        ("prioridade", "em_analise", [("prioridade_ajustada", None, TEXTO, "topo")]),
    ],
)
def test_caminho_feliz_do_juridico(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, acao, status_final, eventos
):
    rota, corpo, status = ACOES_JURIDICO[acao]
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, rota, corpo)

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["status"] == status_final
    assert resposta.json()["responsavel_nome"] == pessoas["juridico"].nome
    assert resposta.json()["data_limite"] == (HOJE_FIXO + timedelta(days=10)).isoformat()
    assert eventos_novos(fabrica_teste, pedido_id) == [
        (*evento, pessoas["juridico"].id) for evento in eventos
    ]


@pytest.mark.parametrize(
    "status", ["recebida", "em_analise", "aguardando_solicitante", "concluida", "cancelada"]
)
@pytest.mark.parametrize("acao", list(ACOES_JURIDICO))
def test_transicoes_do_juridico(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, acao, status
):
    permitidas = {
        "assumir": {"recebida"},
        "pedir_complemento": {"em_analise"},
        "retomar": {"aguardando_solicitante"},
        "concluir": {"em_analise"},
        "cancelar": {"recebida", "em_analise", "aguardando_solicitante"},
        "prioridade": {"recebida", "em_analise", "aguardando_solicitante"},
    }
    rota, corpo, _ = ACOES_JURIDICO[acao]
    pedido_id = novo_pedido(status)
    antes = fotografar(fabrica_teste, pedido_id)
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, rota, corpo)

    if status in permitidas[acao]:
        assert resposta.status_code == 200, resposta.text
    else:
        assert resposta.status_code == 409
        assert resposta.json() == {
            "detail": "Este pedido mudou de situação. Atualize a tela."
        }
        assert fotografar(fabrica_teste, pedido_id) == antes


@pytest.mark.parametrize("status", ["em_analise", "aguardando_solicitante"])
def test_assumir_de_outro_so_troca_o_responsavel(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, status
):
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas["colega"])

    resposta = postar(cliente_com_banco, pedido_id, "assumir", {"de_outro": True})

    assert resposta.status_code == 200
    assert resposta.json()["status"] == status
    assert resposta.json()["responsavel_nome"] == pessoas["colega"].nome
    assert eventos_novos(fabrica_teste, pedido_id) == [
        ("responsavel_alterado", None, None, None, pessoas["colega"].id)
    ]


def test_assumir_sem_intencao_nao_toma_o_pedido_de_outro(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido
):
    pedido_id = novo_pedido("recebida")
    logar(cliente_com_banco, pessoas["juridico"])
    assert postar(cliente_com_banco, pedido_id, "assumir", {"de_outro": False}).status_code == 200
    antes = fotografar(fabrica_teste, pedido_id)

    logar(cliente_com_banco, pessoas["colega"])
    resposta = postar(cliente_com_banco, pedido_id, "assumir", {"de_outro": False})

    assert resposta.status_code == 409
    assert fotografar(fabrica_teste, pedido_id) == antes
    assert antes[1] == pessoas["juridico"].id


@pytest.mark.parametrize("status", ["recebida", "concluida", "cancelada"])
def test_assumir_de_outro_fora_de_hora(cliente_com_banco, pessoas, novo_pedido, status):
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas["colega"])

    assert postar(cliente_com_banco, pedido_id, "assumir", {"de_outro": True}).status_code == 409


def test_nao_se_assume_de_si_mesmo(cliente_com_banco, pessoas, novo_pedido):
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])

    assert postar(cliente_com_banco, pedido_id, "assumir", {"de_outro": True}).status_code == 409


@pytest.mark.parametrize(
    "corpo", [{}, {"de_outro": "false"}, {"de_outro": False, "responsavel_id": 1}]
)
def test_assumir_com_corpo_invalido(cliente_com_banco, pessoas, novo_pedido, corpo):
    pedido_id = novo_pedido("recebida")
    logar(cliente_com_banco, pessoas["juridico"])

    assert postar(cliente_com_banco, pedido_id, "assumir", corpo).status_code == 422


@pytest.mark.parametrize("status", ["recebida", "cancelada", "outra"])
def test_rota_de_status_so_aceita_tres_destinos(cliente_com_banco, pessoas, novo_pedido, status):
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, "status", {"status": status})

    assert resposta.status_code == 422


# ------------------------------------------------------------------ textos (A3)


def corpo_com_texto(acao, texto):
    rota, corpo, status = ACOES_JURIDICO[acao]
    chave = "motivo" if "motivo" in corpo else "mensagem"
    return rota, {**corpo, chave: texto}, status


@pytest.mark.parametrize("acao", ["pedir_complemento", "retomar", "cancelar", "prioridade"])
@pytest.mark.parametrize(
    "texto",
    ["", "   \r\n   \t    ", "texto com \x00 caractere nulo", "123456789", "1234\r\n5678"],
    ids=["vazio", "so-espacos", "nulo", "curto", "curto-com-crlf"],
)
def test_texto_obrigatorio_invalido(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, acao, texto
):
    rota, corpo, status = corpo_com_texto(acao, texto)
    pedido_id = novo_pedido(status)
    antes = fotografar(fabrica_teste, pedido_id)
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, rota, corpo)

    assert resposta.status_code == 422
    detalhe = resposta.json()["detail"]
    assert detalhe["mensagem"] == "Confira os campos destacados."
    assert list(detalhe["erros"]) == ["mensagem"]
    assert fotografar(fabrica_teste, pedido_id) == antes


@pytest.mark.parametrize(
    ("acao", "maximo"),
    [
        ("pedir_complemento", 4000),
        ("retomar", 4000),
        ("concluir", 4000),
        ("cancelar", 4000),
        ("prioridade", 1000),
    ],
)
@pytest.mark.parametrize("excesso", [0, 1])
def test_limite_maximo_medido_depois_de_normalizar(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, acao, maximo, excesso
):
    # Com \r\n o texto enviado passa do limite; normalizado, fica com maximo + excesso.
    normalizado = "ab\n" + "c" * (maximo - 3 + excesso)
    enviado = "  " + normalizado.replace("\n", "\r\n") + "  "
    rota, corpo, status = corpo_com_texto(acao, enviado)
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, rota, corpo)

    if excesso:
        assert resposta.status_code == 422
    else:
        assert resposta.status_code == 200, resposta.text
        assert eventos_novos(fabrica_teste, pedido_id)[0][2] == normalizado


def test_corpo_de_acao_acima_do_limite(cliente_com_banco, pessoas, novo_pedido):
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, "cancelar", {"mensagem": "a" * 70_000})

    assert resposta.status_code == 413


@pytest.mark.parametrize("rota", ["status", "prioridade", "cancelar"])
def test_campo_desconhecido_e_recusado(cliente_com_banco, pessoas, novo_pedido, rota):
    corpos = {
        "status": {"status": "concluida"},
        "prioridade": {"ajuste": "topo", "motivo": TEXTO},
        "cancelar": {"mensagem": TEXTO},
    }
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = postar(cliente_com_banco, pedido_id, rota, {**corpos[rota], "data_limite": "x"})

    assert resposta.status_code == 422


# ------------------------------------------------------------------ prioridade


def ajustar(cliente, pedido_id, ajuste, motivo=TEXTO):
    return postar(cliente, pedido_id, "prioridade", {"ajuste": ajuste, "motivo": motivo})


def test_ajuste_sem_motivo_repetido_e_removido(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido
):
    pedido_id = novo_pedido("recebida")
    logar(cliente_com_banco, pessoas["juridico"])

    assert postar(cliente_com_banco, pedido_id, "prioridade", {"ajuste": "topo"}).status_code == 422
    assert ajustar(cliente_com_banco, pedido_id, "normal").status_code == 409
    assert ajustar(cliente_com_banco, pedido_id, "fim").status_code == 200
    assert ajustar(cliente_com_banco, pedido_id, "fim").status_code == 409
    trocado = ajustar(cliente_com_banco, pedido_id, "topo")
    assert trocado.json()["ajuste"]["ajuste"] == "topo"
    removido = ajustar(cliente_com_banco, pedido_id, "normal")

    assert removido.status_code == 200
    assert removido.json()["ajuste"] is None
    assert fotografar(fabrica_teste, pedido_id)[2] is None
    assert [e[3] for e in eventos_novos(fabrica_teste, pedido_id)] == ["fim", "topo", "normal"]
    assert [e["ajuste_novo"] for e in removido.json()["eventos"]] == [None, "fim", "topo", "normal"]


def test_ajuste_persiste_ao_aguardar_o_solicitante(cliente_com_banco, pessoas, novo_pedido):
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])
    ajustar(cliente_com_banco, pedido_id, "topo")

    resposta = postar(
        cliente_com_banco,
        pedido_id,
        "status",
        {"status": "aguardando_solicitante", "mensagem": TEXTO},
    )

    assert resposta.json()["ajuste"]["ajuste"] == "topo"


def test_solicitante_ve_o_ajuste_e_a_acao_necessaria(cliente_com_banco, pessoas, novo_pedido):
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])
    ajustar(cliente_com_banco, pedido_id, "fim", "Há contratos mais urgentes hoje.")
    postar(
        cliente_com_banco,
        pedido_id,
        "status",
        {"status": "aguardando_solicitante", "mensagem": "Envie a minuta atualizada."},
    )

    logar(cliente_com_banco, pessoas["dono"])
    pedido = cliente_com_banco.get("/api/meus-pedidos").json()[0]

    assert pedido["ajuste"]["motivo"] == "Há contratos mais urgentes hoje."
    assert pedido["ajuste"]["autor_nome"] == pessoas["juridico"].nome
    assert pedido["acao_necessaria"] == "Envie a minuta atualizada."
    assert pedido["acoes"] == ["responder", "cancelar", "comentar"]


@pytest.mark.parametrize(
    ("rota", "corpo"),
    [
        ("status", {"status": "concluida"}),
        ("cancelar", {"mensagem": TEXTO}),
    ],
)
def test_pedido_encerrado_nao_mostra_ajuste(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, rota, corpo
):
    pedido_id = novo_pedido("em_analise")
    logar(cliente_com_banco, pessoas["juridico"])
    ajustar(cliente_com_banco, pedido_id, "topo")

    resposta = postar(cliente_com_banco, pedido_id, rota, corpo)
    detalhe = cliente_com_banco.get(f"/api/pedidos/{pedido_id}").json()

    assert resposta.json()["ajuste"] is None
    assert detalhe["ajuste"] is None
    assert detalhe["acoes"] == []
    assert "prioridade_ajustada" in [e["tipo"] for e in detalhe["eventos"]]


# ------------------------------------------------------------------ cancelamento


@pytest.mark.parametrize("status", ["recebida", "em_analise", "aguardando_solicitante"])
def test_dono_cancela_o_pedido_aberto(
    cliente_com_banco, fabrica_teste, pessoas, novo_pedido, status
):
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas["dono"])

    resposta = postar(cliente_com_banco, pedido_id, "cancelar", {"mensagem": TEXTO})

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "cancelada"
    assert eventos_novos(fabrica_teste, pedido_id) == [
        ("status_alterado", "cancelada", TEXTO, None, pessoas["dono"].id)
    ]


def test_dono_nao_cancela_pedido_concluido(cliente_com_banco, pessoas, novo_pedido):
    pedido_id = novo_pedido("concluida")
    logar(cliente_com_banco, pessoas["dono"])

    resposta = postar(cliente_com_banco, pedido_id, "cancelar", {"mensagem": TEXTO})

    assert resposta.status_code == 409


# ------------------------------------------------------------------ permissões (A6)

# (método, rota, corpo, situação em que a ação seria permitida, quem tenta, código)
PROIBIDOS = [
    ("GET", "fila", None, "recebida", "dono", 403),
    ("GET", "fila", None, "recebida", "administrador", 403),
    ("GET", "", None, "recebida", "administrador", 403),
    ("GET", "", None, "recebida", "outro", 404),
    ("POST", "assumir", {"de_outro": False}, "recebida", "dono", 403),
    ("POST", "assumir", {"de_outro": False}, "recebida", "administrador", 403),
    ("POST", "status", {"status": "concluida"}, "em_analise", "dono", 403),
    ("POST", "status", {"status": "concluida"}, "em_analise", "administrador", 403),
    ("POST", "prioridade", {"ajuste": "topo", "motivo": TEXTO}, "recebida", "dono", 403),
    (
        "POST",
        "prioridade",
        {"ajuste": "topo", "motivo": TEXTO},
        "recebida",
        "administrador",
        403,
    ),
    ("POST", "cancelar", {"mensagem": TEXTO}, "em_analise", "administrador", 403),
    ("POST", "cancelar", {"mensagem": TEXTO}, "em_analise", "outro", 404),
    ("POST", "complemento", None, "aguardando_solicitante", "juridico", 403),
    ("POST", "complemento", None, "aguardando_solicitante", "administrador", 403),
    ("POST", "complemento", None, "aguardando_solicitante", "outro", 404),
]

# (método, rota, corpo, situação, quem tem o perfil certo)
PERMITIDOS = [
    ("GET", "fila", None, "recebida", "juridico"),
    ("GET", "", None, "recebida", "dono"),
    ("GET", "", None, "recebida", "juridico"),
    ("POST", "assumir", {"de_outro": False}, "recebida", "juridico"),
    ("POST", "status", {"status": "concluida"}, "em_analise", "juridico"),
    ("POST", "prioridade", {"ajuste": "topo", "motivo": TEXTO}, "recebida", "juridico"),
    ("POST", "cancelar", {"mensagem": TEXTO}, "em_analise", "juridico"),
    ("POST", "cancelar", {"mensagem": TEXTO}, "em_analise", "dono"),
    ("POST", "complemento", None, "aguardando_solicitante", "dono"),
]


def chamar(cliente, metodo, rota, corpo, pedido_id, cabecalho=True):
    if rota == "fila":
        return cliente.get("/api/fila")
    if metodo == "GET":
        return cliente.get(f"/api/pedidos/{pedido_id}")
    if rota == "complemento":
        return cliente.post(
            f"/api/pedidos/{pedido_id}/complemento",
            files={
                "resposta": (None, TEXTO),
                "arquivo": ("resposta.pdf", PDF_MINIMO, "application/pdf"),
            },
            headers=CABECALHO_APP if cabecalho else {},
        )
    return postar(cliente, pedido_id, rota, corpo, cabecalho)


@pytest.mark.parametrize(("metodo", "rota", "corpo", "status", "quem", "codigo"), PROIBIDOS)
def test_quem_nao_pode_nao_altera_nada(
    cliente_com_banco,
    fabrica_teste,
    pessoas,
    novo_pedido,
    armazenamento_falso,
    metodo,
    rota,
    corpo,
    status,
    quem,
    codigo,
):
    pedido_id = novo_pedido(status)
    antes = fotografar(fabrica_teste, pedido_id)
    logar(cliente_com_banco, pessoas[quem])

    resposta = chamar(cliente_com_banco, metodo, rota, corpo, pedido_id)

    assert resposta.status_code == codigo
    if codigo == 404:
        assert resposta.json() == {"detail": "Pedido não encontrado."}
    assert fotografar(fabrica_teste, pedido_id) == antes
    assert armazenamento_falso.enviados == []


@pytest.mark.parametrize(("metodo", "rota", "corpo", "status", "quem"), PERMITIDOS)
def test_controle_positivo_da_matriz(
    cliente_com_banco,
    pessoas,
    novo_pedido,
    armazenamento_falso,
    metodo,
    rota,
    corpo,
    status,
    quem,
):
    # Os mesmos corpos e situações funcionam para quem pode: a matriz acima não passa vazia.
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas[quem])

    assert chamar(cliente_com_banco, metodo, rota, corpo, pedido_id).status_code == 200


@pytest.mark.parametrize(
    ("metodo", "rota", "corpo", "status", "quem"),
    [linha for linha in PERMITIDOS if linha[0] == "POST"],
)
def test_sem_cabecalho_com_o_perfil_certo(
    cliente_com_banco,
    fabrica_teste,
    pessoas,
    novo_pedido,
    armazenamento_falso,
    metodo,
    rota,
    corpo,
    status,
    quem,
):
    pedido_id = novo_pedido(status)
    antes = fotografar(fabrica_teste, pedido_id)
    logar(cliente_com_banco, pessoas[quem])

    resposta = chamar(cliente_com_banco, metodo, rota, corpo, pedido_id, cabecalho=False)

    assert resposta.status_code == 403
    assert resposta.json()["detail"] == "Requisição recusada."
    assert fotografar(fabrica_teste, pedido_id) == antes
    assert armazenamento_falso.enviados == []


# ------------------------------------------------------------------ detalhe


@pytest.mark.parametrize(
    ("quem", "acoes"),
    [
        ("dono", ["cancelar", "comentar"]),
        ("juridico", ["assumir", "cancelar", "ajustar_prioridade", "comentar"]),
    ],
)
def test_detalhe_do_pedido(cliente_com_banco, pessoas, novo_pedido, quem, acoes):
    pedido_id = novo_pedido("recebida")
    logar(cliente_com_banco, pessoas[quem])

    resposta = cliente_com_banco.get(f"/api/pedidos/{pedido_id}")

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    assert resposta.json()["solicitante_nome"] == pessoas["dono"].nome
    assert resposta.json()["solicitante_area"] == "comercial"
    assert resposta.json()["acoes"] == acoes


def test_detalhe_inexistente(cliente_com_banco, pessoas):
    logar(cliente_com_banco, pessoas["juridico"])

    resposta = cliente_com_banco.get("/api/pedidos/999")

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Pedido não encontrado."}


@pytest.mark.parametrize("identificador", ["0", "-1", "2147483648"])
@pytest.mark.parametrize("caminho", ["/api/pedidos/{}", "/api/anexos/{}"])
def test_identificador_fora_do_intervalo(
    cliente_com_banco, pessoas, armazenamento_falso, caminho, identificador
):
    logar(cliente_com_banco, pessoas["juridico"])

    assert cliente_com_banco.get(caminho.format(identificador)).status_code == 422


# ------------------------------------------------------------------ serviço e trava


@pytest.mark.parametrize("perfil", ["solicitante", "administrador", "juridico-inativo"])
def test_servico_de_assumir_recusa_quem_nao_e_juridico_ativo(
    criar_usuario, sessao_banco, inserir_pedido, perfil
):
    dono = criar_usuario("solicitante")
    if perfil == "juridico-inativo":
        usuario = criar_usuario("juridico", ativo=False)
    else:
        usuario = criar_usuario(perfil)
    pedido_id = inserir_pedido(dono)

    with pytest.raises(servico_acoes.PermissaoNegada):
        servico_acoes.assumir_pedido(
            sessao_banco, sessao_banco.get(Usuario, usuario.id), pedido_id, False
        )

    assert sessao_banco.get(Pedido, pedido_id).responsavel_id is None


def test_consulta_com_trava_usa_for_update_no_postgresql(
    sessao_banco, criar_usuario, inserir_pedido
):
    pedido_id = inserir_pedido(criar_usuario("solicitante"))
    consultas = []
    event.listen(
        sessao_banco, "do_orm_execute", lambda estado: consultas.append(estado.statement)
    )

    buscar_pedido(sessao_banco, pedido_id, com_trava=True)

    sql = str(consultas[0].compile(dialect=postgresql.dialect()))
    assert "FROM pedidos" in sql
    assert "FOR UPDATE" in sql


@pytest.fixture
def registro_da_ordem(fabrica_teste, motor_teste, monkeypatch, armazenamento_falso):
    """Anota, em ordem: upload, trava no pedido, leitura do relógio e escritas."""
    registro: list[str] = []

    def ao_consultar(estado):
        if not estado.is_select or estado.statement.column_descriptions[0]["entity"] is not Pedido:
            return
        sql = str(estado.statement.compile(dialect=postgresql.dialect()))
        if "FOR UPDATE" in sql and estado.execution_options.get("populate_existing"):
            registro.append("trava")

    def ao_executar(conexao, cursor, sql, *args):
        if sql.lstrip().upper().startswith(("INSERT", "UPDATE")):
            registro.append("escrita")

    def relogio():
        registro.append("relogio")
        return AGORA_FIXO

    enviar_original = armazenamento_falso.enviar

    def enviar(*args):
        registro.append("upload")
        enviar_original(*args)

    def iniciar():
        event.listen(fabrica_teste, "do_orm_execute", ao_consultar)
        event.listen(motor_teste, "before_cursor_execute", ao_executar)
        monkeypatch.setattr("app.servicos.datas.agora_utc", relogio)
        monkeypatch.setattr(armazenamento_falso, "enviar", enviar)
        return registro

    return iniciar


@pytest.mark.parametrize(
    ("rota", "corpo", "status", "quem"),
    [
        ("assumir", {"de_outro": False}, "recebida", "juridico"),
        ("status", {"status": "concluida"}, "em_analise", "juridico"),
        ("cancelar", {"mensagem": TEXTO}, "em_analise", "dono"),
        ("prioridade", {"ajuste": "topo", "motivo": TEXTO}, "recebida", "juridico"),
        ("complemento", "sem-arquivo", "aguardando_solicitante", "dono"),
        ("complemento", "com-arquivo", "aguardando_solicitante", "dono"),
    ],
)
def test_toda_acao_trava_antes_de_escrever(
    cliente_com_banco, pessoas, novo_pedido, registro_da_ordem, rota, corpo, status, quem
):
    pedido_id = novo_pedido(status)
    logar(cliente_com_banco, pessoas[quem])
    registro = registro_da_ordem()

    if rota == "complemento":
        partes = {"resposta": (None, TEXTO)}
        if corpo == "com-arquivo":
            partes["arquivo"] = ("resposta.pdf", PDF_MINIMO, "application/pdf")
        resposta = cliente_com_banco.post(
            f"/api/pedidos/{pedido_id}/complemento", files=partes, headers=CABECALHO_APP
        )
    else:
        resposta = postar(cliente_com_banco, pedido_id, rota, corpo)

    assert resposta.status_code == 200, resposta.text
    assert "trava" in registro and "escrita" in registro
    trava = registro.index("trava")
    assert trava < registro.index("escrita")
    # O relógio só é lido depois da trava (A1).
    assert trava < registro.index("relogio") < registro.index("escrita")
    if corpo == "com-arquivo":
        # A trava não fica presa durante o upload.
        assert registro.index("upload") < trava
