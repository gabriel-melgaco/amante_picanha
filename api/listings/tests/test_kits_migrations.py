import uuid

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from listings.models import Listing, ListingOperation

MIGRATION_0004 = (
    "listings",
    "0004_listingoperation_intent_signature_and_more",
)
MIGRATION_0005 = ("listings", "0005_listing_kit_fields")
MIGRATION_0006 = ("listings", "0006_listing_kit_integrity")


class KitFieldsMigrationTests(TransactionTestCase):
    def test_existing_listings_become_single_and_keep_product_slug_and_receipts(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([MIGRATION_0004])
            old_apps = executor.loader.project_state([MIGRATION_0004]).apps
            OldCategory = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldListing = old_apps.get_model("listings", "Listing")
            OldOperation = old_apps.get_model(
                "listings", "ListingOperation"
            )

            category = OldCategory.objects.create(
                name="Facas", slug="facas-kit-migracao"
            )
            product = OldProduct.objects.create(
                name="Faca Histórica", category=category
            )
            operation_id = uuid.uuid4()
            create_operation = uuid.uuid4()
            listing = OldListing.objects.create(
                product=product,
                slug="faca-historica",
                state="published",
                starts_at="2026-12-15T12:00:00+00:00",
                ends_at=None,
                version=3,
                operation_id=operation_id,
            )
            receipt = OldOperation.objects.create(
                listing=listing,
                action="publish",
                operation_id=create_operation,
                intent_signature="a" * 64,
                resulting_version=3,
            )

            forward = MigrationExecutor(connection)
            forward.migrate([MIGRATION_0005])

            migrated = Listing.objects.get(pk=listing.pk)
            self.assertEqual(migrated.kind, Listing.Kind.SINGLE)
            self.assertEqual(migrated.product_id, product.pk)
            self.assertEqual(migrated.slug, "faca-historica")
            self.assertEqual(migrated.version, 3)
            self.assertEqual(migrated.operation_id, operation_id)
            self.assertEqual(migrated.state, Listing.State.PUBLISHED)
            self.assertIsNone(migrated.kit_title)
            self.assertIsNone(migrated.kit_description)
            self.assertIsNone(migrated.kit_category_id)
            self.assertIsNone(migrated.kit_price)

            copied = ListingOperation.objects.get(
                operation_id=create_operation
            )
            self.assertEqual(copied.pk, receipt.pk)
            self.assertEqual(copied.listing_id, listing.pk)
            self.assertEqual(copied.action, "publish")
            self.assertEqual(copied.resulting_version, 3)

            latest = MigrationExecutor(connection)
            latest.migrate([MIGRATION_0006])
            self.assertEqual(
                Listing.objects.get(pk=listing.pk).state,
                Listing.State.PUBLISHED,
            )
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate([MIGRATION_0006])
