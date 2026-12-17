from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase

from listings.models import Listing, ListingOption, ListingVariant

INITIAL = ("listings", "0001_initial")
OPERATIONS = ("listings", "0002_listingoperation_listing_operation_id_and_more")
EXPOSURE = ("listings", "0003_listing_exposed_at_and_more")
INTENT_SIGNATURE = (
    "listings",
    "0004_listingoperation_intent_signature_and_more",
)
KIT_FIELDS = ("listings", "0005_listing_kit_fields")
KIT_INTEGRITY = ("listings", "0006_listing_kit_integrity")
KIT_LOCKING = ("listings", "0007_listing_kit_child_locking")
KIT_PUBLICATION = ("listings", "0008_kit_publication")


class ListingMigrationTests(TestCase):
    def test_initial_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(INITIAL, executor.loader.applied_migrations)

    def test_operations_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(OPERATIONS, executor.loader.applied_migrations)

    def test_exposure_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(EXPOSURE, executor.loader.applied_migrations)

    def test_intent_signature_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(
            INTENT_SIGNATURE, executor.loader.applied_migrations
        )

    def test_kit_fields_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(KIT_FIELDS, executor.loader.applied_migrations)

    def test_kit_integrity_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(KIT_INTEGRITY, executor.loader.applied_migrations)

    def test_kit_locking_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(KIT_LOCKING, executor.loader.applied_migrations)

    def test_kit_publication_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(
            KIT_PUBLICATION, executor.loader.applied_migrations
        )

    def test_migration_does_not_create_listings(self):
        self.assertEqual(Listing.objects.count(), 0)
        self.assertEqual(ListingVariant.objects.count(), 0)
        self.assertEqual(ListingOption.objects.count(), 0)
