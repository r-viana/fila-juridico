import itertools
import json
import socket
import urllib.request
import zipfile
from datetime import UTC, date, datetime, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.banco import obter_sessao
from app.configuracoes import Configuracoes, obter_configuracoes
from app.main import app
from app.modelos import Apresentacao, Base, ControleIA, Evento, Pedido, Usuario
from app.servicos.armazenamento import ErroArmazenamento, obter_armazenamento
from app.servicos.provedor_ia import Consumo, RespostaIA, obter_provedor_ia
from app.servicos.senhas import gerar_hash_senha

SEGREDO_SESSAO_TESTE = "segredo-de-teste-fixo-com-mais-de-32-caracteres"
SENHA_TESTE = "senha-de-teste-123"

# Cada hash argon2 custa CPU; nos testes, o mesmo hash é reaproveitado por senha.
_hashes_por_senha: dict[str, str] = {}


@pytest.fixture
def cliente():
    cliente_teste = TestClient(app)
    yield cliente_teste
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def bloquear_env(monkeypatch):
    # Nenhum teste lê o .env real, nem por acidente.
    monkeypatch.setitem(Configuracoes.model_config, "env_file", None)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_CHAVE_SECRETA", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    # O psycopg conecta pela libpq, fora do bloqueio de socket: sem a URL, não há como um
    # teste alcançar o banco real.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_MIGRACOES", raising=False)
    obter_configuracoes.cache_clear()
    yield
    obter_configuracoes.cache_clear()


MENSAGEM_REDE_BLOQUEADA = "rede bloqueada nos testes"
HOSTS_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_conectar_original = socket.socket.connect


def _destino_e_loopback(soquete, endereco) -> bool:
    # Aceita qualquer formato sem lançar TypeError (IPv4, tupla IPv6 de 4 itens, AF_UNIX);
    # na dúvida, bloqueia.
    try:
        familia_unix = getattr(socket, "AF_UNIX", None)
        if familia_unix is not None and soquete.family == familia_unix:
            return True
        if isinstance(endereco, tuple) and len(endereco) >= 2 and isinstance(endereco[0], str):
            return endereco[0] in HOSTS_LOOPBACK
    except Exception:
        return False
    return False


@pytest.fixture(autouse=True)
def bloquear_rede(monkeypatch):
    # Nenhum teste acessa a rede. O loopback passa porque, no Windows, o socketpair do
    # laço de eventos usado pelo TestClient conecta em 127.0.0.1.
    def urlopen_bloqueado(*args, **kwargs):
        raise RuntimeError(MENSAGEM_REDE_BLOQUEADA)

    def conectar_vigiado(soquete, endereco):
        if _destino_e_loopback(soquete, endereco):
            return _conectar_original(soquete, endereco)
        raise RuntimeError(MENSAGEM_REDE_BLOQUEADA)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen_bloqueado)
    monkeypatch.setattr(socket.socket, "connect", conectar_vigiado)


@pytest.fixture(autouse=True)
def segredo_sessao_teste(monkeypatch):
    monkeypatch.setattr("app.sessao_login.obter_segredo_sessao", lambda: SEGREDO_SESSAO_TESTE)


def semear_apresentacao(motor):
    # create_all não insere dados: repete a linha única que a migração cria.
    with motor.begin() as conexao:
        conexao.execute(Apresentacao.__table__.insert().values(id=1))


def semear_controle_ia(motor):
    with motor.begin() as conexao:
        conexao.execute(ControleIA.__table__.insert().values(id=1))


@pytest.fixture
def motor_teste():
    # StaticPool: o TestClient roda a rota em outra thread, e o SQLite em memória
    # só existe enquanto a mesma conexão estiver aberta.
    motor = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(motor)
    semear_apresentacao(motor)
    semear_controle_ia(motor)
    yield motor
    motor.dispose()


@pytest.fixture
def fabrica_teste(motor_teste):
    return sessionmaker(bind=motor_teste)


@pytest.fixture
def sessao_banco(fabrica_teste):
    with fabrica_teste() as sessao:
        yield sessao


@pytest.fixture
def cliente_com_banco(fabrica_teste):
    def obter_sessao_teste():
        with fabrica_teste() as sessao:
            yield sessao

    app.dependency_overrides[obter_sessao] = obter_sessao_teste
    # https: o cookie Secure não é enviado por http.
    cliente_teste = TestClient(app, base_url="https://testserver")
    yield cliente_teste
    app.dependency_overrides.clear()


@pytest.fixture
def criar_usuario(fabrica_teste):
    contador = itertools.count(1)

    def criar(
        perfil,
        *,
        email=None,
        area=None,
        protegido=False,
        ativo=True,
        senha=SENHA_TESTE,
    ):
        numero = next(contador)
        if email is None:
            email = f"{perfil}.{numero}@teste.example.com"
        if area is None and perfil == "solicitante":
            area = "comercial"
        if senha not in _hashes_por_senha:
            _hashes_por_senha[senha] = gerar_hash_senha(senha)
        with fabrica_teste() as sessao:
            usuario = Usuario(
                nome=f"Pessoa {perfil} {numero}",
                email=email,
                hash_senha=_hashes_por_senha[senha],
                perfil=perfil,
                area=area,
                ativo=ativo,
                protegido=protegido,
            )
            sessao.add(usuario)
            sessao.commit()
            sessao.refresh(usuario)
            sessao.expunge(usuario)
        return usuario

    return criar


def entrar(cliente, email, senha=SENHA_TESTE):
    return cliente.post("/api/sessao", json={"email": email, "senha": senha})


# ---------------------------------------------------------------- Bloco 2

AGORA_FIXO = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)  # 12h em São Paulo
HOJE_FIXO = date(2026, 12, 4)
URL_BANCO_FALSA = "postgresql://u:s@h:6543/postgres"

PDF_MINIMO = b"%PDF-1.4\n% arquivo de teste\n%%EOF\n"
DOC_MINIMO = bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 56


def _montar_docx_minimo() -> bytes:
    memoria = BytesIO()
    with zipfile.ZipFile(memoria, "w") as arquivo_zip:
        arquivo_zip.writestr("[Content_Types].xml", "<Types/>")
        arquivo_zip.writestr("word/document.xml", "<document/>")
    return memoria.getvalue()


DOCX_MINIMO = _montar_docx_minimo()


@pytest.fixture
def relogio_fixo(monkeypatch):
    monkeypatch.setattr("app.servicos.datas.agora_utc", lambda: AGORA_FIXO)
    return AGORA_FIXO


class ArmazenamentoFalso:
    def __init__(self):
        self.objetos: dict[str, bytes] = {}
        self.enviados: list[str] = []
        self.removidos: list[str] = []
        self.falhar_enviar = False
        self.falhar_baixar = False
        self.falhar_remover = False

    def enviar(self, caminho, conteudo, tipo_mime):
        if self.falhar_enviar:
            raise ErroArmazenamento(
                "Falha no armazenamento (enviar, HTTP 500).", operacao="enviar", codigo_http=500
            )
        self.enviados.append(caminho)
        self.objetos[caminho] = conteudo

    def baixar(self, caminho):
        if self.falhar_baixar or caminho not in self.objetos:
            raise ErroArmazenamento("Armazenamento sem resposta (baixar).", operacao="baixar")
        return self.objetos[caminho]

    def remover(self, caminho):
        if self.falhar_remover:
            raise ErroArmazenamento("Armazenamento sem resposta (remover).", operacao="remover")
        self.removidos.append(caminho)
        self.objetos.pop(caminho, None)
        return 204


@pytest.fixture
def armazenamento_falso():
    falso = ArmazenamentoFalso()
    app.dependency_overrides[obter_armazenamento] = lambda: falso
    yield falso
    app.dependency_overrides.pop(obter_armazenamento, None)


class ProvedorIAFalso:
    """Devolve `dados` (um modelo de resposta) ou levanta `erro`, guardando cada chamada."""

    disponivel = True

    def __init__(self):
        self.chamadas: list[dict] = []
        self.dados = None
        self.erro = None
        self.consumo = Consumo(entrada=100, saida=50, raciocinio=20)

    def gerar(self, **argumentos):
        self.chamadas.append(argumentos)
        if self.erro is not None:
            raise self.erro
        return RespostaIA(dados=self.dados, consumo=self.consumo, motivo_termino="stop")


@pytest.fixture
def provedor_ia_falso():
    falso = ProvedorIAFalso()
    app.dependency_overrides[obter_provedor_ia] = lambda: falso
    yield falso
    app.dependency_overrides.pop(obter_provedor_ia, None)


_CORPOS_VALIDOS = {
    "contrato_fornecedor": {
        "titulo": "Contrato de limpeza do escritório",
        "dados": {
            "razao_social": "Limpeza Brilho Ltda.",
            "cnpj": "12.345.678/0001-95",
            "objeto": "Serviço de limpeza diária do escritório de São Paulo.",
            "vigencia": "12 meses",
            "contrato_anterior": "nao",
        },
        "checklist": {"gestor_aprovou": True, "minuta_final": True},
        "faixa_valor": "ate_100_mil",
    },
    "contrato_cliente": {
        "titulo": "Contrato com a família Silva",
        "dados": {
            "nome_cliente": "Família Silva",
            "tipo_servico": "gestao_patrimonial",
            "condicoes_comerciais": "Taxa de 1% ao ano, pagamento trimestral.",
            "assessor": "Ana Paula",
        },
        "checklist": {"condicoes_aprovadas": True, "cadastro_concluido": True},
        "faixa_valor": "de_100_mil_a_1_milhao",
    },
    "parecer": {
        "titulo": "Dúvida sobre home office",
        "dados": {
            "pergunta": "Podemos exigir presença dois dias por semana?",
            "contexto": "A equipe foi contratada como remota em 2024.",
            "decisao": "Política de trabalho híbrido",
        },
        "checklist": {"gestor_ciente": True, "nao_e_contrato": True},
    },
    "societario": {
        "titulo": "Procuração para o banco",
        "dados": {
            "tipo_ato": "procuracao",
            "empresa": "Alocc Gestão Ltda.",
            "descricao": "Poderes para movimentar a conta corrente da empresa.",
            "pessoas": "Diretores João e Maria",
            "finalidade": "Banco",
        },
        "checklist": {"signatarios_cientes": True, "gestor_aprovou": True},
    },
}


def montar_pedido_valido(tipo="contrato_fornecedor", **substituicoes):
    corpo = json.loads(json.dumps(_CORPOS_VALIDOS[tipo]))
    corpo["tipo"] = tipo
    corpo.setdefault("faixa_valor", None)
    corpo["data_limite"] = None
    corpo["justificativa_prazo_curto"] = None
    corpo.update(substituicoes)
    return corpo


ARQUIVO_PDF_PADRAO = ("minuta.pdf", PDF_MINIMO, "application/pdf")


def enviar_pedido(cliente, corpo, arquivo=ARQUIVO_PDF_PADRAO, cabecalho=True):
    # Sempre multipart, como o front, mesmo sem arquivo.
    partes = {"pedido": (None, json.dumps(corpo))}
    if arquivo is not None:
        partes["arquivo"] = arquivo
    cabecalhos = {"X-Requisicao-App": "1"} if cabecalho else {}
    return cliente.post("/api/pedidos", files=partes, headers=cabecalhos)


# ---------------------------------------------------------------- Bloco 3

CABECALHO_APP = {"X-Requisicao-App": "1"}


@pytest.fixture
def inserir_pedido(fabrica_teste):
    """Grava um pedido direto no banco, na situação pedida. Devolve o id.

    `dias` é a distância entre HOJE_FIXO e a data-limite.
    """

    def inserir(
        solicitante,
        *,
        status="recebida",
        responsavel=None,
        dias=10,
        tipo="parecer",
        faixa_valor=None,
        aberto_ha=0,
        titulo="Pedido de teste",
    ):
        aberto_em = AGORA_FIXO - timedelta(days=aberto_ha)
        with fabrica_teste() as sessao:
            pedido = Pedido(
                tipo=tipo,
                titulo=titulo,
                status=status,
                solicitante_id=solicitante.id,
                responsavel_id=responsavel.id if responsavel is not None else None,
                dados={},
                checklist=[],
                faixa_valor=faixa_valor,
                data_limite=HOJE_FIXO + timedelta(days=dias),
                criado_em=aberto_em,
            )
            pedido.eventos.append(
                Evento(
                    tipo="criado",
                    status_novo="recebida",
                    autor_id=solicitante.id,
                    criado_em=aberto_em,
                )
            )
            sessao.add(pedido)
            sessao.commit()
            return pedido.id

    return inserir
