"""PDFs fictícios gerados em código para os testes da conferência."""

import textwrap
from io import BytesIO

from pypdf import PdfReader, PdfWriter

_LARGURA_LINHA = 90


def texto_de_pagina(tamanho: int, marca: str = "texto") -> str:
    """Parágrafo fictício com cerca de `tamanho` caracteres."""
    palavra = f"{marca} ficticio da clausula "
    return (palavra * (tamanho // len(palavra) + 1))[:tamanho].strip()


def _linhas(texto: str) -> list[str]:
    linhas: list[str] = []
    for paragrafo in texto.split("\n"):
        linhas.extend(textwrap.wrap(paragrafo, _LARGURA_LINHA) or [""])
    return linhas


def _conteudo(texto: str) -> bytes:
    comandos = [b"BT", b"/F1 8 Tf", b"9 TL", b"20 820 Td"]
    for linha in _linhas(texto):
        escapada = linha.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        comandos.append(b"(" + escapada.encode("cp1252") + b") Tj T*")
    comandos.append(b"ET")
    return b"\n".join(comandos)


def gerar_pdf(paginas: list[str]) -> bytes:
    """Um PDF com uma página por texto. Texto vazio dá uma página sem texto."""
    fonte = 3
    objetos: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        fonte: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
        b" /Encoding /WinAnsiEncoding >>",
    }
    filhas = []
    for indice, texto in enumerate(paginas):
        numero_pagina, numero_conteudo = 4 + 2 * indice, 5 + 2 * indice
        conteudo = _conteudo(texto)
        objetos[numero_pagina] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]"
            b" /Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
            % (fonte, numero_conteudo)
        )
        objetos[numero_conteudo] = b"<< /Length %d >>\nstream\n%s\nendstream" % (
            len(conteudo),
            conteudo,
        )
        filhas.append(b"%d 0 R" % numero_pagina)
    objetos[2] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(filhas), len(filhas))

    documento = bytearray(b"%PDF-1.4\n")
    posicoes = []
    for numero in sorted(objetos):
        posicoes.append(len(documento))
        documento += b"%d 0 obj\n%s\nendobj\n" % (numero, objetos[numero])
    inicio_xref = len(documento)
    total = len(objetos) + 1
    documento += b"xref\n0 %d\n0000000000 65535 f \n" % total
    for posicao in posicoes:
        documento += b"%010d 00000 n \n" % posicao
    documento += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % total
    documento += b"startxref\n%d\n%%%%EOF\n" % inicio_xref
    return bytes(documento)


def cifrar_pdf(conteudo: bytes, senha: str = "segredo") -> bytes:
    escritor = PdfWriter()
    escritor.append(PdfReader(BytesIO(conteudo)))
    # RC4 não precisa de biblioteca de criptografia.
    escritor.encrypt(senha, algorithm="RC4-128")
    saida = BytesIO()
    escritor.write(saida)
    return saida.getvalue()
