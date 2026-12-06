"""Máquina de estados dos pedidos. Funções puras: sem banco, sem relógio e sem rede."""

STATUS_ABERTOS: tuple[str, ...] = ("recebida", "em_analise", "aguardando_solicitante")


def acoes_permitidas(
    status: str, perfil: str, eh_responsavel: bool, *, eh_apresentacao: bool = False
) -> tuple[str, ...]:
    """Ações que o usuário pode fazer agora.

    Para o perfil solicitante, quem chama já garantiu que o pedido é dele: o filtro por
    dono é feito na própria consulta. Concluída e cancelada são finais, sem reabertura.
    A conta da demonstração ao vivo é um solicitante que não cancela.
    """
    if status not in STATUS_ABERTOS:
        return ()
    acoes: list[str] = []
    if perfil == "juridico":
        if status == "recebida":
            acoes.append("assumir")
        elif not eh_responsavel:
            acoes.append("assumir_de_outro")
        if status == "em_analise":
            acoes.extend(("pedir_complemento", "concluir"))
        elif status == "aguardando_solicitante":
            acoes.append("retomar_analise")
        acoes.extend(("cancelar", "ajustar_prioridade", "comentar"))
    elif perfil == "solicitante":
        if status == "aguardando_solicitante":
            acoes.append("responder")
        if not eh_apresentacao:
            acoes.append("cancelar")
        acoes.append("comentar")
    return tuple(acoes)
