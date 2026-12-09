# Fase 4 — interface React de autenticação

Data: 2026-12-08
Status: implementada localmente e testada em isolamento; commit em `develop`
feito ao final desta fase. Não publicada, sem deploy, sem migração do banco
ativo e sem ativação pública.
Base: `develop` em `c52e8aa`, backend das Fases 2/3 implementado e testado
localmente, gate `ACCOUNTS_API_ENABLED=false` e banco ativo intocado.

## Intenção

Entregar as telas React de login, cadastro, confirmação/reenvio de e-mail,
recuperação de senha e um shell mínimo de conta, consumindo os endpoints
nativos do allauth headless já existentes. Uma única tela de login atende
clientes e administradores. O catálogo e o carrinho continuam públicos.

## Fora de escopo

- Google/OAuth/social, MFA, painel administrativo, clients, checkout.
- Cadastro de dados comerciais, endereço, edição de e-mail/senha fora do
  reset, `create_admin`, link funcional para admin.
- Ativar `ACCOUNTS_API_ENABLED`, enviar e-mail real, migrar o banco ativo,
  reconstruir/reiniciar containers ou fazer deploy.
- Trocar o formato/chave do carrinho ou mesclar carrinho com o servidor.

## Evidência dos contratos (probe isolado)

Probe executado contra PostgreSQL isolado, com `locmem`, sem tocar no banco
ativo. Envelopes reais observados:

| Ação | Resultado |
|---|---|
| `POST auth/signup` | `401` + `data.flows=[login, signup, {id:verify_email,is_pending:true}]` + `meta.is_authenticated=false` |
| `GET auth/session` com sessão pendente | `401` + os mesmos flows |
| `PUT account/email` com sessão pendente | `401` + os mesmos flows; **0 e-mails** |
| `POST auth/email/verify/resend` | `409` + `{status:409}` |
| `POST auth/login` com senha correta e e-mail pendente | `401` + fluxo `verify_email` pendente; pode não enviar e-mail por causa do limite de 60 s |
| `GET auth/email/verify` com header da chave | `200` + `data.email`, `data.user`, `meta.is_authenticating=true`; não confirma |
| `POST auth/email/verify` com chave válida | `401` + flows `[login, signup]` + `meta.is_authenticated=false`; confirma sem sessão |
| `POST auth/password/request` | `200` + `{status:200}` genérico |
| `GET auth/password/reset` com header da chave | `200` + `data.user`; não altera a senha |
| `POST auth/password/reset` com chave válida | `401` + flows `[login, signup]` + `meta.is_authenticated=false`; não autentica |
| `DELETE auth/session` | `401` + flows `[login, signup]` + `meta.is_authenticated=false`; logout concluído |
| Chave inválida/expirada | `400` + `errors[0].code=invalid_or_expired_key` |
| Login com senha errada/conta inexistente | `400` + `errors[0].code=email_password_mismatch` |
| CSRF ausente/inválido | `403` (HTML nativo do Django, não JSON) |

Regra de interpretação: **nunca** tratar `401` genericamente como sucesso.
Cada endpoint tem seu envelope:

- confirmação/reset: sucesso é `401` com `meta.is_authenticated=false` e sem
  `verify_email` pendente (no reset, o endpoint já é a evidência);
- logout: sucesso é `401` com `meta.is_authenticated=false`;
- login: `200` é autenticado; `401` só é pending quando o fluxo
  `verify_email.is_pending=true` existe;
- `400` é validação/credenciais; `403` pode ser CSRF HTML; `409` é conflito;
  `429` é limite; `503` é gate fechado.

## Abordagens consideradas

### Roteador

1. **react-router-dom 7 (escolhido).** Mantido, compatível com React 19/Vite
   8, rotas de caminho reais, `Link`/`useNavigate`/`useParams`, testes com
   `MemoryRouter`. Dependência explícita e lockfile atualizado.
2. `wouter`: menor, mas menos padrão para formulários/rotas aninhadas e
   redirecionamentos; não ganha o suficiente para justificar a escolha.
3. Roteador próprio: proibido pelo escopo e arriscado para deep links.

### Estado de autenticação

1. **Context + `useReducer`/estado explícito (escolhido).** Um único
   `AuthProvider`, estados `loading | anonymous | authenticated |
   unavailable`, sem dependência nova.
2. Store externo (Zustand/Redux): dependência e boilerplate sem ganho para
   um único domínio.
3. Cada página buscar `/me`: duplica estado, permite respostas antigas
   sobrescreverem logout e não centraliza CSRF.

### Reenvio de confirmação

1. **Reenvio por nova tentativa de login (escolhido).** O probe prova que
   `PUT account/email` não funciona na sessão pendente e que o endpoint
   nativo de reenvio é `409` em modo link. A UI pede a senha e chama
   `POST auth/login`; `401` pending é a resposta esperada. O backend limita
   `confirm_email` a 1/60 s e pode suprimir o envio; a mensagem não promete
   entrega imediata.
2. `PUT account/email` na sessão pendente: retorna `401`, não envia e-mail.
3. Endpoint próprio de reenvio: proibido; criaria superfície e contornaria o
   rate limit/anti-enumeração do allauth.

## Arquitetura proposta

```
<BrowserRouter>
  <CartProvider products productsLoaded>       // estável em todas as rotas
    <AuthProvider>                             // me, csrf, login/logout
      <SvgDefs />                              // filtros do logo/backdrop
      <Nav />                                  // Entrar | Minha conta
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/account/login" ... />
        <Route path="/account/signup" ... />
        <Route path="/account/verify-email" ... />
        <Route path="/account/verify-email/:key" ... />
        <Route path="/account/password/reset" ... />
        <Route path="/account/password/reset/key/:key" ... />
        <Route path="/account" ... />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <CartDialog status={status} onRetry={retry} />
    </AuthProvider>
  </CartProvider>
</BrowserRouter>
```

- `HomePage` contém `Loader`, `Backdrop`, `KnifeScene`, `Socials`, `Chapters`
  e `Catalog`. Rotas de conta não montam a cena 3D nem esperam o loader.
- `useProducts` continua no topo do app: o carrinho persistente precisa dos
  metadados dos produtos para exibir nome/preço e não pode mudar o formato do
  `localStorage`. A cena e o catálogo não são montados fora da home. O fetch
  de produtos é a única chamada global; é barato e mantém o carrinho
  funcional em `/account/*`. Alternativa rejeitada: carrinho quebrado fora da
  home ou mudança de storage.
- `CartProvider` fica acima das rotas; quantidades não são podadas enquanto
  `productsLoaded=false` nem quando um carregamento bem-sucedido vem vazio
  (catálogo temporariamente vazio). Adicionar/alterar/remover continua igual.
- `Nav` ganha `Entrar` (anônimo) ou `Minha conta` (autenticado), mantendo
  categorias, busca e carrinho. Categorias usam `Link to="/#facas"` etc.;
  um `HashScroller` na home rola após o catálogo carregar. Busca a partir de
  rota de conta navega para `/` e aplica a busca existente.
- Após login, o destino é `/account`; após logout, `/` (catálogo), sem
  `next/returnTo` nesta fase. Isso elimina a superfície de open redirect e
  mantém o catálogo público imediatamente após sair.
- Rotas de conta usam um layout escuro simples, com a tipografia/cores
  existentes; sem cena 3D, sem analytics e sem promessa de entrega.

## HTTP, CSRF e estado

Novo `web/src/api/accounts.js`:

- URLs relativas `/api/...`, `credentials: 'same-origin'`, `Accept:
  application/json`, `Content-Type: application/json` somente com corpo.
- `AbortController` com timeout de 10 s; limpeza no unmount; sem retry
  automático em rede/timeout/CSRF/5xx.
- Leitura de resposta só como JSON quando o `Content-Type` é JSON; 403 HTML
  do Django nunca é interpretado como JSON.
- Resultado classificado: `ok`, `pending`, `unauthenticated`, `invalid`,
  `csrf`, `rate_limited`, `disabled`, `conflict`, `timeout`, `network`,
  `server`, `http`. Erros de campo vêm de `errors[].param`/`code`.
- `GET /api/accounts/csrf/` entrega o token; ele fica **apenas em memória**.
  Aquisição serializada (uma promise em voo), renovação após login/logout e
  após 403 de CSRF. Um 403 não repete a mutação; a pessoa decide tentar de
  novo.
- Nada de senha, chave ou session token em `localStorage`/`sessionStorage`
  ou na URL de retorno. O storage do carrinho permanece permitido.

`AuthProvider`:

- Bootstrap: `GET /api/accounts/me/`. `200` autenticado; `401` anônimo;
  `403 email_verification_required` anônimo/pendente; `503`/rede/timeout
  indisponível. O catálogo continua navegável em `unavailable`.
- `login`: `200` → renovar CSRF e buscar `me`; `401` com fluxo
  `verify_email` pendente → pending; outros `401`/`400` → erro genérico.
- `signup`: `401` pending → pending; `400` → erros de campo; `429` → limite.
- `logout`: `DELETE`; `401` com `meta.is_authenticated=false` → anônimo e
  renovar CSRF. `403`/rede/timeout/5xx → resultado ambíguo: **não** afirmar
  logout; revalidar `me` e mostrar recuperação explícita.
- `refresh`: revalidação manual e ao voltar à aba quando autenticado, sem
  polling. Um contador de época impede que uma resposta antiga sobrescreva
  um logout/sessão mais nova.
- `pendingEmail` fica em memória para a tela de confirmação; não é segredo e
  não é persistido.

## Telas e estados

| Rota | Conteúdo/estados |
|---|---|
| `/account/login` | e-mail, senha, mostrar/ocultar, Entrar, Criar conta, Esqueci minha senha. `400` genérico; `401` pending leva à confirmação; `429`, `503`, `403`, rede/timeout com mensagens próprias. |
| `/account/signup` | e-mail, senha, confirmação local; envia só `{email,password}`. `401` pending é cadastro aceito, não erro nem login. Erros de validação por campo. |
| `/account/verify-email` | orientação, e-mail pendente quando conhecido, validade de 3 dias, spam. Reenvio por senha + `login`; mensagem de cooldown sem prometer envio. Sem `PUT account/email`. |
| `/account/verify-email/:key` | valida no `GET` com `X-Email-Verification-Key`; só confirma no `POST` explícito. Chave só em memória; URL limpa com `replaceState`. Sucesso = 401 anônimo; depois oferece Entrar. |
| `/account/password/reset` | e-mail e resposta genérica para conhecido/desconhecido/inativo; `429`/`503`/rede. |
| `/account/password/reset/key/:key` | valida no `GET`; nova senha + confirmação local; `POST {key,password}`. Sucesso = 401 anônimo; limpa chave/senha; oferece login. Chave inválida/expirada → 400. |
| `/account` | shell mínimo: `display_name`/e-mail, capability administrativa apenas como texto, Sair. Anônimo vê CTA de login; indisponível vê aviso e tentar de novo. |

Chaves: `decodeURIComponent` defensivo (React Router já pode decodificar),
`history.replaceState` para `/account/verify-email` ou
`/account/password/reset` sem recarregar, chave apenas em `useRef`/estado
local. Refresh após a limpeza perde a chave e orienta reabrir o e-mail; não
persistimos o segredo. `<meta name="referrer" content="no-referrer">` no
documento; revisão de header definitivo fica para a publicação.

## Acessibilidade e UX

- `label` associado, `autocomplete` correto (`email`, `current-password`,
  `new-password`), erro por campo + resumo `aria-live`, foco no erro/sucesso.
- Botão de mostrar senha acessível (`aria-pressed`, rótulo que muda), sem
  bloquear colar ou gerenciadores de senha.
- Botões com estado de processamento e bloqueio de duplo envio; Enter envia.
- Senhas limpas ao concluir/desmontar; nunca ecoadas em mensagens.
- Layout mobile sem overflow, alvos de 44 px, contraste e tipografia
  existentes. Sem botão Google falso/desabilitado.

## Tratamento de erros e recuperação

- `503 authentication_api_disabled`: aviso de que a autenticação está
  indisponível, sem converter em senha errada; catálogo continua navegável.
- `429`: mensagem de limite com orientação de aguardar; não mascara como
  credencial inválida.
- `403` HTML/CSRF: mensagem de sessão de segurança expirada; renovar token
  para a próxima tentativa, sem repetir a mutação.
- Rede/timeout em mutação: mensagem ambígua ("não sabemos se concluiu"),
  revalidar `me`/estado e oferecer ação explícita; nunca repetir POST/DELETE
  automaticamente.
- `400 invalid_or_expired_key`: chave inválida/expirada/reutilizada, com
  opção de pedir novo e-mail.
- StrictMode: GET de bootstrap/validação pode repetir (idempotente); POSTs
  só em ação explícita, sem consumo duplo de chave.

## Testes

Ferramentas novas (devDependencies explícitas no `package.json`/lockfile):
`@testing-library/react`, `@testing-library/user-event`,
`@testing-library/jest-dom`, `jsdom`. Vitest passa a usar `environment:
jsdom` e um setup de limpeza; os testes atuais continuam válidos.

Cobertura nova:

1. **HTTP/CSRF:** 200, 401 normal, 401 pending, 403 HTML, 409, 429, 503,
   timeout, falha de rede, JSON inválido, renovação de CSRF, aquisição
   concorrente serializada, ausência de retry automático.
2. **Máquina de estados:** loading → anonymous/authenticated/unavailable;
   401 pending não vira autenticado; logout 401 nativo vira anônimo;
   resposta antiga não sobrescreve logout; revalidação ao voltar à aba.
3. **Componentes:** login pending, erro genérico, rate limit, 503, mostrar
   senha, duplo envio; signup com senhas diferentes e pending; reset
   genérico; chaves ausentes/inválidas/expiradas; shell sem link de admin.
4. **Regressão de carrinho:** adicionar produto/quantidades, navegar para
   login/cadastro/reset, autenticar e sair; itens e quantidades permanecem,
   inclusive em reload e fora da home.
5. **Navegação:** link de categoria (`/#facas`) e busca a partir de rota de
   conta; home preservada; loader/cena não cobrem formulários.
6. **Testes existentes:** produtos, busca, carrinho, carrossel e dados
   continuam passando.

Comandos obrigatórios em `web/`: `npm ci`, `npm test`, `npm run lint`,
`npm run build`. Backend só é tocado se necessário; se for, rodar a suíte
`accounts` (108) em banco isolado, `check` e `makemigrations --check`.

## Percurso real de navegador (isolado)

- Django isolado em 8010 com banco PostgreSQL exclusivo,
  `ACCOUNTS_API_ENABLED=True`, backend Resend apontado para um servidor local
  de captura (`ANYMAIL["RESEND_API_URL"]`), `DEBUG=False`,
  `ACCOUNTS_FRONTEND_BASE_URL` HTTPS para os checks de prontidão, cookies
  não-Secure somente no settings temporário de HTTP local e
  `CSRF_TRUSTED_ORIGINS` para o Vite. Nenhum Resend/DNS real.
- Vite dev com proxy `/api` apontando para 8010 (variável local, default
  8000 preservado).
- Percurso: signup → confirmação (chave lida do e-mail capturado) → login →
  `me` → reload → logout; reset → senha antiga recusada → nova senha aceita.
- Evidência de UI/requisições sem segredos em
  `.superpowers/sdd/2026-12-08-auth-ui/e2e/`. Resultado: exit 0, nenhum erro
  de página, `scrollWidth == innerWidth` em 390 px e teclado
  e-mail → senha → mostrar senha. O banco isolado foi removido e as portas
  8010/5173/8020 encerradas; `api`, `web` e `db` ativos não foram tocados.

### Resultado local

- `npm ci`, `npm test` (**20 arquivos, 108 testes, OK**), `npm run lint`
  (exit 0; 13 warnings, 3 novos registrados como minors) e `npm run build`
  (exit 0) em 2026-12-08.
- Backend não alterado; suíte `accounts` (108 testes) não foi necessária.
- `git diff --check` exit 0; banco ativo com 18 migrations e 0 usuários;
  `api`/`web`/`db` healthy na imagem antiga.
- Revisão final independente: 0 Critical, 2 Important corrigidos
  (carrinho com catálogo vazio; mensagens ambíguas em rede/timeout/5xx);
  11 minors registrados no ledger.

## Arquivos previstos

Novos:
- `web/src/api/accounts.js` (e testes)
- `web/src/auth/AuthContext.jsx`, `web/src/auth/useAuth.js` (se separado)
- `web/src/pages/AccountLogin.jsx`, `AccountSignup.jsx`,
  `VerifyEmail.jsx`, `VerifyEmailKey.jsx`, `PasswordReset.jsx`,
  `PasswordResetKey.jsx`, `AccountHome.jsx`
- `web/src/components/AccountLayout.jsx`, `FormField.jsx`,
  `PasswordField.jsx`, `AuthAlert.jsx` (nomes finais podem variar)
- `web/src/pages/HomePage.jsx` (extraído do App atual)
- `web/src/test/setup.js`
- `docs/superpowers/specs/2026-12-08-auth-ui-design.md` (este)

Modificados:
- `web/src/App.jsx`, `web/src/main.jsx`, `web/src/components/Nav.jsx`,
  `web/src/styles.css`, `web/vite.config.js`, `web/package.json`,
  `web/package-lock.json`, `web/index.html`, `web/README.md`

## Riscos e limites

- As telas existem, mas a autenticação pública continua desligada; em
  runtime sem `ACCOUNTS_API_ENABLED=True` a UI mostra 503.
- Sem envio real, DNS/Resend, bounce/complaint, fila ou observabilidade.
- Sem cache compartilhado de rate limit; sem multiworker.
- Chave de confirmação/reset é bearer: fica só em memória e é removida da
  URL; refresh após a remoção exige reabrir o e-mail por desenho.
- `Referrer-Policy` definitivo, redação de access logs/CDN/APM e HTTPS são
  itens da publicação, não desta fase.
- O `web` ativo não será reconstruído/reiniciado; nenhum deploy.
- Commit/push em `develop` ao final estão autorizados; deploy, migração
  ativa e restart não estão.

## Critérios de aceite

- Rotas e estados acima implementados, sem cena 3D/loader cobrindo
  formulários e sem fetch de catálogo bloquear a conta.
- CSRF em todas as mutações, token só em memória, renovação após
  login/logout, sem retry automático de mutação.
- 401 pending/sucesso nativo interpretados por envelope, nunca por status
  isolado.
- Carrinho preservado em navegação/autenticação/logout, sem mudança de
  storage.
- `npm ci`, `npm test`, `npm run lint`, `npm run build` verdes; suíte backend
  intocada ou verde se tocada.
- Percurso de browser isolado executado ou bloqueio registrado com
  evidência; nenhum segredo em fixtures/logs/URLs.
- Relatório final com arquivos, dependências, comandos/exit codes,
  evidências, limitações, HEAD/git status e checklist de publicação.
