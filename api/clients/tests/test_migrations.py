from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase

from clients.models import Address, ClientProfile


class ClientsMigrationTests(TestCase):
    def test_initial_migration_is_additive_and_applied(self):
        loader = MigrationLoader(connection)
        migration = loader.disk_migrations[("clients", "0001_initial")]

        self.assertTrue(migration.initial)
        self.assertEqual(
            {operation.__class__.__name__ for operation in migration.operations},
            {"CreateModel", "AddConstraint"},
        )
        self.assertIn(("clients", "0001_initial"), loader.applied_migrations)
        self.assertIn(("accounts", "0001_initial"), loader.applied_migrations)

    def test_named_constraints_exist_in_postgresql(self):
        expected = {
            ClientProfile._meta.db_table: {
                "clients_profile_person_type_valid",
                "clients_profile_document_shape",
                "clients_profile_type_fields",
                "clients_profile_phone_shape",
                "clients_profile_document_unique",
            },
            Address._meta.db_table: {
                "clients_address_postal_code_shape",
                "clients_address_state_valid",
                "clients_address_required_text",
                "clients_address_number_exclusive",
            },
        }

        with connection.cursor() as cursor:
            for table, names in expected.items():
                with self.subTest(table=table):
                    cursor.execute(
                        """
                        SELECT conname
                        FROM pg_constraint
                        WHERE conrelid = %s::regclass
                        """,
                        [table],
                    )
                    found = {row[0] for row in cursor.fetchall()}
                    self.assertEqual(names - found, set())
