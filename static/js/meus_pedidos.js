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

const STATUS_ABERTOS_PEDIDO = ["recebida", "em_analise", "aguardando_solicitante"];

// Cada rascunho, a ação que o envia e as situações em que ela existe.
const RASCUNHOS = [
  { campo: "resposta", acao: "responder", rotulo: "Resposta ao Jurídico", status: ["aguardando_solicitante"] },
  { campo: "motivoCancelamento", acao: "cancelar", rotulo: "Motivo do cancelamento", status: STATUS_ABERTOS_PEDIDO },
  { campo: "comentario", acao: "comentar", rotulo: "Comentário", status: STATUS_ABERTOS_PEDIDO },
];

// O arquivo escolhido faz parte do rascunho da resposta.
function temRascunho(estado, campo) {
  return Boolean(estado[campo].trim()) || (campo === "resposta" && Boolean(estado.arquivoInfo));
}

function criarEstadoDoPedido() {
  return {
    resposta: "",
    arquivoInfo: null,
    motivoCancelamento: "",
    cancelando: false,
    comentario: "",
    erro: "",
    erroComentario: "",
    enviando: false,
  };
}

function paginaMeusPedidos() {
  // Os File ficam fora do estado reativo, como em novo_pedido.js: o Alpine embrulha
  // objetos em Proxy, e FormData.append recusa um File embrulhado. Um por pedido.
  const arquivos = new Map();
  // Controle da consulta periódica, no mesmo padrão da fila do Jurídico.
  let temporizador = null;
  let consultaEmVoo = null;
  let repetirConsulta = false;
  let encerrada = false;
  // Muda no começo e no fim de cada ação: resposta pedida antes disso é descartada.
  let sequencia = 0;
  let acoesEmAndamento = 0;
  // id do pedido -> maior evento já informado como visto (enviado ou confirmado).
  const vistos = new Map();
  let numeroDaMarca = 0;

  return {
    usuario: null,
    pedidos: [],
    carregando: true,
    // Só na conta da apresentação: a sessão acabou e a tela fica como está.
    apresentacaoEncerrada: false,
    // Verdadeiro depois da primeira lista recebida.
    carregado: false,
    // id do pedido aberto que acabou de mudar -> número da marca (some em 60 s).
    atualizados: {},
    erroCarga: "",
    aviso: "",
    avisoErro: "",
    // Rota: nulo é a lista; um número é o pedido aberto por #pedido/<id>.
    pedidoId: null,
    regrasAnexo: { limite_bytes: 0, extensoes: [] },
    // Códigos dos tipos cujo PDF o Jurídico pode conferir com IA; o servidor é quem diz.
    tiposComConferencia: [],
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
      await this.carregarRegrasAnexo();
      await this.consultar();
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
      if (this.pedidoId !== null) {
        this.marcarVisto();
        return this.consultar();
      }
    },

    abrirPedido(id) {
      location.hash = "pedido/" + id;
    },

    // A lista traz todos os pedidos do solicitante: fora dela, o pedido não é dele ou não existe.
    get pedidoNaoEncontrado() {
      return this.carregado && this.pedidoId !== null && !this.pedidoPorId(this.pedidoId);
    },

    pedidoPorId(id) {
      return this.pedidos.find((pedido) => pedido.id === id) || null;
    },

    // Pedidos que pedem atenção, cada um contado uma vez.
    get pendencias() {
      return this.pedidos.filter(
        (pedido) => pedido.status === "aguardando_solicitante" || pedido.novidade
      ).length;
    },

    // Se falhar, o campo de arquivo fica sem filtro; quem valida é o servidor.
    async carregarRegrasAnexo() {
      const { status, dados } = await chamarApi("GET", "/api/tipos-demanda");
      if (status === 200 && dados && dados.anexo) {
        this.regrasAnexo = dados.anexo;
        this.tiposComConferencia = (dados.tipos || [])
          .filter((tipo) => tipo.conferencia_por_ia === true)
          .map((tipo) => tipo.codigo);
      }
    },

    avisaConferencia(pedido) {
      return this.tiposComConferencia.includes(pedido.tipo);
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
      const limite = AbortSignal.timeout(TEMPO_LIMITE_CONSULTA_MS);
      const { status, dados } = await chamarApi("GET", "/api/meus-pedidos", null, limite);
      if (inicio !== sequencia || acoesEmAndamento > 0) {
        return;
      }
      if (status === 401) {
        this.tratarSemSessao();
        return;
      }
      aplicarSemMoverTela(this, () => this.aplicarLista(status, dados));
    },

    // Na conta da apresentação não há para onde redirecionar, e sair da tela apagaria o
    // que a pessoa digitou: para de consultar e avisa.
    tratarSemSessao() {
      encerrada = true;
      clearTimeout(temporizador);
      if (this.usuario.apresentacao) {
        this.apresentacaoEncerrada = true;
        return;
      }
      location.replace("/login");
    },

    // Nenhum rascunho é apagado aqui: o que deixa de poder ser enviado aparece à parte.
    aplicarLista(status, dados) {
      this.carregando = false;
      if (status !== 200 || !Array.isArray(dados)) {
        this.erroCarga = this.carregado
          ? "Não foi possível atualizar os seus pedidos. Esta é a última lista carregada; nova tentativa em instantes."
          : "Não foi possível carregar os seus pedidos. Nova tentativa em instantes.";
        return;
      }
      this.erroCarga = "";
      let mudouAberto = false;
      for (const pedido of dados) {
        // Os estados nascem antes de a lista ser desenhada.
        this.prepararEstado(pedido.id);
        // Uma resposta anterior à gravação da marca não traz a novidade de volta.
        if (vistos.get(pedido.id) >= pedido.ultimo_evento_id) {
          pedido.novidade = false;
        }
        // O evento da própria ação não é novidade, então não gera este aviso.
        const anterior = this.pedidoPorId(pedido.id);
        if (
          pedido.id === this.pedidoId && pedido.novidade && anterior &&
          pedido.ultimo_evento_id > anterior.ultimo_evento_id
        ) {
          mudouAberto = true;
        }
      }
      // Redesenhar sem mudança desfaria, por exemplo, um texto selecionado.
      if (JSON.stringify(dados) !== JSON.stringify(this.pedidos)) {
        this.pedidos = dados;
      }
      this.carregado = true;
      if (mudouAberto) {
        this.destacarAtualizacao(this.pedidoId);
      }
      this.marcarVisto();
    },

    destacarAtualizacao(id) {
      numeroDaMarca += 1;
      const numero = numeroDaMarca;
      this.atualizados[id] = numero;
      setTimeout(() => {
        // Uma marca mais nova tem o próprio prazo.
        if (this.atualizados[id] === numero) {
          aplicarSemMoverTela(this, () => delete this.atualizados[id]);
        }
      }, DURACAO_MARCA_MS);
    },

    // Só com novidade e com o pedido à vista. Se falhar, a próxima consulta tenta de novo.
    async marcarVisto() {
      const pedido = this.pedidoPorId(this.pedidoId);
      if (document.hidden || !pedido || !pedido.novidade) {
        return;
      }
      const id = pedido.id;
      const ultimo = pedido.ultimo_evento_id;
      if (vistos.get(id) >= ultimo) {
        return;
      }
      vistos.set(id, ultimo);
      const limite = AbortSignal.timeout(TEMPO_LIMITE_CONSULTA_MS);
      const corpo = { ultimo_evento_id: ultimo };
      const { status } = await chamarApi("POST", "/api/pedidos/" + id + "/visto", corpo, limite);
      if (status === 401) {
        this.tratarSemSessao();
        return;
      }
      if (status !== 204) {
        if (vistos.get(id) === ultimo) {
          vistos.delete(id);
        }
        return;
      }
      const atual = this.pedidoPorId(id);
      if (atual && atual.ultimo_evento_id <= ultimo) {
        atual.novidade = false;
      }
    },

    // ------------------------------------------------------------------ rascunhos

    prepararEstado(id) {
      if (!this.estados[id]) {
        this.estados[id] = criarEstadoDoPedido();
      }
    },

    rascunhosParados(id) {
      const estado = this.estados[id];
      if (!estado || !this.carregado) {
        return [];
      }
      const pedido = this.pedidoPorId(id);
      return RASCUNHOS.filter(
        (item) => temRascunho(estado, item.campo) && !(pedido && pedido.acoes.includes(item.acao))
      ).map((item) => ({
        campo: item.campo,
        rotulo: item.rotulo,
        texto: estado[item.campo],
        arquivo: item.campo === "resposta" && estado.arquivoInfo ? estado.arquivoInfo.nome : "",
      }));
    },

    // Pedidos fora da tela com algo que a situação deles já não permite enviar.
    get pedidosComRascunhoParado() {
      if (!this.carregado) {
        return [];
      }
      return Object.entries(this.estados)
        .filter(([id, estado]) => {
          const pedido = this.pedidoPorId(Number(id));
          return RASCUNHOS.some(
            (item) =>
              temRascunho(estado, item.campo) && !(pedido && item.status.includes(pedido.status))
          );
        })
        .map(([id]) => Number(id))
        .filter((id) => id !== this.pedidoId);
    },

    descartarRascunho(id, campo) {
      this.estados[id][campo] = "";
      if (campo === "resposta") {
        this.estados[id].arquivoInfo = null;
        arquivos.delete(id);
      }
      if (campo === "motivoCancelamento") {
        this.estados[id].cancelando = false;
      }
    },

    removerArquivo(id, evento) {
      const campo = evento.target.closest(".formulario-acao").querySelector("input[type=file]");
      campo.value = "";
      this.estados[id].arquivoInfo = null;
      arquivos.delete(id);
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

    // Na conta da apresentação, que várias pessoas dividem, diz quem abriu o pedido.
    textoQuemEnviou(pedido) {
      if (!pedido.solicitante_empresa) {
        return "";
      }
      return "Enviado por " + pedido.solicitante_nome + ", " + pedido.solicitante_empresa;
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

    comentar(id) {
      const corpo = { mensagem: this.estados[id].comentario };
      return this.enviarAcao(id, "comentarios", corpo, "comentário enviado.");
    },

    // Em erro, o texto digitado permanece; o rascunho só some no sucesso ou quando a
    // pessoa o descarta.
    async enviarAcao(id, caminho, corpo, confirmacao) {
      const estado = this.estados[id];
      if (estado.enviando) {
        return;
      }
      const campoErro = caminho === "comentarios" ? "erroComentario" : "erro";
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
        this.tratarSemSessao();
        estado.enviando = false;
        if (this.usuario.apresentacao) {
          estado[campoErro] = MENSAGEM_APRESENTACAO_ENCERRADA;
        }
        return;
      }
      if (status === 200) {
        if (caminho === "complemento") {
          estado.resposta = "";
          estado.arquivoInfo = null;
          arquivos.delete(id);
        } else if (caminho === "comentarios") {
          estado.comentario = "";
        } else {
          estado.motivoCancelamento = "";
          estado.cancelando = false;
        }
        this.aviso = "Pedido #" + id + ": " + confirmacao;
        await this.consultar();
      } else {
        const mensagem = mensagemDeErroDoEnvio(status, dados);
        estado[campoErro] = mensagem;
        if (status === 409 || status === 404) {
          await this.consultar();
        }
        // Quem já saiu da tela do pedido não veria o erro junto do formulário.
        if (this.pedidoId !== id) {
          this.avisoErro = "Pedido #" + id + ": " + mensagem;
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
