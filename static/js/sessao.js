// Funções globais usadas por todas as páginas.
// Regra: todo texto vindo do servidor é exibido só com x-text ou textContent, nunca como HTML.

const CAMINHO_INICIAL = {
  administrador: "/admin",
  juridico: "/juridico",
  solicitante: "/solicitante",
};

// O servidor guarda e valida só os códigos; os rótulos ficam aqui, no front.
const ROTULOS_PERFIL = {
  administrador: "Administrador",
  juridico: "Jurídico",
  solicitante: "Solicitante",
};

const ROTULOS_AREA = {
  comercial: "Comercial",
  operacoes: "Operações",
  financeiro: "Financeiro",
  rh: "RH",
  compliance: "Compliance",
};

const ROTULOS_STATUS = {
  recebida: "Recebida",
  em_analise: "Em análise",
  aguardando_solicitante: "Aguardando solicitante",
  concluida: "Concluída",
  cancelada: "Cancelada",
};

const ROTULOS_EVENTO = {
  criado: "Pedido aberto",
  status_alterado: "Status alterado",
  responsavel_alterado: "Responsável definido",
  prioridade_ajustada: "Prioridade ajustada",
  complemento_solicitado: "Jurídico pediu informações",
  complemento_respondido: "Solicitante respondeu",
  comentario: "Comentário",
};

const ROTULOS_AJUSTE = {
  topo: "topo da fila",
  fim: "fim da fila",
  normal: "voltou à regra",
};

function descreverEvento(evento) {
  const rotulo = ROTULOS_EVENTO[evento.tipo] || evento.tipo;
  if (evento.ajuste_novo) {
    return rotulo + ": " + (ROTULOS_AJUSTE[evento.ajuste_novo] || evento.ajuste_novo);
  }
  if (evento.status_novo) {
    return rotulo + ": " + (ROTULOS_STATUS[evento.status_novo] || evento.status_novo);
  }
  return rotulo;
}

// ---------------------------------------------------------------- consulta periódica
// Usado pela fila do Jurídico e por Meus pedidos.

const INTERVALO_CONSULTA_MS = 10000;
// Sem limite, uma consulta presa impediria todas as seguintes.
const TEMPO_LIMITE_CONSULTA_MS = 10000;
const DURACAO_MARCA_MS = 60000;

// Elementos que servem de referência para a tela não "pular" quando algo muda acima.
const SELETOR_REFERENCIA =
  "main .linha-pedido, main .colunas h2, main .colunas dt, main .colunas li, main .formulario-acao";

function visivel(elemento) {
  return elemento.isConnected && elemento.getClientRects().length > 0;
}

// Aplica uma mudança de dados mantendo no mesmo lugar o que a pessoa está vendo. O
// campo em uso manda; sem ele, vale o deslocamento da maioria das referências (uma
// linha que mudou de posição não arrasta a tela).
function aplicarSemMoverTela(componente, aplicar) {
  const campo = document.activeElement;
  const emUso = campo && campo.matches("main textarea, main input, main select") ? [campo] : [];
  const abaixoDoTopo = Array.from(document.querySelectorAll(SELETOR_REFERENCIA))
    .filter((elemento) => visivel(elemento) && elemento.getBoundingClientRect().top >= 0)
    .slice(0, 5);
  const medir = (elemento) => ({ elemento, topo: elemento.getBoundingClientRect().top });
  const campos = emUso.filter(visivel).map(medir);
  const outros = abaixoDoTopo.map(medir);

  aplicar();
  // No alto da página não há o que compensar: o aviso novo deve aparecer.
  if (window.scrollY === 0) {
    return;
  }
  componente.$nextTick(() =>
    requestAnimationFrame(() => {
      const deslocamentos = (referencias) =>
        referencias
          .filter(({ elemento }) => visivel(elemento))
          .map(({ elemento, topo }) => Math.round(elemento.getBoundingClientRect().top - topo));
      let valores = deslocamentos(campos);
      if (valores.length === 0) {
        valores = deslocamentos(outros);
      }
      const vezes = (valor) => valores.filter((item) => item === valor).length;
      const deslocamento = valores.sort((a, b) => vezes(b) - vezes(a))[0];
      if (deslocamento) {
        window.scrollBy(0, deslocamento);
      }
    })
  );
}

// ---------------------------------------------------------------- API

async function chamarApi(metodo, caminho, corpo, sinal) {
  // X-Requisicao-App em todas as chamadas: segunda camada contra CSRF nas rotas multipart.
  const opcoes = {
    method: metodo,
    cache: "no-store",
    credentials: "same-origin",
    headers: { "X-Requisicao-App": "1" },
  };
  if (sinal) {
    opcoes.signal = sinal;
  }
  if (corpo instanceof FormData) {
    // Sem Content-Type: o navegador monta o multipart com o boundary.
    opcoes.body = corpo;
  } else if (corpo !== undefined && corpo !== null) {
    opcoes.headers["Content-Type"] = "application/json";
    opcoes.body = JSON.stringify(corpo);
  }

  let resposta;
  try {
    resposta = await fetch(caminho, opcoes);
  } catch (erro) {
    return { status: 0, dados: null };
  }

  let dados = null;
  const tipoConteudo = resposta.headers.get("content-type") || "";
  if (resposta.status !== 204 && tipoConteudo.includes("application/json")) {
    try {
      dados = await resposta.json();
    } catch (erro) {
      dados = null;
    }
  }
  return { status: resposta.status, dados: dados };
}

// ---------------------------------------------------------------- sessão

// Igual à do servidor (app/servicos/apresentacao.py), que a manda no 401.
const MENSAGEM_APRESENTACAO_ENCERRADA = "Apresentação encerrada. Leia o QR de novo.";

async function consultarSessao() {
  const { status, dados } = await chamarApi("GET", "/api/sessao");
  if (status === 200 && dados) {
    // Sempre booleano: um undefined num :disabled deixaria o botão desabilitado.
    dados.usuario.apresentacao = dados.apresentacao === true;
    return { usuario: dados.usuario, encerrada: false };
  }
  const encerrada =
    status === 401 && Boolean(dados) && dados.detail === MENSAGEM_APRESENTACAO_ENCERRADA;
  return { usuario: null, encerrada: encerrada };
}

async function obterUsuarioAtual() {
  return (await consultarSessao()).usuario;
}

// Só navegação: a proteção de verdade está na API, que responde 401/403.
async function exigirPerfil(perfis) {
  const { usuario, encerrada } = await consultarSessao();
  if (!usuario) {
    // Na página que carrega não há rascunho a perder.
    location.replace(encerrada ? "/apresentacao" : "/login");
    return null;
  }
  if (!perfis.includes(usuario.perfil)) {
    location.replace(CAMINHO_INICIAL[usuario.perfil]);
    return null;
  }
  return usuario;
}

async function sair() {
  await chamarApi("DELETE", "/api/sessao");
  location.replace("/login");
}

// Datas puras ("AAAA-MM-DD") são formatadas quebrando o texto: new Date("AAAA-MM-DD")
// seria lido como meia-noite UTC e, em São Paulo, mostraria o dia anterior.
function formatarData(textoIso) {
  if (typeof textoIso !== "string") {
    return "";
  }
  const partes = textoIso.split("-");
  if (partes.length !== 3) {
    return textoIso;
  }
  return partes[2] + "/" + partes[1] + "/" + partes[0];
}

function formatarDataHora(iso) {
  if (typeof iso !== "string") {
    return "";
  }
  return new Date(iso).toLocaleString("pt-BR", {
    timeZone: "America/Sao_Paulo",
    dateStyle: "short",
    timeStyle: "short",
  });
}

function formatarTamanho(bytes) {
  if (typeof bytes !== "number") {
    return "";
  }
  if (bytes < 1024) {
    return bytes + " B";
  }
  if (bytes < 1024 * 1024) {
    return (bytes / 1024).toFixed(0) + " KB";
  }
  return (bytes / (1024 * 1024)).toFixed(1).replace(".", ",") + " MB";
}

// Único ponto do front que atribui uma URL a um elemento: só a URL blob: local, gerada
// pelo navegador. O nome em download não é URL, e o navegador o higieniza.
// Devolve null no sucesso ou a mensagem de erro.
async function baixarAnexo(anexo) {
  if (!anexo || !Number.isInteger(anexo.id)) {
    return "Anexo inválido.";
  }
  let resposta;
  try {
    resposta = await fetch("/api/anexos/" + anexo.id, {
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch (erro) {
    return "Não foi possível baixar o anexo agora. Tente novamente.";
  }
  if (resposta.status === 401) {
    location.replace("/login");
    return "Faça login para continuar.";
  }
  if (resposta.status === 404) {
    return "Anexo não encontrado.";
  }
  if (resposta.status === 503) {
    return "Não foi possível baixar o anexo agora. Tente novamente em instantes.";
  }
  if (resposta.status !== 200) {
    return "Não foi possível baixar o anexo agora. Tente novamente.";
  }
  const conteudo = await resposta.blob();
  const url = URL.createObjectURL(conteudo);
  const link = document.createElement("a");
  link.href = url;
  link.download = typeof anexo.nome === "string" ? anexo.nome : "anexo";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(function () {
    URL.revokeObjectURL(url);
  }, 10000);
  return null;
}
