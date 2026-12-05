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
    avisoErro: "",
    // Rota: nulo é a lista; um número é o pedido aberto por #pedido/<id>.
    pedidoId: null,
    regrasAnexo: { limite_bytes: 0, extensoes: [] },
    estados: {},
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
        history.replaceState(null, "", "/solicitante" + location.hash);
      }
      this.lerRota();
      window.addEventListener("hashchange", () => this.mudarDeRota());
      await this.carregarRegrasAnexo();
      await this.carregar();
    },

    lerRota() {
      const pedido = /^#pedido\/([1-9]\d{0,8})$/.exec(location.hash);
      this.pedidoId = pedido ? Number(pedido[1]) : null;
    },

    mudarDeRota() {
      this.aviso = "";
      this.avisoErro = "";
      this.lerRota();
      window.scrollTo(0, 0);
    },

    abrirPedido(id) {
      location.hash = "pedido/" + id;
    },

    // A lista traz todos os pedidos do solicitante: fora dela, o pedido não é dele ou não existe.
    get pedidoNaoEncontrado() {
      return (
        !this.carregando &&
        !this.erroCarga &&
        this.pedidoId !== null &&
        !this.pedidos.some((pedido) => pedido.id === this.pedidoId)
      );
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
          pedidos: this.pedidos.filter((pedido) => pedido.status === "aguardando_solicitante"),
        },
        {
          codigo: "andamento",
          titulo: "Em andamento",
          pedidos: this.pedidos.filter(
            (pedido) => pedido.status === "recebida" || pedido.status === "em_analise"
          ),
        },
        {
          codigo: "encerrados",
          titulo: "Encerrados",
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

    textoPedidoDoJuridico(pedido) {
      if (pedido.status !== "aguardando_solicitante" || !pedido.acao_necessaria) {
        return "";
      }
      return "O Jurídico pediu: " + pedido.acao_necessaria;
    },

    textoAjuste(pedido) {
      if (!pedido.ajuste) {
        return "";
      }
      const destino = pedido.ajuste.ajuste === "topo" ? "topo" : "fim";
      return "O Jurídico moveu este pedido para o " + destino + " da fila: " + pedido.ajuste.motivo;
    },

    resumoDoPedido(pedido) {
      return (
        pedido.tipo_rotulo + ". Aberto em " + formatarDataHora(pedido.criado_em) +
        ". Situação: " + (ROTULOS_STATUS[pedido.status] || pedido.status) + ". " +
        (pedido.responsavel_nome ? "Responsável: " + pedido.responsavel_nome + "." : "Aguardando atribuição.")
      );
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
      this.avisoErro = "";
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
        // Quem já saiu da tela do pedido não veria o erro junto do formulário.
        if (this.pedidoId !== id) {
          this.avisoErro = "Pedido #" + id + ": " + estado.erro;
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
