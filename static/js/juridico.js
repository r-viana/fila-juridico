// Tela da fila do Jurídico. A ordem, os pontos e as ações possíveis vêm do servidor.

const ROTULOS_FAIXA_PRAZO = {
  vencido: "Vencido",
  vence_hoje: "Vence hoje",
  critico: "Crítico",
  em_breve: "Vence em breve",
  longo_prazo: "Longo prazo",
};

function textoPrazo(dias) {
  const contagem = Math.abs(dias) === 1 ? "1 dia" : Math.abs(dias) + " dias";
  if (dias < 0) {
    return "Vencido há " + contagem;
  }
  if (dias === 0) {
    return "Vence hoje";
  }
  return "Vence em " + contagem;
}

function mensagemDeErroDaAcao(status, dados) {
  const detalhe = dados ? dados.detail : null;
  if (status === 422 && detalhe && !Array.isArray(detalhe) && typeof detalhe === "object") {
    return [detalhe.mensagem].concat(Object.values(detalhe.erros || {})).join(" ");
  }
  if (typeof detalhe === "string") {
    return detalhe;
  }
  return "Não foi possível concluir a ação agora. Tente novamente.";
}

// Um rascunho por ação, para um texto nunca ser enviado pelo botão de outra.
function criarEstadoDoPedido() {
  return {
    complemento: "",
    retomada: "",
    conclusao: "",
    cancelamento: "",
    motivo: "",
    erro: "",
    enviando: false,
  };
}

function paginaJuridico() {
  return {
    usuario: null,
    carregando: true,
    atualizando: false,
    erroCarga: "",
    fila: null,
    mostrarRegra: false,
    aviso: "",
    avisoErro: "",
    // Tudo abaixo é separado por id de pedido.
    estados: {},
    abertos: {},
    detalhes: {},
    errosDetalhe: {},
    baixando: {},
    errosDownload: {},

    async init() {
      this.usuario = await exigirPerfil(["juridico"]);
      if (!this.usuario) {
        return;
      }
      await this.carregar();
    },

    get secoes() {
      return this.fila ? this.fila.secoes : [];
    },

    get cartoes() {
      return this.secoes.flatMap((secao) => secao.pedidos);
    },

    // A posição numera só as seções ativas: quem aguarda o solicitante não está na vez.
    get posicoes() {
      const posicoes = {};
      let posicao = 0;
      for (const secao of this.secoes) {
        if (secao.codigo === "aguardando") {
          continue;
        }
        for (const cartao of secao.pedidos) {
          posicao += 1;
          posicoes[cartao.id] = posicao;
        }
      }
      return posicoes;
    },

    naFila(id) {
      return this.cartoes.some((cartao) => cartao.id === id);
    },

    async atualizar() {
      this.aviso = "";
      this.avisoErro = "";
      for (const estado of Object.values(this.estados)) {
        estado.erro = "";
      }
      this.atualizando = true;
      await this.carregar();
      this.atualizando = false;
    },

    async carregar() {
      const { status, dados } = await chamarApi("GET", "/api/fila");
      this.carregando = false;
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status !== 200 || !dados || !Array.isArray(dados.secoes)) {
        this.erroCarga = "Não foi possível carregar a fila. Use o botão Atualizar.";
        return;
      }
      this.erroCarga = "";
      const novos = dados.secoes.flatMap((secao) => secao.pedidos);
      // Os estados nascem antes de a fila ser desenhada.
      for (const cartao of novos) {
        if (!this.estados[cartao.id]) {
          this.estados[cartao.id] = criarEstadoDoPedido();
        }
      }
      this.fila = dados;
      this.descartarRascunhosVencidos(novos);
      // O detalhe é buscado de novo: as ações possíveis podem ter mudado.
      await Promise.all(
        novos.filter((cartao) => this.abertos[cartao.id]).map((cartao) => this.buscarDetalhe(cartao.id))
      );
    },

    descartarRascunhosVencidos(cartoes) {
      const porId = new Map(cartoes.map((cartao) => [String(cartao.id), cartao]));
      for (const [id, estado] of Object.entries(this.estados)) {
        const cartao = porId.get(id);
        if (!cartao) {
          Object.assign(estado, { complemento: "", retomada: "", conclusao: "", cancelamento: "", motivo: "" });
          this.abertos[id] = false;
          continue;
        }
        if (cartao.status !== "em_analise") {
          estado.complemento = "";
          estado.conclusao = "";
        }
        if (cartao.status !== "aguardando_solicitante") {
          estado.retomada = "";
        }
      }
    },

    async buscarDetalhe(id) {
      const { status, dados } = await chamarApi("GET", "/api/pedidos/" + id);
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200 && dados) {
        this.detalhes[id] = dados;
        this.errosDetalhe[id] = "";
        return;
      }
      this.errosDetalhe[id] = "Não foi possível carregar os detalhes.";
    },

    async alternar(id) {
      this.abertos[id] = !this.abertos[id];
      if (this.abertos[id]) {
        await this.buscarDetalhe(id);
      }
    },

    pode(id, acao) {
      const detalhe = this.detalhes[id];
      return Boolean(detalhe) && detalhe.acoes.includes(acao);
    },

    ajusteAtual(id) {
      const detalhe = this.detalhes[id];
      return detalhe && detalhe.ajuste ? detalhe.ajuste.ajuste : "normal";
    },

    async executarAcao(id, caminho, corpo, confirmacao, campoRascunho) {
      const estado = this.estados[id];
      if (!estado || estado.enviando) {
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
        if (campoRascunho) {
          estado[campoRascunho] = "";
        }
        this.aviso = "Pedido #" + id + ": " + confirmacao;
        await this.carregar();
      } else {
        const mensagem = mensagemDeErroDaAcao(status, dados);
        estado.erro = mensagem;
        if (status === 409 || status === 404) {
          await this.carregar();
          // Se o cartão saiu da fila, o erro precisa aparecer em outro lugar.
          if (!this.naFila(id)) {
            this.avisoErro = "Pedido #" + id + ": " + mensagem;
          }
        }
      }
      estado.enviando = false;
    },

    assumir(id, deOutro) {
      return this.executarAcao(id, "assumir", { de_outro: deOutro }, "agora é seu.", null);
    },

    pedirComplemento(id) {
      const corpo = { status: "aguardando_solicitante", mensagem: this.estados[id].complemento };
      return this.executarAcao(id, "status", corpo, "complemento pedido ao solicitante.", "complemento");
    },

    retomar(id) {
      const corpo = { status: "em_analise", mensagem: this.estados[id].retomada };
      return this.executarAcao(id, "status", corpo, "análise retomada.", "retomada");
    },

    concluir(id) {
      const corpo = { status: "concluida", mensagem: this.estados[id].conclusao };
      return this.executarAcao(id, "status", corpo, "concluído.", "conclusao");
    },

    cancelar(id) {
      const corpo = { mensagem: this.estados[id].cancelamento };
      return this.executarAcao(id, "cancelar", corpo, "cancelado.", "cancelamento");
    },

    ajustar(id, ajuste) {
      const corpo = { ajuste: ajuste, motivo: this.estados[id].motivo };
      return this.executarAcao(id, "prioridade", corpo, "prioridade ajustada.", "motivo");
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
