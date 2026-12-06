// Popup "Como usar" de cada tela. Abre sozinho na primeira visita (por navegador) e fica
// disponível no botão "Como usar?". O texto vem daqui e entra na página só como texto.
(function () {
  const AJUDAS = {
    login: {
      titulo: "Bem-vindo ao Demandas ao Jurídico",
      intro: "Sistema para as áreas da empresa pedirem trabalho ao Jurídico e acompanharem o andamento.",
      passos: [
        "Para testar, use as contas de demonstração: clique em \"Entrar como\" no perfil que quiser. O e-mail e a senha delas aparecem na tela.",
        "Solicitante: quem abre pedidos (contratos, pareceres, procurações) e acompanha as respostas.",
        "Jurídico: quem atende a fila de pedidos, pede informações e conclui.",
        "Administrador: cuida dos usuários e da demonstração.",
        "Para ver o outro lado de um pedido, clique em Sair e entre com outro perfil.",
      ],
    },
    solicitante: {
      titulo: "Como usar: Meus pedidos",
      intro: "Aqui você acompanha tudo o que pediu ao Jurídico.",
      subtitulo: "O que você pode fazer",
      itens: [
        "Ver seus pedidos, o prazo e quem é o responsável.",
        "Responder quando o Jurídico pedir mais informações (a situação fica \"Aguardando solicitante\", e o prazo continua correndo).",
        "Cancelar um pedido em aberto e ler o histórico de cada pedido.",
        "Avisos amarelos piscando (\"Novo comentário\") mostram o que mudou desde sua última visita.",
      ],
      subtitulo2: "Como abrir um chamado",
      passos: [
        "Clique em \"+ Novo pedido\", no alto da página.",
        "Escolha o tipo de demanda e preencha o Título e os campos marcados com *.",
        "Anexe o documento, se o tipo pedir (PDF, DOC ou DOCX, até 4 MB).",
        "Marque as confirmações e clique em \"Enviar pedido\".",
      ],
    },
    novo_pedido: {
      titulo: "Como abrir um chamado",
      intro: "Em quatro passos, sem pressa: o botão de enviar só libera quando tudo estiver preenchido.",
      passos: [
        "Escolha o tipo de demanda. Cada tipo mostra o prazo padrão.",
        "Preencha o Título (uma frase curta) e os campos marcados com *. Leia a dica abaixo de cada campo.",
        "Anexe o documento, se houver, e escolha a data desejada. Prazo mais curto que o padrão exige uma justificativa.",
        "Marque as confirmações e clique em \"Enviar pedido\". Você acompanha o andamento em \"Meus pedidos\".",
        "Atalho: se aparecer \"Colar o texto de um e-mail ou WhatsApp\", a IA sugere o preenchimento e você confere antes de aplicar. Use só dados fictícios.",
      ],
    },
    juridico: {
      titulo: "Como usar: fila do Jurídico",
      intro: "Aqui ficam os pedidos das áreas, já ordenados por urgência.",
      subtitulo: "O que você pode fazer",
      itens: [
        "Recebidos: pedidos novos, ainda sem ninguém atendendo. Em atendimento: pedidos já assumidos (os seus aparecem primeiro).",
        "A ordem considera vencidos, vence hoje, prazo curto e vence nesta semana. Os avisos piscando são os mais urgentes.",
        "Use a busca e os filtros para achar um pedido. \"Como a fila é ordenada\" explica a regra.",
      ],
      subtitulo2: "Como atender um chamado",
      passos: [
        "Clique no pedido para abrir os detalhes e o histórico.",
        "Clique em \"Assumir\" para ficar responsável.",
        "Se faltar algo, use \"Pedir informações\": o solicitante é avisado e o pedido fica aguardando.",
        "Em minutas em PDF, use \"Conferir\" para a IA comparar o documento com o que foi informado.",
        "Ao terminar, clique em \"Concluir\" (a mensagem é opcional). Também há \"Ajustar prioridade\" e \"Cancelar pedido\".",
      ],
    },
    admin: {
      titulo: "Como usar: Administração",
      intro: "O administrador cuida do acesso ao sistema e da demonstração. Ele não abre nem atende pedidos.",
      subtitulo: "O que você pode fazer",
      itens: [
        "Usuários: ver quem tem acesso, criar usuários (Solicitante, Jurídico ou Administrador) e desativar contas. As contas de demonstração são protegidas.",
        "Demonstração: restaurar os dados de exemplo (digite RESTAURAR para confirmar) e apagar o que foi criado nos testes.",
        "Apresentação ao vivo: ligar ou desligar a entrada por QR code para uma plateia.",
        "Para ver os pedidos, entre como Solicitante ou Jurídico (Sair, depois outro perfil).",
      ],
    },
  };

  const script = document.currentScript;
  const pagina = script && script.dataset.pagina;
  const conteudo = AJUDAS[pagina];
  if (!conteudo) {
    return;
  }
  const chave = "ajuda-vista:" + pagina;

  function elemento(tag, texto, classe) {
    const item = document.createElement(tag);
    if (texto) {
      item.textContent = texto;
    }
    if (classe) {
      item.className = classe;
    }
    return item;
  }

  function lista(tag, textos) {
    const item = elemento(tag);
    for (const texto of textos) {
      item.appendChild(elemento("li", texto));
    }
    return item;
  }

  function lembrar() {
    try {
      localStorage.setItem(chave, "1");
    } catch (erro) {
      // Sem armazenamento, o popup só abre pelo botão.
    }
  }

  function montar() {
    const caixa = elemento("dialog", "", "popup-ajuda");
    caixa.setAttribute("aria-labelledby", "titulo-ajuda");
    const titulo = elemento("h2", conteudo.titulo);
    titulo.id = "titulo-ajuda";
    caixa.appendChild(titulo);
    caixa.appendChild(elemento("p", conteudo.intro));
    if (conteudo.itens) {
      caixa.appendChild(elemento("h3", conteudo.subtitulo));
      caixa.appendChild(lista("ul", conteudo.itens));
    }
    if (conteudo.passos) {
      if (conteudo.subtitulo2) {
        caixa.appendChild(elemento("h3", conteudo.subtitulo2));
      }
      caixa.appendChild(lista("ol", conteudo.passos));
    }
    const fechar = elemento("button", "Entendi", "principal");
    fechar.type = "button";
    fechar.addEventListener("click", () => caixa.close());
    caixa.appendChild(fechar);
    caixa.addEventListener("close", lembrar);
    document.body.appendChild(caixa);

    const botao = elemento("button", "Como usar?", "botao-ajuda");
    botao.type = "button";
    botao.addEventListener("click", () => {
      if (!caixa.open) {
        caixa.showModal();
      }
    });
    document.body.appendChild(botao);
    return caixa;
  }

  function jaViu() {
    try {
      return localStorage.getItem(chave) === "1";
    } catch (erro) {
      return true;
    }
  }

  function iniciar() {
    const caixa = montar();
    if (jaViu()) {
      return;
    }
    // Nas telas com menu, espera o login ser confirmado: sem sessão a página redireciona.
    const tela = document.querySelector(".app");
    let tentativas = 0;
    const espera = setInterval(() => {
      tentativas += 1;
      const pronta = !tela || getComputedStyle(tela).display !== "none";
      if (pronta && !caixa.open) {
        clearInterval(espera);
        // Marca ao abrir: recarregar ou sair sem fechar também conta como visto.
        lembrar();
        caixa.showModal();
      } else if (tentativas > 40) {
        clearInterval(espera);
      }
    }, 250);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }
})();
