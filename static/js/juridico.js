// Tela do Jurídico. A ordem, os pontos, os totais e as ações possíveis vêm do servidor.

const NOMES_LISTA = {
  recebidos: "Pedidos recebidos",
  atendimento: "Em atendimento",
};

const ROTULOS_AJUSTE_FILA = {
  topo: "Enviado ao topo",
  fim: "Enviado ao fim",
};

const STATUS_ENCERRADOS = ["concluida", "cancelada"];
const FILTRO_SEM_RESPONSAVEL = "sem";
const PREFIXO_FILTRO_NOME = "nome:";

function contarDias(dias) {
  return Math.abs(dias) === 1 ? "1 dia" : Math.abs(dias) + " dias";
}

function contarVencidos(quantidade) {
  return quantidade === 1 ? "1 vencido" : quantidade + " vencidos";
}

function textoPrazo(dias) {
  if (dias < 0) {
    return contarDias(dias) + " de atraso";
  }
  return dias === 0 ? "Vence hoje" : "Vence em " + contarDias(dias);
}

function tomDoPrazo(faixa) {
  if (faixa === "vencido" || faixa === "vence_hoje") {
    return "atraso";
  }
  return faixa === "critico" ? "perto" : "";
}

function formatarDiaCurto(dataIso) {
  return formatarData(dataIso).slice(0, 5);
}

// "AAAA-MM-DD" do instante no fuso de São Paulo, para comparar com o "hoje" do servidor.
function diaEmSaoPaulo(iso) {
  return new Date(iso).toLocaleDateString("en-CA", { timeZone: "America/Sao_Paulo" });
}

function formatarDiaDoInstante(iso) {
  return typeof iso === "string" ? formatarDiaCurto(diaEmSaoPaulo(iso)) : "";
}

function formatarInclusao(iso, hoje) {
  if (diaEmSaoPaulo(iso) !== hoje) {
    return formatarDiaDoInstante(iso);
  }
  const hora = new Date(iso).toLocaleTimeString("pt-BR", {
    timeZone: "America/Sao_Paulo",
    hour: "2-digit",
    minute: "2-digit",
  });
  return "hoje, " + hora;
}

// Sem acento e sem diferença de maiúsculas, para a busca.
function normalizarBusca(texto) {
  return String(texto).normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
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
    // Rota: pedidoId nulo é a lista; "lista" é a última lista visitada (nula se a tela
    // foi aberta direto em um pedido).
    pedidoId: null,
    lista: null,
    // Busca e filtros ficam fora da rota: continuam ao voltar de um pedido.
    busca: "",
    filtroTipo: "",
    filtroResponsavel: "",
    // Tudo abaixo é separado por id de pedido.
    estados: {},
    formularios: {},
    detalhes: {},
    errosDetalhe: {},
    baixando: {},
    errosDownload: {},

    async init() {
      this.usuario = await exigirPerfil(["juridico"]);
      if (!this.usuario) {
        return;
      }
      this.lerRota();
      window.addEventListener("hashchange", () => this.mudarDeRota());
      await this.carregar();
    },

    lerRota() {
      const pedido = /^#pedido\/([1-9]\d{0,8})$/.exec(location.hash);
      if (pedido) {
        const id = Number(pedido[1]);
        this.prepararEstado(id);
        this.pedidoId = id;
        return;
      }
      this.pedidoId = null;
      this.lista = location.hash === "#atendimento" ? "atendimento" : "recebidos";
    },

    async mudarDeRota() {
      this.aviso = "";
      this.avisoErro = "";
      this.lerRota();
      window.scrollTo(0, 0);
      if (this.pedidoId !== null) {
        await this.buscarDetalhe(this.pedidoId);
      }
    },

    abrirPedido(id) {
      location.hash = "pedido/" + id;
    },

    prepararEstado(id) {
      if (!this.estados[id]) {
        this.estados[id] = criarEstadoDoPedido();
      }
    },

    // ------------------------------------------------------------------ listas

    get cartoes() {
      return this.fila ? this.fila.secoes.flatMap((secao) => secao.pedidos) : [];
    },

    get listaAtual() {
      if (this.lista) {
        return this.lista;
      }
      const pedido = this.cartaoDoPedido(this.pedidoId) || this.detalhes[this.pedidoId];
      return pedido && pedido.status !== "recebida" ? "atendimento" : "recebidos";
    },

    get nomeDaLista() {
      return NOMES_LISTA[this.listaAtual];
    },

    pertenceALista(cartao, lista) {
      return lista === "recebidos" ? cartao.status === "recebida" : cartao.status !== "recebida";
    },

    get totalDaLista() {
      return this.cartoes.filter((cartao) => this.pertenceALista(cartao, this.listaAtual)).length;
    },

    // As seções e a ordem são as do servidor; aqui só se separa por lista e se filtra.
    get secoesVisiveis() {
      if (!this.fila) {
        return [];
      }
      return this.fila.secoes
        .map((secao) => ({
          codigo: secao.codigo,
          titulo: secao.titulo,
          pedidos: secao.pedidos.filter(
            (cartao) => this.pertenceALista(cartao, this.listaAtual) && this.passaNosFiltros(cartao)
          ),
        }))
        .filter((secao) => secao.pedidos.length > 0);
    },

    get totalVisivel() {
      return this.secoesVisiveis.reduce((soma, secao) => soma + secao.pedidos.length, 0);
    },

    get filtrando() {
      return Boolean(this.busca.trim() || this.filtroTipo || this.filtroResponsavel);
    },

    passaNosFiltros(cartao) {
      if (this.filtroTipo && cartao.tipo_rotulo !== this.filtroTipo) {
        return false;
      }
      if (this.filtroResponsavel === FILTRO_SEM_RESPONSAVEL) {
        if (cartao.responsavel_nome) {
          return false;
        }
      } else if (
        this.filtroResponsavel &&
        PREFIXO_FILTRO_NOME + cartao.responsavel_nome !== this.filtroResponsavel
      ) {
        return false;
      }
      const termo = normalizarBusca(this.busca);
      if (!termo) {
        return true;
      }
      return [
        "#" + cartao.id,
        cartao.titulo,
        cartao.solicitante_nome,
        ROTULOS_AREA[cartao.solicitante_area] || "",
        cartao.responsavel_nome || "",
      ].some((campo) => normalizarBusca(campo).includes(termo));
    },

    limparFiltros() {
      this.busca = "";
      this.filtroTipo = "";
      this.filtroResponsavel = "";
    },

    // A opção escolhida continua na lista mesmo que nenhum pedido a tenha mais.
    get opcoesTipo() {
      const rotulos = new Set(this.cartoes.map((cartao) => cartao.tipo_rotulo));
      if (this.filtroTipo) {
        rotulos.add(this.filtroTipo);
      }
      return Array.from(rotulos).sort((a, b) => a.localeCompare(b, "pt-BR"));
    },

    get opcoesResponsavel() {
      const nomes = new Set(
        this.cartoes.map((cartao) => cartao.responsavel_nome).filter(Boolean)
      );
      if (this.filtroResponsavel.startsWith(PREFIXO_FILTRO_NOME)) {
        nomes.add(this.filtroResponsavel.slice(PREFIXO_FILTRO_NOME.length));
      }
      return Array.from(nomes)
        .sort((a, b) => a.localeCompare(b, "pt-BR"))
        .map((nome) => ({ valor: PREFIXO_FILTRO_NOME + nome, rotulo: nome }));
    },

    // ------------------------------------------------------------------ posição

    // A posição é da fila toda e não muda com filtro. Quem aguarda o solicitante não
    // está na vez.
    get posicoes() {
      const posicoes = {};
      let posicao = 0;
      for (const secao of this.fila ? this.fila.secoes : []) {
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

    // Aviso quando o primeiro da fila não está à vista: outra lista ou filtro.
    get atacarFora() {
      const posicoes = this.posicoes;
      const cartao = this.cartoes.find((item) => posicoes[item.id] === 1);
      if (!cartao) {
        return null;
      }
      if (!this.pertenceALista(cartao, this.listaAtual)) {
        const outra = this.listaAtual === "recebidos" ? "Em atendimento" : "Recebidos";
        return { id: cartao.id, titulo: cartao.titulo, onde: "está em " + outra };
      }
      if (!this.passaNosFiltros(cartao)) {
        return { id: cartao.id, titulo: cartao.titulo, onde: "está oculto pelos filtros" };
      }
      return null;
    },

    // ------------------------------------------------------------------ textos

    destaquePrazo(cartao) {
      return cartao.dias_para_vencer === 0 ? "Hoje" : contarDias(cartao.dias_para_vencer);
    },

    apoioPrazo(cartao) {
      return cartao.dias_para_vencer < 0 ? "de atraso" : formatarDiaCurto(cartao.data_limite);
    },

    textoResponsavel(cartao) {
      if (!cartao.responsavel_nome) {
        return "Sem responsável";
      }
      return cartao.sou_responsavel ? "Você" : cartao.responsavel_nome;
    },

    textoSolicitante(pedido) {
      const area = ROTULOS_AREA[pedido.solicitante_area];
      return pedido.solicitante_nome + (area ? ", " + area : "");
    },

    textoAjuste(ajuste) {
      if (!ajuste) {
        return "";
      }
      return (
        (ROTULOS_AJUSTE_FILA[ajuste.ajuste] || ajuste.ajuste) +
        " por " + ajuste.autor_nome + " em " + formatarDataHora(ajuste.criado_em)
      );
    },

    // Na lista, os motivos vão sem pontos; o texto completo fica na tela do pedido.
    textoMotivos(cartao) {
      const curtos = cartao.motivos.map((motivo) =>
        motivo.replace(/: \+\d+$/, "").replace(/^(Risco \S+) \(.*\)$/, "$1"),
      );
      return curtos.join(". ") + ".";
    },

    // ------------------------------------------------------------------ tela do pedido

    get idsAbertos() {
      return this.pedidoId === null ? [] : [this.pedidoId];
    },

    naFila(id) {
      return this.cartoes.some((cartao) => cartao.id === id);
    },

    // Nulo quando o pedido não está na fila ou o detalhe, mais novo, já o dá por encerrado.
    cartaoDoPedido(id) {
      const detalhe = this.detalhes[id];
      if (detalhe && STATUS_ENCERRADOS.includes(detalhe.status)) {
        return null;
      }
      return this.cartoes.find((cartao) => cartao.id === id) || null;
    },

    avisoForaDaFila(id) {
      const detalhe = this.detalhes[id];
      if (!this.fila || !detalhe || this.cartaoDoPedido(id)) {
        return "";
      }
      if (STATUS_ENCERRADOS.includes(detalhe.status)) {
        return (
          "Este pedido saiu da fila: " + ROTULOS_STATUS[detalhe.status] +
          ". A tela continua aberta para consulta."
        );
      }
      return "Este pedido não está na fila carregada. Use o botão Atualizar.";
    },

    resumoDoPedido(detalhe) {
      const cartao = this.cartaoDoPedido(detalhe.id);
      let responsavel = detalhe.responsavel_nome || "sem responsável";
      if (cartao && cartao.sou_responsavel && cartao.responsavel_nome === detalhe.responsavel_nome) {
        responsavel = "você";
      }
      return (
        detalhe.tipo_rotulo + ". Pedido de " + this.textoSolicitante(detalhe) +
        ", incluído em " + formatarDiaDoInstante(detalhe.criado_em) +
        ". Situação: " + (ROTULOS_STATUS[detalhe.status] || detalhe.status) +
        ". Responsável: " + responsavel + "."
      );
    },

    // ------------------------------------------------------------------ carga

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
      } else {
        this.erroCarga = "";
        const novos = dados.secoes.flatMap((secao) => secao.pedidos);
        // Os estados nascem antes de a fila ser desenhada.
        for (const cartao of novos) {
          this.prepararEstado(cartao.id);
        }
        this.fila = dados;
        this.descartarRascunhosVencidos(novos);
      }
      // O detalhe é buscado de novo: as ações possíveis podem ter mudado.
      if (this.pedidoId !== null) {
        await this.buscarDetalhe(this.pedidoId);
      }
    },

    descartarRascunhosVencidos(cartoes) {
      const porId = new Map(cartoes.map((cartao) => [String(cartao.id), cartao]));
      for (const [id, estado] of Object.entries(this.estados)) {
        const cartao = porId.get(id);
        if (!cartao) {
          Object.assign(estado, { complemento: "", retomada: "", conclusao: "", cancelamento: "", motivo: "" });
          this.formularios[id] = "";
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
      if (status === 404) {
        delete this.detalhes[id];
        this.errosDetalhe[id] = "Pedido não encontrado.";
        return;
      }
      this.errosDetalhe[id] = "Não foi possível carregar os detalhes. Use o botão Atualizar.";
    },

    // ------------------------------------------------------------------ ações

    pode(id, acao) {
      const detalhe = this.detalhes[id];
      return Boolean(detalhe) && detalhe.acoes.includes(acao);
    },

    alternarFormulario(id, acao) {
      this.formularios[id] = this.formularios[id] === acao ? "" : acao;
    },

    formularioAberto(id, acao) {
      return this.formularios[id] === acao && this.pode(id, acao);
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
          this.formularios[id] = "";
        }
        this.aviso = "Pedido #" + id + ": " + confirmacao;
        await this.carregar();
      } else {
        const mensagem = mensagemDeErroDaAcao(status, dados);
        estado.erro = mensagem;
        if (status === 409 || status === 404) {
          await this.carregar();
        }
        // Quem já saiu da tela do pedido não veria o erro junto das ações.
        if (this.pedidoId !== id) {
          this.avisoErro = "Pedido #" + id + ": " + mensagem;
        }
      }
      estado.enviando = false;
    },

    assumir(id, deOutro) {
      return this.executarAcao(id, "assumir", { de_outro: deOutro }, "agora é seu.", null);
    },

    pedirInformacoes(id) {
      const corpo = { status: "aguardando_solicitante", mensagem: this.estados[id].complemento };
      return this.executarAcao(id, "status", corpo, "informações pedidas ao solicitante.", "complemento");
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
