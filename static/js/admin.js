function novoFormularioUsuario() {
  return { nome: "", email: "", perfil: "", area: "" };
}

// O navegador reaproveita, no mesmo documento, uma imagem já carregada do mesmo endereço
// (mesmo com no-store), e o src do QR é fixo: o código de uma rodada nova só aparece
// depois de recarregar a página.
let qrJaExibido = false;

const MENSAGEM_RESTAURACAO_INCERTA =
  "Não foi possível confirmar. Recarregue a página antes de tentar de novo.";

function resumirRestauracao(dados) {
  const linhas = [
    "Demonstração restaurada.",
    "Pedidos apagados: " + dados.pedidos_apagados + ". Pedidos criados: " + dados.pedidos_criados + ".",
    "Usuários removidos: " + dados.usuarios_removidos +
      ". Arquivos removidos: " + dados.objetos_removidos + ".",
  ];
  if (!dados.pdf_criado) {
    linhas.push("Atenção: o PDF de exemplo não foi enviado; o pedido ficou sem anexo.");
  }
  if (dados.objetos_restantes > 0) {
    linhas.push(
      "Atenção: arquivos antigos que sobraram no armazenamento: " + dados.objetos_restantes + "."
    );
  }
  return linhas;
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
    // null enquanto a resposta não chega, para não mostrar nem o formulário nem a recusa.
    podeRestaurar: null,
    confirmacao: "",
    restaurando: false,
    erroRestaurar: "",
    resumoRestauracao: [],
    secao: "usuarios",
    // null até a primeira resposta; só o administrador do sistema a consulta.
    apresentacao: null,
    limitePedidos: 30,
    alterandoApresentacao: false,
    erroApresentacao: "",

    lerRota() {
      this.secao = location.hash === "#demonstracao" ? "demonstracao" : "usuarios";
    },

    async init() {
      this.lerRota();
      window.addEventListener("hashchange", () => {
        this.lerRota();
        window.scrollTo(0, 0);
      });
      this.usuario = await exigirPerfil(["administrador"]);
      if (this.usuario) {
        await Promise.all([this.carregar(), this.carregarDemonstracao()]);
      }
    },

    async carregarDemonstracao() {
      const { status, dados } = await chamarApi("GET", "/api/demonstracao");
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200 && dados) {
        this.podeRestaurar = dados.pode_restaurar === true;
        if (this.podeRestaurar) {
          await this.carregarApresentacao();
        }
        return;
      }
      this.erroRestaurar = "Não foi possível verificar a opção de restaurar. Recarregue a página.";
    },

    async carregarApresentacao() {
      const { status, dados } = await chamarApi("GET", "/api/apresentacao");
      this.aplicarApresentacao(status, dados, "Não foi possível consultar a apresentação.");
    },

    aplicarApresentacao(status, dados, mensagemDeFalha) {
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status === 200 && dados) {
        qrJaExibido = qrJaExibido || dados.ligada === true;
        this.apresentacao = dados;
        this.limitePedidos = dados.limite_pedidos;
        this.erroApresentacao = "";
        return;
      }
      this.erroApresentacao =
        dados && typeof dados.detail === "string" ? dados.detail : mensagemDeFalha;
    },

    async alterarApresentacao(acao, corpo) {
      if (this.alterandoApresentacao) {
        return;
      }
      this.alterandoApresentacao = true;
      this.erroApresentacao = "";
      const { status, dados } = await chamarApi("POST", "/api/apresentacao/" + acao, corpo);
      this.alterandoApresentacao = false;
      // Sem isto, a tela projetaria o QR da rodada anterior, que já não vale.
      if (acao === "ligar" && status === 200 && qrJaExibido) {
        location.reload();
        return;
      }
      if (status === 422) {
        this.erroApresentacao = "O limite de pedidos deve ser um número inteiro de 1 a 200.";
        return;
      }
      this.aplicarApresentacao(status, dados, "Não foi possível confirmar. Recarregue a página.");
    },

    ligarApresentacao() {
      return this.alterarApresentacao("ligar", { limite_pedidos: Number(this.limitePedidos) });
    },

    desligarApresentacao() {
      if (!confirm("Desligar a apresentação? Quem entrou pelo QR perde o acesso na hora.")) {
        return;
      }
      return this.alterarApresentacao("desligar");
    },

    async restaurar() {
      if (this.restaurando || this.confirmacao !== "RESTAURAR") {
        return;
      }
      this.restaurando = true;
      this.erroRestaurar = "";
      this.resumoRestauracao = [];
      const { status, dados } = await chamarApi("POST", "/api/demonstracao/restaurar", {
        confirmacao: this.confirmacao,
      });
      this.restaurando = false;
      // A palavra precisa ser digitada de novo a cada tentativa.
      this.confirmacao = "";

      if (status === 200 && dados) {
        this.resumoRestauracao = resumirRestauracao(dados);
        // A senha mostrada pode ser de um usuário que acabou de ser apagado.
        this.senhaCriada = null;
        // O restaurar desliga a apresentação.
        await Promise.all([this.carregar(), this.carregarApresentacao()]);
        return;
      }
      if (status === 401) {
        location.replace("/login");
        return;
      }
      if (status !== 0 && status !== 504 && dados && typeof dados.detail === "string") {
        this.erroRestaurar = dados.detail;
        return;
      }
      this.erroRestaurar = MENSAGEM_RESTAURACAO_INCERTA;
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
