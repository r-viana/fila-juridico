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

const ROTULOS_MARCA = {
  novo: "Chegou agora",
  atualizado: "Novo comentário",
};

// Cada rascunho, a ação que o envia e as situações em que ela existe.
const RASCUNHOS = [
  { campo: "complemento", acao: "pedir_complemento", rotulo: "Pedido de informações", status: ["em_analise"] },
  { campo: "retomada", acao: "retomar_analise", rotulo: "Retomada da análise", status: ["aguardando_solicitante"] },
  { campo: "conclusao", acao: "concluir", rotulo: "Mensagem de conclusão", status: ["em_analise"] },
  {
    campo: "motivo",
    acao: "ajustar_prioridade",
    rotulo: "Motivo do ajuste de prioridade",
    status: ["recebida", "em_analise", "aguardando_solicitante"],
  },
  {
    campo: "cancelamento",
    acao: "cancelar",
    rotulo: "Motivo do cancelamento",
    status: ["recebida", "em_analise", "aguardando_solicitante"],
  },
  {
    campo: "comentario",
    acao: "comentar",
    rotulo: "Comentário",
    status: ["recebida", "em_analise", "aguardando_solicitante"],
  },
];

// ---------------------------------------------------------------- conferência da minuta

// Folga acima dos 30 s do cliente da Groq e dos limites do servidor.
const TEMPO_LIMITE_CONFERENCIA_MS = 90000;
// Acima disto, ou depois de ESPERAS_SEGUIDAS_MAXIMAS esperas sem uma parte concluída, o laço
// para e a pessoa decide se continua.
const ESPERA_AUTOMATICA_MAXIMA_S = 120;
const ESPERAS_SEGUIDAS_MAXIMAS = 3;
const FALHAS_DE_REDE_SEGUIDAS_MAXIMAS = 2;

const ROTULOS_SITUACAO = {
  confere: "Confere",
  diverge: "Diverge",
  confira: "Confira",
  nao_encontrado: "Não encontrado no documento",
  nao_comparavel: "Não foi possível comparar",
};

const MENSAGEM_CONFERENCIA_FALHA = "Não foi possível conferir agora. Tente de novo.";
const MENSAGEM_CONFERENCIA_SEM_RESPOSTA =
  "O servidor não respondeu. Confira a conexão e tente de novo.";
const MENSAGEM_CONFERENCIA_PARADA = "A conferência não avançou. Tente de novo.";
const MENSAGEM_CONFERENCIA_SUMIU = "Anexo não encontrado. Ele pode ter sido apagado ao restaurar a demonstração.";
const MENSAGEM_CONFERENCIA_SEM_PERMISSAO = "Você não tem permissão para conferir este anexo.";

function criarEstadoDaConferencia() {
  return {
    // Espelho da resposta do servidor.
    estado: "nao_iniciada",
    partes_concluidas: 0,
    partes_total: null,
    anexo_de_complemento: false,
    resultado: null,
    // Só da tela.
    analisando: false,
    espera: 0,
    pausa: 0,
    mensagem: "",
    podeTentar: false,
    recusada: false,
    sumiu: false,
  };
}

// Valor de leitura para anexo ainda sem estado: nunca é alterado.
const CONFERENCIA_VAZIA = criarEstadoDaConferencia();

function formatarEspera(segundos) {
  if (segundos < 90) {
    return segundos + (segundos === 1 ? " segundo" : " segundos");
  }
  if (segundos < 5400) {
    return Math.round(segundos / 60) + " minutos";
  }
  const horas = Math.round(segundos / 3600);
  return horas + (horas === 1 ? " hora" : " horas");
}

function textoDePaginas(paginas) {
  if (!Array.isArray(paginas) || paginas.length === 0) {
    return "";
  }
  return (paginas.length === 1 ? "página " : "páginas ") + paginas.join(", ");
}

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
    comentario: "",
    erro: "",
    // Separado: o campo de comentário fica longe da barra de ações.
    erroComentario: "",
    enviando: false,
  };
}

function paginaJuridico() {
  // Controle da consulta periódica. Fica fora do objeto: a tela não depende disto.
  let temporizador = null;
  let consultaEmVoo = null;
  let repetirConsulta = false;
  let encerrada = false;
  // Muda no começo e no fim de cada ação: resposta pedida antes disso é descartada.
  let sequencia = 0;
  let acoesEmAndamento = 0;
  // id do pedido -> último evento já visto; nulo até a primeira carga, que não destaca nada.
  let eventosConhecidos = null;
  // Pedidos em que o próprio usuário acabou de agir: o evento dele não vira "Atualizado".
  const acoesProprias = new Set();
  let numeroDaMarca = 0;
  // Conferência da minuta: um laço por aba. Mudar o token interrompe o laço em curso.
  let tokenLaco = 0;
  let controladorLaco = null;
  // Anexos que já tiveram a consulta inicial desde que o pedido foi aberto.
  const consultadosNaAbertura = new Set();
  let pedidoDasConferencias = null;
  // id do anexo -> quantas vezes o estado mudou: descarta a consulta inicial que ficou velha.
  const versoesDaConferencia = new Map();

  return {
    usuario: null,
    carregando: true,
    erroCarga: "",
    // id do pedido -> destaque temporário de novidade.
    marcas: {},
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
    // Pedidos que o servidor respondeu não existirem mais.
    sumidos: {},
    baixando: {},
    errosDownload: {},
    // Conferência da minuta, por id de anexo e fora de `detalhes`: a consulta periódica
    // troca o detalhe inteiro e não pode apagar nem disparar nada daqui.
    conferencias: {},
    conferenciaAtiva: null,
    iaDisponivel: false,

    async init() {
      this.usuario = await exigirPerfil(["juridico"]);
      if (!this.usuario) {
        return;
      }
      this.lerRota();
      // A compensação da rolagem é feita aqui (aplicarSemMoverTela); a do navegador,
      // que nem todos têm, somaria o mesmo deslocamento duas vezes.
      document.documentElement.style.overflowAnchor = "none";
      window.addEventListener("hashchange", () => this.mudarDeRota());
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
          clearTimeout(temporizador);
        } else {
          this.consultar();
        }
      });
      await this.consultar();
    },

    lerRota() {
      const pedido = /^#pedido\/([1-9]\d{0,8})$/.exec(location.hash);
      if (pedido) {
        const id = Number(pedido[1]);
        this.prepararEstado(id);
        this.aoMudarDePedido(id);
        this.pedidoId = id;
        return;
      }
      this.aoMudarDePedido(null);
      this.pedidoId = null;
      this.lista = location.hash === "#atendimento" ? "atendimento" : "recebidos";
    },

    async mudarDeRota() {
      this.aviso = "";
      this.avisoErro = "";
      for (const estado of Object.values(this.estados)) {
        estado.erro = "";
        estado.erroComentario = "";
      }
      this.lerRota();
      window.scrollTo(0, 0);
      if (this.pedidoId !== null) {
        await this.consultar();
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
      const visiveis = this.fila.secoes.map((secao) => ({
        codigo: secao.codigo,
        titulo: secao.titulo,
        pedidos: secao.pedidos.filter(
          (cartao) => this.pertenceALista(cartao, this.listaAtual) && this.passaNosFiltros(cartao)
        ),
      }));
      if (this.listaAtual !== "atendimento") {
        return visiveis.filter((secao) => secao.pedidos.length > 0);
      }
      // Em atendimento: primeiro os pedidos de quem está logado, depois os das outras
      // pessoas, cada bloco com as mesmas seções e a mesma ordem do servidor.
      const blocos = [
        { codigo: "meus", titulo: "Seus pedidos", meus: true },
        { codigo: "outros", titulo: "Outros pedidos em atendimento", meus: false },
      ];
      return blocos.flatMap((bloco) =>
        visiveis
          .map((secao) => ({
            codigo: bloco.codigo + "." + secao.codigo,
            titulo: secao.titulo,
            bloco: bloco.titulo,
            blocoMeu: bloco.meus,
            pedidos: secao.pedidos.filter((cartao) => cartao.sou_responsavel === bloco.meus),
          }))
          .filter((secao) => secao.pedidos.length > 0)
          .map((secao, indice) => ({ ...secao, cabecalhoBloco: indice === 0 }))
      );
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
        ROTULOS_AREA[cartao.solicitante_area] || cartao.solicitante_empresa || "",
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
      // Nos pedidos da apresentação, a empresa informada entra no lugar da área.
      const area = ROTULOS_AREA[pedido.solicitante_area] || pedido.solicitante_empresa;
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
      return "Este pedido não está na fila carregada. Ela é atualizada automaticamente.";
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

    // ------------------------------------------------------------------ consulta periódica

    // Nunca há duas consultas ao mesmo tempo: um pedido de consulta durante outra faz
    // com que ela se repita ao terminar.
    consultar() {
      if (encerrada) {
        return Promise.resolve();
      }
      if (consultaEmVoo) {
        repetirConsulta = true;
        return consultaEmVoo;
      }
      clearTimeout(temporizador);
      consultaEmVoo = this.rodarConsultas();
      return consultaEmVoo;
    },

    async rodarConsultas() {
      try {
        do {
          repetirConsulta = false;
          await this.executarConsulta();
        } while (repetirConsulta && !encerrada);
      } finally {
        consultaEmVoo = null;
        this.agendarConsulta();
      }
    },

    // O próximo intervalo só começa depois que a consulta termina.
    agendarConsulta() {
      clearTimeout(temporizador);
      if (!encerrada && !document.hidden) {
        temporizador = setTimeout(() => this.consultar(), INTERVALO_CONSULTA_MS);
      }
    },

    async executarConsulta() {
      // Com ação em andamento a resposta seria descartada; a ação consulta ao terminar.
      if (acoesEmAndamento > 0) {
        return;
      }
      const inicio = sequencia;
      const superada = () => inicio !== sequencia || acoesEmAndamento > 0;
      // O pedido aberto vem primeiro, para a tela dele não esperar pela fila.
      if (this.pedidoId !== null) {
        await this.buscarDetalhe(this.pedidoId, superada);
      }
      if (!encerrada && !superada()) {
        await this.buscarFila(superada);
      }
    },

    irParaLogin() {
      encerrada = true;
      this.pararConferencia();
      clearTimeout(temporizador);
      location.replace("/login");
    },

    async buscarFila(superada) {
      const limite = AbortSignal.timeout(TEMPO_LIMITE_CONSULTA_MS);
      const { status, dados } = await chamarApi("GET", "/api/fila", null, limite);
      if (superada()) {
        return;
      }
      if (status === 401) {
        this.irParaLogin();
        return;
      }
      aplicarSemMoverTela(this, () => this.aplicarFila(status, dados));
    },

    aplicarFila(status, dados) {
      this.carregando = false;
      if (status !== 200 || !dados || !Array.isArray(dados.secoes)) {
        this.erroCarga = this.fila
          ? "Não foi possível atualizar a fila. Esta é a última carregada; nova tentativa em instantes."
          : "Não foi possível carregar a fila. Nova tentativa em instantes.";
        return;
      }
      this.erroCarga = "";
      const cartoes = dados.secoes.flatMap((secao) => secao.pedidos);
      // Os estados nascem antes de a fila ser desenhada.
      for (const cartao of cartoes) {
        this.prepararEstado(cartao.id);
      }
      this.marcarNovidades(cartoes);
      // Redesenhar sem mudança desfaria, por exemplo, um texto selecionado.
      if (JSON.stringify(dados) !== JSON.stringify(this.fila)) {
        this.fila = dados;
      }
    },

    async buscarDetalhe(id, superada) {
      const limite = AbortSignal.timeout(TEMPO_LIMITE_CONSULTA_MS);
      const { status, dados } = await chamarApi("GET", "/api/pedidos/" + id, null, limite);
      if (superada()) {
        return;
      }
      if (status === 401) {
        this.irParaLogin();
        return;
      }
      aplicarSemMoverTela(this, () => this.aplicarDetalhe(id, status, dados));
    },

    aplicarDetalhe(id, status, dados) {
      if (status === 200 && dados) {
        if (JSON.stringify(dados) !== JSON.stringify(this.detalhes[id])) {
          this.detalhes[id] = dados;
        }
        this.sumidos[id] = false;
        this.errosDetalhe[id] = "";
        this.aoReceberDetalhe(id, dados);
        return;
      }
      if (status === 404) {
        if (id === this.pedidoId) {
          this.pararConferencia();
        }
        delete this.detalhes[id];
        this.sumidos[id] = true;
        this.errosDetalhe[id] =
          "Pedido não encontrado. Ele pode ter sido apagado ao restaurar a demonstração.";
        return;
      }
      this.errosDetalhe[id] = this.detalhes[id]
        ? "Não foi possível atualizar o pedido. Nova tentativa em instantes."
        : "Não foi possível carregar os detalhes. Nova tentativa em instantes.";
    },

    // ------------------------------------------------------------------ novidades

    marcarNovidades(cartoes) {
      if (eventosConhecidos === null) {
        eventosConhecidos = new Map();
      } else {
        for (const cartao of cartoes) {
          const anterior = eventosConhecidos.get(cartao.id);
          if (acoesProprias.has(cartao.id)) {
            continue;
          }
          if (anterior === undefined) {
            this.marcar(cartao, "novo");
          } else if (cartao.ultimo_evento_id > anterior) {
            this.marcar(cartao, "atualizado");
          }
        }
      }
      for (const cartao of cartoes) {
        eventosConhecidos.set(cartao.id, cartao.ultimo_evento_id);
      }
      acoesProprias.clear();
    },

    marcar(cartao, tipo) {
      numeroDaMarca += 1;
      const numero = numeroDaMarca;
      const atual = this.marcas[cartao.id];
      this.marcas[cartao.id] = {
        // Quem acabou de chegar continua "Chegou agora" mesmo que já tenha mudado.
        tipo: atual && atual.tipo === "novo" ? "novo" : tipo,
        titulo: cartao.titulo,
        numero: numero,
      };
      setTimeout(() => {
        // Uma marca mais nova tem o próprio prazo.
        if (this.marcas[cartao.id] && this.marcas[cartao.id].numero === numero) {
          aplicarSemMoverTela(this, () => delete this.marcas[cartao.id]);
        }
      }, DURACAO_MARCA_MS);
    },

    textoMarca(id) {
      return this.marcas[id] ? ROTULOS_MARCA[this.marcas[id].tipo] : "";
    },

    get novidades() {
      return Object.entries(this.marcas).map(([id, marca]) => ({
        id: Number(id),
        rotulo: ROTULOS_MARCA[marca.tipo],
        titulo: marca.titulo,
      }));
    },

    // ------------------------------------------------------------------ rascunhos

    // Rascunho nunca é apagado pela atualização: o que não pode mais ser enviado é
    // mostrado para a pessoa copiar ou descartar.
    rascunhosParados(id) {
      const estado = this.estados[id];
      const detalhe = this.detalhes[id];
      if (!estado || (!detalhe && this.sumidos[id] !== true)) {
        return [];
      }
      return RASCUNHOS.filter(
        (item) => estado[item.campo].trim() && !(detalhe && detalhe.acoes.includes(item.acao))
      ).map((item) => ({ campo: item.campo, rotulo: item.rotulo, texto: estado[item.campo] }));
    },

    // Pedidos que não estão na tela e têm texto que a fila já não permite enviar.
    get pedidosComRascunhoParado() {
      if (!this.fila) {
        return [];
      }
      const porId = new Map(this.cartoes.map((cartao) => [cartao.id, cartao.status]));
      return Object.entries(this.estados)
        .filter(([id, estado]) =>
          RASCUNHOS.some(
            (item) => estado[item.campo].trim() && !item.status.includes(porId.get(Number(id)))
          )
        )
        .map(([id]) => Number(id))
        .filter((id) => id !== this.pedidoId);
    },

    descartarRascunho(id, campo) {
      this.estados[id][campo] = "";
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
      const campoErro = campoRascunho === "comentario" ? "erroComentario" : "erro";
      estado.enviando = true;
      estado[campoErro] = "";
      this.aviso = "";
      this.avisoErro = "";
      sequencia += 1;
      acoesEmAndamento += 1;
      const { status, dados } = await chamarApi("POST", "/api/pedidos/" + id + "/" + caminho, corpo);
      sequencia += 1;
      acoesEmAndamento -= 1;
      if (status === 401) {
        this.irParaLogin();
        return;
      }
      if (status === 200) {
        acoesProprias.add(id);
        if (campoRascunho) {
          estado[campoRascunho] = "";
          // Comentar não fecha o formulário de ação que esteja aberto.
          if (campoRascunho !== "comentario") {
            this.formularios[id] = "";
          }
        }
        this.aviso = "Pedido #" + id + ": " + confirmacao;
        await this.consultar();
      } else {
        const mensagem = mensagemDeErroDaAcao(status, dados);
        estado[campoErro] = mensagem;
        if (status === 409 || status === 404) {
          await this.consultar();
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

    comentar(id) {
      const corpo = { mensagem: this.estados[id].comentario };
      return this.executarAcao(id, "comentarios", corpo, "comentário enviado.", "comentario");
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

    // ------------------------------------------------------------------ conferência da minuta

    conf(id) {
      return this.conferencias[id] || CONFERENCIA_VAZIA;
    },

    rotuloSituacao(situacao) {
      return ROTULOS_SITUACAO[situacao] || situacao;
    },

    textoDePaginas(paginas) {
      return textoDePaginas(paginas);
    },

    // A consulta de situação não gasta cota. Qualquer falha esconde o botão.
    async consultarSituacaoIA() {
      const { status, dados } = await chamarApi("GET", "/api/ia/situacao");
      this.iaDisponivel = status === 200 && Boolean(dados) && dados.disponivel === true;
    },

    // A consulta inicial de cada anexo vale uma vez por abertura do pedido.
    aoMudarDePedido(id) {
      if (id === pedidoDasConferencias) {
        return;
      }
      pedidoDasConferencias = id;
      this.pararConferencia();
      consultadosNaAbertura.clear();
      if (id !== null) {
        this.consultarSituacaoIA();
      }
    },

    // Chamada pela consulta periódica, mas só age sobre o que mudou: anexo ainda não
    // consultado nesta abertura, ou o anexo da conferência em curso que sumiu.
    aoReceberDetalhe(id, detalhe) {
      if (id !== this.pedidoId) {
        return;
      }
      const anexos = Array.isArray(detalhe.anexos) ? detalhe.anexos : [];
      const ativo = this.conferenciaAtiva;
      if (ativo !== null && !anexos.some((anexo) => anexo.id === ativo)) {
        this.pararConferencia();
        this.encerrarConferencia(ativo, { mensagem: MENSAGEM_CONFERENCIA_SUMIU, sumiu: true });
      }
      for (const anexo of anexos) {
        if (anexo.conferivel === true && !consultadosNaAbertura.has(anexo.id)) {
          consultadosNaAbertura.add(anexo.id);
          this.consultarConferenciaInicial(anexo.id);
        }
      }
    },

    prepararConferencia(id) {
      if (!this.conferencias[id]) {
        this.conferencias[id] = criarEstadoDaConferencia();
      }
      return this.conferencias[id];
    },

    pararConferencia() {
      tokenLaco += 1;
      if (controladorLaco) {
        controladorLaco.abort();
        controladorLaco = null;
      }
      const id = this.conferenciaAtiva;
      this.conferenciaAtiva = null;
      if (id !== null && this.conferencias[id]) {
        this.conferencias[id].analisando = false;
        this.conferencias[id].espera = 0;
      }
    },

    // Timeout próprio: sem ele uma chamada presa seguraria o laço para sempre.
    async chamarConferencia(metodo, id, noLaco) {
      const controlador = new AbortController();
      const prazo = setTimeout(() => controlador.abort(), TEMPO_LIMITE_CONFERENCIA_MS);
      if (noLaco) {
        controladorLaco = controlador;
      }
      try {
        return await chamarApi(metodo, "/api/anexos/" + id + "/conferencia", null, controlador.signal);
      } finally {
        clearTimeout(prazo);
        if (controladorLaco === controlador) {
          controladorLaco = null;
        }
      }
    },

    // Traduz a resposta: seguir (200), esperar (429), login (401) ou parar.
    interpretarConferencia(status, dados) {
      const detalhe = dados ? dados.detail : null;
      const texto = typeof detalhe === "string" ? detalhe : "";
      if (status === 200 && dados && typeof dados.estado === "string") {
        return { acao: "seguir", dados: dados };
      }
      if (status === 401) {
        return { acao: "login" };
      }
      if (status === 403) {
        return { acao: "parar", mensagem: texto || MENSAGEM_CONFERENCIA_SEM_PERMISSAO, recusada: true };
      }
      if (status === 404) {
        return { acao: "parar", mensagem: MENSAGEM_CONFERENCIA_SUMIU, sumiu: true };
      }
      if (
        status === 429 &&
        detalhe &&
        typeof detalhe === "object" &&
        Number.isFinite(detalhe.aguardar_segundos) &&
        detalhe.aguardar_segundos > 0
      ) {
        return {
          acao: "esperar",
          segundos: Math.ceil(detalhe.aguardar_segundos),
          mensagem: typeof detalhe.mensagem === "string" ? detalhe.mensagem : "",
        };
      }
      // Recusa permanente do documento ou falha da IA: repetir não adianta.
      if (status === 413 || status === 422 || status === 502) {
        return { acao: "parar", mensagem: texto || MENSAGEM_CONFERENCIA_FALHA, recusada: true };
      }
      if (status === 0 || status === 504) {
        return { acao: "parar", mensagem: MENSAGEM_CONFERENCIA_SEM_RESPOSTA, tentar: true };
      }
      return { acao: "parar", mensagem: texto || MENSAGEM_CONFERENCIA_FALHA, tentar: true };
    },

    aplicarConferencia(id, dados) {
      const c = this.prepararConferencia(id);
      versoesDaConferencia.set(id, (versoesDaConferencia.get(id) || 0) + 1);
      c.estado = dados.estado;
      c.partes_concluidas = dados.partes_concluidas;
      c.partes_total = typeof dados.partes_total === "number" ? dados.partes_total : null;
      c.anexo_de_complemento = dados.anexo_de_complemento === true;
      c.resultado = dados.resultado || null;
    },

    encerrarConferencia(id, parada) {
      const c = this.prepararConferencia(id);
      c.mensagem = parada.mensagem;
      c.podeTentar = parada.tentar === true;
      c.recusada = parada.recusada === true;
      c.sumiu = parada.sumiu === true;
      if (c.podeTentar) {
        // "Tentar de novo" só vale com a IA no ar.
        this.consultarSituacaoIA();
      }
    },

    // Consulta o que já está guardado. Sem cota, e sem chave da IA.
    async consultarConferenciaInicial(id) {
      this.prepararConferencia(id);
      const versao = versoesDaConferencia.get(id) || 0;
      const { status, dados } = await this.chamarConferencia("GET", id, false);
      // Um laço que assumiu o anexo, ou uma resposta mais nova, valem mais que esta.
      if (this.conferenciaAtiva === id || (versoesDaConferencia.get(id) || 0) !== versao) {
        return;
      }
      const leitura = this.interpretarConferencia(status, dados);
      if (leitura.acao === "seguir") {
        this.aplicarConferencia(id, leitura.dados);
      } else if (leitura.acao === "login") {
        this.irParaLogin();
      } else if (leitura.acao === "parar") {
        this.encerrarConferencia(id, { ...leitura, tentar: false });
      }
    },

    async conferir(id) {
      if (this.conferenciaAtiva !== null || this.iaDisponivel !== true) {
        return;
      }
      const c = this.prepararConferencia(id);
      tokenLaco += 1;
      const token = tokenLaco;
      this.conferenciaAtiva = id;
      c.analisando = true;
      c.mensagem = "";
      c.pausa = 0;
      c.podeTentar = false;
      try {
        await this.rodarConferencia(id, token);
      } finally {
        // Se outro token assumiu, quem o assumiu já arrumou o estado.
        if (token === tokenLaco) {
          this.conferenciaAtiva = null;
          c.analisando = false;
          c.espera = 0;
        }
      }
    },

    // Um POST processa uma parte. O tempo de espera é sempre o que o servidor manda.
    async rodarConferencia(id, token) {
      const c = this.conferencias[id];
      const ativo = () => token === tokenLaco;
      let esperasSeguidas = 0;
      let falhasSeguidas = 0;
      while (ativo()) {
        c.mensagem = "";
        const concluidasAntes = c.partes_concluidas;
        let { status, dados } = await this.chamarConferencia("POST", id, true);
        if (!ativo()) {
          return;
        }
        let viaConsulta = false;
        // Sem resposta, a parte pode ter sido processada: consulta antes de qualquer novo POST.
        if (status === 0 || status === 504) {
          viaConsulta = true;
          ({ status, dados } = await this.chamarConferencia("GET", id, true));
          if (!ativo()) {
            return;
          }
        }
        const leitura = this.interpretarConferencia(status, dados);
        if (leitura.acao === "login") {
          this.irParaLogin();
          return;
        }
        if (leitura.acao === "parar") {
          this.encerrarConferencia(id, leitura);
          return;
        }

        let espera = 0;
        if (leitura.acao === "esperar") {
          espera = leitura.segundos;
          c.mensagem = leitura.mensagem;
        } else {
          this.aplicarConferencia(id, leitura.dados);
          if (c.estado === "concluida") {
            return;
          }
          const avancou = c.partes_concluidas > concluidasAntes;
          if (avancou) {
            // Contador de esperas seguidas: zera a cada parte concluída.
            esperasSeguidas = 0;
            falhasSeguidas = 0;
          }
          espera = Number.isFinite(leitura.dados.aguardar_segundos) ? leitura.dados.aguardar_segundos : 0;
          if (espera <= 0 && !avancou) {
            falhasSeguidas += 1;
            // Sem avanço e sem espera mandada pelo servidor: repetir seria um laço vazio.
            if (!viaConsulta || falhasSeguidas >= FALHAS_DE_REDE_SEGUIDAS_MAXIMAS) {
              this.encerrarConferencia(id, {
                mensagem: viaConsulta ? MENSAGEM_CONFERENCIA_SEM_RESPOSTA : MENSAGEM_CONFERENCIA_PARADA,
                tentar: true,
              });
              return;
            }
          }
        }

        if (espera > 0) {
          if (espera > ESPERA_AUTOMATICA_MAXIMA_S || esperasSeguidas >= ESPERAS_SEGUIDAS_MAXIMAS) {
            c.pausa = Math.ceil(espera);
            return;
          }
          esperasSeguidas += 1;
          await this.contarEspera(c, Math.ceil(espera), ativo);
        }
      }
    },

    async contarEspera(c, segundos, ativo) {
      const fim = Date.now() + segundos * 1000;
      while (ativo()) {
        const restante = Math.ceil((fim - Date.now()) / 1000);
        if (restante <= 0) {
          break;
        }
        c.espera = restante;
        await new Promise((resolver) => setTimeout(resolver, 250));
      }
      if (ativo()) {
        c.espera = 0;
      }
    },

    // ---- o que a tela mostra

    outraConferenciaAtiva(id) {
      return this.conferenciaAtiva !== null && this.conferenciaAtiva !== id;
    },

    // Sem botão quando já há resultado, o documento foi recusado ou a IA está fora do ar.
    mostrarConferir(anexo) {
      const c = this.conf(anexo.id);
      return (
        anexo.conferivel === true &&
        this.iaDisponivel === true &&
        c.estado !== "concluida" &&
        !c.recusada &&
        !c.sumiu &&
        !c.analisando &&
        c.pausa === 0 &&
        !c.podeTentar
      );
    },

    mostrarContinuar(anexo) {
      const c = this.conf(anexo.id);
      return anexo.conferivel === true && this.iaDisponivel === true && !c.analisando && c.pausa > 0;
    },

    mostrarTentarDeNovo(anexo) {
      const c = this.conf(anexo.id);
      return anexo.conferivel === true && this.iaDisponivel === true && !c.analisando && c.podeTentar;
    },

    mostrarAvisoExterno(anexo) {
      return this.mostrarConferir(anexo) || this.mostrarContinuar(anexo) || this.mostrarTentarDeNovo(anexo);
    },

    mostrarIAIndisponivel(anexo) {
      const c = this.conf(anexo.id);
      return anexo.conferivel === true && this.iaDisponivel !== true && c.estado !== "concluida" && !c.sumiu;
    },

    rotuloConferir(id) {
      const c = this.conf(id);
      if (c.estado === "parcial" && c.partes_total) {
        return "Continuar a conferência (" + c.partes_concluidas + " de " + c.partes_total + " partes)";
      }
      return "Conferir com o formulário";
    },

    textoProgresso(id) {
      const c = this.conf(id);
      const total = c.partes_total;
      const atual = total ? Math.min(c.partes_concluidas + 1, total) : c.partes_concluidas + 1;
      const parte = total ? "parte " + atual + " de " + total : "primeira parte";
      if (c.espera > 0) {
        return "Aguardando " + formatarEspera(c.espera) + " antes da " + parte + " (limite de uso da IA).";
      }
      return total ? "Analisando " + parte + "." : "Preparando a análise do documento.";
    },

    textoPausa(id) {
      const c = this.conf(id);
      return (
        "Conferência pausada: " +
        (c.mensagem ? c.mensagem + " " : "") +
        "O servidor pede esperar cerca de " + formatarEspera(c.pausa) +
        " antes da próxima parte. O que já foi analisado fica guardado."
      );
    },

    textoPaginasNaoLidas(id) {
      const c = this.conf(id);
      const paginas = c.resultado ? c.resultado.paginas_sem_texto : [];
      return paginas && paginas.length > 0
        ? "Páginas não lidas (sem texto suficiente): " + paginas.join(", ") + ". Confira-as no documento."
        : "";
    },

    textoFormulario(item) {
      return item.valor_formulario ? item.valor_formulario : "não informado";
    },
  };
}
