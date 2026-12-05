import logging
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.esquemas.pedidos import (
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
from app.servicos import datas, validacao_arquivo
from app.servicos.armazenamento import Armazenamento, gerar_caminho_objeto
from app.servicos.validacao_pedido import (
    PRAZO_MAXIMO_DIAS,
    ArquivoRecebido,
    PedidoValidado,
    validar_novo_pedido,
)
from app.tipos_demanda import (
    FAIXAS_VALOR,
    TIPOS_DEMANDA,
    obter_rotulo_faixa_valor,
    obter_tipo,
)

logger = logging.getLogger(__name__)


class CotaArmazenamentoAtingida(Exception):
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


def _desfazer(sessao: Session) -> None:
    # Nunca troca a exceção original que está subindo.
    try:
        sessao.rollback()
    except Exception as erro_rollback:
        logger.warning("Falha no rollback: %s", type(erro_rollback).__name__)


def criar_pedido(
    sessao: Session,
    solicitante: Usuario,
    entrada: DadosNovoPedido,
    arquivo: ArquivoRecebido | None,
    armazenamento: Armazenamento,
) -> Pedido:
    agora = datas.agora_utc()
    validado = validar_novo_pedido(entrada, datas.data_local(agora), arquivo)
    solicitante_id = solicitante.id

    if validado.anexo is None:
        # Sem objeto no Storage: uma falha no commit só sobe.
        pedido = _montar_pedido(validado, solicitante_id, agora, caminho=None)
        sessao.add(pedido)
        sessao.commit()
        return pedido

    anexo = validado.anexo
    usado = sessao.scalar(select(func.coalesce(func.sum(Anexo.tamanho_bytes), 0)))
    if usado + anexo.tamanho_bytes > validacao_arquivo.COTA_TOTAL_BYTES:
        raise CotaArmazenamentoAtingida()

    # Devolve a conexão ao pooler antes do upload (até 15 s): sem isso, a transação aberta
    # por obter_usuario_atual seguraria uma conexão do servidor durante todo o envio.
    # Daqui em diante, `solicitante` está expirado; só solicitante_id é usado.
    sessao.rollback()

    # O objeto é gravado antes da linha: o banco nunca aponta para um objeto inexistente.
    # ErroArmazenamento aqui sobe direto, sem nada gravado no banco.
    caminho = gerar_caminho_objeto(anexo.extensao)
    armazenamento.enviar(caminho, anexo.conteudo, anexo.tipo_mime)

    pedido = _montar_pedido(validado, solicitante_id, agora, caminho=caminho)
    sessao.add(pedido)
    try:
        sessao.flush()
    except Exception:
        # Falha no flush: o banco certamente não gravou nada, então o objeto é removido.
        _desfazer(sessao)
        try:
            armazenamento.remover(caminho)
        except Exception:
            logger.warning("Objeto órfão no armazenamento: %s", caminho)
        raise

    try:
        sessao.commit()
    except Exception:
        # Resultado ambíguo: o servidor pode ter confirmado antes de a conexão cair.
        # Por isso o objeto NÃO é removido; o caminho fica no log.
        _desfazer(sessao)
        logger.warning("Possível objeto órfão no armazenamento: %s", caminho)
        raise
    return pedido


def listar_pedidos_do_solicitante(sessao: Session, solicitante_id: int) -> list[Pedido]:
    consulta = (
        select(Pedido)
        .where(Pedido.solicitante_id == solicitante_id)
        .order_by(Pedido.criado_em.desc(), Pedido.id.desc())
        .options(
            selectinload(Pedido.responsavel),
            selectinload(Pedido.eventos).selectinload(Evento.autor),
            selectinload(Pedido.anexos),
        )
    )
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


def _rotulo_campo_anexo(pedido: Pedido, campo: str | None) -> str | None:
    if campo is None:
        return None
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


def detalhar_pedido(pedido: Pedido) -> PedidoDetalhe:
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
        acao_necessaria=_acao_necessaria(pedido),
        respostas=_montar_respostas(pedido),
        checklist=list(pedido.checklist),
        eventos=[
            EventoPublico(
                tipo=evento.tipo,
                status_novo=evento.status_novo,
                mensagem=evento.mensagem,
                autor_nome=evento.autor.nome,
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
            )
            for anexo in pedido.anexos
        ],
    )


def montar_tipos_publicos(hoje: date) -> RespostaTiposDemanda:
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
                ],
                checklist=[
                    ItemChecklistPublico(codigo=item.codigo, texto=item.texto)
                    for item in tipo.checklist
                ],
            )
            for tipo in TIPOS_DEMANDA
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
    elif usuario.perfil != "juridico":
        raise AnexoNaoEncontrado()
    anexo = sessao.scalar(consulta)
    if anexo is None:
        raise AnexoNaoEncontrado()
    return anexo
