from conftest import PDF_MINIMO, entrar, enviar_pedido, montar_pedido_valido


def abrir_pedido_com_anexo(cliente, criar_usuario, nome="minuta da área.pdf"):
    dono = criar_usuario("solicitante")
    assert entrar(cliente, dono.email).status_code == 200
    resposta = enviar_pedido(
        cliente, montar_pedido_valido(), arquivo=(nome, PDF_MINIMO, "application/pdf")
    )
    assert resposta.status_code == 201
    return dono, resposta.json()["anexos"][0]["id"]


def test_dono_baixa_o_anexo_com_cabecalhos_seguros(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    _, anexo_id = abrir_pedido_com_anexo(cliente_com_banco, criar_usuario)

    resposta = cliente_com_banco.get(f"/api/anexos/{anexo_id}")

    assert resposta.status_code == 200
    assert resposta.content == PDF_MINIMO
    assert resposta.headers["content-type"] == "application/pdf"
    disposicao = resposta.headers["content-disposition"]
    assert disposicao.startswith("attachment;")
    assert f'filename="anexo-{anexo_id}.pdf"' in disposicao
    assert "filename*=UTF-8''minuta%20da%20%C3%A1rea.pdf" in disposicao
    assert resposta.headers["x-content-type-options"] == "nosniff"
    assert resposta.headers["cache-control"] == "no-store"
    assert "sandbox" in resposta.headers["content-security-policy"]


def test_outro_solicitante_recebe_404(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    _, anexo_id = abrir_pedido_com_anexo(cliente_com_banco, criar_usuario)
    outro = criar_usuario("solicitante")
    entrar(cliente_com_banco, outro.email)

    resposta = cliente_com_banco.get(f"/api/anexos/{anexo_id}")

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Anexo não encontrado."}


def test_juridico_baixa_e_administrador_recebe_403(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    _, anexo_id = abrir_pedido_com_anexo(cliente_com_banco, criar_usuario)

    entrar(cliente_com_banco, criar_usuario("juridico").email)
    assert cliente_com_banco.get(f"/api/anexos/{anexo_id}").status_code == 200

    entrar(cliente_com_banco, criar_usuario("administrador").email)
    assert cliente_com_banco.get(f"/api/anexos/{anexo_id}").status_code == 403


def test_anexo_inexistente_da_404(cliente_com_banco, criar_usuario, armazenamento_falso):
    entrar(cliente_com_banco, criar_usuario("juridico").email)

    assert cliente_com_banco.get("/api/anexos/999").status_code == 404


def test_falha_no_download_da_503(
    cliente_com_banco, criar_usuario, relogio_fixo, armazenamento_falso
):
    _, anexo_id = abrir_pedido_com_anexo(cliente_com_banco, criar_usuario)
    armazenamento_falso.falhar_baixar = True

    resposta = cliente_com_banco.get(f"/api/anexos/{anexo_id}")

    assert resposta.status_code == 503
    assert resposta.json() == {"detail": "Não foi possível baixar o anexo agora."}
