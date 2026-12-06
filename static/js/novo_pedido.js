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
      arquivoSelecionado = null;
      this.arquivoInfo = null;
      if (this.$refs.arquivo) {
        this.$refs.arquivo.value = "";
      }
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
