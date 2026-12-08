# Fase 2 — contrato HTTP de autenticação/sessão/autorização

Data: 2026-12-08
Status: implementação **local** e ensaiada. Não publicada, não commitada, não
aplicada no banco ativo. `ACCOUNTS_API_ENABLED` permanece `false`.

## Versões fixadas

- Django 5.2.20 (`Django>=5.2,<6`).
- django-allauth **65.23.1**, extra `headless` (`pyjwt` incluído).
- PostgreSQL 17.11 no ensaio; Python 3.12.
- O pacote foi inspecionado na versão instalada; endpoints e status abaixo
  vêm do código/OpenAPI dessa versão, não de suposição.

`api/requirements.txt` fixa `django-allauth[headless]==65.23.1`. Não há JWT,
token de app, CORS, `csrf_exempt` ou backend de autenticação paralelo.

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
| GET/POST | `/api/auth/browser/v1/auth/email/verify` | Montado pela biblioteca; não homologado nesta fase. |
| POST | `/api/auth/browser/v1/auth/email/verify/resend` | Montado; 409 porque verificação por código está desligada. |
| GET/POST/PUT/PATCH/DELETE | `/api/auth/browser/v1/account/email` | PUT de reenvio foi exercitado; gestão completa de e-mails não homologada. |
| POST | `/api/auth/browser/v1/auth/password/request` | 200 (não revela existência); 429 no limite; e-mail real não enviado nesta fase. |
| GET/POST | `/api/auth/browser/v1/auth/password/reset` | Montado; fluxo completo não homologado. |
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

Ativação pública exige a Fase 3 (provedor de e-mail/Resend, templates,
verificação/reset completos e revisão de publicação). Não alterar a env do
servidor ativo nesta fase.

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
- E-mail em testes usa `locmem`; produção não foi configurada para envio real.
  Falha simulada de transporte deixa o usuário pendente e não revela exceção,
  senha nem e-mail quando `DEBUG=False`.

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

## Migrations e ativação operacional

O allauth adiciona `account.0001..0009` e `sites.0001..0002`. Elas foram
aplicadas somente em bancos isolados. O banco ativo continua com as 18
migrations históricas, sem tabelas `accounts_*`, `account_emailaddress` ou
`django_site`; nenhuma migration foi aplicada nele.

O runbook da Fase 1 foi atualizado: o migrate final agora aplica
`account`/`sites` **depois** da adoção de `accounts.0001`; a segunda execução
é no-op. `entrypoint.sh` continua auto-migrando: não iniciar/reconstruir a API
antes da transição. A API fica fechada pelo gate mesmo após a transição; a
ativação pública é a Fase 3.

## Testes executados

- `manage.py test accounts --keepdb --noinput -v 2`:
  **63 testes, OK**, exit 0, banco de teste PostgreSQL isolado.
- `manage.py check`: exit 0.
- `manage.py makemigrations --check --dry-run`: exit 0.
- Ensaio de migrations (`rehearse_migrations.py`) adaptado para allauth/sites:
  instalação nova, transição legado, recusa segura e idempotência —
  `ALL SCENARIOS PASSED`, exit 0.
- `git diff --check`: exit 0.

A primeira execução da suíte nova (62 testes, antes do teste de rotação de
CSRF) teve 3 falhas de asserção de contrato: token CSRF usado em um `Client` diferente, status real de login
inativo (401 nativo, não 400) e comparação de cookie seguro contra o `DEBUG`
forçado pelo runner. As asserções foram corrigidas para refletir o contrato
pinado; a suíte final passou 63/63.

## Não homologado nesta fase

- Tela/login visual React; nenhum frontend alterado.
- Google/OAuth/social.
- Resend, templates finais, envio real, recuperação completa, confirmação por
  link exercitada pela UI.
- `create_admin`, painel administrativo, CRUD administrativo.
- App/JWT/tokens móveis; endpoints `/api/auth/app/` não são montados.
- Gestão completa de e-mail, troca de senha, MFA, login por código.
- Rate limit global multiworker; cache compartilhado.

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
8. O gate 503 é temporário até a Fase 3; não tratar como erro de credenciais.

## Limitações e riscos conhecidos

- CSRF nativo inválido retorna HTML 403 do Django, não JSON; rotas próprias
  retornam JSON.
- Login inativo com senha correta retorna 401 nativo (sem usuário), não o 400
  genérico; continua sem sessão e sem enumeração.
- O `django_site` default pode precisar de domínio correto antes de e-mails
  reais; nesta fase não há envio real.
- O site/admin não recebeu `UserAdmin` para `accounts.User`.
- O banco ativo ainda está no estado legado; a transição e as migrations
  allauth são pré-requisito de qualquer ativação.
- Nenhum deploy, commit, push ou restart foi executado nesta fase.
