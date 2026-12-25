# E-mails automáticos de pedido — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enviar um e-mail de pedido criado e outro de pagamento confirmado, de forma assíncrona, idempotente e recuperável.

**Architecture:** Uma notificação persistida por pedido + tipo é criada na transação do evento; após o commit o Celery envia o e-mail usando templates HTML/texto. Falhas ficam registradas para reenvio por retry e por um sweep periódico no beat.

**Tech Stack:** Django 5.2, Anymail/Resend (backend existente), Celery + django-celery-beat, PostgreSQL.

**Spec:** `docs/superpowers/specs/2026-12-25-order-emails-design.md`

## Global Constraints

- Não bloquear nem falhar o checkout ou a confirmação de pagamento por causa do envio de e-mail.
- Replays de pedido e pagamentos duplicados não podem gerar segunda notificação nem segundo e-mail.
- E-mail pago só é criado na transição real para `Order.Status.PAID` (não em revisão, expirado, cancelado ou recusado).
- Nenhum dado de cartão, token ou payload do provedor pode aparecer nos e-mails ou notificações.
- Usar o backend configurado em `EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL` e o link
  `settings.ACCOUNTS_FRONTEND_BASE_URL/account/orders/<order_id>`.
- Templates em português, com HTML e texto, autoescape padrão do Django e sem `|safe`.
- Testes backend rodam com o PostgreSQL de teste configurado (`POSTGRES_*`).

## Review Focus

- Nome do comprador ou dos itens contendo HTML/script: deve aparecer escapado no HTML e literal no texto.
- Transação revertida depois de criar pedido: não deve sobrar notificação nem e-mail enfileirado.
- Broker indisponível no `on_commit`: o pedido/pagamento continua válido e a notificação fica pendente para a varredura.
- Falha repetida do provedor de e-mail: para após 5 tentativas com status `failed`, sem reenviar em rodadas futuras.
- Pagamento aprovado após expiração/revisão: fica `awaiting_payment` com revisão e não recebe e-mail de pagamento confirmado.

---

### Task 1: Modelo, templates e entrega do e-mail

**Files:**
- Modify: `api/orders/models.py`
- Create: `api/orders/notifications.py`
- Create: `api/orders/migrations/0003_orderemailnotification.py`
- Create: `api/orders/templates/orders/email/order_created_subject.txt`
- Create: `api/orders/templates/orders/email/order_created_message.txt`
- Create: `api/orders/templates/orders/email/order_created_message.html`
- Create: `api/orders/templates/orders/email/order_paid_subject.txt`
- Create: `api/orders/templates/orders/email/order_paid_message.txt`
- Create: `api/orders/templates/orders/email/order_paid_message.html`
- Test: `api/orders/tests/test_email_notifications.py`

**Interfaces:**
- Produces:
  - `OrderEmailNotification` com `Kind.CREATED = "order_created"`, `Kind.PAID = "order_paid"`, `Status.PENDING = "pending"`, `Status.SENT = "sent"`, `Status.FAILED = "failed"`, campos `order`, `kind`, `status`, `attempts`, `last_error_code`, `sent_at`, `created_at`, `updated_at`.
  - `orders.notifications.deliver_order_email(notification_id: int) -> bool`
  - `orders.notifications.OrderEmailDeliveryError`
  - `orders.notifications.MAX_DELIVERY_ATTEMPTS = 5`

- [ ] **Step 1: Write the failing template and delivery tests**

Create `api/orders/tests/test_email_notifications.py` with:
- `OrderEmailTemplateTests(SimpleTestCase)`: render `orders/email/order_created_subject.txt`, `order_created_message.txt`, `order_created_message.html`, `order_paid_subject.txt`, `order_paid_message.txt`, `order_paid_message.html` with context keys `order_id`, `buyer_name`, `items` (dicts com `name`, `variant_label`, `quantity`, `total_price`), `subtotal`, `shipping_amount`, `total`, `order_url`, `payment_deadline`, `paid_at`. Assert created text/HTML contêm "aguardando pagamento", itens, valores, prazo e URL; paid contém "Confirmamos o pagamento", `paid_at`, itens/totais e URL; HTML escapa `buyer_name="<script>alert(1)</script>"` e `item.name="Faca <Teste>"`; ambos mantêm o link no texto e no HTML.
- `OrderEmailDeliveryTests(OrderAPITestBase)` com `@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ACCOUNTS_FRONTEND_BASE_URL="https://app.example.test")` e helper que cria um pedido real via `make_single`, `use_priced_provider`, `create_quote` e `post_order`; `mail.outbox.clear()` no início dos testes de envio:
  - `test_deliver_created_email_marks_sent_and_does_not_duplicate`: cria `OrderEmailNotification(order=order, kind=CREATED)`; chama `deliver_order_email(pk)`; espera `True`, status `sent`, `sent_at` preenchido, `len(mail.outbox) == 1`, destinatário `order.user.email`, assunto com `order_id`, texto com "aguardando pagamento", `R$ 100,00`/`R$ 120,00` e `https://app.example.test/account/orders/{order.pk}`, alternativa `text/html` com o mesmo link; segunda chamada retorna `False` e `len(mail.outbox)` continua 1.
  - `test_deliver_paid_email_uses_paid_subject_and_date`: atualiza o pedido via `Order.objects.filter(pk=...).update(status=Order.Status.PAID, paid_at=timezone.now())`, cria notificação `PAID`, entrega e asserta assunto "Pagamento confirmado", corpo com "Confirmamos o pagamento" e link do pedido.
  - `test_duplicate_notification_kind_is_rejected`: criar a mesma combinação `(order, kind)` duas vezes dentro de `transaction.atomic()` levanta `IntegrityError`.
  - `test_delivery_failure_is_recorded_and_bounded`: com `patch("orders.notifications.EmailMultiAlternatives.send", side_effect=RuntimeError("smtp down"))`, cada chamada de `deliver_order_email` levanta `OrderEmailDeliveryError`; após 4 falhas `attempts == 4`, status `pending`, `last_error_code == "delivery_failed"`; na 5ª status `failed`; a 6ª retorna `False` sem chamar `send` de novo (total 5 chamadas).

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd api && python manage.py test orders.tests.test_email_notifications --noinput`
Expected: FAIL por templates, modelo e função `deliver_order_email` ausentes.

- [ ] **Step 3: Implement model, migration, templates and delivery**

Add `OrderEmailNotification` em `api/orders/models.py` com `UniqueConstraint(fields=("order", "kind"), name="orders_email_order_kind_once")`, checks de `kind`/`status` e índice `("status", "created_at")` chamado `orders_email_pending_idx`. Gere a migração com `cd api && python manage.py makemigrations orders` (arquivo `0003_orderemailnotification.py`).

Crie os templates com os assuntos exatos do spec, o link `{{ order_url }}`, botão HTML "Ver meu pedido" apontando para `{{ order_url }}`, estilo `background:#f6f1e7;color:#2d241d` e cartão branco como os e-mails de conta. Inclua saudação `Olá{% if buyer_name %}, {{ buyer_name }}{% endif %}!`, itens em lista, subtotal/frete/total, prazo no criado e data no pago, rodapé "Amante Picanha". Não use `|safe`.

Em `api/orders/notifications.py`, implemente:
- `MAX_DELIVERY_ATTEMPTS = 5`.
- `OrderEmailDeliveryError(Exception)`.
- helpers de formatação BRL (`R$ 1.234,56`) e data/hora local (`America/Sao_Paulo`, `%d/%m/%Y às %H:%M`) e nome do comprador a partir de `buyer_snapshot` (`full_name`, `legal_name`, `trade_name`, `responsible_name`).
- `deliver_order_email(notification_id)`: em `transaction.atomic()`, busca com `select_for_update(skip_locked=True).select_related("order", "order__user")`; retorna `False` se ausente ou status diferente de `pending`; monta contexto com `order.items.all()` e `effective_order_deadline(order)`; envia `EmailMultiAlternatives` com assunto, texto, alternativa HTML, `DEFAULT_FROM_EMAIL` e e-mail do usuário. Em sucesso marca `sent` e `sent_at`; em exceção incrementa `attempts`, grava `last_error_code="delivery_failed"`, marca `failed` ao atingir 5 e, fora do atomic, levanta `OrderEmailDeliveryError` da exceção original. Loga aviso sem dados sensíveis.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd api && python manage.py test orders.tests.test_email_notifications --noinput`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/orders/models.py api/orders/migrations/0003_orderemailnotification.py api/orders/notifications.py api/orders/templates/orders/email api/orders/tests/test_email_notifications.py docs/superpowers/specs/2026-12-25-order-emails-design.md docs/superpowers/plans/2026-12-25-order-emails.md
git commit -m "feat: adiciona base de e-mails de pedido"
```

---

### Task 2: Fila, varredura periódica e tarefas Celery

**Files:**
- Modify: `api/orders/notifications.py`
- Modify: `api/orders/tasks.py`
- Modify: `api/config/settings.py`
- Modify: `api/config/tests/test_celery_config.py`
- Modify: `api/orders/tests/test_tasks.py`
- Modify: `api/orders/tests/test_email_notifications.py`

**Interfaces:**
- Consumes: `OrderEmailNotification`, `deliver_order_email`, `OrderEmailDeliveryError` da Task 1.
- Produces:
  - `orders.notifications.queue_order_email(order: Order, kind: str) -> OrderEmailNotification`
  - `orders.notifications.enqueue_order_email(notification_id: int) -> bool`
  - `orders.notifications.dispatch_pending_order_emails(limit: int = 100) -> dict` retornando `{"pending": int, "queued": int}`
  - Tasks Celery `orders.tasks.send_order_email` e `orders.tasks.dispatch_pending_order_emails`
  - Entrada de beat `orders_dispatch_pending_emails` com schedule `60.0`.

- [ ] **Step 1: Write failing tests**

Em `orders.tests.test_email_notifications`, adicione:
- `test_queue_creates_one_notification_and_schedules_once`: com `patch("orders.tasks.send_order_email.delay")` e `with self.captureOnCommitCallbacks(execute=True):`, chamar `queue_order_email(order, CREATED)` duas vezes; assertar uma linha, `delay` chamado uma vez com o id, status `pending`.
- `test_enqueue_failure_is_swallowed`: patch `orders.tasks.send_order_email.delay` com `side_effect=RuntimeError`; `enqueue_order_email(pk)` retorna `False` sem levantar.
- `test_dispatch_only_queues_pending_notifications`: criar notificações `pending` e uma `sent`; patch `delay`; `dispatch_pending_order_emails(limit=10)` retorna `{"pending": n_pending, "queued": n_pending}` e chama `delay` apenas para as pendentes, em ordem de criação.

Em `orders.tests.test_tasks.py`, adicione testes no padrão existente:
- `send_order_email` e `dispatch_pending_order_emails` registrados em `app.tasks` com os nomes `orders.tasks.*`; entrada `orders_dispatch_pending_emails` no beat com schedule `60.0`, sem `args`/`kwargs`.
- `send_order_email.run(pk)` retorna o resultado de `deliver_order_email`; em `OrderEmailDeliveryError` e `DatabaseError`, chama `self.retry(countdown=60, exc=..., max_retries=3)`.
- `dispatch_pending_order_emails.run()` retorna o resultado do serviço; em `DatabaseError`, faz retry com `countdown=60`, `max_retries=3`.

Atualize `api/config/tests/test_celery_config.py`: adicionar `"orders_dispatch_pending_emails": ("orders.tasks.dispatch_pending_order_emails", "dispatch_pending_order_emails")`, incluir no conjunto `scheduled_names` e assertar schedule `60.0` como o de expiração.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd api && python manage.py test orders.tests.test_email_notifications orders.tests.test_tasks config.tests.test_celery_config --noinput`
Expected: FAIL por funções/tarefas/entrada de beat ausentes.

- [ ] **Step 3: Implement queue, dispatch, tasks and beat entry**

Em `api/orders/notifications.py`:
- `queue_order_email`: `get_or_create(order=order, kind=kind)`; se criado, `transaction.on_commit(lambda notification_id=notification.pk: enqueue_order_email(notification_id))`; retorna a notificação.
- `enqueue_order_email`: import local `from .tasks import send_order_email`; chama `.delay(notification_id)`; em exceção loga aviso e retorna `False`; senão `True`.
- `dispatch_pending_order_emails(limit=100)`: pega até `limit` ids `status=pending` ordenados por `("created_at", "pk")`; chama `enqueue_order_email` para cada; retorna `{"pending": len(ids), "queued": contagem_true}`.

Em `api/orders/tasks.py`, adicione tasks `bind=True`, `max_retries=3`, `countdown=60` no mesmo padrão de `expire_pending_orders`:
- `orders.tasks.send_order_email(notification_id)` chama `deliver_order_email(notification_id)` e faz retry em `OrderEmailDeliveryError` e `DatabaseError`.
- `orders.tasks.dispatch_pending_order_emails()` chama `dispatch_pending_order_emails()` e faz retry em `DatabaseError`.

Em `api/config/settings.py`, adicione ao `CELERY_BEAT_SCHEDULE`:
```python
'orders_dispatch_pending_emails': {
    'task': 'orders.tasks.dispatch_pending_order_emails',
    'schedule': 60.0,
},
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd api && python manage.py test orders.tests.test_email_notifications orders.tests.test_tasks config.tests.test_celery_config --noinput`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/orders/notifications.py api/orders/tasks.py api/config/settings.py api/config/tests/test_celery_config.py api/orders/tests/test_tasks.py api/orders/tests/test_email_notifications.py
git commit -m "feat: enfileira e reenvia e-mails de pedido"
```

---

### Task 3: Disparar e-mail de pedido criado

**Files:**
- Modify: `api/orders/services.py`
- Modify: `api/orders/tests/test_email_notifications.py`

**Interfaces:**
- Consumes: `queue_order_email`, `OrderEmailNotification.Kind.CREATED`, `deliver_order_email`.
- Produces: toda criação real de pedido em `_commit_order` cria a notificação `order_created` dentro da transação; replay não cria.

- [ ] **Step 1: Write failing trigger tests**

Adicione `OrderEmailCreationTriggerTests(OrderAPITestBase)` em `api/orders/tests/test_email_notifications.py`, com `@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ACCOUNTS_FRONTEND_BASE_URL="https://app.example.test")`, helper `make_quote_for_order` e `mail.outbox.clear()`:
- `test_new_order_queues_and_sends_created_email_after_commit`: patch `orders.tasks.send_order_email.delay` com `side_effect=deliver_order_email`; dentro de `with self.captureOnCommitCallbacks(execute=True):` postar o pedido; assertar 201, uma `OrderEmailNotification(kind=created, status=sent)`, `len(mail.outbox) == 1`, destinatário, assunto e link do pedido.
- `test_replay_does_not_create_or_send_second_email`: postar o mesmo payload duas vezes (cada uma em `captureOnCommitCallbacks(execute=True)`); segunda resposta 200 com `replayed=True`; assertar uma notificação, `delay.call_count == 1`, `len(mail.outbox) == 1`.
- `test_creation_survives_email_enqueue_failure`: patch `orders.tasks.send_order_email.delay` com `side_effect=RuntimeError`; dentro do capture postar; assertar 201, pedido persistido, notificação pendente e `mail.outbox == []`.
- `test_rolled_back_order_leaves_no_notification`: chamar `create_order(self.user, payload_parseado)` dentro de `transaction.atomic()` e levantar `RuntimeError` para reverter; assertar `Order.objects.count() == 0`, `OrderEmailNotification.objects.count() == 0` e `mail.outbox == []`. Para obter payload e usuário, usar a quote criada pelo helper (payload `{"quote_id": ..., "service_id": 10, "operation_id": str(uuid.uuid4())}`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd api && python manage.py test orders.tests.test_email_notifications.OrderEmailCreationTriggerTests --noinput`
Expected: FAIL porque a criação do pedido não cria notificação.

- [ ] **Step 3: Implement trigger**

Em `api/orders/services.py`, importe `OrderEmailNotification` e `queue_order_email`. Em `_commit_order`, depois de salvar `operation` como `COMPLETED` e antes de sair do `with transaction.atomic():`, chame:
```python
queue_order_email(order, OrderEmailNotification.Kind.CREATED)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd api && python manage.py test orders.tests.test_email_notifications --noinput`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/orders/services.py api/orders/tests/test_email_notifications.py
git commit -m "feat: envia e-mail ao criar pedido"
```

---

### Task 4: Disparar e-mail de pagamento confirmado

**Files:**
- Modify: `api/payments/services.py`
- Create: `api/payments/tests/test_order_emails.py`

**Interfaces:**
- Consumes: `queue_order_email`, `OrderEmailNotification.Kind.PAID`, `deliver_order_email`, helpers de `payments.tests.utils`.
- Produces: a transição real para `Order.Status.PAID` em `_apply_classification_locked` cria a notificação `order_paid` na mesma transação; nenhum outro caminho de pagamento cria.

- [ ] **Step 1: Write failing payment email tests**

Crie `api/payments/tests/test_order_emails.py` com `PaymentOrderEmailTests(PaymentAPITestBase)` e `@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ACCOUNTS_FRONTEND_BASE_URL="https://app.example.test")`:
- `test_paid_transition_sends_one_paid_email`: usar `make_payment_order()`, define `self.gateway.create_handler` retornando `provider_order(payload, order_id="ORD01MAILPAID")`; patch `orders.tasks.send_order_email.delay` com `side_effect=deliver_order_email`; dentro de `captureOnCommitCallbacks(execute=True)` fazer `post_attempt(order.pk, self.attempt_payload("pix"))`; assertar 201, pedido `PAID`, uma notificação `order_paid` `sent`, `len(mail.outbox) == 1` com assunto "Pagamento confirmado", link e total; chamar `get_attempt` novamente e assertar que continua uma notificação paga e um e-mail e `delay` foi chamado uma vez para esse tipo.
- `test_approved_after_expiry_review_does_not_send_paid_email`: criar pedido com `make_payment_order()`, `create_handler` retornando `pix_pending_order(payload, order_id="ORD01MAILLATE")`, `self.gateway.get_handler` retornando `provider_order(...)` aprovado; após `create_pix_attempt`, chamar `expire_overdue_orders(limit=10, now=order.payment_hold_until + timedelta(seconds=1))` dentro de patch de `orders.tasks.send_order_email.delay` e capture; assertar status diferente de `PAID`, `payment_review_required` verdadeiro, nenhuma `OrderEmailNotification(kind=order_paid)` e `mail.outbox == []`.
- `test_paid_email_failure_does_not_affect_payment`: patch `orders.notifications.EmailMultiAlternatives.send` com `side_effect=RuntimeError("smtp down")` e `orders.tasks.send_order_email.delay` com `side_effect=deliver_order_email`; aprovar pagamento no `post_attempt` dentro de capture; assertar 201, pedido `PAID`, notificação `order_paid` `pending` com `attempts == 1` e `last_error_code == "delivery_failed"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd api && python manage.py test payments.tests.test_order_emails --noinput`
Expected: FAIL porque pagamento pago não cria notificação.

- [ ] **Step 3: Implement trigger**

Em `api/payments/services.py`, importe `OrderEmailNotification` de `orders.models` e `queue_order_email` de `orders.notifications`. No bloco `if classification.status == PaymentAttempt.Status.APPROVED:` de `_apply_classification_locked`, depois de salvar `order` como `PAID` e `attempt` como `APPROVED`, chame:
```python
queue_order_email(order, OrderEmailNotification.Kind.PAID)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd api && python manage.py test payments.tests.test_order_emails --noinput`
Expected: PASS.

- [ ] **Step 5: Run targeted regression suites**

Run: `cd api && python manage.py test orders payments config.tests.test_celery_config --noinput`
Expected: PASS (usa o PostgreSQL de teste configurado). Se a suíte de pagamentos for longa, rodar ao menos `orders.tests.test_email_notifications`, `orders.tests.test_tasks`, `payments.tests.test_order_emails` e `payments.tests.test_webhook.PaymentWebhookTests.test_verified_post_approval_reversal_is_audited_without_undoing_paid_stock`.

- [ ] **Step 6: Commit**

```bash
git add api/payments/services.py api/payments/tests/test_order_emails.py
git commit -m "feat: envia e-mail ao confirmar pagamento"
```
