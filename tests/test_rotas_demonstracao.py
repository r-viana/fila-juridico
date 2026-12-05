import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.demonstracao import CONTAS_DEMONSTRACAO, SENHA_DEMONSTRACAO
from app.main import app
from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos import restaurar_demonstracao as servico
from app.servicos.armazenamento import ArmazenamentoNaoConfigurado, obter_armazenamento
from app.servicos.dados_exemplo import garantir_contas_demonstracao
from app.servicos.pdf_exemplo import gerar_pdf_exemplo
from conftest import CABECALHO_APP, SENHA_TESTE, entrar

# cliente_com_banco e armazenamento_falso em todos: nenhum teste deste arquivo pode
# alcançar o banco ou o armazenamento reais.
pytestmark = pytest.mark.usefixtures("cliente_com_banco", "armazenamento_falso", "relogio_fixo")

ROTA = "/api/demonstracao/restaurar"
CONFIRMACAO = {"confirmacao": "RESTAURAR"}
MARINA = CONTAS_DEMONSTRACAO[0].email
RAFAEL = "rafael.lima@example.com"


def restaurar(cliente, corpo=CONFIRMACAO, cabecalho=True):
    return cliente.post(ROTA, json=corpo, headers=CABECALHO_APP if cabecalho else {})


@pytest.fixture
def contas(sessao_banco):
    garantir_contas_demonstracao(sessao_banco)


@pytest.fixture
def pedido_existente(contas, criar_usuario, inserir_pedido):
    return inserir_pedido(criar_usuario("solicitante"))


def contar(fabrica):
    with fabrica() as sessao:
        return [
            sessao.scalar(select(func.count()).select_from(modelo))
            for modelo in (Usuario, Pedido, Evento, Anexo)
        ]


def entrar_como_administrador_inicial(cliente, criar_usuario):
    administrador = criar_usuario("administrador", protegido=True)
    assert entrar(cliente, administrador.email).status_code == 200
    return administrador


def conferir_recusa_sem_efeito(fabrica, armazenamento, antes):
    assert contar(fabrica) == antes
    assert armazenamento.enviados == []
    assert armazenamento.removidos == []


def test_sem_login_da_401(cliente_com_banco, pedido_existente, fabrica_teste, armazenamento_falso):
    antes = contar(fabrica_teste)

    assert restaurar(cliente_com_banco).status_code == 401
    assert cliente_com_banco.get("/api/demonstracao").status_code == 401
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


@pytest.mark.parametrize("perfil", ["juridico", "solicitante"])
def test_outros_perfis_recebem_403(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste, armazenamento_falso, perfil
):
    # protegido=True: o perfil, sozinho, precisa barrar.
    usuario = criar_usuario(perfil, protegido=True)
    entrar(cliente_com_banco, usuario.email)
    antes = contar(fabrica_teste)

    assert restaurar(cliente_com_banco).status_code == 403
    assert cliente_com_banco.get("/api/demonstracao").status_code == 403
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


@pytest.mark.parametrize("caso", ["marina", "nao_protegido", "protegido_com_senha_publica"])
def test_administrador_que_nao_e_o_inicial_nao_restaura(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste, armazenamento_falso, caso
):
    if caso == "marina":
        email, senha = MARINA, SENHA_DEMONSTRACAO
    elif caso == "nao_protegido":
        email, senha = criar_usuario("administrador").email, SENHA_TESTE
    else:
        # Conta de demonstração que saiu da lista e ficou no banco.
        antiga = criar_usuario("administrador", protegido=True, senha=SENHA_DEMONSTRACAO)
        email, senha = antiga.email, SENHA_DEMONSTRACAO
    assert entrar(cliente_com_banco, email, senha).status_code == 200
    antes = contar(fabrica_teste)

    resposta = restaurar(cliente_com_banco)

    assert resposta.status_code == 403
    assert resposta.json() == {"detail": "Você não tem permissão para esta ação."}
    assert cliente_com_banco.get("/api/demonstracao").json() == {"pode_restaurar": False}
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


def test_administrador_inicial_consulta_sem_cache_e_sem_efeito(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste, armazenamento_falso
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    antes = contar(fabrica_teste)

    resposta = cliente_com_banco.get("/api/demonstracao")

    assert resposta.status_code == 200
    assert resposta.json() == {"pode_restaurar": True}
    assert resposta.headers["cache-control"] == "no-store"
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


def test_administrador_inicial_restaura(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)

    resposta = restaurar(cliente_com_banco)

    assert resposta.status_code == 200
    assert resposta.json() == {
        "pedidos_apagados": 1,
        "pedidos_criados": 12,
        "usuarios_removidos": 1,
        "objetos_removidos": 0,
        "objetos_restantes": 0,
        "pdf_criado": True,
    }
    assert contar(fabrica_teste)[1] == 12
    # A sessão de quem acionou continua valendo.
    assert cliente_com_banco.get("/api/sessao").status_code == 200


def test_juridico_baixa_o_pdf_de_exemplo(
    cliente_com_banco, criar_usuario, contas, sessao_banco
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    assert restaurar(cliente_com_banco).status_code == 200
    anexo_id = sessao_banco.scalar(select(Anexo.id))
    entrar(cliente_com_banco, RAFAEL, SENHA_DEMONSTRACAO)

    resposta = cliente_com_banco.get(f"/api/anexos/{anexo_id}")

    assert resposta.status_code == 200
    assert resposta.content == gerar_pdf_exemplo()
    assert resposta.headers["content-type"] == "application/pdf"


def test_sem_o_cabecalho_do_app_e_recusado(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste, armazenamento_falso
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    antes = contar(fabrica_teste)

    resposta = restaurar(cliente_com_banco, cabecalho=False)

    assert resposta.status_code == 403
    assert resposta.json() == {"detail": "Requisição recusada."}
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


@pytest.mark.parametrize(
    "corpo",
    [
        None,
        {},
        {"confirmacao": ""},
        {"confirmacao": "restaurar"},
        {"confirmacao": "RESTAURAR "},
        {"confirmacao": "RESTAURAR", "extra": 1},
    ],
    ids=["sem_corpo", "vazio", "texto_vazio", "minusculas", "com_espaco", "campo_extra"],
)
def test_confirmacao_invalida_da_422(
    cliente_com_banco,
    criar_usuario,
    pedido_existente,
    fabrica_teste,
    armazenamento_falso,
    corpo,
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    antes = contar(fabrica_teste)

    resposta = restaurar(cliente_com_banco, corpo)

    assert resposta.status_code == 422
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


def test_corpo_grande_demais_e_recusado(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste, armazenamento_falso
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    antes = contar(fabrica_teste)

    resposta = restaurar(cliente_com_banco, {"confirmacao": "R" * 70_000})

    assert resposta.status_code == 413
    conferir_recusa_sem_efeito(fabrica_teste, armazenamento_falso, antes)


def test_sem_armazenamento_configurado_da_503(
    cliente_com_banco, criar_usuario, pedido_existente, fabrica_teste
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    app.dependency_overrides[obter_armazenamento] = ArmazenamentoNaoConfigurado
    antes = contar(fabrica_teste)

    resposta = restaurar(cliente_com_banco)

    assert resposta.status_code == 503
    assert resposta.json() == {
        "detail": "O armazenamento não está configurado. Nada foi alterado."
    }
    assert contar(fabrica_teste) == antes


@pytest.mark.parametrize(
    "excecao, mensagem",
    [
        (servico.FalhaRestauracao, "Nada foi alterado."),
        (servico.RestauracaoNaoConfirmada, "Não foi possível confirmar. Atualize a tela."),
    ],
    ids=["antes_do_commit", "no_commit"],
)
def test_falhas_do_servico_viram_503(
    cliente_com_banco, criar_usuario, contas, monkeypatch, excecao, mensagem
):
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)

    def falhar(*_argumentos):
        raise excecao()

    monkeypatch.setattr("app.rotas.demonstracao.restaurar_demonstracao", falhar)

    resposta = restaurar(cliente_com_banco)

    assert resposta.status_code == 503
    assert resposta.json() == {"detail": mensagem}


def test_visitante_apagado_perde_a_sessao(cliente_com_banco, contas, criar_usuario):
    # Contas fixas criadas antes do visitante e nenhuma depois: o SQLite reaproveita ids.
    entrar_como_administrador_inicial(cliente_com_banco, criar_usuario)
    visitante = criar_usuario("solicitante")
    cliente_visitante = TestClient(app, base_url="https://testserver")
    assert entrar(cliente_visitante, visitante.email).status_code == 200

    assert restaurar(cliente_com_banco).status_code == 200

    assert cliente_visitante.get("/api/sessao").status_code == 401
