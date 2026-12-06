from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.ia import (
    ConferenciaPublica,
    DadosSugestaoPedido,
    SituacaoIA,
    SugestaoPedido,
)
from app.modelos import Usuario
from app.rotas.dependencias import (
    Identificador,
    exigir_perfil,
    exigir_solicitante,
    verificar_cabecalho_app,
)
from app.servicos import conferencia_minuta, datas, limites_ia, sugestao_pedido
from app.servicos.apresentacao import eh_conta_apresentacao
from app.servicos.armazenamento import Armazenamento, ErroArmazenamento, obter_armazenamento
from app.servicos.pedidos import AnexoNaoEncontrado
from app.servicos.provedor_ia import (
    ChaveOuModeloRecusado,
    ConteudoGrandeDemais,
    ErroIA,
    IANaoConfigurada,
    LimiteDoProvedor,
    ProvedorIA,
    ProvedorInstavel,
    obter_provedor_ia,
)
from app.servicos.texto_pdf import DocumentoRecusado

roteador = APIRouter(prefix="/api", tags=["ia"])

LIMITE_BYTES_CORPO_SUGESTAO = 40_000
# A conferência não recebe corpo, e o FastAPI só aplica o limite ao corpo que lê: um corpo
# enviado aqui é ignorado sem ser carregado.
LIMITE_BYTES_CORPO_CONFERENCIA = 1_000
SEM_CACHE = {"Cache-Control": "no-store"}

MENSAGEM_IA_INDISPONIVEL = "A IA está indisponível. Preencha o formulário normalmente."
MENSAGEM_IA_OCUPADA = "A IA está ocupada. Tente de novo em instantes."
MENSAGEM_LIMITE_IA = "Limite de uso da IA atingido."
MENSAGEM_CONTEUDO_GRANDE = "O texto é grande demais para a IA. Preencha o formulário."
MENSAGEM_PROVEDOR_INSTAVEL = "A IA não respondeu. Você pode tentar de novo."
MENSAGEM_FALHA_IA = "A IA não conseguiu analisar este conteúdo. Preencha o formulário."
MENSAGEM_TEXTO_RECUSADO = "Confira o texto colado."
MENSAGEM_CONFERENCIA_INDISPONIVEL = "A IA está indisponível. Confira o documento manualmente."
MENSAGEM_CONFERENCIA_GRANDE = (
    "O documento é grande demais para a IA. Confira o documento manualmente."
)
MENSAGEM_FALHA_CONFERENCIA = (
    "A IA não conseguiu analisar este documento. Confira o documento manualmente."
)
MENSAGEM_ANEXO_NAO_ENCONTRADO = "Anexo não encontrado."
MENSAGEM_ANEXO_NAO_CONFERIVEL = "Este anexo não pode ser conferido."
MENSAGEM_FALHA_DOWNLOAD = "Não foi possível baixar o anexo agora."


@dataclass(frozen=True)
class MensagensIA:
    """O que muda entre as funcionalidades na tradução dos erros."""

    indisponivel: str
    grande: str
    falha: str


MENSAGENS_SUGESTAO = MensagensIA(
    MENSAGEM_IA_INDISPONIVEL, MENSAGEM_CONTEUDO_GRANDE, MENSAGEM_FALHA_IA
)
MENSAGENS_CONFERENCIA = MensagensIA(
    MENSAGEM_CONFERENCIA_INDISPONIVEL, MENSAGEM_CONFERENCIA_GRANDE, MENSAGEM_FALHA_CONFERENCIA
)


def _falha(codigo: int, detalhe: object) -> HTTPException:
    return HTTPException(status_code=codigo, detail=detalhe, headers=SEM_CACHE)


def _falha_de_limite(aguardar_segundos: int) -> HTTPException:
    # A espera vai no corpo: chamarApi, no front, não expõe cabeçalhos.
    return _falha(429, {"mensagem": MENSAGEM_LIMITE_IA, "aguardar_segundos": aguardar_segundos})


@contextmanager
def _traduzir_erros_ia(mensagens: MensagensIA = MENSAGENS_SUGESTAO) -> Iterator[None]:
    try:
        yield
    except limites_ia.LimiteExcedido as erro:
        raise _falha_de_limite(erro.aguardar_segundos) from None
    except LimiteDoProvedor as erro:
        raise _falha_de_limite(erro.aguardar_segundos) from None
    except (IANaoConfigurada, ChaveOuModeloRecusado, limites_ia.IAFechada):
        raise _falha(503, mensagens.indisponivel) from None
    except limites_ia.TravaNaoObtida:
        raise _falha(503, MENSAGEM_IA_OCUPADA) from None
    except ConteudoGrandeDemais:
        raise _falha(413, mensagens.grande) from None
    except ProvedorInstavel:
        raise _falha(503, MENSAGEM_PROVEDOR_INSTAVEL) from None
    # Esquema recusado e resposta cortada ou inválida: repetir não adianta.
    except ErroIA:
        raise _falha(502, mensagens.falha) from None


def exigir_solicitante_com_ia(
    usuario: Annotated[Usuario, Depends(exigir_solicitante)],
) -> Usuario:
    # Dependência, e não teste no corpo da rota: a recusa vem antes da validação da entrada.
    if eh_conta_apresentacao(usuario):
        raise HTTPException(status_code=403, detail="Você não tem permissão para esta ação.")
    return usuario


@roteador.get("/ia/situacao", response_model=SituacaoIA)
def consultar_situacao(
    usuario: Annotated[Usuario, Depends(exigir_perfil("solicitante", "juridico"))],
    sessao: Annotated[Session, Depends(obter_sessao)],
    provedor: Annotated[ProvedorIA, Depends(obter_provedor_ia)],
) -> SituacaoIA:
    # A conta do QR é a entrada sem senha: nunca usa IA.
    disponivel = (
        not eh_conta_apresentacao(usuario)
        and provedor.disponivel
        and limites_ia.ia_aberta(sessao)
    )
    return SituacaoIA(disponivel=disponivel)


@roteador.post(
    "/ia/sugestao-pedido",
    response_model=SugestaoPedido,
    max_body_size=LIMITE_BYTES_CORPO_SUGESTAO,
)
def sugerir_preenchimento(
    resposta: Response,
    solicitante: Annotated[Usuario, Depends(exigir_solicitante_com_ia)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    provedor: Annotated[ProvedorIA, Depends(obter_provedor_ia)],
    entrada: DadosSugestaoPedido,
) -> SugestaoPedido:
    resposta.headers.update(SEM_CACHE)
    hoje = datas.data_local(datas.agora_utc())
    try:
        with _traduzir_erros_ia():
            return sugestao_pedido.sugerir_pedido(
                sessao, solicitante.id, entrada.texto, provedor, hoje
            )
    except sugestao_pedido.TextoColadoInvalido as erro:
        raise _falha(
            422, {"mensagem": MENSAGEM_TEXTO_RECUSADO, "erros": {"texto": erro.mensagem}}
        ) from None


# ---------------------------------------------------------------- conferência da minuta

exigir_juridico = exigir_perfil("juridico")


@contextmanager
def _traduzir_erros_anexo() -> Iterator[None]:
    try:
        yield
    except AnexoNaoEncontrado:
        raise _falha(404, MENSAGEM_ANEXO_NAO_ENCONTRADO) from None
    except conferencia_minuta.AnexoNaoConferivel:
        raise _falha(422, MENSAGEM_ANEXO_NAO_CONFERIVEL) from None
    except DocumentoRecusado as erro:
        raise _falha(422, erro.mensagem) from None
    except ErroArmazenamento:
        raise _falha(503, MENSAGEM_FALHA_DOWNLOAD) from None


# GET sem efeito colateral: não baixa o PDF, não gasta cota e funciona sem a chave da IA.
@roteador.get("/anexos/{anexo_id}/conferencia", response_model=ConferenciaPublica)
def consultar_conferencia(
    anexo_id: Identificador,
    resposta: Response,
    usuario: Annotated[Usuario, Depends(exigir_juridico)],
    sessao: Annotated[Session, Depends(obter_sessao)],
) -> ConferenciaPublica:
    resposta.headers.update(SEM_CACHE)
    with _traduzir_erros_anexo():
        alvo = conferencia_minuta.buscar_alvo(sessao, anexo_id, usuario)
        return conferencia_minuta.consultar_conferencia(sessao, usuario.id, alvo)


# Processa a próxima parte pendente: o cliente não escolhe qual.
@roteador.post(
    "/anexos/{anexo_id}/conferencia",
    response_model=ConferenciaPublica,
    max_body_size=LIMITE_BYTES_CORPO_CONFERENCIA,
)
def conferir_proxima_parte(
    anexo_id: Identificador,
    resposta: Response,
    usuario: Annotated[Usuario, Depends(exigir_juridico)],
    _cabecalho: Annotated[None, Depends(verificar_cabecalho_app)],
    sessao: Annotated[Session, Depends(obter_sessao)],
    provedor: Annotated[ProvedorIA, Depends(obter_provedor_ia)],
    armazenamento: Annotated[Armazenamento, Depends(obter_armazenamento)],
) -> ConferenciaPublica:
    resposta.headers.update(SEM_CACHE)
    # Lido antes dos rollbacks do serviço, que expiram o objeto.
    usuario_id = usuario.id
    with _traduzir_erros_anexo(), _traduzir_erros_ia(MENSAGENS_CONFERENCIA):
        alvo = conferencia_minuta.buscar_alvo(sessao, anexo_id, usuario)
        return conferencia_minuta.processar_proxima_parte(
            sessao, usuario_id, alvo, provedor, armazenamento
        )
