from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, TestCase

User = get_user_model()


class MigrationStructureTests(TestCase):
    def test_user_model_is_the_swappable_auth_user_model(self):
        self.assertEqual(User._meta.label_lower, "accounts.user")
        self.assertEqual(User._meta.swapped, None)

    def test_admin_log_fk_points_to_accounts_user_table(self):
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, "django_admin_log"
            )

        user_fk = [
            details
            for details in constraints.values()
            if details.get("columns") == ["user_id"]
            and details.get("foreign_key")
        ]
        self.assertEqual(len(user_fk), 1)
        self.assertEqual(user_fk[0]["foreign_key"][0], User._meta.db_table)

    def test_user_through_tables_use_accounts_prefix(self):
        through_tables = {
            User.groups.through._meta.db_table,
            User.user_permissions.through._meta.db_table,
        }

        self.assertEqual(
            through_tables,
            {"accounts_user_groups", "accounts_user_user_permissions"},
        )

    def test_admin_permission_is_defined_for_the_user_model(self):
        permission = Permission.objects.get(
            content_type__app_label="accounts",
            content_type__model="user",
            codename="access_admin_panel",
        )

        self.assertEqual(permission.name, "Can access the application admin panel")
        self.assertFalse(Group.objects.filter(name="Administradores da aplicação").exists())

    def test_admin_migration_is_additive_and_only_changes_model_options(self):
        loader = MigrationLoader(connection)
        migration = next(
            migration
            for (app_label, name), migration in loader.disk_migrations.items()
            if app_label == "accounts" and name.startswith("0003_")
        )

        self.assertEqual(
            [operation.__class__.__name__ for operation in migration.operations],
            ["AlterModelOptions"],
        )
        self.assertIn(("accounts", migration.name), loader.applied_migrations)
        self.assertIn(("accounts", "0001_initial"), loader.applied_migrations)
        self.assertIn(
            ("accounts", "0002_user_google_link_prompt_seen"),
            loader.applied_migrations,
        )


class AdminConstantsTests(SimpleTestCase):
    def test_admin_group_and_permission_names_are_centralized(self):
        from accounts.constants import (
            ADMIN_GROUP_NAME,
            ADMIN_PERMISSION_CODENAME,
            ADMIN_PERMISSION_NAME,
        )

        self.assertEqual(ADMIN_GROUP_NAME, "Administradores da aplicação")
        self.assertEqual(ADMIN_PERMISSION_CODENAME, "access_admin_panel")
        self.assertEqual(
            ADMIN_PERMISSION_NAME,
            "Can access the application admin panel",
        )
