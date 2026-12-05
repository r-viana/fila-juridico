function novoFormularioUsuario() {
  return { nome: "", email: "", perfil: "", area: "" };
}

function paginaAdmin() {
  return {
    usuario: null,
    usuarios: [],
    formulario: novoFormularioUsuario(),
    erroLista: "",
    erroFormulario: "",
    senhaCriada: null,
    enviando: false,

    async init() {
      this.usuario = await exigirPerfil(["administrador"]);
      if (this.usuario) {
        await this.carregar();
      }
    },

    async carregar() {
      const { status, dados } = await chamarApi("GET", "/api/usuarios");
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200 && Array.isArray(dados)) {
        this.usuarios = dados;
        this.erroLista = "";
        return;
      }
      this.erroLista = "Não foi possível carregar a lista de usuários.";
    },

    podeDesativar(item) {
      return item.ativo && !item.protegido && item.id !== this.usuario.id;
    },

    trocarPerfil() {
      this.formulario.area = "";
    },

    async criar() {
      this.erroFormulario = "";
      this.senhaCriada = null;
      this.enviando = true;
      const ehSolicitante = this.formulario.perfil === "solicitante";
      const { status, dados } = await chamarApi("POST", "/api/usuarios", {
        nome: this.formulario.nome,
        email: this.formulario.email,
        perfil: this.formulario.perfil,
        area: ehSolicitante && this.formulario.area ? this.formulario.area : null,
      });
      this.enviando = false;

      if (status === 201 && dados) {
        this.senhaCriada = { nome: dados.usuario.nome, senha: dados.senha_temporaria };
        this.formulario = novoFormularioUsuario();
        await this.carregar();
        return;
      }
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if ((status === 409 || status === 403) && dados && typeof dados.detail === "string") {
        this.erroFormulario = dados.detail;
        return;
      }
      if (status === 422) {
        this.erroFormulario =
          "Confira os campos: nome, e-mail, perfil e área (obrigatória só para solicitante).";
        return;
      }
      this.erroFormulario = "Não foi possível criar o usuário agora. Tente novamente.";
    },

    async desativar(item) {
      // confirm() recebe texto puro, então o nome vindo do servidor não vira HTML.
      if (!confirm("Desativar " + item.nome + "? A pessoa perde o acesso na hora.")) {
        return;
      }
      this.erroLista = "";
      const { status, dados } = await chamarApi("POST", "/api/usuarios/" + item.id + "/desativar");

      if (status === 200) {
        await this.carregar();
        return;
      }
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if ((status === 403 || status === 404) && dados && typeof dados.detail === "string") {
        this.erroLista = dados.detail;
        return;
      }
      this.erroLista = "Não foi possível desativar agora. Tente novamente.";
    },
  };
}
