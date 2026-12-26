import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from categories.services import create_category
from clients.services import confirm_client_profile, create_address
from clients.tests.api_utils import PF, address_payload
from listings.services import create_listing, publish_listing
from orders.models import (
    Order,
    StockReservation,
)
from orders.services import (
    OrderConflict,
    cancel_order_by_id,
    cancel_owned_order,
    create_order,
    expire_overdue_orders,
)
from orders.tests.utils import priced_service
from payments.gateway import ProviderResponse
from payments.models import (
    PaymentAttempt,
    PaymentIncident,
    PaymentInstallmentRate,
    PaymentOperationRecovery,
    PaymentSettings,
)
from payments.services import (
    PaymentConflict,
    _claim_webhook_event,
    _mark_uncertain_after_provider_error,
    create_payment_attempt,
    parse_and_store_webhook,
    process_webhook_event,
    reconcile_attempt,
    reconcile_pending_payments,
    recover_payment_operation,
)
from payments.tests.utils import (
    FakeGateway,
    RUNTIME_OVERRIDES,
    pix_pending_order,
    provider_order,
    signed_webhook_headers,
    webhook_body,
)
from products.models import StockMovement, Variant
from products.services import create_product, create_variant, record_movement
from shipping.crypto import encrypt_token
from shipping.models import (
    DispatchBox,
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
    ShippingOrigin,
    ShippingSettings,
)
from shipping.quote_services import create_shipping_quote

User = get_user_model()
KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


@override_settings(
    **RUNTIME_OVERRIDES,
    ORDERS_OPERATION_WAIT_SECONDS=5,
    SHIPPING_QUOTE_RATE_LIMIT_USER=1000,
    SHIPPING_QUOTE_RATE_LIMIT_IP=1000,
    MELHOR_ENVIO_ENABLED=True,
    MELHOR_ENVIO_ENVIRONMENT="sandbox",
    MELHOR_ENVIO_CLIENT_ID="client-concurrency-id",
    MELHOR_ENVIO_CLIENT_SECRET="client-concurrency-secret",
    MELHOR_ENVIO_REDIRECT_URI=(
        "http://localhost:8000/api/management/shipping/"
        "melhor-envio/callback/"
    ),
    MELHOR_ENVIO_USER_AGENT="Amante Picanha (suporte@example.com)",
    MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY],
    MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS=2.0,
    MELHOR_ENVIO_READ_TIMEOUT_SECONDS=5.0,
)
class PaymentConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.now = timezone.now()
        self.user = User.objects.create_user(
            "concurrency-pay@example.com", "StrongPass-123"
        )
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            primary=True,
            verified=True,
        )
        confirm_client_profile(self.user, **PF)
        self.address = create_address(self.user, **address_payload())
        self.category = create_category(name="Conc Pay", slug="conc-pay")
        ShippingSettings.objects.create(pk=1)
        ShippingOrigin.objects.create(
            pk=1,
            sender_name="Origem",
            postal_code="01310100",
            street="Avenida Paulista",
            number="1000",
            complement="",
            district="Bela Vista",
            city="São Paulo",
            state="SP",
            phone="11999999999",
            email="origem@example.com",
        )
        DispatchBox.objects.create(
            name="Caixa",
            inner_length_cm=Decimal("30.00"),
            inner_width_cm=Decimal("20.00"),
            inner_height_cm=Decimal("10.00"),
            tare_weight_kg=Decimal("0.200"),
            max_gross_weight_kg=Decimal("5.000"),
            sort_order=1,
        )
        company = MelhorEnvioCompany.objects.create(
            external_id=1, name="Correios", is_available=True
        )
        MelhorEnvioService.objects.create(
            external_id=10,
            company=company,
            name="PAC",
            type="normal",
            range="interstate",
            is_available=True,
            is_enabled=True,
        )
        MelhorEnvioConnection.objects.create(
            pk=1,
            environment="sandbox",
            status="connected",
            external_account_id="conc-pay-account",
            account_name="Conc Pay",
            account_email="conc-pay@example.com",
            granted_scopes=[
                "users-read",
                "shipping-companies",
                "shipping-calculate",
                "cart-write",
                "shipping-checkout",
                "shipping-generate",
                "shipping-print",
                "shipping-tracking",
            ],
            access_token_ciphertext=encrypt_token("fixture-access"),
            refresh_token_ciphertext=encrypt_token("fixture-refresh"),
            access_token_expires_at=self.now + timedelta(days=10),
            refresh_token_expires_at=self.now + timedelta(days=30),
            connected_at=self.now,
        )
        patcher = patch(
            "shipping.quote_services.calculate_melhor_envio_shipping",
            side_effect=lambda payload: [
                priced_service(payload, custom_price="20.00")
            ],
        )
        self.addCleanup(patcher.stop)
        patcher.start()
        settings_obj = PaymentSettings.objects.create(
            pk=1,
            card_enabled=True,
            pix_enabled=True,
            max_installments=2,
            seller_absorbs_installments=True,
            store_surcharge_enabled=True,
        )
        PaymentInstallmentRate.objects.bulk_create(
            [
                PaymentInstallmentRate(
                    settings=settings_obj,
                    installments=1,
                    rate_percent=Decimal("0.0000"),
                ),
                PaymentInstallmentRate(
                    settings=settings_obj,
                    installments=2,
                    rate_percent=Decimal("5.0000"),
                ),
            ]
        )
        self.gateway = FakeGateway()
        self.gateway_patcher = patch(
            "payments.services.get_gateway",
            side_effect=lambda runtime=None: self.gateway,
        )
        self.gateway_patcher.start()
        self.addCleanup(self.gateway_patcher.stop)

    def make_order(self, *, stock=2, suffix="A"):
        product = create_product(
            name=f"Faca Pay Conc {suffix}", category=self.category.pk
        )
        variant = create_variant(
            product.pk,
            sku=f"PAYC-{suffix}-{uuid.uuid4().hex[:6]}",
            label="9",
            base_price="100.00",
            shipping_weight_kg="1.250",
            shipping_length_cm="25.00",
            shipping_width_cm="10.00",
            shipping_height_cm="5.00",
        )
        Variant.objects.filter(pk=variant.pk).update(stock_quantity=stock)
        listing = create_listing(
            product_id=product.pk,
            variants=[{"variant": variant.pk, "commercial_limit": 10}],
        )
        publish_listing(listing.pk)
        quote = create_shipping_quote(
            self.user,
            {
                "address_id": self.address.pk,
                "items": [
                    {
                        "listing_id": listing.pk,
                        "kind": "single",
                        "variant_id": variant.pk,
                        "quantity": 1,
                    }
                ],
            },
        )
        order, _ = create_order(
            self.user,
            {
                "quote_id": str(quote.pk),
                "service_id": 10,
                "operation_id": str(uuid.uuid4()),
            },
        )
        return order, variant, listing

    def run_concurrently(self, *functions):
        barrier = threading.Barrier(len(functions))

        def wrap(fn):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return fn()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=len(functions)) as executor:
            futures = [
                executor.submit(wrap, fn) for fn in functions
            ]
            return [future.result(timeout=40) for future in futures]

    def test_concurrent_verified_approval_consumes_stock_once(self):
        order, variant, _listing = self.make_order(stock=2, suffix="DUP")
        payload = {
            "operation_id": str(uuid.uuid4()),
            "method": "pix",
            "settings_version": 0,
        }
        captured = {}

        def create(create_payload, key):
            captured["payload"] = create_payload
            return pix_pending_order(create_payload, order_id="ORD01CONCDUP001")

        self.gateway.create_handler = create
        attempt, _replayed = create_payment_attempt(
            self.user, order.pk, payload
        )
        self.assertIsNotNone(attempt.provider_order_id)
        self.assertEqual(attempt.status, PaymentAttempt.Status.PENDING)
        approved = provider_order(
            captured["payload"], order_id="ORD01CONCDUP001"
        )
        self.gateway.get_handler = lambda order_id: approved
        attempt_pk = attempt.pk
        order_pk = order.pk
        user_pk = self.user.pk

        def approve():
            current = PaymentAttempt.objects.get(pk=attempt_pk)
            return reconcile_attempt(current.pk).status

        results = self.run_concurrently(approve, approve)
        self.assertEqual(results, ["approved", "approved"])
        stored = Order.objects.get(pk=order_pk)
        self.assertEqual(stored.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.filter(
                order_id=order_pk, status="consumed"
            ).count(),
            1,
        )

    def test_approval_racing_expiry_or_cancel_never_double_consumes(self):
        for mode in ("cancel", "expire"):
            with self.subTest(mode=mode):
                order, variant, _listing = self.make_order(
                    stock=2, suffix=f"R{mode}-{uuid.uuid4().hex[:4]}"
                )
                captured = {}

                def create(create_payload, key):
                    captured["payload"] = create_payload
                    return pix_pending_order(
                        create_payload,
                        order_id=f"ORD01RACE{mode.upper()}01",
                    )

                self.gateway.create_handler = create
                attempt, _ = create_payment_attempt(
                    self.user,
                    order.pk,
                    {
                        "operation_id": str(uuid.uuid4()),
                        "method": "pix",
                        "settings_version": 0,
                    },
                )
                approved = provider_order(
                    captured["payload"],
                    order_id=f"ORD01RACE{mode.upper()}01",
                )
                self.gateway.get_handler = lambda order_id, approved=approved: approved
                order_pk = order.pk
                attempt_pk = attempt.pk
                user_pk = self.user.pk
                order.refresh_from_db()
                hold = order.payment_hold_until or attempt.hold_expires_at
                self.assertIsNotNone(hold)

                def approve():
                    return reconcile_attempt(attempt_pk).status

                if mode == "cancel":
                    def other():
                        user = User.objects.get(pk=user_pk)
                        result, _changed = cancel_owned_order(user, order_pk)
                        return result.status
                else:
                    def other():
                        return str(
                            expire_overdue_orders(
                                limit=10,
                                now=hold + timedelta(seconds=1),
                            )["expired"]
                        )

                results = self.run_concurrently(approve, other)
                stored = Order.objects.get(pk=order_pk)
                movements = StockMovement.objects.filter(
                    variant_id=variant.pk
                ).count()
                stock = Variant.objects.get(pk=variant.pk).stock_quantity
                if stored.status == Order.Status.PAID:
                    self.assertEqual(movements, 1, results)
                    self.assertEqual(stock, 1, results)
                else:
                    self.assertEqual(movements, 0, results)
                    self.assertEqual(stock, 2, results)
                self.assertGreaterEqual(stock, 0)
                self.assertLessEqual(movements, 1)

    def test_manual_adjustment_and_approval_serialize_without_negative_stock(self):
        order, variant, _listing = self.make_order(stock=1, suffix="ADJ")
        captured = {}

        def create(create_payload, key):
            captured["payload"] = create_payload
            return pix_pending_order(create_payload, order_id="ORD01CONCADJ001")

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        approved = provider_order(
            captured["payload"], order_id="ORD01CONCADJ001"
        )
        self.gateway.get_handler = lambda order_id: approved
        attempt_pk = attempt.pk
        order_pk = order.pk
        variant_pk = variant.pk
        product_pk = variant.product_id
        user_pk = self.user.pk

        def approve():
            return reconcile_attempt(attempt_pk).status

        def adjust():
            user = User.objects.get(pk=user_pk)
            try:
                record_movement(
                    product_id=product_pk,
                    variant_id=variant_pk,
                    movement_type="adjust",
                    target_balance=0,
                    reason="Contagem concorrente",
                    operator=user,
                    operation_id=str(uuid.uuid4()),
                )
                return "adjusted"
            except Exception as exc:
                return type(exc).__name__

        self.run_concurrently(approve, adjust)
        self.assertEqual(Order.objects.get(pk=order_pk).status, Order.Status.PAID)
        self.assertEqual(Variant.objects.get(pk=variant_pk).stock_quantity, 0)
        self.assertEqual(
            StockMovement.objects.filter(
                variant_id=variant_pk, origin="order_payment"
            ).count(),
            1,
        )

    def test_error_marking_and_webhook_approval_lock_order_has_no_deadlock(self):
        order, variant, _listing = self.make_order(stock=2, suffix="ERRWEB")
        captured = {}

        def create(create_payload, key):
            captured["payload"] = create_payload
            return pix_pending_order(
                create_payload, order_id="ORD01ERRWEB0001"
            )

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        approved = provider_order(
            captured["payload"], order_id="ORD01ERRWEB0001"
        )
        self.gateway.get_handler = lambda order_id: approved
        headers = signed_webhook_headers("ORD01ERRWEB0001")
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": "ORD01ERRWEB0001", "type": "order"},
            webhook_body(approved),
        )
        self.assertTrue(created)
        attempt_pk = attempt.pk
        event_pk = event.pk
        order_pk = order.pk
        now = timezone.now()

        def mark_error():
            return _mark_uncertain_after_provider_error(
                attempt_pk,
                "payment_provider_timeout",
                now=now,
                incident=True,
            ).status

        def webhook_approval():
            return process_webhook_event(event_pk, now=now)["status"]

        results = self.run_concurrently(mark_error, webhook_approval)
        self.assertIn(results[1], ("processed",))
        self.assertEqual(
            Order.objects.get(pk=order_pk).status, Order.Status.PAID
        )
        self.assertEqual(
            PaymentAttempt.objects.get(pk=attempt_pk).status, "approved"
        )
        self.assertEqual(
            StockMovement.objects.filter(
                variant_id=variant.pk, origin="order_payment"
            ).count(),
            1,
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.filter(
                order_id=order_pk, status="consumed"
            ).count(),
            1,
        )

    def _late_approval_scenario(self, suffix):
        order, variant, _listing = self.make_order(
            stock=2, suffix=f"LATE{suffix}"
        )
        remote_order_id = f"ORD01LATE{suffix}{uuid.uuid4().hex[:6].upper()}"
        captured = {}

        def declined_create(create_payload, key):
            captured["payload"] = create_payload
            return provider_order(
                create_payload,
                order_id=remote_order_id,
                status="failed",
                status_detail="cc_rejected_other_reason",
                payment_status="failed",
                payment_status_detail="cc_rejected_other_reason",
            )

        self.gateway.create_handler = declined_create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        self.assertEqual(attempt.status, PaymentAttempt.Status.DECLINED)
        approved = provider_order(
            captured["payload"], order_id=remote_order_id
        )
        headers = signed_webhook_headers(remote_order_id)
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": remote_order_id, "type": "order"},
            webhook_body(approved),
        )
        self.assertTrue(created)
        self.gateway.get_handler = lambda order_id: approved
        return order, variant, attempt, event

    def test_cancel_racing_late_approval_review_never_cancels_or_releases(self):
        from orders import services as order_services

        for mode in ("owned", "internal"):
            with self.subTest(mode=mode):
                order, variant, attempt, event = self._late_approval_scenario(
                    f"{mode.upper()}{uuid.uuid4().hex[:5].upper()}"
                )
                now = timezone.now()
                precheck_reached = threading.Event()
                allow_cancel = threading.Event()
                original_precheck = order_services._reconcile_before_transition

                def wrapped_precheck(order_id, *, reason, now):
                    result = original_precheck(
                        order_id, reason=reason, now=now
                    )
                    precheck_reached.set()
                    self.assertTrue(allow_cancel.wait(timeout=10))
                    return result

                cancel_result = {}

                def cancel():
                    close_old_connections()
                    try:
                        user = User.objects.get(pk=self.user.pk)
                        if mode == "owned":
                            stored, changed = cancel_owned_order(
                                user, order.pk, now=now
                            )
                        else:
                            stored, changed = cancel_order_by_id(
                                order.pk, now=now
                            )
                        cancel_result["value"] = (stored.status, changed)
                    except Exception as exc:
                        cancel_result["error"] = exc
                    finally:
                        close_old_connections()

                with patch(
                    "orders.services._reconcile_before_transition",
                    side_effect=wrapped_precheck,
                ):
                    worker = threading.Thread(target=cancel)
                    worker.start()
                    self.assertTrue(precheck_reached.wait(timeout=10))
                    result = process_webhook_event(event.pk, now=now)
                    self.assertEqual(result["status"], "processed")
                    allow_cancel.set()
                    worker.join(timeout=20)
                    self.assertFalse(worker.is_alive())

                stored = Order.objects.get(pk=order.pk)
                self.assertEqual(stored.status, Order.Status.AWAITING_PAYMENT)
                self.assertTrue(stored.payment_review_required)
                self.assertEqual(stored.payment_review_reason, "late_approval")
                self.assertTrue(
                    PaymentIncident.objects.filter(
                        order=order,
                        kind="late_approval",
                        detail_code="approved_after_declined",
                    ).exists()
                )
                self.assertEqual(
                    StockReservation.objects.get(order=order).status,
                    "active",
                )
                self.assertEqual(
                    Variant.objects.get(pk=variant.pk).stock_quantity, 2
                )
                self.assertEqual(
                    StockMovement.objects.filter(variant_id=variant.pk).count(),
                    0,
                )
                self.assertEqual(
                    PaymentAttempt.objects.get(pk=attempt.pk).status, "approved"
                )
                if "error" in cancel_result:
                    self.assertEqual(
                        getattr(cancel_result["error"], "code", None),
                        "payment_review_required",
                    )
                else:
                    self.assertEqual(
                        cancel_result.get("value"),
                        (Order.Status.AWAITING_PAYMENT, False),
                    )

    def test_cancel_committing_before_late_approval_keeps_incident_auditable(self):
        from orders import services as order_services
        from payments import services as payment_services

        order, variant, attempt, event = self._late_approval_scenario(
            f"REVERSE{uuid.uuid4().hex[:5].upper()}"
        )
        now = timezone.now()
        precheck_reached = threading.Event()
        allow_cancel = threading.Event()
        webhook_at_lock = threading.Event()
        allow_webhook = threading.Event()
        original_precheck = order_services._reconcile_before_transition
        original_lock = payment_services._lock_order_and_resources
        lock_paused = {"done": False}

        def wrapped_precheck(order_id, *, reason, now):
            result = original_precheck(order_id, reason=reason, now=now)
            precheck_reached.set()
            self.assertTrue(allow_cancel.wait(timeout=10))
            return result

        def wrapped_lock(order_id):
            if not lock_paused["done"]:
                lock_paused["done"] = True
                webhook_at_lock.set()
                self.assertTrue(allow_webhook.wait(timeout=10))
            return original_lock(order_id)

        cancel_result = {}
        webhook_result = {}

        def cancel():
            close_old_connections()
            try:
                user = User.objects.get(pk=self.user.pk)
                stored, changed = cancel_owned_order(
                    user, order.pk, now=now
                )
                cancel_result["value"] = (stored.status, changed)
            except Exception as exc:
                cancel_result["error"] = exc
            finally:
                close_old_connections()

        def webhook():
            close_old_connections()
            try:
                webhook_result["value"] = process_webhook_event(
                    event.pk, now=now
                )
            except Exception as exc:
                webhook_result["error"] = exc
            finally:
                close_old_connections()

        with patch(
            "orders.services._reconcile_before_transition",
            side_effect=wrapped_precheck,
        ), patch(
            "payments.services._lock_order_and_resources",
            side_effect=wrapped_lock,
        ):
            cancel_worker = threading.Thread(target=cancel)
            cancel_worker.start()
            self.assertTrue(precheck_reached.wait(timeout=10))
            webhook_worker = threading.Thread(target=webhook)
            webhook_worker.start()
            self.assertTrue(webhook_at_lock.wait(timeout=10))
            allow_cancel.set()
            cancel_worker.join(timeout=20)
            self.assertFalse(cancel_worker.is_alive())
            allow_webhook.set()
            webhook_worker.join(timeout=20)
            self.assertFalse(webhook_worker.is_alive())

        self.assertNotIn("error", cancel_result, cancel_result)
        self.assertEqual(
            cancel_result.get("value"), (Order.Status.CANCELLED, True)
        )
        self.assertNotIn("error", webhook_result, webhook_result)
        self.assertEqual(
            webhook_result.get("value", {}).get("status"), "processed"
        )
        stored = Order.objects.get(pk=order.pk)
        self.assertEqual(stored.status, Order.Status.CANCELLED)
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order,
                kind="late_approval",
                detail_code="approved_after_declined",
            ).exists()
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "released"
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 2
        )
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(),
            0,
        )
        self.assertEqual(
            PaymentAttempt.objects.get(pk=attempt.pk).status, "approved"
        )

    def test_cancel_without_review_or_blocking_attempt_still_cancels(self):
        order, variant, _listing = self.make_order(
            stock=2, suffix=f"NORMAL{uuid.uuid4().hex[:5].upper()}"
        )
        stored, changed = cancel_owned_order(self.user, order.pk)
        self.assertTrue(changed)
        self.assertEqual(stored.status, Order.Status.CANCELLED)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "released"
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_same_operation_concurrent_create_reaches_one_remote_charge(self):
        from payments import services as payment_services

        order, _variant, _listing = self.make_order(
            stock=2, suffix=f"SAMEOP{uuid.uuid4().hex[:4].upper()}"
        )
        operation_id = str(uuid.uuid4())
        self.gateway.create_handler = (
            lambda payload, key: pix_pending_order(
                payload, order_id="ORD01SAMEOP0001"
            )
        )
        real_existing = payment_services._existing_attempt_replay
        barrier = threading.Barrier(2)
        calls = {"count": 0}
        calls_lock = threading.Lock()

        def racing_existing(*args, **kwargs):
            result = real_existing(*args, **kwargs)
            with calls_lock:
                calls["count"] += 1
                call_number = calls["count"]
            if call_number <= 2:
                barrier.wait(timeout=10)
            return result

        user_pk = self.user.pk
        order_pk = order.pk

        def attempt():
            user = User.objects.get(pk=user_pk)
            try:
                stored, replayed = create_payment_attempt(
                    user,
                    order_pk,
                    {
                        "operation_id": operation_id,
                        "method": "pix",
                        "settings_version": 0,
                    },
                )
                return ("ok", str(stored.pk), replayed)
            except Exception as exc:
                return (
                    "error",
                    type(exc).__name__,
                    getattr(exc, "code", ""),
                )

        with patch(
            "payments.services._existing_attempt_replay",
            side_effect=racing_existing,
        ):
            results = self.run_concurrently(attempt, attempt)
        self.assertTrue(
            all(item[0] == "ok" for item in results), results
        )
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(
            sorted(item[2] for item in results), [False, True]
        )
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(
            PaymentAttempt.objects.filter(order=order).count(), 1
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "active"
        )

    def test_two_distinct_operations_concurrently_create_only_one_remote_charge(self):
        order, _variant, _listing = self.make_order(
            stock=2, suffix=f"TWOOP{uuid.uuid4().hex[:4].upper()}"
        )
        self.gateway.create_handler = (
            lambda payload, key: pix_pending_order(
                payload, order_id="ORD01TWOOP00001"
            )
        )
        user_pk = self.user.pk
        order_pk = order.pk

        def attempt(operation_id):
            user = User.objects.get(pk=user_pk)
            try:
                stored, replayed = create_payment_attempt(
                    user,
                    order_pk,
                    {
                        "operation_id": operation_id,
                        "method": "pix",
                        "settings_version": 0,
                    },
                )
                return ("ok", str(stored.pk), replayed)
            except PaymentConflict as exc:
                return ("conflict", exc.code, None)

        results = self.run_concurrently(
            lambda: attempt(str(uuid.uuid4())),
            lambda: attempt(str(uuid.uuid4())),
        )
        successes = [item for item in results if item[0] == "ok"]
        conflicts = [item for item in results if item[0] == "conflict"]
        self.assertEqual(len(successes), 1, results)
        self.assertEqual(len(conflicts), 1, results)
        self.assertEqual(conflicts[0][1], "payment_in_progress")
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(
            PaymentAttempt.objects.filter(order=order).count(), 1
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "active"
        )

    def test_recovery_closing_operation_blocks_late_original_create(self):
        from payments import services as payment_services

        cache.clear()
        order, _variant, _listing = self.make_order(
            stock=2, suffix=f"LATECLOSE{uuid.uuid4().hex[:4].upper()}"
        )
        operation_id = uuid.uuid4()
        PaymentOperationRecovery.objects.create(
            user=self.user,
            order=order,
            operation_id=operation_id,
            state=PaymentOperationRecovery.State.OBSERVING,
            first_observed_at=timezone.now() - timedelta(seconds=121),
        )
        self.gateway.create_handler = (
            lambda payload, key: pix_pending_order(
                payload, order_id="ORD01LATECLOSE1"
            )
        )
        reached = threading.Event()
        allow = threading.Event()
        original_lock = payment_services._lock_order_and_resources

        def delayed_lock(order_id):
            reached.set()
            self.assertTrue(allow.wait(timeout=10))
            return original_lock(order_id)

        holder = {}
        user_pk = self.user.pk
        order_pk = order.pk

        def late_create():
            close_old_connections()
            try:
                user = User.objects.get(pk=user_pk)
                create_payment_attempt(
                    user,
                    order_pk,
                    {
                        "operation_id": str(operation_id),
                        "method": "pix",
                        "settings_version": 0,
                    },
                )
                holder["result"] = "created"
            except Exception as exc:
                holder["error"] = exc
            finally:
                close_old_connections()

        with patch(
            "payments.services._lock_order_and_resources",
            side_effect=delayed_lock,
        ):
            worker = threading.Thread(target=late_create)
            worker.start()
            self.assertTrue(reached.wait(timeout=10))
            outcome = recover_payment_operation(
                self.user, order.pk, operation_id
            )
            self.assertEqual(outcome.state, "absence_confirmed")
            self.assertEqual(
                PaymentOperationRecovery.objects.get(
                    order=order, operation_id=operation_id
                ).state,
                PaymentOperationRecovery.State.CLOSED,
            )
            allow.set()
            worker.join(timeout=20)
            self.assertFalse(worker.is_alive())

        self.assertNotIn("result", holder, holder)
        self.assertIsInstance(holder.get("error"), PaymentConflict)
        self.assertEqual(
            holder["error"].code, "payment_operation_closed"
        )
        self.assertEqual(self.gateway.create_count, 0)
        self.assertEqual(PaymentAttempt.objects.count(), 0)

    def test_concurrent_final_webhook_claim_recovery_creates_one_incident(self):
        order, _variant, _listing = self.make_order(
            stock=2, suffix=f"WEBFINAL{uuid.uuid4().hex[:4].upper()}"
        )
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(
                payload, order_id="ORD01WEBFINAL01"
            )

        self.gateway.create_handler = create
        create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        approved = provider_order(
            captured["payload"], order_id="ORD01WEBFINAL01"
        )
        headers = signed_webhook_headers("ORD01WEBFINAL01")
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": "ORD01WEBFINAL01", "type": "order"},
            webhook_body(approved),
        )
        self.assertTrue(created)
        now = timezone.now()
        with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1):
            claimed, outcome = _claim_webhook_event(event.pk, now=now)
            self.assertEqual(outcome, "")
            self.assertEqual(claimed.status, "queued")
            self.assertEqual(claimed.attempts, 1)
            from payments.models import PaymentWebhookEvent

            PaymentWebhookEvent.objects.filter(pk=event.pk).update(
                next_attempt_at=timezone.now()
                - timedelta(seconds=1)
            )
            results = self.run_concurrently(
                lambda: process_webhook_event(event.pk)["status"],
                lambda: process_webhook_event(event.pk)["status"],
            )
        self.assertEqual(results, ["exhausted", "exhausted"])
        event.refresh_from_db()
        self.assertEqual(
            event.status, PaymentWebhookEvent.Status.FAILED
        )
        self.assertEqual(event.attempts, 1)
        self.assertIsNone(event.next_attempt_at)
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                kind="webhook_retry_exhausted",
                detail_code="webhook_claim_lease_expired",
            ).count(),
            1,
        )
        self.assertFalse(
            any(call[0] == "get" for call in self.gateway.calls)
        )
        self.assertEqual(self.gateway.create_count, 1)

    def test_post_approval_failure_exhaustion_racing_webhook_get_has_no_deadlock(self):
        from payments import services as payment_services

        order, variant, _listing = self.make_order(
            stock=2,
            suffix=f"LOCKPOST{uuid.uuid4().hex[:4].upper()}",
        )
        remote_order_id = "ORD01LOCKPOST01"
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id=remote_order_id)

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        self.assertEqual(attempt.status, "approved")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        refunded = provider_order(
            captured["payload"],
            order_id=remote_order_id,
            status="refunded",
            status_detail="refunded",
            payment_status="refunded",
            payment_status_detail="refunded",
        )
        self.gateway.get_handler = lambda order_id: refunded
        headers = signed_webhook_headers(remote_order_id)
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": remote_order_id, "type": "order"},
            webhook_body(refunded, action="order_refunded"),
        )
        self.assertTrue(created)
        now = timezone.now()
        failure_has_locks = threading.Event()
        webhook_about_to_lock = threading.Event()
        original_incident = payment_services._create_incident
        original_lock = payment_services._lock_order_and_resources

        def wrapped_incident(
            order_arg, attempt_arg, kind, detail_code, evidence, now=None
        ):
            if kind == "post_approval_reconciliation_exhausted":
                failure_has_locks.set()
                self.assertTrue(webhook_about_to_lock.wait(timeout=10))
            return original_incident(
                order_arg,
                attempt_arg,
                kind,
                detail_code,
                evidence,
                now=now,
            )

        def wrapped_lock(order_id):
            if threading.current_thread().name == "webhook-thread":
                self.assertTrue(failure_has_locks.wait(timeout=10))
                webhook_about_to_lock.set()
            return original_lock(order_id)

        barrier = threading.Barrier(2)
        results = {}

        def failure_worker():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                results["failure"] = (
                    payment_services._record_post_approval_failure(
                        attempt.pk,
                        "provider_http_503",
                        now=now,
                        max_checks=1,
                        window_days=30,
                    )
                )
            except Exception as exc:
                results["failure_error"] = exc
            finally:
                close_old_connections()

        def webhook_worker():
            threading.current_thread().name = "webhook-thread"
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                results["webhook"] = process_webhook_event(
                    event.pk, now=now
                )
            except Exception as exc:
                results["webhook_error"] = exc
            finally:
                close_old_connections()

        with patch(
            "payments.services._create_incident",
            side_effect=wrapped_incident,
        ), patch(
            "payments.services._lock_order_and_resources",
            side_effect=wrapped_lock,
        ):
            failure_thread = threading.Thread(target=failure_worker)
            webhook_thread = threading.Thread(target=webhook_worker)
            failure_thread.start()
            webhook_thread.start()
            failure_thread.join(20)
            webhook_thread.join(20)
        self.assertFalse(failure_thread.is_alive())
        self.assertFalse(webhook_thread.is_alive())
        self.assertNotIn("failure_error", results, results)
        self.assertNotIn("webhook_error", results, results)
        self.assertTrue(results["failure"])
        self.assertEqual(results["webhook"]["status"], "processed")

        attempt.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(attempt.status, "approved")
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(attempt.failure_code, "provider_refunded")
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order, kind="post_approval_reconciliation_exhausted"
            ).count(),
            1,
        )
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                kind="post_approval_incident",
                detail_code="refunded",
            ).count(),
            1,
        )
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )

        self.assertFalse(
            payment_services._record_post_approval_failure(
                attempt.pk,
                "provider_http_503",
                now=now,
                max_checks=1,
                window_days=30,
            )
        )
        duplicate = process_webhook_event(event.pk, now=now)
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order, kind="post_approval_reconciliation_exhausted"
            ).count(),
            1,
        )
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order, kind="post_approval_incident"
            ).count(),
            1,
        )
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )

    def _deadlock_detail(self, exc):
        sqlstate = getattr(exc, "pgcode", None) or getattr(
            exc, "sqlstate", None
        )
        cause = getattr(exc, "__cause__", None)
        if not sqlstate and cause is not None:
            sqlstate = getattr(cause, "pgcode", None) or getattr(
                cause, "sqlstate", None
            )
        return type(exc).__name__, sqlstate, str(exc)

    def test_webhook_event_lock_then_order_resources_attempt_has_no_deadlock_with_post_approval_failure(self):
        from payments import services as payment_services
        from payments.models import PaymentWebhookEvent

        order, variant, _listing = self.make_order(
            stock=2,
            suffix=f"LOCKEVT{uuid.uuid4().hex[:4].upper()}",
        )
        remote_order_id = "ORD01LOCKEVT01"
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id=remote_order_id)

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        self.assertEqual(attempt.status, "approved")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        approved = provider_order(
            captured["payload"], order_id=remote_order_id
        )
        headers = signed_webhook_headers(remote_order_id)
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": remote_order_id, "type": "order"},
            webhook_body(approved),
        )
        self.assertTrue(created)
        PaymentWebhookEvent.objects.filter(pk=event.pk).update(
            status=PaymentWebhookEvent.Status.QUEUED,
            attempts=1,
            next_attempt_at=None,
        )
        now = timezone.now()
        webhook_holds_event = threading.Event()
        post_has_order_locks = threading.Event()
        webhook_about_to_lock_order = threading.Event()
        original_lock = payment_services._lock_order_and_resources
        original_tick = threading.current_thread
        results = {}

        def wrapped_lock(order_id):
            thread_name = original_tick().name
            if thread_name == "webhook-event-thread":
                webhook_holds_event.set()
                self.assertTrue(post_has_order_locks.wait(timeout=10))
                webhook_about_to_lock_order.set()
            result = original_lock(order_id)
            if thread_name == "post-approval-thread":
                post_has_order_locks.set()
                self.assertTrue(
                    webhook_about_to_lock_order.wait(timeout=10)
                )
            return result

        def webhook_worker():
            threading.current_thread().name = "webhook-event-thread"
            close_old_connections()
            try:
                results["webhook"] = _claim_webhook_event(
                    event.pk, now=now
                )
            except Exception as exc:
                results["webhook_error"] = self._deadlock_detail(exc)
            finally:
                close_old_connections()

        def post_approval_worker():
            threading.current_thread().name = "post-approval-thread"
            close_old_connections()
            try:
                results["post_approval"] = (
                    payment_services._record_post_approval_failure(
                        attempt.pk,
                        "provider_http_503",
                        now=now,
                        max_checks=1,
                        window_days=30,
                    )
                )
            except Exception as exc:
                results["post_approval_error"] = (
                    self._deadlock_detail(exc)
                )
            finally:
                close_old_connections()

        with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1), patch(
            "payments.services._lock_order_and_resources",
            side_effect=wrapped_lock,
        ):
            webhook_thread = threading.Thread(target=webhook_worker)
            webhook_thread.start()
            self.assertTrue(webhook_holds_event.wait(timeout=10))
            post_thread = threading.Thread(
                target=post_approval_worker
            )
            post_thread.start()
            webhook_thread.join(timeout=20)
            post_thread.join(timeout=20)
        self.assertFalse(webhook_thread.is_alive())
        self.assertFalse(post_thread.is_alive())
        self.assertNotIn("webhook_error", results, results)
        self.assertNotIn("post_approval_error", results, results)
        self.assertEqual(results.get("webhook"), (None, "exhausted"))
        self.assertTrue(results.get("post_approval"))

        attempt.refresh_from_db()
        order.refresh_from_db()
        event.refresh_from_db()
        self.assertEqual(attempt.status, "approved")
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(event.status, PaymentWebhookEvent.Status.FAILED)
        self.assertIsNone(event.next_attempt_at)
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                attempt=attempt,
                kind="post_approval_reconciliation_exhausted",
                detail_code="provider_http_503",
            ).count(),
            1,
        )
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                attempt=attempt,
                kind="webhook_retry_exhausted",
            ).count(),
            1,
        )
        self.assertEqual(
            StockMovement.objects.filter(
                variant_id=variant.pk, origin="order_payment"
            ).count(),
            1,
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )
        self.assertFalse(
            payment_services._record_post_approval_failure(
                attempt.pk,
                "provider_http_503",
                now=now,
                max_checks=1,
                window_days=30,
            )
        )
        self.assertEqual(
            _claim_webhook_event(event.pk, now=now), (None, "exhausted")
        )
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            ).count(),
            1,
        )
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order, kind="webhook_retry_exhausted"
            ).count(),
            1,
        )
        self.assertFalse(
            any(call[0] == "get" for call in self.gateway.calls)
        )

    def test_reconcile_external_get_does_not_hold_order_or_attempt_locks(self):
        from payments import services as payment_services

        order, variant, _listing = self.make_order(
            stock=2,
            suffix=f"GETLOCK{uuid.uuid4().hex[:4].upper()}",
        )
        remote_order_id = "ORD01GETLOCK01"
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id=remote_order_id)

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        self.assertEqual(attempt.status, "approved")
        now = timezone.now()
        approved = provider_order(
            captured["payload"], order_id=remote_order_id
        )
        get_started = threading.Event()
        release_get = threading.Event()
        results = {}

        def blocking_get(order_key):
            get_started.set()
            self.assertTrue(release_get.wait(timeout=10))
            return approved

        self.gateway.get_handler = blocking_get

        def reconcile_worker():
            close_old_connections()
            try:
                results["reconcile"] = reconcile_attempt(
                    attempt.pk,
                    now=now,
                    include_terminal=True,
                    raise_errors=True,
                    source="post_approval",
                )
            except Exception as exc:
                results["reconcile_error"] = self._deadlock_detail(exc)
            finally:
                close_old_connections()

        def write_worker():
            close_old_connections()
            try:
                results["write"] = (
                    payment_services._record_post_approval_failure(
                        attempt.pk,
                        "provider_http_503",
                        now=now,
                        max_checks=10,
                        window_days=30,
                    )
                )
            except Exception as exc:
                results["write_error"] = self._deadlock_detail(exc)
            finally:
                close_old_connections()

        reconcile_thread = threading.Thread(target=reconcile_worker)
        reconcile_thread.start()
        writer_thread = None
        try:
            self.assertTrue(get_started.wait(timeout=10))
            writer_thread = threading.Thread(target=write_worker)
            writer_thread.start()
            writer_thread.join(timeout=5)
            self.assertFalse(
                writer_thread.is_alive(),
                "writer blocked while external GET was in progress",
            )
        finally:
            release_get.set()
            reconcile_thread.join(timeout=20)
            if writer_thread is not None:
                writer_thread.join(timeout=20)
        self.assertFalse(reconcile_thread.is_alive())
        if writer_thread is not None:
            self.assertFalse(writer_thread.is_alive())
        self.assertNotIn("reconcile_error", results, results)
        self.assertNotIn("write_error", results, results)
        self.assertTrue(results.get("write"))
        self.assertEqual(results["reconcile"].status, "approved")
        attempt.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(attempt.status, "approved")
        self.assertEqual(attempt.post_approval_failures, 1)
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(
                variant_id=variant.pk, origin="order_payment"
            ).count(),
            1,
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )

    def _assert_no_deadlock_error(self, results, key):
        if key in results:
            name, sqlstate, message = results[key]
            self.assertNotIn(
                sqlstate,
                ("40P01", "55P03"),
                f"{name}: {sqlstate}: {message}",
            )
            self.fail(f"{name}: {sqlstate}: {message}")

    def test_post_approval_failure_and_webhook_exhaustion_reciprocal_lock_orders(self):
        from payments import services as payment_services
        from payments.models import PaymentWebhookEvent

        for webhook_first in (False, True):
            with self.subTest(webhook_first=webhook_first):
                order, variant, _listing = self.make_order(
                    stock=2,
                    suffix=f"RECWEB{uuid.uuid4().hex[:4].upper()}",
                )
                remote_order_id = (
                    f"ORD01RECWEB{uuid.uuid4().hex[:6].upper()}"
                )
                captured = {}

                def create(payload, key):
                    captured["payload"] = payload
                    return provider_order(
                        payload, order_id=remote_order_id
                    )

                self.gateway.create_handler = create
                attempt, _ = create_payment_attempt(
                    self.user,
                    order.pk,
                    {
                        "operation_id": str(uuid.uuid4()),
                        "method": "pix",
                        "settings_version": 0,
                    },
                )
                self.assertEqual(attempt.status, "approved")
                order.refresh_from_db()
                self.assertEqual(order.status, Order.Status.PAID)
                approved = provider_order(
                    captured["payload"], order_id=remote_order_id
                )
                headers = signed_webhook_headers(remote_order_id)
                event, created = parse_and_store_webhook(
                    {
                        "x-signature": headers["HTTP_X_SIGNATURE"],
                        "x-request-id": headers["HTTP_X_REQUEST_ID"],
                    },
                    {"data.id": remote_order_id, "type": "order"},
                    webhook_body(approved),
                )
                self.assertTrue(created)
                self.assertEqual(event.attempt_id, attempt.pk)
                PaymentWebhookEvent.objects.filter(pk=event.pk).update(
                    status=PaymentWebhookEvent.Status.QUEUED,
                    attempts=1,
                    next_attempt_at=None,
                )
                now = timezone.now()
                original_lock = payment_services._lock_order_and_resources
                post_has_order = threading.Event()
                webhook_attempting_order = threading.Event()
                webhook_has_order = threading.Event()
                post_attempting_order = threading.Event()
                results = {}

                def wrapped_lock(order_id):
                    thread_name = threading.current_thread().name
                    if thread_name == "post-approval-thread":
                        if webhook_first:
                            post_attempting_order.set()
                            return original_lock(order_id)
                        result = original_lock(order_id)
                        post_has_order.set()
                        self.assertTrue(
                            webhook_attempting_order.wait(timeout=10)
                        )
                        return result
                    if thread_name == "webhook-thread":
                        if webhook_first:
                            result = original_lock(order_id)
                            webhook_has_order.set()
                            self.assertTrue(
                                post_attempting_order.wait(timeout=10)
                            )
                            return result
                        webhook_attempting_order.set()
                        return original_lock(order_id)
                    return original_lock(order_id)

                def post_worker():
                    close_old_connections()
                    try:
                        results["post"] = (
                            payment_services._record_post_approval_failure(
                                attempt.pk,
                                "provider_http_503",
                                now=now,
                                max_checks=1,
                                window_days=30,
                            )
                        )
                    except Exception as exc:
                        results["post_error"] = self._deadlock_detail(exc)
                    finally:
                        close_old_connections()

                def webhook_worker():
                    close_old_connections()
                    try:
                        results["webhook"] = _claim_webhook_event(
                            event.pk, now=now
                        )
                    except Exception as exc:
                        results["webhook_error"] = (
                            self._deadlock_detail(exc)
                        )
                    finally:
                        close_old_connections()

                with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1), patch(
                    "payments.services._lock_order_and_resources",
                    side_effect=wrapped_lock,
                ):
                    post_thread = threading.Thread(
                        target=post_worker, name="post-approval-thread"
                    )
                    webhook_thread = threading.Thread(
                        target=webhook_worker, name="webhook-thread"
                    )
                    if webhook_first:
                        webhook_thread.start()
                        self.assertTrue(webhook_has_order.wait(timeout=10))
                        post_thread.start()
                    else:
                        post_thread.start()
                        self.assertTrue(post_has_order.wait(timeout=10))
                        webhook_thread.start()
                    post_thread.join(timeout=20)
                    webhook_thread.join(timeout=20)
                self.assertFalse(post_thread.is_alive())
                self.assertFalse(webhook_thread.is_alive())
                self._assert_no_deadlock_error(results, "post_error")
                self._assert_no_deadlock_error(results, "webhook_error")
                self.assertTrue(results.get("post"))
                self.assertEqual(
                    results.get("webhook"), (None, "exhausted")
                )
                attempt.refresh_from_db()
                order.refresh_from_db()
                event.refresh_from_db()
                self.assertEqual(attempt.status, "approved")
                self.assertEqual(attempt.post_approval_failures, 1)
                self.assertIsNotNone(attempt.post_approval_alerted_at)
                self.assertEqual(order.status, Order.Status.PAID)
                self.assertEqual(
                    event.status, PaymentWebhookEvent.Status.FAILED
                )
                self.assertEqual(event.attempts, 1)
                self.assertIsNone(event.next_attempt_at)
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order,
                        attempt=attempt,
                        kind="post_approval_reconciliation_exhausted",
                        detail_code="provider_http_503",
                    ).count(),
                    1,
                )
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order,
                        attempt=attempt,
                        kind="webhook_retry_exhausted",
                    ).count(),
                    1,
                )
                self.assertEqual(
                    StockMovement.objects.filter(
                        variant_id=variant.pk, origin="order_payment"
                    ).count(),
                    1,
                )
                self.assertEqual(
                    Variant.objects.get(pk=variant.pk).stock_quantity, 1
                )
                self.assertEqual(
                    StockReservation.objects.get(order=order).status,
                    "consumed",
                )
                self.assertFalse(
                    payment_services._record_post_approval_failure(
                        attempt.pk,
                        "provider_http_503",
                        now=now,
                        max_checks=1,
                        window_days=30,
                    )
                )
                self.assertEqual(
                    _claim_webhook_event(event.pk, now=now),
                    (None, "exhausted"),
                )
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order,
                        kind="post_approval_reconciliation_exhausted",
                    ).count(),
                    1,
                )
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order, kind="webhook_retry_exhausted"
                    ).count(),
                    1,
                )

    def test_post_approval_failure_and_reconciliation_apply_reciprocal_lock_orders(self):
        from payments import services as payment_services

        for reconcile_first in (False, True):
            with self.subTest(reconcile_first=reconcile_first):
                order, variant, _listing = self.make_order(
                    stock=2,
                    suffix=f"RECAPP{uuid.uuid4().hex[:4].upper()}",
                )
                remote_order_id = (
                    f"ORD01RECAPP{uuid.uuid4().hex[:6].upper()}"
                )
                captured = {}

                def create(payload, key):
                    captured["payload"] = payload
                    return provider_order(
                        payload, order_id=remote_order_id
                    )

                self.gateway.create_handler = create
                attempt, _ = create_payment_attempt(
                    self.user,
                    order.pk,
                    {
                        "operation_id": str(uuid.uuid4()),
                        "method": "pix",
                        "settings_version": 0,
                    },
                )
                self.assertEqual(attempt.status, "approved")
                refunded = provider_order(
                    captured["payload"],
                    order_id=remote_order_id,
                    status="refunded",
                    status_detail="refunded",
                    payment_status="refunded",
                    payment_status_detail="refunded",
                )
                self.gateway.get_handler = lambda key: refunded
                now = timezone.now()
                original_lock = payment_services._lock_order_and_resources
                reconcile_has_order = threading.Event()
                reconcile_attempting_order = threading.Event()
                post_has_order = threading.Event()
                post_attempting_order = threading.Event()
                results = {}

                def wrapped_lock(order_id):
                    thread_name = threading.current_thread().name
                    if thread_name == "reconcile-thread":
                        if reconcile_first:
                            result = original_lock(order_id)
                            reconcile_has_order.set()
                            self.assertTrue(
                                post_attempting_order.wait(timeout=10)
                            )
                            return result
                        reconcile_attempting_order.set()
                        return original_lock(order_id)
                    if thread_name == "post-approval-thread":
                        if reconcile_first:
                            post_attempting_order.set()
                            return original_lock(order_id)
                        result = original_lock(order_id)
                        post_has_order.set()
                        self.assertTrue(
                            reconcile_attempting_order.wait(timeout=10)
                        )
                        return result
                    return original_lock(order_id)

                def post_worker():
                    close_old_connections()
                    try:
                        results["post"] = (
                            payment_services._record_post_approval_failure(
                                attempt.pk,
                                "provider_http_503",
                                now=now,
                                max_checks=1,
                                window_days=30,
                            )
                        )
                    except Exception as exc:
                        results["post_error"] = self._deadlock_detail(exc)
                    finally:
                        close_old_connections()

                def reconcile_worker():
                    close_old_connections()
                    try:
                        results["reconcile"] = reconcile_attempt(
                            attempt.pk,
                            now=now,
                            gateway=self.gateway,
                            include_terminal=True,
                            raise_errors=True,
                            source="post_approval",
                        )
                    except Exception as exc:
                        results["reconcile_error"] = self._deadlock_detail(
                            exc
                        )
                    finally:
                        close_old_connections()

                with patch(
                    "payments.services._lock_order_and_resources",
                    side_effect=wrapped_lock,
                ):
                    post_thread = threading.Thread(
                        target=post_worker, name="post-approval-thread"
                    )
                    reconcile_thread = threading.Thread(
                        target=reconcile_worker, name="reconcile-thread"
                    )
                    if reconcile_first:
                        reconcile_thread.start()
                        self.assertTrue(
                            reconcile_has_order.wait(timeout=10)
                        )
                        post_thread.start()
                    else:
                        post_thread.start()
                        self.assertTrue(post_has_order.wait(timeout=10))
                        reconcile_thread.start()
                    post_thread.join(timeout=20)
                    reconcile_thread.join(timeout=20)
                self.assertFalse(post_thread.is_alive())
                self.assertFalse(reconcile_thread.is_alive())
                self._assert_no_deadlock_error(results, "post_error")
                self._assert_no_deadlock_error(
                    results, "reconcile_error"
                )
                self.assertTrue(results.get("post"))
                self.assertEqual(
                    results.get("reconcile").status, "approved"
                )
                attempt.refresh_from_db()
                order.refresh_from_db()
                self.assertEqual(attempt.status, "approved")
                self.assertEqual(attempt.failure_code, "provider_refunded")
                self.assertEqual(attempt.post_approval_failures, 1)
                self.assertIsNotNone(attempt.post_approval_alerted_at)
                self.assertEqual(order.status, Order.Status.PAID)
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order,
                        attempt=attempt,
                        kind="post_approval_reconciliation_exhausted",
                        detail_code="provider_http_503",
                    ).count(),
                    1,
                )
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order,
                        attempt=attempt,
                        kind="post_approval_incident",
                        detail_code="refunded",
                    ).count(),
                    1,
                )
                self.assertEqual(
                    StockMovement.objects.filter(
                        variant_id=variant.pk, origin="order_payment"
                    ).count(),
                    1,
                )
                self.assertEqual(
                    Variant.objects.get(pk=variant.pk).stock_quantity, 1
                )
                self.assertEqual(
                    StockReservation.objects.get(order=order).status,
                    "consumed",
                )
                self.assertFalse(
                    payment_services._record_post_approval_failure(
                        attempt.pk,
                        "provider_http_503",
                        now=now,
                        max_checks=1,
                        window_days=30,
                    )
                )
                reconcile_attempt(
                    attempt.pk,
                    now=now,
                    gateway=self.gateway,
                    include_terminal=True,
                    raise_errors=True,
                    source="post_approval",
                )
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order,
                        kind="post_approval_reconciliation_exhausted",
                    ).count(),
                    1,
                )
                self.assertEqual(
                    PaymentIncident.objects.filter(
                        order=order, kind="post_approval_incident"
                    ).count(),
                    1,
                )

    def test_concurrent_post_approval_ticks_at_grace_deadline_create_one_incident(self):
        order, variant, _listing = self.make_order(
            stock=2,
            suffix=f"POSTTICK{uuid.uuid4().hex[:4].upper()}",
        )
        remote_order_id = f"ORD01POSTTICK{uuid.uuid4().hex[:6].upper()}"
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id=remote_order_id)

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        self.assertEqual(attempt.status, "approved")
        now = timezone.now()
        approved_at = now - timedelta(days=1, seconds=300)
        window_end = approved_at + timedelta(days=1)
        PaymentAttempt.objects.filter(pk=attempt.pk).update(
            approved_at=approved_at,
            post_approval_checks=60,
            post_approval_failures=0,
            post_approval_checked_at=window_end - timedelta(seconds=1200),
            post_approval_next_check_at=now,
            post_approval_alerted_at=None,
            post_approval_last_error="",
        )
        get_barrier = threading.Barrier(2)

        def failing_get(order_key):
            try:
                get_barrier.wait(timeout=10)
            except threading.BrokenBarrierError:
                pass
            return ProviderResponse(503, {"message": "do-not-leak-secret"})

        self.gateway.get_handler = failing_get
        with override_settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            results = self.run_concurrently(
                lambda: reconcile_pending_payments(now=now),
                lambda: reconcile_pending_payments(now=now),
            )
            repeated = reconcile_pending_payments(
                now=now + timedelta(seconds=1)
            )
        self.assertEqual(
            [result["post_approval_checked"] for result in results],
            [1, 1],
        )
        self.assertEqual(repeated["post_approval_checked"], 0)
        attempt.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(attempt.status, "approved")
        self.assertEqual(attempt.post_approval_checks, 60)
        self.assertEqual(attempt.post_approval_failures, 1)
        self.assertEqual(
            attempt.post_approval_last_error, "provider_http_503"
        )
        self.assertIsNone(attempt.post_approval_next_check_at)
        self.assertEqual(attempt.post_approval_alerted_at, now)
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            ).count(),
            1,
        )
        incident = PaymentIncident.objects.get(
            order=order,
            kind="post_approval_reconciliation_exhausted",
        )
        self.assertEqual(incident.detail_code, "provider_http_503")
        self.assertNotIn("secret", json.dumps(incident.evidence))
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order, kind="post_approval_incident"
            ).count(),
            0,
        )
        self.assertEqual(
            StockMovement.objects.filter(
                variant_id=variant.pk, origin="order_payment"
            ).count(),
            1,
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(
            len([call for call in self.gateway.calls if call[0] == "get"]),
            2,
        )

    def test_webhook_external_get_does_not_hold_event_or_order_locks(self):
        from django.db import OperationalError, transaction

        from payments import services as payment_services
        from payments.models import PaymentWebhookEvent

        order, variant, _listing = self.make_order(
            stock=2,
            suffix=f"WEBGET{uuid.uuid4().hex[:4].upper()}",
        )
        remote_order_id = f"ORD01WEBGET{uuid.uuid4().hex[:6].upper()}"
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(
                payload, order_id=remote_order_id
            )

        self.gateway.create_handler = create
        attempt, _ = create_payment_attempt(
            self.user,
            order.pk,
            {
                "operation_id": str(uuid.uuid4()),
                "method": "pix",
                "settings_version": 0,
            },
        )
        self.assertEqual(attempt.status, "approved")
        refunded = provider_order(
            captured["payload"],
            order_id=remote_order_id,
            status="refunded",
            status_detail="refunded",
            payment_status="refunded",
            payment_status_detail="refunded",
        )
        headers = signed_webhook_headers(remote_order_id)
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": remote_order_id, "type": "order"},
            webhook_body(refunded, action="order_refunded"),
        )
        self.assertTrue(created)
        now = timezone.now()
        get_started = threading.Event()
        release_get = threading.Event()

        def blocking_get(order_key):
            get_started.set()
            self.assertTrue(release_get.wait(timeout=10))
            return refunded

        self.gateway.get_handler = blocking_get
        results = {}

        def webhook_worker():
            close_old_connections()
            try:
                results["webhook"] = process_webhook_event(
                    event.pk, now=now, gateway=self.gateway
                )
            except Exception as exc:
                results["webhook_error"] = self._deadlock_detail(exc)
            finally:
                close_old_connections()

        webhook_thread = threading.Thread(
            target=webhook_worker, name="webhook-get-thread"
        )
        webhook_thread.start()
        try:
            self.assertTrue(get_started.wait(timeout=10))
            try:
                with transaction.atomic():
                    locked_event = PaymentWebhookEvent.objects.select_for_update(
                        nowait=True
                    ).get(pk=event.pk)
                    self.assertEqual(
                        locked_event.status,
                        PaymentWebhookEvent.Status.QUEUED,
                    )
            except OperationalError as exc:
                self.fail(
                    "webhook claim held the event lock during external GET: "
                    f"{self._deadlock_detail(exc)}"
                )
            writer_result = {}

            def writer():
                close_old_connections()
                try:
                    writer_result["value"] = (
                        payment_services._record_post_approval_failure(
                            attempt.pk,
                            "provider_http_503",
                            now=now,
                            max_checks=10,
                            window_days=30,
                        )
                    )
                except Exception as exc:
                    writer_result["error"] = self._deadlock_detail(exc)
                finally:
                    close_old_connections()

            writer_thread = threading.Thread(target=writer)
            writer_thread.start()
            writer_thread.join(timeout=5)
            self.assertFalse(
                writer_thread.is_alive(),
                "writer blocked while webhook external GET was in progress",
            )
            self.assertNotIn("error", writer_result, writer_result)
            self.assertTrue(writer_result.get("value"))
        finally:
            release_get.set()
            webhook_thread.join(timeout=20)
        self.assertFalse(webhook_thread.is_alive())
        self.assertNotIn("webhook_error", results, results)
        self.assertEqual(results["webhook"]["status"], "processed")
        event.refresh_from_db()
        attempt.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(
            event.status, PaymentWebhookEvent.Status.PROCESSED
        )
        self.assertEqual(attempt.status, "approved")
        self.assertEqual(attempt.failure_code, "provider_refunded")
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                kind="post_approval_incident",
                detail_code="refunded",
            ).count(),
            1,
        )
        self.assertEqual(
            StockMovement.objects.filter(
                variant_id=variant.pk, origin="order_payment"
            ).count(),
            1,
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
