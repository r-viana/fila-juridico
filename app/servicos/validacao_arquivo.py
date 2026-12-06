import unicodedata
import zipfile
from dataclasses import dataclass
from io import BytesIO

# Quem precisa destas constantes em tempo de execução as lê pelo módulo
# (validacao_arquivo.COTA_TOTAL_BYTES), para os testes conseguirem alterá-las.

LIMITE_BYTES_ANEXO = 4 * 1024 * 1024
LIMITE_BYTES_PARTE_PEDIDO = 200_000

# Limite do corpo inteiro de POST /api/pedidos, aplicado pela própria rota (max_body_size):
#   LIMITE_BYTES_ANEXO ............................ 4.194.304
#   parte "pedido" (max_part_size) ................ até 200.000
#   cabeçalhos e boundaries do multipart .......... menos de 1.000
#   total ......................................... cerca de 4.395.304 < 4.400.000
# Fica abaixo dos 4,5 MB da Vercel, seja a unidade decimal ou binária. A maior parte
# "pedido" válida tem cerca de 80 KB (3 textos de 4000 caracteres, até 4 bytes cada em UTF-8).
LIMITE_BYTES_CORPO_PEDIDO = 4_400_000

# Cota total da demonstração: a senha da conta de demonstração é pública e o plano
# gratuito da Supabase tem 1 GB de Storage. Zerada pelo restaurar do Bloco 4.
COTA_TOTAL_BYTES = 300 * 1024 * 1024

TAMANHO_MAXIMO_NOME = 255

TIPO_MIME_PDF = "application/pdf"

TIPOS_ARQUIVO_PERMITIDOS: dict[str, str] = {
    "pdf": TIPO_MIME_PDF,
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

ASSINATURA_PDF = b"%PDF-"
ASSINATURA_DOC = bytes.fromhex("D0CF11E0A1B11AE1")
ASSINATURA_ZIP = b"PK\x03\x04"

MENSAGEM_NOME_INVALIDO = "Nome de arquivo inválido."
MENSAGEM_EXTENSAO_INVALIDA = "Envie um arquivo PDF, DOC ou DOCX."
MENSAGEM_ARQUIVO_VAZIO = "O arquivo está vazio."
MENSAGEM_ARQUIVO_GRANDE = "O arquivo passa do limite de 4 MB."
MENSAGEM_CONTEUDO_INVALIDO = "O conteúdo do arquivo não corresponde a um PDF, DOC ou DOCX."


class ArquivoInvalido(Exception):
    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


@dataclass(frozen=True)
class AnexoValidado:
    nome: str
    extensao: str
    tipo_mime: str
    tamanho_bytes: int
    conteudo: bytes


def higienizar_nome(nome_enviado: str) -> str:
    # O navegador pode mandar caminhos ("C:\fakepath\x.pdf"); fica só o último trecho.
    nome = nome_enviado.replace("\\", "/").rsplit("/", 1)[-1]
    nome = unicodedata.normalize("NFC", nome)
    nome = "".join(
        caractere for caractere in nome if unicodedata.category(caractere) not in {"Cc", "Cf"}
    )
    return nome.strip()


def _docx_tem_documento(conteudo: bytes) -> bool:
    # Exigir o início "PK\x03\x04" recusa um HTML com um zip colado no fim, que o
    # zipfile aceitaria porque lê o diretório central a partir do fim do arquivo.
    if not conteudo.startswith(ASSINATURA_ZIP):
        return False
    try:
        # Só o diretório central é lido; nada é descompactado.
        with zipfile.ZipFile(BytesIO(conteudo)) as arquivo_zip:
            return "word/document.xml" in arquivo_zip.namelist()
    except (
        zipfile.BadZipFile,
        ValueError,
        EOFError,
        OSError,
        NotImplementedError,
        OverflowError,
    ):
        return False


def _conteudo_confere(extensao: str, conteudo: bytes) -> bool:
    if extensao == "pdf":
        return conteudo.startswith(ASSINATURA_PDF)
    if extensao == "doc":
        return conteudo.startswith(ASSINATURA_DOC)
    if extensao == "docx":
        return _docx_tem_documento(conteudo)
    return False


def validar_arquivo(nome_enviado: str, conteudo: bytes) -> AnexoValidado:
    """Função pura. O Content-Type enviado pelo navegador é ignorado de propósito."""
    nome = higienizar_nome(nome_enviado)
    if not 1 <= len(nome) <= TAMANHO_MAXIMO_NOME:
        raise ArquivoInvalido(MENSAGEM_NOME_INVALIDO)

    if "." not in nome:
        raise ArquivoInvalido(MENSAGEM_EXTENSAO_INVALIDA)
    extensao = nome.rsplit(".", 1)[1].lower()
    if extensao not in TIPOS_ARQUIVO_PERMITIDOS:
        raise ArquivoInvalido(MENSAGEM_EXTENSAO_INVALIDA)

    if len(conteudo) == 0:
        raise ArquivoInvalido(MENSAGEM_ARQUIVO_VAZIO)
    if len(conteudo) > LIMITE_BYTES_ANEXO:
        raise ArquivoInvalido(MENSAGEM_ARQUIVO_GRANDE)

    if not _conteudo_confere(extensao, conteudo):
        raise ArquivoInvalido(MENSAGEM_CONTEUDO_INVALIDO)

    return AnexoValidado(
        nome=nome,
        extensao=extensao,
        tipo_mime=TIPOS_ARQUIVO_PERMITIDOS[extensao],
        tamanho_bytes=len(conteudo),
        conteudo=conteudo,
    )
