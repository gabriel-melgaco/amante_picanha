import uuid
from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from listings.models import (
    Listing,
    ListingKitItem,
    ListingOperation,
    ListingVariant,
)

MIGRATION_0004 = (
    "listings",
    "0004_listingoperation_intent_signature_and_more",
)
MIGRATION_0005 = ("listings", "0005_listing_kit_fields")
MIGRATION_0006 = ("listings", "0006_listing_kit_integrity")
MIGRATION_0007 = ("listings", "0007_listing_kit_child_locking")
MIGRATION_0008 = ("listings", "0008_kit_publication")
LISTING_SHIPPING_MIGRATION = (
    "listings",
    "0009_listing_shipping_height_cm_and_more",
)
PRODUCT_KIT_MIGRATION = ("products", "0003_imageasset_kit")
IMAGE_POSITION_MIGRATION = ("products", "0004_imageasset_position")
PRODUCT_SHIPPING_MIGRATION = (
    "products",
    "0005_variant_shipping_height_cm_and_more",
)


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
            forward.migrate([LISTING_SHIPPING_MIGRATION, PRODUCT_SHIPPING_MIGRATION])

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
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate([LISTING_SHIPPING_MIGRATION, PRODUCT_SHIPPING_MIGRATION])


class KitShippingProfileMigrationTests(TransactionTestCase):
    def test_existing_listings_keep_state_and_get_null_shipping_profile(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([
                MIGRATION_0008,
                IMAGE_POSITION_MIGRATION,
                PRODUCT_KIT_MIGRATION,
            ])
            old_apps = executor.loader.project_state([
                MIGRATION_0008,
                IMAGE_POSITION_MIGRATION,
                PRODUCT_KIT_MIGRATION,
            ]).apps
            OldCategory = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldVariant = old_apps.get_model("products", "Variant")
            OldListing = old_apps.get_model("listings", "Listing")
            OldKitItem = old_apps.get_model("listings", "ListingKitItem")

            category = OldCategory.objects.create(
                name="Facas", slug="facas-migracao-frete-kit"
            )
            product = OldProduct.objects.create(
                name="Faca Kit Frete", category=category
            )
            variant = OldVariant.objects.create(
                product=product,
                sku="KIT-FRETE-1",
                label="9 polegadas",
                base_price=Decimal("100.00"),
            )
            single = OldListing.objects.create(
                product=product,
                slug="single-frete-migracao",
                state="published",
                starts_at="2026-12-15T12:00:00+00:00",
            )
            kit = OldListing.objects.create(
                kind="kit",
                product=None,
                slug="kit-frete-migracao",
                kit_title="Kit Frete",
                kit_description="Base",
                kit_category=category,
                kit_price=Decimal("199.90"),
                state="draft",
            )
            item = OldKitItem.objects.create(
                listing=kit, variant=variant, quantity=2
            )

            forward = MigrationExecutor(connection)
            forward.migrate([
                LISTING_SHIPPING_MIGRATION,
                PRODUCT_SHIPPING_MIGRATION,
            ])

            migrated_single = Listing.objects.get(pk=single.pk)
            migrated_kit = Listing.objects.get(pk=kit.pk)
            self.assertEqual(
                migrated_single.state,
                Listing.State.PUBLISHED,
            )
            self.assertEqual(migrated_kit.state, Listing.State.DRAFT)
            self.assertIsNone(migrated_single.shipping_weight_kg)
            self.assertIsNone(migrated_single.shipping_length_cm)
            self.assertIsNone(migrated_single.shipping_width_cm)
            self.assertIsNone(migrated_single.shipping_height_cm)
            self.assertIsNone(migrated_kit.shipping_weight_kg)
            self.assertIsNone(migrated_kit.shipping_length_cm)
            self.assertIsNone(migrated_kit.shipping_width_cm)
            self.assertIsNone(migrated_kit.shipping_height_cm)
            self.assertEqual(
                ListingKitItem.objects.get(pk=item.pk).quantity,
                2,
            )
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate([
                LISTING_SHIPPING_MIGRATION,
                PRODUCT_SHIPPING_MIGRATION,
            ])


class KitChildLockingMigrationTests(TransactionTestCase):
    def test_clean_existing_children_migrate_and_remain_unchanged(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([MIGRATION_0005])
            old_apps = executor.loader.project_state([MIGRATION_0005]).apps
            OldCategory = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldVariant = old_apps.get_model("products", "Variant")
            OldListing = old_apps.get_model("listings", "Listing")
            OldListingVariant = old_apps.get_model(
                "listings", "ListingVariant"
            )
            OldListingKitItem = old_apps.get_model(
                "listings", "ListingKitItem"
            )
            category = OldCategory.objects.create(
                name="Facas Limpas", slug="facas-mig-limpo"
            )
            product = OldProduct.objects.create(
                name="Faca Limpa", category=category
            )
            variant = OldVariant.objects.create(
                product=product,
                sku="MIG-LIMPO-1",
                label="9 polegadas",
                base_price=Decimal("100.00"),
            )
            single = OldListing.objects.create(
                product=product, slug="single-mig-limpo"
            )
            kit = OldListing.objects.create(
                kind="kit",
                product=None,
                slug="kit-mig-limpo",
                kit_title="Kit Limpo",
                kit_description="Base",
                kit_category=category,
                kit_price=Decimal("199.90"),
            )
            variant_entry = OldListingVariant.objects.create(
                listing=single, variant=variant
            )
            kit_item = OldListingKitItem.objects.create(
                listing=kit, variant=variant, quantity=1
            )

            forward = MigrationExecutor(connection)
            forward.migrate([MIGRATION_0007])

            self.assertIn(
                MIGRATION_0007,
                MigrationExecutor(connection).loader.applied_migrations,
            )
            self.assertTrue(
                ListingVariant.objects.filter(pk=variant_entry.pk).exists()
            )
            self.assertTrue(
                ListingKitItem.objects.filter(pk=kit_item.pk).exists()
            )
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT kind FROM listings_listing WHERE id = %s",
                    [single.pk],
                )
                self.assertEqual(cursor.fetchone()[0], "single")
                cursor.execute(
                    "SELECT kind FROM listings_listing WHERE id = %s",
                    [kit.pk],
                )
                self.assertEqual(cursor.fetchone()[0], "kit")
        finally:
            with connection.cursor() as cursor:
                for table in (
                    "listings_listingvariant",
                    "listings_listingkititem",
                ):
                    cursor.execute(
                        f"DELETE FROM {table} WHERE listing_id IN ("
                        "SELECT id FROM listings_listing "
                        "WHERE slug IN "
                        "('single-mig-limpo', 'kit-mig-limpo'))"
                    )
                cursor.execute(
                    "DELETE FROM listings_listing WHERE slug IN "
                    "('single-mig-limpo', 'kit-mig-limpo')"
                )
            restore = MigrationExecutor(connection)
            restore.migrate([LISTING_SHIPPING_MIGRATION, PRODUCT_SHIPPING_MIGRATION])

    def test_incompatible_existing_children_abort_without_changing_data(self):
        executor = MigrationExecutor(connection)
        slugs = ("bad-kit-mig", "bad-single-mig")
        try:
            executor.migrate([MIGRATION_0005])
            old_apps = executor.loader.project_state([MIGRATION_0005]).apps
            OldCategory = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldVariant = old_apps.get_model("products", "Variant")
            OldListing = old_apps.get_model("listings", "Listing")
            OldListingVariant = old_apps.get_model(
                "listings", "ListingVariant"
            )
            OldListingKitItem = old_apps.get_model(
                "listings", "ListingKitItem"
            )
            category = OldCategory.objects.create(
                name="Facas Incompatíveis", slug="facas-mig-incompat"
            )
            product = OldProduct.objects.create(
                name="Produto Incompatível", category=category
            )
            variant = OldVariant.objects.create(
                product=product,
                sku="MIG-BAD-1",
                label="9 polegadas",
                base_price=Decimal("100.00"),
            )
            bad_kit = OldListing.objects.create(
                kind="kit",
                product=None,
                slug=slugs[0],
                kit_title="Kit Ruim",
                kit_description="Base",
                kit_category=category,
                kit_price=Decimal("199.90"),
            )
            bad_single = OldListing.objects.create(
                product=product, slug=slugs[1]
            )
            OldListingVariant.objects.create(
                listing=bad_kit, variant=variant
            )
            OldListingKitItem.objects.create(
                listing=bad_single, variant=variant, quantity=1
            )

            with self.assertRaises(RuntimeError) as caught:
                MigrationExecutor(connection).migrate([MIGRATION_0007])
            message = str(caught.exception)
            self.assertIn("incompatible child rows", message)
            self.assertIn("non-single listings=1", message)
            self.assertIn("non-kit listings=1", message)
            self.assertNotIn(slugs[0], message)
            self.assertNotIn(slugs[1], message)
            self.assertNotIn(
                MIGRATION_0007,
                MigrationExecutor(connection).loader.applied_migrations,
            )
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT kind FROM listings_listing WHERE slug = %s",
                    [slugs[0]],
                )
                self.assertEqual(cursor.fetchone()[0], "kit")
                cursor.execute(
                    "SELECT count(*) FROM listings_listingvariant lv "
                    "JOIN listings_listing l ON l.id = lv.listing_id "
                    "WHERE l.kind <> 'single'"
                )
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute(
                    "SELECT count(*) FROM listings_listingkititem ki "
                    "JOIN listings_listing l ON l.id = ki.listing_id "
                    "WHERE l.kind <> 'kit'"
                )
                self.assertEqual(cursor.fetchone()[0], 1)
        finally:
            with connection.cursor() as cursor:
                for table in (
                    "listings_listingvariant",
                    "listings_listingkititem",
                ):
                    cursor.execute(
                        f"DELETE FROM {table} WHERE listing_id IN ("
                        "SELECT id FROM listings_listing "
                        "WHERE slug = ANY(%s::text[]))",
                        [list(slugs)],
                    )
                cursor.execute(
                    "DELETE FROM listings_listing "
                    "WHERE slug = ANY(%s::text[])",
                    [list(slugs)],
                )
            restore = MigrationExecutor(connection)
            restore.migrate([LISTING_SHIPPING_MIGRATION, PRODUCT_SHIPPING_MIGRATION])
