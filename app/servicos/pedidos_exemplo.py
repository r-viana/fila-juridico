"""Pedidos de exemplo para a fila do Jurídico mostrar todas as situações.

Todos os textos são fictícios. As datas são relativas ao dia da execução e envelhecem.
Não há acesso ao Storage: o anexo de exemplo, quando existe, é enviado por quem chama.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.demonstracao import CONTAS_DEMONSTRACAO
from app.modelos import Anexo, Evento, Pedido, Usuario
from app.servicos import datas
from app.servicos.validacao_arquivo import AnexoValidado
from app.tipos_demanda import TipoDemanda, obter_tipo

BRUNO = "bruno.alves@example.com"
DIEGO = "diego.martins@example.com"
FERNANDA = "fernanda.souza@example.com"
GUSTAVO = "gustavo.pereira@example.com"
HELENA = "helena.ribeiro@example.com"
RAFAEL = "rafael.lima@example.com"
CAMILA = "camila.rocha@example.com"

# Pedido do roteiro de conferência depois do deploy: não renomear.
TITULO_ROTEIRO = "Roteiro de conferência: uso de marca em evento"


# Único exemplo que recebe o anexo de demonstração, e o campo "arquivo" correspondente.
TITULO_COM_ANEXO = "Contrato de infraestrutura de dados"
CAMPO_ANEXO_EXEMPLO = "minuta"


class ContasDemonstracaoAusentes(Exception):
    pass


@dataclass(frozen=True)
class AnexoEnviado:
    """Arquivo já validado e gravado no armazenamento."""

    arquivo: AnexoValidado
    caminho: str


@dataclass(frozen=True)
class ExemploPedido:
    titulo: str
    solicitante: str
    tipo: str
    dados: dict[str, str]
    # Distância em dias corridos entre hoje e a data-limite.
    dias_para_vencer: int
    aberto_ha_dias: int
    faixa_valor: str | None = None
    # Só é gravada quando a data-limite fica antes do prazo padrão do tipo.
    justificativa: str = ""
    # recebida, em_analise, aguardando_solicitante ou concluida
    situacao: str = "recebida"
    responsavel: str | None = None
    assumido_ha_dias: int = 0
    # Quando o complemento foi pedido ou o pedido foi concluído.
    movimentado_ha_dias: int = 0
    mensagem: str = ""
    motivo_topo: str = ""
    ajustado_ha_dias: int = 0


def _dados_fornecedor(razao_social: str, objeto: str) -> dict[str, str]:
    return {
        "razao_social": razao_social,
        "cnpj": "12345678000195",
        "objeto": objeto,
        "vigencia": "12 meses",
        "contrato_anterior": "nao",
        "observacoes": "Exemplo sem anexo nos dados de demonstração.",
    }


def _dados_cliente(nome_cliente: str) -> dict[str, str]:
    return {
        "nome_cliente": nome_cliente,
        "tipo_servico": "gestao_patrimonial",
        "condicoes_comerciais": "Taxa anual fictícia, com pagamento trimestral.",
        "assessor": "Assessoria de exemplo",
    }


def _dados_parecer(pergunta: str, decisao: str) -> dict[str, str]:
    return {
        "pergunta": pergunta,
        "contexto": "Situação fictícia criada para demonstrar a fila do Jurídico.",
        "decisao": decisao,
    }


def _dados_societario(tipo_ato: str, descricao: str) -> dict[str, str]:
    return {
        "tipo_ato": tipo_ato,
        "empresa": "Empresa Exemplo Ltda.",
        "descricao": descricao,
        "pessoas": "Administradores da empresa de exemplo",
        "finalidade": "Banco",
    }


EXEMPLOS: tuple[ExemploPedido, ...] = (
    ExemploPedido(
        titulo=TITULO_COM_ANEXO,
        solicitante=BRUNO,
        tipo="contrato_fornecedor",
        dados=_dados_fornecedor(
            "Dados Exemplo Ltda.", "Hospedagem e suporte da infraestrutura de dados."
        ),
        faixa_valor="acima_1_milhao",
        dias_para_vencer=-3,
        aberto_ha_dias=12,
        justificativa="O contrato atual do serviço termina antes do prazo padrão.",
        situacao="em_analise",
        responsavel=RAFAEL,
        assumido_ha_dias=9,
    ),
    ExemploPedido(
        titulo="Consulta sobre guarda de documentos",
        solicitante=DIEGO,
        tipo="parecer",
        dados=_dados_parecer(
            "Por quanto tempo devemos guardar os comprovantes digitalizados?",
            "Descarte do arquivo físico",
        ),
        dias_para_vencer=-1,
        aberto_ha_dias=6,
        justificativa="A mudança do arquivo físico já tem data marcada.",
    ),
    ExemploPedido(
        titulo="Procuração para movimentação bancária",
        solicitante=FERNANDA,
        tipo="societario",
        dados=_dados_societario(
            "procuracao", "Poderes para movimentar a conta de pagamento da folha."
        ),
        dias_para_vencer=0,
        aberto_ha_dias=5,
        justificativa="O banco só aceita a procuração até o fechamento da folha.",
        situacao="em_analise",
        responsavel=CAMILA,
        assumido_ha_dias=2,
    ),
    ExemploPedido(
        titulo="Contrato de gestão da família Exemplo",
        solicitante=GUSTAVO,
        tipo="contrato_cliente",
        dados=_dados_cliente("Família Exemplo"),
        faixa_valor="de_100_mil_a_1_milhao",
        dias_para_vencer=2,
        aberto_ha_dias=5,
    ),
    ExemploPedido(
        titulo="Contrato com o grupo familiar Modelo",
        solicitante=BRUNO,
        tipo="contrato_cliente",
        dados=_dados_cliente("Grupo Familiar Modelo"),
        faixa_valor="acima_1_milhao",
        dias_para_vencer=4,
        aberto_ha_dias=3,
        situacao="em_analise",
        responsavel=RAFAEL,
        assumido_ha_dias=1,
    ),
    ExemploPedido(
        titulo="Consulta sobre política de brindes",
        solicitante=HELENA,
        tipo="parecer",
        dados=_dados_parecer(
            "Há limite de valor para brindes recebidos de fornecedores?",
            "Revisão da política de brindes",
        ),
        dias_para_vencer=7,
        aberto_ha_dias=8,
    ),
    ExemploPedido(
        titulo="Contrato de benefícios para a equipe",
        solicitante=DIEGO,
        tipo="contrato_fornecedor",
        dados=_dados_fornecedor(
            "Benefícios Exemplo S.A.", "Fornecimento de cartão de benefícios para a equipe."
        ),
        faixa_valor="de_100_mil_a_1_milhao",
        dias_para_vencer=12,
        aberto_ha_dias=1,
        motivo_topo="A diretoria precisa desta assinatura antes das demais.",
    ),
    ExemploPedido(
        titulo="Alteração do endereço da sede",
        solicitante=FERNANDA,
        tipo="societario",
        dados=_dados_societario(
            "alteracao_contrato_social", "Atualização do endereço da sede no contrato social."
        ),
        dias_para_vencer=40,
        aberto_ha_dias=2,
    ),
    ExemploPedido(
        titulo="Contrato de auditoria externa",
        solicitante=HELENA,
        tipo="contrato_fornecedor",
        dados=_dados_fornecedor(
            "Auditoria Exemplo Ltda.", "Auditoria externa anual dos controles internos."
        ),
        faixa_valor="ate_100_mil",
        dias_para_vencer=-2,
        aberto_ha_dias=14,
        situacao="aguardando_solicitante",
        responsavel=CAMILA,
        assumido_ha_dias=12,
        movimentado_ha_dias=8,
        mensagem="Envie a proposta comercial assinada pelo fornecedor.",
    ),
    ExemploPedido(
        titulo="Contrato de planejamento da família Amostra",
        solicitante=BRUNO,
        tipo="contrato_cliente",
        dados=_dados_cliente("Família Amostra"),
        faixa_valor="ate_100_mil",
        dias_para_vencer=8,
        aberto_ha_dias=4,
        situacao="aguardando_solicitante",
        responsavel=RAFAEL,
        assumido_ha_dias=3,
        movimentado_ha_dias=2,
        mensagem="Confirme a forma de pagamento aprovada para este cliente.",
    ),
    ExemploPedido(
        titulo="Consulta sobre assinatura eletrônica",
        solicitante=GUSTAVO,
        tipo="parecer",
        dados=_dados_parecer(
            "Podemos usar assinatura eletrônica nos termos internos?",
            "Adoção de assinatura eletrônica",
        ),
        dias_para_vencer=5,
        aberto_ha_dias=11,
        situacao="concluida",
        responsavel=CAMILA,
        assumido_ha_dias=9,
        movimentado_ha_dias=3,
        mensagem="Parecer enviado: a assinatura eletrônica pode ser usada nesses termos.",
    ),
    ExemploPedido(
        titulo=TITULO_ROTEIRO,
        solicitante=BRUNO,
        tipo="parecer",
        dados=_dados_parecer(
            "Podemos usar a marca de um parceiro no material de um evento?",
            "Aprovação do material do evento",
        ),
        dias_para_vencer=14,
        aberto_ha_dias=1,
    ),
)


def _buscar_contas(sessao: Session) -> dict[str, Usuario]:
    perfis_esperados = {conta.email: conta.perfil for conta in CONTAS_DEMONSTRACAO}
    emails = {exemplo.solicitante for exemplo in EXEMPLOS} | {
        exemplo.responsavel for exemplo in EXEMPLOS if exemplo.responsavel is not None
    }
    consulta = select(Usuario).where(Usuario.email.in_(emails))
    contas = {usuario.email: usuario for usuario in sessao.scalars(consulta)}
    for email in emails:
        if email not in contas or contas[email].perfil != perfis_esperados[email]:
            raise ContasDemonstracaoAusentes()
    return contas


def _montar_exemplo(
    exemplo: ExemploPedido,
    tipo: TipoDemanda,
    contas: dict[str, Usuario],
    agora: datetime,
) -> Pedido:
    solicitante_id = contas[exemplo.solicitante].id
    aberto_em = agora - timedelta(days=exemplo.aberto_ha_dias)
    data_limite = datas.data_local(agora) + timedelta(days=exemplo.dias_para_vencer)
    data_padrao = datas.data_local(aberto_em) + timedelta(days=tipo.prazo_padrao_dias)

    pedido = Pedido(
        tipo=exemplo.tipo,
        titulo=exemplo.titulo,
        status=exemplo.situacao,
        solicitante_id=solicitante_id,
        dados=dict(exemplo.dados),
        checklist=[item.texto for item in tipo.checklist],
        faixa_valor=exemplo.faixa_valor,
        data_limite_solicitada=data_limite if data_limite != data_padrao else None,
        justificativa_prazo_curto=exemplo.justificativa if data_limite < data_padrao else None,
        data_limite=data_limite,
        criado_em=aberto_em,
    )

    def acrescentar(autor_id: int, tipo_evento: str, ha_dias: int, **campos: str) -> None:
        pedido.eventos.append(
            Evento(
                tipo=tipo_evento,
                autor_id=autor_id,
                criado_em=agora - timedelta(days=ha_dias),
                **campos,
            )
        )

    acrescentar(solicitante_id, "criado", exemplo.aberto_ha_dias, status_novo="recebida")
    if exemplo.responsavel is not None:
        responsavel_id = contas[exemplo.responsavel].id
        pedido.responsavel_id = responsavel_id
        acrescentar(responsavel_id, "responsavel_alterado", exemplo.assumido_ha_dias)
        acrescentar(
            responsavel_id,
            "status_alterado",
            exemplo.assumido_ha_dias,
            status_novo="em_analise",
        )
        if exemplo.situacao in ("aguardando_solicitante", "concluida"):
            tipo_evento = (
                "complemento_solicitado"
                if exemplo.situacao == "aguardando_solicitante"
                else "status_alterado"
            )
            acrescentar(
                responsavel_id,
                tipo_evento,
                exemplo.movimentado_ha_dias,
                status_novo=exemplo.situacao,
                mensagem=exemplo.mensagem,
            )
    if exemplo.motivo_topo:
        pedido.ajuste_prioridade = "topo"
        acrescentar(
            contas[RAFAEL].id,
            "prioridade_ajustada",
            exemplo.ajustado_ha_dias,
            mensagem=exemplo.motivo_topo,
            ajuste_novo="topo",
        )
    return pedido


def _anexar(pedido: Pedido, anexo: AnexoEnviado) -> None:
    # Cópia: EXEMPLOS não muda. A frase "sem anexo" deixaria de ser verdade neste pedido.
    pedido.dados = {
        codigo: valor for codigo, valor in pedido.dados.items() if codigo != "observacoes"
    }
    evento_criado = pedido.eventos[0]
    pedido.anexos.append(
        Anexo(
            evento=evento_criado,
            campo=CAMPO_ANEXO_EXEMPLO,
            nome_original=anexo.arquivo.nome,
            caminho=anexo.caminho,
            tipo_mime=anexo.arquivo.tipo_mime,
            tamanho_bytes=anexo.arquivo.tamanho_bytes,
            enviado_por_id=pedido.solicitante_id,
            criado_em=evento_criado.criado_em,
        )
    )


def acrescentar_pedidos_exemplo(
    sessao: Session, anexo: AnexoEnviado | None = None
) -> tuple[int, int]:
    """Acrescenta à sessão só o que falta (título e solicitante), sem commit.

    Devolve (criados, pulados).
    """
    contas = _buscar_contas(sessao)
    agora = datas.agora_utc()
    criados: list[Pedido] = []
    pulados = 0
    for exemplo in EXEMPLOS:
        existente = sessao.scalar(
            select(Pedido.id)
            .where(
                Pedido.titulo == exemplo.titulo,
                Pedido.solicitante_id == contas[exemplo.solicitante].id,
            )
            .limit(1)
        )
        if existente is not None:
            pulados += 1
            continue
        tipo = obter_tipo(exemplo.tipo)
        pedido = _montar_exemplo(exemplo, tipo, contas, agora)
        if anexo is not None and exemplo.titulo == TITULO_COM_ANEXO:
            _anexar(pedido, anexo)
        sessao.add(pedido)
        criados.append(pedido)
    # Mesma regra da migração: o exemplo nasce já visto, sem aviso de novidade. O flush
    # (não é commit) é o que dá os ids aos eventos.
    sessao.flush()
    for pedido in criados:
        pedido.ultimo_evento_visto_id = max(evento.id for evento in pedido.eventos)
    return len(criados), pulados


def criar_pedidos_exemplo(sessao: Session) -> tuple[int, int]:
    """Cria só o que falta (título e solicitante); não apaga nem altera nada.

    Devolve (criados, pulados). Um único commit.
    """
    resultado = acrescentar_pedidos_exemplo(sessao)
    sessao.commit()
    return resultado
