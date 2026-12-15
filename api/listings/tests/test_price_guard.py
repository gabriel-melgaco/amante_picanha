from decimal import Decimal

from django.test import TestCase

from categories.services import create_category
from listings.services import create_listing, end_listing, publish_listing
from products.services import (
    ProductValidationError,
    create_product,
    create_variant,
    update_variant,
)


class BasePriceOfferGuardTests(TestCase):
    def setUp(self):
        self.category = create_category(name="Facas", slug="facas-preco")
        self.product = create_product(
            name="Faca Heineken", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="HEI-9",
            label="9 polegadas",
            base_price="329.90",
        )

    def active_listing(self, offer="299.90"):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[
                {"variant": self.variant.pk, "offer_price": offer}
            ],
        )
        publish_listing(listing.pk)
        return listing

    def test_active_offer_blocks_base_price_at_or_below_it(self):
        self.active_listing()
        for value in ("299.90", "250.00"):
            with self.assertRaises(ProductValidationError) as caught:
                update_variant(
                    self.product.pk, self.variant.pk, {"base_price": value}
                )
            self.assertIn("base_price", caught.exception.fields)

        self.variant.refresh_from_db()
        self.assertEqual(self.variant.base_price, Decimal("329.90"))
        entry = self.variant.listing_entries.get()
        self.assertEqual(entry.offer_price, Decimal("299.90"))

    def test_base_price_above_offer_is_allowed_and_offer_is_untouched(self):
        self.active_listing()
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "349.90"}
        )
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.base_price, Decimal("349.90"))
        entry = self.variant.listing_entries.get()
        self.assertEqual(entry.offer_price, Decimal("299.90"))

    def test_draft_and_ended_listings_do_not_block(self):
        draft = create_listing(
            product_id=self.product.pk,
            variants=[
                {"variant": self.variant.pk, "offer_price": "299.90"}
            ],
        )
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "280.00"}
        )
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.base_price, Decimal("280.00"))

        self.variant.base_price = Decimal("329.90")
        self.variant.save(update_fields=["base_price"])
        publish_listing(draft.pk)
        end_listing(draft.pk)
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "200.00"}
        )
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.base_price, Decimal("200.00"))

    def test_paused_campaign_still_blocks(self):
        from listings.services import pause_listing

        listing = self.active_listing()
        pause_listing(listing.pk)
        with self.assertRaises(ProductValidationError):
            update_variant(
                self.product.pk, self.variant.pk, {"base_price": "299.90"}
            )

    def test_clearing_base_price_is_blocked_while_an_offer_is_active(self):
        self.active_listing()
        with self.assertRaises(ProductValidationError):
            update_variant(
                self.product.pk, self.variant.pk, {"base_price": None}
            )

    def test_campaign_without_offer_does_not_block(self):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        publish_listing(listing.pk)
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "100.00"}
        )
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.base_price, Decimal("100.00"))
