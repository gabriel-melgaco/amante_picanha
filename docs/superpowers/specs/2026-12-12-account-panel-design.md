# Painel lateral Minha conta — Fase 3.1

## Intenção

Cliente autenticado abre Minha conta sem sair da página atual. O cabeçalho
passa a abrir um painel modal lateral com Informações pessoais, Meus endereços,
Meus pedidos (em breve) e Sair, reaproveitando os fluxos já validados da Fase 3.
Login, cadastro, recuperação, confirmação de e-mail, Google e as URLs
`/account/*` continuam existindo e funcionando como hoje.

## Metas

- Ícone de pessoa no acesso do cabeçalho; botão para autenticado, link para
  anônimo.
- Painel abre pela direita, sem navegação, com fundo escurecido/embaçado,
  foco contido e restaurado, Escape, botão Fechar e bloqueio de rolagem.
- Menu com as três opções e Sair; Meus pedidos marcado como "Em breve", sem
  lista fictícia.
- Informações pessoais e Meus endereços renderizam o conteúdo dentro do painel.
- Logout, troca de conta e sessão expirada limpam o conteúdo privado e fecham o
  painel.

## Não-metas

- Pedidos, checkout, pagamento, frete ou CEP.
- Remover ou redirecionar `/account`, `/account/customer`,
  `/account/addresses` e as páginas de autenticação.
- Novas APIs ou regras de gravação. Os fluxos existentes são a única fonte.

## Abordagens

- **A — prop `embedded` no layout (escolhida).** `ClientPageLayout` ganha um
  modo que troca `AccountLayout`/`<main>` por uma seção compacta; as páginas
  repassam a prop. Menor diff, fluxos e testes atuais intactos. Custo: o painel
  acopla às páginas e precisa tratar títulos, links internos e ids duplicados.
- **B — extrair fluxos internos.** Mais limpo, porém mexe nos arquivos maiores
  da Fase 3 e aumenta o diff sem mudar o comportamento.
- **C — embutir as páginas como estão.** Mostraria `<main>`, links de página e
  trocaria a rota com o painel aberto. Rejeitada.

## Desenho

### Cabeçalho

`Nav.jsx`:

- Autenticado: `<button type="button" class="nav-auth" aria-label="Minha conta"
  aria-haspopup="dialog" aria-controls="account-panel">` com ícone de pessoa
  (`aria-hidden`) + texto atual.
- Anônimo: mantém `Link` para `/account/login`, com o mesmo ícone.
- `App` mantém o estado de abertura; Nav recebe `onOpenAccount` e o painel
  recebe `open`/`onClose`. O conteúdo do painel só é montado quando aberto,
  evitando DOM, fetches e ids duplicados com a página. A identificação
  acessível continua no `aria-label`; os textos visuais seguem `aria-hidden`.
- Ícone SVG inline no traço dos ícones existentes; sem dependência nova.

### Painel

Novo `web/src/components/AccountPanel.jsx`, renderizado em `App.jsx` ao lado do
`CartDialog` (dentro de `AuthProvider`).

- `<dialog id="account-panel" class="account-panel" aria-labelledby="account-panel-title">`.
- `showModal()` nativo: foco contido, fundo inerte, Escape e restauração de foco
  do abridor. Sem focus trap manual.
- Cabeçalho fixo: "Minha conta", botão Fechar; em subview, botão Voltar ao menu.
- Views: `menu` (padrão), `personal`, `addresses`.
  - Menu: nome/e-mail do usuário, botões Informações pessoais e Meus endereços,
    Meus pedidos como item desabilitado com "Em breve", botão Sair.
  - Personal: `<CustomerData embedded />`.
  - Addresses: `<Addresses embedded onOpenCustomer={() => setView('personal')} />`.
- Sair reutiliza o fluxo de `AccountHome`: aborta requisição pendente, evita
  clique duplo, trata `logged_out`/`ambiguous` com as mensagens atuais e exibe
  falha em `AuthAlert`. Sucesso fecha o painel e navega para `/`, como a página.
- Efeito de sessão: quando `status` deixa de ser `authenticated` ou o `user.id`
  muda, volta ao menu, limpa alerta e fecha o diálogo. O conteúdo privado
  desmonta; requisições em voo são abortadas pelos `useEffect` existentes.
- IDs de heading no modo embutido são próprios do painel, sem colidir com a
  página que fica atrás do modal.
- Se a rota atual já é a página correspondente (`/account/customer` para
  Informações pessoais, `/account/addresses` para endereços), o painel fecha e
  mantém a página, em vez de montar o mesmo fluxo duas vezes no DOM (ids e
  labels duplicados). O clique inicial no cabeçalho continua abrindo o painel.

### Conteúdo embutido

- `ClientPageLayout` aceita `embedded`. Embutido: renderiza uma `<section>`
  compacta com o mesmo título, intro, alertas e children; sem `<main>`, sem
  eyebrow e sem os links de rodapé "Voltar a Minha conta"/"Catálogo".
- `CustomerData` e `Addresses` aceitam `embedded` e repassam. Nada mais muda:
  `useClientPage`, API, validação, confirmação de identidade, edição, lista,
  paginação e recuperação continuam os mesmos.
- `Addresses` aceita `onOpenCustomer`: quando o perfil comercial não existe, o
  antigo link para `/account/customer` vira botão que troca a view do painel.
  Fora do painel continua sendo o link atual.
- `IdentityDialog` abre como segundo `dialog` modal sobre o painel. O modal
  nativo impede interação com o painel enquanto estiver aberto; Escape e
  `pending` continuam sob o controle dele. O painel não fecha por clique no
  fundo nesse estado, porque o clique vai para o diálogo de identidade.
- Fechar o painel durante um salvamento desmonta o fluxo e aborta como sair da
  página hoje; não há confirmação de descarte nova. O único bloqueio novo é o
  logout pendente do próprio painel.

### Visual e comportamento

- Drawer à direita: `margin-left:auto`, largura `min(32rem, 100vw)`, altura
  `100dvh`, rolagem interna, borda esquerda. Animação de entrada deslizando;
  desativada em `prefers-reduced-motion`.
- `::backdrop` com escurecimento + `backdrop-filter: blur(4px)`; fallback só de
  cor onde o filtro não existir.
- Clique no fundo fecha (comparação de coordenadas com o retângulo do diálogo),
  exceto com logout pendente.
- Rolagem do documento travada enquanto `#account-panel[open]` via `:has`;
  liberada ao fechar.
- Mobile: largura total, cabeçalho e botões com alvo de 44px; formulários
  existentes mantêm o layout responsivo atual.

## Validação

- `Nav.test.jsx`: anônimo continua link; autenticado vira botão com
  `aria-haspopup="dialog"` e nome acessível.
- Novo `AccountPanel.test.jsx`: abre sem mudar a URL; menu e "Em breve";
  conteúdo embutido de informações e endereços; troca de view pelo aviso de
  dependência; Voltar/Fechar; logout fecha, limpa e navega; sessão expirada
  fecha.
- Regressões: `CustomerData.test.jsx`, `Addresses.test.jsx`, `App.test.jsx`,
  `App.cart.test.jsx` e suíte web completa.
- Manual: desktop/mobile, teclado, foco, Escape, fundo, confirmação de
  documento sobre o painel, carrinho sem abertura concorrente.

## Entrega

Sem deploy ou restart. O diff da Fase 3 já foi commitado. Ao final: suíte web
verde, um commit do painel com código, testes e docs, e push em `develop`, salvo
instrução contrária. Nenhuma alteração de backend.
