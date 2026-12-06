"""PDF de uma página, gerado em código para o repositório não precisar versionar um binário.

É a minuta do pedido de exemplo "Contrato de infraestrutura de dados" e serve à demonstração
da conferência com a IA. De propósito, difere do formulário desse pedido (razão social
"Dados Exemplo Ltda.", CNPJ 12.345.678/0001-95, vigência de 12 meses, valor acima de R$ 1
milhão): a conferência deve dar Confere na razão social e Diverge nos outros três itens.

Cada frase termina em ponto e ocupa a própria linha: um qualificador sem ponto final
("... meses" seguido de outra frase) faria a leitura de valores tratá-los como a mesma frase.
O texto passa de 200 caracteres, o mínimo para a página contar como lida.
"""

NOME_PDF_EXEMPLO = "minuta-exemplo.pdf"

_LINHAS = (
    "Minuta de contrato - documento de exemplo",
    "",
    "Contratante: Empresa Exemplo Ltda.",
    "Contratada: Dados Exemplo Ltda.",
    "CNPJ da contratada: 12.345.678/0001-59.",
    "Objeto: Hospedagem e suporte da infraestrutura de dados.",
    "Vigência: este contrato vigora por 24 meses.",
    "Valor total do contrato: R$ 850.000,00.",
    "",
    "Texto fictício, criado apenas para demonstrar o anexo de um pedido.",
    "Não tem validade jurídica.",
)


def _escapar(texto: str) -> bytes:
    escapado = texto.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    # cp1252 é a codificação que a fonte declara com WinAnsiEncoding.
    return escapado.encode("cp1252")


def _montar_conteudo_pagina() -> bytes:
    comandos = [b"BT", b"/F1 12 Tf", b"18 TL", b"72 770 Td"]
    comandos += [b"(" + _escapar(linha) + b") Tj T*" for linha in _LINHAS]
    comandos.append(b"ET")
    return b"\n".join(comandos)


def gerar_pdf_exemplo() -> bytes:
    conteudo = _montar_conteudo_pagina()
    # A posição na lista define o número do objeto (1 em diante).
    objetos = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]"
        b" /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(conteudo), conteudo),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    )

    # A segunda linha, com bytes acima de 127, avisa as ferramentas de que o arquivo é binário.
    documento = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    posicoes = []
    for numero, corpo in enumerate(objetos, start=1):
        posicoes.append(len(documento))
        documento += b"%d 0 obj\n%s\nendobj\n" % (numero, corpo)

    inicio_xref = len(documento)
    total = len(objetos) + 1  # mais a entrada livre de número 0
    documento += b"xref\n0 %d\n" % total
    # Cada entrada do xref tem exatamente 20 bytes, incluindo o espaço antes da quebra.
    documento += b"0000000000 65535 f \n"
    for posicao in posicoes:
        documento += b"%010d 00000 n \n" % posicao
    documento += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % total
    documento += b"startxref\n%d\n%%%%EOF\n" % inicio_xref
    return bytes(documento)
