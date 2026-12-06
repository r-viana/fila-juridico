from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.banco import obter_sessao
from app.esquemas.ia import DadosSugestaoPedido, SituacaoIA, SugestaoPedido
from app.modelos import Usuario
from app.rotas.dependencias import exigir_perfil, exigir_solicitante, verificar_cabecalho_app
from app.servicos import datas, limites_ia, sugestao_pedido
from app.servicos.apresentacao import eh_conta_apresentacao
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

roteador = APIRouter(prefix="/api", tags=["ia"])

LIMITE_BYTES_CORPO_SUGESTAO = 40_000
SEM_CACHE = {"Cache-Control": "no-store"}

MENSAGEM_IA_INDISPONIVEL = "A IA está indisponível. Preencha o formulário normalmente."
MENSAGEM_IA_OCUPADA = "A IA está ocupada. Tente de novo em instantes."
MENSAGEM_LIMITE_IA = "Limite de uso da IA atingido."
MENSAGEM_CONTEUDO_GRANDE = "O texto é grande demais para a IA. Preencha o formulário."
MENSAGEM_PROVEDOR_INSTAVEL = "A IA não respondeu. Você pode tentar de novo."
MENSAGEM_FALHA_IA = "A IA não conseguiu analisar este conteúdo. Preencha o formulário."
MENSAGEM_TEXTO_RECUSADO = "Confira o texto colado."


def _falha(codigo: int, detalhe: object) -> HTTPException:
    return HTTPException(status_code=codigo, detail=detalhe, headers=SEM_CACHE)


def _falha_de_limite(aguardar_segundos: int) -> HTTPException:
    # A espera vai no corpo: chamarApi, no front, não expõe cabeçalhos.
    return _falha(429, {"mensagem": MENSAGEM_LIMITE_IA, "aguardar_segundos": aguardar_segundos})


@contextmanager
def _traduzir_erros_ia() -> Iterator[None]:
    try:
        yield
    except limites_ia.LimiteExcedido as erro:
        raise _falha_de_limite(erro.aguardar_segundos) from None
    except LimiteDoProvedor as erro:
        raise _falha_de_limite(erro.aguardar_segundos) from None
    except (IANaoConfigurada, ChaveOuModeloRecusado, limites_ia.IAFechada):
        raise _falha(503, MENSAGEM_IA_INDISPONIVEL) from None
    except limites_ia.TravaNaoObtida:
        raise _falha(503, MENSAGEM_IA_OCUPADA) from None
    except ConteudoGrandeDemais:
        raise _falha(413, MENSAGEM_CONTEUDO_GRANDE) from None
    except ProvedorInstavel:
        raise _falha(503, MENSAGEM_PROVEDOR_INSTAVEL) from None
    # Esquema recusado e resposta cortada ou inválida: repetir não adianta.
    except ErroIA:
        raise _falha(502, MENSAGEM_FALHA_IA) from None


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
