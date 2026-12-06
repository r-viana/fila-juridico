"""Restaura a demonstração: apaga os dados criados no uso e recria os exemplos.

Única exceção à regra de eventos append-only. O banco muda em uma só transação; o
armazenamento, que não participa dela, só tem objetos antigos removidos depois do commit.

A demonstração ao vivo é desligada na mesma transação: a conta é desativada e a geração
sobe, o que corta as sessões dela.

Concorrência aceita, sem tratamento especial:
- resposta a complemento em andamento recebe 404, e a compensação dela remove o objeto;
- pedido de conta de demonstração enviado durante o restaurar entra depois dele;
- pedido de um usuário recém-apagado resulta em 500, com o objeto removido pela compensação.

As sequências de id não são reiniciadas: o cookie de sessão guarda só o id, e um id
reaproveitado entregaria a sessão antiga a outra pessoa.
"""

import logging
from dataclasses import dataclass
from time import monotonic

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.demonstracao import SENHA_DEMONSTRACAO
from app.modelos import Anexo, Evento, ParteConferencia, Pedido, Usuario
from app.servicos.apresentacao import desligar_na_restauracao
from app.servicos.armazenamento import (
    Armazenamento,
    ArmazenamentoNaoConfigurado,
    ErroArmazenamento,
    gerar_caminho_objeto,
)
from app.servicos.dados_exemplo import aplicar_contas_demonstracao
from app.servicos.pdf_exemplo import NOME_PDF_EXEMPLO, gerar_pdf_exemplo
from app.servicos.pedidos_exemplo import AnexoEnviado, acrescentar_pedidos_exemplo
from app.servicos.senhas import gerar_hash_senha
from app.servicos.validacao_arquivo import validar_arquivo

# O log usa WARNING também no sucesso: sem configuração de logging, INFO não aparece, e o
# log é o único registro de quem restaurou.
logger = logging.getLogger(__name__)

ORCAMENTO_LIMPEZA_SEGUNDOS = 20
FALHAS_SEGUIDAS_MAXIMAS = 3

# lock_timeout vale para cada espera, ou seja, para cada uma das seis tabelas: o pior
# caso da trava é de cerca de 30 s.
# A ordem das tabelas é a mesma em que as ações escrevem: apresentacao (só nas escritas da
# conta da demonstração ao vivo, sempre antes de tocar em pedidos), depois pedidos (SELECT
# FOR UPDATE ou INSERT) e usuarios por último (checagem de chave estrangeira). Travar usuarios
# antes daria deadlock: o restaurar esperaria por pedidos enquanto uma ação em andamento,
# já com a trava em pedidos, esperaria por usuarios.
# partes_conferencia vem antes de anexos: a reivindicação de uma parte escreve nela e só então
# confere a chave estrangeira.
# EXCLUSIVE deixa as leituras continuarem e faz as escritas esperarem.
COMANDOS_TRAVA_POSTGRESQL = (
    "SET LOCAL lock_timeout = '5s'",
    "SET LOCAL idle_in_transaction_session_timeout = '30s'",
    (
        "LOCK TABLE apresentacao, pedidos, eventos, partes_conferencia, anexos, usuarios "
        "IN EXCLUSIVE MODE"
    ),
)


class ArmazenamentoAusente(Exception):
    pass


class FalhaRestauracao(Exception):
    """Falhou antes do commit: nada mudou no banco."""


class RestauracaoNaoConfirmada(Exception):
    """O commit falhou e não há como saber se o banco o aplicou."""


@dataclass(frozen=True)
class ResultadoRestauracao:
    pedidos_apagados: int
    pedidos_criados: int
    usuarios_removidos: int
    objetos_removidos: int
    objetos_restantes: int
    pdf_criado: bool


def montar_comandos_trava(sessao: Session) -> tuple[str, ...]:
    # O SQLite dos testes não tem LOCK TABLE.
    if sessao.get_bind().dialect.name != "postgresql":
        return ()
    return COMANDOS_TRAVA_POSTGRESQL


def _enviar_pdf_exemplo(armazenamento: Armazenamento) -> AnexoEnviado | None:
    arquivo = validar_arquivo(NOME_PDF_EXEMPLO, gerar_pdf_exemplo())
    caminho = gerar_caminho_objeto(arquivo.extensao)
    try:
        armazenamento.enviar(caminho, arquivo.conteudo, arquivo.tipo_mime)
    except ErroArmazenamento as erro:
        # Um envio sem resposta pode ter chegado ao armazenamento: o caminho fica no log.
        logger.warning(
            "Restaurar sem o PDF de exemplo (%s). Possível objeto órfão: %s",
            type(erro).__name__,
            caminho,
        )
        return None
    return AnexoEnviado(arquivo=arquivo, caminho=caminho)


def _desfazer(sessao: Session) -> None:
    # Nunca troca a exceção original que está subindo.
    try:
        sessao.rollback()
    except Exception as erro_rollback:
        logger.warning("Falha no rollback: %s", type(erro_rollback).__name__)


def _apagar_em_lote(sessao: Session, comando) -> int:
    # Sem sincronizar a sessão: nenhum objeto carregado antes é usado depois.
    return sessao.execute(comando, execution_options={"synchronize_session": False}).rowcount


def _remover_objetos(armazenamento: Armazenamento, caminhos: list[str]) -> tuple[int, int]:
    """Remove o que der dentro do orçamento. Devolve (removidos, restantes)."""
    inicio = monotonic()
    falhas_seguidas = 0
    removidos = 0
    restantes: list[str] = []
    for posicao, caminho in enumerate(caminhos):
        if (
            falhas_seguidas >= FALHAS_SEGUIDAS_MAXIMAS
            or monotonic() - inicio >= ORCAMENTO_LIMPEZA_SEGUNDOS
        ):
            restantes.extend(caminhos[posicao:])
            break
        try:
            armazenamento.remover(caminho)
        except Exception:
            falhas_seguidas += 1
            restantes.append(caminho)
        else:
            falhas_seguidas = 0
            removidos += 1
    if restantes:
        logger.warning("Objetos que sobraram no armazenamento: %s", ", ".join(restantes))
    return removidos, len(restantes)


def restaurar_demonstracao(
    sessao: Session, usuario_id: int, armazenamento: Armazenamento
) -> ResultadoRestauracao:
    """Faz commit e rollback por conta própria; quem chama não pode ter escrita pendente."""
    # Sem armazenamento, o banco seria apagado e todos os objetos ficariam órfãos.
    if isinstance(armazenamento, ArmazenamentoNaoConfigurado):
        logger.warning("Restaurar recusado sem armazenamento (usuário %s)", usuario_id)
        raise ArmazenamentoAusente()

    # Libera a conexão antes do argon2 e do upload (até 15 s). Daqui até a trava, nenhum
    # objeto ORM pode ser tocado, senão uma transação seria aberta antes dela.
    sessao.rollback()
    hash_senha = gerar_hash_senha(SENHA_DEMONSTRACAO)
    anexo = _enviar_pdf_exemplo(armazenamento)

    pedidos_apagados = 0
    usuarios_removidos = 0
    try:
        for comando in montar_comandos_trava(sessao):
            sessao.execute(text(comando))
        # Lidos depois da trava: nenhum anexo nasce entre esta leitura e o apagamento.
        caminhos_antigos = list(sessao.scalars(select(Anexo.caminho)))
        # Explícito, sem depender da cascata: os resultados guardados somem com os anexos.
        _apagar_em_lote(sessao, delete(ParteConferencia))
        _apagar_em_lote(sessao, delete(Anexo))
        _apagar_em_lote(sessao, delete(Evento))
        pedidos_apagados = _apagar_em_lote(sessao, delete(Pedido))
        usuarios_removidos = _apagar_em_lote(
            sessao, delete(Usuario).where(Usuario.protegido.is_(False))
        )
        desligar_na_restauracao(sessao)
        # O administrador inicial não é tocado: as variáveis ADMIN_* não existem na Vercel.
        aplicar_contas_demonstracao(sessao, hash_senha)
        sessao.flush()
        pedidos_criados, _ = acrescentar_pedidos_exemplo(sessao, anexo)
        sessao.flush()
    except Exception as erro:
        # Antes do commit o banco certamente não mudou: só o PDF recém-enviado sobra.
        _desfazer(sessao)
        if anexo is not None:
            try:
                armazenamento.remover(anexo.caminho)
            except Exception:
                logger.warning("Objeto órfão no armazenamento: %s", anexo.caminho)
        logger.warning(
            "Restaurar falhou sem alterar dados (usuário %s, %s; desfeitos: %s pedidos, "
            "%s usuários)",
            usuario_id,
            type(erro).__name__,
            pedidos_apagados,
            usuarios_removidos,
        )
        raise FalhaRestauracao() from None

    try:
        sessao.commit()
    except Exception as erro:
        # Resultado ambíguo: nenhum objeto é removido, nem os antigos nem o novo.
        _desfazer(sessao)
        caminhos = caminhos_antigos + ([anexo.caminho] if anexo is not None else [])
        logger.warning(
            "Restaurar sem confirmação do commit (usuário %s, %s; %s pedidos, %s usuários). "
            "Conferir os objetos: %s",
            usuario_id,
            type(erro).__name__,
            pedidos_apagados,
            usuarios_removidos,
            ", ".join(caminhos),
        )
        raise RestauracaoNaoConfirmada() from None

    objetos_removidos, objetos_restantes = _remover_objetos(armazenamento, caminhos_antigos)
    resultado = ResultadoRestauracao(
        pedidos_apagados=pedidos_apagados,
        pedidos_criados=pedidos_criados,
        usuarios_removidos=usuarios_removidos,
        objetos_removidos=objetos_removidos,
        objetos_restantes=objetos_restantes,
        pdf_criado=anexo is not None,
    )
    logger.warning("Demonstração restaurada pelo usuário %s: %s", usuario_id, resultado)
    return resultado
