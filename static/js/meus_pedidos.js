function mensagemDeErroDoEnvio(status, dados) {
  const detalhe = dados ? dados.detail : null;
  if (status === 422 && detalhe && !Array.isArray(detalhe) && typeof detalhe === "object") {
    return [detalhe.mensagem].concat(Object.values(detalhe.erros || {})).join(" ");
  }
  if (status === 413) {
    return "O arquivo é grande demais (máximo de 4 MB).";
  }
  if (status === 400) {
    return "Não foi possível processar o envio. Recarregue a página e tente de novo.";
  }
  if (typeof detalhe === "string") {
    return detalhe;
  }
  return "Não foi possível enviar agora. Tente novamente.";
}

function criarEstadoDoPedido() {
  return {
    resposta: "",
    arquivoInfo: null,
    motivoCancelamento: "",
    cancelando: false,
    erro: "",
    enviando: false,
  };
}

function paginaMeusPedidos() {
  // Os File ficam fora do estado reativo, como em novo_pedido.js: o Alpine embrulha
  // objetos em Proxy, e FormData.append recusa um File embrulhado. Um por pedido.
  const arquivos = new Map();

  return {
    usuario: null,
    pedidos: [],
    carregando: true,
    erroCarga: "",
    aviso: "",
    regrasAnexo: { limite_bytes: 0, extensoes: [] },
    estados: {},
    abertos: {},
    baixando: {},
    errosDownload: {},

    async init() {
      this.usuario = await exigirPerfil(["solicitante"]);
      if (!this.usuario) {
        return;
      }
      const criado = new URLSearchParams(location.search).get("criado");
      if (criado !== null && /^\d+$/.test(criado)) {
        this.aviso = "Pedido #" + criado + " enviado ao Jurídico.";
      }
      if (location.search) {
        history.replaceState(null, "", "/solicitante");
      }
      await this.carregarRegrasAnexo();
      await this.carregar();
    },

    // Se falhar, o campo de arquivo fica sem filtro; quem valida é o servidor.
    async carregarRegrasAnexo() {
      const { status, dados } = await chamarApi("GET", "/api/tipos-demanda");
      if (status === 200 && dados && dados.anexo) {
        this.regrasAnexo = dados.anexo;
      }
    },

    async carregar() {
      const { status, dados } = await chamarApi("GET", "/api/meus-pedidos");
      this.carregando = false;
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200 && Array.isArray(dados)) {
        for (const pedido of dados) {
          this.prepararEstado(pedido);
        }
        this.pedidos = dados;
        this.erroCarga = "";
        return;
      }
      this.erroCarga = "Não foi possível carregar os seus pedidos. Recarregue a página.";
    },

    // Cria o estado do pedido e descarta o rascunho do que ele já não aceita.
    prepararEstado(pedido) {
      if (!this.estados[pedido.id]) {
        this.estados[pedido.id] = criarEstadoDoPedido();
      }
      const estado = this.estados[pedido.id];
      if (!pedido.acoes.includes("responder")) {
        estado.resposta = "";
        estado.arquivoInfo = null;
        arquivos.delete(pedido.id);
      }
      if (!pedido.acoes.includes("cancelar")) {
        estado.motivoCancelamento = "";
        estado.cancelando = false;
      }
    },

    get grupos() {
      const grupos = [
        {
          codigo: "acao",
          titulo: "Ação necessária",
          destaque: true,
          pedidos: this.pedidos.filter((pedido) => pedido.status === "aguardando_solicitante"),
        },
        {
          codigo: "andamento",
          titulo: "Em andamento",
          destaque: false,
          pedidos: this.pedidos.filter(
            (pedido) => pedido.status === "recebida" || pedido.status === "em_analise"
          ),
        },
        {
          codigo: "encerrados",
          titulo: "Encerrados",
          destaque: false,
          pedidos: this.pedidos.filter(
            (pedido) => pedido.status === "concluida" || pedido.status === "cancelada"
          ),
        },
      ];
      return grupos.filter((grupo) => grupo.pedidos.length > 0);
    },

    novoPedido() {
      location.assign("/solicitante/novo");
    },

    alternar(id) {
      this.abertos[id] = !this.abertos[id];
    },

    escolherArquivo(id, evento) {
      const escolhidos = evento.target.files;
      const arquivo = escolhidos && escolhidos.length > 0 ? escolhidos[0] : null;
      if (arquivo) {
        arquivos.set(id, arquivo);
      } else {
        arquivos.delete(id);
      }
      this.estados[id].arquivoInfo = arquivo ? { nome: arquivo.name, tamanho: arquivo.size } : null;
    },

    responder(id) {
      const formulario = new FormData();
      formulario.append("resposta", this.estados[id].resposta);
      const arquivo = arquivos.get(id);
      if (arquivo) {
        formulario.append("arquivo", arquivo, arquivo.name);
      }
      return this.enviarAcao(id, "complemento", formulario, "resposta enviada ao Jurídico.");
    },

    cancelar(id) {
      const corpo = { mensagem: this.estados[id].motivoCancelamento };
      return this.enviarAcao(id, "cancelar", corpo, "cancelado.");
    },

    // Em erro, o texto digitado permanece; o rascunho só some no sucesso ou quando o
    // pedido deixa de aceitar a ação.
    async enviarAcao(id, caminho, corpo, confirmacao) {
      const estado = this.estados[id];
      if (estado.enviando) {
        return;
      }
      estado.enviando = true;
      estado.erro = "";
      this.aviso = "";
      const { status, dados } = await chamarApi("POST", "/api/pedidos/" + id + "/" + caminho, corpo);
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200) {
        if (caminho === "complemento") {
          estado.resposta = "";
          estado.arquivoInfo = null;
          arquivos.delete(id);
        } else {
          estado.motivoCancelamento = "";
          estado.cancelando = false;
        }
        this.aviso = "Pedido #" + id + ": " + confirmacao;
        await this.carregar();
      } else {
        estado.erro = mensagemDeErroDoEnvio(status, dados);
        if (status === 409 || status === 404) {
          await this.carregar();
        }
      }
      estado.enviando = false;
    },

    async baixar(anexo) {
      this.baixando[anexo.id] = true;
      this.errosDownload[anexo.id] = "";
      const erro = await baixarAnexo(anexo);
      this.baixando[anexo.id] = false;
      this.errosDownload[anexo.id] = erro || "";
    },
  };
}
