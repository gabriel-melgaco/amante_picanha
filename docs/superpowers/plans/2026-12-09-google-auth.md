# Google Auth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Google login/signup and explicit, reauthenticated account linking to the existing headless allauth/React auth stack, locally and gated off.

**Architecture:** Use allauth's browser headless provider redirect (form POST -> Google -> GET callback) with stashed state/PKCE and a fixed backend callback URL. Enforce identity policy in a custom `SocialAccountAdapter`; expose only a boolean public config and an authenticated link-status endpoint. React submits a real form and verifies the result through `me`/link status.

**Tech Stack:** Django 5.2.20, django-allauth 65.23.1 headless, PostgreSQL 17, React 19/Vite/Vitest.

**Spec:** `docs/superpowers/specs/2026-12-09-google-auth-design.md`

## Global Constraints

- Code identifiers/comments in English; user-facing text in Portuguese.
- Do not update Django/allauth/React or add a runtime dependency.
- Keep `SOCIALACCOUNT_EMAIL_AUTHENTICATION=False` and `..._AUTO_CONNECT=False`; `VERIFIED_EMAIL=False`.
- `GOOGLE_OAUTH_ENABLED=False` by default; requires `ACCOUNTS_API_ENABLED=True` and valid config.
- No token/JWT/popup flow; no unlink/identity change; no deploy, restart, active DB migration, commit or push.
- Tests use an isolated PostgreSQL on port 55433 and mock only Google HTTP.

---

### Task 1: Settings, provider app, gates and checks

**Files:** Modify `api/config/settings.py`, `api/config/urls.py`, `api/accounts/middleware.py`, `api/accounts/checks.py`, `deploy/.env.example`; create `api/accounts/google.py`; test `api/accounts/tests/test_google_gates.py`.

**Interfaces:**
- `accounts.google.google_oauth_ready() -> bool`
- `accounts.google.google_return_url(process: str, error: str | None = None) -> str`
- Middleware blocks Google paths when not ready; always blocks native token/signup/providers management.

- [ ] Write failing gate/config tests (default off, config invalid closed, both gates, alternate paths, CSRF start).
- [ ] Run them and confirm RED.
- [ ] Implement settings, helper, middleware, checks, callback URL name `google_callback`, env placeholders.
- [ ] Run tests; confirm GREEN.

### Task 2: Identity adapter and Google provider callback

**Files:** Create `api/accounts/social.py`; modify `api/accounts/adapters.py`; test `api/accounts/tests/test_google_identity.py`.

**Interfaces:**
- `accounts.social.UserSocialAccountAdapter` (`SOCIALACCOUNT_ADAPTER`)
- `accounts.social.GoogleProvider` with fixed callback URL (`provider_class`)
- `accounts.social.google_callback` view, transaction-safe save.
- `GOOGLE_PROVIDER_ID = "google"`.

- [ ] Write failing tests for new verified user, repeat login, changed email, missing/unverified email, collision local verified/pending/case-insensitive.
- [ ] Write failing tests for connect anonymous/inactive/unverified/stale reauth/other-user identity/third-account collision/success/idempotency.
- [ ] Implement adapter checks and atomic `save_user`; run tests GREEN.
- [ ] Assert no password/flags/email overwrite and no token rows.

### Task 3: Callback/OAuth failure matrix

**Files:** `api/accounts/tests/test_google_callback.py`, `api/accounts/tests/utils.py` (Google fake boundary helper).

**Interfaces:**
- Fake Google token/certs server signs a real RS256 JWT; captures PKCE verifier and redirect_uri.

- [ ] Write failing tests for state missing/wrong/expired/other browser, bad code/token, invalid iss/aud/exp/signature, replay, cancellation vs technical error.
- [ ] Run RED; implement only missing hardening in adapter/view (no JWT verifier).
- [ ] Run GREEN; assert no account/link/session on failures.

### Task 4: Public config and link-status endpoints

**Files:** Modify `api/accounts/views.py`, `api/accounts/urls.py`; test `api/accounts/tests/test_google_endpoints.py`.

- [ ] Write failing tests for `/api/accounts/config/` (no secrets, gate), `/api/accounts/google/` (401/403/503, linked, can_connect, reauthenticated).
- [ ] Implement views; run GREEN.

### Task 5: Migrations rehearsal

**Files:** Modify `api/accounts/tests/legacy_settings.py`, `api/accounts/tests/rehearse_migrations.py`.

- [ ] Update legacy app exclusion and `assert_allauth_schema` for `socialaccount_socialaccount`, `socialaccount_socialtoken`, `socialaccount_socialapp`, and migrations.
- [ ] Run rehearsal against isolated PostgreSQL; confirm fresh/legacy/transition/refusal/idempotency.

### Task 6: Frontend API and auth context

**Files:** Modify `web/src/api/accounts.js`, `web/src/auth/AuthContext.jsx`; tests `web/src/api/accounts.test.js`, `web/src/auth/AuthContext.test.jsx`.

**Interfaces:**
- `fetchConfig()`, `fetchGoogleLink()`, `reauthenticate({password})`.
- Context adds `googleEnabled` and `reauthenticate`.

- [ ] Write failing tests for config/status/reauth contracts and non-blocking config failure.
- [ ] Implement; run targeted tests GREEN.

### Task 7: Google UI

**Files:** Create `web/src/components/GoogleButton.jsx`, `GoogleLink.jsx`, `web/src/pages/GoogleReturn.jsx`; modify `AccountLogin.jsx`, `AccountSignup.jsx`, `AccountHome.jsx`, `App.jsx`, `auth/messages.js`, `styles.css`; tests colocated.

- [ ] Write failing tests: hidden without config; form fields/CSRF/double submit; return loading/success/collision/cancel/network; connect requires reauth and confirms via status; password login regression.
- [ ] Implement components/pages/routes; run tests GREEN.
- [ ] Add cart-preserved route test.

### Task 8: Full validation and evidence

- [ ] Backend `manage.py test accounts --keepdb --noinput -v 2` on isolated PG; `check`; `makemigrations --check --dry-run`; rehearsal.
- [ ] `web/`: `npm ci`, `npm test`, `npm run lint`, `npm run build`.
- [ ] Browser path with simulated Google against isolated backend, cart and 390px viewport; capture safe evidence.
- [ ] `git diff --check`; record HEAD/status, counts, warnings, limitations, Google Cloud checklist; do not commit/push/deploy.
