# Fase 5 — login Google e vinculação explícita

Data: 2026-12-09
Status: implementada localmente e validada em isolamento; sem ativação
pública, deploy ou credenciais reais. Suítes: 154 backend, 140 frontend;
percurso de navegador com provedor Google simulado aprovado.

## Intenção

Permitir login/cadastro com Google e vinculação explícita de uma identidade
Google a uma conta local existente, reutilizando a tela React da Fase 4.
Clientes e administradores usam a mesma tela; nenhuma permissão vem do Google.

## Não objetivos

- Desvincular, trocar identidade Google ou gerenciar múltiplos provedores.
- Fundir contas, criar administrador, painel administrativo ou checkout.
- Popup/GIS One Tap, fluxo de token no React, JWT local, OAuth próprio.
- Guardar access/refresh token, pedir Drive/Gmail, offline access ou refresh.
- Ativar `ACCOUNTS_API_ENABLED`/`GOOGLE_OAUTH_ENABLED` no ambiente ativo.

## Abordagens consideradas

1. **Redirecionamento completo com os endpoints headless nativos (escolhida).**
   `POST /api/auth/browser/v1/auth/provider/redirect` recebe formulário
   same-origin (`provider`, `process`, `callback_url`, CSRF), responde 302 ao
   Google e o callback nativo valida `state`/PKCE e troca o `code`. Sessão
   Django HttpOnly. Menor superfície; a política de identidade fica no
   `SocialAccountAdapter`.
2. Fluxo de token/GIS no React: proibido pelo escopo, amplia a superfície e
   move validação de identidade para o navegador.
3. Endpoint próprio de início/callback: duplicaria a máquina OAuth e o
   statekit da biblioteca; rejeitado.

## Configuração e gates

- `INSTALLED_APPS` ganha `allauth.socialaccount` e
  `allauth.socialaccount.providers.google`.
- `GOOGLE_OAUTH_ENABLED` (default `False`) é independente de
  `ACCOUNTS_API_ENABLED`. O fluxo só opera quando ambos são verdadeiros e a
  configuração é válida.
- Credenciais exclusivamente server-side:
  `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` e
  `GOOGLE_OAUTH_CALLBACK_URL` (URL absoluta exata do callback backend,
  path `/api/auth/google/callback/`). Sem `VITE_*` para segredo.
- Uma única fonte de app: `SOCIALACCOUNT_PROVIDERS["google"]["APP"]` derivado
  do ambiente. Não usar `SocialApp` de banco em paralelo.
- `SOCIALACCOUNT_STORE_TOKENS=False`, escopos `profile email`,
  `access_type=online`, PKCE habilitado, `SOCIALACCOUNT_LOGIN_ON_GET=False`.
- `SOCIALACCOUNT_EMAIL_AUTHENTICATION=False` e
  `SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT=False` explícitos, sem
  override por provider/app. `VERIFIED_EMAIL=False`: a verificação vem apenas
  da claim `email_verified` do Google.
- `ACCOUNT_REAUTHENTICATION_TIMEOUT` mantém o default de 300 s; a vinculação
  usa o endpoint nativo `POST /api/auth/browser/v1/auth/reauthenticate`
  (`method=password`) e o registro de autenticação do allauth.
- Checks `accounts.E006..E009`: com `GOOGLE_OAUTH_ENABLED=True`, exigem
  client id/secret, callback HTTPS (HTTP só em `DEBUG` local) e path exato.
  Configuração inválida mantém o fluxo fechado.

## Rotas reais

Backend:

| Método | Caminho | Uso |
|---|---|---|
| GET | `/api/accounts/config/` | Configuração pública segura; expõe só `google_oauth_enabled` booleano. |
| GET | `/api/accounts/google/` | Estado autorizado do vínculo do usuário autenticado. |
| POST | `/api/auth/browser/v1/auth/provider/redirect` | Form same-origin; inicia `process=login` ou `connect`; responde 302 ao Google. |
| GET | `/api/auth/google/callback/` | Callback Google -> backend; valida state/PKCE e troca o code. |
| POST | `/api/auth/browser/v1/auth/reauthenticate` | Reautenticação por senha antes de vincular. |

Frontend:

- `/account/google/return/login` e `/account/google/return/connect` são os
  únicos `callback_url` aceitos (relativos ou absolutos na origem
  `ACCOUNTS_FRONTEND_BASE_URL`). Não há `next`/`returnTo` arbitrário.
- Erros do allauth chegam em `/account/google/return/login` com
  `error`/`error_process`; a UI mapeia apenas códigos conhecidos para
  mensagens estáticas. Código na URL nunca prova autenticação/vínculo.

Gate middleware:

- `ACCOUNTS_API_ENABLED=False`: mantém 503 em `/api/auth*` e `/api/accounts*`.
- Google desabilitado/inválido: bloqueia `provider/redirect`,
  `provider/token`, `provider/signup`, callback e gestão de providers.
- `provider/token`, `provider/signup` e `account/providers` ficam bloqueados
  mesmo com Google habilitado: o produto só usa redirecionamento e não oferece
  desvinculação/gestão nativa.
- Sessões pendentes e callbacks após desligamento são bloqueados antes de
  qualquer criação/mutação; fluxos de e-mail/senha não são afetados.

## Política de identidade

Adapter `accounts.social.UserSocialAccountAdapter`
(`SOCIALACCOUNT_ADAPTER`), aplicado apenas ao provider `google`, depois do
`lookup` da biblioteca e antes de qualquer autenticação/criação:

1. Exige ao menos um e-mail verificado pela claim do provedor. Ausente/não
   verificado: redireciona com erro seguro, sem usuário parcial.
2. Identidade já vinculada (`provider+uid`): autentica somente o usuário
   vinculado e ativo. Não reativa, não cria substituto, não promove.
3. Identidade nova em `process=login`: se o e-mail colide
   case-insensitive com `User.email` ou `EmailAddress.email` local, recusa;
   não autentica, não marca verificado, não vincula. Orienta login local.
4. `process=connect`: exige usuário local autenticado, ativo, e-mail primário
   verificado e reautenticação recente. Identidade já ligada a outro usuário,
   UID já ligado a outro usuário, ou e-mail em conflito com terceira conta:
   recusa sem transferir vínculo/mesclar. Mesmo usuário pode reconectar a
   mesma identidade (idempotente).
5. `SocialAccountAdapter.save_user` roda em transação para que usuário,
   `SocialAccount` e `EmailAddress` não fiquem parciais em concorrência.
6. Nenhum e-mail primário, flag, grupo ou permissão é sincronizado a partir de
   claims. Usuário Google novo nasce sem senha utilizável; `User.email` e
   `EmailAddress` vêm da identidade verificada.

## Callback e validação OIDC (allauth 65.23.1)

- O provider Google usa authorization code + PKCE S256; o `state` é gerado e
  armazenado no servidor (sessão, TTL 600 s, single-use) e vinculado ao
  navegador. Callback legítimo é GET; início é POST com CSRF.
- O `redirect_uri` enviado ao Google é fixo em `GOOGLE_OAUTH_CALLBACK_URL`,
  não derivado de `Host`/`X-Forwarded-*`. O callback backend autentica o
  Google por TLS e troca o code no endpoint de token.
- A implementação força a verificação de assinatura RS256 mesmo na troca
  direta por TLS, além de `iss`, `aud` e `exp` via PyJWT; o algoritmo é
  restrito a RS256 antes do decode. Quando não há `id_token`, a biblioteca
  usa o userinfo obtido por TLS. Não escrevemos verificador JWT.
- O provider não envia `nonce` nesta versão; a proteção CSRF do fluxo é o
  `state` single-use vinculado à sessão. Não implementamos nonce próprio.
- `code`, `state`, tokens e claims nunca são repassados ao React.

## Resultado no frontend

- Config pública decide se o botão aparece; falha/ausência mantém senha.
- Botão é um `<form method="post">` same-origin com CSRF em
  `csrfmiddlewaretoken`; nunca `fetch` esperando navegação.
- Retorno: estado `loading`, renovação de `me` e, no connect, leitura de
  `/api/accounts/google/`; só então afirmar sessão/vínculo. Erros: enumeração
  segura em português, com recuperação (login local, reautenticação, retry).
- Minha conta: `Google vinculado` quando o endpoint confirma; senão oferece
  `Vincular Google` após reautenticação por senha, sem botão de desvincular.
- Carrinho continua no `localStorage` atual, intocado durante o redirect.

### Ajuste de UX posterior

- O convite para vincular o Google é feito **uma vez por conta**, não por
  sessão: `User.google_link_prompt_seen` (migration `accounts.0002`).
- O convite e a opção de vinculação só aparecem quando o e-mail primário da
  conta local termina em `@gmail.com`; o backend também recusa novo
  `process=connect` de conta local não-Gmail.
- Depois de “Agora não”, o formulário de reautenticação não aparece mais
  automaticamente; fica apenas uma opção discreta `Vincular Google` para
  quem quiser fazer isso depois.

## Notas de implementação

- O callback usa um adapter próprio com `get_callback_url` fixo e verificação
  de assinatura RS256 sempre ativa; o `alg` é restrito a RS256 antes do
  `jwt.decode` da biblioteca. Não há nonce porque o provider 65.23.1 não o
  envia; o `state` single-use cobre CSRF.
- A vinculação usa `did_recently_reauthenticate` do allauth e o endpoint
  nativo `auth/reauthenticate`. `SOCIALACCOUNT_REAUTHENTICATION_REQUIRED`
  permanece no default `False` para não cair no redirecionamento headed
  inexistente em `HEADLESS_ONLY`; a checagem é feita no adapter antes de
  `do_connect`.
- `provider/token`, `provider/signup` e `account/providers` são bloqueados
  no middleware; o estado do vínculo é lido por `/api/accounts/google/`.
- O `<meta name="referrer">` global passou de `no-referrer` para
  `strict-origin-when-cross-origin`: o Chromium envia `Origin: null` em POST
  de formulário same-origin sob `no-referrer`, o que faria o CSRF do Django
  recusar o início do OAuth. O novo valor não envia caminho/consulta para
  origens externas, preservando as chaves de confirmação/reset fora de
  terceiros; o caminho já é visível no próprio servidor.

## Estratégia de testes

- Backend real com `Client(enforce_csrf_checks=True)` e PostgreSQL isolado;
  mock apenas HTTP do Google (token, certificados, userinfo). JWT assinado
  com chave de teste e verificação real da biblioteca.
- Cobrir criação nova, login recorrente, e-mail alterado, ausente/não
  verificado, colisão verificada/pendente/case-insensitive, connect
  autorizado/negado, reauth, state/code/claims inválidos, replay, gates,
  CSRF, callback_url fora da allowlist, flags/senha preservados e
  concorrência/duplicidade.
- Frontend: botão condicionado, form POST, retorno loading/erro/sucesso real,
  colisão/reautenticação, rede e carrinho.
- Ensaio de migrations adaptado para `socialaccount`; browser isolado com
  provedor simulado, deixando claro que não é consentimento Google real.

## Arquivos previstos

Novos: `api/accounts/google.py`, `api/accounts/social.py`,
`api/accounts/tests/google_utils.py`, `test_google_gates.py`,
`test_google_identity.py`, `test_google_callback.py`,
`test_google_endpoints.py`, ajustes no ensaio;
`web/src/components/GoogleButton.jsx`, `GoogleLink.jsx`,
`web/src/pages/GoogleReturn.jsx`, `web/src/auth/googleMessages.js` e testes;
esta spec e o plano.
Modificados: settings/urls/checks/views/urls/adapters, `deploy/.env.example`,
`web/src/api/accounts.js`, `auth/AuthContext.jsx`, `auth/googleMessages.js`,
`AccountLogin.jsx`, `AccountSignup.jsx`, `AccountHome.jsx`, `App.jsx`,
`styles.css`, `index.html` e testes existentes.
