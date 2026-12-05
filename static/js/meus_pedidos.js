function paginaMeusPedidos() {
  return {
    usuario: null,
    pedidos: [],
    carregando: true,
    erroCarga: "",
    avisoCriado: "",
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
        this.avisoCriado = "Pedido #" + criado + " enviado ao Jurídico.";
      }
      if (location.search) {
        history.replaceState(null, "", "/solicitante");
      }
      await this.carregar();
    },

    async carregar() {
      const { status, dados } = await chamarApi("GET", "/api/meus-pedidos");
      this.carregando = false;
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200 && Array.isArray(dados)) {
        this.pedidos = dados;
        this.erroCarga = "";
        return;
      }
      this.erroCarga = "Não foi possível carregar os seus pedidos. Recarregue a página.";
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

    descreverEvento(evento) {
      const rotulo = ROTULOS_EVENTO[evento.tipo] || evento.tipo;
      if (evento.status_novo) {
        return rotulo + ": " + (ROTULOS_STATUS[evento.status_novo] || evento.status_novo);
      }
      return rotulo;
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
