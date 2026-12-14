# Produtos admin: ordenação, filtros e ações em massa — plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ordenar por nome, filtrar por categoria/situação, ativar/desativar e duplicar produtos selecionados na página administrativa de Produtos.

**Architecture:** O backend de listagem ganha o parâmetro validado `ordering`. A página passa a manter filtros aplicados (texto, categoria, situação, ordenação) e um conjunto de IDs selecionados; as ações em massa reutilizam `updateProduct` por item e resumem sucesso/falha.

**Tech Stack:** Django 5.2, PostgreSQL, React 19, Vitest/Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-14-products-admin-filters-bulk-design.md`

## Global Constraints

- Ações em massa: ativar, desativar e duplicar o produto pai (nome + “ (cópia)”, descrição, categoria, situação). Sem excluir, copiar variantes/imagem/estoque ou editar variantes.
- Ordenação aceita apenas `name` (A-Z, padrão) e `-name` (Z-A); qualquer outro valor é `400` no campo `ordering`.
- Filtros só são aplicados ao enviar; mudar de página preserva os filtros.
- Seleção é descartada ao mudar página/filtros e ao terminar uma ação.
- Falha parcial nunca é reportada como sucesso total.
- Autorização administrativa e CSRF existentes permanecem.

## Review Focus

- Seleção de página 2 com filtros aplicados não vaza para outra página.
- Ação em massa com um erro no meio continua os demais e informa a parcial.
- Ordenação Z-A se aplica à paginação inteira, não só à página exibida.
- Ativar/desativar não altera saldo, preço, variantes nem imagem.
- Barra de ações fica indisponível enquanto o modal de edição está aberto.

---

### Task 1: Backend `ordering`

**Files:**
- Modify: `api/products/views.py`, `api/products/http.py`
- Test: `api/products/tests/test_api_products.py`

- [ ] **Step 1: Write failing tests** for default A-Z, `ordering=-name` across two pages, and invalid `ordering` → `400` with `fields.ordering`.
- [ ] **Step 2: Run `manage.py test products.tests.test_api_products` and verify failure.**
- [ ] **Step 3: Implement** validated `ordering` in `ManagementProductListView.get` and add it to `KNOWN_ERROR_FIELDS`.
- [ ] **Step 4: Run focused backend tests to green.**

### Task 2: Frontend filters and ordering

**Files:**
- Modify: `web/src/api/managementProducts.js`, `web/src/pages/ManagementProducts.jsx`, `web/src/styles.css`
- Test: `web/src/api/managementProducts.test.js`, `web/src/pages/ManagementProducts.test.jsx`

- [ ] **Step 1: Write failing tests** that `fetchProducts` sends `category`, `is_active` and `ordering`, and that the page applies category/status/order only after “Buscar”, clears them, and keeps them when paginating.
- [ ] **Step 2: Run focused Vitest and verify failure.**
- [ ] **Step 3: Implement** the extra filter fields and applied-filter state wired to the fetch effect.
- [ ] **Step 4: Run focused Vitest to green.**

### Task 3: Multi-selection, bulk activate/deactivate and duplicate

**Files:**
- Modify: `web/src/pages/ManagementProducts.jsx`, `web/src/styles.css`
- Test: `web/src/pages/ManagementProducts.test.jsx`

- [ ] **Step 1: Write failing tests** for per-row selection, select-all page, bulk deactivate/activate calling `updateProduct` with only `{is_active}`, clearing selection and reloading, partial failure summary, no selection leaking across pages, per-row duplicate and bulk duplicate calling `createProduct` with “ (cópia)” within 120 characters, and partial duplicate failure.
- [ ] **Step 2: Run focused Vitest and verify failure.**
- [ ] **Step 3: Implement** selection state, toolbar, sequential action loops, duplicate payload builder and summary alerts, disabled while modal/pending.
- [ ] **Step 4: Run focused Vitest to green.**

### Task 4: Final verification and delivery

- [ ] **Step 1: Run `manage.py test products --noinput` on the disposable PostgreSQL**, `npm test`, `npm run lint`, `npm run build`, `manage.py check`, `makemigrations --check --dry-run`.
- [ ] **Step 2: Inspect `git diff --check` and the final diff.**
- [ ] **Step 3: Wait for separate authorization before commit/push.**

## Self-review

- Spec coverage: ordering, filters, selection, bulk activate/deactivate, partial failure, clearing rules and backends are Tasks 1–3.
- Interfaces: `fetchProducts({ ordering })` consumed by the page; backend `ordering` accepted by list GET.
- Duplication reuses `createProduct`; no new duplication or deletion endpoints are included.
