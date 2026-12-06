import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.esquemas.pedidos import DadosNovoPedido
from app.servicos.validacao_arquivo import (
    MENSAGEM_NOME_INVALIDO,
    AnexoValidado,
    ArquivoInvalido,
    validar_arquivo,
)
from app.tipos_demanda import CampoDemanda, TipoDemanda, obter_tipo

# Funções puras: sem banco, sem relógio e sem rede. "hoje" chega como parâmetro.

# Constante única para a data-limite máxima, usada aqui e em montar_tipos_publicos.
# Sempre somada em dias (timedelta), nunca com replace(year=...), que quebra em 29/02.
PRAZO_MAXIMO_DIAS = 730

TAMANHO_MINIMO_TITULO = 5
TAMANHO_MAXIMO_TITULO = 120
TAMANHO_MINIMO_JUSTIFICATIVA = 10
TAMANHO_MAXIMO_JUSTIFICATIVA = 1000
# Nome e empresa informados na demonstração ao vivo.
TAMANHO_MINIMO_IDENTIFICACAO = 2
TAMANHO_MAXIMO_IDENTIFICACAO = 60

# (mínimo, máximo) de caracteres por tipo de campo de texto.
LIMITES_TEXTO: dict[str, tuple[int, int]] = {
    "texto": (2, 200),
    "texto_longo": (10, 4000),
}

# CNPJ alfanumérico: 12 caracteres alfanuméricos e 2 dígitos, sem dígito verificador.
_PADRAO_CNPJ = re.compile(r"^[A-Z0-9]{12}[0-9]{2}$")
_CARACTERES_PONTUACAO_CNPJ = re.compile(r"[./\-\s]")

MENSAGEM_CARACTERES_INVALIDOS = "O texto tem caracteres inválidos."


class PedidoInvalido(Exception):
    def __init__(self, erros: dict[str, str]) -> None:
        super().__init__("Pedido inválido")
        self.erros = erros


@dataclass(frozen=True)
class ArquivoRecebido:
    nome_enviado: str
    conteudo: bytes


@dataclass(frozen=True)
class PedidoValidado:
    tipo: str
    titulo: str
    dados: dict[str, str]
    checklist: list[str]
    faixa_valor: str | None
    data_limite_solicitada: date | None
    justificativa_prazo_curto: str | None
    data_limite: date
    anexo: AnexoValidado | None
    nome_informado: str | None = None
    empresa_informada: str | None = None


def contem_substituto_isolado(texto: str) -> bool:
    # O JSON aceita "\ud800" sozinho, mas esse texto não pode ser gravado nem devolvido em UTF-8.
    return any("\ud800" <= caractere <= "\udfff" for caractere in texto)


def contem_caractere_nulo(texto: str) -> bool:
    # O PostgreSQL não aceita o caractere nulo em texto (o SQLite dos testes aceita).
    return "\x00" in texto


def normalizar_cnpj(texto: str) -> str | None:
    normalizado = _CARACTERES_PONTUACAO_CNPJ.sub("", texto).upper()
    if _PADRAO_CNPJ.fullmatch(normalizado) is None:
        return None
    return normalizado


def _validar_valor_campo(campo: CampoDemanda, valor: str) -> tuple[str | None, str | None]:
    """Devolve (valor normalizado, mensagem de erro)."""
    if campo.tipo in LIMITES_TEXTO:
        minimo, maximo = LIMITES_TEXTO[campo.tipo]
        if len(valor) < minimo:
            return None, f"Use pelo menos {minimo} caracteres."
        if len(valor) > maximo:
            return None, f"Use no máximo {maximo} caracteres."
        return valor, None
    if campo.tipo == "cnpj":
        cnpj = normalizar_cnpj(valor)
        if cnpj is None:
            return None, "CNPJ inválido: use 14 caracteres, com ou sem pontuação."
        return cnpj, None
    if campo.tipo == "selecao":
        if valor not in {opcao.codigo for opcao in campo.opcoes}:
            return None, "Escolha uma das opções."
        return valor, None
    return None, "Campo inválido."


def tipo_exige_anexo(tipo: TipoDemanda) -> bool:
    campo = tipo.campo_arquivo
    return campo is not None and campo.obrigatorio


def _validar_identificacao(
    entrada: DadosNovoPedido, da_apresentacao: bool, erros: dict[str, str]
) -> dict[str, str]:
    """Nome e empresa: obrigatórios na demonstração ao vivo e recusados fora dela."""
    valores: dict[str, str] = {}
    for chave in ("nome_informado", "empresa_informada"):
        recebido = getattr(entrada, chave)
        if not da_apresentacao:
            if recebido is not None:
                erros[chave] = "Este campo só existe na apresentação."
            continue
        valor = (recebido or "").strip()
        if contem_caractere_nulo(valor) or contem_substituto_isolado(valor):
            erros[chave] = MENSAGEM_CARACTERES_INVALIDOS
        elif not TAMANHO_MINIMO_IDENTIFICACAO <= len(valor) <= TAMANHO_MAXIMO_IDENTIFICACAO:
            erros[chave] = (
                f"Escreva de {TAMANHO_MINIMO_IDENTIFICACAO} a "
                f"{TAMANHO_MAXIMO_IDENTIFICACAO} caracteres."
            )
        else:
            valores[chave] = valor
    return valores


def validar_novo_pedido(
    entrada: DadosNovoPedido,
    hoje: date,
    arquivo: ArquivoRecebido | None,
    *,
    da_apresentacao: bool = False,
) -> PedidoValidado:
    tipo = obter_tipo(entrada.tipo)
    if tipo is None:
        raise PedidoInvalido({"tipo": "Escolha um tipo de demanda válido."})

    if da_apresentacao and tipo_exige_anexo(tipo):
        raise PedidoInvalido(
            {"tipo": "Este tipo exige anexo e não está disponível na apresentação."}
        )

    erros: dict[str, str] = {}
    identificacao = _validar_identificacao(entrada, da_apresentacao, erros)

    titulo = entrada.titulo.strip()
    if contem_caractere_nulo(titulo):
        erros["titulo"] = MENSAGEM_CARACTERES_INVALIDOS
    elif not TAMANHO_MINIMO_TITULO <= len(titulo) <= TAMANHO_MAXIMO_TITULO:
        erros["titulo"] = "Escreva um resumo de 5 a 120 caracteres."

    # O campo "arquivo" não vai em dados: chega na parte "arquivo" do multipart.
    campos_de_dados = [campo for campo in tipo.campos if campo.tipo != "arquivo"]
    codigos_de_dados = {campo.codigo for campo in campos_de_dados}
    if set(entrada.dados) - codigos_de_dados:
        # Mensagem fixa, sem ecoar as chaves recebidas.
        erros["dados"] = "Há campos que não pertencem a este tipo."

    dados: dict[str, str] = {}
    for campo in campos_de_dados:
        valor = entrada.dados.get(campo.codigo, "").strip()
        if not valor:
            if campo.obrigatorio:
                erros[f"dados.{campo.codigo}"] = "Preencha este campo."
            continue
        if contem_caractere_nulo(valor):
            erros[f"dados.{campo.codigo}"] = MENSAGEM_CARACTERES_INVALIDOS
            continue
        valor_normalizado, mensagem = _validar_valor_campo(campo, valor)
        if mensagem is not None:
            erros[f"dados.{campo.codigo}"] = mensagem
        else:
            dados[campo.codigo] = valor_normalizado

    anexo: AnexoValidado | None = None
    campo_arquivo = tipo.campo_arquivo
    if da_apresentacao and arquivo is not None:
        # Recusado antes de o conteúdo ser sequer examinado.
        erros["arquivo"] = "A apresentação não aceita anexo."
    elif campo_arquivo is None:
        if arquivo is not None:
            erros["arquivo"] = "Este tipo não aceita anexo."
    elif arquivo is None:
        if campo_arquivo.obrigatorio:
            erros[f"dados.{campo_arquivo.codigo}"] = "Anexe o arquivo."
    elif contem_caractere_nulo(arquivo.nome_enviado):
        # Conferido no nome enviado: a higienização apagaria o caractere em silêncio.
        erros[f"dados.{campo_arquivo.codigo}"] = MENSAGEM_NOME_INVALIDO
    else:
        try:
            anexo = validar_arquivo(arquivo.nome_enviado, arquivo.conteudo)
        except ArquivoInvalido as erro:
            erros[f"dados.{campo_arquivo.codigo}"] = erro.mensagem

    codigos_checklist = {item.codigo for item in tipo.checklist}
    if set(entrada.checklist) - codigos_checklist:
        erros["checklist"] = "Há itens que não pertencem a este tipo."
    checklist: list[str] = []
    for item in tipo.checklist:
        if entrada.checklist.get(item.codigo) is True:
            checklist.append(item.texto)
        else:
            erros[f"checklist.{item.codigo}"] = "Confirme este item para enviar."

    if tipo.usa_faixa_valor and entrada.faixa_valor is None:
        erros["faixa_valor"] = "Escolha a faixa de valor."
    elif not tipo.usa_faixa_valor and entrada.faixa_valor is not None:
        erros["faixa_valor"] = "Este tipo não usa faixa de valor."

    data_padrao = hoje + timedelta(days=tipo.prazo_padrao_dias)
    data_maxima = hoje + timedelta(days=PRAZO_MAXIMO_DIAS)
    data_solicitada = entrada.data_limite
    justificativa: str | None = None
    if data_solicitada is not None:
        if data_solicitada < hoje:
            erros["data_limite"] = "A data-limite não pode ser anterior a hoje."
        elif data_solicitada > data_maxima:
            erros["data_limite"] = (
                f"A data-limite pode ser no máximo {PRAZO_MAXIMO_DIAS} dias a partir de hoje."
            )
        elif data_solicitada < data_padrao:
            # Prazo curto: exige justificativa. Fora dele, a justificativa enviada é descartada.
            justificativa = (entrada.justificativa_prazo_curto or "").strip()
            if len(justificativa) < TAMANHO_MINIMO_JUSTIFICATIVA:
                erros["justificativa_prazo_curto"] = (
                    f"Explique por que precisa antes do prazo padrão de "
                    f"{tipo.prazo_padrao_dias} dias (mínimo de 10 caracteres)."
                )
            elif len(justificativa) > TAMANHO_MAXIMO_JUSTIFICATIVA:
                erros["justificativa_prazo_curto"] = (
                    f"Use no máximo {TAMANHO_MAXIMO_JUSTIFICATIVA} caracteres."
                )

    # Fora do bloco acima: vale mesmo quando a justificativa seria descartada.
    if contem_caractere_nulo(entrada.justificativa_prazo_curto or ""):
        erros["justificativa_prazo_curto"] = MENSAGEM_CARACTERES_INVALIDOS

    if erros:
        raise PedidoInvalido(erros)

    return PedidoValidado(
        tipo=tipo.codigo,
        titulo=titulo,
        dados=dados,
        checklist=checklist,
        faixa_valor=entrada.faixa_valor,
        data_limite_solicitada=data_solicitada,
        justificativa_prazo_curto=justificativa,
        data_limite=data_solicitada if data_solicitada is not None else data_padrao,
        anexo=anexo,
        **identificacao,
    )
