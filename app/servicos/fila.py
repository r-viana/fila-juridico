from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.esquemas.fila import CartaoFila, ContadoresFila, RespostaFila, SecaoFila
from app.modelos import Evento, Pedido, Usuario
from app.servicos import datas, prioridade
from app.servicos.fluxo import STATUS_ABERTOS
from app.servicos.pedidos import area_solicitante, montar_ajuste, nome_solicitante
from app.tipos_demanda import obter_rotulo_faixa_valor, obter_tipo


EVENTOS_SEM_ANDAMENTO = ("prioridade_ajustada", "comentario")


def _ultima_movimentacao(pedido: Pedido) -> date:
    # Ajustar a prioridade e comentar não são andamento.
    momentos = [
        evento.criado_em
        for evento in pedido.eventos
        if evento.tipo not in EVENTOS_SEM_ANDAMENTO
    ]
    return datas.data_local(max(momentos, default=pedido.criado_em))


def _informacoes_pedidas_em(pedido: Pedido) -> datetime | None:
    if pedido.status != "aguardando_solicitante":
        return None
    # Os eventos vêm em ordem cronológica: vale o pedido de informações mais recente.
    for evento in reversed(pedido.eventos):
        if evento.tipo == "complemento_solicitado":
            return evento.criado_em
    return None


def _avaliar_pedido(pedido: Pedido, hoje: date) -> prioridade.Avaliacao:
    tipo = obter_tipo(pedido.tipo)
    dados = prioridade.DadosPrioridade(
        data_limite=pedido.data_limite,
        tipo_rotulo=tipo.rotulo if tipo is not None else pedido.tipo,
        risco=tipo.risco if tipo is not None else None,
        faixa_valor=pedido.faixa_valor,
        ultima_movimentacao=_ultima_movimentacao(pedido),
        ajuste=pedido.ajuste_prioridade,
    )
    return prioridade.avaliar(dados, hoje)


def _montar_cartao(pedido: Pedido, avaliacao: prioridade.Avaliacao, usuario_id: int) -> CartaoFila:
    tipo = obter_tipo(pedido.tipo)
    return CartaoFila(
        id=pedido.id,
        titulo=pedido.titulo,
        tipo_rotulo=tipo.rotulo if tipo is not None else pedido.tipo,
        status=pedido.status,
        solicitante_nome=nome_solicitante(pedido),
        solicitante_area=area_solicitante(pedido),
        solicitante_empresa=pedido.empresa_informada,
        responsavel_nome=pedido.responsavel.nome if pedido.responsavel is not None else None,
        sou_responsavel=pedido.responsavel_id == usuario_id,
        data_limite=pedido.data_limite,
        dias_para_vencer=avaliacao.dias_para_vencer,
        faixa=avaliacao.faixa,
        vence_na_semana=avaliacao.vence_na_semana,
        prazo_curto=pedido.prazo_curto,
        faixa_valor_rotulo=obter_rotulo_faixa_valor(pedido.faixa_valor),
        pontos=avaliacao.pontos,
        motivos=avaliacao.motivos,
        dias_parado=avaliacao.dias_parado,
        ajuste=montar_ajuste(pedido),
        criado_em=pedido.criado_em,
        informacoes_pedidas_em=_informacoes_pedidas_em(pedido),
        ultimo_evento_id=max((evento.id for evento in pedido.eventos), default=0),
    )


def montar_fila(sessao: Session, usuario: Usuario) -> RespostaFila:
    # "hoje" é calculado uma única vez por requisição.
    hoje = datas.data_local(datas.agora_utc())
    consulta = (
        select(Pedido)
        .where(Pedido.status.in_(STATUS_ABERTOS))
        .options(
            selectinload(Pedido.solicitante),
            selectinload(Pedido.responsavel),
            selectinload(Pedido.eventos).selectinload(Evento.autor),
        )
    )
    avaliados = [(pedido, _avaliar_pedido(pedido, hoje)) for pedido in sessao.scalars(consulta)]

    aguardando = [par for par in avaliados if par[0].status == "aguardando_solicitante"]
    ativos = [par for par in avaliados if par[0].status != "aguardando_solicitante"]
    ativos.sort(
        key=lambda par: prioridade.chave_ordenacao(
            par[1],
            par[0].ajuste_prioridade,
            par[0].data_limite,
            par[0].criado_em,
            par[0].id,
        )
    )
    aguardando.sort(key=lambda par: (par[0].data_limite, par[0].id))

    sem_ajuste = [par for par in ativos if par[0].ajuste_prioridade is None]
    grupos = [
        (
            "priorizados",
            "Priorizados pelo Jurídico",
            [par for par in ativos if par[0].ajuste_prioridade == "topo"],
        ),
        *(
            (
                faixa,
                prioridade.titulo_faixa(faixa),
                [par for par in sem_ajuste if par[1].faixa == faixa],
            )
            for faixa in prioridade.ORDEM_FAIXAS
        ),
        (
            "adiados",
            "Adiados pelo Jurídico",
            [par for par in ativos if par[0].ajuste_prioridade == "fim"],
        ),
        ("aguardando", "Aguardando solicitante", aguardando),
    ]
    secoes = [
        SecaoFila(
            codigo=codigo,
            titulo=titulo,
            pedidos=[_montar_cartao(pedido, avaliacao, usuario.id) for pedido, avaliacao in pares],
        )
        for codigo, titulo, pares in grupos
        if pares
    ]

    recebidos = [par for par in avaliados if par[0].status == "recebida"]
    em_atendimento = [par for par in avaliados if par[0].status != "recebida"]
    contadores = ContadoresFila(
        vencidos=sum(1 for _, avaliacao in ativos if avaliacao.faixa == "vencido"),
        vencem_hoje=sum(1 for _, avaliacao in ativos if avaliacao.faixa == "vence_hoje"),
        vencem_na_semana=sum(1 for _, avaliacao in ativos if avaliacao.vence_na_semana),
        na_fila=len(ativos),
        aguardando=len(aguardando),
        aguardando_vencidos=sum(1 for _, avaliacao in aguardando if avaliacao.faixa == "vencido"),
        recebidos=len(recebidos),
        recebidos_vencidos=sum(1 for _, avaliacao in recebidos if avaliacao.faixa == "vencido"),
        em_atendimento=len(em_atendimento),
        em_atendimento_vencidos=sum(
            1 for _, avaliacao in em_atendimento if avaliacao.faixa == "vencido"
        ),
    )
    return RespostaFila(
        hoje=hoje, contadores=contadores, secoes=secoes, regra=prioridade.descrever_regra()
    )
