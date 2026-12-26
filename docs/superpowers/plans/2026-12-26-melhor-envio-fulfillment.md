# Melhor Envio: carrinho, compra, etiqueta e webhooks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permitir que o administrativo adicione um pedido pago ao carrinho do Melhor Envio, compre o frete, gere/imprima a etiqueta e receba webhooks para enviar e-mails de postagem e entrega ao cliente.

**Architecture:** Estender o cliente Melhor Envio com os endpoints de carrinho, checkout, geração, impressão e rastreio; persistir envios e eventos de webhook em novos modelos no app `shipping`; expor ações administrativas por pedido; processar webhooks assinados em task Celery, atualizando o envio e disparando os e-mails existentes de pedidos com dois novos tipos.

**Tech Stack:** Django 5.2, PostgreSQL, Celery, Melhor Envio API v2, React 19/Vite, Vitest/Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-26-melhor-envio-fulfillment-design.md`

## Global Constraints

- Não adicionar dependências novas.
- `Order` continua imutável nos campos contratuais; o envio fica em modelos próprios do app `shipping`.
- Compra de frete nunca é automática: exige `{"confirm": true}` e confirmação explícita na UI.
- Escopos novos exatos: `cart-write`, `shipping-checkout`, `shipping-generate`, `shipping-print`, `shipping-tracking`; não solicitar `cart-read` nem `orders-read`.
- Carrinho usa `options.tags` com `amante:<order_uuid>:a<attempt>:v<volume_index>`.
- Sem NF-e: `options.non_commercial: true`, omitir `options.invoice`, `from.state_register` vazio ou `"ISENTO"`; com NF-e: chave de 44 dígitos em `options.invoice.key`, `non_commercial: false`.
- Estados de envio: `cart_preparing`, `cart_failed`, `cart_uncertain`, `pending`, `purchase_uncertain`, `released`, `generate_uncertain`, `generated`, `received`, `posted`, `delivered`, `cancelled`, `undelivered`, `paused`, `suspended`, `expired`.
- Webhook público somente em `POST /api/shipping/webhooks/melhor-envio/`, assinatura `X-ME-Signature` HMAC-SHA256 do corpo bruto com `MELHOR_ENVIO_CLIENT_SECRET`, comparação em tempo constante.
- E-mails ao cliente apenas em `order.posted` e `order.delivered`, quando todos os envios ativos da tentativa atual atendem à condição; no máximo um de cada tipo por pedido.
- Operações ambíguas nunca repetem automaticamente; `cart_uncertain` só é liberado por ação explícita de descarte confirmado.
- Não implementar cancelamento, logística reversa, emissão de NF-e/DC-e, rastreio na área do cliente.
- Mensagens de interface em português; erros do provedor sempre sanitizados.
- Commits locais por tarefa; push somente se o usuário pedir.

## Review Focus

- Timeout/erro de rede em carrinho, compra ou geração não pode duplicar envio, cobrança ou etiqueta; cada estado incerto precisa de recuperação definida → testes nas Tasks 4 e 7.
- Falha parcial em múltiplos volumes deve preservar volumes já criados, permitir repetir só os faltantes e não enviar e-mail cedo/tarde demais → testes nas Tasks 4, 5 e 7.
- Webhook forjado, duplicado, atrasado ou fora de ordem não pode atualizar o envio errado, regredir status nem disparar e-mail duplicado → testes na Task 7.
- Origem sem CPF/CNPJ, chave NF-e inválida e diferença PF/PJ devem bloquear antes de chamar o provedor e montar `from`/`to` corretos → testes nas Tasks 1 e 4.
- Divergência entre `cart_price` e `purchase_price` não pode travar uma etiqueta já paga nem gerar nova compra → testes nas Tasks 4 e 9.

---

### Task 1: Documento do remetente na origem de envio

**Files:**
- Modify: `api/shipping/models.py`
- Modify: `api/shipping/services.py`
- Modify: `api/shipping/http.py`
- Create: `api/shipping/migrations/0004_shippingorigin_document_fields.py`
- Modify: `api/shipping/tests/test_api.py`
- Modify: `api/shipping/tests/test_services.py`
- Modify: `web/src/api/managementShipping.js`
- Modify: `web/src/api/managementShipping.test.js`
- Modify: `web/src/pages/ManagementShipping.jsx`
- Modify: `web/src/pages/ManagementShipping.test.jsx`

**Interfaces:**
- Consumes: padrão versionado de `ShippingOrigin`, `save_shipping_origin`, `serialize_origin`, `ORIGIN_FIELDS`.
- Produces:
  - Campos `ShippingOrigin.document` (CharField max 14, blank, default `""`), `state_register` (max 30, blank, default `""`), `economic_activity_code` (max 16, blank, default `""`).
  - `serialize_origin(origin)` inclui `"document"`, `"state_register"`, `"economic_activity_code"`.
  - API `PUT /api/management/shipping/origin/` aceita os três campos opcionais; `document` vazio ou 11/14 dígitos, `state_register` vazio ou `[A-Za-z0-9-]{1,30}`, `economic_activity_code` vazio ou `[0-9]{1,16}`.
  - Frontend `validOrigin` exige as três chaves no contrato; `ORIGIN_FIELDS` inclui `Documento (CPF/CNPJ)`, `Inscrição estadual (opcional)`, `CNAE (opcional)`.

- [ ] **Step 1: Escrever testes falhando no backend**

Em `api/shipping/tests/test_services.py` adicionar:
- `test_origin_document_fields_validate_and_persist`: salva origem com `document="52998224725"`, `state_register="ISENTO"`, `economic_activity_code="4687701"`; confere persistência e `version` incrementada; salva com `document="123"` → `ShippingValidationError` em `document`; `document="5299822472a"` → erro; `document="12345678901234"` aceito; `state_register` com espaço/`economic_activity_code` com letra → erro; campos vazios aceitos (compatibilidade).
- `test_origin_less_than_full_contract_still_validates_optional_fields`: payload antigo sem os três campos continua aceito e persiste strings vazias.

Em `api/shipping/tests/test_api.py` adicionar:
- `test_origin_api_returns_and_saves_document_fields`: `PUT` com os três campos, `version` esperado, resposta canônica; `PUT` sem os campos continua 200 e retorna `""`; `document` inválido retorna `400 fields.document`; `GET /origin/` inclui exatamente as novas chaves; resposta privada/no-store.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd api && python manage.py test shipping.tests.test_services shipping.tests.test_api --noinput`
Expected: FAIL por campos/validações ausentes.

- [ ] **Step 3: Implementar backend**

Em `models.py`: adicionar os três campos em `ShippingOrigin` com defaults vazios; gerar migração manual `0004_shippingorigin_document_fields.py` com `AddField` para os três campos.
Em `services.py`: incluir os campos em `ORIGIN_FIELDS`; `_validate_origin_payload` usa `required = ORIGIN_FIELDS - {"complement", "document", "state_register", "economic_activity_code"}` e valida opcionais com regex; `clean["document"] = re.sub(r"\D", "", ...)` apenas se o texto original for dígitos/CPF formatado? Para evitar ambiguidade, aceitar somente dígitos após `strip` (mensagem `Informe CPF (11 dígitos) ou CNPJ (14 dígitos), somente números.`).
Em `http.py`: `serialize_origin` inclui os três campos.

- [ ] **Step 4: Rodar testes backend**

Run: `cd api && python manage.py test shipping.tests.test_services shipping.tests.test_api --noinput`
Expected: PASS.

- [ ] **Step 5: Escrever testes falhando no frontend**

Em `web/src/api/managementShipping.test.js`: adicionar campos ao fixture `origin`; testar `saveShippingOrigin` envia os três campos e `validOrigin` rejeita origem sem as novas chaves.
Em `web/src/pages/ManagementShipping.test.jsx`: atualizar `fillOrigin` para preencher/omitir os novos campos; adicionar teste que preenche `Documento (CPF/CNPJ)` com `52.998.224/0001-25`? Não: aceitar só dígitos na validação local; usar `52998224725` e `12345678901234`; verifica payload enviado e erro local para `document.length` inválido; campos de inscrição/CNAE opcionais; hint de que documento é necessário para emitir envio.

- [ ] **Step 6: Rodar testes frontend e confirmar falha**

Run: `cd web && npx vitest run src/api/managementShipping.test.js src/pages/ManagementShipping.test.jsx`
Expected: FAIL por campos ausentes.

- [ ] **Step 7: Implementar frontend**

Em `web/src/api/managementShipping.js`: adicionar chaves a `ORIGIN_KEYS` e validar `document`/`state_register`/`economic_activity_code` como strings dentro dos limites (vazio ou formato válido).
Em `web/src/pages/ManagementShipping.jsx`: adicionar entradas em `ORIGIN_FIELDS` (label/name/required false e hint via `field-hint` ou texto curto), validar no `validateOrigin` e enviar no payload.

- [ ] **Step 8: Rodar testes e commit**

Run: `cd api && python manage.py test shipping.tests.test_services shipping.tests.test_api --noinput` e `cd web && npx vitest run src/api/managementShipping.test.js src/pages/ManagementShipping.test.jsx`
Expected: PASS.

```bash
git add api/shipping web/src/api/managementShipping.js web/src/api/managementShipping.test.js web/src/pages/ManagementShipping.jsx web/src/pages/ManagementShipping.test.jsx
git commit -m "Adiciona documento do remetente na origem de envio"
```

---

### Task 2: Cliente Melhor Envio para carrinho, compra, etiqueta e rastreio

**Files:**
- Modify: `api/shipping/melhor_envio_config.py`
- Modify: `api/shipping/melhor_envio.py`
- Modify: `api/shipping/melhor_envio_services.py`
- Modify: `api/shipping/tests/test_melhor_envio_phase3.py`
- Modify: `api/shipping/tests/test_melhor_envio_config.py`
- Modify: `api/shipping/tests/test_melhor_envio_api.py`
- Modify: `api/shipping/tests/test_melhor_envio_services.py`
- Modify: `api/shipping/tests/test_melhor_envio_client.py`
- Modify: `api/shipping/tests/test_melhor_envio_models.py`
- Modify: `api/shipping/tests/test_quotes.py`
- Modify: `api/orders/tests/test_concurrency.py` (fixture de escopos da conexão)

**Interfaces:**
- Consumes: `MelhorEnvioClient`, `_perform`, `_json_body`, `_raise_for_status`, `_call_authenticated`, `_mark_reauthorization_and_raise`, `_raise_operation_error`, `MelhorEnvioTimeout`, `MelhorEnvioInvalidResponse`.
- Produces em `melhor_envio_config.py`:
  - `CART_PATH = "/api/v2/me/cart"`
  - `CHECKOUT_PATH = "/api/v2/me/shipment/checkout"`
  - `GENERATE_PATH = "/api/v2/me/shipment/generate"`
  - `PRINT_PATH = "/api/v2/me/shipment/print"`
  - `TRACKING_PATH = "/api/v2/me/shipment/tracking"`
  - `REQUIRED_SCOPES = ("users-read", "shipping-companies", "shipping-calculate", "cart-write", "shipping-checkout", "shipping-generate", "shipping-print", "shipping-tracking")`
- Produces em `melhor_envio.py` dataclasses e métodos:
  - `CartShipmentInfo(id: str, protocol: str, price: Decimal, status: str)`
  - `CheckoutShipmentInfo(id: str, status: str, price: Decimal)`
  - `PurchaseInfo(id: str, total: Decimal, status: str, shipments: tuple[CheckoutShipmentInfo, ...])`
  - `TrackingInfo(id: str, status: str, tracking_code: str, tracking_url: str, protocol: str, posted_at: str|None, delivered_at: str|None)`
  - `MelhorEnvioClient.add_to_cart(access_token, payload) -> CartShipmentInfo`
  - `MelhorEnvioClient.purchase_shipments(access_token, order_ids) -> PurchaseInfo`
  - `MelhorEnvioClient.generate_labels(access_token, order_ids) -> dict[str, tuple[bool, str]]`
  - `MelhorEnvioClient.print_labels(access_token, order_ids, *, mode="public") -> str`
  - `MelhorEnvioClient.get_tracking(access_token, order_ids) -> dict[str, TrackingInfo]`
- Produces em `melhor_envio_services.py`:
  - `add_melhor_envio_to_cart(payload) -> CartShipmentInfo`
  - `purchase_melhor_envio_shipments(order_ids) -> PurchaseInfo`
  - `generate_melhor_envio_labels(order_ids) -> dict[str, tuple[bool, str]]`
  - `print_melhor_envio_labels(order_ids) -> str`
  - `get_melhor_envio_tracking(order_ids) -> dict[str, TrackingInfo]`
  - Todos usam `_require_config`, `_require_connected_connection` via `_call_authenticated` e mapeiam erros com `_raise_operation_error`/`_mark_reauthorization_and_raise`; `ensure_melhor_envio_quote_scope` passa a valer para todos os escopos (os testes existentes de escopos devem ser atualizados para a nova tupla).

- [ ] **Step 1: Escrever testes falhando do cliente**

Em `test_melhor_envio_phase3.py` adicionar:
- `test_add_to_cart_posts_json_and_parses_created_shipment`: payload com `Decimal`, resposta 201 `{id, protocol, price, status}`; verifica URL `https://sandbox.melhorenvio.com.br/api/v2/me/cart`, método `POST`, `Content-Type`, `Authorization`, `User-Agent`, JSON decimal sem aspas; retorna `CartShipmentInfo`; rejeita resposta sem `id`/preço inválido.
- `test_purchase_shipments_posts_orders_and_parses_purchase`: resposta 200 com `purchase: {id,total,status,orders:[{id,status,price}]}`; retorna `PurchaseInfo`; rejeita `orders` ausente/duplicado/total inválido; verifica endpoint `/shipment/checkout`.
- `test_generate_labels_parses_status_map_and_rejects_unknown_ids`: resposta `{id: {"status": True, "message": "ok"}}`; retorna `{id: (True,"ok")}`; rejeita mapa sem o ID pedido ou sem `status` bool.
- `test_print_labels_requires_generated_and_validates_provider_url`: resposta 200 `{"url":"https://sandbox.melhorenvio.com.br/imprimir/abc"}`; rejeita URL de outro host/esquema; envia `{"mode":"public","orders":[...]}`.
- `test_get_tracking_parses_map_and_rejects_malformed`: resposta mapa por ID com `status`, `tracking`, `protocol`, timestamps; URL de rastreio só http/https; rejeita status fora dos eventos conhecidos? Para tracking aceitar string sanitizada curta; rejeitar estrutura inválida.
- `test_new_methods_require_token_and_map_http_errors`: token vazio → `MelhorEnvioUnauthorized` sem request; 401/422/429/500 usam exceções existentes; timeout/network idem `calculate_shipping`.

Em `test_melhor_envio_config.py`/`test_melhor_envio_phase3.py`:
- Atualizar expectativa de `REQUIRED_SCOPES` e URL de autorização para a tupla exata da spec.
- Teste de escopos antigos em `test_melhor_envio_services.py`: conexão com escopos antigos vira `reauthorization_required` ao chamar `ensure_melhor_envio_quote_scope` ou qualquer método novo; conexão com todos os escopos funciona.

Em `test_melhor_envio_api.py` e nos fixtures de `test_melhor_envio_client.py`, `test_melhor_envio_models.py`, `test_quotes.py` e `orders/tests/test_concurrency.py`: atualizar tokens/connection fixtures de scopes para a tupla completa; em `test_melhor_envio_api.py` adicionar teste que conexão conectada com escopos antigos aparece como `reauthorization_required` e `authorize` pede os escopos novos. Manter em `test_quotes.py` algum caso explícito de conexão só com escopos antigos → `melhor_envio_reauthorization_required` na cotação.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd api && python manage.py test shipping.tests.test_melhor_envio_config shipping.tests.test_melhor_envio_phase3 shipping.tests.test_melhor_envio_services shipping.tests.test_melhor_envio_api --noinput`
Expected: FAIL por constantes/métodos/escopos ausentes.

- [ ] **Step 3: Implementar**

- Adicionar paths e escopos em `melhor_envio_config.py`.
- Adicionar `_api_post(path, access_token, payload, *, success_statuses=(200, 201))` em `MelhorEnvioClient`, reutilizando `encode_provider_json`, `_perform`, `_json_body`, limites de resposta e `_raise_for_status`.
- Implementar parsers estritos e métodos conforme Interfaces. Em `print_labels`, validar URL com `urlsplit`: `https` (ou `http` só se base sandbox? manter `https`/`http` do mesmo host `config.base_url`), sem credenciais, tamanho <= 2000.
- Em `melhor_envio_services.py`, adicionar wrappers usando `_call_authenticated` e `_require_connected_connection`; atualizar `ensure_melhor_envio_quote_scope` para `scopes_satisfy` com a nova tupla (o nome pode permanecer para minimizar churn).

- [ ] **Step 4: Rodar testes e commit**

Run: `cd api && python manage.py test shipping orders.tests.test_concurrency --noinput`
Expected: PASS (fixtures de escopos atualizados; nenhum contrato antigo quebrado fora dos escopos).

```bash
git add api/shipping/melhor_envio_config.py api/shipping/melhor_envio.py api/shipping/melhor_envio_services.py api/shipping/tests/test_melhor_envio_*.py api/shipping/tests/test_quotes.py api/orders/tests/test_concurrency.py
git commit -m "Amplia cliente Melhor Envio para carrinho, compra e etiquetas"
```

---

### Task 3: Modelos de envio, evento de webhook e tipos de e-mail

**Files:**
- Modify: `api/shipping/models.py`
- Create: `api/shipping/migrations/0005_melhorenvioshipment_melhorenviowebhookevent.py`
- Modify: `api/orders/models.py`
- Create: `api/orders/migrations/0004_order_email_posted_delivered.py`
- Create: `api/shipping/tests/test_fulfillment_models.py`
- Modify: `api/shipping/admin.py`
- Modify: `api/orders/tests/test_email_notifications.py`

**Interfaces:**
- Consumes: `settings.AUTH_USER_MODEL`, `orders.Order`, padrões de constraints/índices do projeto.
- Produces:
  - `MelhorEnvioShipment` com campos:
    `id` UUID pk, `order` FK `orders.Order` PROTECT related_name `"melhor_envio_shipments"`, `environment` choices sandbox/production, `attempt` PositiveIntegerField, `volume_index` PositiveIntegerField, `invoice_key` CharField(max_length=44, blank, default=""), `status` CharField choices estados da spec (default `cart_preparing`), `remote_order_id` CharField(max_length=64, null, blank, unique), `protocol` CharField(max_length=64, blank, default=""), `cart_price` DecimalField(max_digits=12, decimal_places=2, null, blank), `purchase_price` DecimalField(... null, blank), `tracking_code` CharField(max_length=128, blank, default=""), `tracking_url` CharField(max_length=500, blank, default=""), `last_error_code` CharField(max_length=64, blank, default=""), `last_error_at` DateTimeField(null), `status_changed_at` DateTimeField(null), `lease_expires_at` DateTimeField(null, db_index), `cart_requested_at`, `paid_at`, `generated_at`, `posted_at`, `delivered_at`, `cancelled_at` DateTimeFields(null), `created_at`, `updated_at`, `version` PositiveIntegerField(default=0). Unique `(order, attempt, volume_index)`; constraints para status válido, `attempt >= 1`, `volume_index >= 0`, preços >= 0, `remote_order_id` não vazio quando não nulo; indexes por `(order, attempt)` e `(status, updated_at)`.
  - `MelhorEnvioWebhookEvent` com `id` UUID, `dedupe_key` CharField(max_length=64, unique), `event` CharField(max_length=64), `remote_order_id` CharField(max_length=64, blank, default=""), `status` CharField(max_length=32, blank, default=""), `payload` JSONField(default=dict), `processing_status` CharField choices received/processing/processed/ignored/failed, `attempts` PositiveIntegerField(default=0), `last_error_code` CharField(max_length=64, blank, default=""), `received_at` DateTimeField(default=timezone.now), `processed_at` DateTimeField(null), constraints de status e índice `(processing_status, received_at)`.
  - `OrderEmailNotification.Kind.POSTED = "order_posted"`, `DELIVERED = "order_delivered"`; constraint de kind atualizada.
  - `shipping.http.serialize_melhor_envio_shipment`/`serialize_melhor_envio_order` ficam para Task 6; aqui só modelos.

- [ ] **Step 1: Escrever testes falhando dos modelos**

Em `api/shipping/tests/test_fulfillment_models.py`:
- `test_shipment_defaults_unique_attempt_volume_and_constraints`: cria envio com pedido de `OrderAPITestBase`/fixture mínima; confere default `cart_preparing`, `version=0`, unicidade `(order, attempt, volume_index)` e `remote_order_id` único; tenta status inválido, `attempt=0`, `volume_index=-1`, preço negativo, `remote_order_id=""` → `IntegrityError`.
- `test_webhook_event_defaults_and_dedupe_constraint`: cria evento `received`, `attempts=0`; duplica `dedupe_key` → `IntegrityError`; status inválido → `IntegrityError`.
- `test_admin_registers_readonly_models_without_tokens`: `admin.site._registry` contém os modelos e `readonly_fields` não expõe tokens/segredos (se registrar no admin; expor campos seguros).

Em `api/orders/tests/test_email_notifications.py`: adicionar caso que cria `OrderEmailNotification` com `OrderEmailNotification.Kind.POSTED` e `DELIVERED` aceitos; kind inválido continua rejeitado.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd api && python manage.py test shipping.tests.test_fulfillment_models orders.tests.test_email_notifications --noinput`
Expected: FAIL por modelos/kinds ausentes.

- [ ] **Step 3: Implementar modelos e migrações**

Adicionar modelos/constraints em `shipping/models.py`; criar migração `0005`; adicionar kinds/constraint em `orders/models.py` e migração `0004` (usar `migrations.AlterField` com choices e `RemoveConstraint`/`AddConstraint` ou recriar constraint equivalente no SQLite/Postgres). Registrar modelos novos em `shipping/admin.py` apenas leitura e com campos seguros; não expor payload bruto/tokens.

- [ ] **Step 4: Rodar migrações/check e testes**

Run: `cd api && python manage.py makemigrations --check --dry-run && python manage.py test shipping.tests.test_fulfillment_models orders.tests.test_email_notifications --noinput`
Expected: PASS e `No changes detected` (depois de criar migrações).

- [ ] **Step 5: Commit**

```bash
git add api/shipping/models.py api/shipping/migrations/0005_* api/shipping/admin.py api/shipping/tests/test_fulfillment_models.py api/orders/models.py api/orders/migrations/0004_* api/orders/tests/test_email_notifications.py
git commit -m "Adiciona modelos de envio e eventos de webhook Melhor Envio"
```

---

### Task 4: Serviço de fulfillment (carrinho, compra, etiqueta, sincronização)

**Files:**
- Create: `api/shipping/fulfillment_services.py`
- Create: `api/shipping/tests/test_fulfillment_services.py`
- Modify: `api/shipping/melhor_envio_services.py` (novos códigos de erro em `ERROR_DETAILS`/`ERROR_STATUS` se necessário)
- Modify: `api/shipping/admin.py` (se necessário registrar nada)
- Modify: `api/orders/selectors.py` (prefetch shipments no detalhe admin)

**Interfaces:**
- Consumes: `MelhorEnvioShipment`, `ShippingOrigin`, `MelhorEnvioConnection`, `Order`, `OrderItem`, `OrderItemComponent`, `add_melhor_envio_to_cart`, `purchase_melhor_envio_shipments`, `generate_melhor_envio_labels`, `print_melhor_envio_labels`, `get_melhor_envio_tracking`, `ensure_melhor_envio_quote_scope`, `get_melhor_envio_connection`, `current_shipping_origin`, `queue_order_email`, `OrderEmailNotification`.
- Produces:
  - `SHIPMENT_STATUS_LABELS: dict[str, str]`
  - `cart_tag(order_id, attempt, volume_index) -> str` = `f"amante:{order_id}:a{attempt}:v{volume_index}"`
  - `parse_cart_tag(tag: str) -> tuple[str, int, int] | None`
  - `validate_invoice_key(raw) -> str` (vazio ou 44 dígitos; lança `MelhorEnvioDomainError("melhor_envio_invoice_key_invalid", ...)` ou `ShippingValidationError` com `fields["invoice_key"]`; escolher `ShippingValidationError` para virar 400)
  - `build_cart_payloads(order) -> list[dict]` (um payload por volume; valida pedido pago, origem com documento, service habilitado, `local_boxes`/`provider_packages` mapeáveis; inclui `service`, `from`, `to`, `products`, `volumes`, `options` com `tags`; aplica `non_commercial`/`invoice` conforme chave)
  - `refreshed_active_attempt(order) -> tuple[int, list[MelhorEnvioShipment]]` (maior `attempt` existente ou 1; lista ordenada por volume_index)
  - `add_order_to_cart(order_id, *, invoice_key="", now=None) -> Order`
  - `discard_uncertain_cart(order_id, *, confirm, now=None) -> Order`
  - `purchase_order_shipments(order_id, *, confirm, now=None) -> Order`
  - `generate_order_labels(order_id, *, now=None) -> Order`
  - `print_order_labels(order_id, *, now=None) -> str`
  - `sync_order_shipments(order_id, *, now=None) -> Order`
  - `shipment_capabilities(order) -> dict` com `version`, `attempt`, `blocked_code`, `price_mismatch`, `can_add_to_cart`, `can_purchase`, `can_generate`, `can_print`, `can_sync`, `can_discard_uncertain` (consumido pelo serializer da Task 6).
  - `apply_shipment_status(shipment, *, status, event_at=None, tracking_code="", tracking_url="", now=None) -> bool` (matriz da spec; usado por webhook/sync; retorna se mudou)
  - `evaluate_order_fulfillment_emails(order, *, now=None) -> tuple[bool, bool]` ou enfileira direto `queue_fulfillment_emails(order)` que chama `queue_order_email` para posted/delivered conforme regras de envios ativos; exportar `queue_fulfillment_emails(order) -> dict[str, bool]`.

Regras de negócio obrigatórias:
- `add_order_to_cart`: exige `order.status == paid`; consulta conexão/escopos e origem antes de chamar provedor; não cria se já existe envio em andamento na tentativa atual (exceto `cart_failed` sem remote id: reutiliza/refaz só esses volumes); cria linhas `cart_preparing` com `lease_expires_at` (agora + 120s) antes da chamada; se encontrar `cart_preparing` com lease vencido, converte em `cart_uncertain` e bloqueia; chama `add_to_cart` por volume; sucesso → `pending` com `remote_order_id/protocol/cart_price/status_changed_at` e limpa lease; `ShippingValidationError`/`MelhorEnvioDomainError` definitivo → `cart_failed` com código sanitizado e limpa lease; timeout/network/invalid_response → `cart_uncertain`; chamadas são feitas fora de transaction com lock/checagem de estado antes/depois; nunca duplica volumes já `pending`/etc.
- `discard_uncertain_cart`: exige `confirm is True`; só age em `cart_uncertain`; muda para `cart_failed` (preserva histórico; próxima chamada de `add_order_to_cart` cria `attempt+1` quando todos terminais).
- `purchase_order_shipments`: exige `confirm is True`; exige envios `pending` (não `cart_uncertain`/`purchase_uncertain`/etc.), pelo menos 1; marca `purchase_uncertain` antes da chamada (assim queda/timeout fica incerto) e chama `purchase_shipments` com todos IDs; sucesso atualiza status `released`, `purchase_price`, `paid_at`; se `purchase_price != cart_price` soma `price_mismatch` no resumo (campo derivado); rejeição definitiva do provedor volta a `pending` com `last_error_code` sanitizado; se já `released`/`generated`/etc. retorna idempotente sem chamar.
- `generate_order_labels`: exige `released` (ou já `generated` retorna idempotente); marca `generate_uncertain` antes da chamada e chama `generate_labels`; resposta por ID: `True` → `generated`, `generated_at`; `False` → volta `released` com `last_error_code="melhor_envio_generate_failed"`; timeout/queda permanece `generate_uncertain`.
- `print_order_labels`: exige todos últimos envios `generated`/`posted`/`delivered`? Spec "exige etiquetas geradas"; permitir `generated` ou posterior; chama print; retorna URL.
- `sync_order_shipments`: exige IDs remotos; chama tracking; aplica `apply_shipment_status` para cada; resolve `purchase_uncertain` (tracking `pending` → `pending`; status released+ → atualiza) e `generate_uncertain` (tracking generated+ → atualiza; tracking released → volta `released` permitindo retry); se não há IDs remotos e há `cart_uncertain`, não chama tracking e mantém bloqueio (usa ação discard); chamar `queue_fulfillment_emails`.
- `blocked_code` para resumo: `order_not_paid`, `connection_unavailable`, `scope_reauthorization_required`, `origin_incomplete`, `no_shipment`, `cart_uncertain`, `purchase_uncertain`, `generate_uncertain`, `shipment_unavailable`, `""` quando ação possível; `can_*` coerentes.

- [ ] **Step 1: Escrever testes falhando do serviço**

Criar `api/shipping/tests/test_fulfillment_services.py` usando `OrderAPITestBase` (criar pedido pago via `Order.objects.filter(...).update(status="paid", paid_at=...)` e `PaymentAttempt` se necessário para pagamento? Basta status paid). Configurar `ShippingOrigin` com documento, `MelhorEnvioConnection` com escopos novos (usar `encrypt_token`) e `MelhorEnvioService` habilitado; mockar métodos de `shipping.fulfillment_services`/`melhor_envio_services` com `patch`. Cobrir:
- `test_build_cart_payload_pf_pj_with_and_without_invoice`: `from` PF (`document`, `company_document=""`) e PJ (`company_document`, `document=""`), `to` PF/PJ a partir de `buyer_snapshot`, `products` (item e kit) com `quantity` string e `unitary_value` string, `volumes` com dimensões int e weight decimal, `options` sem NF (`non_commercial=True`, sem `invoice`, `state_register` `"ISENTO"`/vazio) e com NF (`non_commercial=False`, `invoice.key`, `state_register`), `tags` com formato `amante:<id>:a1:v0`, `insurance_value` somando valores; falha com `document` inválido/ausente, chave NF-e inválida, pedido não pago, origem ausente.
- `test_add_to_cart_is_idempotent_and_preserves_volume_partial_failure`: dois volumes; primeira chamada sucesso, segunda timeout → um `pending`, um `cart_uncertain`; retry só chama volume incerto? (timeout deixa incerto bloqueado) — cf. spec: falha parcial preserva criados e permite repetir apenas sem remote id; para timeout incerto deve bloquear só aquele volume; testar falha definitiva no segundo (`cart_failed`) e retry chama só faltante; `add_to_cart` mockado com payloads; tags únicas.
- `test_add_to_cart_uncertain_requires_explicit_discard_and_new_attempt`: timeout total → `cart_uncertain`, segunda chamada bloqueada com código; `cart_preparing` com `lease_expires_at` vencido vira `cart_uncertain` sem chamar provedor; `discard_uncertain_cart(confirm=False)` erro; `confirm=True` → `cart_failed`; próxima chamada cria `attempt=2`.
- `test_purchase_requires_confirm_and_confirms_all_shipments_with_price_mismatch`: sem `confirm` erro; compra chama IDs de todos envios `pending`; resposta released com `purchase_price` diferente → status released, `price_mismatch=True` no resumo, sem nova compra; rejeição definitiva (ex.: saldo insuficiente) volta a `pending` com código sanitizado; segunda chamada idempotente sem chamar provider; timeout → `purchase_uncertain` e bloqueia nova compra; `sync` com tracking `pending` volta `pending`; tracking `released` vira `released`.
- `test_generate_uncertain_blocks_until_sync_or_webhook`: timeout → `generate_uncertain`; `sync` tracking `generated` → `generated`; tracking `released` → `released`; resposta definitiva `False` volta `released` com código; chamada idempotente em `generated` não chama provider.
- `test_print_requires_generated_and_returns_provider_url`: `released` bloqueia; `generated` retorna URL validada; erro do provider sanitizado.
- `test_sync_applies_events_and_never_regresses`: chamadas com tracking para todos IDs; status `posted`/`delivered` atualizam datas; `cancelled` terminal; evento antigo não regride (usar `apply_shipment_status`).
- `test_apply_shipment_status_matrix`: casos `pending→released`, `released→posted` (skip), `posted→undelivered→delivered`, `generated→cancelled`, `delivered` não regride, status desconhecido ignora, timestamp antigo ignora.
- `test_shipment_capabilities_reflect_state_connection_origin_and_blockers`: pedido não pago bloqueia; conexão ausente/escopos antigos bloqueia; origem sem documento bloqueia; cada status libera apenas a ação correspondente (`pending` compra, `released` gera, `generated` imprime, `cart_uncertain` só descarta, `purchase_uncertain`/`generate_uncertain` só sincroniza); `price_mismatch` não bloqueia geração/impressão.
- `test_fulfillment_email_aggregation_for_multiple_volumes`: dois volumes; um posted/outro released → nenhum e-mail; ambos posted → enfileira `order_posted`; ambos delivered → `order_delivered`; volume `cancelled`/`expired`/`cart_failed` é excluído de ativos; mudança para `delivered` reavalia; `queue_order_email` idempotente (mock `orders.tasks.send_order_email.delay` e captureOnCommitCallbacks).

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd api && python manage.py test shipping.tests.test_fulfillment_services --noinput`
Expected: FAIL por módulo/funções ausentes.

- [ ] **Step 3: Implementar serviço**

Criar `fulfillment_services.py` com helpers privados e funções da Interfaces. Usar `transaction.atomic`/`select_for_update` somente para ler/gravar estado e locks; chamadas HTTP fora de transação. Usar `copy.deepcopy` para snapshots quando necessário; nunca alterar `Order`. Para mapeamento de produtos por volume, usar `order.local_boxes_snapshot[i]["units"]` -> `line_index` -> `order.items` ordenados por `sort_order` (contar quantidades por item no volume); se contagem não fechar com a quantidade total do pedido ou pacotes não corresponderem, lançar `MelhorEnvioDomainError("melhor_envio_volume_mapping_unavailable", ...)` sem chamar provedor. Para `provider_packages_snapshot` usar dimensões/weight/insurance de cada pacote; fallback para `local_boxes_snapshot` quando provider packages vazio? Spec manda usar cotação; bloquear se ausentes.
Adicionar códigos de erro em `ERROR_DETAILS`/`ERROR_STATUS` em `melhor_envio_services.py` conforme usados (`melhor_envio_order_not_paid`, `melhor_envio_origin_incomplete`, `melhor_envio_cart_already_exists`, `melhor_envio_cart_uncertain`, `melhor_envio_cart_not_found`, `melhor_envio_volume_mapping_unavailable`, `melhor_envio_purchase_not_ready`, `melhor_envio_purchase_uncertain`, `melhor_envio_generate_not_ready`, `melhor_envio_generate_uncertain`, `melhor_envio_print_not_ready`, `melhor_envio_status_invalid`).
Ajustar `orders/selectors.py` `admin_order_detail`/`_detail_queryset` para prefetch `melhor_envio_shipments` se necessário (detalhe admin usa `order.items`; serialização chamada por view pode consultar shipments por query; aceitável, mas prefetch evita N+1).

- [ ] **Step 4: Rodar testes do serviço**

Run: `cd api && python manage.py test shipping.tests.test_fulfillment_services --noinput`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/shipping/fulfillment_services.py api/shipping/melhor_envio_services.py api/shipping/tests/test_fulfillment_services.py api/orders/selectors.py
git commit -m "Implementa serviço de carrinho, compra e etiqueta Melhor Envio"
```

---

### Task 5: E-mails de postagem e entrega

**Files:**
- Modify: `api/orders/notifications.py`
- Create: `api/orders/templates/orders/email/order_posted_subject.txt`
- Create: `api/orders/templates/orders/email/order_posted_message.txt`
- Create: `api/orders/templates/orders/email/order_posted_message.html`
- Create: `api/orders/templates/orders/email/order_delivered_subject.txt`
- Create: `api/orders/templates/orders/email/order_delivered_message.txt`
- Create: `api/orders/templates/orders/email/order_delivered_message.html`
- Modify: `api/orders/tests/test_email_notifications.py`

**Interfaces:**
- Consumes: `OrderEmailNotification.Kind.POSTED/DELIVERED`, `queue_order_email`, `deliver_order_email`, `TEMPLATE_PREFIXES`.
- Produces:
  - `TEMPLATE_PREFIXES` inclui `POSTED: "orders/email/order_posted"` e `DELIVERED: "orders/email/order_delivered"`.
  - `_delivery_context` inclui `tracking_code`, `tracking_url`, `posted_at`, `delivered_at` (formatados; URL só se válida https/http; sem inventar código).
  - Assuntos: `Seu pedido <id> foi enviado — Amante Picanha` e `Seu pedido <id> foi entregue — Amante Picanha`.
  - Textos/HTML: informam pedido, comprador, código de rastreio quando houver, link de rastreio quando houver, data do evento, link do pedido; HTML escapa dados e mantém logo inline; texto literal como os templates atuais.

- [ ] **Step 1: Escrever testes falhando de templates/entrega**

Em `OrderEmailTemplateTests` adicionar:
- `test_posted_email_text_html_and_subject`: render com `tracking_code`, `tracking_url`, `posted_at`; confere assunto, menções a “enviado/postado”, código, URL, pedido, HTML escapado/logo, texto sem escape HTML.
- `test_delivered_email_text_html_and_subject`: equivalente com “entregue”, `delivered_at`; sem tracking mostra texto alternativo seguro sem inventar código.
Em `OrderEmailDeliveryTests` adicionar:
- `test_deliver_posted_and_delivered_emails_use_new_kinds_and_context`: cria `MelhorEnvioShipment` (via helper mínimo) com tracking; cria notificação POSTED/DELIVERED, chama `deliver_order_email`, confere `message.to`, subject, body com rastreio e link; `OrderEmailNotification` status SENT; chamada duplicada não reenvia.
- `test_delivery_context_rejects_unsafe_tracking_url`: URL `javascript:` ou texto inválido não aparece no corpo/link.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd api && python manage.py test orders.tests.test_email_notifications --noinput`
Expected: FAIL por templates/prefixos/contexto ausentes.

- [ ] **Step 3: Implementar**

Adicionar prefixos; em `_delivery_context`, buscar envios da tentativa atual (maior `attempt`? usar shipments ordenados; pegar primeiro tracking_code/tracking_url disponível e datas posted_at/delivered_at relevantes; se múltiplos, usar o mais recente ou menor volume? Definir: primeiro envio com tracking e data do evento; para posted/delivered, usar a data do evento do envio que completou a condição ou a mais recente; manter determinístico). Validar `tracking_url` com `urlsplit` (`http`/`https`, sem credenciais, <= 500) antes de incluir; senão string vazia. Criar templates copiando estrutura visual dos existentes (`order_paid_*`), com textos fixos e condicionais `{% if tracking_code %}` / `{% if tracking_url %}`. Atualizar testes de templates existentes se o contexto mudar (não deve quebrar).

- [ ] **Step 4: Rodar testes e commit**

Run: `cd api && python manage.py test orders.tests.test_email_notifications --noinput`
Expected: PASS.

```bash
git add api/orders/notifications.py api/orders/templates/orders/email/order_posted_* api/orders/templates/orders/email/order_delivered_* api/orders/tests/test_email_notifications.py
git commit -m "Adiciona e-mails de postagem e entrega do pedido"
```

---

### Task 6: API administrativa de fulfillment e resumo no detalhe do pedido

**Files:**
- Modify: `api/shipping/http.py`
- Modify: `api/orders/http.py`
- Create: `api/orders/melhor_envio_views.py`
- Modify: `api/orders/management_urls.py`
- Modify: `api/orders/tests/test_order_creation.py` (chaves do detalhe)
- Create: `api/shipping/tests/test_fulfillment_api.py`

**Interfaces:**
- Consumes: funções de `shipping.fulfillment_services` (Task 4), `shipping.http.serialize_melhor_envio_order`, `serialize_order_detail`, `admin_order_detail`, `admin_user_or_error`, `parse_json_object`/`parse_optional_json_object`, `error_response`, `field_error_response`.
- Produces:
  - `serialize_order_detail(order, *, now=None, include_melhor_envio=False)` inclui `"melhor_envio": serialize_melhor_envio_order(order)` somente quando `include_melhor_envio=True`; views administrativas (detalhe, cancelamento e ações) passam `include_melhor_envio=True`, enquanto as views do cliente (`/api/orders/...`) mantêm o contrato atual sem `melhor_envio`.
  - Rotas em `orders/management_urls.py`:
    - `POST <order_id>/melhor-envio/cart/` → `{"order": serialize_order_detail(order)}`
    - `POST <order_id>/melhor-envio/discard-uncertain/` → `{"order": ...}`
    - `POST <order_id>/melhor-envio/purchase/` → `{"order": ...}`
    - `POST <order_id>/melhor-envio/generate/` → `{"order": ...}`
    - `POST <order_id>/melhor-envio/print/` → `{"url": str}`
    - `POST <order_id>/melhor-envio/sync/` → `{"order": ...}`
  - Todas exigem admin/CSRF via `admin_user_or_error` + método POST; corpo JSON estrito (cart aceita `{}` ou `{"invoice_key": str}`; discard/purchase exigem `{"confirm": true}`; generate/print/sync corpo vazio ou `{}`), erros via mapeamento existente (`MelhorEnvioDomainError` → status/código/detail; `ShippingValidationError` → 400; `DatabaseError` → 409 `request_conflict`; `OrderNotFound`/`order_not_found` 404).

- [ ] **Step 1: Escrever testes falhando da API**

Criar `api/shipping/tests/test_fulfillment_api.py` usando `OrderAPITestBase`/`APITestCase`, criando pedido pago + origem com documento + conexão scopes novos + serviço habilitado; mockar `shipping.fulfillment_services` chamadas diretas (ou cliente) para focar contrato HTTP. Em `shipping/http.py` (Task 6), `serialize_melhor_envio_order(order, *, now=None)` retorna `{version, attempt, invoice_key, price_mismatch, blocked_code, can_add_to_cart, can_purchase, can_generate, can_print, can_sync, can_discard_uncertain, shipments:[{id, attempt, volume_index, status, status_label, remote_order_id, protocol, cart_price, purchase_price, tracking_code, tracking_url, last_error_code, status_changed_at, created_at, updated_at}]}` usando `shipment_capabilities`; `status_label` vem de `SHIPMENT_STATUS_LABELS`. Cobrir:
- `test_admin_auth_csrf_and_order_ownership`: sem login 401; usuário comum 403 `admin_access_denied`; admin sem CSRF 403 `csrf_failed`; pedido inexistente 404 `order_not_found`; todos endpoints rejeitam GET 405; corpo extra → 400 `non_field_errors`; respostas privadas/no-store.
- `test_cart_endpoint_accepts_optional_invoice_key_and_returns_order_detail`: `POST {}` chama serviço com `invoice_key=""`; `POST {"invoice_key":"<44>"}` válido; chave inválida 400 `fields.invoice_key`; resposta `order.melhor_envio` com chaves exatas e `version`; sem vazar tokens/segredos/payload bruto.
- `test_purchase_discard_generate_sync_require_confirm_and_return_updated_order`: `confirm` ausente/false → 400 `fields.confirm` para purchase/discard; chamadas válidas retornam detalhe atualizado; erros do provedor/estado (`MelhorEnvioDomainError`, `ShippingValidationError`) mapeados para status/código sanitizado; `DatabaseError` → 409 `request_conflict`.
- `test_print_returns_validated_url_and_never_persists_it`: sucesso 200 `{"url": ...}`; URL inválida do serviço vira 502 `melhor_envio_invalid_response` (via serviço/cliente); não grava campo no pedido.
- `test_management_order_detail_serializes_shipment_summary_while_customer_detail_stays_unchanged`: `GET /api/management/orders/<id>/` inclui `melhor_envio` com chaves exatas/version; `GET /api/orders/<id>/` (dono) e `POST /api/orders/<id>/cancel/` continuam sem `melhor_envio` e com o contrato anterior; listas não mudam.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd api && python manage.py test shipping.tests.test_fulfillment_api orders.tests.test_order_creation --noinput`
Expected: FAIL por rotas/serialização ausentes.

- [ ] **Step 3: Implementar serialização, views e rotas**

Em `shipping/http.py`: `serialize_melhor_envio_order(order, *, now=None)` usando `shipment_capabilities` e `SHIPMENT_STATUS_LABELS` de `fulfillment_services`, serializando shipments com dinheiro `.2f`, timestamps ISO, URL validada, status_label. Em `orders/http.py`: adicionar `include_melhor_envio: bool = False` em `serialize_order_detail` e importar localmente `serialize_melhor_envio_order` só quando solicitado. Criar `orders/melhor_envio_views.py` com classes/endpoints e dispatch admin; atualizar `orders/management_urls.py`; nos views administrativos (`ManagementOrderDetailView`, `ManagementOrderCancelView` e ações novas) chamar `serialize_order_detail(..., include_melhor_envio=True)`; views do cliente continuam no default. Atualizar testes de chaves/detalhe somente do administrativo.

- [ ] **Step 4: Rodar testes e commit**

Run: `cd api && python manage.py test shipping.tests.test_fulfillment_api orders.tests.test_order_creation --noinput`
Expected: PASS.

```bash
git add api/shipping/http.py api/orders/http.py api/orders/melhor_envio_views.py api/orders/management_urls.py api/orders/tests/test_order_creation.py api/shipping/tests/test_fulfillment_api.py
git commit -m "Expõe ações administrativas de envio Melhor Envio"
```

---

### Task 7: Webhook assinado, processamento e limpeza

**Files:**
- Create: `api/shipping/webhook_services.py`
- Create: `api/shipping/webhook_views.py`
- Modify: `api/shipping/urls.py`
- Modify: `api/shipping/tasks.py`
- Create: `api/shipping/tests/test_webhooks.py`
- Modify: `api/config/settings.py`
- Modify: `api/config/settings.py` beat schedule (`CELERY_BEAT_SCHEDULE`)
- Modify: `api/shipping/tests/test_tasks.py` (se existir; senão create/update)
- Modify: `deploy/.env.example` / `deploy/README.md` (documentar retenção/limite e URL)

**Interfaces:**
- Consumes: `MelhorEnvioWebhookEvent`, `MelhorEnvioShipment`, `apply_shipment_status`, `queue_fulfillment_emails`, `parse_cart_tag`; `MELHOR_ENVIO_CLIENT_SECRET` via `get_melhor_envio_runtime`.
- Produces:
  - Settings: `MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES` (default 65536), `MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS` (default 30), `MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS` (default 5).
  - `shipping.webhook_services.verify_signature(raw_body: bytes, signature: str, secret: str) -> bool` (HMAC-SHA256 raw body, aceita base64 ou hex, `hmac.compare_digest`, rejeita vazio/inválido).
  - `shipping.webhook_services.parse_webhook_payload(raw_body) -> dict` (JSON objeto estrito, evento `order.<status>` conhecido? eventos desconhecidos podem ser aceitos e ignorados; valida `data` dict, tamanhos/constraints, `tags` lista limitada).
  - `shipping.webhook_services.store_webhook_event(payload, *, now=None) -> tuple[MelhorEnvioWebhookEvent, bool]` (dedupe key estável `sha256` de `event` + `data.id` + `data.status` + timestamp relevante; payload sanitizado somente campos conhecidos: id/protocol/status/tracking/self_tracking/tracking_url/tags/timestamps/user_id; sem dados brutos extras).
  - `shipping.webhook_services.apply_webhook_event(event_id, *, now=None) -> dict` (lock event; se processed/ignored ignora; busca shipment por `remote_order_id=data.id`, fallback parse de `tags` com `parse_cart_tag`; se não achar marca ignored; chama `apply_shipment_status`; `queue_fulfillment_emails(order)`; marca processed; falha DatabaseError/retryável deixa/failed com attempts; retry Celery).
  - `shipping.webhook_services.cleanup_webhook_events(*, now=None) -> int`.
  - `shipping.webhook_views.MelhorEnvioWebhookView(View)`: `http_method_names=["post"]`, `csrf_exempt`, content-type JSON, lê corpo bruto limitado (413), exige assinatura válida (401/403 sem gravar), parseia, `store_webhook_event` + enfileira task `shipping.tasks.process_melhor_envio_webhook_event.delay(event.pk)` após commit? (envio rápido; `transaction.on_commit`), responde `200 {"status":"ok"}` (ou 200 para evento desconhecido/ignorado); nunca processa sincronamente pesado.
  - Task `shipping.tasks.process_melhor_envio_webhook_event(event_id)` com max_retries=3/DB errors e retry; `shipping.tasks.cleanup_melhor_envio_webhook_events`; beat schedule adicionar `melhor_envio_cleanup_webhooks` diário (ex.: `crontab(minute=45, hour=4)`).

Regras de status a implementar no webhook:
- Eventos conhecidos `order.created|pending|released|generated|received|posted|delivered|cancelled|undelivered|paused|suspended` (e `expired`? docs list `order.pending` etc; tratar `order.expired`/status `expired` se payload trouxer).
- Assinatura inválida/ausente não cria linha nem chama task; corpo inválido/sem assinatura idêntico; resposta não vaza segredo/payload.
- Dedupe garante retries do Melhor Envio não duplicam e-mail/transição; evento desconhecido sem shipment marcado ignorado e 200.
- Fallback tags: se `data.id` não casa, parse de cada tag no formato exato `amante:<uuid>:a<int>:v<int>`; escolhe shipment correspondente; tags ambíguas/inválidas não escolhem; se nenhum, ignorado.
- `order.posted` -> status `posted`, `posted_at` do payload se válido; `order.delivered` -> `delivered`, `delivered_at`; `order.pending/released/generated/received/cancelled/undelivered/paused/suspended` atualizam status/data correspondente; usar `apply_shipment_status` com timestamp/`received_at`.
- Nunca dispara e-mail em evento `order.created/pending/released/generated/received/cancelled/undelivered/paused/suspended`; apenas reavaliação por `queue_fulfillment_emails` pode enfileirar posted/delivered após atualização.

- [ ] **Step 1: Escrever testes falhando do webhook/tasks**

Criar `api/shipping/tests/test_webhooks.py` (usar `OrderAPITestBase`, criar pedido pago + shipments via ORM, `override_settings(MELHOR_ENVIO_CLIENT_SECRET="webhook-secret", ...)`):
- `test_webhook_requires_valid_signature_base64_and_hex`: sem header → 401/403 e nenhum evento; assinatura errada → rejeita; HMAC base64 e hex válidos com mesmo corpo bruto → 200; runtime desativado/não configurado → 503 sem gravar; evento desconhecido assinado → 200 e `ignored`; corpo > limite → 413; JSON inválido assinado → 400; GET → 405; sem CSRF.
- `test_webhook_stores_sanitized_event_dedupes_and_enqueues_task`: evento `order.posted` válido grava campos conhecidos, `dedupe_key` estável, `processing_status=received`, enfileira task em on_commit; reenvio idêntico retorna 200 sem novo evento/task; payload com campos extras/PII não persiste extras; logs sem segredo.
- `test_process_posted_and_delivered_sends_one_email_per_order`: dois shipments mesma tentativa; posted só no primeiro não envia; ambos posted → `OrderEmailNotification(kind=posted)` pendente/enviado após task; duplicated webhook não duplica; delivered após ambos → delivered email; e-mails para `order.user.email`; tracking code/url/time no contexto.
- `test_webhook_lookup_by_remote_id_and_tag_fallback_volume_disambiguation`: shipment com `remote_order_id` casa por id; shipment sem id/sem match de id casa por tag `amante:<order>:a2:v1` escolhendo volume certo; tag só com order id não casa; tag de outro pedido/attempt não casa; evento sem shipment vira ignored sem e-mail.
- `test_out_of_order_and_terminal_events_do_not_regress_or_resend`: aplica delivered e depois posted antigo (menor timestamp) não regride; cancelled depois delivered ignorado; undelivered/paused/suspended seguem matriz e não disparam e-mail; duplicate status não enfileira e-mail novo; `sync`/webhook evaluation after cancelled excludes volume and sends delivered if remaining active delivered.
- `test_process_task_retries_database_errors_and_cleanup_removes_old_events`: patch `apply_webhook_event`/DB; task retry; cleanup remove eventos `processed/ignored` mais antigos que retenção e preserva recentes/processing; beat schedule contém tasks; resposta de task `ok`/`ignored`.

Atualizar `api/shipping/tests/test_tasks.py` (se existir) para registrar novas tasks/beat; verificar `api/config/settings.py` settings de limite/retenção e `deploy/.env.example`.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd api && python manage.py test shipping.tests.test_webhooks --noinput`
Expected: FAIL por módulo/rota/tasks ausentes.

- [ ] **Step 3: Implementar settings, serviços, view, task e beat**

Adicionar settings em config; implementar `webhook_services.py` com HMAC usando `hmac.new(secret.encode(), raw_bytes, hashlib.sha256).digest()` e comparação de `signature` decodificada base64/hex; sanitização de payload; view `csrf_exempt`; URL em `shipping/urls.py` ANTES de `quotes/<quote_id>`? path `webhooks/melhor-envio/` não conflita, mas registrar; task e beat; cleanup. Atualizar `deploy/.env.example`/`deploy/README.md` com variáveis `MELHOR_ENVIO_WEBHOOK_*` e instrução de cadastro da URL no painel.

- [ ] **Step 4: Rodar testes e commit**

Run: `cd api && python manage.py test shipping.tests.test_webhooks shipping.tests.test_tasks --noinput` (ajustar nome do módulo se `test_tasks` não existir)
Expected: PASS.

```bash
git add api/config/settings.py api/shipping/webhook_services.py api/shipping/webhook_views.py api/shipping/urls.py api/shipping/tasks.py api/shipping/tests/test_webhooks.py deploy/.env.example deploy/README.md
git commit -m "Recebe webhooks Melhor Envio e dispara e-mails de envio"
```

---

### Task 8: Contratos e ações no cliente frontend

**Files:**
- Modify: `web/src/api/orders.js`
- Modify: `web/src/api/orders.test.js`

**Interfaces:**
- Consumes: `requestJson`, `mutate`, `ensureCsrfToken`, `clearCsrfToken`, `failure`, `writeFailure`, `validOrderDetail`, `parseDetailResponse`.
- Produces em `orders.js`:
  - `ENDPOINTS.managementMelhorEnvioCart(id)`, `...DiscardUncertain`, `...Purchase`, `...Generate`, `...Print`, `...Sync` apontando para `/api/management/orders/<id>/melhor-envio/.../`.
  - Schema estrito `validOrderMelhorEnvio(value) -> bool`; `DETAIL_KEYS` do cliente permanece sem `melhor_envio` e `MANAGEMENT_DETAIL_KEYS = [...DETAIL_KEYS, 'melhor_envio']` é usado por `validManagedOrderDetail(order)` e por `fetchManagedOrder`/`cancelManagedOrder`/ações (somente o detalhe administrativo inclui `melhor_envio`). Validação de `melhor_envio`:
    `{version, attempt, invoice_key, price_mismatch, blocked_code, can_add_to_cart, can_purchase, can_generate, can_print, can_sync, can_discard_uncertain, shipments:[{id,attempt,volume_index,status,status_label,remote_order_id,protocol,cart_price,purchase_price,tracking_code,tracking_url,last_error_code,status_changed_at,created_at,updated_at}]}` com strings/dinheiro nullable/formato/timestamps/status label map e coerência de `shipments` (`attempt` etc).
  - `addManagedOrderToMelhorEnvioCart(id, { invoiceKey = '' } = {}) -> {kind:'ok', order}` (POST JSON `{invoice_key}` com CSRF; mesmo tratamento de erro de `cancelManagedOrder`); `discardManagedOrderMelhorEnvioUncertain(id)` (POST `{confirm:true}`); `purchaseManagedOrderMelhorEnvio(id)` (POST `{confirm:true}`); `generateManagedOrderMelhorEnvioLabel(id)` (POST `{}`); `printManagedOrderMelhorEnvioLabel(id) -> {kind:'ok', url}` validando `{url}` como string https/http; `syncManagedOrderMelhorEnvio(id)` (POST `{}`).
  - Erros `Melhor Envio` no `ERROR_KINDS` existente incluir novos códigos ou mapeamento seguro para `kind`/`code` (sem perder detail); `validOrderDetail` update exige `melhor_envio` em todos pedidos (backend passa a sempre enviar).

- [ ] **Step 1: Escrever testes falhando em `orders.test.js`**

Atualizar fixtures `DETAIL` (cliente) sem `melhor_envio` e `MANAGED_DETAIL` administrativo com `melhor_envio` completo (mais `MANAGED_DETAIL_KEYS`). Testes:
- `validates melhor_envio summary and shipments strictly`: aceita completo; rejeita campo extra/faltando, `price_mismatch` não bool, `shipments` com status inválido, `volume_index` negativo, preço inválido, `tracking_url` não http(s), label divergente, `blocked_code` > limite, `created_at` inválido; `validManagedOrderDetail` rejeita sem `melhor_envio`; `validOrderDetail` continua rejeitando detalhe administrativo com `melhor_envio` (contrato do cliente inalterado).
- `posts management shipment actions with CSRF and parses updated order`: mock de fetch/CSRF; cada função verifica URL, método POST, body (`{}`/`{invoice_key}`/`{confirm:true}`), header `X-CSRFToken`; resposta de sucesso com `order` atualizado; print valida `{url}` e rejeita URL inválida/campo extra; erros 400/409/403/401 mapeiam como `cancelManagedOrder` (incluindo `validation` fields, `review`, `reauthorization_required`, etc.).
- `rejects malformed shipment action responses as invalid_response`: para add/purchase/generate/discard/sync com `order` inválido; print sem `url`/com URL externa maliciosa.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd web && npx vitest run src/api/orders.test.js`
Expected: FAIL por contratos/funções ausentes.

- [ ] **Step 3: Implementar em `orders.js`**

Adicionar endpoints, validadores estritos (`validManagedOrderDetail`/`validOrderMelhorEnvio`, mantendo `validOrderDetail` do cliente) e funções; `ERROR_KINDS` incluir códigos como `melhor_envio_order_not_paid: 'order_not_paid'`, `melhor_envio_origin_incomplete: 'origin_incomplete'`, `melhor_envio_cart_uncertain: 'cart_uncertain'`, etc. (fallback para `http` já existe). Garantir que `parseDetailResponse` continue validando `{order}` para cliente e ganhe variante/parâmetro estrito para management.

- [ ] **Step 4: Rodar testes e commit**

Run: `cd web && npx vitest run src/api/orders.test.js`
Expected: PASS.

```bash
git add web/src/api/orders.js web/src/api/orders.test.js
git commit -m "Adiciona cliente de ações Melhor Envio no pedido administrativo"
```

---

### Task 9: UI administrativa do envio no detalhe do pedido

**Files:**
- Create: `web/src/components/AdminMelhorEnvioShipment.jsx`
- Create: `web/src/components/AdminMelhorEnvioShipment.test.jsx`
- Modify: `web/src/pages/ManagementOrders.jsx`
- Modify: `web/src/pages/ManagementOrders.test.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- Consumes: funções da Task 8 (`addManagedOrderToMelhorEnvioCart`, `discardManagedOrderMelhorEnvioUncertain`, `purchaseManagedOrderMelhorEnvio`, `generateManagedOrderMelhorEnvioLabel`, `printManagedOrderMelhorEnvioLabel`, `syncManagedOrderMelhorEnvio`), `formatBRL`, `paymentMethodLabel` não necessário; `AuthAlert`.
- Produces: `AdminMelhorEnvioShipment({ order, onOrderChange, onError })` renderizado em `ManagementOrders.jsx` no detalhe do pedido; estado local de `invoice_key` (inicia do resumo), confirmação inline de compra, erro/aviso e link de impressão; chama `onOrderChange(result.order)` para atualizar `detail.order` e recarrega lista quando necessário.

UI/regras:
- Título “Envio pelo Melhor Envio”.
- Se `order.status !== 'paid'`: aviso “Disponível após a confirmação do pagamento.” e nenhum botão de envio.
- Se pago:
  - mostrar `blocked_code` traduzido em mensagem segura (mapa local) sem expor códigos crus quando houver; se `can_add_to_cart`: campo `Chave da NF-e (opcional, 44 dígitos)` com `inputMode="numeric"`, `maxLength=44`, hint “Sem NF-e será usada declaração de conteúdo.” e botão `Adicionar ao carrinho`; valida 44 dígitos localmente ou vazio; envia chave; loading desabilita.
  - lista de shipments com volume/status_label/protocolo/preço/rastreio (`tracking_code` + link `tracking_url` target blank rel noopener); estado `cart_uncertain` mostra aviso de conferir o carrinho e botão `Liberar nova tentativa` que abre confirmação inline (checkbox ou botão confirmar) antes de enviar discard; `cart_failed` mostra erro e permite editar chave/tentar de novo se `can_add_to_cart`.
  - `can_purchase`: bloco de confirmação inline exibindo `Total: formatBRL(soma cart_price dos shipments)` e “O valor será debitado da carteira do Melhor Envio.” com botões `Confirmar compra` e `Cancelar`; somente `Confirmar compra` chama purchase; envia `confirm:true` pela função; loading desabilita; `purchase_uncertain` mostra aviso e botão `Atualizar status` (não botão comprar).
  - `can_generate`: botão `Gerar etiqueta`; `generate_uncertain` mostra aviso e `Atualizar status`.
  - `can_print`: botão `Obter link de impressão`; após sucesso mostra `<a href={url} target="_blank" rel="noopener noreferrer">Abrir etiqueta</a>`; se falhar mostra erro sanitizado sem apagar outros dados.
  - `can_sync`: botão `Atualizar status`; loading/status.
  - `price_mismatch`: aviso “O valor cobrado na compra difere do valor do carrinho.” com valores `cart_price`/`purchase_price`, sem bloquear geração/impressão.
- Em `ManagementOrders.jsx`: passar `AdminMelhorEnvioShipment` no detalhe `detail.phase === 'ready'`; `onOrderChange` atualiza `detail` para `{phase:'ready', order: nextOrder, error:null}`; erros de ação via AuthAlert/`actionError` existente sem derrubar pedido; após ação que altera status/pedido atualizar lista com `setAttempt`? Recarregar detalhe via função retornada; manter filtros.
- Estilos em `styles.css` mínimos (`admin-melhor-envio`, `shipment-list`, reutilizar classes `order-detail-totals`, `account-actions`, `shipping-details` se possível).

- [ ] **Step 1: Escrever testes falhando do componente e integração**

Em `AdminMelhorEnvioShipment.test.jsx` (mockar `../api/orders.js` e `../auth/useAuth.js` se necessário):
- pedido não pago mostra aviso e nenhum botão de envio/add.
- pedido pago com `can_add_to_cart` mostra campo NF-e opcional + hint; enviar vazio chama `addManagedOrderToMelhorEnvioCart(id, {invoiceKey:''})`; enviar 44 dígitos chama com chave; chave curta mostra erro local e não chama API; erro de API mostra alerta.
- `cart_uncertain` mostra aviso e não mostra comprar; botão `Liberar nova tentativa` exige confirmação inline e chama discard com `confirm:true`; `cart_failed` mostra erro e permite tentar de novo.
- `pending`/`can_purchase` mostra preço da soma e confirmação; clicar `Comprar frete` não chama API; confirmar chama purchase; cancelar fecha; `purchase_uncertain` não mostra confirmar compra, mostra `Atualizar status`; `released` mostra `Gerar etiqueta`; `generate_uncertain` só sync; `generated` mostra `Obter link de impressão`; sucesso mostra link `Abrir etiqueta` com target/rel; falha mostra alerta.
- `price_mismatch` mostra aviso com `cart_price`/`purchase_price` e mantém botão gerar/print; rastreio/tracking_url vira link safe (URL inválida não vira link); botões desabilitados durante promessa pendente.
- Em `ManagementOrders.test.jsx`: atualizar `detail` fixture com `melhor_envio`; adicionar teste que abre detalhe pago com `can_add_to_cart`, preenche NF-e, adiciona ao carrinho e vê resumo atualizado; ações atualizam detalhe e preservam lista/filtros; erro de ação mostra alerta acessível.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `cd web && npx vitest run src/components/AdminMelhorEnvioShipment.test.jsx src/pages/ManagementOrders.test.jsx`
Expected: FAIL por componente/seção ausentes.

- [ ] **Step 3: Implementar componente e integrar**

Criar componente com estados de pending/confirmação/erro; usar `useEffect` para sincronizar `invoice_key` quando `order.melhor_envio.invoice_key` mudar (reset ao trocar order id); handlers assíncronos com mounted/AbortController quando aplicável (ações POST não abortar? evitar setState após unmount); mensagens de erro via mapa seguro baseado em `result.code`/`result.fields`; não exibir tokens/detalhes crus. Integrar em `ManagementOrders.jsx`, atualizar fixtures/testes e CSS.

- [ ] **Step 4: Rodar testes e commit**

Run: `cd web && npx vitest run src/components/AdminMelhorEnvioShipment.test.jsx src/pages/ManagementOrders.test.jsx src/pages/Management.test.jsx`
Expected: PASS.

```bash
git add web/src/components/AdminMelhorEnvioShipment.jsx web/src/components/AdminMelhorEnvioShipment.test.jsx web/src/pages/ManagementOrders.jsx web/src/pages/ManagementOrders.test.jsx web/src/styles.css
git commit -m "Adiciona fluxo de envio Melhor Envio no pedido administrativo"
```

---

### Task 10: Documentação operacional, verificação completa e commit final

**Files:**
- Modify: `deploy/README.md`
- Modify: `deploy/.env.example`
- Modify: `docs/superpowers/specs/2026-12-26-melhor-envio-fulfillment-design.md` (registrar status/decisões finais se necessário)
- Maybe `.github/workflows/ci-cd.yml` only if needed (não alterar sem necessidade)

**Interfaces:**
- Consumes: tudo das Tasks 1–9.
- Produces: documentação de escopos, origem/documento/NF-e, URL do webhook, variáveis `MELHOR_ENVIO_WEBHOOK_*`, comportamento sandbox/produção, comandos de verificação e roteiro de teste manual (sandbox e produção baixo valor + cancelamento manual).

- [ ] **Step 1: Atualizar documentação operacional**

Em `deploy/README.md`: adicionar seção “Melhor Envio: compra de etiqueta e webhooks” com:
- escopos novos e necessidade de reconectar a conta;
- URL pública `https://<host>/api/shipping/webhooks/melhor-envio/` cadastrada em Integrações > Área Dev do mesmo app que gera etiquetas;
- `MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES` (65536), `MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS` (30), `MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS` (5);
- documento do remetente obrigatório para envio; chave NF-e opcional por pedido/declaração de conteúdo; saldo da carteira em produção; instabilidade conhecida do sandbox em `/api/v2/me/cart`;
- aviso de que compra/geração não são automáticas e `cart_uncertain` exige conferência manual.
Em `deploy/.env.example`: adicionar as três variáveis comentadas com defaults, se o arquivo listar settings equivalentes.

- [ ] **Step 2: Rodar verificações completas**

```bash
cd api && python manage.py check && python manage.py makemigrations --check --dry-run && python manage.py test shipping orders --noinput
cd web && npm test -- --run && npm run lint && npm run build
git diff --check
```

Expected: `check` OK, `No changes detected`, testes Python OK, Vitest OK, lint sem novos erros (warnings pré-existentes aceitáveis), build OK, diff check limpo.

- [ ] **Step 3: Atualizar/ajustar casos residuais e rodar suítes relacionadas**

Se algum teste existente falhar por novos campos/constraints (ex.: `orders` detail com `melhor_envio`, `ManagementShipping` origin, `ManagementOrders` detail), corrigir fixtures sem relaxar validações. Rodar `cd api && python manage.py test payments --noinput` se `serialize_order_detail`/models tocar pagamentos; rodar suíte completa da API se tempo/disponibilidade permitirem e registrar o que foi executado.

- [ ] **Step 4: Commit final**

```bash
git add deploy/README.md deploy/.env.example docs/superpowers/specs/2026-12-26-melhor-envio-fulfillment-design.md
git commit -m "Documenta operação do fluxo Melhor Envio"
```

Não fazer push; informar commit(s), testes executados, limitações do sandbox e pré-requisitos manuais (escopos, webhook no painel, saldo, documento de origem).
