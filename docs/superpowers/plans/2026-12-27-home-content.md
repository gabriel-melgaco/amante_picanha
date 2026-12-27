# Textos da página inicial editáveis — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permitir que um administrador edite no painel os 39 textos de apresentação da página inicial (capítulos, destaques, encomenda, rodapé e links das redes sociais), persistidos no servidor e exibidos na home com os textos atuais como padrão.

**Architecture:** Novo app Django `content` com modelo singleton `HomeContent` (campos fixos, versão otimista e lock transacional), API pública de leitura `/api/content/home/` e API administrativa `GET/PATCH /api/management/content/home/`. No frontend, metadados em `web/src/lib/homeContent.js` alimentam validador/cliente, hook e formulário; a home consome o conteúdo com fallback para `DEFAULT_HOME_CONTENT` e há uma nova página `/management/home` ligada à sidebar.

**Tech Stack:** Django 5.2, PostgreSQL, React 19, Vite, Vitest + Testing Library, CSS existente.

**Spec:** `docs/superpowers/specs/2026-12-27-home-content-design.md`

## Global Constraints

- Os 39 campos, nomes, padrões e limites são exatamente os da tabela do spec; nenhum campo novo sem atualizar spec e testes.
- Textos obrigatórios, aparados nas pontas, sem caracteres de controle U+0000–U+001F/U+007F (sem quebras de linha); URLs somente `https://` (host, sem usuário/senha, porta válida); e-mail válido (máx. 254). Sem HTML/Markdown.
- `GET` nunca cria registro; primeiro `PATCH` cria `pk=1`; `version` começa em 0 e incrementa 1 por `PATCH` bem-sucedido.
- `PATCH` é parcial, exige `expected_version`, valida tudo antes de gravar, é tudo-ou-nada em `transaction.atomic` e retorna 409 `home_content_conflict` com detalhe `Os textos mudaram em outra sessão. Recarregue antes de salvar.` quando a versão diverge.
- Endpoints exatos: `GET /api/content/home/` e `GET,PATCH /api/management/content/home/`; API administrativa exige `admin_user_or_error`; respostas usam `private_json`; erros de CSRF em `/api/management/content/` retornam 403 JSON `csrf_failed` via `api/clients/csrf.py`.
- Corpo JSON máximo do `PATCH`: 16384 bytes (constante local, sem variável de ambiente nova).
- Não adicionar dependências; não alterar `.env`; não tocar preço, checkout, pagamentos, pedidos, frete, categorias, anúncios ou produtos; sem deploy/restart/migração no banco ativo.
- Testes backend usam somente PostgreSQL isolado (`/tmp/opencode/amante_pg`, `127.0.0.1:55432`, usuário `postgres`, banco `amante_picanha`, venv `/tmp/opencode/amante_venv`). Se o cluster estiver parado: `/usr/lib/postgresql/16/bin/pg_ctl -D /tmp/opencode/amante_pg -l /tmp/opencode/pg.log -o "-p 55432 -k /tmp/opencode -c listen_addresses=127.0.0.1" start`. Prefixo dos comandos em `api/`: `POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py`.
- Código/comentários em inglês; interface, mensagens e documentação em português. Reutilizar classes/componentes existentes; adicionar CSS só onde necessário.
- Commits locais por tarefa; push somente se o usuário pedir. Incluir `docs/superpowers/specs/2026-12-27-home-content-design.md` e este plano no commit da Task 1.

## Review Focus

- Texto com espaços nas pontas é aparado; vazio/só espaços, quebra de linha ou caractere de controle é recusado sem gravar nada — testes em Task 1 (`test_update_rejects_invalid_fields_atomically`) e Task 2.
- Corrida no primeiro `PATCH` e versão desatualizada: só uma gravação vence, a outra recebe 409 sem sobrescrever — testes em Task 1 (`test_concurrent_initial_updates_only_one_wins`, `test_update_conflict_does_not_overwrite`) e Task 2.
- URL insegura (`javascript:`, `http://`, `user:pass@`) e e-mail inválido são recusados no servidor e no validador do cliente, então nenhum `href`/`mailto` recebe valor inválido — testes em Tasks 1, 2 e 3.
- Falha, 401 ou resposta inválida da API pública mantém os padrões ou o último conteúdo carregado na home, nunca conteúdo parcial ou tela vazia — testes em Task 3 (`useHomeContent.test.js`) e Task 4 (`App.test.jsx`).
- Conflito 409 ou resultado incerto (rede/timeout/5xx) ao salvar no painel não descarta/sobrescreve em silêncio: mostra aviso e recarrega o conteúdo do servidor — testes em Task 5.

---

### Task 1: App `content`, modelo `HomeContent` e serviço versionado

**Files:**
- Create: `api/content/__init__.py`, `api/content/apps.py`, `api/content/models.py`, `api/content/services.py`
- Create: `api/content/migrations/__init__.py`, `api/content/migrations/0001_initial.py`
- Create: `api/content/tests/__init__.py`, `api/content/tests/test_home_content.py`
- Modify: `api/config/settings.py` (adicionar `'content'` em `INSTALLED_APPS`)
- Add docs no commit: `docs/superpowers/specs/2026-12-27-home-content-design.md`, `docs/superpowers/plans/2026-12-27-home-content.md`

**Interfaces:**
- Produces (em `api/content/services.py`):
  - `EDITABLE_FIELDS: tuple[str, ...]` — os 39 nomes na ordem do spec.
  - `class HomeContentValidationError(Exception)` com `.fields: dict[str, list[str]]`.
  - `class HomeContentConflict(Exception)` com `.code = "home_content_conflict"` e `.detail = "Os textos mudaram em outra sessão. Recarregue antes de salvar."`.
  - `get_home_content() -> HomeContent` — retorna a linha `pk=1` ou `HomeContent(pk=1)` não salvo com padrões; nunca grava.
  - `update_home_content(changes: dict, expected_version) -> HomeContent` — valida, trava, cria/atualiza `pk=1`, incrementa `version`, retorna a instância salva.

- [ ] **Step 1: Escrever os testes falhando do modelo/serviço**

Em `api/content/tests/test_home_content.py`, importar `HomeContent` e serviços; usar `django.test.TestCase` e `TransactionTestCase` para concorrência. Testes:
- `test_home_content_model_defaults_match_spec`: `HomeContent()` tem os 39 campos de `EDITABLE_FIELDS` com os valores exatos da tabela do spec, `version == 0`.
- `test_get_home_content_returns_defaults_without_writing`: `get_home_content()` devolve `pk=1`, `version=0`, `updated_at is None` e `HomeContent.objects.count() == 0`.
- `test_update_home_content_partial_trims_and_increments_version`: com `expected_version=0`, envia `{"hero_eyebrow": "  Novo topo  ", "footer_email": "  novo@example.com "}`; confere linha `pk=1`, textos aparados, campos não enviados nos padrões, `version == 1`, `updated_at` preenchido; segundo update com `expected_version=1` gera `version == 2`.
- `test_update_rejects_invalid_fields_atomically`: casos (cada um junto de `"hero_eyebrow": "Válido"` para provar atomicidade): valor não-string `123`; `"   "`; `x * (limite + 1)`; `"Linha\nquebrada"`; `"abc\x00"`; URLs `"http://example.com"`, `"https://user:pass@example.com/"`, `"javascript:alert(1)"`, `"https://example.com/\n"`, `"https://"`; e-mail `"sem-arroba"`. Cada caso levanta `HomeContentValidationError` com o campo em `.fields` e não cria/altera linha nem versão. Também aceita `"https://example.com/path?x=1&y=2"` e `"  https://example.com/  "` (aparado).
- `test_update_rejects_unknown_and_empty_changes`: `{"desconhecido": "x"}` e `{}` levantam `HomeContentValidationError` com `"non_field_errors"`; `expected_version` ausente/inválido (`True`, `"0"`, `-1`, `2**31`) levanta erro em `"expected_version"`; nada é gravado.
- `test_update_conflict_does_not_overwrite`: após update com versão 0 → 1, novo update com `expected_version=0` levanta `HomeContentConflict`; texto e versão persistidos continuam os do vencedor.
- `test_concurrent_initial_updates_only_one_wins` (`TransactionTestCase`): duas threads com `Barrier` chamam `update_home_content({"hero_eyebrow": ...}, 0)` em `HomeContent` vazio; exatamente uma retorna sucesso (`version == 1`) e a outra levanta `HomeContentConflict`; existe uma única linha `pk=1`. Fechar conexões antigas dentro das threads.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd api && POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py test content.tests.test_home_content --noinput -v 2`
Expected: FAIL por `ModuleNotFoundError: No module named 'content'` / modelos ausentes.

- [ ] **Step 3: Implementar app, modelo, migração e serviço**

- `models.py`: `HomeContent` com os 39 campos (padrões e limites do spec; `CharField(max_length=limite)` para curtos/URL/e-mail e `TextField()` para `cut_body`, `cup_identity_body`, `profile_body`, `cup_set_body`, `grip_body`, `footer_about_suffix`), `version = PositiveIntegerField(default=0)`, `created_at`, `updated_at`.
- `services.py`: constantes de limites/tipos (`URL_FIELDS`, `EMAIL_FIELDS`, `EDITABLE_FIELDS`); lock com `pg_advisory_xact_lock(0x484F4D45)` no PostgreSQL e fallback `select_for_update()`; `transaction.atomic`; mensagens exatas `Deve ser um texto.`, `Este campo é obrigatório.`, `Texto muito longo.`, `Caracteres inválidos.`, `Informe uma URL https válida.`, `Informe um e-mail válido.`, `Campo desconhecido.`, `Nenhum campo para atualizar.`, `Informe uma versão válida.`. Validar todos os campos enviados e levantar uma única `HomeContentValidationError` com todos os erros. `expected_version` antes das mudanças; conflito após o lock/criação.
- `apps.py`: `ContentConfig` com `name = "content"` e `default_auto_field = "django.db.models.BigAutoField"`.
- Rodar `makemigrations content` com o mesmo prefixo/env do Step 2 para gerar `0001_initial.py` (somente `CreateModel`).

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: o mesmo comando do Step 2.
Expected: PASS (todos os testes da classe).

- [ ] **Step 5: Commit local**

```bash
git add api/content api/config/settings.py docs/superpowers/specs/2026-12-27-home-content-design.md docs/superpowers/plans/2026-12-27-home-content.md
git commit -m "Adiciona modelo e serviço de conteúdo da página inicial"
```

---

### Task 2: API pública/administrativa, CSRF e rotas

**Files:**
- Create: `api/content/http.py`, `api/content/views.py`, `api/content/urls.py`, `api/content/management_urls.py`
- Modify: `api/config/urls.py`, `api/clients/csrf.py`, `api/content/tests/test_home_content.py`

**Interfaces:**
- Produces:
  - `parse_json_object(request) -> tuple[dict|None, HttpResponse|None]` (limite 16384; 415 `unsupported_media_type`, 400 `invalid_json`/`invalid_payload`, 413 `payload_too_large`).
  - `error_response(status, code, detail, fields=None)`, `field_error_response(fields)` via `private_json`.
  - `serialize_home_content(content) -> dict` (só os 39 campos, ordem do spec) e `serialize_management_home_content(content) -> dict` (39 + `version` + `updated_at` ISO ou `None`).
  - `PublicHomeContentView` (GET) e `ManagementHomeContentView` (GET/PATCH), montadas em `/api/content/home/` e `/api/management/content/home/`.

- [ ] **Step 1: Escrever os testes falhando da API**

Adicionar `HomeContentAPITests(APITestCase)` (importar `from accounts.tests.utils import APITestCase`) em `api/content/tests/test_home_content.py`, com helpers `create_admin`, `patch_json` (CSRF token de `self.csrf_token()`); URLs:
- `test_public_endpoint_returns_defaults_and_updates_without_caching`: `GET /api/content/home/` 200 com chaves exatas dos 39 campos, defaults do spec, sem criar linha, `assert_no_store` + `Vary` contém `Cookie`; `POST` → 405 JSON `method_not_allowed`; após `update_home_content`, o GET reflete o novo texto.
- `test_management_auth_gate`: `GET`/`PATCH` anônimos → 401 `authentication_required`; usuário verificado sem grupo → 403 `admin_access_denied`; não verificado → 403 `email_verification_required`; inativo → 403 `account_inactive`; admin → `GET` 200 com `content` contendo 39 campos + `version: 0` + `updated_at: None`, sem criar linha e com `assert_no_store`.
- `test_patch_updates_partially_and_enforces_version`: admin `PATCH` com `{"expected_version": 0, "hero_eyebrow": "  Novo topo  "}` → 200, `hero_eyebrow` aparado, `version: 1`, `updated_at` string ISO, demais campos inalterados; `PATCH` com `expected_version: 0` → 409 `home_content_conflict` com detalhe exato do spec e sem sobrescrever; novo `PATCH` com `expected_version: 1` e `footer_email` → 200, `version: 2`.
- `test_patch_validation_and_expected_version_errors`: corpo sem `expected_version` → 400 `fields.expected_version == ["Informe a versão atual."]`; `expected_version` `true`/`-1`/`"0"` → 400 `validation_error` em `expected_version`; campo desconhecido e só `expected_version` → 400 `non_field_errors`; texto vazio/longo/com quebra de linha, URL inválida e e-mail inválido → 400 `validation_error` com o campo em `fields`; `HomeContent.objects.count() == 0` em todos.
- `test_patch_rejects_bad_body_and_csrf`: JSON malformado → 400 `invalid_json`; array JSON → 400 `invalid_payload`; `content_type="text/plain"` → 415 `unsupported_media_type`; corpo JSON > 16384 bytes → 413 `payload_too_large`; `PUT` admin → 405 `method_not_allowed`; `PATCH` admin sem `X-CSRFToken` → 403 `{"code": "csrf_failed", ...}`; com token do helper → 200.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd api && POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py test content.tests.test_home_content.HomeContentAPITests --noinput -v 2`
Expected: FAIL (URLs 404/imports ausentes).

- [ ] **Step 3: Implementar HTTP, views, rotas e CSRF JSON**

- `http.py`: copiar o padrão de `api/shipping/http.py` (parse JSON com limite fixo `16384`, erros, serializadores).
- `views.py`: dispatch de `PublicHomeContentView` devolve 405 JSON para método ≠ GET; `ManagementHomeContentView.dispatch` chama `admin_user_or_error` primeiro, depois 405 JSON; `PATCH`: `parse_json_object`, exigir `expected_version`, chamar `update_home_content`, mapear `HomeContentValidationError` → `field_error_response(exc.fields)` e `HomeContentConflict` → `error_response(409, exc.code, exc.detail)`; sucesso devolve `private_json({"content": serialize_management_home_content(content)})`.
- `urls.py`: `app_name = "content"`, `path("home/", views.PublicHomeContentView.as_view(), name="home")`; `management_urls.py`: `app_name = "content_management"`, mesmo padrão para `ManagementHomeContentView`.
- `api/config/urls.py`: `path('api/content/', include('content.urls'))` e `path('api/management/content/', include('content.management_urls'))`.
- `api/clients/csrf.py`: incluir `/api/management/content` e `/api/management/content/...` na condição que responde com `management_error_response(403, "csrf_failed", "Falha de verificação CSRF.")`.

- [ ] **Step 4: Rodar testes da app e confirmar sucesso**

Run: `cd api && POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py test content --noinput -v 2`
Expected: PASS (serviço + API).

- [ ] **Step 5: Commit local**

```bash
git add api/content api/config/urls.py api/clients/csrf.py
git commit -m "Expõe conteúdo da página inicial em APIs pública e administrativa"
```

---

### Task 3: Metadados/padrões, cliente API e hook no frontend

**Files:**
- Create: `web/src/lib/homeContent.js`, `web/src/api/homeContent.js`, `web/src/hooks/useHomeContent.js`
- Create: `web/src/api/homeContent.test.js`, `web/src/hooks/useHomeContent.test.js`

**Interfaces:**
- Produces em `web/src/lib/homeContent.js`:
  - `HOME_CONTENT_FIELDS: Array<{ key: string, label: string, section: string, kind: 'text'|'textarea'|'url'|'email', maxLength: number, defaultValue: string }>` na ordem do spec; `section` em `Topo e capítulos`, `Destaques e catálogo`, `Encomenda personalizada`, `Rodapé`, `Redes sociais`; `kind='textarea'` só para os cinco `*_body` e `footer_about_suffix`; `kind='url'` para as 6 URLs (`custom_order_url`, `footer_about_url`, `footer_whatsapp_url`, `social_*_url`); `kind='email'` para `footer_email`; restante `text`; rótulos em português claros e únicos.
  - `HOME_CONTENT_KEYS: string[]`, `DEFAULT_HOME_CONTENT: Record<string,string>` (derivado dos metadados).
- Produces em `web/src/api/homeContent.js`:
  - `ENDPOINTS = { publicContent: '/api/content/home/', managementContent: '/api/management/content/home/' }`.
  - `fetchHomeContent({ signal } = {}) -> Promise<{kind:'ok', status:number, content: object} | Failure>`; conteúdo público validado com chaves exatas dos 39 campos e regras de metadados.
  - `fetchManagedHomeContent({ signal } = {}) -> Promise<Result>`; `updateManagedHomeContent(payload, { signal } = {}) -> Promise<Result>`; `content` gerenciado tem chaves exatas dos 39 campos + `version` (inteiro 0..2147483647) + `updated_at` (`null` ou ISO).
  - `Failure` tem `kind` entre `aborted|timeout|network|anonymous|verification_required|inactive|denied|csrf|forbidden|validation|invalid|method|version_conflict|conflict|payload_too_large|unsupported_media_type|uncertain|http|invalid_response`, com `status`; `400` com `fields` → `validation`; `409` com `code === 'home_content_conflict'` → `version_conflict`; 5xx → `uncertain`; `response.ok` inválido → `invalid_response`. `update` usa `ensureCsrfToken` e envia `PATCH` JSON com `X-CSRFToken`.
- Produces em `web/src/hooks/useHomeContent.js`:
  - `useHomeContent(refreshKey: 'home'|null) -> { content: Record<string,string>, status: 'idle'|'loading'|'success'|'error' }`; estado inicial `DEFAULT_HOME_CONTENT`; busca apenas quando `refreshKey === 'home'`, aborta em mudança/desmonte; em sucesso usa o conteúdo validado; em falha mantém o `content` atual e marca `status: 'error'`.

- [ ] **Step 1: Escrever os testes falhando do cliente e do hook**

`web/src/api/homeContent.test.js` (usar `vi.stubGlobal('fetch', fetchMock)`, `resetAuthApiForTests` de `./accounts.js`, `afterEach` limpando env/globals):
- `fetchHomeContent` chama `/api/content/home/` com GET e devolve `{kind:'ok', content}` quando o payload público é válido.
- Rejeita como `invalid_response`: chave faltando, chave extra, valor não-string, texto vazio/só espaços, caractere de controle, texto acima do limite, URL `http://`, URL `javascript:alert(1)`, URL com `user:pass@`, e-mail inválido.
- Mapeia falhas: 401 → `anonymous`, 403 `csrf_failed` → `csrf`, 409 `home_content_conflict` → `version_conflict`, 500 → `uncertain`, erro de rede → `network`, timeout → `timeout`.
- `fetchManagedHomeContent` aceita `{version: 0, updated_at: null}` e `{version: 2, updated_at: '2026-12-27T15:00:00+00:00'}`; rejeita `version` negativo/não inteiro, `updated_at` inválido, chaves extras/faltando.
- `updateManagedHomeContent({expected_version: 0, hero_eyebrow: 'Novo'})` busca CSRF em `/api/accounts/csrf/`, envia `PATCH` em `/api/management/content/home/` com `X-CSRFToken` e corpo JSON preservando `expected_version` e campos, e devolve `content` da resposta.
- `updateManagedHomeContent` mapeia 409 `home_content_conflict` → `{kind:'version_conflict'}`; 400 com `fields` → `{kind:'validation', fields}`; resposta 200 inválida → `invalid_response`.

`web/src/hooks/useHomeContent.test.js` (`vi.mock('../api/homeContent.js', ...)`, `renderHook`/`act`/`waitFor` de `@testing-library/react`):
- `refreshKey=null` não chama `fetchHomeContent` e devolve `DEFAULT_HOME_CONTENT` com `status='idle'`.
- `refreshKey='home'` com sucesso atualiza `content` e `status='success'`.
- Falha após um sucesso mantém o último `content` carregado (não volta ao padrão) e `status='error'`.
- Trocar de `'home'` para `null` e de volta para `'home'` refaz a leitura; desmontar aborta o `signal` passado.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/api/homeContent.test.js src/hooks/useHomeContent.test.js`
Expected: FAIL (módulos ausentes).

- [ ] **Step 3: Implementar metadados, cliente e hook**

- Copiar os 39 campos/padrões/limites do spec para `HOME_CONTENT_FIELDS`; gerar `DEFAULT_HOME_CONTENT`/`HOME_CONTENT_KEYS` a partir dele.
- Em `homeContent.js` (API), implementar validação estrita com as mesmas regras do servidor, `fieldsOf`/`hasExactKeys`/mapeamento de erros no padrão de `web/src/api/managementShipping.js`, e `mutate` com `ensureCsrfToken`. `ensureCsrfToken` falhando retorna o erro do helper; `requestJson` sem resposta OK usa `failure`; resposta OK inválida retorna `invalid_response`.
- Implementar `useHomeContent` com `useEffect` dependente de `refreshKey`, `AbortController` e cleanup.

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/api/homeContent.test.js src/hooks/useHomeContent.test.js`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/lib/homeContent.js web/src/api/homeContent.js web/src/hooks/useHomeContent.js web/src/api/homeContent.test.js web/src/hooks/useHomeContent.test.js
git commit -m "Adiciona cliente e padrões do conteúdo da página inicial"
```

---

### Task 4: Home pública usando os textos editáveis

**Files:**
- Modify: `web/src/App.jsx`, `web/src/pages/HomePage.jsx`
- Modify: `web/src/components/Chapters.jsx`, `web/src/components/Socials.jsx`, `web/src/components/Catalog.jsx`, `web/src/components/Footer.jsx`, `web/src/components/Collection.jsx`
- Modify: `web/src/pages/HomePage.test.jsx`, `web/src/App.test.jsx`, `web/src/components/ListingCatalog.test.jsx`

**Interfaces:**
- Consumes: `useHomeContent`, `DEFAULT_HOME_CONTENT` e os 39 campos.
- Produces:
  - `App` chama `useHomeContent(normalizedPath === '/' ? 'home' : null)` e passa `homeContent` a `HomePage`.
  - `HomePage({ ..., homeContent = DEFAULT_HOME_CONTENT })` usa `homeContent.featured_title` em Destaques e passa `content={homeContent}` a `Chapters`, `Socials`, `Catalog` e à `Collection` de Destaques.
  - `Chapters({ content = DEFAULT_HOME_CONTENT })`, `Socials({ content = DEFAULT_HOME_CONTENT })`, `Collection({ ..., content = DEFAULT_HOME_CONTENT })`, `Catalog({ ..., content = DEFAULT_HOME_CONTENT })`, `Footer({ content = DEFAULT_HOME_CONTENT })`.

- [ ] **Step 1: Escrever os testes falhando da home**

- `HomePage.test.jsx`: teste `renderiza os textos customizados da home` com produto `listing: true, featured: true` e `homeContent={{...DEFAULT_HOME_CONTENT, hero_eyebrow:'Topo novo', hero_title_line1:'Linha 1', hero_title_line2:'Linha 2', cut_title:'Título do corte', scroll_cue:'Desça', featured_title:'Selecionados', collection_note:'Nota nova', custom_order_title:'Título CTA', custom_order_body:'Texto CTA', custom_order_cta_label:'Botão CTA', custom_order_url:'https://example.com/pedido', footer_brand:'© Loja', footer_document:'CNPJ 00', footer_about_prefix:'Sobre', footer_about_link_label:'Site', footer_about_url:'https://example.com', footer_about_suffix:'. Fim', footer_contact_prefix:'Fale', footer_whatsapp_label:'Zap', footer_whatsapp_url:'https://wa.example/1', footer_contact_email_prefix:'ou', footer_email:'loja@example.com', social_instagram_url:'https://instagram.example/a', social_facebook_url:'https://facebook.example/a', social_whatsapp_url:'https://wa.example/2' }}`; assert textos renderizados, `Featured` h2, nota da coleção, link CTA com `href`, links sociais com `href`, links do rodapé (`href` e `mailto:loja@example.com`) e textos do rodapé.
- `HomePage.test.jsx`: teste sem `homeContent` mantém os textos atuais (ex.: `Acessórios personalizados`, `O fio da lâmina.`, `Destaques`, `Encomendar faca personalizada`, `© Amante da Picanha`).
- `ListingCatalog.test.jsx`: `Collection` com `content={{...DEFAULT_HOME_CONTENT, collection_note:'Nota personalizada.'}}` mostra a nota customizada; o teste existente sem prop continua mostrando `Preços e disponibilidade sujeitos a confirmação.`.
- `App.test.jsx`: mockar `/api/content/home/` retornando `{content: {...DEFAULT_HOME_CONTENT, hero_eyebrow:'Topo editado', footer_brand:'© Loja Editada'}}`; `renderApp('/')` e `await screen.findByText('Topo editado')` + `© Loja Editada` (o footer aparece após categorias/produtos em mock). Teste de falha: mock respondendo 500/401 para `/api/content/home/` mantém `Amante da Picanha` e `Acessórios personalizados` visíveis.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/pages/HomePage.test.jsx src/App.test.jsx src/components/ListingCatalog.test.jsx`
Expected: FAIL (prop/`homeContent` não usados; textos fixos).

- [ ] **Step 3: Implementar o consumo do conteúdo**

- `HomePage`: usar `homeContent.featured_title` no título de Destaques (slug `destaques` inalterado) e repassar `content` a `Chapters`, `Socials`, `Catalog` e `Collection`.
- `Chapters`: hero `hero_eyebrow`; `<h1>{content.hero_title_line1}<br />{content.hero_title_line2}</h1>`; cada capítulo com seus `*_eyebrow`/`*_title`/`*_body`; botão com `content.scroll_cue`; manter classes, `data-c`, `data-cup`, `aria-hidden` e SVG.
- `Socials`: manter grupo/ícones/alt; `href` de cada rede vem de `content.social_*_url`.
- `Collection`: nota = `products.some(p => p.listing) ? content.collection_note : 'Catálogo demonstrativo · Preços ilustrativos'`.
- `Catalog`: passar `content` às `Collection` e ao `Footer`; seção de encomenda usa `custom_order_title`, `custom_order_body`, `custom_order_cta_label` e `href={content.custom_order_url}` (remover URL/encode hardcoded).
- `Footer`: renderização exata do spec (`<strong>{footer_brand}</strong> · {footer_document}`, parágrafo com prefixo/link/sufixo, parágrafo de contato com prefixo, link WhatsApp, prefixo de e-mail, link `mailto:{footer_email}` e ponto final).
- `App.jsx`: chamar `useHomeContent` e passar `homeContent` para `HomePage`.

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/pages/HomePage.test.jsx src/App.test.jsx src/components/ListingCatalog.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/App.jsx web/src/pages/HomePage.jsx web/src/components/Chapters.jsx web/src/components/Socials.jsx web/src/components/Catalog.jsx web/src/components/Footer.jsx web/src/components/Collection.jsx web/src/pages/HomePage.test.jsx web/src/App.test.jsx web/src/components/ListingCatalog.test.jsx
git commit -m "Usa textos editáveis na página inicial"
```

---

### Task 5: Página administrativa “Página inicial” e integração do painel

**Files:**
- Create: `web/src/pages/ManagementHomeContent.jsx`, `web/src/pages/ManagementHomeContent.test.jsx`
- Modify: `web/src/components/AdminLayout.jsx`, `web/src/pages/Management.jsx`, `web/src/App.jsx`, `web/src/styles.css`
- Modify: `web/src/pages/Management.test.jsx`, `web/src/App.test.jsx`

**Interfaces:**
- Consumes: `fetchManagedHomeContent`, `updateManagedHomeContent`, `HOME_CONTENT_FIELDS`, `FormField`, `AuthAlert`, `adminErrorMessage`, `firstFieldError`, `fieldText`, `useAuth`.
- Produces:
  - Rota `/management/home` em `App.jsx`; em `Management.jsx`, `showHome = normalizedPath === '/management/home'`, seção `'home'` e `<ManagementHomeContent key={accessKey} />`.
  - Link “Página inicial” em `AdminLayout` no grupo “Catálogo” (depois de “Anúncios”), ícone inline próprio com `aria-hidden="true"`, `to="/management/home"`, `aria-current="page"` quando `section === 'home'`.
  - `ManagementHomeContent` (export default, sem props): heading `Página inicial`; ids de campo `home-content-${key}`; seções na ordem de `HOME_CONTENT_FIELDS`; botão `Salvar textos`/`Salvando…`; estados/mensagens exatas:
    - carregando: `Carregando textos…` (`role="status"`);
    - erro de carga: `Não foi possível carregar os textos da página inicial.` + botão `Tentar de novo`;
    - sucesso ao salvar: `Textos da página inicial salvos.`;
    - conflito 409: `Os textos mudaram em outra sessão. Recarregue antes de salvar.` e recarrega conteúdo;
    - incerto (`network`, `timeout`, `uncertain`): `Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.` e recarrega conteúdo;
    - validação 400: erros por campo em `FormField` + resumo `firstFieldError(fields)?.text ?? 'Dados inválidos.'`;
    - outros erros: `adminErrorMessage(kind)` para 401/403 e `Não foi possível salvar os textos da página inicial.` como fallback;
    - 401 na carga chama `refresh({ quiet: true })`;
    - `PATCH` envia `expected_version: form.version` + os 39 campos atuais (sem `updated_at`), botão desabilitado durante o envio.

- [ ] **Step 1: Escrever os testes falhando da página administrativa**

`web/src/pages/ManagementHomeContent.test.jsx` (mock `../auth/useAuth.js` com `refreshMock`, mock `../api/homeContent.js`; helper `content(overrides)` = `{...DEFAULT_HOME_CONTENT, version: 0, updated_at: null, ...overrides}`, resposta `{kind:'ok', status:200, content: ...}`):
- carrega e mostra campos com os valores do servidor, headings das 5 seções e versão; erros de carga (`{kind:'network'}`) mostram alerta e `Tentar de novo` refaz a busca até renderizar o formulário; `anonymous` na carga chama `refreshMock({quiet:true})`.
- editar `#home-content-hero_eyebrow` e `#home-content-footer_email` e clicar `Salvar textos` envia `expected_version: 0` + os 39 campos (incluindo os editados); resposta ok com `version: 1` atualiza o formulário e mostra `Textos da página inicial salvos.`; botão fica `Salvando…`/desabilitado enquanto pendente.
- validação 400 com `fields: {footer_email: ['Informe um e-mail válido.'], non_field_errors: ['Erro geral']}` mostra o erro no campo `#home-content-footer_email` (`aria-invalid="true"` e texto), resumo e não mostra sucesso.
- conflito 409 `{kind:'version_conflict'}` mostra a mensagem de conflito e recarrega (`fetchManagedHomeContent` chamado 2x), exibindo o valor novo do servidor no campo.
- resultado incerto `{kind:'uncertain'}` mostra a mensagem de incerteza e recarrega o conteúdo (2 chamadas de busca).
- API retornando `validation` com sucesso posterior limpa erros; 403 `denied` mostra `Acesso administrativo negado.`.

Em `web/src/pages/Management.test.jsx`: mockar `../api/homeContent.js` (`fetchManagedHomeContent`, `updateManagedHomeContent`), incluir rota `/management/home` no helper `page()`, default `fetchManagedHomeContent.mockResolvedValue({kind:'ok', status:200, content: {...DEFAULT_HOME_CONTENT, version:0, updated_at:null}})`, e teste: admin em `/management/home` vê link `Página inicial` com `href="/management/home"` e `aria-current="page"`, heading `Página inicial` e API chamada 1x.

Em `web/src/App.test.jsx`: adicionar teste de redirecionamento anônimo de `/management/home` para o login, como os outros `/management/*`.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/pages/ManagementHomeContent.test.jsx src/pages/Management.test.jsx src/App.test.jsx`
Expected: FAIL (página/rota/link ausentes).

- [ ] **Step 3: Implementar página, rota, sidebar e CSS**

- `ManagementHomeContent.jsx`: carregar no mount/`reloadKey` com `AbortController` e `mounted` ref; estado `form` (39 campos + `version`) e `phase`; renderizar loading/erro/form; agrupar `HOME_CONTENT_FIELDS` por `section`; `FormField` com `id={`home-content-${field.key}`}`, `label`, `value`, `maxLength`, `as={field.kind === 'textarea' ? 'textarea' : 'input'}`, `type` url/email/text, `rows={3}` em textarea, `error={fieldErrors[field.key]}`, `hint` opcional para URLs “Somente https://”; `noValidate` no form; no submit chamar `updateManagedHomeContent(payload, {signal})` com try/catch para rede; tratar `ok`/`validation`/`version_conflict`/incerto/outros conforme Interfaces; em conflito/incerto incrementar `reloadKey`; limpar `saveError`/`saveNotice`/`fieldErrors` no início do envio e ao iniciar carga manter mensagens; exibir `Versão {form.version}`.
- `Management.jsx`/`App.jsx`: adicionar `showHomeContent`, seção `'home'` e rota; manter `key={accessKey}`.
- `AdminLayout.jsx`: ícone de página/texto e link “Página inicial” em “Catálogo” após “Anúncios”.
- `styles.css`: `.home-content-form` em grid com `gap`, `fieldset` sem borda e `legend` destacado; reutilizar `.field`, `.field-row`, `.account-form`, `.account-actions`, `.account-submit`.

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/pages/ManagementHomeContent.test.jsx src/pages/Management.test.jsx src/App.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/pages/ManagementHomeContent.jsx web/src/pages/ManagementHomeContent.test.jsx web/src/components/AdminLayout.jsx web/src/pages/Management.jsx web/src/App.jsx web/src/styles.css web/src/pages/Management.test.jsx web/src/App.test.jsx
git commit -m "Adiciona edição dos textos da página inicial no painel"
```

---

### Task 6: Verificação final e regressão

**Files:**
- Nenhum novo previsto; corrigir somente problemas encontrados.

- [ ] **Step 1: Verificar backend**

Run (em `api/`):
```bash
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py check
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py makemigrations --check --dry-run
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py test content accounts.tests.test_permissions --noinput -v 2
```
Expected: `System check identified no issues`; `No changes detected`; todos os testes PASS.

- [ ] **Step 2: Verificar web completo**

Run (em `web/`):
```bash
npm test
npm run lint
npm run build
```
Expected: todos os arquivos de teste PASS; lint sem erros (verificar se novos arquivos não introduziram warnings evitáveis); build concluído sem erro.

- [ ] **Step 3: Conferir estado final**

Run na raiz:
```bash
git status --short
git diff --check
git log --oneline -6
```
Expected: árvore limpa, sem erros de whitespace, 5 commits das tarefas + commits anteriores. Se houver correções, rodar os testes afetados e commitar com `Corrige verificação final do conteúdo da página inicial`.
