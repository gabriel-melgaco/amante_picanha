import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from django.db import close_old_connections
from django.test import TransactionTestCase

from categories.services import create_category
from listings.models import Listing, ListingVariant
from listings.services import (
    ListingConflict,
    ListingValidationError,
    create_listing,
    publish_listing,
)
from products.services import (
    ProductValidationError,
    create_product,
    create_variant,
    update_variant,
)


class ListingConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.category = create_category(name="Corrida", slug="corrida-anuncios")
        self.product = create_product(
            name="Faca con corrida", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="RACE-HEI-9",
            label="9 polegadas",
            base_price="100.00",
        )

    def _publish(self, listing_id, barrier):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            publish_listing(listing_id)
            return "ok"
        except (ListingConflict, ListingValidationError):
            return "conflict"
        finally:
            close_old_connections()

    def test_two_overlapping_publications_have_one_winner(self):
        first = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        second = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        barrier = threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._publish, first.pk, barrier),
                executor.submit(self._publish, second.pk, barrier),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), ["conflict", "ok"])
        self.assertEqual(
            Listing.objects.filter(
                state__in=(
                    Listing.State.SCHEDULED,
                    Listing.State.PUBLISHED,
                    Listing.State.PAUSED,
                )
            ).count(),
            1,
        )

    def _publish_price(self, listing_id, barrier, outcome):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                publish_listing(listing_id)
                outcome.append("publish")
            except (ListingConflict, ListingValidationError):
                outcome.append("publish-refused")
        finally:
            close_old_connections()

    def _lower_price(self, value, barrier, outcome):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                update_variant(
                    self.product.pk, self.variant.pk, {"base_price": value}
                )
                outcome.append("price")
            except ProductValidationError:
                outcome.append("price-refused")
        finally:
            close_old_connections()

    def test_publication_and_base_price_reduction_cannot_interleave(self):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[
                {"variant": self.variant.pk, "offer_price": "90.00"}
            ],
        )
        barrier = threading.Barrier(2)
        outcome = []
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(
                    self._publish_price, listing.pk, barrier, outcome
                ),
                executor.submit(
                    self._lower_price, "85.00", barrier, outcome
                ),
            ]
            [future.result(timeout=30) for future in futures]

        self.assertEqual(len(outcome), 2)
        self.assertEqual(
            len([item for item in outcome if not item.endswith("refused")]),
            1,
            outcome,
        )

        variant = type(self.variant).objects.get(pk=self.variant.pk)
        entry = ListingVariant.objects.get(listing_id=listing.pk)
        listing.refresh_from_db()
        if listing.state in (
            Listing.State.SCHEDULED,
            Listing.State.PUBLISHED,
            Listing.State.PAUSED,
        ):
            self.assertGreater(variant.base_price, entry.offer_price)
            self.assertEqual(variant.base_price, Decimal("100.00"))
        else:
            self.assertEqual(variant.base_price, Decimal("85.00"))
