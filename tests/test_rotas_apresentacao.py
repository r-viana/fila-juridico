"""Demonstração ao vivo: a única entrada sem senha. Tudo aqui precisa ser fechado por padrão."""

import json
import re
from datetime import timedelta

import pytest
from fastapi import Response
from itsdangerous.timed import TimestampSigner
from sqlalchemy import event, func, select, update
from sqlalchemy.dialects import postgresql

from app.configuracoes import DIRETORIO_STATIC
from app.modelos import Anexo, Apresentacao, Evento, Pedido, Usuario
from app.servicos import apresentacao as servico
from app.servicos import restaurar_demonstracao as servico_restaurar
from app.servicos.apresentacao import EMAIL_CONTA_APRESENTACAO, MENSAGEM_APRESENTACAO_ENCERRADA
from app.sessao_login import gravar_sessao_login
from conftest import (
    AGORA_FIXO,
    ARQUIVO_PDF_PADRAO,
    CABECALHO_APP,
    SENHA_TESTE,
    entrar,
    enviar_pedido,
    montar_pedido_valido,
)
from test_rotas_protegidas import listar_rotas_api

pytestmark = pytest.mark.usefixtures("armazenamento_falso")


@pytest.fixture
def relogio(monkeypatch):
    """Relógio que o teste adianta: a rodada é delimitada pelo horário."""
    agora = [AGORA_FIXO]
    monkeypatch.setattr("app.servicos.datas.agora_utc", lambda: agora[0])

    def avancar(**intervalo):
        agora[0] += timedelta(**intervalo)

    return avancar


@pytest.fixture
def administrador(criar_usuario):
    return criar_usuario("administrador", protegido=True)


def logar(cliente, usuario):
    cliente.cookies.clear()
    assert entrar(cliente, usuario.email).status_code == 200


def ligar(cliente, administrador, **corpo):
    logar(cliente, administrador)
    resposta = cliente.post("/api/apresentacao/ligar", json=corpo, headers=CABECALHO_APP)
    cliente.cookies.clear()
    return resposta


def desligar(cliente, administrador):
    logar(cliente, administrador)
    resposta = cliente.post("/api/apresentacao/desligar", headers=CABECALHO_APP)
    cliente.cookies.clear()
    return resposta


def ler_linha(fabrica):
    with fabrica() as sessao:
        linha = sessao.get(Apresentacao, 1)
        sessao.expunge(linha)
        return linha


def buscar_conta(fabrica):
    with fabrica() as sessao:
        return sessao.scalar(select(Usuario).where(Usuario.email == EMAIL_CONTA_APRESENTACAO))


def tentar_entrar(cliente, codigo, *, substituir=False, cabecalho=CABECALHO_APP):
    return cliente.post(
        "/api/apresentacao/entrar",
        json={"codigo": codigo, "substituir_sessao": substituir},
        headers=cabecalho,
    )


def entrar_pelo_qr(cliente, fabrica):
    cliente.cookies.clear()
    resposta = tentar_entrar(cliente, ler_linha(fabrica).codigo)
    assert resposta.status_code == 204, resposta.text
    return resposta


@pytest.fixture
def na_apresentacao(cliente_com_banco, fabrica_teste, administrador, relogio):
    """Apresentação ligada e o cliente já dentro, pela conta compartilhada."""
    assert ligar(cliente_com_banco, administrador).status_code == 200
    entrar_pelo_qr(cliente_com_banco, fabrica_teste)
    return cliente_com_banco


def corpo_pedido(tipo="parecer", **substituicoes):
    valores = {"nome_informado": "Ana Banca", "empresa_informada": "Empresa Inventada"}
    valores.update(substituicoes)
    return montar_pedido_valido(tipo, **valores)


def abrir(cliente, tipo="parecer", arquivo=None, **substituicoes):
    return enviar_pedido(cliente, corpo_pedido(tipo, **substituicoes), arquivo=arquivo)


def comentar(cliente, pedido_id, mensagem="Um comentário."):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/comentarios",
        json={"mensagem": mensagem},
        headers=CABECALHO_APP,
    )


def responder(cliente, pedido_id, arquivo=None):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/complemento",
        data={"resposta": "Segue a informação pedida."},
        files={"arquivo": arquivo} if arquivo else None,
        headers=CABECALHO_APP,
    )


def marcar_visto(cliente, pedido_id, evento_id=1):
    return cliente.post(
        f"/api/pedidos/{pedido_id}/visto",
        json={"ultimo_evento_id": evento_id},
        headers=CABECALHO_APP,
    )


def mudar_status_no_banco(fabrica, pedido_id, status):
    with fabrica() as sessao:
        sessao.get(Pedido, pedido_id).status = status
        sessao.commit()


# ---------------------------------------------------------------- ligar e desligar


def test_ligar_cria_a_conta_e_comeca_a_rodada(
    cliente_com_banco, fabrica_teste, administrador, relogio
):
    resposta = ligar(cliente_com_banco, administrador)

    assert resposta.status_code == 200
    assert resposta.json() == {"ligada": True, "limite_pedidos": 30}
    assert resposta.headers["cache-control"] == "no-store"
    linha = ler_linha(fabrica_teste)
    assert (linha.ligada, linha.geracao) == (True, 1)
    # 24 bytes (192 bits) em base64 de URL.
    assert re.fullmatch(r"[A-Za-z0-9_-]{32}", linha.codigo)
    conta = buscar_conta(fabrica_teste)
    assert (conta.nome, conta.perfil) == ("Apresentação - Teste", "solicitante")
    assert (conta.ativo, conta.protegido) == (True, True)


def test_ligar_de_novo_nao_troca_o_codigo(
    cliente_com_banco, fabrica_teste, administrador, relogio
):
    ligar(cliente_com_banco, administrador, limite_pedidos=5)
    antes = ler_linha(fabrica_teste)
    relogio(minutes=5)

    resposta = ligar(cliente_com_banco, administrador, limite_pedidos=50)

    assert resposta.json() == {"ligada": True, "limite_pedidos": 5}
    depois = ler_linha(fabrica_teste)
    assert (depois.codigo, depois.geracao, depois.ligada_em) == (
        antes.codigo,
        antes.geracao,
        antes.ligada_em,
    )


def test_desligar_e_ligar_troca_codigo_e_geracao_e_reaproveita_a_conta(
    cliente_com_banco, fabrica_teste, administrador, relogio
):
    ligar(cliente_com_banco, administrador)
    primeiro = ler_linha(fabrica_teste).codigo
    conta_id = buscar_conta(fabrica_teste).id

    assert desligar(cliente_com_banco, administrador).json()["ligada"] is False
    assert ler_linha(fabrica_teste).codigo is None
    assert buscar_conta(fabrica_teste).ativo is False

    ligar(cliente_com_banco, administrador)
    linha = ler_linha(fabrica_teste)
    assert linha.codigo != primeiro
    assert linha.geracao == 2
    conta = buscar_conta(fabrica_teste)
    assert (conta.id, conta.ativo, conta.desativado_em) == (conta_id, True, None)


@pytest.mark.parametrize("limite", [0, 201, "30", 1.5, None])
def test_limite_invalido_da_422(cliente_com_banco, administrador, limite):
    assert ligar(cliente_com_banco, administrador, limite_pedidos=limite).status_code == 422


@pytest.mark.parametrize("perfil", ["administrador", "juridico", "solicitante"])
@pytest.mark.parametrize(
    ("metodo", "caminho"),
    [
        ("GET", "/api/apresentacao"),
        ("GET", "/api/apresentacao/qr.svg"),
        ("POST", "/api/apresentacao/ligar"),
        ("POST", "/api/apresentacao/desligar"),
    ],
)
def test_so_o_administrador_inicial_gerencia(
    cliente_com_banco, criar_usuario, fabrica_teste, perfil, metodo, caminho
):
    # Administrador comum (e não protegido) fica de fora, como no restaurar.
    logar(cliente_com_banco, criar_usuario(perfil))

    resposta = cliente_com_banco.request(metodo, caminho, json={}, headers=CABECALHO_APP)

    assert resposta.status_code == 403
    assert ler_linha(fabrica_teste).ligada is False


def test_marina_nao_liga(cliente_com_banco, criar_usuario, fabrica_teste):
    marina = criar_usuario("administrador", email="marina.costa@example.com", protegido=True)

    assert ligar(cliente_com_banco, marina).status_code == 403
    assert buscar_conta(fabrica_teste) is None


@pytest.mark.parametrize("caminho", ["/api/apresentacao/ligar", "/api/apresentacao/desligar"])
def test_ligar_e_desligar_exigem_o_cabecalho(cliente_com_banco, administrador, caminho):
    logar(cliente_com_banco, administrador)

    assert cliente_com_banco.post(caminho, json={}).status_code == 403


def test_email_reservado_nao_vira_usuario(cliente_com_banco, administrador):
    logar(cliente_com_banco, administrador)

    resposta = cliente_com_banco.post(
        "/api/usuarios",
        json={
            "nome": "Intruso",
            "email": f"  {EMAIL_CONTA_APRESENTACAO.upper()} ",
            "perfil": "juridico",
        },
    )

    assert resposta.status_code == 409
    assert "reservado" in resposta.json()["detail"]


def test_conta_comum_com_o_email_impede_ligar(
    cliente_com_banco, criar_usuario, fabrica_teste, administrador
):
    criar_usuario("solicitante", email=EMAIL_CONTA_APRESENTACAO)

    resposta = ligar(cliente_com_banco, administrador)

    assert resposta.status_code == 409
    assert ler_linha(fabrica_teste).ligada is False
    assert buscar_conta(fabrica_teste).protegido is False


# ---------------------------------------------------------------- entrar


def test_entrada_grava_cookie_curto_com_a_geracao(
    cliente_com_banco, fabrica_teste, administrador, relogio
):
    ligar(cliente_com_banco, administrador)

    resposta = entrar_pelo_qr(cliente_com_banco, fabrica_teste)

    partes = [parte.strip().lower() for parte in resposta.headers["set-cookie"].split(";")]
    assert "max-age=10800" in partes
    assert {"httponly", "secure", "samesite=lax", "path=/"} <= set(partes)
    assert resposta.headers["cache-control"] == "no-store"
    sessao_atual = cliente_com_banco.get("/api/sessao").json()
    assert sessao_atual["apresentacao"] is True
    assert sessao_atual["usuario"]["email"] == EMAIL_CONTA_APRESENTACAO


def test_conta_comum_nao_e_marcada_como_apresentacao(cliente_com_banco, criar_usuario):
    usuario = criar_usuario("solicitante")

    assert entrar(cliente_com_banco, usuario.email).json()["apresentacao"] is False


def test_desligada_e_codigo_errado_respondem_igual(
    cliente_com_banco, fabrica_teste, administrador, relogio
):
    nunca_ligada = tentar_entrar(cliente_com_banco, "qualquer-codigo")
    ligar(cliente_com_banco, administrador)
    codigo = ler_linha(fabrica_teste).codigo
    errado = tentar_entrar(cliente_com_banco, codigo[:-1] + ("a" if codigo[-1] != "a" else "b"))
    desligar(cliente_com_banco, administrador)
    desligada = tentar_entrar(cliente_com_banco, codigo)

    respostas = [nunca_ligada, errado, desligada]
    assert [resposta.status_code for resposta in respostas] == [401, 401, 401]
    assert len({resposta.text for resposta in respostas}) == 1
    assert all("set-cookie" not in resposta.headers for resposta in respostas)


@pytest.mark.parametrize(
    "corpo",
    [
        {},
        {"codigo": ""},
        {"codigo": "a" * 65},
        {"codigo": "com espaço"},
        {"codigo": "ção"},
        {"codigo": "abc\x00"},
        {"codigo": "abc\ud800"},
        {"codigo": "abc\n"},
        {"codigo": 123},
        {"codigo": "abc", "substituir_sessao": "sim"},
        {"codigo": "abc", "geracao": 1},
    ],
)
def test_corpo_invalido_na_entrada_da_422(cliente_com_banco, corpo):
    resposta = cliente_com_banco.post(
        "/api/apresentacao/entrar",
        content=json.dumps(corpo),
        headers={**CABECALHO_APP, "Content-Type": "application/json"},
    )

    assert resposta.status_code == 422
    assert "set-cookie" not in resposta.headers


def test_entrada_recusa_corpo_grande(cliente_com_banco):
    assert tentar_entrar(cliente_com_banco, "a" * 5_000).status_code == 413


def test_entrada_exige_o_cabecalho_e_json(
    cliente_com_banco, fabrica_teste, administrador, relogio
):
    ligar(cliente_com_banco, administrador)
    codigo = ler_linha(fabrica_teste).codigo

    sem_cabecalho = tentar_entrar(cliente_com_banco, codigo, cabecalho={})
    # O que um formulário de outro site conseguiria enviar.
    formulario = cliente_com_banco.post("/api/apresentacao/entrar", data={"codigo": codigo})

    assert sem_cabecalho.status_code == 403
    assert formulario.status_code in (403, 422)
    for resposta in (sem_cabecalho, formulario):
        assert "set-cookie" not in resposta.headers


def test_outra_sessao_aberta_exige_confirmacao(
    cliente_com_banco, criar_usuario, fabrica_teste, administrador, relogio
):
    ligar(cliente_com_banco, administrador)
    codigo = ler_linha(fabrica_teste).codigo
    logar(cliente_com_banco, criar_usuario("juridico"))

    sem_confirmar = tentar_entrar(cliente_com_banco, codigo)

    assert sem_confirmar.status_code == 409
    assert "set-cookie" not in sem_confirmar.headers
    assert cliente_com_banco.get("/api/sessao").json()["usuario"]["perfil"] == "juridico"
    # Com o código errado, a resposta não revela que há sessão aberta.
    assert tentar_entrar(cliente_com_banco, "errado").status_code == 401

    assert tentar_entrar(cliente_com_banco, codigo, substituir=True).status_code == 204
    assert cliente_com_banco.get("/api/sessao").json()["apresentacao"] is True


def test_reler_o_qr_dentro_da_apresentacao_nao_pede_confirmacao(
    na_apresentacao, fabrica_teste, administrador
):
    codigo = ler_linha(fabrica_teste).codigo
    assert tentar_entrar(na_apresentacao, codigo).status_code == 204

    cookie_antigo = na_apresentacao.cookies.get("sessao")
    desligar(na_apresentacao, administrador)
    ligar(na_apresentacao, administrador)
    na_apresentacao.cookies.set("sessao", cookie_antigo)

    assert tentar_entrar(na_apresentacao, ler_linha(fabrica_teste).codigo).status_code == 204


def test_nao_ha_login_por_senha_na_conta(
    cliente_com_banco, administrador, fabrica_teste, relogio
):
    ligar(cliente_com_banco, administrador)

    for senha in (SENHA_TESTE, "demo-fila-2026", ler_linha(fabrica_teste).codigo):
        assert entrar(cliente_com_banco, EMAIL_CONTA_APRESENTACAO, senha).status_code == 401
    contas = cliente_com_banco.get("/api/contas-demonstracao").json()
    assert EMAIL_CONTA_APRESENTACAO not in [conta["email"] for conta in contas]


# ---------------------------------------------------------------- sessão fechada por padrão


def assert_encerrada(resposta):
    assert resposta.status_code == 401
    assert resposta.json() == {"detail": MENSAGEM_APRESENTACAO_ENCERRADA}


def test_desligar_corta_a_sessao_e_religar_nao_a_devolve(
    na_apresentacao, fabrica_teste, administrador
):
    cookie = na_apresentacao.cookies.get("sessao")
    assert na_apresentacao.get("/api/meus-pedidos").status_code == 200

    desligar(na_apresentacao, administrador)
    na_apresentacao.cookies.set("sessao", cookie)
    assert_encerrada(na_apresentacao.get("/api/sessao"))
    assert_encerrada(abrir(na_apresentacao))

    na_apresentacao.cookies.clear()
    ligar(na_apresentacao, administrador)
    na_apresentacao.cookies.set("sessao", cookie)
    assert_encerrada(na_apresentacao.get("/api/meus-pedidos"))
    assert_encerrada(abrir(na_apresentacao))


@pytest.mark.parametrize(
    "valores", [{"ligada": False}, {"geracao": 99}], ids=["desligada", "outra_geracao"]
)
def test_o_estado_da_linha_vale_mesmo_com_a_conta_ativa(na_apresentacao, fabrica_teste, valores):
    with fabrica_teste() as sessao:
        sessao.execute(update(Apresentacao).values(**valores))
        sessao.commit()

    assert buscar_conta(fabrica_teste).ativo is True
    assert_encerrada(na_apresentacao.get("/api/sessao"))


def test_cookie_da_conta_sem_geracao_nao_vale(na_apresentacao, fabrica_teste):
    # Um cookie legítimo no formato das outras contas, com o id da conta da apresentação.
    resposta = Response()
    gravar_sessao_login(resposta, buscar_conta(fabrica_teste).id)
    valor = resposta.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    na_apresentacao.cookies.clear()
    na_apresentacao.cookies.set("sessao", valor)

    assert_encerrada(na_apresentacao.get("/api/sessao"))
    assert_encerrada(abrir(na_apresentacao))


@pytest.mark.parametrize(("horas", "vale"), [(2.9, True), (3.1, False)])
def test_idade_maxima_de_tres_horas_pelo_carimbo(
    cliente_com_banco, fabrica_teste, administrador, relogio, monkeypatch, horas, vale
):
    ligar(cliente_com_banco, administrador)
    original = TimestampSigner.get_timestamp
    with monkeypatch.context() as passado:
        passado.setattr(
            TimestampSigner, "get_timestamp", lambda self: original(self) - int(horas * 3600)
        )
        entrar_pelo_qr(cliente_com_banco, fabrica_teste)

    resposta = cliente_com_banco.get("/api/sessao")

    if vale:
        assert resposta.status_code == 200
    else:
        assert_encerrada(resposta)


def test_cookies_das_outras_contas_continuam_com_doze_horas(
    cliente_com_banco, criar_usuario, monkeypatch
):
    usuario = criar_usuario("solicitante")
    original = TimestampSigner.get_timestamp
    with monkeypatch.context() as passado:
        passado.setattr(TimestampSigner, "get_timestamp", lambda self: original(self) - 5 * 3600)
        assert entrar(cliente_com_banco, usuario.email).status_code == 200

    assert cliente_com_banco.get("/api/sessao").status_code == 200


# ---------------------------------------------------------------- o que a conta pode


# Tudo o que a conta alcança. Rota nova em /api precisa ser recusada a ela ou entrar aqui.
ROTAS_DA_CONTA = {
    ("GET", "/api/saude"),
    ("GET", "/api/contas-demonstracao"),
    ("GET", "/api/sessao"),
    ("POST", "/api/sessao"),
    ("DELETE", "/api/sessao"),
    ("POST", "/api/apresentacao/entrar"),
    ("GET", "/api/tipos-demanda"),
    ("GET", "/api/meus-pedidos"),
    ("GET", "/api/pedidos/{pedido_id}"),
    ("POST", "/api/pedidos"),
    ("POST", "/api/pedidos/{pedido_id}/comentarios"),
    ("POST", "/api/pedidos/{pedido_id}/complemento"),
    ("POST", "/api/pedidos/{pedido_id}/visto"),
    # Chega à busca, que não tem o que devolver: os pedidos da conta não têm anexo.
    ("GET", "/api/anexos/{anexo_id}"),
    # Recusada com 403 no serviço (corpo válido): ver o teste do cancelamento.
    ("POST", "/api/pedidos/{pedido_id}/cancelar"),
    # Responde só que a IA está indisponível para ela (test_conta_nao_tem_ia).
    ("GET", "/api/ia/situacao"),
}


def test_conta_nao_tem_ia(na_apresentacao, provedor_ia_falso, criar_usuario):
    assert na_apresentacao.get("/api/ia/situacao").json() == {"disponivel": False}

    resposta = na_apresentacao.post(
        "/api/ia/sugestao-pedido",
        json={"texto": "Contrato de limpeza do escritório."},
        headers=CABECALHO_APP,
    )
    assert resposta.status_code == 403
    assert provedor_ia_falso.chamadas == []

    # Controle: com o mesmo provedor, um solicitante comum tem.
    logar(na_apresentacao, criar_usuario("solicitante"))
    assert na_apresentacao.get("/api/ia/situacao").json() == {"disponivel": True}


def test_guarda_rotas_alcancadas_pela_conta(na_apresentacao):
    for metodo, caminho in sorted(listar_rotas_api() - ROTAS_DA_CONTA):
        concreto = re.sub(r"\{[^}]+\}", "1", caminho)
        # Corpo válido para as rotas do Jurídico: a recusa precisa ser por permissão.
        corpo = {"de_outro": False} if caminho.endswith("assumir") else {}

        resposta = na_apresentacao.request(metodo, concreto, json=corpo, headers=CABECALHO_APP)

        assert resposta.status_code == 403, (metodo, caminho, resposta.status_code)


def test_tipos_sem_anexo(na_apresentacao, criar_usuario):
    tipos = na_apresentacao.get("/api/tipos-demanda").json()["tipos"]

    assert [tipo["codigo"] for tipo in tipos] == ["contrato_cliente", "parecer", "societario"]
    assert all(campo["tipo"] != "arquivo" for tipo in tipos for campo in tipo["campos"])

    logar(na_apresentacao, criar_usuario("solicitante"))
    normais = na_apresentacao.get("/api/tipos-demanda").json()["tipos"]
    assert len(normais) == 4
    assert any(campo["tipo"] == "arquivo" for tipo in normais for campo in tipo["campos"])


@pytest.mark.parametrize("tipo", ["contrato_cliente", "parecer", "societario"])
def test_abre_pedido_com_nome_e_empresa(na_apresentacao, fabrica_teste, criar_usuario, tipo):
    resposta = abrir(
        na_apresentacao, tipo, nome_informado="  Ana Banca ", empresa_informada=" Acme  "
    )

    assert resposta.status_code == 201, resposta.text
    pedido = resposta.json()
    assert (pedido["solicitante_nome"], pedido["solicitante_empresa"]) == ("Ana Banca", "Acme")
    assert pedido["solicitante_area"] is None
    assert pedido["eventos"][0]["autor_nome"] == "Ana Banca"
    assert pedido["acoes"] == ["comentar"]

    juridico = criar_usuario("juridico")
    logar(na_apresentacao, juridico)
    cartao = na_apresentacao.get("/api/fila").json()["secoes"][0]["pedidos"][0]
    assert (cartao["solicitante_nome"], cartao["solicitante_empresa"]) == ("Ana Banca", "Acme")
    assert cartao["solicitante_area"] is None
    comentado = comentar(na_apresentacao, pedido["id"]).json()
    # Só os eventos da conta compartilhada recebem o nome informado.
    assert [evento["autor_nome"] for evento in comentado["eventos"]] == ["Ana Banca", juridico.nome]


@pytest.mark.parametrize("campo", ["nome_informado", "empresa_informada"])
@pytest.mark.parametrize(
    "valor",
    [None, "", "  a  ", "a" * 61, "com \x00 nulo"],
    ids=["ausente", "vazio", "curto", "longo", "nulo"],
)
def test_nome_e_empresa_obrigatorios(na_apresentacao, fabrica_teste, campo, valor):
    resposta = abrir(na_apresentacao, **{campo: valor})

    assert resposta.status_code == 422
    assert list(resposta.json()["detail"]["erros"]) == [campo]
    with fabrica_teste() as sessao:
        assert sessao.scalar(select(func.count()).select_from(Pedido)) == 0


@pytest.mark.parametrize("tamanho", [2, 60])
def test_nome_e_empresa_nos_limites(na_apresentacao, tamanho):
    resposta = abrir(
        na_apresentacao, nome_informado="a" * tamanho, empresa_informada="b" * tamanho
    )

    assert resposta.status_code == 201


def test_substituto_isolado_no_nome_nao_derruba(na_apresentacao):
    assert abrir(na_apresentacao, nome_informado="Ana \ud800").status_code == 422


@pytest.mark.parametrize("campo", ["nome_informado", "empresa_informada"])
def test_nome_e_empresa_recusados_nas_outras_contas(cliente_com_banco, criar_usuario, campo):
    logar(cliente_com_banco, criar_usuario("solicitante"))

    resposta = enviar_pedido(
        cliente_com_banco, montar_pedido_valido("parecer", **{campo: "Alguém"}), arquivo=None
    )

    assert resposta.status_code == 422
    assert list(resposta.json()["detail"]["erros"]) == [campo]


def test_tipo_com_anexo_obrigatorio_recusado(na_apresentacao, armazenamento_falso):
    for arquivo in (None, ARQUIVO_PDF_PADRAO):
        resposta = abrir(na_apresentacao, "contrato_fornecedor", arquivo=arquivo)

        assert resposta.status_code == 422
        assert list(resposta.json()["detail"]["erros"]) == ["tipo"]
    assert armazenamento_falso.enviados == []


def test_anexo_recusado_antes_do_armazenamento(
    na_apresentacao, fabrica_teste, armazenamento_falso
):
    com_anexo = abrir(na_apresentacao, arquivo=ARQUIVO_PDF_PADRAO)
    assert com_anexo.status_code == 422
    assert "arquivo" in com_anexo.json()["detail"]["erros"]

    pedido_id = abrir(na_apresentacao).json()["id"]
    mudar_status_no_banco(fabrica_teste, pedido_id, "aguardando_solicitante")
    na_resposta = responder(na_apresentacao, pedido_id, ARQUIVO_PDF_PADRAO)

    assert na_resposta.status_code == 422
    assert list(na_resposta.json()["detail"]["erros"]) == ["arquivo"]
    assert armazenamento_falso.enviados == []


def test_responde_em_texto(na_apresentacao, fabrica_teste):
    pedido_id = abrir(na_apresentacao).json()["id"]
    mudar_status_no_banco(fabrica_teste, pedido_id, "aguardando_solicitante")
    assert na_apresentacao.get(f"/api/pedidos/{pedido_id}").json()["acoes"] == [
        "responder",
        "comentar",
    ]

    resposta = responder(na_apresentacao, pedido_id)

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "em_analise"
    assert resposta.json()["eventos"][-1]["autor_nome"] == "Ana Banca"


def test_nao_cancela(na_apresentacao, fabrica_teste):
    pedido_id = abrir(na_apresentacao).json()["id"]

    resposta = na_apresentacao.post(
        f"/api/pedidos/{pedido_id}/cancelar",
        json={"mensagem": "Quero cancelar este pedido."},
        headers=CABECALHO_APP,
    )

    assert resposta.status_code == 403
    with fabrica_teste() as sessao:
        assert sessao.get(Pedido, pedido_id).status == "recebida"


def test_rodada_nova_nao_ve_a_anterior(
    na_apresentacao, fabrica_teste, administrador, relogio, criar_usuario
):
    antigo = abrir(na_apresentacao).json()["id"]
    mudar_status_no_banco(fabrica_teste, antigo, "aguardando_solicitante")
    # A conta não anexa; mesmo um anexo posto por fora some junto com a rodada.
    with fabrica_teste() as sessao:
        pedido = sessao.get(Pedido, antigo)
        anexo = Anexo(
            pedido_id=antigo,
            evento_id=pedido.eventos[0].id,
            nome_original="a.pdf",
            caminho="pedidos/a.pdf",
            tipo_mime="application/pdf",
            tamanho_bytes=10,
            enviado_por_id=pedido.solicitante_id,
        )
        sessao.add(anexo)
        sessao.commit()
        anexo_id = anexo.id
    desligar(na_apresentacao, administrador)
    relogio(minutes=10)
    ligar(na_apresentacao, administrador)
    entrar_pelo_qr(na_apresentacao, fabrica_teste)

    assert na_apresentacao.get("/api/meus-pedidos").json() == []
    assert na_apresentacao.get(f"/api/pedidos/{antigo}").status_code == 404
    assert na_apresentacao.get(f"/api/anexos/{anexo_id}").status_code == 404
    assert comentar(na_apresentacao, antigo).status_code == 404
    assert responder(na_apresentacao, antigo).status_code == 404
    assert marcar_visto(na_apresentacao, antigo).status_code == 404
    novo = abrir(na_apresentacao).json()["id"]
    assert [pedido["id"] for pedido in na_apresentacao.get("/api/meus-pedidos").json()] == [novo]
    # O Jurídico continua vendo os dois.
    logar(na_apresentacao, criar_usuario("juridico"))
    assert na_apresentacao.get(f"/api/pedidos/{antigo}").status_code == 200


# ---------------------------------------------------------------- limites da rodada


def test_limite_de_pedidos_por_rodada(
    cliente_com_banco, fabrica_teste, administrador, relogio, criar_usuario
):
    ligar(cliente_com_banco, administrador, limite_pedidos=2)
    entrar_pelo_qr(cliente_com_banco, fabrica_teste)

    assert [abrir(cliente_com_banco).status_code for _ in range(3)] == [201, 201, 409]
    assert "limite de pedidos" in abrir(cliente_com_banco).json()["detail"]

    # As outras contas não são afetadas, e a rodada nova zera a contagem.
    logar(cliente_com_banco, criar_usuario("solicitante"))
    corpo = montar_pedido_valido("parecer")
    assert enviar_pedido(cliente_com_banco, corpo, arquivo=None).status_code == 201
    desligar(cliente_com_banco, administrador)
    relogio(minutes=1)
    ligar(cliente_com_banco, administrador, limite_pedidos=2)
    entrar_pelo_qr(cliente_com_banco, fabrica_teste)
    assert abrir(cliente_com_banco).status_code == 201


def test_limite_de_comentarios_por_rodada(
    na_apresentacao, fabrica_teste, administrador, relogio, monkeypatch, criar_usuario
):
    monkeypatch.setattr(servico, "MAXIMO_COMENTARIOS_POR_RODADA", 3)
    primeiro = abrir(na_apresentacao).json()["id"]
    segundo = abrir(na_apresentacao).json()["id"]

    # Soma os pedidos da rodada, não é por pedido.
    assert comentar(na_apresentacao, primeiro).status_code == 200
    assert comentar(na_apresentacao, primeiro).status_code == 200
    assert comentar(na_apresentacao, segundo).status_code == 200
    recusado = comentar(na_apresentacao, segundo)
    assert recusado.status_code == 409
    assert "limite de comentários" in recusado.json()["detail"]

    cookie = na_apresentacao.cookies.get("sessao")
    logar(na_apresentacao, criar_usuario("juridico"))
    assert comentar(na_apresentacao, primeiro).status_code == 200

    desligar(na_apresentacao, administrador)
    relogio(minutes=1)
    ligar(na_apresentacao, administrador)
    entrar_pelo_qr(na_apresentacao, fabrica_teste)
    assert na_apresentacao.cookies.get("sessao") != cookie
    novo = abrir(na_apresentacao).json()["id"]
    assert comentar(na_apresentacao, novo).status_code == 200


def test_o_padrao_de_comentarios_por_rodada_e_cem():
    assert servico.MAXIMO_COMENTARIOS_POR_RODADA == 100


# ---------------------------------------------------------------- travas (A10 e A11)


@pytest.fixture
def comandos(fabrica_teste):
    """Comandos ORM emitidos, já no SQL do PostgreSQL (o SQLite omite o FOR UPDATE)."""
    emitidos = []

    def registrar(estado):
        sql = str(estado.statement.compile(dialect=postgresql.dialect()))
        emitidos.append((" ".join(sql.split()), dict(estado.execution_options)))

    event.listen(fabrica_teste, "do_orm_execute", registrar)
    yield emitidos
    event.remove(fabrica_teste, "do_orm_execute", registrar)


def posicao(emitidos, condicao):
    return next(indice for indice, (sql, _) in enumerate(emitidos) if condicao(sql))


def eh_trava_da_apresentacao(sql):
    return "FROM apresentacao" in sql and sql.endswith("FOR UPDATE")


def toca_pedidos_com_trava(sql):
    return sql.startswith("UPDATE pedidos") or ("FROM pedidos" in sql and "FOR UPDATE" in sql)


def conferir_trava_primeiro(emitidos):
    trava = posicao(emitidos, eh_trava_da_apresentacao)
    assert emitidos[trava][1].get("populate_existing") is True
    escritas = [i for i, (sql, _) in enumerate(emitidos) if toca_pedidos_com_trava(sql)]
    assert all(trava < indice for indice in escritas)
    return trava, escritas


def test_abrir_trava_antes_de_contar_em_sql_e_de_inserir(
    na_apresentacao, comandos, motor_teste, monkeypatch
):
    ordem = []

    def registrar_sql(_conexao, _cursor, comando, *_resto):
        ordem.append(" ".join(comando.split()))

    original = servico.travar_rodada

    def travar(sessao, geracao):
        linha = original(sessao, geracao)
        ordem.append("TRAVOU")
        return linha

    monkeypatch.setattr(servico, "travar_rodada", travar)
    monkeypatch.setattr(
        "app.servicos.datas.agora_utc", lambda: ordem.append("RELOGIO") or AGORA_FIXO
    )
    event.listen(motor_teste, "before_cursor_execute", registrar_sql)
    comandos.clear()
    assert abrir(na_apresentacao).status_code == 201
    event.remove(motor_teste, "before_cursor_execute", registrar_sql)

    trava, _ = conferir_trava_primeiro(comandos)
    contagem = posicao(comandos, lambda sql: "count(*)" in sql and "FROM pedidos" in sql)
    assert trava < contagem
    inserir = next(i for i, sql in enumerate(ordem) if sql.startswith("INSERT INTO pedidos"))
    # O horário do pedido é lido depois da trava.
    assert ordem.index("TRAVOU") < ordem.index("RELOGIO") < inserir


@pytest.mark.parametrize("acao", ["comentar", "responder", "visto"])
def test_toda_escrita_trava_a_apresentacao_antes_de_pedidos(
    na_apresentacao, fabrica_teste, comandos, acao
):
    pedido_id = abrir(na_apresentacao).json()["id"]
    if acao == "responder":
        mudar_status_no_banco(fabrica_teste, pedido_id, "aguardando_solicitante")
    comandos.clear()

    resposta = {
        "comentar": lambda: comentar(na_apresentacao, pedido_id),
        "responder": lambda: responder(na_apresentacao, pedido_id),
        "visto": lambda: marcar_visto(na_apresentacao, pedido_id),
    }[acao]()

    assert resposta.status_code in (200, 204)
    _, escritas = conferir_trava_primeiro(comandos)
    assert escritas
    if acao == "comentar":
        assert any("count(*)" in sql and "FROM eventos" in sql for sql, _ in comandos)


def test_contas_comuns_nao_travam_a_apresentacao(
    cliente_com_banco, criar_usuario, inserir_pedido, comandos, relogio
):
    dono = criar_usuario("solicitante")
    pedido_id = inserir_pedido(dono)
    logar(cliente_com_banco, dono)
    comandos.clear()

    assert comentar(cliente_com_banco, pedido_id).status_code == 200
    assert marcar_visto(cliente_com_banco, pedido_id).status_code == 204

    assert not [sql for sql, _ in comandos if "apresentacao" in sql]


@pytest.mark.parametrize("acao", ["abrir", "comentar", "responder", "visto"])
def test_estado_que_muda_depois_do_login_e_relido_na_escrita(
    na_apresentacao, fabrica_teste, monkeypatch, acao
):
    pedido_id = abrir(na_apresentacao).json()["id"]
    if acao == "responder":
        mudar_status_no_banco(fabrica_teste, pedido_id, "aguardando_solicitante")
    original = servico.conferir_sessao

    def conferir_e_desligar_em_seguida(sessao, conta, lida):
        original(sessao, conta, lida)
        # Desligam entre a checagem do login e a escrita. Sem populate_existing, a linha
        # já carregada na sessão seria reaproveitada.
        sessao.execute(
            update(Apresentacao).values(ligada=False),
            execution_options={"synchronize_session": False},
        )

    monkeypatch.setattr(servico, "conferir_sessao", conferir_e_desligar_em_seguida)
    with fabrica_teste() as sessao:
        antes = sessao.scalar(select(func.count()).select_from(Evento))

    resposta = {
        "abrir": lambda: abrir(na_apresentacao),
        "comentar": lambda: comentar(na_apresentacao, pedido_id),
        "responder": lambda: responder(na_apresentacao, pedido_id),
        "visto": lambda: marcar_visto(na_apresentacao, pedido_id),
    }[acao]()

    assert_encerrada(resposta)
    with fabrica_teste() as sessao:
        assert sessao.scalar(select(func.count()).select_from(Evento)) == antes


def test_travar_sem_geracao_e_recusado(na_apresentacao, fabrica_teste):
    # Uma rota nova que esqueça de repassar a geração falha fechada.
    with fabrica_teste() as sessao, pytest.raises(servico.ApresentacaoEncerrada):
        servico.travar_rodada(sessao, None)


# ---------------------------------------------------------------- restaurar


def test_restaurar_desliga_e_corta_as_sessoes(
    na_apresentacao, fabrica_teste, administrador, armazenamento_falso
):
    abrir(na_apresentacao)
    cookie = na_apresentacao.cookies.get("sessao")
    codigo = ler_linha(fabrica_teste).codigo
    conta_id = buscar_conta(fabrica_teste).id

    with fabrica_teste() as sessao:
        servico_restaurar.restaurar_demonstracao(sessao, administrador.id, armazenamento_falso)

    linha = ler_linha(fabrica_teste)
    assert (linha.ligada, linha.codigo, linha.ligada_em, linha.geracao) == (False, None, None, 2)
    conta = buscar_conta(fabrica_teste)
    assert (conta.id, conta.ativo) == (conta_id, False)
    with fabrica_teste() as sessao:
        assert sessao.scalar(
            select(func.count()).select_from(Pedido).where(Pedido.solicitante_id == conta_id)
        ) == 0
    assert_encerrada(na_apresentacao.get("/api/sessao"))
    na_apresentacao.cookies.clear()
    assert tentar_entrar(na_apresentacao, codigo).status_code == 401
    # Religar depois do restaurar não ressuscita o cookie antigo.
    ligar(na_apresentacao, administrador)
    na_apresentacao.cookies.set("sessao", cookie)
    assert_encerrada(na_apresentacao.get("/api/sessao"))


# ---------------------------------------------------------------- QR


def test_qr_protegido_e_sem_cache(
    cliente_com_banco, fabrica_teste, administrador, relogio, monkeypatch
):
    assert cliente_com_banco.get("/api/apresentacao/qr.svg").status_code == 401
    logar(cliente_com_banco, administrador)
    assert cliente_com_banco.get("/api/apresentacao/qr.svg").status_code == 409
    cliente_com_banco.cookies.clear()
    ligar(cliente_com_banco, administrador)
    logar(cliente_com_banco, administrador)
    conteudos = []
    original = servico.segno.make
    monkeypatch.setattr(
        servico.segno,
        "make",
        lambda conteudo, **opcoes: conteudos.append(conteudo) or original(conteudo, **opcoes),
    )

    resposta = cliente_com_banco.get(
        "/api/apresentacao/qr.svg", headers={"Host": "site-falso.example.com"}
    )

    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "image/svg+xml"
    assert resposta.headers["cache-control"] == "no-store"
    assert resposta.headers["x-content-type-options"] == "nosniff"
    assert b"<svg" in resposta.content
    codigo = ler_linha(fabrica_teste).codigo
    # Base https fixa, nunca a do Host, e o código só no fragmento.
    assert conteudos == [f"https://fila-juridico.vercel.app/apresentacao#{codigo}"]


def test_o_codigo_nao_sai_em_json(cliente_com_banco, fabrica_teste, administrador, relogio):
    ligar(cliente_com_banco, administrador)
    logar(cliente_com_banco, administrador)

    resposta = cliente_com_banco.get("/api/apresentacao")

    assert resposta.json() == {"ligada": True, "limite_pedidos": 30}
    assert ler_linha(fabrica_teste).codigo not in resposta.text


# ---------------------------------------------------------------- front


def test_a_mensagem_de_encerrada_e_a_mesma_no_front():
    sessao_js = (DIRETORIO_STATIC / "js" / "sessao.js").read_text(encoding="utf-8")

    assert f'MENSAGEM_APRESENTACAO_ENCERRADA = "{MENSAGEM_APRESENTACAO_ENCERRADA}"' in sessao_js
    for pagina in ("solicitante.html", "novo_pedido.html"):
        assert MENSAGEM_APRESENTACAO_ENCERRADA in (DIRETORIO_STATIC / pagina).read_text(
            encoding="utf-8"
        )
