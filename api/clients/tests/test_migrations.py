from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase, TransactionTestCase

from clients.models import Address, ClientDocumentAudit, ClientProfile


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

    def test_structured_reason_migration_is_additive_and_applied(self):
        loader = MigrationLoader(connection)
        migration = loader.disk_migrations[
            ("clients", "0002_structured_audit_reason")
        ]

        self.assertEqual(
            {operation.__class__.__name__ for operation in migration.operations},
            {"AddField", "AlterField", "AddConstraint"},
        )
        self.assertIn(
            ("clients", "0002_structured_audit_reason"),
            loader.applied_migrations,
        )
        self.assertEqual(
            ClientDocumentAudit._meta.get_field("reason_code").default,
            "",
        )

    def test_database_guards_are_applied(self):
        loader = MigrationLoader(connection)
        migration = loader.disk_migrations[
            ("clients", "0003_identity_and_audit_guards")
        ]

        self.assertEqual(
            {operation.__class__.__name__ for operation in migration.operations},
            {"RunSQL"},
        )
        self.assertIn(
            ("clients", "0003_identity_and_audit_guards"),
            loader.applied_migrations,
        )

        expected_triggers = {
            ClientProfile._meta.db_table: {"clients_profile_identity_guard"},
            ClientDocumentAudit._meta.db_table: {
                "clients_audit_insert_guard",
                "clients_audit_append_only",
            },
        }
        with connection.cursor() as cursor:
            for table, names in expected_triggers.items():
                with self.subTest(table=table):
                    cursor.execute(
                        """
                        SELECT tgname
                        FROM pg_trigger
                        WHERE tgrelid = %s::regclass
                          AND NOT tgisinternal
                        """,
                        [table],
                    )
                    found = {row[0] for row in cursor.fetchall()}
                    self.assertEqual(names - found, set())

            cursor.execute(
                """
                SELECT proname
                FROM pg_proc
                WHERE proname IN (
                    'clients_reject_untrusted_identity_change',
                    'clients_guard_audit_insert',
                    'clients_reject_audit_mutation',
                    'clients_apply_identity_correction'
                )
                """
            )
            self.assertEqual(
                {row[0] for row in cursor.fetchall()},
                {
                    "clients_reject_untrusted_identity_change",
                    "clients_guard_audit_insert",
                    "clients_reject_audit_mutation",
                    "clients_apply_identity_correction",
                },
            )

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
            ClientDocumentAudit._meta.db_table: {
                "clients_audit_reason_code_valid",
                "clients_audit_reason_shape",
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


class StructuredReasonMigrationDataTests(TransactionTestCase):
    migrate_from = [("clients", "0001_initial")]
    migrate_to = [("clients", "0003_identity_and_audit_guards")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps

        ClientProfile = old_apps.get_model("clients", "ClientProfile")
        ClientDocumentAudit = old_apps.get_model(
            "clients", "ClientDocumentAudit"
        )
        LegacyUser = old_apps.get_model("accounts", "User")

        # The accounts table is already at its latest schema while only
        # clients is rolled back, so insert the row the historical model
        # cannot fully describe.
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO accounts_user (
                    password, is_superuser, first_name, last_name, is_staff,
                    is_active, date_joined, email, google_link_prompt_seen
                )
                VALUES (%s, false, '', '', false, true, NOW(), %s, false)
                RETURNING id
                """,
                ["!", "legacy-migration@example.com"],
            )
            user_id = cursor.fetchone()[0]
        user = LegacyUser.objects.get(pk=user_id)
        profile = ClientProfile.objects.create(
            user=user,
            person_type="PF",
            document="52998224725",
            full_name="Ana Silva",
            phone="11912345678",
        )
        audit = ClientDocumentAudit.objects.create(
            actor=user,
            profile=profile,
            previous_person_type="PF",
            new_person_type="PF",
            previous_document_fingerprint="a" * 64,
            new_document_fingerprint="b" * 64,
            reason="Legacy free text with CPF 529:982:247:25",
        )
        self.audit_id = audit.pk

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_free_text_reason_is_preserved_and_not_rewritten(self):
        audit = ClientDocumentAudit.objects.get(pk=self.audit_id)

        self.assertEqual(
            audit.reason,
            "Legacy free text with CPF 529:982:247:25",
        )
        self.assertEqual(audit.reason_code, "")
        self.assertEqual(audit.previous_document_fingerprint, "a" * 64)
        self.assertEqual(audit.new_document_fingerprint, "b" * 64)
        self.assertEqual(audit.previous_person_type, "PF")
        self.assertEqual(audit.new_person_type, "PF")
