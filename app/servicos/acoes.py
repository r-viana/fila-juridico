"""Ações sobre um pedido aberto.

Toda ação relê o pedido com trava, confere a máquina de estados e escreve na mesma
transação. O relógio só é lido depois da trava: assim a linha do tempo fica na ordem em
que as ações realmente aconteceram. Eventos são append-only; a única exceção é o restaurar
da demonstração.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from app.esquemas.acoes import DadosAjustePrioridade, DadosMudancaStatus
from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos import apresentacao, datas, validacao_arquivo
from app.servicos.armazenamento import Armazenamento
from app.servicos.fluxo import acoes_permitidas
from app.servicos.gravacao_anexo import gravar_com_anexo
from app.servicos.pedidos import buscar_pedido, buscar_pedido_permitido
from app.servicos.validacao_pedido import (
    MENSAGEM_CARACTERES_INVALIDOS,
    ArquivoRecebido,
    contem_caractere_nulo,
    contem_substituto_isolado,
)

TAMANHO_MINIMO_MENSAGEM = 10
TAMANHO_MAXIMO_MENSAGEM = 4000
TAMANHO_MAXIMO_MOTIVO_AJUSTE = 1000
TAMANHO_MINIMO_COMENTARIO = 1
# Vale por pedido, somando os dois lados: o histórico é carregado inteiro em cada consulta
# periódica, e as senhas da demonstração são públicas.
MAXIMO_COMENTARIOS_POR_PEDIDO = 100

# status pedido na rota de status -> (ação, tipo do evento, mínimo de caracteres)
MUDANCAS_DE_STATUS: dict[str, tuple[str, str, int]] = {
    "aguardando_solicitante": (
        "pedir_complemento",
        "complemento_solicitado",
        TAMANHO_MINIMO_MENSAGEM,
    ),
    "em_analise": ("retomar_analise", "status_alterado", TAMANHO_MINIMO_MENSAGEM),
    "concluida": ("concluir", "status_alterado", 0),
}


class AcaoNaoPermitida(Exception):
    """A situação atual do pedido não aceita a ação."""


class PermissaoNegada(Exception):
    pass


class LimiteDeComentarios(Exception):
    pass


class EntradaInvalida(Exception):
    def __init__(self, erros: dict[str, str]) -> None:
        super().__init__("Entrada inválida")
        self.erros = erros


def normalizar_texto(texto: str, minimo: int, maximo: int) -> tuple[str, str | None]:
    """Devolve (texto normalizado, mensagem de erro). O tamanho é medido já normalizado."""
    normalizado = texto.replace("\r\n", "\n").strip()
    if contem_caractere_nulo(normalizado) or contem_substituto_isolado(normalizado):
        return normalizado, MENSAGEM_CARACTERES_INVALIDOS
    if len(normalizado) < minimo:
        if minimo == 1:
            return normalizado, "Escreva uma mensagem."
        return normalizado, f"Use pelo menos {minimo} caracteres."
    if len(normalizado) > maximo:
        return normalizado, f"Use no máximo {maximo} caracteres."
    return normalizado, None


def _exigir_texto(texto: str, minimo: int, maximo: int) -> str:
    normalizado, erro = normalizar_texto(texto, minimo, maximo)
    if erro is not None:
        raise EntradaInvalida({"mensagem": erro})
    return normalizado


def _exigir_acao(
    pedido: Pedido, perfil: str, usuario_id: int, acao: str, *, eh_apresentacao: bool = False
) -> None:
    permitidas = acoes_permitidas(
        pedido.status,
        perfil,
        pedido.responsavel_id == usuario_id,
        eh_apresentacao=eh_apresentacao,
    )
    if acao not in permitidas:
        raise AcaoNaoPermitida()


def _registrar_evento(
    pedido: Pedido,
    autor_id: int,
    tipo: str,
    agora: datetime,
    *,
    status_novo: str | None = None,
    mensagem: str | None = None,
    ajuste_novo: str | None = None,
) -> Evento:
    evento = Evento(
        tipo=tipo,
        autor_id=autor_id,
        status_novo=status_novo,
        mensagem=mensagem,
        ajuste_novo=ajuste_novo,
        criado_em=agora,
    )
    pedido.eventos.append(evento)
    if status_novo is not None:
        pedido.status = status_novo
    return evento


def assumir_pedido(sessao: Session, usuario: Usuario, pedido_id: int, de_outro: bool) -> Pedido:
    # Conferido aqui mesmo com a rota protegida: é o que define quem pode ser responsável.
    if usuario.perfil != "juridico" or not usuario.ativo:
        raise PermissaoNegada()
    pedido = buscar_pedido_permitido(sessao, pedido_id, usuario, com_trava=True)
    # Tomar o pedido de outra pessoa só com intenção explícita (de_outro).
    _exigir_acao(pedido, usuario.perfil, usuario.id, "assumir_de_outro" if de_outro else "assumir")
    if not de_outro and pedido.responsavel_id is not None:
        raise AcaoNaoPermitida()

    agora = datas.agora_utc()
    pedido.responsavel_id = usuario.id
    _registrar_evento(pedido, usuario.id, "responsavel_alterado", agora)
    if not de_outro:
        _registrar_evento(pedido, usuario.id, "status_alterado", agora, status_novo="em_analise")
    sessao.commit()
    return pedido


def mudar_status(
    sessao: Session, usuario: Usuario, pedido_id: int, entrada: DadosMudancaStatus
) -> Pedido:
    acao, tipo_evento, minimo = MUDANCAS_DE_STATUS[entrada.status]
    pedido = buscar_pedido_permitido(sessao, pedido_id, usuario, com_trava=True)
    _exigir_acao(pedido, usuario.perfil, usuario.id, acao)
    mensagem = _exigir_texto(entrada.mensagem, minimo, TAMANHO_MAXIMO_MENSAGEM)

    agora = datas.agora_utc()
    _registrar_evento(
        pedido,
        usuario.id,
        tipo_evento,
        agora,
        status_novo=entrada.status,
        mensagem=mensagem or None,
    )
    sessao.commit()
    return pedido


def cancelar_pedido(sessao: Session, usuario: Usuario, pedido_id: int, texto: str) -> Pedido:
    # 403, e não 409: não é a situação do pedido que impede.
    if apresentacao.eh_conta_apresentacao(usuario):
        raise PermissaoNegada()
    pedido = buscar_pedido_permitido(sessao, pedido_id, usuario, com_trava=True)
    _exigir_acao(pedido, usuario.perfil, usuario.id, "cancelar")
    mensagem = _exigir_texto(texto, TAMANHO_MINIMO_MENSAGEM, TAMANHO_MAXIMO_MENSAGEM)

    agora = datas.agora_utc()
    _registrar_evento(
        pedido, usuario.id, "status_alterado", agora, status_novo="cancelada", mensagem=mensagem
    )
    sessao.commit()
    return pedido


def comentar(
    sessao: Session,
    usuario: Usuario,
    pedido_id: int,
    texto: str,
    *,
    geracao: int | None = None,
) -> Pedido:
    usuario_id = usuario.id
    da_apresentacao = apresentacao.eh_conta_apresentacao(usuario)
    if da_apresentacao:
        # Sempre antes da trava do pedido, na mesma ordem do restaurar.
        rodada = apresentacao.travar_rodada(sessao, geracao)
    # A trava do pedido serializa a contagem do limite e mantém os ids de evento do pedido
    # na ordem de gravação, da qual depende a marca de "visto".
    pedido = buscar_pedido_permitido(sessao, pedido_id, usuario, com_trava=True)
    _exigir_acao(
        pedido, usuario.perfil, usuario_id, "comentar", eh_apresentacao=da_apresentacao
    )
    mensagem = _exigir_texto(texto, TAMANHO_MINIMO_COMENTARIO, TAMANHO_MAXIMO_MENSAGEM)
    comentarios = sum(1 for evento in pedido.eventos if evento.tipo == "comentario")
    if comentarios >= MAXIMO_COMENTARIOS_POR_PEDIDO:
        raise LimiteDeComentarios()
    if da_apresentacao:
        apresentacao.conferir_limite_de_comentarios(sessao, rodada, usuario_id)

    _registrar_evento(pedido, usuario.id, "comentario", datas.agora_utc(), mensagem=mensagem)
    sessao.commit()
    return pedido


def ajustar_prioridade(
    sessao: Session, usuario: Usuario, pedido_id: int, entrada: DadosAjustePrioridade
) -> Pedido:
    pedido = buscar_pedido_permitido(sessao, pedido_id, usuario, com_trava=True)
    _exigir_acao(pedido, usuario.perfil, usuario.id, "ajustar_prioridade")
    ajuste = None if entrada.ajuste == "normal" else entrada.ajuste
    if pedido.ajuste_prioridade == ajuste:
        raise AcaoNaoPermitida()
    motivo = _exigir_texto(entrada.motivo, TAMANHO_MINIMO_MENSAGEM, TAMANHO_MAXIMO_MOTIVO_AJUSTE)

    agora = datas.agora_utc()
    pedido.ajuste_prioridade = ajuste
    _registrar_evento(
        pedido,
        usuario.id,
        "prioridade_ajustada",
        agora,
        mensagem=motivo,
        ajuste_novo=entrada.ajuste,
    )
    sessao.commit()
    return pedido


def responder_complemento(
    sessao: Session,
    solicitante: Usuario,
    pedido_id: int,
    resposta: str,
    arquivo: ArquivoRecebido | None,
    armazenamento: Armazenamento,
    *,
    geracao: int | None = None,
) -> Pedido:
    # Guardados antes do rollback de gravar_com_anexo, que expira `solicitante`.
    solicitante_id = solicitante.id
    perfil = solicitante.perfil
    da_apresentacao = apresentacao.eh_conta_apresentacao(solicitante)

    # Primeira conferência, sem trava: evita validar e enviar arquivo à toa.
    pedido = buscar_pedido(
        sessao, pedido_id, solicitante_id=solicitante_id, da_apresentacao=da_apresentacao
    )
    _exigir_acao(pedido, perfil, solicitante_id, "responder", eh_apresentacao=da_apresentacao)

    erros: dict[str, str] = {}
    texto, erro_texto = normalizar_texto(
        resposta, TAMANHO_MINIMO_MENSAGEM, TAMANHO_MAXIMO_MENSAGEM
    )
    if erro_texto is not None:
        erros["mensagem"] = erro_texto
    anexo = None
    if da_apresentacao and arquivo is not None:
        # Recusado antes de examinar o conteúdo: nada chega ao armazenamento.
        erros["arquivo"] = "A apresentação não aceita anexo."
    elif arquivo is not None:
        try:
            anexo = validacao_arquivo.validar_arquivo(arquivo.nome_enviado, arquivo.conteudo)
        except validacao_arquivo.ArquivoInvalido as erro:
            erros["arquivo"] = erro.mensagem
    if erros:
        raise EntradaInvalida(erros)

    def registrar(caminho: str | None) -> Pedido:
        # Releitura com trava: o pedido pode ter sido cancelado ou retomado durante o upload.
        if da_apresentacao:
            apresentacao.travar_rodada(sessao, geracao)
        atual = buscar_pedido(
            sessao,
            pedido_id,
            solicitante_id=solicitante_id,
            com_trava=True,
            da_apresentacao=da_apresentacao,
        )
        _exigir_acao(atual, perfil, solicitante_id, "responder", eh_apresentacao=da_apresentacao)
        agora = datas.agora_utc()
        evento = _registrar_evento(
            atual,
            solicitante_id,
            "complemento_respondido",
            agora,
            status_novo="em_analise",
            mensagem=texto,
        )
        if anexo is not None and caminho is not None:
            novo_anexo = Anexo(
                campo=None,
                nome_original=anexo.nome,
                caminho=caminho,
                tipo_mime=anexo.tipo_mime,
                tamanho_bytes=anexo.tamanho_bytes,
                enviado_por_id=solicitante_id,
                criado_em=agora,
            )
            atual.anexos.append(novo_anexo)
            evento.anexos.append(novo_anexo)
        return atual

    if anexo is None:
        pedido = registrar(None)
        sessao.commit()
        return pedido
    return gravar_com_anexo(sessao, anexo, armazenamento, registrar)
