# Cotação de frete na página do anúncio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permitir estimar frete na página do anúncio com endereço salvo ou CEP informado manualmente, sem criar pedido, reserva ou cotação persistida.

**Architecture:** Um novo endpoint público `POST /api/shipping/quotes/estimate/` reutiliza o núcleo de validação de itens, empacotamento, disponibilidade e cálculo do Melhor Envio já usado pela cotação autenticada, mas devolve apenas uma estimativa e não persiste `ShippingQuote`. No frontend, um componente novo na página do anúncio carrega endereços salvos quando há sessão autenticada; sem endereços (ou anônimo), mostra o campo de CEP. Ambos os modos chamam a mesma estimativa pública com o CEP.

**Tech Stack:** Django 5.2, PostgreSQL, Melhor Envio sandbox, React 19/Vite, Vitest/Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-23-listing-shipping-quote-design.md`

## Global Constraints

- Não alterar o contrato existente de `POST/GET /api/shipping/quotes/` nem do checkout.
- `estimate` não cria `ShippingQuote`, `ShippingQuoteOption` ou `Address`, e não envia ao provedor nada além do CEP de destino.
- Payload estrito de `estimate`: apenas `postal_code` (8 dígitos) e `items`; aplicam-se CSRF, `SHIPPING_QUOTE_API_MAX_BODY_BYTES`, rate limit por IP e os erros sanitizados existentes.
- Endpoint novo não exige autenticação, perfil ou endereço salvo.
- A página do anúncio não cria pedido nem reserva; o checkout continua recalculando e confirmando.
- Mensagens e validações de itens/opções devem ser as mesmas da cotação atual.
- Não adicionar dependências novas.

## Review Focus

- CEP ausente, com máscara, com letras ou parcial deve retornar `400` no campo `postal_code` e não chamar o provedor.
- Página do anúncio deve alternar entre endereço salvo e CEP quando o usuário é anônimo, autenticado sem endereço, ou quando a leitura de endereços falhar.
- Alterar variante/quantidade/opções/endereço/CEP durante uma requisição deve ignorar a resposta antiga e limpar a estimativa.
- Itens sem perfil físico, pausados, esgotados ou indisponíveis não devem exibir um cálculo quebrado.
- Requisições de estimativa repetidas devem ser limitadas por IP e não vazar CEP/segredos em erros ou logs.

---

### Task 1: Endpoint público de estimativa por CEP

**Files:**
- Modify: `api/shipping/quote_services.py`
- Modify: `api/shipping/quote_views.py`
- Modify: `api/shipping/urls.py`
- Create: `api/shipping/tests/test_estimate.py`
- Modify: `deploy/README.md` (nota curta do endpoint)

**Interfaces:**
- Consumes: `parse_json_object`, `private_json`, `_quote_error`, `calculate_melhor_envio_shipping`, `parse_shipping_quote_response`, `ShippingConflict`, `ShippingQuoteRateLimited`, `ShippingValidationError`, `MelhorEnvioDomainError`.
- Produces:
  - `parse_estimate_payload(data) -> (str, list[dict])`
  - `consume_estimate_rate_limit(ip_address) -> None`
  - `create_shipping_estimate(data) -> dict` com `{"postal_code": str, "subtotal": Decimal, "options": [{"service_id": int, "company_name": str, "service_name": str, "custom_price": Decimal, "custom_delivery_time": int, "total_estimated": Decimal}]}`
  - `serialize_estimate_public(estimate) -> dict` com decimais formatados em strings `.2f`
  - Rota `POST /api/shipping/quotes/estimate/` → `200 {"estimate": ...}`.

- [ ] **Step 1: Escrever testes falhando em `api/shipping/tests/test_estimate.py`**

Criar `PublicShippingEstimateAPITests(QuoteAPITestBase)` com `ESTIMATE_URL = "/api/shipping/quotes/estimate/"` e helper `post_estimate(payload, token=None)` usando `JSON`/CSRF. Cobrir:
- `test_anonymous_estimate_returns_options_without_persisting_quote_or_address`: logout, payload de `make_single` com opção obrigatória, provider fake `priced_provider`-style compatível com `expected_insurance`; espera `200`, chaves exatas `estimate` (`postal_code`, `subtotal`, `options`), opção ordenada com `service_id`, `company_name`, `service_name`, `custom_price`, `custom_delivery_time`, `total_estimated`; `ShippingQuote.objects.count() == 0`, `Address.objects.count()` inalterado, resposta sem segredo/token e com `Vary: Cookie`/no-store.
- `test_estimate_requires_csrf_and_strict_json_shape`: sem CSRF → `403 csrf_failed`; `GET` → `405`; `text/plain` → `415`; corpo vazio → `400`; campo extra → `400`; `postal_code` ausente/curto/com letras → `400` com `fields.postal_code`; `items` vazio/extra → `400` com `fields.items`; provider não chamado nos casos inválidos.
- `test_estimate_enforces_body_limit_and_rate_limit`: `override_settings(SHIPPING_QUOTE_API_MAX_BODY_BYTES=64)` → `413`; limite de IP baixo (`SHIPPING_QUOTE_RATE_LIMIT_IP=1`) → segunda chamada `429 shipping_quote_rate_limited` com `Retry-After` e chave de cache distinta do limite autenticado.
- `test_estimate_uses_same_availability_packing_and_error_contract`: item sem estoque/reservado → `409 shipping_quote_item_unavailable`; sem caixa ativa/origem/serviço habilitado/perfil físico → `409` com códigos existentes; timeout do provedor → `504 melhor_envio_provider_timeout` e detalhe sanitizado; `MelhorEnvioInvalidResponse` → `502 melhor_envio_invalid_response`.
- `test_estimate_and_authenticated_quote_share_pricing_but_keep_quote_contract`: mesmo item/CEP via estimate e via quote autenticada produz mesmos preços/prazos; quote autenticada continua exigindo login (`401` anônimo) e persistindo `ShippingQuote`; estimate não persiste.

- [ ] **Step 2: Rodar os testes novos e confirmar falha**

Run: `python manage.py test shipping.tests.test_estimate --noinput` (no ambiente de teste do servidor/container isolado já usado nos testes locais).
Expected: FAIL com `404` / rota inexistente ou função ausente.

- [ ] **Step 3: Implementar o núcleo compartilhado e o endpoint**

Em `quote_services.py`:
- Extrair de `parse_quote_payload` um helper `_parse_items(raw_items)` que mantém exatamente as mensagens atuais para itens inválidos, quantidade e limites; `parse_quote_payload` continua validando `address_id` e chamando o helper.
- Adicionar `parse_estimate_payload(data)` validando chaves `{"postal_code", "items"}`, CEP string `^[0-9]{8}$` (após `strip`) e usando `_parse_items`; erro de CEP em `fields["postal_code"] = ["Informe um CEP com 8 dígitos."]`; erros de campo desconhecido iguais aos do payload de cotação.
- Extrair de `build_quote_state` a preparação de preço/packing/serviços em `_prepare_quote_pricing(lines, destination_postal_code, *, now=None)`, preservando a ordem de erros e o formato de retorno de `build_quote_state` (incluindo snapshots/fingerprint). `build_quote_state` continua usando `review_checkout_selection(user, address_id)` e o fingerprint inalterado.
- Extrair de `build_quote_candidate` a chamada ao provedor/filtragem/ordenação em `_fetch_quote_options(state)`, mantendo `ensure_melhor_envio_quote_scope`, payload `from/to/volumes/options/services`, parsing com `expected_insurance=state["subtotal"]`, filtro por serviço/empresa habilitada, ordenação e erros sanitizados.
- Adicionar `RATE_ESTIMATE_IP_PREFIX = "shipping:estimate-rate:v1:ip:"`, `consume_estimate_rate_limit(ip_address)` reutilizando `_consume_rate_key`, `SHIPPING_QUOTE_RATE_WINDOW_SECONDS` e `SHIPPING_QUOTE_RATE_LIMIT_IP`, e `create_shipping_estimate(data)` + `serialize_estimate_public(estimate)`.

Em `quote_views.py`:
- Adicionar `ShippingQuoteEstimateView(View)` sem `_authorized_user`: `http_method_names = ["post"]`; `post` aplica `consume_estimate_rate_limit(request.META.get("REMOTE_ADDR"))` com `429`/`Retry-After` iguais à cotação, `parse_json_object(..., max_body_setting="SHIPPING_QUOTE_API_MAX_BODY_BYTES", default_limit=32768)`, chama `create_shipping_estimate` e retorna `private_json({"estimate": serialize_estimate_public(estimate)})`; erros via `_quote_error` incluindo `DatabaseError` → `409 request_conflict`.
Em `urls.py`: registrar `path("quotes/estimate/", quote_views.ShippingQuoteEstimateView.as_view(), name="quote_estimate")` antes de `quotes/<str:quote_id>/`.
Em `deploy/README.md`: adicionar uma frase na seção de frete sobre a estimativa pública por CEP sem persistência.

- [ ] **Step 4: Rodar testes para confirmar verde**

Run: `python manage.py test shipping.tests.test_estimate shipping.tests.test_quotes --noinput`
Expected: PASS; nenhum teste existente de cotação alterado.

- [ ] **Step 5: Commit local**

```bash
git add api/shipping/quote_services.py api/shipping/quote_views.py api/shipping/urls.py api/shipping/tests/test_estimate.py deploy/README.md
git commit -m "Adiciona estimativa pública de frete por CEP"
```

---

### Task 2: Cliente estrito da estimativa e mensagens compartilhadas

**Files:**
- Modify: `web/src/api/shippingQuotes.js`
- Modify: `web/src/api/shippingQuotes.test.js`
- Create: `web/src/lib/shippingQuoteMessages.js`
- Modify: `web/src/pages/Checkout.jsx` (importar `quoteErrorMessage` em vez de função local)

**Interfaces:**
- Consumes: `ensureCsrfToken`, `requestJson`, `clearCsrfToken`, `failure`/mapeamento existente em `shippingQuotes.js`.
- Produces:
  - `ENDPOINTS.estimate = '/api/shipping/quotes/estimate/'`
  - `estimateShippingQuote(payload, { signal } = {}) -> { kind: 'ok', status, estimate }` ou erro mapeado igual ao de `calculateShippingQuote`, com validação estrita `{postal_code, subtotal, options}`.
  - `validShippingEstimate(estimate) -> boolean`.
  - `quoteErrorMessage(result) -> string` exportado de `web/src/lib/shippingQuoteMessages.js`, com o mesmo texto atual de todos os kinds usados pelo Checkout e pela página do anúncio.

- [ ] **Step 1: Escrever testes falhando em `web/src/api/shippingQuotes.test.js`**

Adicionar `describe('estimateShippingQuote', ...)`:
- sucesso com resposta `{estimate: {postal_code, subtotal, options}}` válida → URL `ENDPOINTS.estimate`, método `POST`, `Content-Type: application/json`, body enviado, CSRF no header, retorno `kind: 'ok'`.
- rejeita resposta sem `postal_code`, com CEP inválido, subtotal inválido, opção com campo extra, `total_estimated` que não seja `subtotal + custom_price`, ou lista de opções vazia/duplicada → `{kind:'invalid_response'}`.
- mapeia erros: rede/timeout, 403 CSRF (limpa token), 429 rate limit, 409 `shipping_quote_item_unavailable`/`shipping_quote_packing_unavailable`/`melhor_envio_invalid_response`, 400 validation com fields → mesmos kinds existentes.

Adicionar testes de `quoteErrorMessage` em `web/src/lib/shippingQuoteMessages.test.js` (ou no arquivo de API, se preferir): garante os textos atuais para `quote_no_options`, `packing_unavailable`, `item_unavailable`, `rate_limited`, `provider_timeout`, `anonymous`/`csrf`/`expired`, e fallback genérico.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npx vitest run src/api/shippingQuotes.test.js src/lib/shippingQuoteMessages.test.js`
Expected: FAIL porque `estimateShippingQuote`/módulo de mensagens ainda não existem.

- [ ] **Step 3: Implementar**

- Extrair a função `quoteErrorMessage` de `Checkout.jsx` para `web/src/lib/shippingQuoteMessages.js` sem alterar nenhum texto/kind; importar no Checkout e remover a definição local.
- Em `shippingQuotes.js`, adicionar `ENDPOINTS.estimate`, `validShippingEstimate` reutilizando validação de opção (`validOption`) e checando CEP `/^[0-9]{8}$/`, e `estimateShippingQuote` seguindo o mesmo padrão de CSRF/`requestJson`/`failure` de `calculateShippingQuote` com timeout 60000 ms.

- [ ] **Step 4: Rodar testes para confirmar verde**

Run: `cd web && npx vitest run src/api/shippingQuotes.test.js src/lib/shippingQuoteMessages.test.js src/pages/Checkout.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/api/shippingQuotes.js web/src/api/shippingQuotes.test.js web/src/lib/shippingQuoteMessages.js web/src/lib/shippingQuoteMessages.test.js web/src/pages/Checkout.jsx
git commit -m "Adiciona cliente de estimativa de frete e mensagens compartilhadas"
```

---

### Task 3: Seção de cálculo de frete na página do anúncio

**Files:**
- Create: `web/src/components/ListingShippingQuote.jsx`
- Create: `web/src/components/ListingShippingQuote.test.jsx`
- Modify: `web/src/pages/ListingDetail.jsx`
- Modify: `web/src/pages/ListingDetail.test.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- Consumes: `useAuth`, `fetchAddresses`, `estimateShippingQuote`, `quoteErrorMessage`, `formatBRL`, `formatPostalCode`/normalização de CEP (`normalizePostalCode`/`postalCodeError` de `clientValidation.js`), `AuthAlert` ou alertas inline acessíveis.
- Produces: `ListingShippingQuote({ buildQuoteItem, itemKey, canCalculate })`:
  - `buildQuoteItem()` retorna payload de item de cotação (`{listing_id, kind, variant_id?, quantity, options}`) ou `null` (quando opções obrigatórias inválidas, o pai já mostrou o erro).
  - `itemKey` muda quando variante/quantidade/opções/listing mudam e invalida estimativa em andamento/exibida.
  - `canCalculate` desabilita o botão quando o anúncio não pode ser adicionado (ex.: esgotado).

- [ ] **Step 1: Escrever testes falhando do componente e da integração**

Em `ListingShippingQuote.test.jsx` (mockar `../auth/useAuth.js`, `../api/clients.js`, `../api/shippingQuotes.js`):
- anônimo mostra campo `CEP` e `Calcular frete`; ao digitar CEP mascarado `01310-100`, clicar envia `{postal_code:'01310100', items:[item]}` via `buildQuoteItem` e mostra opções (Correios — PAC, R$ 20,03, 6 dia(s)) + aviso de recálculo no checkout.
- autenticado com endereços salvos mostra select de endereço com primeiro endereço selecionado, não mostra campo CEP; troca de endereço envia CEP do endereço novo; chama `fetchAddresses` uma vez por usuário.
- autenticado sem endereços ou com erro em `fetchAddresses` cai para campo CEP.
- CEP inválido mostra erro local e não chama `estimateShippingQuote`; erro da API mostra mensagem mapeada (`quoteErrorMessage`), loading desabilita botão e mostra `Calculando frete…`.
- `buildQuoteItem()` retornando `null` não chama API; mudança de `itemKey` aborta/ignora resposta em voo e limpa resultado; desmontagem aborta.
- `canCalculate=false` desabilita botão; sem perfil físico o componente não é renderizado pelo pai.

Em `ListingDetail.test.jsx`:
- mockar `../auth/useAuth.js` (anônimo por padrão) e `../api/clients.js`/`../api/shippingQuotes.js` quando necessário; adicionar testes:
  - single disponível exibe seção de frete; clicar sem opção obrigatória mostra erro de opção existente e não chama estimativa; após escolher opção, envia `listing_id`, `variant_id`, `quantity`, `options` corretos.
  - kit disponível envia `kind:'kit'`, sem `variant_id`/`options`.
  - anúncio pausado/encerrado ou `shipping_profile_missing` não renderiza seção de frete.
  - mudar variante/quantidade/opções invalida resultado de frete exibido.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npx vitest run src/components/ListingShippingQuote.test.jsx src/pages/ListingDetail.test.jsx`
Expected: FAIL porque componente/seção não existem.

- [ ] **Step 3: Implementar `ListingShippingQuote` e integrar**

`ListingShippingQuote.jsx`:
- Estrutura `<section aria-labelledby>` com título `Calcular frete`.
- `useAuth()`: se `status === 'authenticated'` (e não `verificationRequired`), buscar `fetchAddresses({ page: 1, pageSize: 100 })` com AbortController; estado `addressesView`: `idle/loading/ready/error`; se `results.length > 0`, modo endereço salvo com `<select>` de endereços (valor `address.id` string, primeiro selecionado) e label com `address.label || 'Endereço'` + CEP formatado; caso contrário modo CEP.
- Modo CEP: `<label htmlFor>` `CEP`, input `inputMode="numeric"`, `autoComplete="postal-code"`, `maxLength=9`, exibindo máscara `00000-000` enquanto digita; normalizar para 8 dígitos; validar com `postalCodeError` antes de enviar; erro acessível `role="alert"`.
- Botão `Calcular frete` desabilitado durante loading, `!canCalculate` ou endereço/CEP inválido; clique chama `buildQuoteItem()`; se `null`, retorna sem chamar API. Envia `estimateShippingQuote({ postal_code, items: [item] })` com AbortController e epoch; ignorar respostas antigas; `useEffect` em `[itemKey, addressId, postalCode]` invalida/aborta estimativa exibida.
- Renderizar `role="status"` `Calculando frete…`; erro `role="alert"` via `quoteErrorMessage(result)`; sucesso em `<div aria-live="polite">` listando opções `company_name — service_name`, `formatBRL(custom_price)` e `Prazo estimado: N dia(s)`, e aviso `O frete será recalculado no checkout.`; sem opções usa a mensagem de erro já mapeada.
- Em falha de leitura de endereços, cair para CEP sem bloquear a página.

`ListingDetail.jsx`:
- Extrair a validação de opções para helper de módulo `buildCanonicalListingOptions(options, choices, texts)` retornando `{ options, error }` (sem efeitos colaterais); `buildCanonicalOptions()` continua atualizando `optionError` e retornando as opções canônicas como hoje.
- Criar `buildQuoteItem()` que usa o helper; para single inclui `variant_id`, `options` no formato da API (`option_id`/`choice_id` ou `option_id`/`text`); para kit não inclui `variant_id`/`options`; `quantity` = `quantityToAdd`.
- Renderizar `<ListingShippingQuote buildQuoteItem={buildQuoteItem} itemKey={...} canCalculate={canAdd} />` quando `!blocked && !deliveryUnavailable` (inclui single e kit; se `canAdd` false por esgotado/limite, botão desabilitado). Manter aviso existente de indisponibilidade quando bloqueado/sem perfil.
- `itemKey` deve incluir `listing.id`, `listing.kind`, `variant?.id ?? null`, `addQuantity`/`quantityToAdd`, `JSON.stringify(choices)`, `JSON.stringify(texts)` (ou serialização determinística).
- Adicionar estilos mínimos em `styles.css` para o bloco (reaproveitando classes `account-section`/`checkout-quote-*` quando possível; sem novo CSS pesado).

- [ ] **Step 4: Rodar testes para confirmar verde**

Run: `cd web && npx vitest run src/components/ListingShippingQuote.test.jsx src/pages/ListingDetail.test.jsx src/api/shippingQuotes.test.js src/pages/Checkout.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/components/ListingShippingQuote.jsx web/src/components/ListingShippingQuote.test.jsx web/src/pages/ListingDetail.jsx web/src/pages/ListingDetail.test.jsx web/src/styles.css
git commit -m "Adiciona cálculo de frete na página do anúncio"
```

---

### Task 4: Verificação completa, documentação e commit final

**Files:**
- Modify: `docs/superpowers/specs/2026-12-23-listing-shipping-quote-design.md` (marcar implementação/ajustes se houver)
- Add/keep plan doc.

- [ ] **Step 1: Rodar verificações completas**

```bash
# backend no ambiente de teste PostgreSQL do servidor/container isolado
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput

# frontend
cd web
npm test -- --run
npm run lint
npm run build
cd ..
docker compose config >/dev/null
git diff --check
```

Expected: todas as suítes verdes (backend e frontend), build/lint exit 0, sem drift de migrations, sem whitespace errors.

- [ ] **Step 2: Revisar resultado**

Conferir que o endpoint `estimate` não persiste quote/endereço, que a página do anúncio não cria pedido/reserva e que o checkout existente continua funcionando. Conferir respostas sem tokens/segredos/PII.

- [ ] **Step 3: Commit final e push em develop**

```bash
git add -A
git commit -m "Implementa cotação de frete na página do anúncio"
git push origin develop
```

Aguardar CI/CD e validar no servidor: `POST /api/shipping/quotes/estimate/` anônimo com CEP real, página do anúncio exibindo cálculo em modo anônimo e com endereço salvo, e ausência de pedidos/reservas criados por essa ação.
