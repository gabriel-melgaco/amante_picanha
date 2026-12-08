from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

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
