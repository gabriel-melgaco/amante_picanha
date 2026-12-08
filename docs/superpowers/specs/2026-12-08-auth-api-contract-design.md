# Fase 2/3 — contrato HTTP de autenticação, confirmação e recuperação

Data: 2026-12-08
Status: Fases 2 e 3 **implementadas localmente e testadas em isolamento**.
Não publicadas, não commitadas nesta entrega e não aplicadas no banco ativo.
`ACCOUNTS_API_ENABLED` permanece `false`; nenhum e-mail real foi enviado.

## Versões fixadas

- Django 5.2.20 (`Django>=5.2,<6`).
- django-allauth **65.23.1**, extra `headless` (`pyjwt` incluído).
- django-anymail **15.3** (backend Resend; `requests` como dependência).
- PostgreSQL 17.11 no ensaio; Python 3.12.
- O pacote foi inspecionado na versão instalada; endpoints e status abaixo
  vêm do código/OpenAPI dessa versão, não de suposição.

`api/requirements.txt` fixa `django-allauth[headless]==65.23.1` e
`django-anymail==15.3`. Não há JWT, token de app, CORS, `csrf_exempt` ou
backend de autenticação paralelo.

## Arquitetura

- `allauth.headless` é o único motor de cadastro/login/verificação, com o
  cliente **browser**: sessão Django em cookie HttpOnly + CSRF.
- `HEADLESS_ONLY=True`; `HEADLESS_CLIENTS=("browser",)`. Rotas `/api/auth/app/`
  não são montadas (404), então não existe caminho alternativo por token.
- `django.contrib.sites` com `SITE_ID=1`.
- `ACCOUNT_LOGIN_METHODS={"email"}`, sem username.
- `ACCOUNT_SIGNUP_FIELDS=["email*", "password1*"]`.
- `ACCOUNT_USER_MODEL_USERNAME_FIELD=None`, `ACCOUNT_UNIQUE_EMAIL=True`.
- `ACCOUNT_EMAIL_VERIFICATION="mandatory"`.
- `ACCOUNT_PREVENT_ENUMERATION=True`.
- `ACCOUNT_ADAPTER=accounts.adapters.UserAccountAdapter` normaliza o e-mail.
- `ACCOUNT_SIGNUP_FORM_CLASS=accounts.forms.ForbiddenFieldsSignupForm` rejeita
  campos privilegiados/identidade no payload.
- `HEADLESS_FRONTEND_URLS` aponta para caminhos futuros fixos, derivados de
  `ACCOUNTS_FRONTEND_BASE_URL` (default local `http://localhost:5173`), nunca
  para um host enviado pelo cliente.

## Mapa de endpoints nativos

Prefixo real: `/api/auth/` → `/api/auth/browser/v1/...`.

| Método | Caminho | Contrato observado |
|---|---|---|
| GET | `/api/auth/browser/v1/config` | 200 com configuração pública da conta; sem autenticação. |
| POST | `/api/auth/browser/v1/auth/signup` | JSON `{"email","password"}`. 401 quando a confirmação é obrigatória; 400 validação; 401/409 de fluxo; 429 rate limit; 403 CSRF. |
| POST | `/api/auth/browser/v1/auth/login` | JSON `{"email","password"}`. 200 verificado; 400 credenciais inválidas; 401 não verificado/inativo; 409 já autenticado; 429/400 rate limit; 403 CSRF. |
| GET | `/api/auth/browser/v1/auth/session` | 200 autenticado; 401 anônimo/pendente; 410 sessão expirada. |
| DELETE | `/api/auth/browser/v1/auth/session` | Logout; exige CSRF; 401 após remover a sessão; 403 sem CSRF. |
| GET | `/api/auth/browser/v1/auth/email/verify` | Header `X-Email-Verification-Key`; 200 com dados da `EmailAddress`/usuário; **não** altera estado. |
| POST | `/api/auth/browser/v1/auth/email/verify` | JSON `{"key"}`; confirma o e-mail; retorna **401 nativo** (continua anônimo), não 200; 400 chave inválida/expirada/reapresentada; 403 CSRF. |
| POST | `/api/auth/browser/v1/auth/email/verify/resend` | 409 em modo link; só existe para verificação por código. |
| GET/POST/PUT/PATCH/DELETE | `/api/auth/browser/v1/account/email` | PUT de reenvio foi exercitado; gestão completa de e-mails não homologada. |
| POST | `/api/auth/browser/v1/auth/password/request` | 200 genérico (conhecido/desconhecido/inativo); 429 no limite; envia recuperação ou “conta desconhecida”. |
| GET | `/api/auth/browser/v1/auth/password/reset` | Header `X-Password-Reset-Key`; 200 com dados do usuário; não altera senha. |
| POST | `/api/auth/browser/v1/auth/password/reset` | JSON `{"key","password"}`; redefine; retorna **401 nativo** (sem login); 400 chave/senha inválida; 403 CSRF. |
| vários | `reauthenticate`, `account/password/change`, `code/...`, MFA/social | Montados pela biblioteca quando aplicável; não homologados. |

Os endpoints nativos preservam o envelope e as mensagens localizadas do
allauth. Não convertemos pending em 200 autenticado nem alteramos os status
nativos.

### Signup pendente (estado real)

Payload: `{"email":"pending@example.com","password":"StrongPass-123"}`.

O retorno com `ACCOUNT_EMAIL_VERIFICATION="mandatory"` é **401**, não 200:

```json
{
  "status": 401,
  "data": {
    "flows": [
      {"id": "login"},
      {"id": "signup"},
      {"id": "verify_email", "is_pending": true}
    ]
  },
  "meta": {"is_authenticated": false}
}
```

O usuário é criado comum (`is_staff=False`, `is_superuser=False`), com
`is_active=True`; `EmailAddress.verified=False` e `primary=True`. Na Fase 2 o
estado de confirmação é a `EmailAddress` da biblioteca, não `is_active`. O
`/api/accounts/me/` responde 401 nesse estado porque ainda não há sessão
autenticada; com `force_login` de teste, responde 403
`email_verification_required`.

### Login verificado

Retorno 200:

```json
{
  "status": 200,
  "data": {
    "user": {
      "id": 1,
      "email": "user@example.com",
      "display": "user@example.com",
      "has_usable_password": true
    },
    "methods": [{"method": "password", "at": 0, "email": "user@example.com"}]
  },
  "meta": {"is_authenticated": true}
}
```

O cliente browser **não** recebe `meta.session_token`: a sessão vai no cookie
`sessionid`, HttpOnly. O login gira a chave de sessão e também o token CSRF; o
token anterior deixa de ser aceito. O frontend deve obter um CSRF novo em
`GET /api/accounts/csrf/` depois do login antes de mutações seguintes.

### Logout

`DELETE /api/auth/browser/v1/auth/session` com CSRF. O status nativo após
limpar a sessão é **401** (`meta.is_authenticated=false`), não 200. Sem CSRF:
403. `GET` na sessão não desloga.

### Erros nativos relevantes

- Senha errada e conta inexistente produzem o **mesmo** 400, com
  `errors[0].code="email_password_mismatch"` e mensagem localizada.
- Login inativo (senha correta) retornou 401 nativo, sem sessão autenticada e
  sem dados de usuário.
- Login não verificado com senha correta retorna 401 com
  `verify_email.is_pending=true`.
- Signup duplicado (case-insensitive) retorna o mesmo formato 401 pending,
  não cria segunda conta e não revela a existência da conta.
- CSRF ausente/inválido/Origin não confiável: 403 (página nativa do Django,
  não JSON). Rotas próprias usam JSON.
- Rate limits nativos podem retornar 429, ou 400 com
  `too_many_login_attempts` no `login_failed`, conforme a biblioteca.

## Endpoints próprios

### `GET /api/accounts/csrf/`

- 200 `{"csrfToken":"..."}`.
- Define o cookie `csrftoken`; **não** define `sessionid`.
- `Cache-Control: private, no-store` e `Vary: Cookie`.
- O token JSON é o valor a enviar em `X-CSRFToken` (não armazenar sessão nem
  token em `localStorage`). Após login/logout, pedir novamente.

### `GET /api/accounts/me/`

- 200:
  ```json
  {
    "user": {"id": 1, "email": "user@example.com", "display_name": "Nome"},
    "capabilities": {"can_access_admin": false}
  }
  ```
- `display_name = get_full_name().strip() or email`.
- 401 `{"detail":"Autenticação necessária.","code":"authentication_required"}`.
- 403 `email_verification_required` para usuário ativo com e-mail primário não
  verificado.
- 403 `account_inactive` se um backend entregar usuário inativo; na prática, a
  sessão inativa é tratada como anônima pelo Django e recebe 401.
- Nunca devolve hash, senha, flags editáveis, grupos ou permissões internas.
- `Cache-Control: private, no-store`; `Vary: Cookie`.

### `GET /api/accounts/admin/access/`

- 200 `{"allowed": true}` somente para autenticado, ativo, e-mail primário
  verificado e `is_staff=True`.
- 401 anônimo; 403 `admin_access_denied` para cliente; 403
  `email_verification_required` para staff não verificado.
- Sem dados comerciais, sem parâmetro do navegador concedendo privilégio.
- `Cache-Control: private, no-store`; `Vary: Cookie`.
- Este gate não substitui permissões específicas de CRUD nas próximas fases.

## Gate de exposição

`ACCOUNTS_API_ENABLED` default **False** em `config.settings` e
`deploy/.env.example`. Desabilitado, o middleware
`accounts.middleware.AccountsAPIGateMiddleware` responde **503 JSON** para
qualquer método em `/api/auth...` e `/api/accounts...`:

```json
{
  "detail": "API de autenticação desativada.",
  "code": "authentication_api_disabled"
}
```

A resposta é `private/no-store`, não cria sessão, não cria CSRF e não executa
view/forma. As rotas próprias repetem a checagem defensivamente. O gate fecha
também config, login, signup, session, logout, verify, resend, password,
account email e o caminho `/api/auth/app/...`; não há rota alternativa
escapando.

Ativação pública exige o checklist operacional do Resend, o frontend das
páginas de confirmação/reset, a transição do banco ativo, HTTPS/proxy e cache
compartilhado. A Fase 3 está implementada localmente, mas o gate e a env do
servidor ativo continuam fechados.

## Segurança aplicada

- Sessão em cookie HttpOnly; `Secure` quando `DEBUG=False`; `SameSite=Lax`.
- CSRF para login/signup/logout e demais verbos mutáveis; o cliente de teste usa
  `enforce_csrf_checks=True`. Testados token ausente, inválido, válido,
  same-origin e Origin `https://evil.example` (403).
- CSRF cookie não-HttpOnly (`CSRF_COOKIE_HTTPONLY=False`); o token é entregue
  pelo endpoint próprio. Sessão não é exposta em JSON.
- Sem CORS permissivo; APIs e navegador serão same-origin. Sem `csrf_exempt`,
  sem desligar validação de proxy/HTTPS para testes.
- Senhas passam pelos validadores Django via `adapter.clean_password`; senha
  fraca testada no endpoint real.
- Signup rejeita `id`, `pk`, `user_id`, `username`, `is_staff`,
  `is_superuser`, `is_active`, `groups`, `user_permissions` e `verified` antes
  de salvar, via formulário de extensão do allauth. Usuário comum sem
  privilégios.
- E-mail normalizado no adapter e na Fase 1; unicidade case-insensitive no
  banco permanece.
- Estado de verificação é a `EmailAddress` primária da biblioteca; nenhum
  campo `verified` paralelo e nenhum novo usuário marcado como verificado.
- E-mail em testes usa `locmem` ou HTTP mockado; nenhum envio real. O backend
  Resend está configurável, mas `EMAIL_BACKEND` default é dummy e o gate está
  fechado. Falha simulada de transporte deixa o usuário pendente e não revela
  exceção, senha, e-mail ou chave quando `DEBUG=False`.

## Rate limits

Thresholds explícitos em `ACCOUNT_RATE_LIMITS`:

| Ação | Limite |
|---|---|
| `login` (decorator da view) | 30/min/IP |
| `login_failed` | 10/min/IP + 5/5min/chave (site + e-mail) |
| `signup` | 10/min/IP |
| `reset_password` | 10/min/IP + 3/min/chave (e-mail) |
| `confirm_email` (reenvio de link) | 1/60s/chave (e-mail) |

Demais ações usam os defaults do allauth 65.23.1. Resultados reais:

- `login_failed`: 6ª tentativa retorna 400 `too_many_login_attempts`.
- `signup`: 11ª tentativa retorna 429.
- `password/request`: 4ª tentativa retorna 429.
- `PUT account/email` (reenvio de link): 2ª tentativa retorna 403; o PUT
  informa `verification_sent=false`.

O cache efetivo é **LocMem por processo** (`CACHES` explícito). Isso não é um
limite global multiworker. Antes de ativar em produção, provisionar cache
compartilhado (Redis ou equivalente); não prometemos proteção global enquanto
isso não existir.

`ALLAUTH_TRUSTED_PROXY_COUNT=0`: `X-Forwarded-For` é ignorado por padrão. O
teste com headers XFF variados não contornou o limite. A fronteira
Cloudflare/nginx deve ser configurada explicitamente na fase de publicação;
não confiar cegamente em header do cliente.

## Fase 3 — confirmação e recuperação

### Configuração de e-mail

- `EMAIL_BACKEND` default `django.core.mail.backends.dummy.EmailBackend`;
  para envio real, `anymail.backends.resend.EmailBackend`.
- `RESEND_API_KEY`, `DEFAULT_FROM_EMAIL` e `RESEND_REPLY_TO` são server-side.
  Nenhum segredo vai ao Vite/React, fixtures, logs ou resposta HTTP.
- `ANYMAIL={"REQUESTS_TIMEOUT": 10}`; sem retry automático e sem fila. Um
  aceite `queued` do Resend não significa entrega na caixa postal.
- `ACCOUNTS_FRONTEND_BASE_URL` é a única origem dos links; `Host`, `Origin`,
  `next` e `X-Forwarded-*` do cliente não a substituem. Os templates não usam
  `django_site.domain`.
- O system check `accounts.E001..E005` bloqueia a ativação se o backend não
  for Resend, faltar a chave, o remetente for placeholder, a URL não for
  HTTPS com `DEBUG=False` ou `DEBUG=True`. Com o gate fechado, o check não
  bloqueia o desenvolvimento.

### Confirmação

- `ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS=3`,
  `ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=False`.
- Cadastro retorna 401 pending e envia assunto
  `[Amante Picanha] Confirme seu e-mail`, texto + HTML, link
  `.../account/verify-email/{key}`, validade de 3 dias e instrução para
  ignorar.
- A chave no link é percent-encoded pela biblioteca; a futura página React
  deve decodificar o segmento antes do `POST`.
- `GET` no endpoint nativo com `X-Email-Verification-Key` só valida; o
  `POST` mutável com CSRF confirma. O `POST` de sucesso retorna 401 nativo
  (`meta.is_authenticated=false`), não 200.
- Confirmar não autentica, nem no mesmo navegador. O login posterior é
  obrigatório. A confirmação funciona em outro navegador, sem sessão
  pendente.
- Chave inválida, expirada ou reapresentada: 400
  `invalid_or_expired_key`, sem segundo efeito. A chave confirma somente a
  `EmailAddress` de origem.
- Reenvio por link: nova tentativa de login com senha correta dispara o
  e-mail, mas `confirm_email` limita a 1/60 s por e-mail e pode ignorar o
  envio silenciosamente. `POST /auth/email/verify/resend` retorna 409 em
  modo link; `PUT /account/email` só serve para usuário autenticado.
- Cadastro duplicado mantém a resposta pending e envia “Sua conta já existe”
  (link de recuperação, sem token). O mesmo limite de 60 s pode suprimir o
  e-mail imediato.

### Recuperação de senha

- `PASSWORD_RESET_TIMEOUT=3600` (1 hora),
  `ACCOUNT_LOGIN_ON_PASSWORD_RESET=False`.
- `POST /auth/password/request` retorna 200 genérico para e-mail conhecido,
  desconhecido ou inativo. Conhecido recebe link
  `.../account/password/reset/key/{key}`; os demais recebem “conta
  desconhecida” com link de cadastro, sem chave de reset.
- `GET` no reset com `X-Password-Reset-Key` só valida e devolve dados do
  usuário; não altera senha. O `POST` com `{"key","password"}` aplica os
  validadores Django e retorna 401 nativo, sem login automático.
- Chave inválida/expirada, senha fraca e reutilização retornam 400. A senha
  antiga deixa de funcionar; a nova funciona; a chave é inválida após a
  alteração.
- Sessões anteriores são invalidadas pelo hash de autenticação do Django.
  A sessão que fez o reset continua anônima. `is_active`, `is_staff`,
  `is_superuser`, e-mail e `EmailAddress.verified` não são alterados.
- Conta inativa: pedido retorna 200 genérico e “conta desconhecida”; uma
  chave emitida antes da desativação ainda troca a senha, mas a conta
  permanece inativa e o login continua 401. Conta não verificada que reseta
  a senha continua não verificada e o login continua pending.
- Chave válida expõe ao portador os dados básicos do usuário no `GET`;
  isso é inerente ao link de reset e deve ser tratado como segredo.

### Templates

Sobrescritos em `api/accounts/templates/account/email/`:

| Template | Uso |
|---|---|
| `email_confirmation_signup_*` | confirmação do cadastro |
| `email_confirmation_*` | confirmação reenviada por login |
| `password_reset_key_*` | recuperação de senha |
| `account_already_exists_*` | cadastro duplicado / anti-enumeração |
| `unknown_account_*` | e-mail sem conta |

Todos têm texto e HTML equivalentes, identidade “Amante Picanha”, validade
explícita e instrução para ignorar. Valores interpolados são escapados;
nenhum template contém senha, flags administrativas, dados comerciais ou
token fora do link. `ACCOUNT_EMAIL_NOTIFICATIONS=False`: não há e-mail
extra de “senha alterada” nesta fase.

### Transporte e limites

- django-anymail 15.3; sucesso `queued`, sem retry em 401/403/429/5xx,
  timeout ou falha de conexão; uma tentativa por ação.
- Sem idempotência automática nesta fase. Se retry for adicionado, usar
  `Idempotency-Key` do Resend (janela de 24 h), com chave estável e sem PII.
- Falha de envio no signup retorna 500 sanitizado, deixa o usuário comum
  pendente e não verifica o e-mail. O reenvio é uma nova ação explícita,
  limitada pelo allauth.
- Envio síncrono no processo web: sem fila durável, sem garantia de entrega
  e sem observabilidade de bounce/complaint. Esses itens ficam fora desta
  fase.
## Migrations e ativação operacional

O allauth adiciona `account.0001..0009` e `sites.0001..0002`. Elas foram
aplicadas somente em bancos isolados. O banco ativo continua com as 18
migrations históricas, sem tabelas `accounts_*`, `account_emailaddress` ou
`django_site`; nenhuma migration foi aplicada nele.

A Fase 3 não adiciona migrations. O runbook da Fase 1/2 foi atualizado: o
migrate final aplica `account`/`sites` **depois** da adoção de
`accounts.0001`; a segunda execução é no-op. `entrypoint.sh` continua
auto-migrando: não iniciar/reconstruir a API antes da transição. A API fica
fechada pelo gate mesmo após a transição; a ativação pública depende do
frontend, do checklist Resend e da revisão de proxy/cache.

## Testes executados

- `manage.py test accounts --keepdb --noinput -v 2`:
  **108 testes, OK**, exit 0, banco de teste PostgreSQL isolado (63 da Fase 2
  + 45 da Fase 3).
- `manage.py check`: exit 0, sem issues.
- `manage.py makemigrations --check --dry-run`: `No changes detected`, exit 0.
- `manage.py migrate --plan` no banco de teste migrado: nenhuma operação
  planejada, exit 0.
- Ensaio de migrations (`rehearse_migrations.py`) adaptado para allauth/sites:
  instalação nova, transição legado, recusa segura e idempotência —
  `ALL SCENARIOS PASSED`, exit 0.
- `git diff --check`: exit 0.

A primeira execução da suíte nova da Fase 2 (62 testes, antes do teste de
rotação de CSRF) teve 3 falhas de asserção de contrato: token CSRF usado em
um `Client` diferente, status real de login inativo (401 nativo, não 400) e
comparação de cookie seguro contra o `DEBUG` forçado pelo runner. As
asserções foram corrigidas para refletir o contrato pinado; a suíte final da
Fase 2 passou 63/63.

Na Fase 3, os testes de fluxo nativo que já passavam por comportamento da
biblioteca foram registrados como caracterização, não como RED artificial. O
RED real foi capturado para os validadores/check de e-mail, templates e
transporte Anymail (dependência ausente antes da instalação).

## Não homologado nesta fase

- Tela/login visual React e as páginas de confirmação/reset; nenhum frontend
  alterado. O contrato e os e-mails existem, a UI não.
- Envio real pelo Resend, domínio/remetente verificado, DNS, teste autorizado
  de recebimento, bounce/complaint, supressão e fila durável.
- Google/OAuth/social.
- `create_admin`, painel administrativo, CRUD administrativo.
- App/JWT/tokens móveis; endpoints `/api/auth/app/` não são montados.
- Gestão completa de e-mail, troca de senha, MFA, login por código.
- Rate limit global multiworker; cache compartilhado.
- Ativação pública, deploy e migração do banco ativo.

## Notas para o React (fase futura)

1. Chamar `GET /api/accounts/csrf/` com cookies same-origin; guardar o
   `csrfToken` apenas em memória.
2. Enviar `X-CSRFToken` em signup/login/logout e verbos mutáveis; usar
   `credentials: "same-origin"`.
3. Signup: 401 com `verify_email.is_pending=true` significa “verifique o
   e-mail”, não sessão autenticada.
4. Login: 200 significa sessão criada; 400 é erro genérico; 401 com
   `verify_email.is_pending=true` é confirmação pendente; 403 CSRF; 429 rate
   limit.
5. Após login/logout, renovar o CSRF pelo endpoint próprio; o token anterior
   deixa de valer.
6. `GET /api/accounts/me/` para usuário/capabilities; 401 não autenticado,
   403 confirmação pendente/inativo.
7. `DELETE /api/auth/browser/v1/auth/session` com CSRF; 401 nativo após logout
   é o estado deslogado esperado.
8. O gate 503 é temporário até a ativação; não tratar como erro de
   credenciais.
9. Confirmação: a página `/account/verify-email/{key}` decodifica o segmento,
   faz `GET` com `X-Email-Verification-Key` para validar e só então `POST`
   com CSRF para confirmar. O `POST` de sucesso é 401 anônimo; não criar
   sessão nem trocar o cookie. Depois, pedir login.
10. Reset: a página `/account/password/reset/key/{key}` decodifica a chave,
    faz `GET` com `X-Password-Reset-Key`, coleta a nova senha e faz `POST`
    com CSRF. O sucesso é 401 anônimo; login posterior é obrigatório.
11. Não carregar analytics no caminho sensível; remover a chave da URL após
    o processamento e usar `Referrer-Policy` restritiva. O token completo
    nunca deve ir para logs, diagnóstico, access logs de proxy/CDN ou
    armazenamento do navegador.

## Limitações e riscos conhecidos

- CSRF nativo inválido retorna HTML 403 do Django, não JSON; rotas próprias
  retornam JSON.
- Login inativo com senha correta retorna 401 nativo (sem usuário), não o 400
  genérico; continua sem sessão e sem enumeração.
- Confirmação e reset bem-sucedidos retornam 401 nativo, não 200, porque não
  autenticam. O frontend precisa tratar esse status como sucesso funcional.
- A chave de confirmação no link é percent-encoded; a de reset deve ser
  tratada como opaca e também decodificada.
- O site/admin não recebeu `UserAdmin` para `accounts.User`.
- O banco ativo ainda está no estado legado; a transição e as migrations
  allauth são pré-requisito de qualquer ativação.
- Resend, domínio verificado, DNS, teste real de recebimento e
  bounce/complaint não foram executados; o aceite da API não é entrega.
- Nenhum deploy, commit, push ou restart foi executado nesta fase.
