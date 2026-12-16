import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from django.db import close_old_connections
from django.test import TransactionTestCase

from categories.services import create_category
from listings.models import Listing, ListingOperation, ListingVariant
from listings.services import (
    ListingConflict,
    ListingValidationError,
    create_listing,
    publish_listing,
    update_listing,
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

    def test_same_create_operation_yields_one_listing(self):
        operation = str(uuid.uuid4())
        barrier = threading.Barrier(2)

        def create():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                listing = create_listing(
                    product_id=self.product.pk,
                    variants=[],
                    operation_id=operation,
                )
                return listing.pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(create), executor.submit(create)]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(len(set(results)), 1)
        self.assertEqual(Listing.objects.count(), 1)

    def test_same_create_operation_on_different_products_has_one_winner(self):
        from products.services import create_product as make_product

        other = make_product(name="Tábua concorrente", category=self.category.pk)
        operation = str(uuid.uuid4())
        barrier = threading.Barrier(2)

        def create(product_id):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    listing = create_listing(
                        product_id=product_id,
                        variants=[],
                        operation_id=operation,
                    )
                    return ("ok", listing.pk)
                except ListingConflict:
                    return ("conflict", None)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(create, self.product.pk),
                executor.submit(create, other.pk),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(result[0] for result in results), ["conflict", "ok"])
        winner = next(result[1] for result in results if result[0] == "ok")
        self.assertEqual(Listing.objects.count(), 1)
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(), 1
        )
        receipt = ListingOperation.objects.get(operation_id=operation)
        self.assertEqual(receipt.listing_id, winner)
        self.assertEqual(receipt.action, "create")
        self.assertIsNotNone(receipt.intent_signature)

    def test_same_update_operation_with_divergent_payload_has_one_winner(self):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        operation = str(uuid.uuid4())
        barrier = threading.Barrier(2)

        def edit(featured):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    update_listing(
                        listing.pk,
                        {"featured": featured},
                        expected_version=0,
                        operation_id=operation,
                    )
                    return "ok"
                except ListingConflict:
                    return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(edit, True),
                executor.submit(edit, False),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), ["conflict", "ok"])
        listing.refresh_from_db()
        self.assertEqual(listing.version, 1)
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(), 1
        )
        receipt = ListingOperation.objects.get(operation_id=operation)
        self.assertEqual(receipt.action, "update")
        self.assertEqual(receipt.resulting_version, 1)

    def test_stale_editor_cannot_overwrite(self):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        barrier = threading.Barrier(2)

        def edit(sort_order):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                update_listing(
                    listing.pk,
                    {"sort_order": sort_order},
                    expected_version=0,
                )
                return "ok"
            except ListingConflict:
                return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(edit, 1), executor.submit(edit, 2)]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), ["conflict", "ok"])
        listing.refresh_from_db()
        self.assertEqual(listing.version, 1)
        self.assertIn(listing.sort_order, (1, 2))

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
