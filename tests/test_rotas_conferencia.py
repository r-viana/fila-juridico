import logging
import sqlite3
from datetime import timedelta

import pytest
from sqlalchemy import delete, event, select, update

from app.modelos import (
    FUNCIONALIDADE_CONFERENCIA_MINUTA,
    FUNCIONALIDADE_SUGESTAO_PEDIDO,
    Anexo,
    ControleIA,
    ParteConferencia,
    Usuario,
    UsoIA,
)
from app.servicos import conferencia_minuta, limites_ia, texto_pdf
from app.servicos.comparacao_minuta import (
    OcorrenciaExtraida,
    RespostaConferencia,
    calcular_reserva_conferencia,
    calcular_tamanho_parte,
)
from app.servicos.provedor_ia import (
    ChaveOuModeloRecusado,
    LimiteDoProvedor,
    ProvedorInstavel,
    RespostaIA,
    RespostaInutilizavel,
)
from app.tipos_demanda import obter_tipo
from conftest import (
    AGORA_FIXO,
    CABECALHO_APP,
    DOCX_MINIMO,
    URL_BANCO_FALSA,
    entrar,
    enviar_pedido,
    montar_pedido_valido,
)
from pdf_de_teste import cifrar_pdf, gerar_pdf, texto_de_pagina

FORNECEDOR = obter_tipo("contrato_fornecedor")
SENTINELA = "sentinela-confidencial"
CLAUSULAS = (
    f"Contratada: Dados Exemplo Ltda., CNPJ 12.345.678/0001-59. Ref. {SENTINELA}.\n"
    "Vigência: 24 meses.\n"
    "Valor total: R$ 850.000,00.\n"
)
PDF_UMA_PARTE = gerar_pdf([CLAUSULAS + texto_de_pagina(300)])
# Seis páginas de 6.000 caracteres: duas por parte.
PDF_TRES_PARTES = gerar_pdf(
    [CLAUSULAS + texto_de_pagina(5_800)]
    + [texto_de_pagina(6_000, f"pagina{numero}") for numero in range(2, 7)]
)
_TRECHOS = (
    ("nome_parte", "Dados Exemplo Ltda."),
    ("vigencia", "24 meses"),
    ("valor_total", "R$ 850.000,00"),
)


class ExtratorFalso:
    """Aponta os trechos conhecidos que existirem no texto recebido."""

    disponivel = True

    def __init__(self, base):
        self.base = base
        self.durante_a_chamada = None

    def gerar(self, **argumentos):
        self.base.chamadas.append(argumentos)
        if self.durante_a_chamada is not None:
            self.durante_a_chamada()
        if self.base.erro is not None:
            raise self.base.erro
        dados = RespostaConferencia(
            ocorrencias=[
                OcorrenciaExtraida(item=item, trecho=trecho)
                for item, trecho in _TRECHOS
                if trecho in argumentos["texto"]
            ]
        )
        return RespostaIA(dados=dados, consumo=self.base.consumo, motivo_termino="stop")


@pytest.fixture
def extrator(provedor_ia_falso):
    from app.main import app
    from app.servicos.provedor_ia import obter_provedor_ia

    falso = ExtratorFalso(provedor_ia_falso)
    app.dependency_overrides[obter_provedor_ia] = lambda: falso
    return falso


@pytest.fixture
def abrir(cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso):
    """Abre um pedido com o arquivo dado e deixa o Jurídico logado. Devolve o id do anexo."""

    def abrir_pedido(conteudo=PDF_UMA_PARTE, *, tipo="contrato_fornecedor", nome="minuta.pdf"):
        dono = criar_usuario("solicitante")
        assert entrar(cliente_com_banco, dono.email).status_code == 200
        corpo = montar_pedido_valido(tipo)
        if tipo == "contrato_fornecedor":
            corpo["dados"]["razao_social"] = "Dados Exemplo Ltda."
            corpo["faixa_valor"] = "acima_1_milhao"
        resposta = enviar_pedido(
            cliente_com_banco, corpo, arquivo=(nome, conteudo, "application/octet-stream")
        )
        assert resposta.status_code == 201, resposta.text
        assert entrar(cliente_com_banco, criar_usuario("juridico").email).status_code == 200
        return resposta.json()["anexos"][0]["id"]

    return abrir_pedido


@pytest.fixture
def downloads(armazenamento_falso, monkeypatch):
    feitos = []
    original = armazenamento_falso.baixar

    def baixar(caminho):
        feitos.append(caminho)
        return original(caminho)

    monkeypatch.setattr(armazenamento_falso, "baixar", baixar)
    return feitos


def caminho_rota(anexo_id):
    return f"/api/anexos/{anexo_id}/conferencia"


def consultar(cliente, anexo_id):
    return cliente.get(caminho_rota(anexo_id))


def conferir(cliente, anexo_id, cabecalhos=CABECALHO_APP):
    return cliente.post(caminho_rota(anexo_id), headers=cabecalhos)


def listar_partes(fabrica):
    with fabrica() as sessao:
        return list(sessao.scalars(select(ParteConferencia).order_by(ParteConferencia.indice)))


def listar_usos(fabrica):
    with fabrica() as sessao:
        return list(sessao.scalars(select(UsoIA).order_by(UsoIA.id)))


def inserir_parte(fabrica, anexo_id, *, indice=0, total=1, ha_segundos=0, extracao=None,
                  assinatura=None, reivindicacao="de-outra-chamada"):
    with fabrica() as sessao:
        sessao.add(
            ParteConferencia(
                anexo_id=anexo_id,
                indice=indice,
                total=total,
                assinatura=assinatura or conferencia_minuta.calcular_assinatura(FORNECEDOR),
                paginas=[1],
                paginas_sem_texto=[],
                extracao=extracao,
                reivindicacao=reivindicacao,
                reivindicada_em=AGORA_FIXO - timedelta(seconds=ha_segundos),
                modelo="modelo",
            )
        )
        sessao.commit()


EXTRACAO_VAZIA = {"ocorrencias": [], "cnpjs": []}

# ---------------------------------------------------------------- acesso


def test_sem_login_responde_401(cliente_com_banco, extrator):
    assert consultar(cliente_com_banco, 1).status_code == 401
    assert conferir(cliente_com_banco, 1).status_code == 401
    assert extrator.base.chamadas == []


@pytest.mark.parametrize("perfil", ["solicitante", "administrador"])
def test_so_o_juridico_confere(cliente_com_banco, criar_usuario, abrir, extrator, perfil):
    anexo_id = abrir()
    entrar(cliente_com_banco, criar_usuario(perfil).email)

    assert consultar(cliente_com_banco, anexo_id).status_code == 403
    assert conferir(cliente_com_banco, anexo_id).status_code == 403
    assert extrator.base.chamadas == []


def test_post_exige_o_cabecalho_do_app(cliente_com_banco, abrir, extrator, fabrica_teste):
    anexo_id = abrir()

    assert conferir(cliente_com_banco, anexo_id, cabecalhos={}).status_code == 403
    assert extrator.base.chamadas == []
    assert listar_usos(fabrica_teste) == []


def test_anexo_inexistente(cliente_com_banco, abrir, extrator):
    abrir()

    for resposta in (consultar(cliente_com_banco, 999), conferir(cliente_com_banco, 999)):
        assert resposta.status_code == 404
        assert resposta.headers["cache-control"] == "no-store"


def test_anexo_que_nao_e_pdf_ou_de_tipo_nao_conferivel(cliente_com_banco, abrir, extrator):
    docx = abrir(DOCX_MINIMO, nome="minuta.docx")
    assert consultar(cliente_com_banco, docx).status_code == 422
    assert conferir(cliente_com_banco, docx).status_code == 422

    parecer = abrir(tipo="parecer")
    assert consultar(cliente_com_banco, parecer).status_code == 422
    assert conferir(cliente_com_banco, parecer).status_code == 422
    assert extrator.base.chamadas == []


def test_elegibilidade_vem_do_servidor_no_detalhe_do_pedido(
    cliente_com_banco, criar_usuario, abrir, fabrica_teste
):
    abrir()
    abrir(DOCX_MINIMO, nome="minuta.docx")
    abrir(tipo="parecer")
    with fabrica_teste() as sessao:
        pedidos = list(sessao.scalars(select(Anexo.pedido_id).order_by(Anexo.id)))

    conferiveis = [
        cliente_com_banco.get(f"/api/pedidos/{pedido}").json()["anexos"][0]["conferivel"]
        for pedido in pedidos
    ]

    assert conferiveis == [True, False, False]


# ---------------------------------------------------------------- uma parte


def test_get_antes_nao_baixa_nao_gasta_e_nao_grava(
    cliente_com_banco, abrir, extrator, downloads, fabrica_teste
):
    anexo_id = abrir()

    resposta = consultar(cliente_com_banco, anexo_id)

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    assert resposta.json() == {
        "estado": "nao_iniciada",
        "partes_concluidas": 0,
        "partes_total": None,
        "aguardar_segundos": 0,
        "anexo_de_complemento": False,
        "resultado": None,
    }
    assert downloads == [] and extrator.base.chamadas == []
    assert listar_usos(fabrica_teste) == [] and listar_partes(fabrica_teste) == []


def test_pdf_de_uma_parte_conclui_em_um_pedido(
    cliente_com_banco, abrir, extrator, downloads, fabrica_teste
):
    anexo_id = abrir()

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    corpo = resposta.json()
    assert (corpo["estado"], corpo["partes_concluidas"], corpo["partes_total"]) == (
        "concluida",
        1,
        1,
    )
    assert corpo["resultado"]["paginas_sem_texto"] == []
    assert {item["item"]: item["situacao"] for item in corpo["resultado"]["itens"]} == {
        "nome_parte": "confere",
        "cnpj": "diverge",
        "vigencia": "diverge",
        "valor_total": "diverge",
    }

    [chamada] = extrator.base.chamadas
    assert chamada["max_saida"] == limites_ia.MAX_SAIDA_CONFERENCIA
    assert chamada["modelo_resposta"] is RespostaConferencia
    # O modelo não recebe os valores do formulário.
    assert "12.345.678/0001-95" not in chamada["texto"] + chamada["instrucoes"]
    [uso] = listar_usos(fabrica_teste)
    assert (uso.funcionalidade, uso.tokens) == (FUNCIONALIDADE_CONFERENCIA_MINUTA, 150)
    [parte] = listar_partes(fabrica_teste)
    assert parte.paginas == [1]

    # Concluída: nem o GET nem outro POST baixam ou chamam de novo.
    assert consultar(cliente_com_banco, anexo_id).json() == corpo
    assert conferir(cliente_com_banco, anexo_id).json() == corpo
    assert len(downloads) == 1 and len(extrator.base.chamadas) == 1


def test_o_texto_do_pdf_nao_e_gravado(cliente_com_banco, abrir, extrator, fabrica_teste):
    conferir(cliente_com_banco, abrir())

    [parte] = listar_partes(fabrica_teste)

    assert SENTINELA not in str(parte.extracao)
    assert "clausula" not in str(parte.extracao)


def test_paginas_sem_texto_sao_listadas(cliente_com_banco, abrir, extrator):
    anexo_id = abrir(gerar_pdf([CLAUSULAS + texto_de_pagina(300), "Assinaturas"]))

    corpo = conferir(cliente_com_banco, anexo_id).json()

    assert corpo["estado"] == "concluida"
    assert corpo["resultado"]["paginas_sem_texto"] == [2]


def test_anexo_de_complemento_e_sinalizado(cliente_com_banco, abrir, fabrica_teste):
    anexo_id = abrir()
    with fabrica_teste() as sessao:
        sessao.execute(update(Anexo).where(Anexo.id == anexo_id).values(campo=None))
        sessao.commit()

    assert consultar(cliente_com_banco, anexo_id).json()["anexo_de_complemento"] is True


# ---------------------------------------------------------------- várias partes


def test_tres_partes_ate_concluir_com_resultado_so_no_fim(
    cliente_com_banco, abrir, extrator, downloads, fabrica_teste
):
    anexo_id = abrir(PDF_TRES_PARTES)

    primeira = conferir(cliente_com_banco, anexo_id).json()

    assert (primeira["estado"], primeira["partes_concluidas"], primeira["partes_total"]) == (
        "parcial",
        1,
        3,
    )
    assert primeira["resultado"] is None
    # Supõe o teto por chamada para a próxima parte.
    assert primeira["aguardar_segundos"] == 60
    assert consultar(cliente_com_banco, anexo_id).json() == primeira

    segunda = conferir(cliente_com_banco, anexo_id).json()
    assert (segunda["estado"], segunda["partes_concluidas"]) == ("parcial", 2)
    assert segunda["resultado"] is None

    terceira = conferir(cliente_com_banco, anexo_id).json()
    assert (terceira["estado"], terceira["partes_concluidas"]) == ("concluida", 3)
    assert terceira["aguardar_segundos"] == 0
    situacoes = {i["item"]: i["situacao"] for i in terceira["resultado"]["itens"]}
    assert situacoes["valor_total"] == "diverge"

    assert len(downloads) == 3 and len(extrator.base.chamadas) == 3
    assert [parte.paginas for parte in listar_partes(fabrica_teste)] == [[1, 2], [3, 4], [5, 6]]
    assert len({chamada["texto"] for chamada in extrator.base.chamadas}) == 3
    tamanho = calcular_tamanho_parte(FORNECEDOR)
    for chamada in extrator.base.chamadas:
        reserva = calcular_reserva_conferencia(FORNECEDOR, chamada["texto"])
        assert reserva <= limites_ia.TETO_POR_CHAMADA
        assert len(chamada["texto"]) < tamanho + 50


# ---------------------------------------------------------------- recusas e limites


@pytest.mark.parametrize(
    ("conteudo", "trecho"),
    [
        (gerar_pdf([""]), "digitalizado"),
        (cifrar_pdf(PDF_UMA_PARTE), "senha"),
        (b"%PDF-1.4\nlixo", "ler este PDF"),
        (gerar_pdf(["x"] * (texto_pdf.MAXIMO_PAGINAS + 1)), "páginas"),
        (gerar_pdf([texto_de_pagina(300), texto_de_pagina(13_100)]), "página 2"),
        (gerar_pdf([texto_de_pagina(7_000)] * 4), "longo demais"),
        (gerar_pdf([texto_de_pagina(8_000)] * 6), "longo demais"),
    ],
)
def test_recusa_do_documento_nao_gasta_cota(
    cliente_com_banco, abrir, extrator, fabrica_teste, conteudo, trecho
):
    resposta = conferir(cliente_com_banco, abrir(conteudo))

    assert resposta.status_code == 422
    assert trecho in resposta.json()["detail"]
    assert resposta.headers["cache-control"] == "no-store"
    assert extrator.base.chamadas == []
    assert listar_usos(fabrica_teste) == [] and listar_partes(fabrica_teste) == []


def test_falha_no_download(cliente_com_banco, abrir, extrator, armazenamento_falso, fabrica_teste):
    anexo_id = abrir()
    armazenamento_falso.falhar_baixar = True

    assert conferir(cliente_com_banco, anexo_id).status_code == 503
    assert listar_usos(fabrica_teste) == []


def gastar(fabrica, tokens):
    with fabrica() as sessao:
        limites_ia.registrar_uso(sessao, 999, FUNCIONALIDADE_SUGESTAO_PEDIDO, tokens)
        sessao.commit()


def test_sem_nem_a_reserva_minima_nao_baixa(
    cliente_com_banco, abrir, extrator, downloads, fabrica_teste
):
    anexo_id = abrir()
    gastar(fabrica_teste, 7_000)

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == 429
    assert resposta.json()["detail"]["aguardar_segundos"] == 60
    assert resposta.json()["detail"]["mensagem"]
    assert downloads == [] and extrator.base.chamadas == []


def test_parte_grande_que_nao_cabe_agora_nao_e_reivindicada(
    cliente_com_banco, abrir, extrator, downloads, fabrica_teste
):
    anexo_id = abrir(PDF_TRES_PARTES)
    gastar(fabrica_teste, 4_000)

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == 429
    assert len(downloads) == 1 and extrator.base.chamadas == []
    assert listar_partes(fabrica_teste) == []
    assert len(listar_usos(fabrica_teste)) == 1


# ---------------------------------------------------------------- falhas


@pytest.mark.parametrize(
    ("erro", "codigo"),
    [
        (ChaveOuModeloRecusado(codigo_http=401), 503),
        (RespostaInutilizavel(), 502),
        (ProvedorInstavel(classe_erro="TimeoutError"), 503),
        (LimiteDoProvedor(codigo_http=429, aguardar_segundos=7), 429),
    ],
)
def test_falha_nao_grava_e_libera_a_parte(
    cliente_com_banco, abrir, extrator, fabrica_teste, caplog, erro, codigo
):
    anexo_id = abrir()
    extrator.base.erro = erro
    caplog.set_level(logging.DEBUG, logger="app")

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == codigo
    assert resposta.headers["cache-control"] == "no-store"
    if codigo == 429:
        assert resposta.json()["detail"]["aguardar_segundos"] == 7
    else:
        assert "formulário" not in resposta.json()["detail"]
    assert len(extrator.base.chamadas) == 1
    assert listar_partes(fabrica_teste) == []
    assert len(listar_usos(fabrica_teste)) == 1
    assert SENTINELA not in caplog.text + resposta.text


def test_erro_inesperado_depois_da_chamada_tambem_libera(
    cliente_com_banco, abrir, extrator, fabrica_teste, monkeypatch
):
    anexo_id = abrir()

    def travar(*argumentos):
        raise limites_ia.TravaNaoObtida()

    monkeypatch.setattr(conferencia_minuta, "_gravar", travar)

    assert conferir(cliente_com_banco, anexo_id).status_code == 503
    assert listar_partes(fabrica_teste) == []


def test_trava_na_insercao_da_parte_vira_503(
    cliente_com_banco, abrir, extrator, motor_teste, fabrica_teste
):
    class Travada(sqlite3.OperationalError):
        sqlstate = "55P03"

    anexo_id = abrir()

    def travar(_conexao, _cursor, comando, *_resto):
        if comando.startswith("INSERT INTO partes_conferencia"):
            raise Travada("lock timeout")

    event.listen(motor_teste, "before_cursor_execute", travar)
    resposta = conferir(cliente_com_banco, anexo_id)
    event.remove(motor_teste, "before_cursor_execute", travar)

    assert resposta.status_code == 503
    assert extrator.base.chamadas == []
    # A reserva cai junto com a transação.
    assert listar_usos(fabrica_teste) == [] and listar_partes(fabrica_teste) == []


def test_sem_chave_o_get_funciona_e_o_post_so_se_ja_concluida(
    cliente_com_banco, abrir, downloads, fabrica_teste, monkeypatch
):
    # Sem override do provedor: vale a configuração real, sem GROQ_API_KEY.
    monkeypatch.setenv("DATABASE_URL", URL_BANCO_FALSA)
    anexo_id = abrir()

    assert consultar(cliente_com_banco, anexo_id).status_code == 200
    assert conferir(cliente_com_banco, anexo_id).status_code == 503
    assert downloads == [] and listar_usos(fabrica_teste) == []

    inserir_parte(fabrica_teste, anexo_id, extracao=EXTRACAO_VAZIA)
    assert conferir(cliente_com_banco, anexo_id).json()["estado"] == "concluida"


def test_sem_a_linha_de_controle(
    cliente_com_banco, abrir, extrator, downloads, fabrica_teste
):
    anexo_id = abrir()
    with fabrica_teste() as sessao:
        sessao.execute(delete(ControleIA))
        sessao.commit()

    assert consultar(cliente_com_banco, anexo_id).status_code == 200
    assert conferir(cliente_com_banco, anexo_id).status_code == 503
    assert downloads == [] and extrator.base.chamadas == []


# ---------------------------------------------------------------- concorrência


def test_reivindicacao_dupla_nao_chama_duas_vezes(
    cliente_com_banco, abrir, extrator, fabrica_teste, criar_usuario
):
    anexo_id = abrir(PDF_TRES_PARTES)
    juridico = criar_usuario("juridico")
    vistas = []

    def segunda_chamada():
        with fabrica_teste() as sessao:
            usuario = sessao.get(Usuario, juridico.id)
            alvo = conferencia_minuta.buscar_alvo(sessao, anexo_id, usuario)
            vistas.append(
                conferencia_minuta.processar_proxima_parte(
                    sessao, juridico.id, alvo, extrator, None
                )
            )

    extrator.durante_a_chamada = segunda_chamada

    assert conferir(cliente_com_banco, anexo_id).status_code == 200

    [vista] = vistas
    assert vista.estado == "em_andamento"
    assert vista.aguardar_segundos == conferencia_minuta.ESPERA_MAXIMA_EM_ANDAMENTO_SEGUNDOS
    assert len(extrator.base.chamadas) == 1
    assert len(listar_usos(fabrica_teste)) == 1


def test_parte_reivindicada_enquanto_baixava(
    cliente_com_banco, abrir, extrator, armazenamento_falso, fabrica_teste, monkeypatch
):
    anexo_id = abrir(PDF_TRES_PARTES)
    original = armazenamento_falso.baixar

    def baixar(caminho):
        # Outra chamada reivindica a parte 0 de 3 entre o estado e a trava.
        inserir_parte(fabrica_teste, anexo_id, total=3)
        return original(caminho)

    monkeypatch.setattr(armazenamento_falso, "baixar", baixar)

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == 200
    assert resposta.json()["estado"] == "em_andamento"
    assert extrator.base.chamadas == [] and listar_usos(fabrica_teste) == []


def test_indice_e_escolhido_dentro_da_trava(
    cliente_com_banco, abrir, extrator, armazenamento_falso, fabrica_teste, monkeypatch
):
    anexo_id = abrir(PDF_TRES_PARTES)
    original = armazenamento_falso.baixar

    def baixar(caminho):
        inserir_parte(fabrica_teste, anexo_id, total=3, extracao=EXTRACAO_VAZIA)
        return original(caminho)

    monkeypatch.setattr(armazenamento_falso, "baixar", baixar)

    assert conferir(cliente_com_banco, anexo_id).json()["partes_concluidas"] == 2
    assert [parte.indice for parte in listar_partes(fabrica_teste)] == [0, 1]
    assert len(extrator.base.chamadas) == 1


def test_tudo_concluido_enquanto_baixava_nao_reserva(
    cliente_com_banco, abrir, extrator, armazenamento_falso, fabrica_teste, monkeypatch
):
    anexo_id = abrir()
    original = armazenamento_falso.baixar

    def baixar(caminho):
        inserir_parte(fabrica_teste, anexo_id, extracao=EXTRACAO_VAZIA)
        return original(caminho)

    monkeypatch.setattr(armazenamento_falso, "baixar", baixar)

    assert conferir(cliente_com_banco, anexo_id).json()["estado"] == "concluida"
    assert extrator.base.chamadas == [] and listar_usos(fabrica_teste) == []


def test_conflito_de_chave_devolve_o_estado(
    cliente_com_banco, abrir, extrator, fabrica_teste, monkeypatch
):
    anexo_id = abrir(PDF_TRES_PARTES)
    inserir_parte(fabrica_teste, anexo_id, total=3, extracao=EXTRACAO_VAZIA)
    original = conferencia_minuta._ler_linhas
    leituras = []

    def ler(sessao, identificador):
        leituras.append(1)
        # A leitura dentro da trava não vê a linha que já existe.
        return [] if len(leituras) in (2, 3) else original(sessao, identificador)

    monkeypatch.setattr(conferencia_minuta, "_ler_linhas", ler)

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == 200
    assert resposta.json()["partes_concluidas"] == 1
    assert extrator.base.chamadas == [] and listar_usos(fabrica_teste) == []


def test_reivindicacao_expirada_nao_conta_e_e_assumida(
    cliente_com_banco, abrir, extrator, fabrica_teste
):
    anexo_id = abrir()
    inserir_parte(fabrica_teste, anexo_id, ha_segundos=90)

    assert consultar(cliente_com_banco, anexo_id).json()["estado"] == "nao_iniciada"
    # O GET não apaga.
    assert [p.reivindicacao for p in listar_partes(fabrica_teste)] == ["de-outra-chamada"]

    assert conferir(cliente_com_banco, anexo_id).json()["estado"] == "concluida"
    [parte] = listar_partes(fabrica_teste)
    assert parte.reivindicacao != "de-outra-chamada"


def test_reivindicacao_recente_informa_a_espera_que_resta(
    cliente_com_banco, abrir, extrator, fabrica_teste
):
    anexo_id = abrir()
    inserir_parte(fabrica_teste, anexo_id, ha_segundos=86)

    corpo = conferir(cliente_com_banco, anexo_id).json()

    assert (corpo["estado"], corpo["aguardar_segundos"]) == ("em_andamento", 4)
    assert extrator.base.chamadas == []


def test_resposta_tardia_nao_grava_sobre_outra_reivindicacao(
    cliente_com_banco, abrir, extrator, fabrica_teste
):
    anexo_id = abrir()

    def outra_assume():
        with fabrica_teste() as sessao:
            sessao.execute(update(ParteConferencia).values(reivindicacao="de-outra-chamada"))
            sessao.commit()

    extrator.durante_a_chamada = outra_assume

    resposta = conferir(cliente_com_banco, anexo_id)

    assert resposta.status_code == 200
    assert resposta.json()["estado"] == "em_andamento"
    [parte] = listar_partes(fabrica_teste)
    assert (parte.reivindicacao, parte.extracao) == ("de-outra-chamada", None)


def apagar_anexo(fabrica, anexo_id):
    with fabrica() as sessao:
        # O SQLite dos testes não aplica a cascata.
        sessao.execute(delete(ParteConferencia).where(ParteConferencia.anexo_id == anexo_id))
        sessao.execute(delete(Anexo).where(Anexo.id == anexo_id))
        sessao.commit()


def test_anexo_apagado_entre_a_chamada_e_a_gravacao(
    cliente_com_banco, abrir, extrator, fabrica_teste
):
    anexo_id = abrir()
    extrator.durante_a_chamada = lambda: apagar_anexo(fabrica_teste, anexo_id)

    assert conferir(cliente_com_banco, anexo_id).status_code == 404
    assert listar_partes(fabrica_teste) == []


def test_anexo_apagado_enquanto_baixava(
    cliente_com_banco, abrir, extrator, armazenamento_falso, fabrica_teste, monkeypatch
):
    anexo_id = abrir()
    original = armazenamento_falso.baixar

    def baixar(caminho):
        conteudo = original(caminho)
        apagar_anexo(fabrica_teste, anexo_id)
        return conteudo

    monkeypatch.setattr(armazenamento_falso, "baixar", baixar)

    assert conferir(cliente_com_banco, anexo_id).status_code == 404
    assert extrator.base.chamadas == [] and listar_usos(fabrica_teste) == []


@pytest.mark.parametrize(
    "mudanca", [{"assinatura": "antiga"}, {"total": 2}], ids=["assinatura", "total"]
)
def test_linhas_que_nao_valem_mais_sao_refeitas(
    cliente_com_banco, abrir, extrator, fabrica_teste, mudanca
):
    anexo_id = abrir()
    inserir_parte(fabrica_teste, anexo_id, extracao=EXTRACAO_VAZIA, **mudanca)

    estado = consultar(cliente_com_banco, anexo_id).json()["estado"]
    assert estado == ("nao_iniciada" if "assinatura" in mudanca else "parcial")

    corpo = conferir(cliente_com_banco, anexo_id).json()

    assert (corpo["estado"], corpo["partes_total"]) == ("concluida", 1)
    [parte] = listar_partes(fabrica_teste)
    assert parte.reivindicacao != "de-outra-chamada"
    assert len(extrator.base.chamadas) == 1
