# Pré-checkout e revisão dos dados Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. This handoff forbids commit/push, so every task ends with an uncommitted working tree and a report instead of a commit.

**Goal:** Levar o carrinho a uma página dedicada de pré-checkout que reutiliza os formulários existentes, exige seleção explícita de endereço e valida perfil/endereço no backend, terminando em “Dados revisados” sem criar compra.

**Architecture:** Um endpoint `POST /api/clients/pre-checkout/review/` lê somente `address_id`, valida o ator autenticado, o perfil e o endereço escolhido, e não escreve nada. No frontend, `/pre-checkout` reutiliza `ConfirmProfile`, `EditProfile` e `AddressBook` por exports/props opcionais; seleção e revisão vivem em memória, e a intenção de retomada é um marcador fixo sem PII.

**Tech Stack:** Django 5.2, PostgreSQL, React 19, React Router 7, Vitest/Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-12-pre-checkout-design.md`

## Global Constraints

- No commit, amend, rebase, tag, push, PR, reset, clean or deploy/restart.
- No migration, dependency or real `.env` change.
- Code/comments in English; UI copy in Portuguese.
- Never create order, reservation, shipping, payment or stock state.
- `POST` review body is exactly `{"address_id": <positive int>}`; no persistence.
- Unknown fields, booleans, null, strings, arrays and oversized IDs are 400.
- Foreign and missing addresses share the same 404 body/status.
- Profile/address values are never echoed in errors, URLs, logs or storage.
- Selection is memory-only and bound to the authenticated account.
- Review is valid only after the current selection gets HTTP 200; any profile,
  address, cart quantity or session change invalidates it.
- “Continuar compra” only exists with a successful catalog and valid items.
- Keep `GET /api/clients/readiness/` unchanged.
- Preserve Phase 4 postal-code behavior and per-process LocMem cache.
- Isolated DB names: `faca_fase5` and `test_faca_fase5`.

## Review Focus

- A review must disappear after a profile/address edit from the global account
  panel or after an uncertain edit of the selected address.
- Direct `/pre-checkout`, login/signup, e-mail verification and Google return
  must resume only through a fixed internal intent, never a forged URL.
- A delayed review response for account/address A must never overwrite B.
- A foreign or malformed `address_id` must not reveal ownership or content.
- Catalog loading/error must never become an empty valid cart or clear items.

---

### Task 1: Backend review service and endpoint

**Files:**
- Create: `api/clients/tests/test_precheckout_review.py`
- Modify: `api/clients/services.py`
- Modify: `api/clients/views.py`
- Modify: `api/clients/urls.py`
- Modify: `api/clients/http.py`
- Modify: `api/clients/tests/api_utils.py`
- Modify: `api/clients/tests/test_api_guards.py`
- Create (outside repo): `/tmp/opencode/fase5_test_settings.py`

**Interfaces:**
- Produces:
  - `ProfileIncomplete(ClientServiceError)` with `.fields: tuple[str, ...]`
  - `AddressIncomplete(ClientServiceError)` with `.fields: tuple[str, ...]`
  - `CheckoutReview` dataclass with `.profile` and `.address`
  - `review_checkout_selection(user, address_id) -> CheckoutReview`
  - `PreCheckoutReviewView` at `POST /api/clients/pre-checkout/review/`
- Response success: `{"ready": true, "profile": <serialize_profile>, "address": <serialize_address>}`.
- Error codes: `validation_error`, `profile_required`, `profile_incomplete`, `address_incomplete`, `not_found`, `authentication_required`, `account_inactive`, `email_verification_required`, `authentication_api_disabled`, `csrf_failed`, `method_not_allowed`.

- [ ] **Step 1: Create isolated test settings**

Create `/tmp/opencode/fase5_test_settings.py`:

```python
from config.settings import *  # noqa: F401,F403

DATABASES["default"]["NAME"] = "faca_fase5"
DATABASES["default"]["TEST"] = {"NAME": "test_faca_fase5"}
```

Run this environment prefix for backend commands:

```bash
export PYTHONPATH=/tmp/opencode DJANGO_SETTINGS_MODULE=fase5_test_settings \
  DJANGO_SECRET_KEY=iso-only POSTGRES_DB=faca_fase5 \
  POSTGRES_USER=faca_iso POSTGRES_PASSWORD=faca_iso_test \
  POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 DJANGO_DEBUG=true
```

- [ ] **Step 2: Write the failing backend tests**

Add `review_url = "/api/clients/pre-checkout/review/"` to `ClientsAPITestCase` and write
`api/clients/tests/test_precheckout_review.py` covering:

- `test_valid_pf_selection_returns_masked_profile_and_address`: 200, `ready is True`, masked document, full address, private headers.
- `test_valid_pj_selection_returns_masked_profile_and_address`.
- `test_profile_missing_is_409_profile_required`.
- `test_incomplete_profile_or_phone_is_409_without_values`: create an invalid legacy profile with `ClientProfile.objects.bulk_create`; assert field names only and no document/name/phone in the body.
- `test_incomplete_owned_address_is_409_address_incomplete`: patch `Address.full_clean` to raise `ValidationError({"number": ["legacy"]})`; assert safe field names and no address values.
- `test_foreign_missing_and_other_account_address_are_indistinguishable`: two users with profiles; both requests return identical 404 body, no PII.
- `test_service_rejects_an_actor_who_does_not_own_the_address`: call `review_checkout_selection(other_user, address.pk)` and expect `AddressNotFound`.
- `test_payload_types_missing_unknown_and_oversized_id_are_400`: `true`, `false`, `null`, string, array, object, missing, `2**63`, and an unknown field.
- `test_sensitive_unknown_field_is_not_reflected`: include `document`/`phone` values and assert neither key nor value appears.
- `test_auth_flag_inactive_unverified_csrf_and_methods`: 503 before auth, 401 anonymous, 403 inactive/unverified, 403 missing/invalid CSRF, 405 authenticated GET.
- `test_review_does_not_write`: compare profile/address/audit counts and both `updated_at` values before/after.
- `test_success_does_not_expose_full_document_or_internal_fields`.

Run:

```bash
python manage.py test clients.tests.test_precheckout_review --noinput --keepdb
```

Expected: import/attribute failures for the missing service, view and URL.

- [ ] **Step 3: Implement the read-only service**

In `services.py` add the two exceptions and dataclass. Implement
`review_checkout_selection` in this order:

1. `_active_profile(user)`.
2. `profile.full_clean(validate_unique=False, validate_constraints=False)` plus `profile.phone`; collect only safe profile field names in `ProfileIncomplete`.
3. `_owned_address(profile, address_id)`.
4. `address.full_clean(validate_unique=False, validate_constraints=False)`; collect address field names in `AddressIncomplete`.
5. Return `CheckoutReview(profile, address)`.

Do not catch, log or include `ValidationError` messages beyond safe field names.

- [ ] **Step 4: Implement the endpoint**

In `http.py`, add `address_id` and `no_number` to `KNOWN_ERROR_FIELDS` and an
`address_id` message. In `views.py`, add `PreCheckoutReviewView`:

- `http_method_names = ["post"]`.
- `parse_json_object`.
- `unknown_fields_errors(data, {"address_id"})` -> 400.
- Strict positive integer (reject `bool`, `str`, `None`, arrays and values above `2**63 - 1`) -> 400 field `address_id`.
- Call `review_checkout_selection(self.user, address_id)`.
- Map `ProfileNotFound` to 409 `profile_required`; `ProfileIncomplete` to
  409 `profile_incomplete`; `AddressIncomplete` to 409 `address_incomplete`;
  `AddressNotFound` to 404 `not_found`; `InactiveAccount` to 403;
  `DatabaseError` to 409 `request_conflict`.
- 200 `private_json({"ready": True, "profile": serialize_profile(...), "address": serialize_address(...)})`.

Register `path("pre-checkout/review/", views.PreCheckoutReviewView.as_view(), name="pre-checkout-review")`.

- [ ] **Step 5: Run the focused suite to green**

```bash
python manage.py test clients.tests.test_precheckout_review --noinput --keepdb
```

Expected: all new tests pass.

- [ ] **Step 6: Add the endpoint to existing guard coverage**

Add the review path to the disabled-gate, anonymous, unverified and CSRF path
lists in `test_api_guards.py` where the method makes sense. Run:

```bash
python manage.py test clients --noinput --keepdb
```

Expected: green.

- [ ] **Step 7: Report uncommitted**

Run `git status --short` and report the modified backend files. Do not commit.

---

### Task 2: Frontend API, intent and change-event helpers

**Files:**
- Modify: `web/src/api/clients.js`
- Modify: `web/src/api/clients.test.js`
- Create: `web/src/lib/precheckoutIntent.js`
- Create: `web/src/lib/precheckoutIntent.test.js`
- Create: `web/src/lib/clientEvents.js`
- Create: `web/src/lib/clientEvents.test.js`

**Interfaces:**
- `reviewCheckout(addressId, { signal }) -> { kind: "ok", status, ready, profile, address }` or existing failure kinds plus `profile_required`, `profile_incomplete`, `address_incomplete`.
- `markPrecheckoutIntent()`, `hasPrecheckoutIntent(location)`, `precheckoutDestination(location)`, `precheckoutState(location)`, `clearPrecheckoutIntent()`.
- `notifyClientsChanged(kind, id = null, { uncertain = false } = {})` dispatches `clients:changed` with `{ kind, id, uncertain }`; `CLIENTS_CHANGED_EVENT`. No PII.

- [ ] **Step 1: Write failing API tests**

Add to `clients.test.js`:

- `posts only address_id with CSRF and validates the review envelope`.
- `rejects a review response for a different address or ready false`.
- `maps profile_required, profile_incomplete, address_incomplete and not_found`.
- `maps review 503/timeout without treating them as readiness`.

Run `npx vitest run src/api/clients.test.js`; expect failures for missing export.

- [ ] **Step 2: Write failing helper tests**

`precheckoutIntent.test.js`:

- `mark/set/clear` with working `sessionStorage`.
- `storage throwing still works in memory`.
- `location state only accepts {precheckout:true}`.
- `hostile query and state values never change the fixed destination`.
- `precheckoutDestination returns /account without intent`.

`clientEvents.test.js`:

- dispatch detail contains only kind/id/uncertain;
- no event carries profile, document, phone or address fields.

Run both files; expect missing-module failures.

- [ ] **Step 3: Implement helpers and API mapping**

Implement the fixed key/value, memory fallback, exact boolean state check and
`/pre-checkout` destination. Implement `reviewCheckout` with strict profile/
address shape validation and `address.id === addressId`.

- [ ] **Step 4: Run focused tests to green**

```bash
npx vitest run src/api/clients.test.js src/lib/precheckoutIntent.test.js src/lib/clientEvents.test.js
```

Expected: green.

- [ ] **Step 5: Report uncommitted**

`git status --short`; no commit.

---

### Task 3: Reuse AddressBook and CustomerData safely

**Files:**
- Modify: `web/src/pages/Addresses.jsx`
- Modify: `web/src/pages/Addresses.test.jsx`
- Modify: `web/src/pages/CustomerData.jsx`
- Modify: `web/src/pages/CustomerData.test.jsx`

**Interfaces:**
- Export `AddressBook({ profile, onNotice, onReload, selectable=false, selectedId=null, onSelect, onAddressSaved, onWriteUncertain, onEditingChange, editRequest=null, revision=0, notifyChanges=true, showReadiness=true, title="Seus endereços" })`.
- Export `AddressLines`.
- Export `ConfirmProfile` and `EditProfile` with unchanged current props.
- `EditProfile` gains optional `onWriteUncertain` and `notifyChanges=true`; it
  calls the callback and publishes `notifyClientsChanged("profile", null,
  {uncertain:true})` before uncertain-read recovery.
- Confirmed page-level profile save dispatches `notifyClientsChanged("profile")`.
- Confirmed AddressBook save dispatches `notifyClientsChanged("address", address.id)` when `notifyChanges`;
  uncertain edit dispatches the same with `uncertain:true`.

- [ ] **Step 1: Write failing AddressBook tests**

Add tests to `Addresses.test.jsx`:

- `does not render selection controls by default`.
- `selects only after an explicit click and keeps the selection across pages`: page 2 address selectable; no auto-select.
- `opens an edit request for an address outside the current page`: mock `fetchAddress`, pass `editRequest={{id, nonce}}`, expect edit heading.
- `reports confirmed saves and uncertain edits separately`: click save with network failure; assert `onWriteUncertain` with `{kind:"edit", addressID}`; successful edit calls `onAddressSaved(address, id)`.
- `notifies global clients change for confirmed and uncertain writes`: spy on
  `window` event and assert `uncertain` differs.
- `hides readiness and accepts a custom title when embedded`.

Run `npx vitest run src/pages/Addresses.test.jsx`; expect failures.

- [ ] **Step 2: Implement props without changing defaults**

In `AddressBook`:

- Add title/ID heading handling, optional select buttons with `aria-pressed`.
- Call `onAddressSaved(address, editedId)` after a confirmed save and the
  global confirmed event when `notifyChanges`.
- Call `onWriteUncertain(operation)` inside `beginRecovery` before setting
  recovery and publish `{kind:"address", id:operation.addressID, uncertain:true}`
  when `notifyChanges`.
- Add `editRequest` effect: use the current page address when present; otherwise
  `fetchAddress(id)`, aborting on unmount/nonce change; on 404 notify and reload.
- Add `revision` to the list-fetch dependency.
- Conditionally render `ReadinessNote`.

- [ ] **Step 3: Run existing Addresses tests**

```bash
npx vitest run src/pages/Addresses.test.jsx
```

Expected: all old and new tests green; defaults unchanged.

- [ ] **Step 4: Add CustomerData export/event tests**

Keep current behavior tests green. Add a test that a confirmed profile save
dispatches `clients:changed` with `{kind:"profile", id:null, uncertain:false}`,
and a test that `EditProfile` calls `onWriteUncertain` and dispatches
`{kind:"profile", id:null, uncertain:true}` before an uncertain read recovery.
Run:

```bash
npx vitest run src/pages/CustomerData.test.jsx
```

Expected: green.

- [ ] **Step 5: Report uncommitted**

No commit.

---

### Task 4: Cart entry and pre-checkout shell

**Files:**
- Create: `web/src/pages/PreCheckout.jsx`
- Create: `web/src/pages/PreCheckout.test.jsx`
- Modify: `web/src/components/CartDialog.jsx`
- Create: `web/src/components/CartDialog.test.jsx`
- Modify: `web/src/App.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- `PreCheckout({ catalogStatus: "loading"|"success"|"error", onRetryCatalog })`.
- Default export route `/pre-checkout`.
- `CartDialog` keeps its current props and adds navigation/close behavior.
- Page uses `useCart`, `useClientPage`, `markPrecheckoutIntent`, exported profile/address components.

- [ ] **Step 1: Write failing CartDialog tests**

In `CartDialog.test.jsx`:

- `shows Continuar compra only with successful catalog and valid items`;
- `closes the dialog and navigates to /pre-checkout`;
- `does not show the action for loading, error or unknown-only cart`.

Run only this file; expect failures.

- [ ] **Step 2: Write failing PreCheckout shell tests**

Mock `useCart`, `useAuth` and `api/clients.js`. Cover:

- `empty cart shows guidance and catalog link without login`.
- `catalog loading/error never renders an empty valid summary, and retry
  keeps the stored cart untouched`.
- `anonymous page marks the fixed intent and shows login/signup`.
- `verification-required shows the existing confirmation route`.
- `profile missing renders the existing ConfirmProfile form`.
- `complete profile shows read-only masked data and no edit form`.
- `address list does not pick the first address and shows pagination`.
- `confirmed creation exposes Adicionado agora with an explicit select action`.
- `direct /pre-checkout is reachable`.
- `steps expose aria-current and the page heading receives focus`.

Run `npx vitest run src/pages/PreCheckout.test.jsx`; expect failures.

- [ ] **Step 3: Implement shell and route**

Build the page with `AccountLayout`/`ClientPageLayout`, steps and safe catalog/
cart states. In Task 4 the review action can be a disabled placeholder; do not
display “Dados revisados”.

Add “Continuar compra” to `CartDialog`, close the dialog before navigate, and
register the route in `App.jsx`.

Show a confirmed-created address as “Adicionado agora” with an explicit select
button; never auto-select it. Add `aria-current="step"`, focus the page heading
on mount and keep all controls keyboard-operable. Add only the necessary CSS
for steps, selected/recent address and review cards.

- [ ] **Step 4: Run focused tests to green**

```bash
npx vitest run src/components/CartDialog.test.jsx src/pages/PreCheckout.test.jsx
```

Expected: green.

- [ ] **Step 5: Report uncommitted**

No commit.

---

### Task 5: Review state and invalidation

**Files:**
- Modify: `web/src/pages/PreCheckout.jsx`
- Modify: `web/src/pages/PreCheckout.test.jsx`
- Modify: `web/src/pages/Addresses.jsx` only if Task 3 props need a bug fix

**Interfaces:**
- `review` phases: `idle | loading | ready | error`.
- Review success displays only server profile/address plus current cart items.
- `selected` is `{ ownerId, address }` or `null`.
- Actions: “Editar dados”, “Editar endereço”, “Voltar ao carrinho”.

- [ ] **Step 1: Write failing review tests**

Add tests:

- `only an explicitly selected address can be reviewed`.
- `posts selected id and shows Dados revisados with masked profile and selected address`.
- `changing cart quantity invalidates a ready review`.
- `saving profile or selected address invalidates a ready review`.
- `uncertain profile edit invalidates and blocks review until recovery`,
  with an explicit action to reopen the editor and save again.
- `uncertain selected address edit invalidates and clears selection`.
- `review does not replace an open editor and is disabled while one is open`.
- `global clients:changed event reloads profile/list and invalidates review`,
  with an open address editor/create/recovery and a controlled profile read:
  the draft survives loading, success and 503, review stays blocked until the
  editor closes, and the failed read can be retried without writes;
- `global uncertain selected-address event clears selection`.
- `logout/account switch during a profile re-read drops the old response`.
- `delayed review response A cannot replace review B`.
- `review 404 clears selection and reloads list`.
- `review 409 profile/address incomplete shows safe guidance and no success`.
- `review 401/403 reloads the session state without showing success`.
- `review 403 CSRF surfaces a security-session message and no success`.
- `review 503/timeout keeps cart/selection and retries only the read, with no
  profile/address POST/PATCH`.
- `logout/account switch clears selection and aborts`.
- `Edit address opens the selected address even off-page`.
- `Voltar ao carrinho opens the existing cart dialog and no commercial button exists`.

Run `npx vitest run src/pages/PreCheckout.test.jsx`; expect failures.

- [ ] **Step 2: Implement review state**

Use an epoch + `AbortController`; abort on selection/profile/cart/session change
and unmount. Call `reviewCheckout(selected.address.id)`. Verify result still
belongs to the same owner/address before applying.

Invalidate review on:

- cart signature change;
- profile save/confirm;
- profile `onWriteUncertain`; set `profileWriteUncertain` and disable review
  until `EditProfile` reports a resolved save/read;
- selected address confirmed edit;
- selected edit `onWriteUncertain`; clear the selection immediately;
- any AddressBook editor/recovery opening or uncertain write; invalidate
  and abort an in-flight review so a 200 cannot replace the open form;
- global `clients:changed` for profile/address, using `uncertain` to block
  profile review or clear an uncertain selected address;
- session/account change.

Pass `notifyChanges={false}` to the page's own `AddressBook` and `EditProfile`,
so their writes are handled once by the direct callbacks; the global listener
is for the account panel and other surfaces.

**Correction: preserve the editor on a same-account profile refresh**

A profile `clients:changed` event must not use the non-quiet `useClientPage`
reload: that sets `view=loading` and clears the profile, unmounting
`AddressBook` and losing the draft. Use a quiet read guarded by owner and
epoch. `useClientPage` keeps the last ready state on transient failures
(including 503), and the page tracks `checking | idle | error`, blocks review
while not idle, and offers a retry that repeats only the read. Reset
`editingAddress` when the page leaves ready, the account changes, or the
profile is replaced; cancel/save already report the real editor lifecycle.

On global address change, re-fetch the selected address by ID; if missing,
clear selection. On 404, clear selection and bump `AddressBook` revision.
Keep selection/cart on 503/timeout and offer retry of the review read only.

- [ ] **Step 3: Implement honest review UI**

Display PF/PJ, name, masked document, phone, selected address, current items,
quantities and “Subtotal ilustrativo”. Show “Dados revisados. A compra ainda
não foi realizada.” and the three actions. Focus the review heading after
success. No total, shipping, payment or finalize action.

- [ ] **Step 4: Run focused tests to green**

```bash
npx vitest run src/pages/PreCheckout.test.jsx src/pages/Addresses.test.jsx src/pages/CustomerData.test.jsx
```

Expected: green.

- [ ] **Step 5: Report uncommitted**

No commit.

---

### Task 6: Internal auth resume intent

**Files:**
- Modify: `web/src/components/ClientPageLayout.jsx`
- Modify: `web/src/pages/AccountLogin.jsx`
- Modify: `web/src/pages/AccountSignup.jsx`
- Modify: `web/src/pages/VerifyEmail.jsx`
- Modify: `web/src/pages/VerifyEmailKey.jsx`
- Modify: `web/src/pages/PasswordReset.jsx`
- Modify: `web/src/pages/PasswordResetKey.jsx`
- Modify: `web/src/pages/GoogleReturn.jsx`
- Modify: `web/src/auth/AuthContext.jsx`
- Modify tests: `ClientPageLayout.test.jsx`, `AccountLogin.test.jsx`,
  `AccountSignup.test.jsx`, `VerifyEmail.test.jsx`, `VerifyEmailKey.test.jsx`,
  `PasswordReset.test.jsx`, `PasswordResetKey.test.jsx`,
  `GoogleReturn.test.jsx`, `AuthContext.test.jsx`

**Interfaces:**
- Auth pages use `precheckoutDestination(location)` and
  `precheckoutState(location)`; no `next` query is read.
- `ClientPageLayout` accepts optional `authState` and `onAuthIntent`.
- `GoogleReturn` login uses the intent; `connect` always goes `/account`.
- Successful logout calls `clearPrecheckoutIntent()`.

- [ ] **Step 1: Write failing auth tests**

Add/verify:

- Login authenticated redirect and successful submit go `/pre-checkout` with
  marker/state; without it go `/account`.
- Signup preserves intent to verify-email and after authenticated signup.
- VerifyEmail login returns to pre-checkout with intent.
- `VerifyEmailKey` confirmed page has an explicit `/pre-checkout` link and
  still does not create a session automatically.
- Password reset pages preserve intent through the login link.
- Google login returns to pre-checkout with intent; connect stays `/account`.
- Query `?next=https://evil`, `?next=//evil`, `?next=javascript:...` and a state
  containing a URL are ignored.
- Logout clears the marker and keeps the cart.

Run the affected Vitest files; expect failures.

- [ ] **Step 2: Implement auth propagation**

Use only `precheckoutState`/`precheckoutDestination`; never accept a URL from
query/state. Preserve the state through links and navigation. Add the fixed
link only where the flow needs an explicit fallback (confirmed e-mail page).
Clear the intent on successful logout.

- [ ] **Step 3: Run auth-focused tests to green**

```bash
npx vitest run src/components/ClientPageLayout.test.jsx \
  src/pages/AccountLogin.test.jsx src/pages/AccountSignup.test.jsx \
  src/pages/VerifyEmail.test.jsx src/pages/VerifyEmailKey.test.jsx \
  src/pages/PasswordReset.test.jsx src/pages/PasswordResetKey.test.jsx \
  src/pages/GoogleReturn.test.jsx src/auth/AuthContext.test.jsx
```

Expected: green, and existing `/account` destinations preserved.

- [ ] **Step 4: Report uncommitted**

No commit.

---

### Task 7: Full gates and browser evidence

**Files:**
- Create (outside repo): `/tmp/opencode/fase5_browser_settings.py`
- Create (outside repo): `/tmp/opencode/run_browser_fase5.py`
- Create (outside repo): `/tmp/opencode/seed_fase5.py`
- Create (outside repo): `/tmp/opencode/browser/fase5.js`
- Evidence: `/tmp/opencode/fase5-*.png`, `/tmp/opencode/browser-fase5.log`

**Interfaces:**
- Real Django API + isolated PostgreSQL `faca_fase5`/`test_faca_fase5`.
- Only ViaCEP, e-mail delivery and (if exercised) Google are boundary shims.

- [ ] **Step 1: Run frontend gates**

```bash
cd web
npm test
npm run lint
npm run build
```

Record exits, test counts and warning counts. Expected: 0 test failures, 0 lint
errors, build exit 0.

- [ ] **Step 2: Run backend gates**

```bash
cd api
python manage.py test clients accounts --noinput --keepdb
python manage.py check
python manage.py makemigrations --check --dry-run
```

Record exits and counts; no timeout/skip counted as success.

- [ ] **Step 3: Prepare isolated browser environment**

Create `faca_fase5` database if absent, run migrations with explicit settings,
and seed:

- verified customer with complete PF/PJ profile and 21+ addresses;
- a second account/address for ownership checks;
- a new signup for the e-mail-confirmation flow.

Use a file-based e-mail backend and parse the confirmation link. Monkeypatch
only `clients.postal_codes._fetch_provider` for ViaCEP behavior.

- [ ] **Step 4: Run browser scenarios**

In `/tmp/opencode/browser/fase5.js`:

- cart → login → complete customer → select page 2 → review;
- direct pre-checkout → login → resume;
- new signup → confirmation in a new context → login → explicit resume →
  profile → manual address with ViaCEP 503 → save → review;
- reload `/pre-checkout` and assert no PII in `localStorage`/`sessionStorage`
  or address ID in the URL;
- inspect DB: no order/payment/reservation tables or rows; only expected
  profile/address writes.

Capture screenshots and console/network counters. Assert no “Pagar”/
“Finalizar compra” action exists.

- [ ] **Step 5: Final report**

Report changed files, routes/contract, test commands/counts/exits, browser
evidence, HEAD/status before/after, and known limits. Leave all changes
uncommitted; do not push.
