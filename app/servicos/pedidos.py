from datetime import date, datetime, timedelta

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.esquemas.pedidos import (
    AjustePublico,
    AnexoPublico,
    CampoPublico,
    DadosNovoPedido,
    EventoPublico,
    FaixaValorPublica,
    ItemChecklistPublico,
    OpcaoPublica,
    PedidoDetalhe,
    RegrasAnexoPublicas,
    RespostaCampo,
    RespostaTiposDemanda,
    TipoDemandaPublico,
)
from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos import apresentacao, datas, validacao_arquivo
from app.servicos.armazenamento import Armazenamento
from app.servicos.fluxo import STATUS_ABERTOS, acoes_permitidas
# CotaArmazenamentoAtingida continua importável deste módulo.
from app.servicos.gravacao_anexo import CotaArmazenamentoAtingida, gravar_com_anexo
from app.servicos.validacao_pedido import (
    PRAZO_MAXIMO_DIAS,
    ArquivoRecebido,
    PedidoValidado,
    tipo_exige_anexo,
    validar_novo_pedido,
)
from app.tipos_demanda import (
    FAIXAS_VALOR,
    TIPOS_DEMANDA,
    obter_rotulo_faixa_valor,
    obter_tipo,
)

# Rótulo do anexo sem campo do tipo, ou seja, o enviado na resposta a um complemento.
ROTULO_ANEXO_COMPLEMENTO = "Complemento"


class PedidoNaoEncontrado(Exception):
    pass


class AnexoNaoEncontrado(Exception):
    pass


def _montar_pedido(
    validado: PedidoValidado,
    solicitante_id: int,
    agora: datetime,
    caminho: str | None,
) -> Pedido:
    pedido = Pedido(
        tipo=validado.tipo,
        titulo=validado.titulo,
        status="recebida",
        solicitante_id=solicitante_id,
        responsavel_id=None,
        dados=validado.dados,
        checklist=validado.checklist,
        faixa_valor=validado.faixa_valor,
        data_limite_solicitada=validado.data_limite_solicitada,
        justificativa_prazo_curto=validado.justificativa_prazo_curto,
        data_limite=validado.data_limite,
        nome_informado=validado.nome_informado,
        empresa_informada=validado.empresa_informada,
        criado_em=agora,
    )
    evento = Evento(
        tipo="criado",
        status_novo="recebida",
        autor_id=solicitante_id,
        criado_em=agora,
    )
    pedido.eventos.append(evento)
    if validado.anexo is not None and caminho is not None:
        tipo = obter_tipo(validado.tipo)
        campo_arquivo = tipo.campo_arquivo if tipo is not None else None
        anexo = Anexo(
            campo=campo_arquivo.codigo if campo_arquivo is not None else None,
            nome_original=validado.anexo.nome,
            caminho=caminho,
            tipo_mime=validado.anexo.tipo_mime,
            tamanho_bytes=validado.anexo.tamanho_bytes,
            enviado_por_id=solicitante_id,
            criado_em=agora,
        )
        pedido.anexos.append(anexo)
        evento.anexos.append(anexo)
    return pedido


def criar_pedido(
    sessao: Session,
    solicitante: Usuario,
    entrada: DadosNovoPedido,
    arquivo: ArquivoRecebido | None,
    armazenamento: Armazenamento,
    *,
    geracao: int | None = None,
) -> Pedido:
    solicitante_id = solicitante.id
    da_apresentacao = apresentacao.eh_conta_apresentacao(solicitante)
    if da_apresentacao:
        # Antes de qualquer escrita em pedidos; o relógio só é lido depois desta trava.
        rodada = apresentacao.travar_rodada(sessao, geracao)
        apresentacao.conferir_limite_de_pedidos(sessao, rodada, solicitante_id)
    agora = datas.agora_utc()
    validado = validar_novo_pedido(
        entrada, datas.data_local(agora), arquivo, da_apresentacao=da_apresentacao
    )

    if validado.anexo is None:
        # Sem objeto no Storage: uma falha no commit só sobe.
        pedido = _montar_pedido(validado, solicitante_id, agora, caminho=None)
        sessao.add(pedido)
        sessao.commit()
        return pedido

    def preparar(caminho: str) -> Pedido:
        pedido = _montar_pedido(validado, solicitante_id, agora, caminho=caminho)
        sessao.add(pedido)
        return pedido

    # gravar_com_anexo faz rollback: daqui em diante, `solicitante` está expirado.
    return gravar_com_anexo(sessao, validado.anexo, armazenamento, preparar)


def listar_pedidos_do_solicitante(sessao: Session, solicitante: Usuario) -> list[Pedido]:
    consulta = (
        select(Pedido)
        .where(Pedido.solicitante_id == solicitante.id)
        .order_by(Pedido.criado_em.desc(), Pedido.id.desc())
        .options(
            selectinload(Pedido.solicitante),
            selectinload(Pedido.responsavel),
            selectinload(Pedido.eventos).selectinload(Evento.autor),
            selectinload(Pedido.anexos),
        )
    )
    if apresentacao.eh_conta_apresentacao(solicitante):
        consulta = apresentacao.filtrar_rodada_atual(consulta)
    return list(sessao.scalars(consulta))


def _montar_respostas(pedido: Pedido) -> list[RespostaCampo]:
    tipo = obter_tipo(pedido.tipo)
    respostas: list[RespostaCampo] = []
    usados: set[str] = set()
    if tipo is not None:
        for campo in tipo.campos:
            if campo.tipo == "arquivo" or campo.codigo not in pedido.dados:
                continue
            valor = str(pedido.dados[campo.codigo])
            if campo.tipo == "selecao":
                for opcao in campo.opcoes:
                    if opcao.codigo == valor:
                        valor = opcao.rotulo
                        break
            respostas.append(RespostaCampo(rotulo=campo.rotulo, valor=valor))
            usados.add(campo.codigo)
    # Chaves que não existem mais na configuração vão no fim, com o código como rótulo.
    for codigo, valor in pedido.dados.items():
        if codigo not in usados:
            respostas.append(RespostaCampo(rotulo=codigo, valor=str(valor)))
    return respostas


def _rotulo_campo_anexo(pedido: Pedido, campo: str | None) -> str:
    if campo is None:
        return ROTULO_ANEXO_COMPLEMENTO
    tipo = obter_tipo(pedido.tipo)
    if tipo is not None:
        for campo_tipo in tipo.campos:
            if campo_tipo.codigo == campo:
                return campo_tipo.rotulo
    return campo


def _acao_necessaria(pedido: Pedido) -> str | None:
    if pedido.status != "aguardando_solicitante":
        return None
    for evento in reversed(pedido.eventos):
        if evento.tipo == "complemento_solicitado":
            return evento.mensagem
    return None


def montar_ajuste(pedido: Pedido) -> AjustePublico | None:
    # Em pedido encerrado o ajuste não vale mais; o histórico continua nos eventos.
    if pedido.ajuste_prioridade is None or pedido.status not in STATUS_ABERTOS:
        return None
    for evento in reversed(pedido.eventos):
        if evento.tipo == "prioridade_ajustada":
            return AjustePublico(
                ajuste=pedido.ajuste_prioridade,
                motivo=evento.mensagem or "",
                autor_nome=evento.autor.nome,
                criado_em=evento.criado_em,
            )
    return None


def nome_solicitante(pedido: Pedido) -> str:
    # Na demonstração ao vivo a conta é compartilhada: vale o nome informado no pedido.
    return pedido.nome_informado or pedido.solicitante.nome


def area_solicitante(pedido: Pedido) -> str | None:
    return None if pedido.nome_informado else pedido.solicitante.area


def _nome_autor(pedido: Pedido, evento: Evento) -> str:
    if evento.autor_id == pedido.solicitante_id:
        return nome_solicitante(pedido)
    return evento.autor.nome


def _tem_novidade(pedido: Pedido, quem_ve: Usuario) -> bool:
    if pedido.solicitante_id != quem_ve.id:
        return False
    visto = pedido.ultimo_evento_visto_id or 0
    return any(evento.autor_id != quem_ve.id and evento.id > visto for evento in pedido.eventos)


def anexo_conferivel(codigo_tipo: str, tipo_mime: str) -> bool:
    """PDF de um tipo de demanda que tem conferência de minuta."""
    tipo = obter_tipo(codigo_tipo)
    return (
        tipo is not None
        and bool(tipo.parte_conferencia)
        and tipo_mime == validacao_arquivo.TIPO_MIME_PDF
    )


def detalhar_pedido(pedido: Pedido, quem_ve: Usuario) -> PedidoDetalhe:
    tipo = obter_tipo(pedido.tipo)
    return PedidoDetalhe(
        id=pedido.id,
        tipo=pedido.tipo,
        tipo_rotulo=tipo.rotulo if tipo is not None else pedido.tipo,
        titulo=pedido.titulo,
        status=pedido.status,
        criado_em=pedido.criado_em,
        data_limite=pedido.data_limite,
        data_limite_solicitada=pedido.data_limite_solicitada,
        prazo_curto=pedido.prazo_curto,
        justificativa_prazo_curto=pedido.justificativa_prazo_curto,
        faixa_valor_rotulo=obter_rotulo_faixa_valor(pedido.faixa_valor),
        responsavel_nome=pedido.responsavel.nome if pedido.responsavel is not None else None,
        solicitante_nome=nome_solicitante(pedido),
        solicitante_area=area_solicitante(pedido),
        solicitante_empresa=pedido.empresa_informada,
        ajuste=montar_ajuste(pedido),
        acoes=list(
            acoes_permitidas(
                pedido.status,
                quem_ve.perfil,
                pedido.responsavel_id == quem_ve.id,
                eh_apresentacao=apresentacao.eh_conta_apresentacao(quem_ve),
            )
        ),
        acao_necessaria=_acao_necessaria(pedido),
        respostas=_montar_respostas(pedido),
        checklist=list(pedido.checklist),
        eventos=[
            EventoPublico(
                tipo=evento.tipo,
                status_novo=evento.status_novo,
                mensagem=evento.mensagem,
                ajuste_novo=evento.ajuste_novo,
                autor_nome=_nome_autor(pedido, evento),
                criado_em=evento.criado_em,
            )
            for evento in pedido.eventos
        ],
        anexos=[
            AnexoPublico(
                id=anexo.id,
                campo_rotulo=_rotulo_campo_anexo(pedido, anexo.campo),
                nome=anexo.nome_original,
                tamanho_bytes=anexo.tamanho_bytes,
                conferivel=quem_ve.perfil == "juridico"
                and anexo_conferivel(pedido.tipo, anexo.tipo_mime),
            )
            for anexo in pedido.anexos
        ],
        ultimo_evento_id=max((evento.id for evento in pedido.eventos), default=0),
        novidade=_tem_novidade(pedido, quem_ve),
    )


def marcar_visto(
    sessao: Session,
    solicitante: Usuario,
    pedido_id: int,
    ultimo_evento_id: int,
    *,
    geracao: int | None = None,
) -> None:
    """Grava max(atual, min(enviado, último do pedido)) em um único UPDATE.

    Assim a marca nunca anda para trás (aba atrasada) nem passa do que existe, e não há
    leitura separada da escrita. CASE no lugar de greatest/least, que o SQLite não tem.
    """
    solicitante_id = solicitante.id
    da_apresentacao = apresentacao.eh_conta_apresentacao(solicitante)
    if da_apresentacao:
        apresentacao.travar_rodada(sessao, geracao)
    ultimo = (
        select(func.coalesce(func.max(Evento.id), 0))
        .where(Evento.pedido_id == Pedido.id)
        .correlate(Pedido)
        .scalar_subquery()
    )
    limite = case((ultimo < ultimo_evento_id, ultimo), else_=ultimo_evento_id)
    atual = func.coalesce(Pedido.ultimo_evento_visto_id, 0)
    comando = (
        update(Pedido)
        .where(Pedido.id == pedido_id, Pedido.solicitante_id == solicitante_id)
        .values(ultimo_evento_visto_id=case((atual > limite, atual), else_=limite))
    )
    if da_apresentacao:
        comando = apresentacao.filtrar_rodada_atual(comando)
    resultado = sessao.execute(comando, execution_options={"synchronize_session": False})
    if resultado.rowcount == 0:
        raise PedidoNaoEncontrado()
    sessao.commit()


def montar_tipos_publicos(hoje: date, *, sem_anexo: bool = False) -> RespostaTiposDemanda:
    """Com sem_anexo (demonstração ao vivo), somem os tipos que exigem arquivo e os campos
    de arquivo opcionais dos demais.
    """
    return RespostaTiposDemanda(
        hoje=hoje,
        data_limite_maxima=hoje + timedelta(days=PRAZO_MAXIMO_DIAS),
        faixas_valor=[
            FaixaValorPublica(codigo=faixa.codigo, rotulo=faixa.rotulo) for faixa in FAIXAS_VALOR
        ],
        tipos=[
            TipoDemandaPublico(
                codigo=tipo.codigo,
                rotulo=tipo.rotulo,
                descricao=tipo.descricao,
                prazo_padrao_dias=tipo.prazo_padrao_dias,
                data_limite_padrao=hoje + timedelta(days=tipo.prazo_padrao_dias),
                rotulo_data_limite=tipo.rotulo_data_limite,
                usa_faixa_valor=tipo.usa_faixa_valor,
                rotulo_faixa_valor=tipo.rotulo_faixa_valor,
                conferencia_por_ia=bool(tipo.parte_conferencia),
                campos=[
                    CampoPublico(
                        codigo=campo.codigo,
                        rotulo=campo.rotulo,
                        tipo=campo.tipo,
                        obrigatorio=campo.obrigatorio,
                        ajuda=campo.ajuda,
                        opcoes=[
                            OpcaoPublica(codigo=opcao.codigo, rotulo=opcao.rotulo)
                            for opcao in campo.opcoes
                        ],
                    )
                    for campo in tipo.campos
                    if not (sem_anexo and campo.tipo == "arquivo")
                ],
                checklist=[
                    ItemChecklistPublico(codigo=item.codigo, texto=item.texto)
                    for item in tipo.checklist
                ],
            )
            for tipo in TIPOS_DEMANDA
            if not (sem_anexo and tipo_exige_anexo(tipo))
        ],
        anexo=RegrasAnexoPublicas(
            limite_bytes=validacao_arquivo.LIMITE_BYTES_ANEXO,
            extensoes=["." + extensao for extensao in validacao_arquivo.TIPOS_ARQUIVO_PERMITIDOS],
        ),
    )


def buscar_anexo_permitido(sessao: Session, anexo_id: int, usuario: Usuario) -> Anexo:
    consulta = select(Anexo).where(Anexo.id == anexo_id)
    if usuario.perfil == "solicitante":
        # Filtro na própria consulta: o solicitante só alcança anexos dos seus pedidos.
        consulta = consulta.join(Pedido, Anexo.pedido_id == Pedido.id).where(
            Pedido.solicitante_id == usuario.id
        )
        if apresentacao.eh_conta_apresentacao(usuario):
            consulta = apresentacao.filtrar_rodada_atual(consulta)
    elif usuario.perfil != "juridico":
        raise AnexoNaoEncontrado()
    anexo = sessao.scalar(consulta)
    if anexo is None:
        raise AnexoNaoEncontrado()
    return anexo


def buscar_pedido(
    sessao: Session,
    pedido_id: int,
    *,
    solicitante_id: int | None = None,
    com_trava: bool = False,
    da_apresentacao: bool = False,
) -> Pedido:
    """Com solicitante_id, só alcança pedidos dele (filtro na própria consulta).

    com_trava: SELECT ... FOR UPDATE com populate_existing, para a conferência da máquina
    de estados e a escrita acontecerem na mesma transação, sobre o estado atual.
    """
    consulta = select(Pedido).where(Pedido.id == pedido_id)
    if solicitante_id is not None:
        consulta = consulta.where(Pedido.solicitante_id == solicitante_id)
    if da_apresentacao:
        consulta = apresentacao.filtrar_rodada_atual(consulta)
    if com_trava:
        # As coleções já vêm carregadas: acrescentar evento e anexo depois não dispara
        # consulta nem autoflush no meio da escrita.
        consulta = (
            consulta.options(selectinload(Pedido.eventos), selectinload(Pedido.anexos))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    pedido = sessao.scalar(consulta)
    if pedido is None:
        raise PedidoNaoEncontrado()
    return pedido


def buscar_pedido_permitido(
    sessao: Session, pedido_id: int, usuario: Usuario, *, com_trava: bool = False
) -> Pedido:
    if usuario.perfil == "solicitante":
        return buscar_pedido(
            sessao,
            pedido_id,
            solicitante_id=usuario.id,
            com_trava=com_trava,
            da_apresentacao=apresentacao.eh_conta_apresentacao(usuario),
        )
    if usuario.perfil == "juridico":
        return buscar_pedido(sessao, pedido_id, com_trava=com_trava)
    raise PedidoNaoEncontrado()
