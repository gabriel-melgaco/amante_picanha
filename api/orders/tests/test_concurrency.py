import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from categories.services import create_category
from clients.services import confirm_client_profile, create_address
from clients.tests.api_utils import PF, address_payload
from listings.kit_services import create_kit_draft
from listings.models import Listing
from listings.services import create_listing, publish_listing
from products.models import StockMovement, Variant
from products.services import create_product, create_variant
from shipping.crypto import encrypt_token
from shipping.models import (
    DispatchBox,
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
    ShippingOrigin,
    ShippingQuote,
    ShippingQuoteOption,
    ShippingSettings,
)
from shipping.quote_services import create_shipping_quote

from orders.models import (
    CommercialLimitReservation,
    Order,
    OrderOperation,
    StockReservation,
)
from orders.services import (
    OrderConflict,
    cancel_owned_order,
    create_order,
    expire_overdue_orders,
)
from orders.tests.utils import priced_service
from shipping.errors import ShippingConflict

User = get_user_model()
KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


@override_settings(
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
class OrderConcurrencyTests(TransactionTestCase):

    def setUp(self):
        self.now = timezone.now()
        self.user = User.objects.create_user(
            "concurrency-order@example.com", "StrongPass-123"
        )
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            primary=True,
            verified=True,
        )
        confirm_client_profile(self.user, **PF)
        self.address = create_address(self.user, **address_payload())
        self.category = create_category(
            name="Conc", slug="conc-orders"
        )
        self.kit_category = create_category(
            name="Conc Kits", slug="conc-kits-orders"
        )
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
        DispatchBox.objects.create(
            name="Caixa média",
            inner_length_cm=Decimal("50.00"),
            inner_width_cm=Decimal("35.00"),
            inner_height_cm=Decimal("20.00"),
            tare_weight_kg=Decimal("0.400"),
            max_gross_weight_kg=Decimal("10.000"),
            sort_order=2,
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
            external_account_id="conc-account",
            account_name="Conc",
            account_email="conc@example.com",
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

        def fake_provider(payload):
            subtotal = sum(
                (Decimal(v["insurance"]) for v in payload["volumes"]),
                Decimal("0.00"),
            )
            return [priced_service(payload, custom_price="20.00")]
            # priced_service derives insurance from payload, so subtotal is
            # documentary here; keep it evaluated for clarity in failures.

        # Patch the module-level provider call for the whole TransactionTestCase.
        from unittest.mock import patch

        patcher = patch(
            "shipping.quote_services.calculate_melhor_envio_shipping",
            side_effect=fake_provider,
        )
        self.patched_provider = patcher.start()
        self.addCleanup(patcher.stop)

    def make_single(self, *, stock, commercial_limit=None, suffix="A"):
        product = create_product(
            name=f"Faca Conc {suffix}", category=self.category.pk
        )
        variant = create_variant(
            product.pk,
            sku=f"CONC-{suffix}-{uuid.uuid4().hex[:6]}",
            label="9",
            base_price="100.00",
            shipping_weight_kg="1.250",
            shipping_length_cm="25.00",
            shipping_width_cm="10.00",
            shipping_height_cm="5.00",
        )
        Variant.objects.filter(pk=variant.pk).update(stock_quantity=stock)
        entry = {"variant": variant.pk}
        if commercial_limit is not None:
            entry["commercial_limit"] = commercial_limit
        listing = create_listing(
            product_id=product.pk, variants=[entry]
        )
        publish_listing(listing.pk)
        return listing, variant

    def quote_for(self, items):
        return create_shipping_quote(
            self.user,
            {"address_id": self.address.pk, "items": items},
        )

    def order_data(self, quote, operation_id=None):
        return {
            "quote_id": str(quote.pk),
            "service_id": 10,
            "operation_id": operation_id or str(uuid.uuid4()),
        }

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

    def test_two_last_unit_orders_create_one_order_and_reservation(self):
        listing, variant = self.make_single(stock=1, suffix="LAST")
        item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
        }
        quote_one = self.quote_for([item])
        quote_two = self.quote_for([item])
        user_pk = self.user.pk

        def attempt(quote):
            user = User.objects.get(pk=user_pk)
            data = self.order_data(quote)
            try:
                order, replayed = create_order(user, data)
                return ("ok", str(order.pk), replayed)
            except (ShippingConflict, OrderConflict) as exc:
                return ("conflict", exc.code, None)

        results = self.run_concurrently(
            lambda: attempt(quote_one),
            lambda: attempt(quote_two),
        )
        successes = [item for item in results if item[0] == "ok"]
        conflicts = [item for item in results if item[0] == "conflict"]
        self.assertEqual(len(successes), 1, results)
        self.assertEqual(len(conflicts), 1, results)
        self.assertIn(
            conflicts[0][1],
            (
                "shipping_quote_item_unavailable",
                "order_operation_in_progress",
            ),
        )
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(
            StockReservation.objects.filter(status="active").count(), 1
        )
        self.assertEqual(
            StockReservation.objects.get(status="active").quantity, 1
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 1
        )
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(
            OrderOperation.objects.filter(status="completed").count(), 1
        )

    def test_two_commercial_limit_orders_create_one_reservation(self):
        listing, variant = self.make_single(
            stock=5, commercial_limit=1, suffix="LIMIT"
        )
        item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
        }
        quote_one = self.quote_for([item])
        quote_two = self.quote_for([item])
        user_pk = self.user.pk

        def attempt(quote):
            user = User.objects.get(pk=user_pk)
            try:
                order, _ = create_order(user, self.order_data(quote))
                return ("ok", str(order.pk))
            except (ShippingConflict, OrderConflict) as exc:
                return ("conflict", exc.code)

        results = self.run_concurrently(
            lambda: attempt(quote_one),
            lambda: attempt(quote_two),
        )
        self.assertEqual(
            sorted(result[0] for result in results), ["conflict", "ok"]
        )
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(
            CommercialLimitReservation.objects.filter(
                status="active"
            ).count(),
            1,
        )
        self.assertEqual(
            CommercialLimitReservation.objects.get(status="active").quantity,
            1,
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 5
        )

    def test_same_operation_concurrent_returns_same_order_once(self):
        listing, variant = self.make_single(stock=5, suffix="IDEM")
        item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
        }
        quote = self.quote_for([item])
        operation_id = str(uuid.uuid4())
        user_pk = self.user.pk

        def attempt():
            user = User.objects.get(pk=user_pk)
            order, replayed = create_order(
                user, self.order_data(quote, operation_id=operation_id)
            )
            return str(order.pk), replayed

        results = self.run_concurrently(attempt, attempt)
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(sorted(r[1] for r in results), [False, True])
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(StockReservation.objects.count(), 1)
        self.assertEqual(OrderOperation.objects.count(), 1)
        self.assertEqual(
            OrderOperation.objects.get().status, "completed"
        )

    def test_cancel_and_expiry_race_releases_once_consistently(self):
        listing, variant = self.make_single(stock=2, suffix="RACE")
        quote = self.quote_for([{
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
        }])
        order, _ = create_order(self.user, self.order_data(quote))
        deadline = timezone.now() - timedelta(seconds=1)
        Order.objects.filter(pk=order.pk).update(
            reservation_expires_at=deadline
        )
        StockReservation.objects.filter(order=order).update(
            expires_at=deadline
        )
        user_pk = self.user.pk
        order_pk = order.pk

        def cancel_attempt():
            user = User.objects.get(pk=user_pk)
            try:
                cancel_owned_order(user, order_pk)
                return "cancel"
            except OrderConflict as exc:
                return exc.code

        def expire_attempt():
            return expire_overdue_orders(limit=10)["expired"]

        results = self.run_concurrently(
            cancel_attempt, expire_attempt
        )
        self.assertEqual(results[0], "cancel")
        self.assertIn(results[1], (0, 1))
        stored = Order.objects.get(pk=order_pk)
        self.assertEqual(stored.status, "expired")
        self.assertIsNotNone(stored.expired_at)
        self.assertIsNone(stored.cancelled_at)
        self.assertEqual(
            StockReservation.objects.filter(status="released").count(), 1
        )
        self.assertEqual(StockReservation.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_aggregated_single_and_kit_demand_is_checked_at_order_commit(self):
        listing, variant = self.make_single(
            stock=3, suffix="AGG"
        )
        board_product = create_product(
            name="Tábua Agg", category=self.category.pk
        )
        board = create_variant(
            board_product.pk,
            sku="AGG-BOARD",
            label="Grande",
            base_price="50.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="2.00",
        )
        Variant.objects.filter(pk=board.pk).update(stock_quantity=5)
        kit = create_kit_draft(
            title="Kit Agg",
            description="Kit",
            category_id=self.kit_category.pk,
            price="149.90",
            items=[
                {"variant": variant.pk, "quantity": 2},
                {"variant": board.pk, "quantity": 1},
            ],
            shipping_weight_kg="2.500",
            shipping_length_cm="45.00",
            shipping_width_cm="25.00",
            shipping_height_cm="12.00",
        )
        now = timezone.now()
        Listing.objects.filter(pk=kit.pk).update(
            state=Listing.State.PUBLISHED,
            starts_at=now - timedelta(minutes=1),
            published_at=now - timedelta(minutes=1),
            exposed_at=now - timedelta(minutes=1),
        )
        single_quote = self.quote_for([{
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
        }])
        mixed_quote = self.quote_for([
            {
                "listing_id": listing.pk,
                "kind": "single",
                "variant_id": variant.pk,
                "quantity": 1,
            },
            {
                "listing_id": kit.pk,
                "kind": "kit",
                "quantity": 1,
            },
        ])
        first, replayed = create_order(
            self.user, self.order_data(single_quote)
        )
        self.assertFalse(replayed)
        with self.assertRaises((ShippingConflict, OrderConflict)) as caught:
            create_order(self.user, self.order_data(mixed_quote))
        self.assertEqual(
            caught.exception.code, "shipping_quote_item_unavailable"
        )
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(
            StockReservation.objects.get(order=first).quantity, 1
        )
        self.assertEqual(
            StockReservation.objects.exclude(order=first).count(), 0
        )
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, 3
        )
