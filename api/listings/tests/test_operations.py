import uuid

from django.test import TestCase

from categories.services import create_category
from listings.models import Listing, ListingOperation
from listings.services import (
    ListingConflict,
    ListingValidationError,
    create_listing,
    pause_listing,
    publish_listing,
    update_listing,
)
from products.services import create_product, create_variant


class ListingOperationTests(TestCase):
    def setUp(self):
        self.category = create_category(name="Facas", slug="facas-operacoes")
        self.product = create_product(
            name="Faca Heineken", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk, sku="HEI-9", label="9", base_price="329.90"
        )

    def draft(self, operation_id=None, **kwargs):
        return create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
            operation_id=operation_id,
            **kwargs,
        )

    def test_create_is_idempotent_by_operation_id(self):
        operation = str(uuid.uuid4())
        first = self.draft(operation_id=operation)
        second = self.draft(operation_id=operation)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Listing.objects.count(), 1)

    def test_create_replay_with_different_payload_conflicts(self):
        operation = str(uuid.uuid4())
        first = self.draft(operation_id=operation, featured=False)
        with self.assertRaises(ListingConflict) as caught:
            self.draft(operation_id=operation, featured=True)
        self.assertEqual(caught.exception.code, "operation_conflict")
        self.assertEqual(Listing.objects.count(), 1)
        self.assertFalse(first.featured)
        first.refresh_from_db()
        self.assertFalse(first.featured)

    def test_same_key_cannot_collide_between_create_and_transition(self):
        listing = self.draft()
        operation = str(uuid.uuid4())
        publish_listing(listing.pk, operation_id=operation)
        with self.assertRaises(ListingConflict) as caught:
            create_listing(
                product_id=self.product.pk,
                variants=[{"variant": self.variant.pk}],
                operation_id=operation,
            )
        self.assertEqual(caught.exception.code, "operation_conflict")
        self.assertEqual(ListingOperation.objects.filter(operation_id=operation).count(), 1)

        listing_b = self.draft()
        create_operation = str(uuid.uuid4())
        self.draft(operation_id=create_operation)
        with self.assertRaises(ListingConflict) as caught:
            publish_listing(listing_b.pk, operation_id=create_operation)
        self.assertEqual(caught.exception.code, "operation_conflict")
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=create_operation).count(), 1
        )

    def test_legacy_unsigned_receipt_is_not_considered_equivalent(self):
        listing = self.draft()
        operation = str(uuid.uuid4())
        ListingOperation.objects.create(
            listing=listing,
            action="publish",
            operation_id=operation,
            intent_signature=None,
        )
        with self.assertRaises(ListingConflict) as caught:
            publish_listing(listing.pk, operation_id=operation)
        self.assertEqual(caught.exception.code, "operation_conflict")

        create_listing_row = self.draft()
        create_operation = str(uuid.uuid4())
        ListingOperation.objects.create(
            listing=create_listing_row,
            action="create",
            operation_id=create_operation,
            intent_signature=None,
        )
        with self.assertRaises(ListingConflict) as caught:
            create_listing(
                product_id=self.product.pk,
                variants=[{"variant": self.variant.pk}],
                operation_id=create_operation,
            )
        self.assertEqual(caught.exception.code, "operation_conflict")

    def test_same_operation_with_another_product_conflicts(self):
        operation = str(uuid.uuid4())
        self.draft(operation_id=operation)
        other = create_product(name="Tábua", category=self.category.pk)
        with self.assertRaises(ListingConflict) as caught:
            create_listing(
                product_id=other.pk,
                variants=[],
                operation_id=operation,
            )
        self.assertEqual(caught.exception.code, "operation_conflict")

    def test_invalid_operation_id_is_refused(self):
        with self.assertRaises(ListingValidationError):
            self.draft(operation_id="nao-e-uuid")

    def test_update_version_is_a_precondition(self):
        listing = self.draft()
        self.assertEqual(listing.version, 0)

        updated = update_listing(
            listing.pk, {"featured": True}, expected_version=0
        )
        self.assertEqual(updated.version, 1)

        with self.assertRaises(ListingConflict) as caught:
            update_listing(
                listing.pk, {"featured": False}, expected_version=0
            )
        self.assertEqual(caught.exception.code, "listing_version_conflict")
        listing.refresh_from_db()
        self.assertTrue(listing.featured)
        self.assertEqual(listing.version, 1)

    def test_update_requires_a_valid_version(self):
        listing = self.draft()
        for value in (None, "0", True, -1):
            with self.assertRaises(ListingValidationError) as caught:
                update_listing(
                    listing.pk, {"sort_order": 2}, expected_version=value
                )
            self.assertIn("expected_version", caught.exception.fields)
        updated = update_listing(
            listing.pk, {"sort_order": 2}, expected_version=0
        )
        self.assertEqual(updated.sort_order, 2)

    def test_update_operation_replays_without_reapplying(self):
        listing = self.draft()
        operation = str(uuid.uuid4())
        first = update_listing(
            listing.pk,
            {"featured": True, "sort_order": 3},
            expected_version=0,
            operation_id=operation,
        )
        self.assertEqual(first.version, 1)
        receipt = ListingOperation.objects.get(operation_id=operation)
        self.assertEqual(receipt.action, "update")
        self.assertEqual(receipt.resulting_version, 1)

        # Replaying the same intent (same payload and base version) is a
        # receipt hit, never a second application.
        second = update_listing(
            listing.pk,
            {"featured": True, "sort_order": 3},
            expected_version=0,
            operation_id=operation,
        )
        self.assertEqual(second.pk, first.pk)
        listing.refresh_from_db()
        self.assertTrue(listing.featured)
        self.assertEqual(listing.sort_order, 3)
        self.assertEqual(listing.version, 1)

        # A divergent payload or base version with the same key is refused.
        for changes, version in (
            ({"featured": False, "sort_order": 9}, 0),
            ({"featured": True, "sort_order": 3}, 1),
        ):
            with self.assertRaises(ListingConflict) as caught:
                update_listing(
                    listing.pk,
                    changes,
                    expected_version=version,
                    operation_id=operation,
                )
            self.assertEqual(caught.exception.code, "operation_conflict")
        listing.refresh_from_db()
        self.assertTrue(listing.featured)
        self.assertEqual(listing.sort_order, 3)
        self.assertEqual(listing.version, 1)

    def test_transition_operation_replays_without_duplicate_history(self):
        listing = self.draft()
        operation = str(uuid.uuid4())
        first = publish_listing(listing.pk, operation_id=operation)
        second = publish_listing(listing.pk, operation_id=operation)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.state, Listing.State.PUBLISHED)
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(), 1
        )

    def test_same_operation_with_another_action_conflicts(self):
        listing = self.draft()
        operation = str(uuid.uuid4())
        publish_listing(listing.pk, operation_id=operation)
        with self.assertRaises(ListingConflict) as caught:
            pause_listing(listing.pk, operation_id=operation)
        self.assertEqual(caught.exception.code, "operation_conflict")
