# Fila Jurídico

Este é um protótipo de uma aplicação para centralizar em uma única fila as solicitações feitas ao time Jurídico, feita para atender um case técnico do processo seletivo de estágio em desenvolvimento de sistemas do Grupo Alocc.

- **Sistema no ar:** https://fila-juridico.vercel.app
- **Código:** https://github.com/r-viana/fila-juridico

## Como abrir e usar

Abra o link acima. A tela de login lista contas de demonstração, todas com a mesma senha pública, `demo-fila-2026`. Há um perfil de cada tipo:

| Perfil | Conta de exemplo | O que faz |
|---|---|---|
| Solicitante | Bruno Alves (Comercial) | Abre pedidos, acompanha o andamento, responde ao Jurídico |
| Jurídico | Rafael Lima | Atende a fila, assume pedidos, muda o status, ajusta a prioridade |
| Administrador | Marina Costa | Cria e desativa usuários |

Sugestão de caminho para avaliar:

1. Entre como **Bruno**, abra **Novo pedido**, escolha um tipo e veja os campos e o checklist mudarem. O botão de enviar só libera com tudo preenchido.
2. Entre como **Rafael** e veja a fila: o que está vencido, vence hoje ou vence nesta semana aparece sem abrir o item, e cada pedido mostra por que está naquela posição.
3. Volte como **Bruno** em **Meus pedidos** e veja o status, o responsável e a linha do tempo.

Cada tela tem um botão **Como usar?** com uma explicação curta.

Os dados são fictícios. A demonstração pode ser restaurada (veja "Restaurar a demonstração").

## Como entendi o problema

É informado que o Jurídico recebe pedidos por e-mail, WhatsApp e Teams, de forma não estruturada. Isso gera três problemas: pedidos incompletos, nenhum critério de prioridade e status que só se descobre perguntando a alguém. Dado o cenário, decidi priorizar:

1. **Pedir certo:** cada tipo de demanda tem seus campos obrigatórios e um checklist, e o pedido só é enviado completo.
2. **Atender na ordem certa:** uma fila ordenada por uma regra simples, explicada na própria tela.
3. **Transparência:** quem pede consegue ver o status do pedido e quem é o responsável, sem precisar entrar em contato com ninguém.


## Tipos de demanda e campos obrigatórios

A regra para escolher os campos foi: **o que o Jurídico precisaria perguntar de volta se não viesse no pedido.** Os tipos ficam em `app/tipos_demanda.py`; acrescentar um tipo não exige migração.

| Tipo | Risco | Prazo padrão | Obrigatórios | Checklist |
|---|---|---|---|---|
| Revisão de contrato com fornecedor | médio | 10 dias | razão social, CNPJ, objeto, vigência, "já existe contrato anterior?", faixa de valor, **minuta anexada** | gestor aprovou; a minuta é a versão final |
| Contrato com cliente | alto | 7 dias | nome do cliente, serviço contratado, condições comerciais aprovadas, assessor, faixa de valor anual | condições aprovadas pela alçada; KYC concluído com Compliance |
| Parecer / consulta jurídica | baixo | 15 dias | pergunta, contexto e fatos, decisão que depende da resposta | gestor ciente; não é revisão de contrato |
| Societário / procuração | alto | 10 dias | o que é preciso, empresa do grupo, descrição do ato, pessoas envolvidas, onde será usado | assinantes cientes e disponíveis; gestor aprovou |

Outras regras do envio:

- A data-limite é opcional; se não vier, vale o prazo padrão do tipo. Uma data **mais curta que o padrão exige justificativa**, e o pedido aparece para o Jurídico marcado como "prazo curto solicitado". Data no passado ou além de dois anos é recusada.
- As perguntas de sim/não do enunciado viraram campos obrigatórios Sim/Não. O checklist guarda só as confirmações.
- Anexos: PDF, DOC e DOCX, até 4 MB por arquivo, guardados num bucket privado do Supabase Storage. A baixa passa pelo servidor, que confere a permissão.

## Como a fila é priorizada

**Regra em uma frase:** primeiro o que o Jurídico decidiu, depois o prazo, depois risco, valor e tempo parado.

1. **Ajuste do Jurídico.** Pedidos enviados ao "topo" vêm antes de todos; os enviados ao "fim" vêm depois dos demais.
2. **Faixa de prazo** (dias corridos até a data-limite, fuso de São Paulo): Vencido, Vence hoje, Crítico (1 a 5 dias), Vence em breve (6 a 20 dias) e Longo prazo (mais de 20 dias).
3. **Pontos**, para desempatar dentro da faixa:
   - risco do tipo: baixo 10, médio 20, alto 30;
   - faixa de valor: até R$ 100 mil 10, até R$ 1 milhão 20, acima de R$ 1 milhão 30;
   - tempo parado: 2 pontos por dia desde o último andamento, no máximo 30.
4. **Empate:** data-limite mais próxima e, depois, pedido mais antigo.

O selo **"Vence nesta semana"** marca os próximos 7 dias corridos (sem contar hoje), e o contador no topo da fila usa o mesmo critério. A faixa, os pontos e os motivos são calculados a cada leitura e **nunca gravados**, então a fila nunca fica desatualizada. Cada cartão mostra os motivos da posição, e a tela mostra o texto da regra, gerado do mesmo código que ordena.

**Por que essa regra.** Prazo vem antes de tudo porque é um fato do mundo real: ninguém discute que o que vence hoje vem antes. Risco e valor medem o que se perde se o pedido der errado. O tempo parado evita que um pedido de baixa prioridade fique esquecido para sempre. Área e pessoa que pediu **não somam pontos**, para a fila não depender de quem pede mais alto.

**Contra o "tudo é urgente".** O solicitante não escolhe prioridade. Ele informa dados objetivos (tipo, valor, data-limite), e uma data curta pede justificativa visível ao Jurídico. Só o Jurídico ajusta a prioridade.

**Quando a regra erra.** O Jurídico pode mandar um pedido para o topo, para o fim ou voltar à regra, **sempre com motivo**. O ajuste aparece no cartão e na linha do tempo, e o solicitante vê o mesmo motivo.

## Ações e status

Status: Recebida → Em análise → Aguardando solicitante → Concluída, ou Cancelada.

- O Jurídico **assume** o pedido (assumir de outra pessoa exige confirmação explícita), muda o status e **devolve pedindo complemento**. O solicitante responde na tela, com arquivo se precisar, e o pedido volta para Em análise.
- **Aguardando solicitante** tem seção própria na fila. O prazo **não pausa**, porque a data-limite é um fato externo; se vencer enquanto espera, aparece marcado como vencido.
- Para o solicitante, esse pedido aparece em destaque como "Ação necessária", com o que o Jurídico pediu.
- Cancelam o Jurídico e quem abriu o pedido, antes da conclusão, sempre com motivo.
- **Comentários** visíveis aos dois lados. O solicitante vê um aviso de novidades em Meus pedidos.
- A fila do Jurídico se atualiza sozinha a cada 10 segundos.
- Toda ação grava um evento na linha do tempo, com quem fez e quando.

## Uso de IA dentro do sistema

Duas funções, ambas com o provedor **Groq** (modelo `openai/gpt-oss-120b`). O princípio é: **a IA sugere, a pessoa confirma, a regra decide.** A prioridade, o status e o checklist nunca passam pela IA.

1. **Colar o pedido.** O solicitante cola um e-mail ou WhatsApp e a IA sugere o tipo e os campos. Os campos de texto vêm como **trechos literais do original**, e o sistema confere que o trecho existe no texto; só o título é redigido pela IA. O solicitante revisa e envia pelo fluxo normal. Justificativa e checklist nunca são preenchidos pela IA.
2. **Conferência da minuta** (Jurídico, só em contrato com fornecedor). A IA extrai do PDF o nome da parte, os CNPJs e a vigência, e o sistema compara com o formulário: Confere, Diverge ou Não encontrado. A IA **não recebe os valores do formulário**, para não ser induzida a concordar.

Cuidados:

- Cada botão avisa: "O conteúdo será enviado a um serviço externo (Groq). Use somente dados fictícios." Na versão de produção, isso exigiria uma avaliação de LGPD e contrato com o provedor.
- Limites de uso (cota do plano gratuito): 30 chamadas por usuário em 24 horas, e limites globais por minuto e por dia. Acima disso o sistema responde com um aviso, sem quebrar o resto.
- Sem a chave da Groq, tudo continua funcionando, menos a IA.
- **Limitação conhecida:** texto invisível dentro de um PDF (por exemplo, branco sobre branco) é lido como texto normal. A conferência só funciona com PDFs que têm texto; não há OCR.

## Demonstração ao vivo (QR code)

O administrador inicial pode ligar a **apresentação**, que mostra um QR code. Quem lê o QR entra na conta "Apresentação - Teste" sem digitar senha, abre pedidos (sem anexos, limitados em quantidade) e aparece na fila do Jurídico em tempo real. Essa conta não usa IA, e o código do link muda a cada vez que a apresentação é ligada.

## Premissas

- Os prazos padrão por tipo (10, 7, 15 e 10 dias) e os pesos de risco são suposições minhas, ajustáveis em `app/tipos_demanda.py` e `app/servicos/prioridade.py`.
- A **faixa de valor** é informada pelo solicitante e pode ser exagerada. O Jurídico vê o valor e pode adiar o pedido, com motivo.
- Dias corridos, sem dias úteis nem feriados.
- Um pedido é de uma pessoa e uma empresa do grupo; não há delegação.
- Todo o histórico, inclusive os motivos, é visível ao solicitante. Não há nota interna do Jurídico.
- Se duas pessoas agem quase juntas no mesmo pedido, vale a última ação permitida, e a linha do tempo mostra as duas.
- As contas de demonstração têm **senha pública de propósito**. Elas são protegidas (não podem ser desativadas) e não há troca de senha.

## O que decidi não fazer

- E-mail ou WhatsApp automático (o aviso ao solicitante fica dentro do sistema; o envio por e-mail foi cortado de propósito).
- Abrir chamado por e-mail, importar conversas e integrar com Teams.
- Dias úteis e feriados.
- Reabrir pedido concluído, delegar, paginar a fila ou ter uma tela de encerrados.
- Notas internas do Jurídico, relatórios e métricas.
- OCR e conferência de tipos além do contrato com fornecedor.
- Troca obrigatória de senha no primeiro acesso, redefinição de senha pelo administrador, reativação de usuário, limite de tentativas de login e auditoria das ações do administrador.

## Limitações conhecidas

- O **logout não invalida uma cópia do cookie**: ela vale até expirar (12 horas). Trocar `SESSAO_SEGREDO` derruba todas as sessões.
- Mudar o `ADMIN_EMAIL` depois da criação cria um segundo administrador protegido.
- A criação de usuários pela conta de administradora de demonstração não tem limite, e cada criação custa um hash de senha.
- O **restaurar a demonstração apaga o histórico** e é auditado só pelo log do servidor. Se algum arquivo do Storage falhar na remoção, pode sobrar um objeto órfão.
- Alguns campos de texto ainda respondem erro 500 a um tipo raro de caractere inválido (surrogate isolado, `\ud800`).
- Nenhum teste automatizado executa o JavaScript das telas; a conferência das telas foi manual.
- O plano gratuito do Supabase **pausa o projeto após cerca de 7 dias sem atividade**. Abra o sistema alguns dias antes de qualquer avaliação; se estiver pausado, reative pelo painel do Supabase.

## Tecnologia

- **Back-end:** Python 3.13, FastAPI, SQLAlchemy 2 e Alembic, PostgreSQL (Supabase) por psycopg 3.
- **Front-end:** HTML, CSS e Alpine.js servidos como arquivos estáticos, sem etapa de build.
- **Segurança:** senhas com argon2, sessão em cookie assinado (`HttpOnly`, `Secure`, `SameSite=Lax`), perfil checado em toda rota da API (há um teste que falha se uma rota nova ficar sem login), cabeçalho exigido nas escritas como segunda proteção contra CSRF, tabelas com RLS e conexão sem a Data API do Supabase.
- **Hospedagem:** Vercel (código) e Supabase (banco e arquivos).
- **Testes:** pytest, mais de mil casos, sem acessar o banco real nem a Groq.

Estrutura: `app/rotas` (API), `app/servicos` (regras de negócio), `app/esquemas` (Pydantic), `app/modelos.py` (tabelas), `static/` (telas), `migracoes/` (Alembic) e `tests/`.

## Rodar localmente

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # Linux/macOS: .venv/bin/python
cp .env.example .env        # preencha as variáveis (veja os comentários do arquivo)
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.criar_dados_exemplo       # contas de demonstração
.venv/Scripts/python -m app.criar_pedidos_exemplo     # 12 pedidos com datas relativas a hoje
.venv/Scripts/python -m uvicorn app.main:app --reload
.venv/Scripts/python -m pytest
```

Variáveis: `DATABASE_URL` (pooler de transação), `DATABASE_URL_MIGRACOES` (só local), `SESSAO_SEGREDO`, `ADMIN_*`, `SUPABASE_URL`, `SUPABASE_CHAVE_SECRETA` e `GROQ_API_KEY`. As duas últimas famílias são opcionais: sem elas o app sobe e só anexos e IA ficam indisponíveis. Nunca publique o `.env`.

## Restaurar a demonstração

Os pedidos de exemplo têm datas relativas a hoje e envelhecem. Antes de uma avaliação, entre como o **administrador inicial** (o definido em `ADMIN_EMAIL`) e use o botão de restaurar. Ele apaga os pedidos e os anexos, recria os 12 pedidos de exemplo e um contrato de fornecedor com PDF para testar a conferência, e zera a cota de armazenamento. Só o administrador inicial pode fazer isso.
