# Produtos: CRUD, variantes e estoque — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: use `superpowers:executing-plans` (native, this session) or `superpowers:subagent-driven-development`. Steps use `- [ ]`.

**Goal:** app Django `products` + seção `/management/products` com produtos, variantes, SKUs, saldo por variante, ledger auditado e imagens privadas.

**Architecture:** views Django puras no padrão de `categories`; serviços transacionais; saldo materializado + ledger imutável; React com gate de identidade remontando a seção. Nenhuma rota pública de produto.

**Tech Stack:** Django 5.2, PostgreSQL 16/17, Pillow, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-13-products-admin-design.md`

## Global Constraints

- Base `d0e3534dfd0478d51966a582186c9551a3106d7a`; não commitar/push/deploy.
- Banco e storage descartáveis; nunca o banco ativo.
- Não alterar mocks, slugs, carrinho ou `/api/produtos/`.
- Toda escrita administrativa valida sessão + conta ativa + e-mail verificado + `access_admin_panel`; CSRF.
- Saldo nunca negativo; ledger nunca atualizado/apagado.
- Imagens: JPEG/PNG/WebP, 5 MB, 6000 px/lado, 24 MP, sem SVG/animação.
- Relatar contagens reais; não somar suítes.

## Review Focus

- Movimento repetido após timeout: mesma `operation_id` não pode duplicar.
- Duas saídas concorrentes: uma vence, a outra recebe 409.
- Categoria bloqueada em produto histórico: editar sem trocar funciona; trocar para bloqueada falha.
- Upload com extensão falsa/SVG: recusado sem gravar asset.
- Resposta atrasada de produto/variante não fecha o editor de outro contexto.

---

### Task 1: Modelos, migrations e gate compartilhado

**Files:**
- Create: `api/products/__init__.py`, `apps.py`, `models.py`, `migrations/__init__.py`, `migrations/0001_initial.py`
- Create: `api/accounts/admin_access.py`
- Modify: `api/accounts/permissions.py` (se necessário), `api/config/settings.py`, `api/categories/views.py`
- Test: `api/products/tests/__init__.py`, `test_models.py`

**Interfaces:**
- `admin_user_or_error(request) -> (User|None, JsonResponse|None)`
- `Product`, `Variant`, `StockMovement`, `ImageAsset` conforme spec.
- `normalize_sku(value) -> str` (em `services.py`, testado na Task 2).

- [ ] Escrever testes de modelo: saldo inicial 0, constraint de saldo, SKU único, movimento imutável, asset com no máximo um dono.
- [ ] Rodar e ver falhar por app ausente.
- [ ] Criar app/modelos/migration; adicionar `products` em `INSTALLED_APPS` e limites de imagem/JSON em settings.
- [ ] Extrair `_admin_user` de categories para `accounts.admin_access` e reusar; rodar testes de categories.
- [ ] `manage.py check` e `makemigrations --check --dry-run` em banco descartável.

### Task 2: Produto — serviço e API de lista/detalhe/criação/edição

**Files:**
- Create: `api/products/services.py`, `selectors.py`, `http.py`, `views.py`, `management_urls.py`
- Modify: `api/config/urls.py`
- Test: `api/products/tests/utils.py`, `test_services.py`, `test_api_products.py`

**Interfaces:**
- `create_product(*, name, description="", category, is_active=True) -> Product`
- `update_product(product_id, changes) -> Product`
- Rotas `/api/management/products/` e `/<id>/`.
- Erros `{code, detail, fields?}`; 400 validação, 404, 409 conflito.

- [ ] Testes de serviço: nome/descrição, categoria obrigatória/ativa, produto histórico em categoria bloqueada, troca para bloqueada.
- [ ] Testes de API: auth, CSRF, CRUD, busca, filtros, paginação, campo desconhecido, método não permitido.
- [ ] Implementar serviços/selectors/http/views/urls; serializar categoria e contagem de variantes sem N+1.
- [ ] Rodar testes focados.

### Task 3: Variantes — serviço e API aninhada

**Files:**
- Modify: `api/products/services.py`, `http.py`, `views.py`, `management_urls.py`
- Test: `api/products/tests/test_variants.py`

**Interfaces:**
- `normalize_sku`, `create_variant(product_id, ...)`, `update_variant(product_id, variant_id, changes)`
- `GET/PATCH /products/<id>/variants/<variant_id>/`, `POST /products/<id>/variants/`
- SKU normalizado único; variante de outro produto na rota é 404.

- [ ] Testes: normalização, unicidade/reuso de inativado, atributos flat, duas variantes independentes, saldo 0, rota cruzada.
- [ ] Implementar e rodar.

### Task 4: Estoque — serviço transacional, ledger e concorrência

**Files:**
- Modify: `api/products/services.py`, `http.py`, `views.py`, `management_urls.py`
- Test: `api/products/tests/test_stock.py`, `test_concurrency.py`

**Interfaces:**
- `record_movement(*, product_id, variant_id, movement_type, quantity=None, target_balance=None, reason, operator, operation_id) -> (StockMovement, created: bool)`
- `GET/POST /products/<id>/variants/<variant_id>/movements/` paginado.
- 409 `insufficient_stock`, 409 `operation_conflict`, replay 200.

- [ ] Testes: saldo zero, entrada, saída, ajuste, insuficiente, quantidade/motivo inválidos, ledger imutável, replay, payload divergente, paginação.
- [ ] Testes de concorrência real: duas saídas e mesmo `operation_id`.
- [ ] Implementar com `select_for_update` e constraint única; rodar.

### Task 5: Imagens — validação, storage privado e serving

**Files:**
- Create: `api/products/images.py`
- Modify: `api/products/http.py`, `views.py`, `management_urls.py`, `api/requirements.txt`
- Test: `api/products/tests/test_images.py`

**Interfaces:**
- `validate_image(uploaded) -> ImageInfo(format, content_type, width, height, bytes, sha256)`
- `POST/GET /products/<id>/image/` e `/variants/<variant_id>/image/`.
- 400 `invalid_image`, 413, 503 `storage_unavailable`, 404 `image_not_found`.

- [ ] Testes com Pillow: PNG/JPEG/WebP válidos, extensão falsa, SVG/HTML, dimensões/pixels excessivos, storage indisponível, substituição preserva chave antiga, GET anônimo 401, cross-product 404.
- [ ] Implementar validação/decode, save com chave UUID, asset + FK, FileResponse privado; adicionar Pillow.
- [ ] Rodar.

### Task 6: Cliente frontend e suporte a multipart

**Files:**
- Create: `web/src/api/managementProducts.js`, `web/src/api/managementProducts.test.js`
- Modify: `web/src/api/accounts.js`, `web/src/api/accounts.test.js`

**Interfaces:**
- `requestJson` aceita `FormData` sem `JSON.stringify`/content-type manual.
- Funções `fetchProducts`, `fetchProduct`, `createProduct`, `updateProduct`, `createVariant`, `updateVariant`, `fetchMovements`, `recordMovement`, `uploadProductImage`, `uploadVariantImage`.
- Resultados `{kind:'ok'|'validation'|'conflict'|'insufficient_stock'|'uncertain'|...}`.

- [ ] Testes de contrato: sucesso, validação, 409, timeout incerto, resposta inválida, FormData/CSRF.
- [ ] Implementar e rodar.

### Task 7: Página de produtos, rota e formulário

**Files:**
- Create: `web/src/pages/ManagementProducts.jsx`, `web/src/pages/ManagementProducts.test.jsx`
- Modify: `web/src/pages/Management.jsx`, `Management.test.jsx`, `web/src/App.jsx`, `web/src/components/AdminLayout.jsx`, `web/src/styles.css`

**Interfaces:**
- Rota `/management/products`; `section="products"`; `key={accessKey}`.
- Lista com busca/paginação, formulário de produto, categoria bloqueada marcada, foco no primeiro erro, escrita pendente serializada.

- [ ] Testes: gate da rota, lista, busca, paginação, criação, validação, edição, categoria bloqueada, resposta atrasada, A→B/A→C/revogação.
- [ ] Implementar UI e estilos; rodar.

### Task 8: Variantes, saldo, movimento e histórico na UI

**Files:**
- Create: `web/src/components/ProductVariants.jsx`, `web/src/components/StockMovementDialog.jsx`
- Modify: `web/src/pages/ManagementProducts.jsx`, tests, `web/src/styles.css`

**Interfaces:**
- Painel de variantes com SKU/rótulo/atributos/saldo/situação.
- Diálogo com abas Movimento/Histórico; preview saldo anterior, delta, estimado; `operationId` preservado em resultado incerto; bloqueio de reenvio automático.

- [ ] Testes: duas variantes independentes, validação, saída insuficiente, preview, sucesso, timeout/retry idempotente, histórico paginado, teclado/Escape.
- [ ] Implementar e rodar.

### Task 9: Upload e preview de imagem na UI

**Files:**
- Create: `web/src/components/ProductImageField.jsx`
- Modify: `web/src/pages/ManagementProducts.jsx`, `ProductVariants.jsx`, tests, `web/src/styles.css`

**Interfaces:**
- Campo com preview autenticado, seleção de arquivo, upload pendente, erro, retry com o mesmo `operationId`.

- [ ] Testes: upload válido, falha de storage, timeout incerto sem reenvio automático, preview e acessibilidade.
- [ ] Implementar e rodar.

### Task 10: Verificação completa, navegador e relatório

**Files:**
- Create: `docs/superpowers/reports/2026-12-13-products-admin.md` (se o diretório existir; senão anexar ao relatório final)
- Create: `/tmp/opencode/browser/products-admin.js`

- [ ] Rodar `manage.py check`, `makemigrations --check --dry-run`, testes focados e suíte backend em PostgreSQL descartável.
- [ ] Rodar testes frontend focados, suíte completa, lint e build.
- [ ] Subir backend/Vite com banco `products_browser` e storage temporário; criar produto, duas variantes, entrada/saída, imagem; reler saldo/ledger pela API.
- [ ] Provar que o catálogo público continua com 13 mocks, sem `/api/produtos/` e sem produto novo.
- [ ] Registrar contagens, limitações e o que pertence a anúncios/checkout.
