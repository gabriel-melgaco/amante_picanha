import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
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
from orders.services import cancel_owned_order, create_order, expire_overdue_orders
from orders.tests.utils import priced_service
from payments.gateway import ProviderResponse
from payments.models import (
    PaymentAttempt,
    PaymentInstallmentRate,
    PaymentSettings,
)
from payments.services import (
    _mark_uncertain_after_provider_error,
    create_payment_attempt,
    parse_and_store_webhook,
    process_webhook_event,
    reconcile_attempt,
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
