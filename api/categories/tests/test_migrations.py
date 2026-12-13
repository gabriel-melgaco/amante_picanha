import importlib

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from allauth.account.models import EmailAddress
from clients.models import ClientProfile
from clients.services import confirm_client_profile

from categories.models import Category

SEED = (
    ("facas", "Facas", 0),
    ("tabuas", "Tábuas", 1),
    ("diversos", "Diversos", 2),
)
User = get_user_model()


class CategoryMigrationStructureTests(TestCase):
    def test_seed_migration_is_a_data_only_replay_safe_step(self):
        executor = MigrationExecutor(connection)
        migration = executor.loader.disk_migrations[
            ("categories", "0002_seed_legacy_categories")
        ]

        self.assertEqual(
            [operation.__class__.__name__ for operation in migration.operations],
            ["RunPython"],
        )
        self.assertIn(
            ("categories", "0002_seed_legacy_categories"),
            executor.loader.applied_migrations,
        )


class CategoryMigrationRehearsalTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "migration@example.com", "StrongPass-123"
        )
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            primary=True,
            verified=True,
        )
        self.profile = confirm_client_profile(
            self.user,
            person_type="PF",
            document="529.982.247-25",
            full_name="Ana Migração",
            phone="(11) 91234-5678",
        )
        self.client.force_login(self.user)
        self.session_key = self.client.session.session_key
        self.executor = MigrationExecutor(connection)

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_replay_preserves_existing_slug_and_unrelated_data(self):
        self.executor.migrate([("categories", "0001_initial")])
        old_apps = self.executor.loader.project_state(
            [("categories", "0001_initial")]
        ).apps
        OldCategory = old_apps.get_model("categories", "Category")
        OldCategory.objects.all().delete()
        OldCategory.objects.create(
            name="Facas Artesanais",
            slug="facas",
            sort_order=9,
            is_active=False,
        )

        self.executor = MigrationExecutor(connection)
        self.executor.migrate([("categories", "0002_seed_legacy_categories")])

        facas = Category.objects.get(slug="facas")
        self.assertEqual(facas.name, "Facas Artesanais")
        self.assertEqual(facas.sort_order, 9)
        self.assertFalse(facas.is_active)
        self.assertEqual(Category.objects.count(), 3)
        self.assertSetEqual(
            set(Category.objects.values_list("slug", flat=True)),
            {"facas", "tabuas", "diversos"},
        )

        seed_module = importlib.import_module(
            "categories.migrations.0002_seed_legacy_categories"
        )
        latest_apps = self.executor.loader.project_state(
            [("categories", "0002_seed_legacy_categories")]
        ).apps
        seed_module.seed_legacy_categories(latest_apps, None)
        seed_module.seed_legacy_categories(latest_apps, None)

        self.assertEqual(Category.objects.count(), 3)
        facas.refresh_from_db()
        self.assertEqual(facas.name, "Facas Artesanais")
        self.assertEqual(facas.sort_order, 9)
        self.assertFalse(facas.is_active)

        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(
            ClientProfile.objects.filter(pk=self.profile.pk).exists()
        )
        self.assertTrue(
            Session.objects.filter(session_key=self.session_key).exists()
        )

    def test_fresh_category_migration_creates_the_three_legacy_roots(self):
        self.executor.migrate([("categories", None)])
        self.executor = MigrationExecutor(connection)
        self.executor.migrate([("categories", "0002_seed_legacy_categories")])

        rows = list(
            Category.objects.order_by("sort_order", "pk").values_list(
                "slug", "name", "sort_order", "is_active", "parent_id"
            )
        )
        self.assertEqual(
            rows,
            [
                ("facas", "Facas", 0, True, None),
                ("tabuas", "Tábuas", 1, True, None),
                ("diversos", "Diversos", 2, True, None),
            ],
        )
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(
            ClientProfile.objects.filter(pk=self.profile.pk).exists()
        )
        self.assertTrue(
            Session.objects.filter(session_key=self.session_key).exists()
        )
