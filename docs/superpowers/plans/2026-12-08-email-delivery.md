# Fase 3 — E-mail, confirmação e recuperação: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar localmente, com TDD e sem ativar a API, transporte Resend via django-anymail, templates transacionais em português e cobertura real dos fluxos headless de confirmação, reenvio e recuperação de senha.

**Architecture:** O allauth 65.23.1 continua sendo o único motor. O projeto só configura `django.core.mail` para usar o backend Resend do django-anymail, sobrepõe templates de e-mail e adiciona um check de prontidão. Nenhuma view nativa é substituída; os endpoints existentes são exercitados e documentados com os status reais.

**Tech Stack:** Python 3.12, Django 5.2.20, django-allauth[headless] 65.23.1, django-anymail 15.3, PostgreSQL 17 isolado, Django TestCase/Client com CSRF.

**Spec:** `docs/superpowers/specs/2026-12-08-email-delivery-design.md`

## Global Constraints

- `ACCOUNTS_API_ENABLED` permanece `false`; `.env` ativo não é lido nem alterado.
- Não fazer commit, push, PR, amend, rebase, reset, clean, tag, deploy, restart,
  migração ativa, nem apagar dados/volumes/arquivos existentes.
- Não criar usuário admin, frontend, clientes, checkout, webhooks, DNS,
  domínio ou credencial Resend; nenhum e-mail real.
- Código, comentários, identificadores e nomes de testes novos em inglês;
  mensagens ao usuário e templates em português.
- Preservar os 63 testes existentes e os contratos da Fase 2.
- Testes usam PostgreSQL exclusivo, `EMAIL_BACKEND` locmem ou HTTP mockado;
  nenhuma chamada externa na suíte normal.
- Não atualizar Django nem allauth. Fixar `django-anymail==15.3`.
- Não criar migrations; preservar migrations e histórico de terceiros.
- Nenhum segredo, token, link completo ou senha em logs, respostas ou docs.
- Testes de tempo usam mock de relógio, nunca `sleep`.
- O banco ativo, a API ativa e os bancos de ensaio existentes não são tocados.

## Review Focus

- POST de confirmação e de reset bem-sucedido retorna 401 anônimo, não 200;
  o frontend não pode interpretar isso como sessão criada. Teste em
  `test_email_confirmation.py` e `test_password_reset.py`.
- Host, `X-Forwarded-Host`, `Origin` ou `next` hostis não podem trocar o
  domínio dos links; só `ACCOUNTS_FRONTEND_BASE_URL` importa. Teste em
  `test_email_confirmation.py`.
- Falha do transporte não pode verificar e-mail, autenticar, vazar chave,
  senha ou endereço, e não pode fazer retry automático. Teste em
  `test_email_transport.py`.
- Reset não pode ativar conta inativa, alterar flags/e-mail nem verificar
  endereço; sessões anteriores devem ser revogadas. Teste em
  `test_password_reset.py`.
- Reenvio de confirmação é limitado e pode ser silencioso; uma segunda
  tentativa imediata não pode gerar segundo e-mail. Teste em
  `test_email_enumeration.py`.

---

## Preflight

- [ ] Confirmar checkout limpo em `develop`, HEAD `0a6d6ce`, sem alterações
  fora deste plano: `git status --short --branch`.
- [ ] Rodar a suíte de base com PostgreSQL isolado e confirmar 63 testes:

```bash
cd api
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 \
POSTGRES_DB=accounts_phase2_suite_clean_20261208 \
POSTGRES_USER=rehearsal POSTGRES_PASSWORD=rehearsal-local-only-20261208 \
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test accounts --keepdb --noinput -v 2
```

Expected: `Ran 63 tests` e `OK`.

---

### Task 1: Configuração segura de e-mail e check de prontidão

**Files:**
- Create: `api/accounts/email.py`
- Create: `api/accounts/checks.py`
- Modify: `api/accounts/apps.py`
- Modify: `api/config/settings.py`
- Modify: `deploy/.env.example`
- Test: `api/accounts/tests/test_email_settings.py`

**Interfaces:**
- Produces:
  - `DUMMY_EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"`
  - `RESEND_EMAIL_BACKEND = "anymail.backends.resend.EmailBackend"`
  - `validate_frontend_base_url(value: str) -> str`
  - `validate_mailbox(value: str, field: str) -> str`
  - `mailbox_address(value: str) -> str`
  - `email_delivery_check(app_configs=None, **kwargs) -> list[Error]`
- Settings: `EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL`, `RESEND_API_KEY`,
  `RESEND_REPLY_TO`, `ANYMAIL`, `ACCOUNTS_FRONTEND_BASE_URL`,
  `ACCOUNT_EMAIL_SUBJECT_PREFIX`.
- `email_delivery_check` returns errors with ids `accounts.E001` (backend),
  `accounts.E002` (API key), `accounts.E003` (placeholder sender),
  `accounts.E004` (HTTPS), sem incluir valores sensíveis.

- [ ] **Step 1: Write the failing tests**

Create `api/accounts/tests/test_email_settings.py` com:

```python
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from accounts.checks import email_delivery_check
from accounts.email import (
    DUMMY_EMAIL_BACKEND,
    RESEND_EMAIL_BACKEND,
    mailbox_address,
    validate_frontend_base_url,
    validate_mailbox,
)


class EmailSettingsTests(SimpleTestCase):
    def test_safe_defaults(self):
        self.assertEqual(settings.EMAIL_BACKEND, DUMMY_EMAIL_BACKEND)
        self.assertEqual(settings.ANYMAIL["REQUESTS_TIMEOUT"], 10)
        self.assertFalse(settings.ACCOUNTS_API_ENABLED)
        self.assertEqual(settings.ACCOUNT_EMAIL_SUBJECT_PREFIX, "[Amante Picanha] ")

    def test_frontend_url_validation(self):
        self.assertEqual(
            validate_frontend_base_url("https://app.example.test/"),
            "https://app.example.test",
        )
        for value in (
            "/relative",
            "javascript:alert(1)",
            "https://user:pass@app.example.test",
            "https://app.example.test?x=1",
            "https://app.example.test#fragment",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ImproperlyConfigured) as ctx:
                    validate_frontend_base_url(value)
                self.assertNotIn(value, str(ctx.exception))

    def test_mailbox_validation_accepts_bare_and_display_name(self):
        self.assertEqual(
            validate_mailbox("no-reply@example.test", field="FROM"),
            "no-reply@example.test",
        )
        self.assertEqual(
            validate_mailbox("Amante Picanha <no-reply@example.test>", field="FROM"),
            "Amante Picanha <no-reply@example.test>",
        )
        self.assertEqual(
            mailbox_address("Amante Picanha <no-reply@example.test>"),
            "no-reply@example.test",
        )
        for value in ("", "a@example.test\nBcc: x@example.test", "a@example.test, b@example.test"):
            with self.subTest(value=value):
                with self.assertRaises(ImproperlyConfigured):
                    validate_mailbox(value, field="FROM")

    def test_readiness_is_silent_when_api_is_closed(self):
        with override_settings(ACCOUNTS_API_ENABLED=False):
            self.assertEqual(email_delivery_check(None), [])

    def test_readiness_check_is_registered(self):
        from django.core.management import call_command
        from django.core.management.base import SystemCheckError

        with override_settings(
            ACCOUNTS_API_ENABLED=True,
            EMAIL_BACKEND=DUMMY_EMAIL_BACKEND,
            DEBUG=True,
            DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@amantepicanha.test>",
            ACCOUNTS_FRONTEND_BASE_URL="https://app.amantepicanha.test",
        ):
            with self.assertRaises(SystemCheckError):
                call_command("check", verbosity=0)

    @override_settings(
        ACCOUNTS_API_ENABLED=True,
        EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
        RESEND_API_KEY="",
        DEBUG=True,
        DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@amantepicanha.test>",
        ACCOUNTS_FRONTEND_BASE_URL="https://app.amantepicanha.test",
    )
    def test_readiness_requires_api_key(self):
        errors = email_delivery_check(None)
        self.assertIn("accounts.E002", [error.id for error in errors])
        self.assertNotIn("re_", " ".join(str(error) for error in errors))

    @override_settings(
        ACCOUNTS_API_ENABLED=True,
        EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
        RESEND_API_KEY="re_test_secret_value",
        DEBUG=False,
        DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@localhost>",
        ACCOUNTS_FRONTEND_BASE_URL="http://app.amantepicanha.test",
    )
    def test_readiness_rejects_placeholder_sender_and_http(self):
        errors = email_delivery_check(None)
        ids = [error.id for error in errors]
        self.assertIn("accounts.E003", ids)
        self.assertIn("accounts.E004", ids)
        joined = " ".join(str(error) for error in errors)
        self.assertNotIn("re_test_secret_value", joined)
        self.assertNotIn("no-reply@localhost", joined)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
cd api
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test accounts.tests.test_email_settings -v 2
```

Expected: FAIL com `ModuleNotFoundError: No module named 'accounts.email'` ou
`accounts.checks`.

- [ ] **Step 3: Implement `api/accounts/email.py`**

Implemente as constantes e funções com estas regras:

```python
DUMMY_EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
RESEND_EMAIL_BACKEND = "anymail.backends.resend.EmailBackend"


def validate_frontend_base_url(value: str) -> str:
    """Validate the fixed frontend origin used in email links."""
    # urlsplit; exigir http/https, netloc, sem userinfo/query/fragment.
    # Erro: "ACCOUNTS_FRONTEND_BASE_URL must be an absolute http(s) URL."
    # Nunca incluir o valor recebido na mensagem.


def validate_mailbox(value: str, field: str) -> str:
    """Validate one bare address or 'Name <address>' mailbox."""
    # getaddresses([value]); exigir exatamente um par, endereço válido,
    # sem CR/LF; erro "DEFAULT_FROM_EMAIL must be a valid mailbox."
    # (use o nome do campo, não o valor, na mensagem).


def mailbox_address(value: str) -> str:
    # Retorna o endereço puro; usado pelo check.
```

- [ ] **Step 4: Update `api/config/settings.py`**

Adicionar, sem remover o gate existente:

```python
from accounts.email import (
    DUMMY_EMAIL_BACKEND,
    validate_frontend_base_url,
    validate_mailbox,
)

EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", DUMMY_EMAIL_BACKEND)
DEFAULT_FROM_EMAIL = validate_mailbox(
    os.environ.get(
        "DEFAULT_FROM_EMAIL", "Amante Picanha <no-reply@localhost>"
    ),
    field="DEFAULT_FROM_EMAIL",
)
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_REPLY_TO = os.environ.get("RESEND_REPLY_TO", "")
ANYMAIL = {
    "RESEND_API_KEY": RESEND_API_KEY,
    "REQUESTS_TIMEOUT": 10,
}
if RESEND_REPLY_TO:
    ANYMAIL["SEND_DEFAULTS"] = {
        "reply_to": [validate_mailbox(RESEND_REPLY_TO, field="RESEND_REPLY_TO")],
    }

ACCOUNTS_FRONTEND_BASE_URL = validate_frontend_base_url(
    os.environ.get("ACCOUNTS_FRONTEND_BASE_URL", "http://localhost:5173")
)
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[Amante Picanha] "
```

O `rstrip("/")` atual deve continuar válido; a função já remove a barra
final.

- [ ] **Step 5: Implement `api/accounts/checks.py`**

Registrar um check que só age com `ACCOUNTS_API_ENABLED=True`:

```python
@register()
def email_delivery_check(app_configs=None, **kwargs):
    # E001: EMAIL_BACKEND != RESEND_EMAIL_BACKEND
    # E002: RESEND_API_KEY vazio
    # E003: domínio do remetente/reply-to em
    #       {"localhost", "example.com", "example.invalid"}
    # E004: DEBUG=False e ACCOUNTS_FRONTEND_BASE_URL não começa com https://
    # Mensagens citam variáveis, nunca valores/chaves.
```

O `@register()` só é executado se o módulo for importado. Em
`api/accounts/apps.py`, adicionar ao `AccountsConfig`:

```python
def ready(self):
    from . import checks  # noqa: F401  (register system checks)
```

Sem isso, `manage.py check` não vê o check.

- [ ] **Step 6: Update `deploy/.env.example`**

Adicionar, com comentários de obrigatoriedade e defaults seguros:

```dotenv
# ---------- E-mail transacional ----------
# Deixe dummy até a ativação. Para enviar pelo Resend:
# EMAIL_BACKEND=anymail.backends.resend.EmailBackend
EMAIL_BACKEND=django.core.mail.backends.dummy.EmailBackend
# Remetente verificado no Resend (aceita "Amante Picanha <...>").
# ⚠ Obrigatório quando EMAIL_BACKEND for o Resend.
DEFAULT_FROM_EMAIL=Amante Picanha <no-reply@example.com>
# ⚠ Obrigatório quando EMAIL_BACKEND for o Resend; nunca no Vite.
RESEND_API_KEY=
# Opcional; use um endereço verificado.
RESEND_REPLY_TO=
```

Atualizar o comentário de `ACCOUNTS_FRONTEND_BASE_URL` para exigir HTTPS em
produção.

- [ ] **Step 7: Run tests to verify they pass**

```bash
cd api
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test \
  accounts.tests.test_email_settings accounts.tests.test_permissions -v 2
```

Expected: PASS. Depois rodar `manage.py check` com o gate fechado e esperar
exit 0.

- [ ] **Step 8: Do not commit**

O usuário proibiu commit nesta entrega. Registrar o diff e seguir.

---

### Task 2: Templates de confirmação e recuperação em PT-BR

**Files:**
- Create:
  - `api/accounts/templates/account/email/email_confirmation_signup_subject.txt`
  - `api/accounts/templates/account/email/email_confirmation_signup_message.txt`
  - `api/accounts/templates/account/email/email_confirmation_signup_message.html`
  - `api/accounts/templates/account/email/email_confirmation_subject.txt`
  - `api/accounts/templates/account/email/email_confirmation_message.txt`
  - `api/accounts/templates/account/email/email_confirmation_message.html`
  - `api/accounts/templates/account/email/password_reset_key_subject.txt`
  - `api/accounts/templates/account/email/password_reset_key_message.txt`
  - `api/accounts/templates/account/email/password_reset_key_message.html`
- Test: `api/accounts/tests/test_email_templates.py`

**Interfaces:**
- Consumes: contextos do allauth `activate_url`, `password_reset_url`,
  `email`, `user`, `current_site`.
- Produces: templates que sobrepõem os do allauth por ordem de app.

- [ ] **Step 1: Write the failing tests**

Testar com `django.template.loader.render_to_string`:

```python
class EmailTemplateTests(SimpleTestCase):
    def test_confirmation_text_and_html_are_localized_and_equivalent(self):
        context = {
            "activate_url": "https://app.example.test/account/verify-email/KEY",
            "email": "user@example.test",
            "user": None,
            "current_site": None,
        }
        text = render_to_string(
            "account/email/email_confirmation_signup_message.txt", context
        )
        html = render_to_string(
            "account/email/email_confirmation_signup_message.html", context
        )
        self.assertIn("Amante Picanha", text)
        self.assertIn("3 dias", text)
        self.assertIn(context["activate_url"], text)
        self.assertIn(context["activate_url"], html)
        self.assertIn("3 dias", html)
        self.assertNotIn("example.com", text + html)
        self.assertNotIn("password", text.lower())

    def test_reset_text_and_html_are_localized_and_equivalent(self):
        context = {
            "password_reset_url": "https://app.example.test/account/password/reset/key/KEY",
            "email": "user@example.test",
            "user": None,
            "current_site": None,
        }
        # mesmos asserts, com "1 hora", link e ausência de senha.

    def test_html_escapes_interpolated_values(self):
        html = render_to_string(
            "account/email/account_already_exists_message.html",
            {"email": "<script>alert(1)</script>@example.test", "password_reset_url": "https://app.example.test/reset"},
        )
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
```

Também assertar que os assuntos contêm “Confirme seu e-mail” e “Redefina
sua senha”, e que a mensagem de reenvio (`email_confirmation`) contém o
link e a validade.

- [ ] **Step 2: Run test to verify it fails**

```bash
cd api
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test \
  accounts.tests.test_email_templates -v 2
```

Expected: FAIL nas asserções de conteúdo/HTML (os templates padrão do
allauth estão em inglês e não têm HTML).

- [ ] **Step 3: Implement the templates**

Cada mensagem deve ter texto e HTML equivalentes, identidade “Amante
Picanha”, link de ação, validade (3 dias ou 1 hora) e instrução para
ignorar se não foi solicitada. Não usar `current_site.domain`. Não usar
`{% autoescape off %}` nos valores interpolados. HTML simples, sem imagens
externas. Texto do assunto curto; o prefixo `[Amante Picanha]` é aplicado
pelo adapter do allauth, não pelo template de assunto.

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd api
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test \
  accounts.tests.test_email_templates -v 2
```

Expected: PASS.

- [ ] **Step 5: Do not commit**

---

### Task 3: Confirmação de e-mail e outro navegador

**Files:**
- Modify: `api/config/settings.py`
- Modify: `api/accounts/tests/utils.py`
- Create: `api/accounts/tests/test_email_confirmation.py`

**Interfaces:**
- Consumes: `APITestCase`, `signup`, `login`, `csrf_token`, `post_json`,
  `mark_email_verified`; `EmailAddress`.
- Produces no novo código de produção; fixa o contrato nativo e ajusta
  `ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS=3` e
  `ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=False` se ainda não estiverem no
  settings.

- [ ] **Step 1: Add test helpers**

Em `api/accounts/tests/utils.py`, adicionar:

```python
import re


def extract_confirmation_key(message):
    match = re.search(r"/account/verify-email/([^/\s]+)", message.body)
    assert match, "confirmation link missing"
    return match.group(1)


def extract_reset_key(message):
    match = re.search(r"/account/password/reset/key/([^/\s]+)", message.body)
    assert match, "reset link missing"
    return match.group(1)
```

- [ ] **Step 2: Write the failing tests**

Criar `EmailConfirmationTests(APITestCase)` com:

- `test_signup_email_has_localized_text_and_html_and_subject`:
  signup; `mail.outbox[0].subject` começa com `[Amante Picanha]`; corpo
  contém link; `alternatives` contém `text/html`; nenhum `session_token`.
- `test_get_link_does_not_mutate_and_post_confirms_without_login`:
  signup; extrair key; `GET /api/auth/browser/v1/auth/email/verify` com
  `HTTP_X_EMAIL_VERIFICATION_KEY=key` retorna 200; `EmailAddress.verified`
  continua False; POST com `{"key": key}` e CSRF retorna 401; `verified`
  True; `client.session` sem `_auth_user_id`; `/api/accounts/me/` 401;
  login posterior 200 e `/me` 200.
- `test_confirmation_works_from_another_browser_without_pending_session`:
  signup no client A; confirmar no client B; B não autenticado; login B
  funciona; A continua sem auth.
- `test_invalid_and_expired_keys_do_not_verify`:
  POST `{"key": "invalid"}` -> 400; gerar key, avançar
  `django.core.signing.time.time` em 4 dias, POST -> 400; verificar que
  continua False.
- `test_reusing_a_confirmation_key_has_no_extra_effect`:
  confirmar; segundo POST -> 400; `verified` True; contagem de usuários e
  e-mails inalterada.
- `test_key_confirms_only_its_own_address`:
  dois signups; confirmar key de A; A verificado, B não.
- `test_host_and_forwarded_headers_do_not_change_link_domain`:
  signup com `HTTP_X_FORWARDED_HOST="evil.example"` e
  `HTTP_X_FORWARDED_PROTO="http"`; corpo contém
  `settings.HEADLESS_FRONTEND_URLS["account_confirm_email"].split("{key}")[0]`
  e não contém `evil.example`.

- [ ] **Step 3: Run test to verify it fails**

```bash
cd api
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 \
POSTGRES_DB=accounts_phase2_suite_clean_20261208 \
POSTGRES_USER=rehearsal POSTGRES_PASSWORD=rehearsal-local-only-20261208 \
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test \
  accounts.tests.test_email_confirmation --keepdb --noinput -v 2
```

Expected: FAIL em pelo menos um contrato (ex.: assunto/HTML ainda não
localizado, key helper ausente, ou status diferente do assumido). Se um
teste de comportamento nativo já passar, registrar como teste de
caracterização, não como RED artificial.

- [ ] **Step 4: Implement minimal production changes**

Adicionar ao settings, se ainda não existirem:

```python
ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS = 3
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = False
```

Não criar views de confirmação; usar as nativas. Se o status real do POST
divergir, corrigir o teste e o documento para o comportamento observado,
sem alterar a biblioteca.

- [ ] **Step 5: Run tests to verify they pass**

Expected: PASS para `test_email_confirmation` e para
`test_registration`/`test_session` existentes.

- [ ] **Step 6: Do not commit**

---

### Task 4: Reenvio limitado e anti-enumeração

**Files:**
- Create:
  - `api/accounts/templates/account/email/account_already_exists_subject.txt`
  - `api/accounts/templates/account/email/account_already_exists_message.txt`
  - `api/accounts/templates/account/email/account_already_exists_message.html`
  - `api/accounts/templates/account/email/unknown_account_subject.txt`
  - `api/accounts/templates/account/email/unknown_account_message.txt`
  - `api/accounts/templates/account/email/unknown_account_message.html`
- Modify: `api/config/settings.py`
- Create: `api/accounts/tests/test_email_enumeration.py`

**Interfaces:**
- Consumes: templates de Task 2, `extract_confirmation_key`.
- Produces: `ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS=True` e
  `ACCOUNT_EMAIL_NOTIFICATIONS=False` explícitos.

- [ ] **Step 1: Write the failing tests**

Criar `EmailEnumerationTests(APITestCase)`:

- `test_duplicate_signup_sends_account_already_exists_without_token`:
  signup; segundo signup; status 401 igual ao primeiro; uma única conta;
  último e-mail tem assunto localizado; contém link de recuperação; não
  contém chave de confirmação nem senha.
- `test_duplicate_signup_for_unverified_address_does_not_create_second_user`:
  idem com `EmailAddress.verified=False`.
- `test_login_resend_is_rate_limited_and_can_be_retried_after_window`:
  signup; limpar `mail.outbox`; login imediato -> 401 e nenhum e-mail
  novo; `cache.clear()` (simula janela de 60 s); login -> 401 e um novo
  e-mail; extrair key e confirmar.
- `test_native_resend_endpoint_is_conflict_in_link_mode`:
  POST `/api/auth/browser/v1/auth/email/verify/resend` com CSRF -> 409.
- `test_unknown_account_message_does_not_contain_reset_key`:
  `POST /auth/password/request` para e-mail inexistente -> 200; e-mail
  “conta desconhecida” localizado; sem link de reset com key; resposta
  sem token.

- [ ] **Step 2: Run test to verify it fails**

Expected: FAIL por templates em inglês/ausentes e/ou settings ausentes.

- [ ] **Step 3: Implement templates and settings**

Adicionar ao settings:

```python
ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS = True
ACCOUNT_EMAIL_NOTIFICATIONS = False
```

Criar os templates com texto/HTML equivalentes, sem token de reset na
mensagem de conta desconhecida, e com escaping padrão.

- [ ] **Step 4: Run tests to verify they pass**

Expected: PASS para `test_email_enumeration`, `test_rate_limits` e
`test_registration`.

- [ ] **Step 5: Do not commit**

---

### Task 5: Recuperação de senha, expiração e sessões

**Files:**
- Modify: `api/config/settings.py`
- Create: `api/accounts/tests/test_password_reset.py`

**Interfaces:**
- Consumes: `extract_reset_key`, `APITestCase`.
- Produces: `PASSWORD_RESET_TIMEOUT=3600`,
  `ACCOUNT_LOGIN_ON_PASSWORD_RESET=False`.

- [ ] **Step 1: Write the failing tests**

Criar `PasswordResetTests(APITestCase)` com:

- `test_request_is_generic_for_known_unknown_and_inactive`:
  known/unknown/inactive -> 200; corpos iguais; known recebe reset key;
  unknown/inactive recebem “conta desconhecida”; nenhum corpo contém
  token.
- `test_get_key_does_not_mutate_and_post_resets_without_login`:
  request; extrair key; GET com `HTTP_X_PASSWORD_RESET_KEY` -> 200 sem
  alterar senha; POST com `{"key": key, "password": "NewStrongPass-456"}`
  e CSRF -> 401; `check_password` nova True; antiga False; sessão não
  autenticada; `/me` 401.
- `test_weak_invalid_and_expired_password_are_rejected`:
  senha fraca -> 400; key inválida -> 400; key expirada com mock de
  `PasswordResetTokenGenerator._now` + 2 h -> 400; senha não mudou.
- `test_old_password_is_rejected_and_new_password_works`:
  login antigo -> 400; login novo -> 200.
- `test_reusing_reset_key_after_change_is_rejected`: segundo POST -> 400.
- `test_reset_revokes_previous_sessions`:
  client A login; client B request/reset; A `/api/accounts/me/` -> 401;
  B continua anônimo; login novo funciona.
- `test_reset_preserves_flags_email_and_verification`:
  staff/superuser/verified user; reset; flags iguais; email igual;
  `EmailAddress.verified` igual; não autentica.
- `test_inactive_and_unverified_accounts_keep_their_state`:
  inactive reset key (se gerado antes da desativação) -> senha muda, mas
  login continua 401 e `is_active` False; unverified reset -> continua
  `verified=False` e login 401 pending.
- `test_response_does_not_expose_token_or_password`.

- [ ] **Step 2: Run test to verify it fails**

Expected: FAIL na validade de 1 hora/texto ou no status assumido; se o
comportamento nativo já estiver correto, registrar caracterização.

- [ ] **Step 3: Implement settings**

```python
PASSWORD_RESET_TIMEOUT = 60 * 60
ACCOUNT_LOGIN_ON_PASSWORD_RESET = False
```

Não criar endpoint paralelo, não autenticar após reset e não alterar
`is_active`/flags/email/verificação.

- [ ] **Step 4: Run tests to verify they pass**

Expected: PASS para `test_password_reset`, `test_rate_limits` e
`test_email_templates`.

- [ ] **Step 5: Do not commit**

---

### Task 6: Transporte Resend com Anymail e testes HTTP

**Files:**
- Modify: `api/requirements.txt`
- Create: `api/accounts/tests/test_email_transport.py`
- Modify: `api/config/settings.py` (se `ANYMAIL` ainda não estiver completo)
- Modify: `api/accounts/tests/utils.py` (se precisar de helper de e-mail)

**Interfaces:**
- Consumes: `django.core.mail.EmailMultiAlternatives`,
  `anymail.backends.resend.EmailBackend`, `ANYMAIL` settings.
- Produces: dependência fixada e testes de transporte; nenhuma view nova.

- [ ] **Step 1: Write the failing tests**

Criar `EmailTransportTests(SimpleTestCase)` com um fake de resposta e
`mock.patch("requests.Session.request")`:

- `test_success_posts_once_with_timeout_and_returns_queued`:
  resposta 200 `{"id":"email-id"}`; `message.send()` -> 1; request chamado
  uma vez; `timeout=10`; URL `https://api.resend.com/emails`; header
  `Authorization: Bearer re_test...`; JSON `to`, `from`, `subject`,
  `text`; `anymail_status.status == {"queued"}`.
- `test_http_errors_are_not_retried`:
  para 401/403/429/500, `AnymailRequestsAPIError`; `session.request`
  chamado uma vez; status correto; nenhum retry.
- `test_timeout_and_connection_errors_are_not_retried`:
  `requests.Timeout` e `requests.ConnectionError`; uma chamada; exceção
  esperada.
- `test_fail_silently_returns_zero_without_raising`:
  resposta 500; `message.send(fail_silently=True)` -> 0; warning do
  Anymail capturado.
- `test_api_key_never_appears_in_exception`:
  chave secreta; resposta 500; `str(exc)` sem a chave.
- `test_signup_transport_failure_keeps_user_pending_and_sanitized`:
  `Client(enforce_csrf_checks=True, raise_request_exception=False)`;
  backend Resend com mock 500; signup -> 500; corpo sem chave, senha ou
  e-mail; usuário comum pendente; `EmailAddress.verified=False`.

- [ ] **Step 2: Run test to verify it fails**

```bash
cd api
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test \
  accounts.tests.test_email_transport -v 2
```

Expected: FAIL com `ModuleNotFoundError: No module named 'anymail'`.

- [ ] **Step 3: Install and pin the dependency**

```bash
/tmp/opencode/phase2-venv/bin/pip install "django-anymail==15.3"
```

Adicionar a `api/requirements.txt`:

```text
django-anymail==15.3
```

- [ ] **Step 4: Ensure settings use the Resend backend only when configured**

Manter `EMAIL_BACKEND` vindo do ambiente com default dummy; `ANYMAIL` com
`RESEND_API_KEY` e `REQUESTS_TIMEOUT=10`; `SEND_DEFAULTS.reply_to` quando
`RESEND_REPLY_TO` existir. Não usar `fail_silently` no projeto.

- [ ] **Step 5: Run tests to verify they pass**

Expected: PASS; `session.request` chamado uma vez em cada caso; nenhuma
rede real.

- [ ] **Step 6: Do not commit**

---

### Task 7: Documentação operacional e verificação final

**Files:**
- Modify: `docs/superpowers/specs/2026-12-08-email-delivery-design.md`
- Modify: `docs/superpowers/specs/2026-12-08-auth-api-contract-design.md`
- Modify: `docs/superpowers/runbooks/2026-12-08-accounts-user-transition.md`
- Create: `docs/superpowers/runbooks/2026-12-08-resend-activation.md`

- [ ] **Step 1: Update the auth contract spec**

Atualizar o status para “Fase 3 implementada localmente; API fechada”,
acrescentar a tabela real de confirmação/reset (métodos, headers, corpos,
status 401 no sucesso, 409 do resend em link mode), a validade 3 dias/1 h,
o comportamento de reenvio e as limitações. Não afirmar envio real.

- [ ] **Step 2: Write the Resend activation runbook**

Incluir checklist:

- domínio e remetente verificados no Resend;
- DNS exigido pelo provedor aplicado;
- chave de envio server-side, nunca no Vite;
- `EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL`, `RESEND_REPLY_TO`,
  `ACCOUNTS_FRONTEND_BASE_URL` HTTPS e `DEBUG=False`;
- `manage.py check` verde com `ACCOUNTS_API_ENABLED=true`;
- teste autorizado de recebimento real, separado de aceite da API;
- bounce/complaint/supressão/fila/observabilidade fora desta fase;
- transição do banco ativo e frontend publicados antes da ativação.

- [ ] **Step 3: Update the transition runbook**

Registrar que a imagem da API agora precisa de `django-anymail==15.3` e
que a Fase 3 não muda migrations; a ativação pública continua bloqueada
até o checklist Resend e o frontend.

- [ ] **Step 4: Run the full verification**

```bash
cd api
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 \
POSTGRES_DB=accounts_phase2_suite_clean_20261208 \
POSTGRES_USER=rehearsal POSTGRES_PASSWORD=rehearsal-local-only-20261208 \
DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py test accounts --keepdb --noinput -v 2

DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py check

DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true \
/tmp/opencode/phase2-venv/bin/python manage.py makemigrations --check --dry-run

git diff --check
```

Expected: nova contagem de testes (63 + novos) com `OK`; `check` sem
issues; `No changes detected`; `git diff --check` exit 0.

- [ ] **Step 5: Run the isolated migration rehearsal**

Usar o comando existente de `api/accounts/tests/rehearse_migrations.py`
com `ACCOUNTS_MIGRATION_REHEARSAL=1`, PostgreSQL isolado e banco próprio.
Expected: `ALL SCENARIOS PASSED`, exit 0. Não tocar no banco ativo.

- [ ] **Step 6: Record final state**

Registrar HEAD, `git status`, arquivos novos/modificados, contagem de
testes e exit codes. Distinguir “implementado/testado em isolamento” de
“operacionalmente ativado”. Não commitar.

---

## Self-Review

- **Spec coverage:** transporte (Task 1/6), prontidão (1), templates (2/4),
  confirmação/reenvio (3/4), reset (5), segurança/operação (1/6/7),
  testes/aceite (3/4/5/6/7), documentação (7).
- **Step scan:** cada task tem teste que falha, implementação mínima,
  teste que passa e registro de que não há commit. Fluxos nativos que já
  funcionam são caracterização explícita, não RED artificial.
- **Type consistency:** `validate_frontend_base_url`, `validate_mailbox`,
  `mailbox_address`, `email_delivery_check`, `extract_confirmation_key`,
  `extract_reset_key` usados com os mesmos nomes nas tasks seguintes.
- **Review Focus:** os cinco riscos têm teste na task que toca o código.
- **Proportion:** o plano descreve decisões e contratos; não transcreve as
  views do allauth nem os corpos completos dos templates.
