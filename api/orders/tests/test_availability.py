import uuid
from datetime import timedelta
from decimal import Decimal

from django.test import override_settings
from django.utils import timezone

from accounts.tests.utils import APITestCase
from categories.services import create_category
from clients.services import confirm_client_profile, create_address
from clients.tests.api_utils import address_payload
from listings.kit_services import create_kit_draft
from listings.models import Listing
from products.models import StockMovement, Variant
from products.services import create_product, create_variant
from shipping.tests.test_quotes import QuoteAPITestBase

from orders.models import (
    CommercialLimitReservation,
    Order,
    StockReservation,
)
from orders.tests.utils import (
    OrderAPITestBase,
    cancel_order_url,
    priced_provider,
)


@override_settings(ORDERS_OPERATION_WAIT_SECONDS=0.05)
class AvailabilityGateTests(OrderAPITestBase):
    def movement_url(self, variant):
        return (
            f"/api/management/products/{variant.product_id}/"
            f"variants/{variant.pk}/movements/"
        )

    def make_quoted_single(self, *, stock=1, commercial_limit=1):
        listing, variant = self.make_single(
            name=f"Faca {uuid.uuid4()}",
            sku=f"AV-{uuid.uuid4().hex[:8]}",
            stock=stock,
            commercial_limit=commercial_limit,
            base_price="100.00",
        )
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([self.single_item(listing, variant)])
        return listing, variant, quote

    def test_last_unit_reservation_blocks_public_quote_order_until_cancel(self):
        listing, variant, quote = self.make_quoted_single(stock=1)
        # A second quote issued before the first order still exists.
        second_quote = self.create_quote(
            [self.single_item(listing, variant)]
        )
        order = self.create_order(quote)

        detail = self.client.get(f"/api/listings/{listing.slug}/")
        self.assertEqual(detail.status_code, 200)
        listing_data = detail.json()["listing"]
        self.assertFalse(listing_data["available"])
        self.assertTrue(listing_data["sold_out"])
        self.assertEqual(listing_data["unavailable_reason"], "out_of_stock")
        variant_data = listing_data["variants"][0]
        self.assertFalse(variant_data["available"])
        self.assertTrue(variant_data["sold_out"])
        self.assertEqual(variant_data["unavailable_reason"], "out_of_stock")
        self.assertEqual(variant_data["purchase_limit"], 1)

        listing_list = self.client.get("/api/listings/").json()["results"]
        listed = next(
            item for item in listing_list if item["id"] == listing.pk
        )
        self.assertFalse(listed["available"])
        self.assertTrue(listed["sold_out"])

        calls_before = len(self.calls)
        response = self.post_quote(
            self.single_payload(listing, variant)
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )
        self.assertEqual(len(self.calls), calls_before)

        response = self.post_order(self.order_payload(second_quote))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(StockReservation.objects.count(), 1)

        cancel = self.post_order(
            {}, path=cancel_order_url(order["order_id"])
        )
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(cancel.json()["order"]["status"], "cancelled")
        listing_data = self.client.get(
            f"/api/listings/{listing.slug}/"
        ).json()["listing"]
        self.assertTrue(listing_data["available"])
        self.assertFalse(listing_data["sold_out"])
        self.assertTrue(listing_data["variants"][0]["available"])

        self.patch_provider(side_effect=priced_provider(custom_price="20.00"))
        replacement = self.create_quote(
            [self.single_item(listing, variant)]
        )
        self.assertEqual(replacement["options"][0]["service_id"], 10)

    def test_commercial_limit_reserves_even_when_stock_remains(self):
        listing, variant, quote = self.make_quoted_single(
            stock=5, commercial_limit=1
        )
        self.create_order(quote)
        listing_data = self.client.get(
            f"/api/listings/{listing.slug}/"
        ).json()["listing"]
        self.assertFalse(listing_data["available"])
        self.assertTrue(listing_data["sold_out"])
        self.assertTrue(
            CommercialLimitReservation.objects.filter(
                status="active", quantity=1
            ).exists()
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 5)

        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )

    def test_kit_components_consume_shared_stock_and_hide_kit_availability(self):
        category = create_category(name="Kits Av", slug="kits-av")
        product = create_product(name="Faca Kit", category=category.pk)
        variant = create_variant(
            product.pk,
            sku="KIT-AV-FACA",
            label="9",
            base_price="100.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="5.00",
        )
        board_product = create_product(
            name="Tábua Kit", category=category.pk
        )
        board = create_variant(
            board_product.pk,
            sku="KIT-AV-TABUA",
            label="Grande",
            base_price="50.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="2.00",
        )
        Variant.objects.filter(pk=variant.pk).update(stock_quantity=2)
        Variant.objects.filter(pk=board.pk).update(stock_quantity=2)
        kit = create_kit_draft(
            title="Kit Av",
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
        kit.refresh_from_db()
        self.use_priced_provider(custom_price="18.00")
        quote = self.create_quote([self.kit_item(kit)])
        self.create_order(quote)
        kit_data = self.client.get(
            f"/api/listings/{kit.slug}/"
        ).json()["listing"]
        self.assertFalse(kit_data["available"])
        self.assertTrue(kit_data["sold_out"])
        # Board still has one spare unit, shared variant is fully reserved.
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(Variant.objects.get(pk=board.pk).stock_quantity, 2)
        response = self.post_quote(self.kit_payload(kit))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )

    def test_expired_reservation_is_ignored_immediately_in_reads(self):
        listing, variant, quote = self.make_quoted_single(stock=1)
        order = self.create_order(quote)
        expired = timezone.now() - timedelta(seconds=1)
        Order.objects.filter(pk=order["order_id"]).update(
            reservation_expires_at=expired
        )
        StockReservation.objects.filter(order_id=order["order_id"]).update(
            expires_at=expired
        )
        CommercialLimitReservation.objects.filter(
            order_id=order["order_id"]
        ).update(expires_at=expired)
        listing_data = self.client.get(
            f"/api/listings/{listing.slug}/"
        ).json()["listing"]
        self.assertTrue(listing_data["available"])
        self.assertTrue(listing_data["variants"][0]["available"])
        self.patch_provider(side_effect=priced_provider(custom_price="20.00"))
        fresh = self.create_quote([self.single_item(listing, variant)])
        self.assertEqual(fresh["subtotal"], "100.00")

    def test_admin_stock_movements_respect_active_reservations(self):
        listing, variant, quote = self.make_quoted_single(
            stock=2, commercial_limit=5
        )
        # Reserve both physical units with a two-unit order.
        quote_two = self.create_quote(
            [self.single_item(listing, variant, quantity=2)]
        )
        order = self.create_order(quote_two)
        self.assertEqual(
            StockReservation.objects.filter(
                order_id=order["order_id"], status="active"
            ).get().quantity,
            2,
        )

        admin = self.create_user("stock-admin@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        url = self.movement_url(variant)

        out = self.post_json(
            url,
            {
                "type": "out",
                "quantity": 1,
                "reason": "Venda",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(out.status_code, 409)
        self.assertEqual(out.json()["code"], "insufficient_stock")
        self.assertEqual(out.json()["available_balance"], 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(StockMovement.objects.count(), 0)

        for target in (0, 1):
            adjust = self.post_json(
                url,
                {
                    "type": "adjust",
                    "target_balance": target,
                    "reason": "Contagem",
                    "operation_id": str(uuid.uuid4()),
                },
            )
            self.assertEqual(adjust.status_code, 409)
            self.assertEqual(adjust.json()["code"], "insufficient_stock")
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )
        self.assertEqual(StockMovement.objects.count(), 0)

        entry = self.post_json(
            url,
            {
                "type": "in",
                "quantity": 3,
                "reason": "Compra",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(entry.status_code, 201)
        self.assertEqual(entry.json()["movement"]["resulting_balance"], 5)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 5)

        adjust = self.post_json(
            url,
            {
                "type": "adjust",
                "target_balance": 2,
                "reason": "Contagem",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(adjust.status_code, 201)
        self.assertEqual(adjust.json()["movement"]["resulting_balance"], 2)
        self.assertEqual(adjust.json()["movement"]["delta"], -3)

        # Exactly reserved units remain non-consumable.
        out_again = self.post_json(
            url,
            {
                "type": "out",
                "quantity": 1,
                "reason": "Venda",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(out_again.status_code, 409)
        self.assertEqual(out_again.json()["available_balance"], 0)

        # Cancel releases the hold; a new movement may now consume it.
        self.client.force_login(self.user)
        response = self.post_order({}, path=cancel_order_url(order["order_id"]))
        self.assertEqual(response.status_code, 200)
        self.client.force_login(admin)
        out_after = self.post_json(
            url,
            {
                "type": "out",
                "quantity": 2,
                "reason": "Venda",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(out_after.status_code, 201)
        self.assertEqual(
            out_after.json()["movement"]["resulting_balance"], 0
        )
        self.assertEqual(StockMovement.objects.count(), 3)
