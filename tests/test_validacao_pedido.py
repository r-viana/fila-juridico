from datetime import UTC, datetime, timedelta

import pytest

from app import tipos_demanda
from app.esquemas.pedidos import DadosNovoPedido
from app.servicos.datas import data_local
from app.servicos.validacao_pedido import (
    PRAZO_MAXIMO_DIAS,
    ArquivoRecebido,
    PedidoInvalido,
    normalizar_cnpj,
    validar_novo_pedido,
)
from conftest import HOJE_FIXO, PDF_MINIMO, montar_pedido_valido

ARQUIVO_PDF = ArquivoRecebido("minuta.pdf", PDF_MINIMO)


def validar(corpo, arquivo=ARQUIVO_PDF, hoje=HOJE_FIXO):
    return validar_novo_pedido(DadosNovoPedido.model_validate(corpo), hoje, arquivo)


def erros_de(corpo, arquivo=ARQUIVO_PDF):
    with pytest.raises(PedidoInvalido) as erro:
        validar(corpo, arquivo)
    return erro.value.erros


def test_pedido_valido_sem_data_usa_prazo_padrao():
    corpo = montar_pedido_valido()
    corpo["dados"]["observacoes"] = "   "

    validado = validar(corpo)

    assert validado.data_limite == HOJE_FIXO + timedelta(days=10)
    assert validado.data_limite_solicitada is None
    assert validado.justificativa_prazo_curto is None
    assert "observacoes" not in validado.dados
    assert validado.dados["cnpj"] == "12345678000195"
    assert validado.checklist == [
        "O gestor da minha área aprovou esta contratação.",
        "A minuta anexada é a versão final negociada com o fornecedor.",
    ]
    assert validado.anexo is not None
    assert validado.anexo.nome == "minuta.pdf"


def test_tudo_vazio_gera_erro_em_cada_campo():
    corpo = {
        "tipo": "contrato_fornecedor",
        "titulo": " ",
        "dados": {},
        "checklist": {},
    }

    erros = erros_de(corpo, arquivo=None)

    assert "titulo" in erros
    for codigo in ("razao_social", "cnpj", "objeto", "vigencia", "contrato_anterior"):
        assert erros[f"dados.{codigo}"] == "Preencha este campo."
    assert erros["dados.minuta"] == "Anexe o arquivo."
    assert "dados.observacoes" not in erros
    assert erros["checklist.gestor_aprovou"] == "Confirme este item para enviar."
    assert erros["checklist.minuta_final"] == "Confirme este item para enviar."
    assert erros["faixa_valor"] == "Escolha a faixa de valor."


def test_tipo_invalido_lanca_na_hora():
    erros = erros_de(montar_pedido_valido(tipo="contrato_fornecedor") | {"tipo": "outro"})

    assert erros == {"tipo": "Escolha um tipo de demanda válido."}


def test_item_do_checklist_falso_gera_erro_so_nele():
    corpo = montar_pedido_valido()
    corpo["checklist"]["minuta_final"] = False

    assert erros_de(corpo) == {"checklist.minuta_final": "Confirme este item para enviar."}


def test_chave_desconhecida_em_dados_ou_checklist_gera_erro():
    corpo = montar_pedido_valido()
    corpo["dados"]["status"] = "concluida"
    corpo["checklist"]["outro"] = True

    erros = erros_de(corpo)

    assert erros["dados"] == "Há campos que não pertencem a este tipo."
    assert "checklist" in erros


def test_chave_do_campo_arquivo_dentro_de_dados_conta_como_desconhecida():
    corpo = montar_pedido_valido()
    corpo["dados"]["minuta"] = "minuta.pdf"

    assert "dados" in erros_de(corpo)


def test_selecao_invalida_gera_erro():
    corpo = montar_pedido_valido()
    corpo["dados"]["contrato_anterior"] = "talvez"

    assert erros_de(corpo) == {"dados.contrato_anterior": "Escolha uma das opções."}


def test_limites_de_texto():
    corpo = montar_pedido_valido()
    corpo["dados"]["vigencia"] = "x"
    corpo["dados"]["objeto"] = "y" * 4001

    erros = erros_de(corpo)

    assert erros["dados.vigencia"] == "Use pelo menos 2 caracteres."
    assert erros["dados.objeto"] == "Use no máximo 4000 caracteres."


def test_normalizar_cnpj():
    assert normalizar_cnpj("12.345.678/0001-95") == "12345678000195"
    assert normalizar_cnpj("12.abc.345/01de-35") == "12ABC34501DE35"
    assert normalizar_cnpj("12.345.678/0001-9") is None
    assert normalizar_cnpj("12.345.678/0001-AB") is None


def test_cnpj_invalido_gera_erro():
    corpo = montar_pedido_valido()
    corpo["dados"]["cnpj"] = "1234567800019"

    assert "dados.cnpj" in erros_de(corpo)


def test_faixa_em_tipo_que_nao_usa_gera_erro():
    corpo = montar_pedido_valido(tipo="parecer", faixa_valor="ate_100_mil")

    assert erros_de(corpo, arquivo=None) == {"faixa_valor": "Este tipo não usa faixa de valor."}


def test_fornecedor_sem_arquivo_exige_minuta():
    assert erros_de(montar_pedido_valido(), arquivo=None) == {"dados.minuta": "Anexe o arquivo."}


def test_cliente_sem_arquivo_e_valido():
    validado = validar(montar_pedido_valido(tipo="contrato_cliente"), arquivo=None)

    assert validado.anexo is None


def test_tipo_sem_campo_arquivo_recusa_anexo(monkeypatch):
    # Todos os tipos atuais têm campo arquivo; o caso é coberto trocando a configuração.
    parecer = tipos_demanda.obter_tipo("parecer")
    sem_arquivo = tipos_demanda.TipoDemanda(
        **{
            **parecer.__dict__,
            "campos": tuple(campo for campo in parecer.campos if campo.tipo != "arquivo"),
        }
    )
    monkeypatch.setattr(
        "app.servicos.validacao_pedido.obter_tipo",
        lambda codigo: sem_arquivo if codigo == "parecer" else None,
    )

    erros = erros_de(montar_pedido_valido(tipo="parecer"))

    assert erros == {"arquivo": "Este tipo não aceita anexo."}


def test_erro_de_arquivo_e_acumulado_com_os_outros():
    corpo = montar_pedido_valido(titulo="abc")

    erros = erros_de(corpo, arquivo=ArquivoRecebido("programa.exe", b"MZ"))

    assert erros["dados.minuta"] == "Envie um arquivo PDF, DOC ou DOCX."
    assert "titulo" in erros


def test_data_no_passado_gera_erro():
    corpo = montar_pedido_valido(data_limite=(HOJE_FIXO - timedelta(days=1)).isoformat())

    assert erros_de(corpo) == {"data_limite": "A data-limite não pode ser anterior a hoje."}


def test_amanha_sem_justificativa_gera_erro():
    corpo = montar_pedido_valido(data_limite=(HOJE_FIXO + timedelta(days=1)).isoformat())

    assert "justificativa_prazo_curto" in erros_de(corpo)


def test_amanha_com_justificativa_e_prazo_curto():
    amanha = HOJE_FIXO + timedelta(days=1)
    corpo = montar_pedido_valido(
        data_limite=amanha.isoformat(),
        justificativa_prazo_curto="  Assinatura marcada para amanhã cedo.  ",
    )

    validado = validar(corpo)

    assert validado.data_limite == amanha
    assert validado.justificativa_prazo_curto == "Assinatura marcada para amanhã cedo."


def test_hoje_e_aceito_como_prazo_curto():
    corpo = montar_pedido_valido(
        data_limite=HOJE_FIXO.isoformat(), justificativa_prazo_curto="Urgente por causa do banco."
    )

    assert validar(corpo).data_limite == HOJE_FIXO


def test_data_igual_a_padrao_nao_e_prazo_curto():
    padrao = HOJE_FIXO + timedelta(days=10)
    corpo = montar_pedido_valido(data_limite=padrao.isoformat())

    validado = validar(corpo)

    assert validado.justificativa_prazo_curto is None
    assert validado.data_limite == padrao


def test_data_depois_da_padrao_descarta_justificativa():
    corpo = montar_pedido_valido(
        data_limite=(HOJE_FIXO + timedelta(days=20)).isoformat(),
        justificativa_prazo_curto="Não deveria ser gravada.",
    )

    assert validar(corpo).justificativa_prazo_curto is None


def test_data_maxima_aceita_e_um_dia_depois_da_erro():
    maxima = HOJE_FIXO + timedelta(days=PRAZO_MAXIMO_DIAS)
    assert PRAZO_MAXIMO_DIAS == 730

    assert validar(montar_pedido_valido(data_limite=maxima.isoformat())).data_limite == maxima

    erros = erros_de(montar_pedido_valido(data_limite=(maxima + timedelta(days=1)).isoformat()))
    assert erros == {
        "data_limite": "A data-limite pode ser no máximo 730 dias a partir de hoje."
    }


def test_data_local_usa_fuso_de_sao_paulo():
    assert data_local(datetime(2026, 12, 5, 2, 0, tzinfo=UTC)) == HOJE_FIXO
    assert data_local(datetime(2026, 12, 5, 3, 0, tzinfo=UTC)) == HOJE_FIXO + timedelta(days=1)
    assert data_local(datetime(2026, 12, 5, 2, 0)) == HOJE_FIXO
