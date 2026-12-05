function paginaLogin() {
  return {
    email: "",
    senha: "",
    erro: "",
    enviando: false,
    contas: [],

    async init() {
      const usuario = await obterUsuarioAtual();
      if (usuario) {
        location.replace(CAMINHO_INICIAL[usuario.perfil]);
        return;
      }
      // Se a lista falhar, a caixa simplesmente não aparece.
      const { status, dados } = await chamarApi("GET", "/api/contas-demonstracao");
      this.contas = status === 200 && Array.isArray(dados) ? dados : [];
    },

    async entrar() {
      this.erro = "";
      this.enviando = true;
      const { status, dados } = await chamarApi("POST", "/api/sessao", {
        email: this.email,
        senha: this.senha,
      });
      this.enviando = false;

      if (status === 200 && dados) {
        location.replace(CAMINHO_INICIAL[dados.usuario.perfil]);
        return;
      }
      if (status === 401) {
        this.erro = "E-mail ou senha inválidos.";
      } else if (status === 422) {
        this.erro = "Preencha e-mail e senha.";
      } else {
        this.erro = "Não foi possível entrar agora. Tente novamente.";
      }
    },

    entrarComo(conta) {
      this.email = conta.email;
      this.senha = conta.senha;
      this.entrar();
    },
  };
}
