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

async function chamarApi(metodo, caminho, corpo) {
  const opcoes = {
    method: metodo,
    cache: "no-store",
    credentials: "same-origin",
    headers: {},
  };
  if (corpo !== undefined && corpo !== null) {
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

async function obterUsuarioAtual() {
  const { status, dados } = await chamarApi("GET", "/api/sessao");
  return status === 200 && dados ? dados.usuario : null;
}

// Só navegação: a proteção de verdade está na API, que responde 401/403.
async function exigirPerfil(perfis) {
  const usuario = await obterUsuarioAtual();
  if (!usuario) {
    location.replace("/login");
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
