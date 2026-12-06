"""Demonstração ao vivo: uma conta de solicitante compartilhada, que entra por QR code.

É a única entrada sem senha do sistema, por isso tudo é fechado por padrão. A conta é
reconhecida por uma função só (eh_conta_apresentacao) e:
- a sessão exige a apresentação ligada, a mesma geração no cookie e no máximo 3 horas;
- toda escrita relê esse estado com trava (travar_rodada), antes de tocar em pedidos;
- ela cria, vê, comenta e responde em texto; não cancela nem anexa;
- só enxerga os pedidos da rodada atual.

Funções que escrevem a linha da apresentação fazem commit por conta própria.
"""

import secrets
from io import BytesIO

import segno
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.modelos import Apresentacao, Evento, Pedido, Usuario
from app.servicos import datas
from app.servicos.senhas import gerar_hash_senha
from app.sessao_login import DURACAO_SESSAO_APRESENTACAO_SEGUNDOS, SessaoLida

EMAIL_CONTA_APRESENTACAO = "apresentacao@example.com"
NOME_CONTA_APRESENTACAO = "Apresentação - Teste"
# O banco exige uma área para solicitante. Ela não aparece nos pedidos, que mostram a
# empresa informada; só na lista de usuários do administrador.
AREA_CONTA_APRESENTACAO = "comercial"

ID_LINHA = 1
LIMITE_PEDIDOS_PADRAO = 30
LIMITE_PEDIDOS_MAXIMO = 200
MAXIMO_COMENTARIOS_POR_RODADA = 100
BYTES_CODIGO = 24  # 192 bits

# Fixa, e nunca montada com o cabeçalho Host: o QR leva o celular sempre à produção.
URL_ENTRADA = "https://fila-juridico.vercel.app/apresentacao"

MENSAGEM_APRESENTACAO_ENCERRADA = "Apresentação encerrada. Leia o QR de novo."


class ApresentacaoEncerrada(Exception):
    """A sessão da conta da apresentação não vale (mais). Vira 401."""


class CodigoRecusado(Exception):
    pass


class EmailDaContaOcupado(Exception):
    pass


class ApresentacaoDesligada(Exception):
    pass


class LimiteDePedidosDaApresentacao(Exception):
    pass


class LimiteDeComentariosDaApresentacao(Exception):
    pass


def eh_conta_apresentacao(usuario: Usuario) -> bool:
    # Só o e-mail, que é reservado: na dúvida, valem as restrições.
    return usuario.email == EMAIL_CONTA_APRESENTACAO


# ---------------------------------------------------------------- sessão e escritas


def conferir_sessao(sessao: Session, conta: Usuario, lida: SessaoLida) -> None:
    linha = sessao.get(Apresentacao, ID_LINHA)
    if (
        not conta.ativo
        or linha is None
        or not linha.ligada
        or lida.geracao is None
        or lida.geracao != linha.geracao
        or lida.idade_segundos > DURACAO_SESSAO_APRESENTACAO_SEGUNDOS
    ):
        raise ApresentacaoEncerrada()


def _consulta_travada():
    # populate_existing: a linha já pode estar na sessão desde a checagem do login, e o
    # que vale é o estado de depois da trava.
    return (
        select(Apresentacao)
        .where(Apresentacao.id == ID_LINHA)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def travar_rodada(sessao: Session, geracao: int | None) -> Apresentacao:
    """Trava a linha até o fim da transação e confere de novo a rodada da sessão.

    Chamar SEMPRE antes de qualquer trava ou escrita em pedidos: é a ordem do restaurar, e
    invertê-la daria deadlock.
    """
    linha = sessao.scalar(_consulta_travada())
    if linha is None or not linha.ligada or geracao is None or linha.geracao != geracao:
        raise ApresentacaoEncerrada()
    return linha


def filtrar_rodada_atual(comando):
    """Restringe um SELECT ou UPDATE de pedidos aos abertos desde o início da rodada."""
    inicio = select(Apresentacao.ligada_em).where(Apresentacao.id == ID_LINHA).scalar_subquery()
    return comando.where(Pedido.criado_em >= inicio)


# Os dois limites são contados com a linha da apresentação travada, então duas escritas
# simultâneas não passam juntas pela mesma contagem.
def conferir_limite_de_pedidos(sessao: Session, rodada: Apresentacao, conta_id: int) -> None:
    total = sessao.scalar(
        select(func.count())
        .select_from(Pedido)
        .where(Pedido.solicitante_id == conta_id, Pedido.criado_em >= rodada.ligada_em)
    )
    if total >= rodada.limite_pedidos:
        raise LimiteDePedidosDaApresentacao()


def conferir_limite_de_comentarios(sessao: Session, rodada: Apresentacao, conta_id: int) -> None:
    total = sessao.scalar(
        select(func.count())
        .select_from(Evento)
        .where(
            Evento.autor_id == conta_id,
            Evento.tipo == "comentario",
            Evento.criado_em >= rodada.ligada_em,
        )
    )
    if total >= MAXIMO_COMENTARIOS_POR_RODADA:
        raise LimiteDeComentariosDaApresentacao()


# ---------------------------------------------------------------- ligar, desligar, entrar


def consultar_situacao(sessao: Session) -> tuple[bool, int]:
    """(ligada, limite de pedidos por rodada)."""
    linha = sessao.get(Apresentacao, ID_LINHA)
    if linha is None:
        return False, LIMITE_PEDIDOS_PADRAO
    return linha.ligada, linha.limite_pedidos


def _buscar_conta(sessao: Session) -> Usuario | None:
    return sessao.scalar(select(Usuario).where(Usuario.email == EMAIL_CONTA_APRESENTACAO))


def ligar(sessao: Session, limite_pedidos: int) -> None:
    """Começa uma rodada: código novo, geração seguinte e conta ativa.

    Com a apresentação já ligada, nada muda: o QR projetado continua valendo.
    """
    linha = sessao.scalars(_consulta_travada()).one()
    conta = _buscar_conta(sessao)
    if conta is not None and not (conta.protegido and conta.perfil == "solicitante"):
        # Alguém criou um usuário com este e-mail antes de ele ser reservado.
        raise EmailDaContaOcupado()
    if linha.ligada:
        sessao.rollback()
        return

    if conta is None:
        conta = Usuario(
            nome=NOME_CONTA_APRESENTACAO,
            email=EMAIL_CONTA_APRESENTACAO,
            # Senha aleatória descartada: não há como entrar nesta conta por senha.
            hash_senha=gerar_hash_senha(secrets.token_urlsafe(32)),
            perfil="solicitante",
            area=AREA_CONTA_APRESENTACAO,
            protegido=True,
        )
        sessao.add(conta)
    conta.ativo = True
    conta.desativado_em = None
    linha.ligada = True
    linha.codigo = secrets.token_urlsafe(BYTES_CODIGO)
    linha.geracao += 1
    linha.limite_pedidos = limite_pedidos
    linha.ligada_em = datas.agora_utc()
    sessao.commit()


def desligar(sessao: Session) -> None:
    linha = sessao.scalars(_consulta_travada()).one()
    linha.ligada = False
    linha.codigo = None
    conta = _buscar_conta(sessao)
    # Uma conta não protegida com este e-mail não é a da apresentação: não é tocada.
    if conta is not None and conta.protegido and conta.ativo:
        conta.ativo = False
        conta.desativado_em = datas.agora_utc()
    sessao.commit()


def desligar_na_restauracao(sessao: Session) -> None:
    """Sem commit: faz parte da transação do restaurar, que já travou as tabelas."""
    sem_sincronizar = {"synchronize_session": False}
    sessao.execute(
        update(Apresentacao)
        .where(Apresentacao.id == ID_LINHA)
        .values(ligada=False, codigo=None, geracao=Apresentacao.geracao + 1, ligada_em=None),
        execution_options=sem_sincronizar,
    )
    sessao.execute(
        update(Usuario)
        .where(Usuario.email == EMAIL_CONTA_APRESENTACAO, Usuario.protegido.is_(True))
        .values(ativo=False, desativado_em=datas.agora_utc()),
        execution_options=sem_sincronizar,
    )


def conferir_codigo(sessao: Session, codigo: str) -> tuple[int, int]:
    """Devolve (id da conta, geração). A recusa é a mesma para desligada e código errado."""
    linha = sessao.get(Apresentacao, ID_LINHA)
    esperado = linha.codigo if linha is not None and linha.ligada else None
    # Compara mesmo sem código vigente, para o tempo de resposta não separar os dois casos.
    confere = secrets.compare_digest((esperado or "").encode(), codigo.encode())
    conta = _buscar_conta(sessao)
    if esperado is None or not confere or conta is None:
        raise CodigoRecusado()
    if not (conta.ativo and conta.protegido):
        raise CodigoRecusado()
    return conta.id, linha.geracao


def montar_qr_svg(sessao: Session) -> bytes:
    linha = sessao.get(Apresentacao, ID_LINHA)
    if linha is None or not linha.ligada or linha.codigo is None:
        raise ApresentacaoDesligada()
    # O código vai no fragmento, que não aparece em log de servidor.
    qr = segno.make(f"{URL_ENTRADA}#{linha.codigo}", error="m", micro=False)
    memoria = BytesIO()
    # Fundo branco explícito: sem ele o SVG é transparente e pode não ser lido.
    qr.save(memoria, kind="svg", scale=8, border=4, light="#fff")
    return memoria.getvalue()
