from typing import get_args

from app.tipos_demanda import FAIXAS_VALOR, TIPOS_DEMANDA, FaixaValor, TipoCampo, obter_tipo


def test_ha_quatro_tipos_com_codigos_unicos_e_prazo_positivo():
    codigos = [tipo.codigo for tipo in TIPOS_DEMANDA]

    assert len(TIPOS_DEMANDA) == 4
    assert len(set(codigos)) == 4
    assert all(tipo.prazo_padrao_dias > 0 for tipo in TIPOS_DEMANDA)


def test_codigos_de_campo_e_checklist_sao_unicos_em_cada_tipo():
    for tipo in TIPOS_DEMANDA:
        codigos_campos = [campo.codigo for campo in tipo.campos]
        codigos_checklist = [item.codigo for item in tipo.checklist]
        assert len(set(codigos_campos)) == len(codigos_campos), tipo.codigo
        assert len(set(codigos_checklist)) == len(codigos_checklist), tipo.codigo


def test_cada_tipo_tem_campo_obrigatorio_e_item_de_checklist():
    for tipo in TIPOS_DEMANDA:
        assert any(campo.obrigatorio for campo in tipo.campos), tipo.codigo
        assert len(tipo.checklist) >= 1, tipo.codigo


def test_tipos_de_campo_e_opcoes_sao_coerentes():
    for tipo in TIPOS_DEMANDA:
        for campo in tipo.campos:
            assert campo.tipo in get_args(TipoCampo), (tipo.codigo, campo.codigo)
            if campo.tipo == "selecao":
                assert len(campo.opcoes) >= 2, (tipo.codigo, campo.codigo)
            else:
                assert campo.opcoes == (), (tipo.codigo, campo.codigo)


def test_so_os_contratos_usam_faixa_de_valor():
    usam = {tipo.codigo for tipo in TIPOS_DEMANDA if tipo.usa_faixa_valor}

    assert usam == {"contrato_fornecedor", "contrato_cliente"}


def test_codigos_das_faixas_sao_os_do_literal():
    assert tuple(faixa.codigo for faixa in FAIXAS_VALOR) == get_args(FaixaValor)


def test_cada_tipo_tem_no_maximo_um_campo_arquivo():
    for tipo in TIPOS_DEMANDA:
        arquivos = [campo for campo in tipo.campos if campo.tipo == "arquivo"]
        assert len(arquivos) <= 1, tipo.codigo
        assert tipo.campo_arquivo == (arquivos[0] if arquivos else None)


def test_obter_tipo():
    assert obter_tipo("parecer").rotulo == "Parecer / consulta jurídica"
    assert obter_tipo("inexistente") is None


def test_so_o_contrato_com_fornecedor_e_conferivel():
    conferiveis = {tipo.codigo for tipo in TIPOS_DEMANDA if tipo.parte_conferencia}
    assert conferiveis == {"contrato_fornecedor"}

    for tipo in TIPOS_DEMANDA:
        papeis = [campo.papel_conferencia for campo in tipo.campos if campo.papel_conferencia]
        assert len(set(papeis)) == len(papeis), tipo.codigo
        assert bool(papeis) == bool(tipo.parte_conferencia), tipo.codigo
    assert {
        campo.codigo: campo.papel_conferencia
        for campo in obter_tipo("contrato_fornecedor").campos
        if campo.papel_conferencia
    } == {"razao_social": "nome_parte", "cnpj": "cnpj", "vigencia": "vigencia"}
