import uuid
from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from products.models import ImageAsset, Product, Variant

INITIAL = ("products", "0001_initial")
BASE_PRICE = ("products", "0002_variant_base_price")
PRODUCT_KIT = ("products", "0003_imageasset_kit")
IMAGE_POSITION_MIGRATION = ("products", "0004_imageasset_position")
SHIPPING_PROFILE_MIGRATION = (
    "products",
    "0005_variant_shipping_height_cm_and_more",
)


class ProductMigrationTests(TestCase):
    def test_initial_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(
            INITIAL,
            executor.loader.applied_migrations,
        )

    def test_variant_base_price_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(
            BASE_PRICE,
            executor.loader.applied_migrations,
        )

    def test_product_kit_image_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(
            PRODUCT_KIT,
            executor.loader.applied_migrations,
        )

    def test_migration_does_not_create_products(self):
        self.assertEqual(Product.objects.count(), 0)


class VariantBasePriceMigrationTests(TransactionTestCase):
    def test_existing_variants_keep_data_and_get_a_null_base_price(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([INITIAL])
            old_apps = executor.loader.project_state([INITIAL]).apps
            Category = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldVariant = old_apps.get_model("products", "Variant")
            OldImageAsset = old_apps.get_model("products", "ImageAsset")

            category = Category.objects.create(
                name="Facas", slug="facas-migracao-preco"
            )
            product = OldProduct.objects.create(
                name="Faca Heineken", category=category
            )
            product_image = OldImageAsset.objects.create(
                operation_id=uuid.uuid4(),
                product=product,
                storage_key="products/migration-product.png",
                content_type="image/png",
                byte_size=10,
                width=1,
                height=1,
                sha256="1" * 64,
            )
            variant_image = OldImageAsset.objects.create(
                operation_id=uuid.uuid4(),
                storage_key="products/migration-variant.png",
                content_type="image/png",
                byte_size=20,
                width=2,
                height=2,
                sha256="2" * 64,
            )
            product.image_id = product_image.pk
            product.save(update_fields=["image"])
            first = OldVariant.objects.create(
                product=product,
                sku="HEI-9",
                label="9 polegadas",
                attributes={"aco": "carbono"},
                stock_quantity=7,
                image_id=variant_image.pk,
            )
            second = OldVariant.objects.create(
                product=product,
                sku="HEI-10",
                label="10 polegadas",
                attributes={},
                stock_quantity=0,
            )
            original = (
                product.pk,
                product_image.pk,
                first.pk,
                first.sku,
                first.label,
                first.stock_quantity,
                first.image_id,
                second.pk,
                second.sku,
                second.label,
                second.stock_quantity,
            )

            forward = MigrationExecutor(connection)
            forward.migrate([SHIPPING_PROFILE_MIGRATION])

            self.assertEqual(Product.objects.count(), 1)
            migrated_product = Product.objects.get(pk=product.pk)
            self.assertEqual(migrated_product.image_id, product_image.pk)

            migrated_first = Variant.objects.get(pk=first.pk)
            migrated_second = Variant.objects.get(pk=second.pk)
            self.assertEqual(
                (
                    migrated_product.pk,
                    migrated_product.image_id,
                    migrated_first.pk,
                    migrated_first.sku,
                    migrated_first.label,
                    migrated_first.stock_quantity,
                    migrated_first.image_id,
                    migrated_second.pk,
                    migrated_second.sku,
                    migrated_second.label,
                    migrated_second.stock_quantity,
                ),
                original,
            )
            self.assertIsNone(migrated_first.base_price)
            self.assertIsNone(migrated_second.base_price)
            self.assertEqual(
                set(ImageAsset.objects.values_list("pk", flat=True)),
                {product_image.pk, variant_image.pk},
            )
            self.assertEqual(
                migrated_first.attributes,
                {"aco": "carbono"},
            )
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate(restore.loader.graph.leaf_nodes())


class VariantShippingProfileMigrationTests(TransactionTestCase):
    def test_existing_variants_keep_data_and_get_null_shipping_profile(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([IMAGE_POSITION_MIGRATION])
            old_apps = executor.loader.project_state(
                [IMAGE_POSITION_MIGRATION]
            ).apps
            Category = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldVariant = old_apps.get_model("products", "Variant")

            category = Category.objects.create(
                name="Facas", slug="facas-migracao-frete"
            )
            product = OldProduct.objects.create(
                name="Faca Frete", category=category
            )
            variant = OldVariant.objects.create(
                product=product,
                sku="FRETE-1",
                label="9 polegadas",
                attributes={"aco": "carbono"},
                base_price="189.90",
                stock_quantity=7,
            )

            forward = MigrationExecutor(connection)
            forward.migrate([SHIPPING_PROFILE_MIGRATION])

            migrated = Variant.objects.get(pk=variant.pk)
            self.assertEqual(migrated.base_price, Decimal("189.90"))
            self.assertEqual(migrated.stock_quantity, 7)
            self.assertEqual(migrated.attributes, {"aco": "carbono"})
            self.assertEqual(migrated.image_id, variant.image_id)
            self.assertIsNone(migrated.shipping_weight_kg)
            self.assertIsNone(migrated.shipping_length_cm)
            self.assertIsNone(migrated.shipping_width_cm)
            self.assertIsNone(migrated.shipping_height_cm)
            self.assertIsNone(migrated.shipping_profile_updated_at)
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate(restore.loader.graph.leaf_nodes())


class GalleryPositionMigrationTests(TransactionTestCase):
    def test_current_covers_get_position_zero_and_old_assets_stay_out(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([PRODUCT_KIT])
            old_apps = executor.loader.project_state([PRODUCT_KIT]).apps
            Category = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldListing = old_apps.get_model("listings", "Listing")
            OldImageAsset = old_apps.get_model("products", "ImageAsset")

            category = Category.objects.create(
                name="Facas", slug="facas-migracao-galeria"
            )
            product = OldProduct.objects.create(
                name="Faca Galeria", category=category
            )
            current = OldImageAsset.objects.create(
                operation_id=uuid.uuid4(),
                product=product,
                storage_key="products/current.png",
                content_type="image/png",
                byte_size=10,
                width=1,
                height=1,
                sha256="c" * 64,
            )
            replaced = OldImageAsset.objects.create(
                operation_id=uuid.uuid4(),
                product=product,
                storage_key="products/replaced.png",
                content_type="image/png",
                byte_size=10,
                width=1,
                height=1,
                sha256="r" * 64,
            )
            product.image_id = current.pk
            product.save(update_fields=["image"])
            kit = OldListing.objects.create(
                product=None,
                kind="kit",
                kit_title="Kit Galeria",
                kit_description="",
                kit_category=category,
                kit_price="199.90",
                slug="kit-migracao-galeria",
            )
            kit_image = OldImageAsset.objects.create(
                operation_id=uuid.uuid4(),
                kit=kit,
                storage_key="kits/current.png",
                content_type="image/png",
                byte_size=10,
                width=1,
                height=1,
                sha256="k" * 64,
            )
            kit.image_id = kit_image.pk
            kit.save(update_fields=["image"])

            forward = MigrationExecutor(connection)
            forward.migrate([IMAGE_POSITION_MIGRATION])
            self.assertEqual(ImageAsset.objects.get(pk=current.pk).position, 0)
            self.assertEqual(ImageAsset.objects.get(pk=kit_image.pk).position, 0)
            self.assertIsNone(ImageAsset.objects.get(pk=replaced.pk).position)
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate(
                restore.loader.graph.leaf_nodes()
            )
