from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase

from products.models import Product


class ProductMigrationTests(TestCase):
    def test_initial_migration_is_applied(self):
        executor = MigrationExecutor(connection)
        self.assertIn(
            ("products", "0001_initial"),
            executor.loader.applied_migrations,
        )

    def test_migration_does_not_create_products(self):
        self.assertEqual(Product.objects.count(), 0)
