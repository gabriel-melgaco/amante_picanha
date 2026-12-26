import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone

from clients.services import update_address
from listings.models import Listing, ListingVariant
from listings.services import pause_listing
from products.models import ImageAsset, StockMovement, Variant
from products.services import update_variant
from shipping.models import DispatchBox, ShippingQuote, ShippingQuoteOption
from shipping.services import update_shipping_settings

from orders.models import (
    CommercialLimitReservation,
    Order,
    OrderItem,
    OrderItemComponent,
    OrderOperation,
    StockReservation,
)
from orders.services import order_intent_signature
from orders.tests.utils import (
    ORDERS_URL,
    OrderAPITestBase,
    cancel_order_url,
    management_cancel_order_url,
    management_order_url,
    order_url,
    priced_provider,
    priced_service,
    provider_service,
)


@override_settings(
    ORDERS_OPERATION_WAIT_SECONDS=0.05,
)
class OrderCreationAPITests(OrderAPITestBase):
    def make_quoted_single(self, **kwargs):
        options = [
            {
                "name": "Tamanho",
                "kind": "single_choice",
                "required": True,
                "choices": [{"label": "P"}, {"label": "M"}],
            },
            {
                "name": "Observação",
                "kind": "free_text",
                "required": False,
                "max_length": 20,
            },
        ]
        listing, variant = self.make_single(
            base_price="100.00",
            stock=5,
            commercial_limit=3,
            options=options,
            **kwargs,
        )
        size = listing.options.get(name="Tamanho")
        note = listing.options.get(name="Observação")
        answers = [
            {"option_id": size.pk, "choice_id": size.choices.get(label="P").pk},
            {"option_id": note.pk, "text": "  Prato   especial  "},
        ]
        self.use_priced_provider(
            custom_price="23.45",
            price="30.00",
            custom_time=4,
            delivery_time=7,
        )
        quote = self.create_quote(
            [self.single_item(listing, variant, quantity=2, options=answers)]
        )
        return listing, variant, quote, answers

    def test_requires_auth_verified_profile_csrf_and_strict_body(self):
        listing, variant, quote, _answers = self.make_quoted_single()
        payload = self.order_payload(quote)

        self.client.logout()
        response = self.post_order(payload, token=self.csrf_token())
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

        unverified = self.create_user(
            "unverified-order@example.com", verified=False
        )
        self.client.force_login(unverified)
        response = self.post_order(payload)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )

        no_profile = self.create_user(
            "no-profile-order@example.com", verified=True
        )
        self.client.force_login(no_profile)
        response = self.post_order(payload)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "profile_required")

        self.client.force_login(self.user)
        response = self.client.post(
            ORDERS_URL,
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

        for bad in (
            {**payload, "price": "1.00"},
            {**payload, "shipping_amount": "0.00"},
            {**payload, "items": []},
            {**payload, "address_id": self.address.pk},
            {**payload, "quote_id": "not-a-uuid"},
            {**payload, "service_id": True},
            {**payload, "service_id": 0},
            {**payload, "operation_id": "not-a-uuid"},
            {k: v for k, v in payload.items() if k != "quote_id"},
        ):
            response = self.post_order(bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertEqual(response.json()["code"], "validation_error")

        response = self.client.post(
            ORDERS_URL,
            data="not-json",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_json")

        response = self.client.post(
            ORDERS_URL,
            data=json.dumps(payload),
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 415)

        with self.settings(ORDERS_API_MAX_BODY_BYTES=64):
            response = self.post_order(payload)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(StockReservation.objects.count(), 0)

    def test_other_users_quote_missing_expired_and_unoffered_service(self):
        listing, variant, quote, answers = self.make_quoted_single()
        payload = self.order_payload(quote)

        other = self.create_user("other-order@example.com", verified=True)
        from clients.services import confirm_client_profile, create_address
        from clients.tests.api_utils import PJ, address_payload

        confirm_client_profile(other, **PJ)
        other_address = create_address(other, **address_payload())
        self.client.force_login(other)
        other_quote = self.create_quote(
            address_id=other_address.pk,
            items=[self.single_item(listing, variant, quantity=1, options=answers)],
            provider=priced_provider_for_tests,
        )
        self.client.force_login(other)
        response = self.post_order(self.order_payload(other_quote))
        self.assertEqual(response.status_code, 201)

        self.client.force_login(self.user)
        before = Order.objects.count()
        response = self.post_order({
            **self.order_payload(quote),
            "quote_id": other_quote["quote_id"],
        })
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "shipping_quote_not_found")
        response = self.post_order({
            **self.order_payload(quote),
            "quote_id": str(uuid.uuid4()),
        })
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "shipping_quote_not_found")
        self.assertEqual(Order.objects.count(), before)

        # Service 20 is enabled but was not part of the persisted quote.
        response = self.post_order(self.order_payload(quote, service_id=20))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_option_unavailable"
        )
        self.assertEqual(Order.objects.count(), before)

        ShippingQuote.objects.filter(pk=quote["quote_id"]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "shipping_quote_expired")
        self.assertEqual(Order.objects.count(), before)
        self.assertEqual(
            StockReservation.objects.filter(order__user=self.user).count(), 0
        )

    def test_success_persists_snapshots_reservations_and_no_stock_movement(self):
        listing, variant, quote, answers = self.make_quoted_single()
        stock_before = Variant.objects.get(pk=variant.pk).stock_quantity
        movement_before = StockMovement.objects.count()
        option = ShippingQuoteOption.objects.get(
            quote_id=quote["quote_id"], service_external_id=10
        )
        stored_quote = ShippingQuote.objects.get(pk=quote["quote_id"])
        operation_id = str(uuid.uuid4())
        response = self.post_order(
            self.order_payload(quote, operation_id=operation_id)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assert_no_store(response)
        body = response.json()
        self.assertEqual(set(body), {"order", "replayed"})
        self.assertFalse(body["replayed"])
        order = body["order"]

        self.assertEqual(order["status"], "awaiting_payment")
        self.assertEqual(order["status_label"], "Aguardando pagamento")
        self.assertEqual(order["fulfillment_method"], "carrier_delivery")
        self.assertEqual(order["subtotal"], "200.00")
        self.assertEqual(order["shipping_amount"], "23.45")
        self.assertEqual(order["total"], "223.45")
        self.assertEqual(order["buyer"]["full_name"], "Ana Silva")
        self.assertEqual(order["buyer"]["document"], "52998224725")
        self.assertEqual(
            order["delivery_address"]["postal_code"], "01310100"
        )
        self.assertEqual(order["delivery_address"]["street"], "Avenida Paulista")
        self.assertEqual(order["service"]["custom_price"], "23.45")
        self.assertEqual(order["service"]["original_price"], "30.00")
        self.assertEqual(order["service"]["custom_delivery_time"], 4)
        self.assertEqual(order["service"]["original_delivery_time"], 7)
        self.assertEqual(order["local_boxes"], stored_quote.local_boxes)
        self.assertEqual(order["provider_packages"], option.provider_packages)
        self.assertEqual(order["packages_link"], option.packages_link)
        self.assertEqual(order["packing_algorithm_version"], "v1")
        self.assertEqual(order["packing_settings_version"], 0)
        self.assertEqual(
            [event["type"] for event in order["timeline"]], ["created"]
        )
        self.assertEqual(len(order["items"]), 1)
        item = order["items"][0]
        self.assertEqual(item["kind"], "single")
        self.assertEqual(item["listing_id"], listing.pk)
        self.assertEqual(item["variant_id"], variant.pk)
        self.assertEqual(item["quantity"], 2)
        self.assertEqual(item["unit_price"], "100.00")
        self.assertEqual(item["total_price"], "200.00")
        self.assertEqual(item["sku"], "FACA-1")
        self.assertEqual(item["name"], "Faca")
        self.assertEqual(item["components"], [])
        self.assertEqual(
            [(opt["kind"], opt.get("choice_label"), opt.get("text")) for opt in item["options"]],
            [("single_choice", "P", None), ("free_text", None, "Prato especial")],
        )
        self.assertEqual(item["physical"]["weight_kg"], "1.250")

        stored = Order.objects.get(pk=order["order_id"])
        self.assertEqual(stored.quote_id, stored_quote.pk)
        self.assertEqual(stored.quote_option_id, option.pk)
        self.assertEqual(stored.shipping_amount, Decimal("23.45"))
        self.assertEqual(stored.total, Decimal("223.45"))
        self.assertEqual(stored.fulfillment_method, "carrier_delivery")
        self.assertAlmostEqual(
            (stored.reservation_expires_at - stored.created_at).total_seconds(),
            30 * 60,
            delta=5,
        )
        self.assertEqual(OrderItem.objects.filter(order=stored).count(), 1)
        reservations = list(StockReservation.objects.filter(order=stored))
        self.assertEqual(len(reservations), 1)
        reservation = reservations[0]
        self.assertEqual(reservation.variant_id, variant.pk)
        self.assertEqual(reservation.quantity, 2)
        self.assertEqual(reservation.status, "active")
        self.assertEqual(
            reservation.expires_at, stored.reservation_expires_at
        )
        commercial = list(
            CommercialLimitReservation.objects.filter(order=stored)
        )
        self.assertEqual(len(commercial), 1)
        self.assertEqual(commercial[0].quantity, 2)
        self.assertEqual(commercial[0].listing_variant.variant_id, variant.pk)
        self.assertEqual(commercial[0].status, "active")
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, stock_before)
        self.assertEqual(StockMovement.objects.count(), movement_before)

        operation = OrderOperation.objects.get(
            user=self.user, operation_id=operation_id
        )
        self.assertEqual(operation.status, "completed")
        self.assertEqual(operation.order_id, stored.pk)
        self.assertIsNone(operation.lease_token)

        text = response.content.decode()
        for forbidden in (
            "fixture-quote-access",
            "fixture-quote-refresh",
            "client-quote-secret-must-not-leak",
            "quote_fingerprint",
            "access_token",
            "refresh_token",
        ):
            self.assertNotIn(forbidden, text)
        self.assertEqual(ShippingQuote.objects.filter(pk=stored_quote.pk).count(), 1)

    def test_kit_components_and_shared_variant_reservations(self):
        listing, variant = self.make_single(
            name="Faca A",
            sku="FACA-KIT",
            stock=5,
            base_price="100.00",
            commercial_limit=5,
        )
        from categories.services import create_category
        from listings.kit_services import create_kit_draft
        from products.services import create_product, create_variant

        category = create_category(name="Kits Ordem", slug="kits-ordem")
        board_product = create_product(
            name="Tábua", category=category.pk
        )
        board = create_variant(
            board_product.pk,
            sku="TABUA-KIT",
            label="Grande",
            base_price="50.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="2.00",
        )
        Variant.objects.filter(pk=board.pk).update(stock_quantity=5)
        kit = create_kit_draft(
            title="Kit Faca e Tábua",
            description="Kit",
            category_id=category.pk,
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
        self.use_priced_provider(
            service_id=10,
            custom_price="18.00",
            company_id=1,
        )
        quote = self.create_quote([
            self.single_item(listing, variant, quantity=1),
            self.kit_item(kit, quantity=2),
        ])
        self.assertEqual(quote["subtotal"], "399.80")

        order = self.create_order(quote)
        self.assertEqual(order["status"], "awaiting_payment")
        self.assertEqual(order["shipping_amount"], "18.00")
        self.assertEqual(order["total"], "417.80")
        self.assertEqual(len(order["items"]), 2)
        kit_item_payload = next(
            item for item in order["items"] if item["kind"] == "kit"
        )
        self.assertEqual(kit_item_payload["quantity"], 2)
        self.assertEqual(len(kit_item_payload["components"]), 2)
        self.assertEqual(
            sorted(c["variant_id"] for c in kit_item_payload["components"]),
            sorted([variant.pk, board.pk]),
        )
        stored = Order.objects.get(pk=order["order_id"])
        reservations = list(
            StockReservation.objects.filter(order=stored).order_by("pk")
        )
        by_variant = {}
        for reservation in reservations:
            by_variant[reservation.variant_id] = (
                by_variant.get(reservation.variant_id, 0) + reservation.quantity
            )
        # single 1 + kit(2 units * 2 components) = 5 of shared variant.
        self.assertEqual(by_variant[variant.pk], 5)
        self.assertEqual(by_variant[board.pk], 2)
        commercial = list(
            CommercialLimitReservation.objects.filter(order=stored)
        )
        self.assertEqual(len(commercial), 1)
        self.assertEqual(commercial[0].quantity, 1)
        self.assertEqual(OrderItemComponent.objects.filter(
            order_item__order=stored
        ).count(), 2)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 5)
        self.assertEqual(Variant.objects.get(pk=board.pk).stock_quantity, 5)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_requote_price_change_returns_new_quote_without_order(self):
        listing, variant, quote, answers = self.make_quoted_single()
        self.calls.clear()
        self.patch_provider(
            side_effect=priced_provider(
                custom_price="29.90", price="35.00"
            )
        )
        operation_id = str(uuid.uuid4())
        response = self.post_order(
            self.order_payload(quote, operation_id=operation_id)
        )
        self.assertEqual(response.status_code, 409)
        body = response.json()
        self.assertEqual(body["code"], "shipping_quote_changed")
        self.assertIn("quote", body)
        new_quote = body["quote"]
        self.assertNotEqual(new_quote["quote_id"], quote["quote_id"])
        self.assertEqual(new_quote["options"][0]["custom_price"], "29.90")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(StockReservation.objects.count(), 0)
        self.assertEqual(CommercialLimitReservation.objects.count(), 0)
        operation = OrderOperation.objects.get(
            user=self.user, operation_id=operation_id
        )
        self.assertEqual(operation.status, "pending")
        self.assertIsNone(operation.lease_token)
        self.assertIsNone(operation.lease_expires_at)
        self.assertEqual(ShippingQuote.objects.count(), 2)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 5)
        self.assertEqual(StockMovement.objects.count(), 0)
        conflict = self.post_order(
            self.order_payload(
                quote, service_id=20, operation_id=operation_id
            )
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["code"], "order_operation_conflict")
        self.assertEqual(Order.objects.count(), 0)

    def test_requote_original_values_delivery_and_packages_change_returns_changed(self):
        changes = [
            {"price": "31.00"},
            {"custom_time": 6},
            {"delivery_time": 8},
        ]
        for change in changes:
            with self.subTest(change=change):
                listing, variant = self.make_single(
                    name=f"Faca {uuid.uuid4()}",
                    sku=f"SKU-{uuid.uuid4().hex[:8]}",
                    stock=5,
                )
                self.use_priced_provider(
                    custom_price="23.45",
                    price="30.00",
                    custom_time=4,
                    delivery_time=7,
                )
                quote = self.create_quote([
                    self.single_item(listing, variant, quantity=1)
                ])
                # Remove the old quote's reservation footprint (none) and
                # clear cleanup-sensitive related rows only from this test.
                self.patch_provider(
                    side_effect=priced_provider(
                        custom_price="23.45",
                        price=change.get("price", "30.00"),
                        custom_time=change.get("custom_time", 4),
                        delivery_time=change.get("delivery_time", 7),
                    )
                )
                response = self.post_order(self.order_payload(quote))
                self.assertEqual(response.status_code, 409)
                self.assertEqual(
                    response.json()["code"], "shipping_quote_changed"
                )
                self.assertEqual(Order.objects.count(), 0)
                self.assertNotEqual(
                    response.json()["quote"]["quote_id"], quote["quote_id"]
                )

        # Provider packages change while totals still match insurance.
        listing, variant = self.make_single(
            name="Faca Packages", sku="SKU-PACKAGES", stock=5
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([
            self.single_item(listing, variant, quantity=1)
        ])

        def changed_packages(payload):
            subtotal = sum(
                (Decimal(v["insurance"]) for v in payload["volumes"]),
                Decimal("0.00"),
            )
            return [provider_service(
                custom_price="20.00",
                packages=[
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "1.450",
                        "insurance_value": "40.00",
                        "products": [],
                    },
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "1.450",
                        "insurance_value": "60.00",
                        "products": [],
                    },
                ],
            )]

        self.patch_provider(side_effect=changed_packages)
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "shipping_quote_changed")
        self.assertEqual(Order.objects.count(), 0)

    def test_listing_or_address_changes_requote_and_block_old_contract(self):
        listing, variant, quote, answers = self.make_quoted_single()
        update_variant(
            listing.product_id,
            variant.pk,
            {"base_price": "120.00"},
        )
        self.calls.clear()
        self.patch_provider(
            side_effect=priced_provider_custom(
                base_price_override="120.00"
            )
        )
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(response.status_code, 409, response.content.decode())
        body = response.json()
        self.assertEqual(body["code"], "shipping_quote_changed")
        self.assertEqual(body["quote"]["subtotal"], "240.00")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(StockReservation.objects.count(), 0)

        # Address change invalidates the persisted quote contract.
        ShippingQuote.objects.all().delete()
        OrderOperation.objects.all().delete()
        listing, variant = self.make_single(
            name="Faca Endereco", sku="SKU-ENDERECO", stock=5
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([
            self.single_item(listing, variant, quantity=1)
        ])
        update_address(self.user, self.address.pk, street="Rua Nova")
        self.patch_provider(side_effect=priced_provider(custom_price="20.00"))
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(response.status_code, 409)
        body = response.json()
        self.assertEqual(body["code"], "shipping_quote_changed")
        self.assertEqual(
            body["quote"]["options"][0]["custom_price"], "20.00"
        )
        self.assertEqual(Order.objects.count(), 0)

    def test_unavailable_listing_or_packing_change_blocks_without_new_order(self):
        listing, variant, quote, _answers = self.make_quoted_single()
        pause_listing(listing.pk)
        self.calls.clear()
        self.patch_provider(side_effect=priced_provider())
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )
        self.assertEqual(self.calls, [])
        self.assertEqual(Order.objects.count(), 0)

        pause_resumed = self.make_single(
            name="Outra", sku="OUTRA-ORDEM", stock=5
        )
        other_listing, other_variant = pause_resumed
        self.patch_provider(side_effect=priced_provider())
        other_quote = self.create_quote([
            self.single_item(other_listing, other_variant)
        ])
        DispatchBox.objects.update(is_active=False)
        self.patch_provider(side_effect=priced_provider())
        response = self.post_order(self.order_payload(other_quote))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_packing_unavailable"
        )
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(StockReservation.objects.count(), 0)


def priced_provider_for_tests(payload):
    return [
        priced_service(
            payload,
            custom_price="23.45",
            price="30.00",
            custom_time=4,
            delivery_time=7,
        )
    ]


def priced_provider_custom(*, base_price_override):
    def build(payload):
        subtotal = sum(
            (Decimal(v["insurance"]) for v in payload["volumes"]),
            Decimal("0.00"),
        )
        return [priced_service_at_subtotal(subtotal)]

    return build


def priced_service_at_subtotal(subtotal):
    return provider_service(
        custom_price="23.45",
        price="30.00",
        custom_time=4,
        delivery_time=7,
        packages=[
            {
                "format": "box",
                "dimensions": {"height": 10, "width": 20, "length": 30},
                "weight": "1.450",
                "insurance_value": format(subtotal, ".2f"),
                "products": [],
            }
        ],
    )


@override_settings(ORDERS_OPERATION_WAIT_SECONDS=0.05)
class OrderIdempotencyTests(OrderAPITestBase):
    def make_order(self):
        listing, variant = self.make_single(
            name=f"Faca {uuid.uuid4()}",
            sku=f"IDEM-{uuid.uuid4().hex[:8]}",
            stock=5,
            base_price="100.00",
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([
            self.single_item(listing, variant)
        ])
        order = self.create_order(quote)
        return listing, variant, quote, order

    def test_replay_returns_same_order_even_after_quote_expiry_and_current_status(self):
        listing, variant, quote, order = self.make_order()
        operation_id = str(
            OrderOperation.objects.get(order_id=order["order_id"]).operation_id
        )
        calls_before = len(self.calls)
        ShippingQuote.objects.filter(pk=quote["quote_id"]).update(
            expires_at=timezone.now() - timedelta(hours=1)
        )
        payload = self.order_payload(quote, operation_id=operation_id)
        response = self.post_order(payload)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["replayed"])
        self.assertEqual(
            response.json()["order"]["order_id"], order["order_id"]
        )
        self.assertEqual(
            response.json()["order"]["status"], "awaiting_payment"
        )
        self.assertEqual(len(self.calls), calls_before)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(StockReservation.objects.count(), 1)

        # Current status on replay remains the order status, not a new creation.
        detail = self.client.get(order_url(order["order_id"]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["order"]["status"], "awaiting_payment")
        cancel = self.post_order({}, path=cancel_order_url(order["order_id"]))
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(cancel.json()["order"]["status"], "cancelled")
        replay_after_cancel = self.post_order(payload)
        self.assertEqual(replay_after_cancel.status_code, 200)
        self.assertEqual(
            replay_after_cancel.json()["order"]["status"], "cancelled"
        )
        self.assertTrue(replay_after_cancel.json()["replayed"])

    def test_operation_conflict_for_different_intent_and_user_scoped(self):
        listing, variant, quote, order = self.make_order()
        operation_id = str(
            OrderOperation.objects.get(order_id=order["order_id"]).operation_id
        )
        response = self.post_order(
            self.order_payload(
                quote, service_id=20, operation_id=operation_id
            )
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "order_operation_conflict")
        response = self.post_order(
            self.order_payload(
                quote,
                operation_id=str(uuid.uuid4()),
            )
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Order.objects.count(), 2)

        # Same operation key for another account is independent.
        other = self.create_user("other-idem@example.com", verified=True)
        from clients.services import confirm_client_profile, create_address
        from clients.tests.api_utils import PJ, address_payload

        confirm_client_profile(other, **PJ)
        other_address = create_address(other, **address_payload())
        self.client.force_login(other)
        self.patch_provider(side_effect=priced_provider(custom_price="20.00"))
        other_quote = self.create_quote(
            address_id=other_address.pk,
            items=[{
                "listing_id": listing.pk,
                "kind": "single",
                "variant_id": variant.pk,
                "quantity": 1,
            }],
        )
        response = self.post_order(self.order_payload(
            other_quote, operation_id=operation_id
        ))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["order"]["order_id"] != order["order_id"], True)

    def test_pending_operation_expired_lease_recovers_and_active_lease_conflicts(self):
        listing, variant = self.make_single(
            name="Faca Pending", sku="PENDING-1", stock=5
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([self.single_item(listing, variant)])
        operation_id = str(uuid.uuid4())
        signature = order_intent_signature(
            uuid.UUID(quote["quote_id"]), 10
        )
        now = timezone.now()
        operation = OrderOperation.objects.create(
            user=self.user,
            operation_id=operation_id,
            intent_signature=signature,
            status="pending",
            lease_token=uuid.uuid4(),
            lease_expires_at=now - timedelta(seconds=1),
            attempt_count=1,
        )
        response = self.post_order(
            self.order_payload(quote, operation_id=operation_id)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        operation.refresh_from_db()
        self.assertEqual(operation.status, "completed")
        self.assertEqual(
            str(operation.order_id), response.json()["order"]["order_id"]
        )
        self.assertEqual(Order.objects.count(), 1)

        # Active pending lease returns a safe in-progress conflict without
        # deleting or taking over the live operation.
        listing2, variant2 = self.make_single(
            name="Faca Pending 2", sku="PENDING-2", stock=5
        )
        quote2 = self.create_quote([self.single_item(listing2, variant2)])
        op2 = str(uuid.uuid4())
        pending = OrderOperation.objects.create(
            user=self.user,
            operation_id=op2,
            intent_signature=order_intent_signature(
                uuid.UUID(quote2["quote_id"]), 10
            ),
            status="pending",
            lease_token=uuid.uuid4(),
            lease_expires_at=timezone.now() + timedelta(minutes=5),
            attempt_count=1,
        )
        response = self.post_order(
            self.order_payload(quote2, operation_id=op2)
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "order_operation_in_progress")
        self.assertIn("Retry-After", response)
        self.assertTrue(OrderOperation.objects.filter(pk=pending.pk).exists())
        self.assertEqual(Order.objects.count(), 1)

    def test_no_payment_edit_or_delete_routes_and_generic_methods_blocked(self):
        listing, variant, quote, order = self.make_order()
        oid = order["order_id"]
        for method in ("patch", "put", "delete"):
            response = getattr(self.client, method)(
                order_url(oid),
                data="{}",
                content_type="application/json",
                HTTP_X_CSRFTOKEN=self.csrf_token(),
            )
            self.assertEqual(response.status_code, 405)
        self.assertEqual(Order.objects.get().status, "awaiting_payment")


@override_settings(ORDERS_OPERATION_WAIT_SECONDS=0.05)
class OrderReadCancelAndAdminTests(OrderAPITestBase):
    def make_order(self, *, status_now=None):
        listing, variant = self.make_single(
            name=f"Faca {uuid.uuid4()}",
            sku=f"READ-{uuid.uuid4().hex[:8]}",
            stock=5,
            commercial_limit=3,
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([self.single_item(listing, variant)])
        order = self.create_order(quote)
        return listing, variant, quote, order

    def test_order_detail_includes_current_product_thumbnail(self):
        listing, variant, _quote, order = self.make_order()
        asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            variant=variant,
            storage_key="orders/test-thumb.png",
            content_type="image/png",
            byte_size=32,
            width=80,
            height=80,
            sha256="a" * 64,
        )
        variant.image = asset
        variant.save(update_fields=["image"])

        detail = self.client.get(order_url(order["order_id"])).json()["order"]
        self.assertEqual(
            detail["items"][0]["image"],
            {
                "url": f"/api/listings/{listing.slug}/variants/{variant.pk}/image/?v={asset.pk}",
                "width": 80,
                "height": 80,
            },
        )

        product_asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            product=listing.product,
            storage_key="orders/test-product-thumb.png",
            content_type="image/png",
            byte_size=32,
            width=90,
            height=90,
            sha256="b" * 64,
        )
        variant.image = None
        variant.save(update_fields=["image"])
        listing.product.image = product_asset
        listing.product.save(update_fields=["image"])
        detail = self.client.get(order_url(order["order_id"])).json()["order"]
        self.assertEqual(
            detail["items"][0]["image"]["url"],
            f"/api/listings/{listing.slug}/image/?v={product_asset.pk}",
        )

    def test_owner_list_and_detail_are_isolated_and_list_has_no_snapshots(self):
        listing, variant, quote, order = self.make_order()
        response = self.client.get(ORDERS_URL)
        self.assertEqual(response.status_code, 200)
        self.assert_no_store(response)
        body = response.json()
        self.assertEqual(
            set(body), {"count", "page", "page_size", "pages", "results"}
        )
        self.assertEqual(body["count"], 1)
        summary = body["results"][0]
        self.assertEqual(
            set(summary),
            {
                "order_id",
                "status",
                "status_label",
                "fulfillment_method",
                "subtotal",
                "shipping_amount",
                "total",
                "item_count",
                "created_at",
                "reservation_expires_at",
                "payment",
            },
        )
        self.assertEqual(summary["order_id"], order["order_id"])
        self.assertEqual(summary["item_count"], 1)
        self.assertIsNone(summary["payment"])
        self.assertNotIn("buyer", summary)
        self.assertNotIn("delivery_address", summary)
        text = json.dumps(body)
        for forbidden in (
            "Ana Silva",
            "52998224725",
            "Avenida Paulista",
            "fixture-quote-access",
        ):
            self.assertNotIn(forbidden, text)

        detail = self.client.get(order_url(order["order_id"]))
        self.assertEqual(detail.status_code, 200)
        self.assert_no_store(detail)
        self.assertEqual(detail.json()["order"], order)

        other = self.create_user("other-read-order@example.com", verified=True)
        from clients.services import confirm_client_profile
        from clients.tests.api_utils import PJ

        confirm_client_profile(other, **PJ)
        self.client.force_login(other)
        self.assertEqual(self.client.get(ORDERS_URL).json()["count"], 0)
        response = self.client.get(order_url(order["order_id"]))
        missing = self.client.get(order_url(uuid.uuid4()))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(response.json(), missing.json())
        self.assertEqual(response.json()["code"], "order_not_found")
        self.assertEqual(
            self.client.get(order_url("invalid-id")).status_code, 404
        )

    def test_cancel_owned_order_releases_reservations_and_is_idempotent(self):
        listing, variant, quote, order = self.make_order()
        oid = order["order_id"]
        self.assertEqual(
            StockReservation.objects.filter(status="active").count(), 1
        )
        response = self.post_order({}, path=cancel_order_url(oid))
        self.assertEqual(response.status_code, 200, response.content.decode())
        cancelled = response.json()["order"]
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(cancelled["status_label"], "Cancelado")
        self.assertEqual(cancelled["cancelled_at"] is not None, True)
        self.assertEqual(
            [e["type"] for e in cancelled["timeline"]],
            ["created", "cancelled"],
        )
        self.assertEqual(
            StockReservation.objects.filter(status="released").count(), 1
        )
        self.assertEqual(
            CommercialLimitReservation.objects.filter(status="released").count(),
            1,
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 5)
        self.assertEqual(StockMovement.objects.count(), 0)

        again = self.post_order({}, path=cancel_order_url(oid))
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["order"]["status"], "cancelled")
        self.assertEqual(StockReservation.objects.count(), 1)
        self.assertEqual(StockReservation.objects.filter(status="released").count(), 1)

        # Owner can create a fresh quote and order after release.
        self.patch_provider(side_effect=priced_provider(custom_price="20.00"))
        new_quote = self.create_quote([
            self.single_item(listing, variant)
        ])
        new_order = self.create_order(new_quote)
        self.assertNotEqual(new_order["order_id"], oid)

        other = self.create_user("other-cancel@example.com", verified=True)
        from clients.services import confirm_client_profile
        from clients.tests.api_utils import PJ

        confirm_client_profile(other, **PJ)
        self.client.force_login(other)
        response = self.post_order({}, path=cancel_order_url(new_order["order_id"]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Order.objects.get(pk=new_order["order_id"]).status, "awaiting_payment")

    def test_admin_requires_grant_and_supports_filters_detail_cancel(self):
        listing, variant, quote, order = self.make_order()
        staff_without_grant = self.create_user(
            "staff-no-grant@example.com",
            verified=True,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_without_grant)
        response = self.client.get("/api/management/orders/")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")
        response = self.client.get(management_order_url(order["order_id"]))
        self.assertEqual(response.status_code, 403)
        response = self.post_order(
            {}, path=management_cancel_order_url(order["order_id"])
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.user)
        older = self.make_order()[3]
        Order.objects.filter(pk=older["order_id"]).update(
            created_at=timezone.now() - timedelta(days=10)
        )
        admin = self.create_user("admin-order@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        response = self.client.get("/api/management/orders/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 2)
        for summary in response.json()["results"]:
            self.assertNotIn("buyer", summary)
            self.assertNotIn("delivery_address", summary)
            self.assertNotIn("document", summary)

        response = self.client.get(
            "/api/management/orders/?status=expired&page=1&page_size=10"
        )
        self.assertEqual(response.json()["count"], 0)
        response = self.client.get(
            "/api/management/orders/?created_from=not-a-date"
        )
        self.assertEqual(response.status_code, 400)
        from datetime import date

        today = timezone.localdate().isoformat()
        response = self.client.get(
            f"/api/management/orders/?created_from={today}&created_to={today}"
        )
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(
            response.json()["results"][0]["order_id"], order["order_id"]
        )

        detail = self.client.get(management_order_url(order["order_id"]))
        self.assertEqual(detail.status_code, 200)
        self.assertIn("buyer", detail.json()["order"])
        self.assertIn("timeline", detail.json()["order"])
        self.assertIn("melhor_envio", detail.json()["order"])
        text = detail.content.decode()
        for forbidden in ("fixture-quote-access", "fixture-quote-refresh"):
            self.assertNotIn(forbidden, text)

        cancel = self.post_order(
            {}, path=management_cancel_order_url(order["order_id"])
        )
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(cancel.json()["order"]["status"], "cancelled")
        self.assertIn("melhor_envio", cancel.json()["order"])
        detail = self.client.get(management_order_url(order["order_id"]))
        self.assertEqual(
            [e["type"] for e in detail.json()["order"]["timeline"]],
            ["created", "cancelled"],
        )

    def test_snapshots_survive_source_edits_and_address_delete_is_protected(self):
        listing, variant, quote, order = self.make_order()
        update_address(
            self.user,
            self.address.pk,
            street="Rua Editada",
            city="Campinas",
            label="Outro",
        )
        update_variant(
            listing.product_id,
            variant.pk,
            {"label": "Novo rótulo", "sku": "SKU-NOVO"},
        )
        DispatchBox.objects.update(inner_length_cm=Decimal("77.00"))
        update_shipping_settings({"reservation_minutes": 45}, 0)
        detail = self.client.get(order_url(order["order_id"])).json()["order"]
        self.assertEqual(detail["delivery_address"]["street"], "Avenida Paulista")
        self.assertEqual(detail["delivery_address"]["label"], "Casa")
        self.assertEqual(detail["items"][0]["sku"], order["items"][0]["sku"])
        self.assertEqual(detail["items"][0]["variant_label"], "9 polegadas")
        self.assertNotEqual(
            detail["local_boxes"][0]["inner_length_cm"], "77.00"
        )
        self.assertEqual(detail["total"], order["total"])

        from clients.models import Address
        from django.db.models import ProtectedError

        with self.assertRaises(ProtectedError):
            Address.objects.get(pk=self.address.pk).delete()

    def test_order_model_immutability_and_constraints(self):
        listing, variant, quote, order = self.make_order()
        stored = Order.objects.get(pk=order["order_id"])
        stored.subtotal = Decimal("1.00")
        with self.assertRaises(ValueError):
            stored.save()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrderOperation.objects.create(
                    user=self.user,
                    operation_id=OrderOperation.objects.get(
                        order_id=order["order_id"]
                    ).operation_id,
                    intent_signature="a" * 64,
                    status="pending",
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StockReservation.objects.create(
                    order=Order.objects.get(pk=order["order_id"]),
                    order_item=OrderItem.objects.get(order_id=order["order_id"]),
                    variant=variant,
                    quantity=0,
                    expires_at=timezone.now(),
                )


@override_settings(ORDERS_OPERATION_WAIT_SECONDS=0.05)
class OrderExpiryTests(OrderAPITestBase):
    def make_order(self):
        listing, variant = self.make_single(
            name=f"Faca Exp {uuid.uuid4()}",
            sku=f"EXP-{uuid.uuid4().hex[:8]}",
            stock=2,
            commercial_limit=2,
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([self.single_item(listing, variant)])
        order = self.create_order(quote)
        return listing, variant, quote, order

    def test_expired_reservations_are_ignored_before_worker_and_task_reconciles(self):
        from orders.services import expire_overdue_orders

        listing, variant, quote, order = self.make_order()
        stored = Order.objects.get(pk=order["order_id"])
        expired_at = timezone.now() - timedelta(seconds=1)
        Order.objects.filter(pk=stored.pk).update(
            reservation_expires_at=expired_at
        )
        StockReservation.objects.filter(order=stored).update(expires_at=expired_at)
        CommercialLimitReservation.objects.filter(order=stored).update(
            expires_at=expired_at
        )

        # Public availability and quote gates immediately ignore the expired hold.
        listing_detail = self.client.get(f"/api/listings/{listing.slug}/")
        self.assertEqual(listing_detail.status_code, 200)
        listing_data = listing_detail.json()["listing"]
        self.assertTrue(listing_data["available"])
        self.assertTrue(listing_data["variants"][0]["available"])

        self.patch_provider(side_effect=priced_provider(custom_price="20.00"))
        fresh_quote = self.create_quote([
            self.single_item(listing, variant)
        ])
        self.assertEqual(fresh_quote["options"][0]["service_id"], 10)

        # Read exposes the effective status even before worker reconciliation.
        detail = self.client.get(order_url(order["order_id"]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["order"]["status"], "expired")

        result = expire_overdue_orders(limit=10)
        self.assertEqual(result["expired"], 1)
        stored.refresh_from_db()
        self.assertEqual(stored.status, "expired")
        self.assertIsNotNone(stored.expired_at)
        self.assertIsNone(stored.cancelled_at)
        self.assertEqual(
            StockReservation.objects.filter(status="released").count(), 1
        )
        self.assertEqual(
            CommercialLimitReservation.objects.filter(status="released").count(),
            1,
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(StockMovement.objects.count(), 0)

        # Expiry is idempotent and cancellation is a consistent no-op.
        self.assertEqual(expire_overdue_orders(limit=10)["expired"], 0)
        cancel = self.post_order(
            {}, path=cancel_order_url(order["order_id"])
        )
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(cancel.json()["order"]["status"], "expired")
        stored.refresh_from_db()
        self.assertEqual(stored.status, "expired")
        self.assertIsNone(stored.cancelled_at)
        detail = self.client.get(order_url(order["order_id"])).json()["order"]
        self.assertEqual(detail["items"][0]["listing_id"], listing.pk)
        self.assertEqual(detail["total"], order["total"])

    def test_task_batches_limit_and_does_not_need_provider(self):
        from orders.services import expire_overdue_orders

        orders = [self.make_order()[3] for _ in range(2)]
        expired_at = timezone.now() - timedelta(minutes=1)
        Order.objects.filter(pk__in=[o["order_id"] for o in orders]).update(
            reservation_expires_at=expired_at
        )
        StockReservation.objects.filter(order_id__in=[o["order_id"] for o in orders]).update(
            expires_at=expired_at
        )
        CommercialLimitReservation.objects.filter(
            order_id__in=[o["order_id"] for o in orders]
        ).update(expires_at=expired_at)
        calls_before = len(self.calls)
        first = expire_overdue_orders(limit=1)
        self.assertEqual(first["expired"], 1)
        self.assertEqual(
            Order.objects.filter(status="expired").count(), 1
        )
        self.assertEqual(len(self.calls), calls_before)
        second = expire_overdue_orders(limit=10)
        self.assertEqual(second["expired"], 1)
        self.assertEqual(
            Order.objects.filter(status="expired").count(), 2
        )

    def test_cancel_after_reservation_deadline_becomes_expired_not_cancelled(self):
        listing, variant, quote, order = self.make_order()
        stored = Order.objects.get(pk=order["order_id"])
        Order.objects.filter(pk=stored.pk).update(
            reservation_expires_at=timezone.now() - timedelta(seconds=1)
        )
        response = self.post_order(
            {}, path=cancel_order_url(order["order_id"])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["order"]["status"], "expired")
        stored.refresh_from_db()
        self.assertEqual(stored.status, "expired")
        self.assertIsNone(stored.cancelled_at)
