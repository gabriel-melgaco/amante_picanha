import uuid

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from products.models import ImageAsset, Product, Variant

INITIAL = ("products", "0001_initial")
BASE_PRICE = ("products", "0002_variant_base_price")
PRODUCT_KIT = ("products", "0003_imageasset_kit")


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
            forward.migrate([BASE_PRICE])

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
            restore.migrate([PRODUCT_KIT])
