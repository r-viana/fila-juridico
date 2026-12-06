import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, delete, event, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.demonstracao import CONTAS_DEMONSTRACAO, SENHA_DEMONSTRACAO
from app.modelos import Anexo, Base, Evento, ParteConferencia, Pedido, Usuario
from app.servicos import restaurar_demonstracao as servico
from app.servicos import validacao_arquivo
from app.servicos.armazenamento import ArmazenamentoNaoConfigurado, ErroArmazenamento
from app.servicos.dados_exemplo import (
    garantir_administrador_inicial,
    garantir_contas_demonstracao,
)
from app.servicos.pdf_exemplo import gerar_pdf_exemplo
from app.servicos.pedidos import anexo_conferivel
from app.servicos.pedidos_exemplo import EXEMPLOS, TITULO_COM_ANEXO, criar_pedidos_exemplo
from app.servicos.senhas import verificar_senha
from conftest import (
    AGORA_FIXO,
    entrar,
    enviar_pedido,
    montar_pedido_valido,
    semear_apresentacao,
)

# cliente_com_banco e armazenamento_falso em todos: nenhum teste deste arquivo pode
# alcançar o banco ou o armazenamento reais.
pytestmark = pytest.mark.usefixtures("cliente_com_banco", "armazenamento_falso", "relogio_fixo")

EMAIL_ADMINISTRADOR = "admin@teste.example.com"


@pytest.fixture
def motor_teste():
    # Substitui a do conftest: sem foreign_keys, usuários apagados cedo demais passariam.
    motor = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    # No evento connect porque, dentro de uma transação, o PRAGMA não tem efeito.
    @event.listens_for(motor, "connect")
    def ligar_chaves_estrangeiras(conexao, _registro):
        conexao.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(motor)
    semear_apresentacao(motor)
    yield motor
    motor.dispose()


def acrescentar_anexo(sessao, armazenamento, pedido, nome):
    caminho = f"pedidos/{nome}.pdf"
    sessao.add(
        Anexo(
            pedido_id=pedido.id,
            evento_id=pedido.eventos[0].id,
            nome_original=f"{nome}.pdf",
            caminho=caminho,
            tipo_mime="application/pdf",
            tamanho_bytes=100,
            enviado_por_id=pedido.solicitante_id,
        )
    )
    armazenamento.objetos[caminho] = b"antigo"
    return caminho


@pytest.fixture
def estado_sujo(fabrica_teste, criar_usuario, inserir_pedido, armazenamento_falso):
    """Demonstração usada: usuários criados, conta alterada, pedidos e anexos a mais.

    Devolve o id do administrador inicial e os caminhos dos 5 objetos antigos.
    """
    with fabrica_teste() as sessao:
        garantir_contas_demonstracao(sessao)
        administrador_id = garantir_administrador_inicial(
            sessao, "Administrador do sistema", EMAIL_ADMINISTRADOR, "senha-do-admin-123"
        ).id
        criar_pedidos_exemplo(sessao)
    # Depois das contas fixas: o SQLite reaproveita ids.
    visitante = criar_usuario("solicitante")
    criar_usuario("administrador")
    pedido_visitante = inserir_pedido(visitante, titulo="Pedido do visitante")
    with fabrica_teste() as sessao:
        pedido = sessao.get(Pedido, pedido_visitante)
        caminhos = [
            acrescentar_anexo(sessao, armazenamento_falso, pedido, f"antigo{numero}")
            for numero in range(5)
        ]
        conta = sessao.scalar(
            select(Usuario).where(Usuario.email == CONTAS_DEMONSTRACAO[1].email)
        )
        conta.ativo = False
        conta.nome = "Nome trocado"
        conta.hash_senha = visitante.hash_senha
        sessao.commit()
    return administrador_id, caminhos


def restaurar(fabrica, usuario_id, armazenamento):
    with fabrica() as sessao:
        return servico.restaurar_demonstracao(sessao, usuario_id, armazenamento)


def contar(fabrica):
    with fabrica() as sessao:
        return {
            modelo.__tablename__: sessao.scalar(select(func.count()).select_from(modelo))
            for modelo in (Usuario, Pedido, Evento, Anexo)
        }


def fotografar_usuarios(fabrica):
    with fabrica() as sessao:
        return {
            usuario.email: (usuario.id, usuario.nome, usuario.hash_senha, usuario.ativo)
            for usuario in sessao.scalars(select(Usuario))
        }


def test_chaves_estrangeiras_estao_ligadas(fabrica_teste, estado_sujo):
    with fabrica_teste() as sessao:
        assert sessao.scalar(text("PRAGMA foreign_keys")) == 1
        with pytest.raises(IntegrityError):
            sessao.execute(delete(Usuario).where(Usuario.protegido.is_(False)))


def test_restaurar_apaga_os_resultados_da_conferencia(
    fabrica_teste, estado_sujo, armazenamento_falso
):
    administrador_id, _ = estado_sujo
    with fabrica_teste() as sessao:
        anexo_id = sessao.scalar(select(Anexo.id).limit(1))
        sessao.add(
            ParteConferencia(
                anexo_id=anexo_id,
                indice=0,
                total=1,
                assinatura="a" * 64,
                paginas=[1],
                paginas_sem_texto=[],
                extracao={"ocorrencias": [], "cnpjs": []},
                reivindicacao="reivindicacao",
                reivindicada_em=datetime(2026, 12, 4, tzinfo=UTC),
                modelo="modelo",
            )
        )
        sessao.commit()

    restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    with fabrica_teste() as sessao:
        assert sessao.scalar(select(func.count()).select_from(ParteConferencia)) == 0


def test_estado_sujo_volta_ao_inicial(fabrica_teste, estado_sujo, armazenamento_falso):
    administrador_id, caminhos_antigos = estado_sujo
    antes = contar(fabrica_teste)
    usuarios_antes = fotografar_usuarios(fabrica_teste)

    resultado = restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert resultado == servico.ResultadoRestauracao(
        pedidos_apagados=antes["pedidos"],
        pedidos_criados=12,
        usuarios_removidos=2,
        objetos_removidos=5,
        objetos_restantes=0,
        pdf_criado=True,
    )
    depois = contar(fabrica_teste)
    # 8 contas de demonstração e o administrador inicial.
    assert (depois["pedidos"], depois["anexos"], depois["usuarios"]) == (12, 1, 9)
    assert sorted(armazenamento_falso.removidos) == sorted(caminhos_antigos)
    assert list(armazenamento_falso.objetos.values()) == [gerar_pdf_exemplo()]

    usuarios_depois = fotografar_usuarios(fabrica_teste)
    # Administrador inicial intocado: id, nome, hash e situação.
    assert usuarios_depois[EMAIL_ADMINISTRADOR] == usuarios_antes[EMAIL_ADMINISTRADOR]
    for conta in CONTAS_DEMONSTRACAO:
        identificador, nome, hash_senha, ativo = usuarios_depois[conta.email]
        assert identificador == usuarios_antes[conta.email][0]
        assert (nome, ativo) == (conta.nome, True)
        assert verificar_senha(SENHA_DEMONSTRACAO, hash_senha)

    with fabrica_teste() as sessao:
        assert all(usuario.protegido for usuario in sessao.scalars(select(Usuario)))
        for pedido in sessao.scalars(select(Pedido)):
            assert pedido.ultimo_evento_visto_id == max(evento.id for evento in pedido.eventos)
        anexo = sessao.scalars(select(Anexo)).one()
        assert anexo.pedido.titulo == TITULO_COM_ANEXO
        assert anexo.caminho == armazenamento_falso.enviados[-1]
        assert "observacoes" not in anexo.pedido.dados
        # O PDF novo precisa ser conferível: tipo MIME e tipo de demanda certos, campo da minuta.
        assert (anexo.tipo_mime, anexo.campo) == ("application/pdf", "minuta")
        assert anexo_conferivel(anexo.pedido.tipo, anexo.tipo_mime)
        titulos = sorted(sessao.scalars(select(Pedido.titulo)))
        assert titulos == sorted(exemplo.titulo for exemplo in EXEMPLOS)


def test_outro_dia_muda_as_datas_e_repetir_nao_duplica(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch
):
    administrador_id, _ = estado_sujo

    def datas_limite():
        with fabrica_teste() as sessao:
            return dict(sessao.execute(select(Pedido.titulo, Pedido.data_limite)).all())

    restaurar(fabrica_teste, administrador_id, armazenamento_falso)
    primeiras = datas_limite()
    monkeypatch.setattr("app.servicos.datas.agora_utc", lambda: AGORA_FIXO + timedelta(days=3))
    segundo = restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert datas_limite() == {
        titulo: data + timedelta(days=3) for titulo, data in primeiras.items()
    }
    assert (segundo.pedidos_apagados, segundo.pedidos_criados) == (12, 12)
    assert contar(fabrica_teste)["pedidos"] == 12
    assert len(armazenamento_falso.objetos) == 1


def test_restaurar_libera_a_cota(
    fabrica_teste, estado_sujo, armazenamento_falso, cliente_com_banco, monkeypatch
):
    administrador_id, _ = estado_sujo
    monkeypatch.setattr(validacao_arquivo, "COTA_TOTAL_BYTES", 10_000)
    with fabrica_teste() as sessao:
        sessao.scalars(select(Anexo)).first().tamanho_bytes = 10_000
        sessao.commit()
    bruno = "bruno.alves@example.com"
    assert entrar(cliente_com_banco, bruno, SENHA_DEMONSTRACAO).status_code == 200
    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 503

    restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert enviar_pedido(cliente_com_banco, montar_pedido_valido()).status_code == 201


def test_sem_o_envio_do_pdf_restaura_sem_anexo(fabrica_teste, estado_sujo, armazenamento_falso):
    administrador_id, caminhos_antigos = estado_sujo
    armazenamento_falso.falhar_enviar = True

    resultado = restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert resultado.pdf_criado is False
    assert resultado.objetos_removidos == len(caminhos_antigos)
    assert contar(fabrica_teste)["pedidos"] == 12
    assert contar(fabrica_teste)["anexos"] == 0
    with fabrica_teste() as sessao:
        pedido = sessao.scalar(select(Pedido).where(Pedido.titulo == TITULO_COM_ANEXO))
        assert "sem anexo" in pedido.dados["observacoes"]


def falhar_ao_gravar_pedidos(sessao, monkeypatch):
    flush_original = sessao.flush

    def flush(*args, **kwargs):
        # Só a gravação dos exemplos falha: os apagamentos já foram executados.
        if any(isinstance(objeto, Pedido) for objeto in sessao.new):
            raise RuntimeError("detalhe interno")
        flush_original(*args, **kwargs)

    monkeypatch.setattr(sessao, "flush", flush)


@pytest.mark.parametrize("rollback_falha", [False, True], ids=["normal", "rollback_falha"])
def test_falha_no_flush_nao_altera_nada(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch, caplog, rollback_falha
):
    administrador_id, caminhos_antigos = estado_sujo
    antes = contar(fabrica_teste)
    usuarios_antes = fotografar_usuarios(fabrica_teste)

    with fabrica_teste() as sessao:
        falhar_ao_gravar_pedidos(sessao, monkeypatch)
        if rollback_falha:
            rollback_original = sessao.rollback
            chamadas = []

            def rollback():
                chamadas.append(1)
                rollback_original()
                # O primeiro é o que libera a conexão; o segundo é o da compensação.
                if len(chamadas) == 2:
                    raise OSError("rollback")

            monkeypatch.setattr(sessao, "rollback", rollback)
        with pytest.raises(servico.FalhaRestauracao):
            servico.restaurar_demonstracao(sessao, administrador_id, armazenamento_falso)

    assert contar(fabrica_teste) == antes
    assert fotografar_usuarios(fabrica_teste) == usuarios_antes
    assert armazenamento_falso.removidos == armazenamento_falso.enviados
    assert sorted(armazenamento_falso.objetos) == sorted(caminhos_antigos)
    registro = caplog.records[-1]
    assert registro.levelno == logging.WARNING
    assert f"usuário {administrador_id}, RuntimeError" in registro.getMessage()
    assert "detalhe interno" not in caplog.text


def test_falha_na_trava_remove_o_pdf_novo(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch
):
    administrador_id, caminhos_antigos = estado_sujo
    antes = contar(fabrica_teste)
    monkeypatch.setattr(servico, "montar_comandos_trava", lambda _sessao: ("COMANDO INVALIDO",))

    with pytest.raises(servico.FalhaRestauracao):
        restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert contar(fabrica_teste) == antes
    assert armazenamento_falso.removidos == armazenamento_falso.enviados
    assert sorted(armazenamento_falso.objetos) == sorted(caminhos_antigos)


def test_falha_no_commit_nao_remove_nenhum_objeto(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch, caplog
):
    administrador_id, caminhos_antigos = estado_sujo

    def commit():
        raise OSError("conexão perdida")

    with fabrica_teste() as sessao:
        monkeypatch.setattr(sessao, "commit", commit)
        with pytest.raises(servico.RestauracaoNaoConfirmada):
            servico.restaurar_demonstracao(sessao, administrador_id, armazenamento_falso)

    assert armazenamento_falso.removidos == []
    assert len(armazenamento_falso.objetos) == len(caminhos_antigos) + 1
    for caminho in caminhos_antigos + armazenamento_falso.enviados:
        assert caminho in caplog.text
    assert "OSError" in caplog.text


def test_para_depois_de_tres_falhas_seguidas(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch, caplog
):
    administrador_id, caminhos_antigos = estado_sujo
    tentativas = []

    def remover(caminho):
        tentativas.append(caminho)
        raise ErroArmazenamento("falha", operacao="remover")

    monkeypatch.setattr(armazenamento_falso, "remover", remover)

    resultado = restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert len(tentativas) == 3
    assert (resultado.objetos_removidos, resultado.objetos_restantes) == (0, 5)
    assert contar(fabrica_teste)["pedidos"] == 12
    for caminho in caminhos_antigos:
        assert caminho in caplog.text


def test_falhas_alternadas_nao_interrompem_a_limpeza(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch
):
    administrador_id, _ = estado_sujo
    tentativas = []

    def remover(caminho):
        tentativas.append(caminho)
        if len(tentativas) % 2:
            raise RuntimeError("falha qualquer")
        return 204

    monkeypatch.setattr(armazenamento_falso, "remover", remover)

    resultado = restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert len(tentativas) == 5
    assert (resultado.objetos_removidos, resultado.objetos_restantes) == (2, 3)


def test_para_quando_o_orcamento_de_tempo_acaba(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch
):
    administrador_id, _ = estado_sujo
    # Início, antes do primeiro objeto e antes do segundo.
    instantes = iter([100.0, 105.0, 121.0])
    monkeypatch.setattr(servico, "monotonic", lambda: next(instantes))

    resultado = restaurar(fabrica_teste, administrador_id, armazenamento_falso)

    assert len(armazenamento_falso.removidos) == 1
    assert (resultado.objetos_removidos, resultado.objetos_restantes) == (1, 4)


def test_um_unico_commit_e_nenhuma_remocao_antes_dele(
    fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch, caplog
):
    administrador_id, _ = estado_sujo
    passos = []
    remover_original = armazenamento_falso.remover

    def remover(caminho):
        passos.append("remover")
        return remover_original(caminho)

    monkeypatch.setattr(armazenamento_falso, "remover", remover)
    with fabrica_teste() as sessao:
        event.listen(sessao, "after_commit", lambda _sessao: passos.append("commit"))
        servico.restaurar_demonstracao(sessao, administrador_id, armazenamento_falso)

    assert passos == ["commit"] + ["remover"] * 5
    assert caplog.records[-1].levelno == logging.WARNING
    assert f"restaurada pelo usuário {administrador_id}" in caplog.records[-1].getMessage()


def test_trava_vem_antes_de_tudo_e_os_apagamentos_seguem_a_ordem(
    motor_teste, fabrica_teste, estado_sujo, armazenamento_falso, monkeypatch
):
    administrador_id, _ = estado_sujo
    comandos_falsos = ("SELECT 'trava-1'", "SELECT 'trava-2'")
    monkeypatch.setattr(servico, "montar_comandos_trava", lambda _sessao: comandos_falsos)
    executados = []

    def registrar(_conexao, _cursor, comando, *_resto):
        executados.append(comando)

    event.listen(motor_teste, "before_cursor_execute", registrar)
    restaurar(fabrica_teste, administrador_id, armazenamento_falso)
    event.remove(motor_teste, "before_cursor_execute", registrar)

    assert tuple(executados[:2]) == comandos_falsos
    apagados = [comando.split()[2] for comando in executados if comando.startswith("DELETE")]
    assert apagados == ["partes_conferencia", "anexos", "eventos", "pedidos", "usuarios"]


def test_comandos_de_trava_no_postgresql():
    # O motor não conecta: o serviço só lê o nome do dialeto.
    motor = create_engine("postgresql+psycopg://u:s@h:6543/postgres")
    with Session(bind=motor) as sessao:
        comandos = servico.montar_comandos_trava(sessao)

    assert comandos == (
        "SET LOCAL lock_timeout = '5s'",
        "SET LOCAL idle_in_transaction_session_timeout = '30s'",
        "LOCK TABLE apresentacao, pedidos, eventos, partes_conferencia, anexos, usuarios "
        "IN EXCLUSIVE MODE",
    )


def test_sem_trava_fora_do_postgresql(sessao_banco):
    assert servico.montar_comandos_trava(sessao_banco) == ()


def test_sem_armazenamento_configurado_nada_muda(fabrica_teste, estado_sujo):
    administrador_id, _ = estado_sujo
    antes = contar(fabrica_teste)

    with pytest.raises(servico.ArmazenamentoAusente):
        restaurar(fabrica_teste, administrador_id, ArmazenamentoNaoConfigurado())

    assert contar(fabrica_teste) == antes
