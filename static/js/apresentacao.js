// Destino do QR: /apresentacao#<código>.
function paginaApresentacao() {
  // O código fica só na memória: sai da barra de endereço e do histórico assim que é lido.
  let codigo = "";

  return {
    // entrando | confirmar | falha | parada
    situacao: "entrando",
    mensagem: "",

    init() {
      // Ler outro QR com a página aberta muda só o fragmento, sem recarregar.
      window.addEventListener("hashchange", () => this.processar());
      return this.processar();
    },

    processar() {
      const lido = location.hash.slice(1);
      if (location.hash) {
        history.replaceState(null, "", "/apresentacao");
      }
      this.mensagem = "";
      if (lido) {
        codigo = lido;
        return this.entrar(false);
      }
      return this.semCodigo();
    },

    parar(mensagem) {
      this.situacao = "parada";
      this.mensagem = mensagem;
    },

    async semCodigo() {
      const { status, dados } = await chamarApi("GET", "/api/sessao");
      if (status === 200 && dados && dados.apresentacao === true) {
        location.replace("/solicitante");
        return;
      }
      if (status === 401 && dados && dados.detail === MENSAGEM_APRESENTACAO_ENCERRADA) {
        this.parar(MENSAGEM_APRESENTACAO_ENCERRADA);
        return;
      }
      this.parar("Para entrar, leia o QR code da apresentação.");
    },

    async entrar(substituirSessao) {
      this.situacao = "entrando";
      this.mensagem = "";
      const corpo = { codigo: codigo, substituir_sessao: substituirSessao };
      const { status } = await chamarApi("POST", "/api/apresentacao/entrar", corpo);
      if (status === 204) {
        location.replace("/solicitante");
        return;
      }
      if (status === 409) {
        this.situacao = "confirmar";
        return;
      }
      if (status === 401 || status === 422) {
        this.parar("Este QR não vale mais. A apresentação pode ter sido encerrada; leia o QR de novo.");
        return;
      }
      this.situacao = "falha";
      this.mensagem = "Não foi possível entrar agora.";
    },

    async continuarNaConta() {
      const usuario = await obterUsuarioAtual();
      location.replace(usuario ? CAMINHO_INICIAL[usuario.perfil] : "/login");
    },
  };
}
