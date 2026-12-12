# Consulta de CEP (ViaCEP) Implementation Plan

> **For agentic workers:** implement task by task. This repository forbids commit/push in this handoff, so the "commit" step of the standard workflow is intentionally replaced by "leave changes uncommitted and report".

**Goal:** Suggest street, district, city and UF from a Brazilian postal code in both address surfaces, without ever blocking manual address entry or changing write/recovery behavior.

**Architecture:** A small Django adapter calls the fixed ViaCEP HTTPS endpoint through stdlib `urllib`, validates the provider payload, caches successful public data in the existing local Django cache, and rate-limits per authenticated user. A same-origin `GET /api/clients/postal-codes/<postal_code>/` exposes exactly five fields behind the existing `ClientsAPIView` authorization. The React address form owns a versioned, debounced lookup state machine that is independent from save/recovery state.

**Tech Stack:** Django 5.2, stdlib `urllib`/`json`, Django locmem cache, React 19, Vitest/Testing Library, Playwright for browser evidence.

**Spec:** handoff in the conversation (Fase 4). No separate spec file was supplied.

## Global Constraints

- No commit, amend, rebase, tag, push, PR, reset, clean or data deletion.
- Preserve the current clean `develop` tree and all existing files.
- No backend model/migration changes, no real `.env`, no deploy/restart of existing services.
- Provider host/scheme/path fixed: `https://viacep.com.br/ws/{cep}/json/`.
- Endpoint path accepts exactly 8 ASCII digits; CEP stays a string with leading zeros.
- 200 body: `postal_code`, `street`, `district`, `city`, `state` only.
- 400 `validation_error` (field `postal_code`), 404 `postal_code_not_found`, 429 `postal_lookup_rate_limited`, 503 `postal_lookup_unavailable`.
- Authorization runs before cache/network. No profile is required and no profile/address is written.
- Private/no-store responses. No raw provider body, exception, config or PII.
- Lookup failure never blocks manual save and never reloads/unmounts `AddressBook`.
- Lookup state is memory-only and versioned by CEP; stale responses are ignored.
- Do not overwrite manual fields silently; conflicts expose `Aplicar sugestão`.

## File Structure

- Create `api/clients/postal_codes.py` — normalization, cache, rate limit, fixed HTTPS transport, provider payload validation.
- Modify `api/clients/views.py` — `PostalCodeLookupView`.
- Modify `api/clients/urls.py` — route.
- Modify `api/config/settings.py` — timeout, cache TTL, rate limit/window.
- Create `api/clients/tests/test_postal_codes.py` — adapter and endpoint tests.
- Modify `api/clients/tests/test_api_guards.py` — include the new path in gate/auth tests.
- Modify `web/src/api/clients.js` — `lookupPostalCode`.
- Modify `web/src/api/clients.test.js` — API mapping tests.
- Modify `web/src/pages/Addresses.jsx` — lookup state machine, debounce, suggestion application, UI copy.
- Modify `web/src/pages/Addresses.test.jsx` — lookup regressions.
- Modify `web/src/components/AccountPanel.test.jsx` — embedded-surface lookup test and mock export.
- Optionally modify `web/src/styles.css` only if the new controls need layout.

## Interfaces

- `clients.postal_codes.lookup_postal_code(postal_code: str, user_id: int) -> dict` raises `InvalidPostalCode`, `PostalCodeNotFound`, `PostalCodeRateLimited(retry_after)`, `PostalCodeUnavailable`.
- `lookupPostalCode(postalCode, { signal }) -> { kind: 'ok'|'validation'|'not_found'|'rate_limited'|'unavailable'|'anonymous'|'verification_required'|'inactive'|'forbidden'|'csrf'|'timeout'|'network'|'server'|'invalid_response'|'aborted'|'http', ... }`.
- Successful API result: `{ kind:'ok', status, postalCode, street, district, city, state }`.

## Tasks

### Task 1: Backend adapter and endpoint

- [ ] Write failing adapter tests: strict ASCII format, leading zero, fixed URL/timeout, provider `cep` formatted or plain, `erro: true`/`"true"`, empty street/district, mismatch, invalid UF/type/length, invalid JSON, oversized body, timeout/network/500/redirect, provider 429 + `Retry-After`, cache hit, failure not cached.
- [ ] Write failing endpoint tests: 200 exact keys/private headers, 400 field error without provider call, 404, 429 local/provider, 503, 405, cache, per-user rate limit, auth before cache/network, no profile requirement, no profile/address writes.
- [ ] Run `python manage.py test clients.tests.test_postal_codes --noinput --keepdb` and confirm the expected failures.
- [ ] Implement `api/clients/postal_codes.py`, view, route and settings.
- [ ] Run the focused suite to green.
- [ ] Add the new path to `test_api_guards.py` gate/auth path lists and run `clients` to green.

### Task 2: Frontend API client

- [ ] Write failing `clients.test.js` cases: exact URL, invalid format never calls fetch, success shape, 404/429/503 mapping (`503` is `unavailable`, not `disabled`), invalid response, auth mappings.
- [ ] Run the focused Vitest file and confirm RED.
- [ ] Implement `lookupPostalCode` with a lookup-specific failure mapper.
- [ ] Run the focused file to green.

### Task 3: AddressForm lookup state machine

- [ ] Write failing component tests: debounce/dedup, success autofill, partial fields, unavailable/not-found/429/timeout manual save, invalid format zero calls, A-slow-after-B, manual typing during lookup, conflict + explicit apply, stale suggestion after CEP change, edit does not overwrite, number/no-number/complement preserved, save/cancel/unmount ignores pending lookup, lookup 503 does not reload the profile or open recovery.
- [ ] Run `npx vitest run src/pages/Addresses.test.jsx` and confirm RED.
- [ ] Implement in `Addresses.jsx`:
  - `canonicalPostalCode`, `emptyLookup`, `SUGGESTION_FIELDS`, 400 ms debounce.
  - `update()` invalidates lookup and clears only untouched auto-filled fields when the canonical CEP changes; manual edits remove provenance.
  - `runLookup()` aborts previous request, checks generation and current CEP before applying.
  - `applySuggestion()` fills empty/auto fields, preserves manual values, returns conflict state; explicit apply overwrites only the four suggestion fields.
  - Save cancels pending lookup only after local validation succeeds; cancel/unmount abort.
  - UI: `Consultando CEP…`, result/partial/failure message in `aria-live`, `Aplicar sugestão`, `Consultar novamente`; update intro/hint.
- [ ] Run the focused file to green, then the full `npm test`.

### Task 4: Embedded surface

- [ ] Add `lookupPostalCode` to the `AccountPanel.test.jsx` mock and a test that opens `Meus endereços`, creates an address, types a CEP, sees the suggestion, and saves.
- [ ] Run `npx vitest run src/components/AccountPanel.test.jsx` to green.

### Task 5: Gates and browser evidence

- [ ] `web/`: `npm test`, `npm run lint`, `npm run build`; capture exit codes.
- [ ] `api/` with isolated settings and explicit `DATABASES.default.NAME`/`TEST.NAME`: `python manage.py test clients --noinput --keepdb`, shared `accounts` regressions, `check`, `makemigrations --check --dry-run`.
- [ ] Browser: real isolated Django + PostgreSQL, real local API, only the ViaCEP transport boundary replaced by a deterministic test shim. Validate lookup/review/number/save/reload in the page and panel; validate unavailable provider + manual save; verify no address POST/PATCH from lookup and no profile reload on lookup 503.
- [ ] Record commands, exit codes, browser evidence, limitations, and final `git status`.

## Review Focus

- Provider returns formatted `cep` (`01001-000`) and empty `logradouro`/`bairro`.
- Unicode digits, separators, wrong length: 400 before any network/cache.
- A response for CEP A arriving after CEP B must not touch B.
- Manual fields typed during a pending lookup must survive the response.
- Lookup 503 must not call `onReload`, unmount `AddressBook`, or discard an uncertain write.
- Cache/rate limit must be per-process and must not cache transient failures.
