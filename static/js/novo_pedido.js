// Iguais aos do servidor (app/servicos/sugestao_pedido.py), que é quem recusa de fato.
const TAMANHO_MINIMO_TEXTO_COLADO = 20;
const TAMANHO_MAXIMO_TEXTO_COLADO = 6000;

// Texto fictício. O CNPJ falta de propósito, para mostrar que a IA não completa o que não há.
function montarTextoExemplo(hojeIso) {
  // Data sempre à frente de hoje, para o exemplo não vencer. Conta em UTC, sem fuso.
  const [ano, mes, dia] = hojeIso.split("-").map(Number);
  const prazo = new Date(Date.UTC(ano, mes - 1, dia + 30)).toISOString().slice(0, 10);
  return (
    "Oi, pessoal do Jurídico!\n\n" +
    "Precisamos revisar o contrato com a Nuvem Clara Tecnologia Ltda. para a hospedagem " +
    "e o backup dos sistemas internos da área.\n\n" +
    "A vigência é de 12 meses e o valor total do contrato é de R$ 84.000,00. Não temos " +
    "contrato anterior com este fornecedor. Queremos assinar até " +
    formatarData(prazo) +
    ".\n\n" +
    "Depois anexo a minuta no sistema. Obrigado!"
  );
}

function descreverEspera(segundos) {
  if (segundos < 120) {
    return segundos + " segundos";
  }
  if (segundos < 7200) {
    return Math.ceil(segundos / 60) + " minutos";
  }
  return Math.ceil(segundos / 3600) + " horas";
}

function paginaNovoPedido() {
  // O File fica fora do estado reativo: o Alpine embrulha objetos em Proxy, e
  // FormData.append recusa um File embrulhado. O estado guarda só arquivoInfo.
  let arquivoSelecionado = null;

  return {
    usuario: null,
    carregando: true,
    erroCarga: "",
    hoje: "",
    dataLimiteMaxima: "",
    faixas: [],
    tipos: [],
    regrasAnexo: { limite_bytes: 0, extensoes: [] },

    codigoTipo: "",
    titulo: "",
    respostas: {},
    checklist: {},
    faixaValor: "",
    dataLimite: "",
    justificativa: "",
    arquivoInfo: null,
    // Só na conta da apresentação. Sobrevivem à troca de tipo.
    nomeInformado: "",
    empresaInformada: "",
    apresentacaoEncerrada: false,

    erros: {},
    erroGeral: "",
    enviando: false,

    // Colar o pedido. A sugestão só chega ao formulário quando a pessoa manda aplicar.
    iaDisponivel: false,
    painelIA: false,
    textoColado: "",
    sugerindo: false,
    erroIA: "",
    sugestao: null,
    // Por campo preenchido, de onde veio. Chaves como as de erros.
    origens: {},

    async init() {
      this.usuario = await exigirPerfil(["solicitante"]);
      if (!this.usuario) {
        return;
      }
      const { status, dados } = await chamarApi("GET", "/api/tipos-demanda");
      this.carregando = false;
      if (status === 401) {
        this.tratarSemSessao();
        return;
      }
      if (status !== 200 || !dados || !Array.isArray(dados.tipos)) {
        this.erroCarga = "Não foi possível carregar os tipos de demanda. Recarregue a página.";
        return;
      }
      this.hoje = dados.hoje;
      this.dataLimiteMaxima = dados.data_limite_maxima;
      this.faixas = dados.faixas_valor;
      this.tipos = dados.tipos;
      this.regrasAnexo = dados.anexo;
      await this.consultarIA();
    },

    // Qualquer falha esconde o painel: o formulário não depende da IA.
    async consultarIA() {
      const { status, dados } = await chamarApi("GET", "/api/ia/situacao");
      this.iaDisponivel = status === 200 && Boolean(dados) && dados.disponivel === true;
    },

    // Na conta da apresentação o formulário fica na tela, com o que foi digitado.
    tratarSemSessao() {
      if (this.usuario.apresentacao) {
        this.apresentacaoEncerrada = true;
        this.erroGeral = MENSAGEM_APRESENTACAO_ENCERRADA;
        return;
      }
      location.replace("/login");
    },

    get tipo() {
      return this.tipos.find((item) => item.codigo === this.codigoTipo) || null;
    },

    get campoArquivo() {
      if (!this.tipo) {
        return null;
      }
      return this.tipo.campos.find((campo) => campo.tipo === "arquivo") || null;
    },

    // Compara textos ISO (AAAA-MM-DD), sem conta de fuso; quem decide é o servidor.
    get prazoCurto() {
      return this.tipo !== null && this.dataLimite !== "" && this.dataLimite < this.tipo.data_limite_padrao;
    },

    get extensaoArquivoValida() {
      if (!this.arquivoInfo) {
        return true;
      }
      const nome = this.arquivoInfo.nome.toLowerCase();
      return this.regrasAnexo.extensoes.some((extensao) => nome.endsWith(extensao));
    },

    // Nomes do que ainda não foi preenchido ou confirmado, na ordem do formulário.
    get faltas() {
      const lista = [];
      if (!this.tipo) {
        return lista;
      }
      if (this.usuario && this.usuario.apresentacao) {
        if (this.nomeInformado.trim().length < 2) {
          lista.push("Seu nome");
        }
        if (this.empresaInformada.trim().length < 2) {
          lista.push("Empresa");
        }
      }
      if (this.titulo.trim() === "") {
        lista.push("Resumo do pedido");
      }
      for (const campo of this.tipo.campos) {
        const vazio =
          campo.tipo === "arquivo"
            ? !this.arquivoInfo
            : (this.respostas[campo.codigo] || "").trim() === "";
        if (campo.obrigatorio && vazio) {
          lista.push(campo.rotulo);
        }
      }
      if (this.tipo.usa_faixa_valor && this.faixaValor === "") {
        lista.push(this.tipo.rotulo_faixa_valor);
      }
      if (this.prazoCurto && this.justificativa.trim().length < 10) {
        lista.push("justificativa do prazo curto (mínimo de 10 caracteres)");
      }
      const semConfirmar = this.tipo.checklist.filter((item) => !this.checklist[item.codigo]).length;
      if (semConfirmar > 0) {
        lista.push(semConfirmar === 1 ? "1 confirmação" : semConfirmar + " confirmações");
      }
      return lista;
    },

    // O arquivo foi escolhido, mas não pode ser enviado.
    get problemaArquivo() {
      if (!this.arquivoInfo) {
        return "";
      }
      const problemas = [];
      if (this.arquivoInfo.tamanho > this.regrasAnexo.limite_bytes) {
        problemas.push("O arquivo passa de 4 MB.");
      }
      if (!this.extensaoArquivoValida) {
        problemas.push("Envie um arquivo PDF, DOC ou DOCX.");
      }
      return problemas.join(" ");
    },

    get podeEnviar() {
      return this.tipo !== null && this.faltas.length === 0 && this.problemaArquivo === "";
    },

    escolherTipo(codigo) {
      this.codigoTipo = codigo;
      const respostas = {};
      const checklist = {};
      if (this.tipo) {
        // Todas as chaves nascem aqui, para a reatividade do Alpine funcionar.
        for (const campo of this.tipo.campos) {
          if (campo.tipo !== "arquivo") {
            respostas[campo.codigo] = "";
          }
        }
        for (const item of this.tipo.checklist) {
          checklist[item.codigo] = false;
        }
      }
      this.respostas = respostas;
      this.checklist = checklist;
      this.faixaValor = "";
      this.dataLimite = "";
      this.justificativa = "";
      this.erros = {};
      this.erroGeral = "";
      this.origens = {};
      arquivoSelecionado = null;
      this.arquivoInfo = null;
      if (this.$refs.arquivo) {
        this.$refs.arquivo.value = "";
      }
    },

    // Conta caracteres como o servidor (um emoji vale 1, e não 2).
    get tamanhoTexto() {
      return Array.from(this.textoColado.trim()).length;
    },

    get contadorTexto() {
      return (
        this.tamanhoTexto.toLocaleString("pt-BR") +
        " de " +
        TAMANHO_MAXIMO_TEXTO_COLADO.toLocaleString("pt-BR") +
        " caracteres (mínimo de " +
        TAMANHO_MINIMO_TEXTO_COLADO +
        ")."
      );
    },

    get textoLongoDemais() {
      return this.tamanhoTexto > TAMANHO_MAXIMO_TEXTO_COLADO;
    },

    get avisoTextoLongo() {
      return "O texto passa do limite. Reduza antes de pedir a sugestão.";
    },

    get podeSugerir() {
      return (
        !this.sugerindo &&
        this.tamanhoTexto >= TAMANHO_MINIMO_TEXTO_COLADO &&
        !this.textoLongoDemais
      );
    },

    get tipoSugerido() {
      if (!this.sugestao) {
        return null;
      }
      return this.tipos.find((item) => item.codigo === this.sugestao.tipo) || null;
    },

    // O que aparece para conferência, já com os rótulos do formulário.
    get linhasSugestao() {
      const tipo = this.tipoSugerido;
      if (!tipo) {
        return [];
      }
      const linhas = [];
      const incluir = (chave, rotulo, valor, trecho) => {
        linhas.push({
          chave: chave,
          rotulo: rotulo,
          valor: valor,
          trecho: trecho,
          origem: trecho ? "Trecho: " + trecho : "",
        });
      };
      incluir("tipo", "Tipo de demanda", tipo.rotulo, "");
      if (this.sugestao.titulo) {
        incluir("titulo", "Resumo do pedido (redigido pela IA)", this.sugestao.titulo, "");
      }
      for (const sugerido of this.sugestao.campos) {
        const campo = tipo.campos.find((item) => item.codigo === sugerido.campo);
        if (!campo) {
          continue;
        }
        const opcao = campo.opcoes.find((item) => item.codigo === sugerido.valor);
        incluir("dados." + campo.codigo, campo.rotulo, opcao ? opcao.rotulo : sugerido.valor, sugerido.trecho);
      }
      const faixa = this.sugestao.faixa_valor;
      if (faixa) {
        const opcao = this.faixas.find((item) => item.codigo === faixa.valor);
        incluir("faixa_valor", tipo.rotulo_faixa_valor, opcao ? opcao.rotulo : faixa.valor, faixa.trecho);
      }
      const data = this.sugestao.data_limite;
      if (data) {
        const valor = data.valor ? formatarData(data.valor) : "não preenchida; escolha a data no formulário";
        incluir("data_limite", "Data-limite", valor, data.trecho);
      }
      return linhas;
    },

    usarTextoExemplo() {
      this.textoColado = montarTextoExemplo(this.hoje);
      this.sugestao = null;
      this.erroIA = "";
    },

    async sugerir() {
      if (!this.podeSugerir) {
        return;
      }
      this.sugestao = null;
      this.erroIA = "";
      this.sugerindo = true;
      const { status, dados } = await chamarApi("POST", "/api/ia/sugestao-pedido", {
        texto: this.textoColado,
      });
      this.sugerindo = false;

      if (status === 200 && dados && Array.isArray(dados.campos)) {
        this.sugestao = dados;
        return;
      }
      if (status === 401) {
        this.tratarSemSessao();
        return;
      }
      this.erroIA = this.mensagemDeFalhaIA(status, dados ? dados.detail : null);
    },

    mensagemDeFalhaIA(status, detalhe) {
      if (status === 429 && detalhe && Number.isInteger(detalhe.aguardar_segundos)) {
        return detalhe.mensagem + " Tente de novo em " + descreverEspera(detalhe.aguardar_segundos) + ".";
      }
      if (status === 422 && detalhe && detalhe.erros && detalhe.erros.texto) {
        return detalhe.erros.texto;
      }
      if (typeof detalhe === "string") {
        return detalhe;
      }
      return "Não foi possível obter a sugestão agora. Preencha o formulário normalmente.";
    },

    // Aplicar começa do formulário vazio: nada do que havia sobrevive.
    get temConteudo() {
      return (
        this.titulo.trim() !== "" ||
        Object.values(this.respostas).some((valor) => valor.trim() !== "") ||
        Object.values(this.checklist).some(Boolean) ||
        this.faixaValor !== "" ||
        this.dataLimite !== "" ||
        this.justificativa.trim() !== "" ||
        this.arquivoInfo !== null
      );
    },

    async aplicarSugestao() {
      const tipo = this.tipoSugerido;
      if (!tipo || this.sugerindo || this.enviando) {
        return;
      }
      if (
        this.temConteudo &&
        !confirm("Aplicar a sugestão apaga o que já está no formulário, inclusive o arquivo escolhido. Continuar?")
      ) {
        return;
      }
      const sugestao = this.sugestao;
      this.escolherTipo(tipo.codigo);
      this.titulo = "";
      // Os selects só aceitam o valor depois que as opções existem na tela.
      await this.$nextTick();

      const origens = {};
      if (sugestao.titulo) {
        this.titulo = sugestao.titulo;
        origens.titulo = "Título sugerido pela IA. Confira.";
      }
      for (const sugerido of sugestao.campos) {
        if (Object.prototype.hasOwnProperty.call(this.respostas, sugerido.campo)) {
          this.respostas[sugerido.campo] = sugerido.valor;
          origens["dados." + sugerido.campo] = "Sugerido a partir de: " + sugerido.trecho;
        }
      }
      if (sugestao.faixa_valor && tipo.usa_faixa_valor) {
        this.faixaValor = sugestao.faixa_valor.valor;
        origens.faixa_valor = "Sugerido a partir de: " + sugestao.faixa_valor.trecho;
      }
      const data = sugestao.data_limite;
      if (data && data.valor) {
        this.dataLimite = data.valor;
        origens.data_limite = "Sugerido a partir de: " + data.trecho;
      } else if (data) {
        origens.data_limite = "A data não foi preenchida. Trecho encontrado: " + data.trecho;
      }
      this.origens = origens;
    },

    origemDe(chave) {
      return this.origens[chave] || "";
    },

    escolherArquivo(evento) {
      const arquivos = evento.target.files;
      arquivoSelecionado = arquivos && arquivos.length > 0 ? arquivos[0] : null;
      this.arquivoInfo = arquivoSelecionado
        ? { nome: arquivoSelecionado.name, tamanho: arquivoSelecionado.size }
        : null;
    },

    erroDe(chave) {
      return this.erros[chave] || "";
    },

    montarCorpo() {
      const dados = {};
      for (const campo of this.tipo.campos) {
        if (campo.tipo === "arquivo") {
          continue;
        }
        const valor = (this.respostas[campo.codigo] || "").trim();
        if (valor !== "") {
          dados[campo.codigo] = valor;
        }
      }
      const checklist = {};
      for (const item of this.tipo.checklist) {
        checklist[item.codigo] = this.checklist[item.codigo] === true;
      }
      const corpo = {
        tipo: this.tipo.codigo,
        titulo: this.titulo.trim(),
        dados: dados,
        checklist: checklist,
        faixa_valor: this.tipo.usa_faixa_valor && this.faixaValor !== "" ? this.faixaValor : null,
        data_limite: this.dataLimite !== "" ? this.dataLimite : null,
        justificativa_prazo_curto: this.prazoCurto ? this.justificativa : null,
      };
      // Fora da apresentação o servidor recusa estes campos: nem vão no envio.
      if (this.usuario.apresentacao) {
        corpo.nome_informado = this.nomeInformado.trim();
        corpo.empresa_informada = this.empresaInformada.trim();
      }
      return corpo;
    },

    async enviar() {
      if (!this.podeEnviar || this.enviando) {
        return;
      }
      this.erros = {};
      this.erroGeral = "";
      this.enviando = true;
      const formulario = new FormData();
      formulario.append("pedido", JSON.stringify(this.montarCorpo()));
      if (this.campoArquivo && arquivoSelecionado) {
        formulario.append("arquivo", arquivoSelecionado, arquivoSelecionado.name);
      }
      const { status, dados } = await chamarApi("POST", "/api/pedidos", formulario);
      this.enviando = false;

      if (status === 201) {
        if (dados && Number.isInteger(dados.id)) {
          location.assign("/solicitante?criado=" + dados.id);
        } else {
          location.assign("/solicitante");
        }
        return;
      }
      if (status === 401) {
        this.tratarSemSessao();
        return;
      }
      // Limite de pedidos da apresentação.
      if (status === 409 && dados && typeof dados.detail === "string") {
        this.erroGeral = dados.detail;
        return;
      }
      if (status === 422 && dados && dados.detail && typeof dados.detail === "object" && !Array.isArray(dados.detail)) {
        this.erros = dados.detail.erros || {};
        this.erroGeral = typeof dados.detail.mensagem === "string" ? dados.detail.mensagem : "Confira os campos destacados.";
        return;
      }
      if (status === 422) {
        this.erroGeral = "Confira os campos do formulário.";
        return;
      }
      if (status === 400) {
        this.erroGeral = "Não foi possível processar o envio. Recarregue a página e tente de novo.";
        return;
      }
      if (status === 413) {
        this.erroGeral = "O arquivo é grande demais (máximo de 4 MB).";
        return;
      }
      if (status === 503) {
        this.erroGeral = dados && typeof dados.detail === "string"
          ? dados.detail
          : "Serviço indisponível no momento. Tente novamente em instantes.";
        return;
      }
      if (status === 403 && dados && typeof dados.detail === "string") {
        this.erroGeral = dados.detail;
        return;
      }
      this.erroGeral = "Não foi possível enviar agora. Tente novamente.";
    },
  };
}
