from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

User = get_user_model()


class UserModelContractTests(TestCase):
    def test_uses_accounts_user_model_without_username(self):
        self.assertEqual(User._meta.label_lower, "accounts.user")
        self.assertNotIn("username", {field.name for field in User._meta.fields})
        self.assertEqual(User.USERNAME_FIELD, "email")
        self.assertEqual(User.REQUIRED_FIELDS, [])

    def test_email_is_required_and_unique(self):
        field = User._meta.get_field("email")

        self.assertFalse(field.blank)
        self.assertTrue(field.unique)
        self.assertEqual(field.max_length, 254)

    def test_string_representation_is_email(self):
        self.assertEqual(str(User(email="person@example.com")), "person@example.com")

    def test_string_representation_of_unsaved_user_is_empty(self):
        self.assertEqual(str(User()), "")

    def test_string_representation_of_none_email_is_empty(self):
        self.assertEqual(str(User(email=None)), "")

    def test_group_reverse_accessors_cannot_clash_with_a_second_user_model(self):
        self.assertTrue(hasattr(Group, "accounts_users"))
        self.assertTrue(hasattr(Permission, "accounts_user_permissions"))


class UserManagerTests(TestCase):
    def test_create_user_normalizes_email_and_hashes_password(self):
        user = User.objects.create_user("  Foo@Example.COM  ", "s3cret-pass")

        self.assertEqual(user.email, "foo@example.com")
        self.assertTrue(user.check_password("s3cret-pass"))
        self.assertNotEqual(user.password, "s3cret-pass")
        self.assertNotIn("s3cret-pass", user.password)

        stored_password = User.objects.values_list("password", flat=True).get(pk=user.pk)
        self.assertNotEqual(stored_password, "s3cret-pass")
        self.assertTrue(user.check_password("s3cret-pass"))

    def test_create_user_without_password_gets_unusable_password(self):
        user = User.objects.create_user("nopass@example.com")

        self.assertFalse(user.has_usable_password())
        self.assertIsNone(authenticate(email="nopass@example.com", password=""))
        self.assertIsNone(authenticate(email="nopass@example.com", password=None))

    def test_create_user_defaults_to_unprivileged_active_user(self):
        user = User.objects.create_user("default@example.com", "password-123")

        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_create_user_rejects_missing_blank_or_invalid_email(self):
        for value in (None, "", "   ", "not-an-email", "missing-domain@"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    User.objects.create_user(value, "password-123")

        self.assertEqual(User.objects.count(), 0)

    def test_create_superuser_sets_admin_flags_and_hashes_password(self):
        user = User.objects.create_superuser("  Root@Example.COM ", "root-pass-123")

        self.assertEqual(user.email, "root@example.com")
        self.assertTrue(user.is_active)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password("root-pass-123"))
        self.assertEqual(
            authenticate(email="root@example.com", password="root-pass-123"), user
        )

    def test_create_superuser_rejects_conflicting_flags(self):
        conflicting = (
            {"is_staff": False},
            {"is_superuser": False},
            {"is_staff": False, "is_superuser": False},
        )
        for extra_fields in conflicting:
            with self.subTest(extra_fields=extra_fields):
                with self.assertRaises(ValueError):
                    User.objects.create_superuser(
                        "root@example.com", "root-pass-123", **extra_fields
                    )

        self.assertEqual(User.objects.count(), 0)

    def test_create_superuser_rejects_missing_or_blank_password(self):
        for password in (None, ""):
            with self.subTest(password=password):
                with self.assertRaises(ValueError):
                    User.objects.create_superuser("root@example.com", password)

        self.assertEqual(User.objects.count(), 0)


class UserDatabaseContractTests(TestCase):
    def test_case_insensitive_duplicate_is_blocked_for_manager_creation(self):
        User.objects.create_user("Case@Example.com", "password-123")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user("case@example.COM", "password-456")

        self.assertEqual(User.objects.count(), 1)

    def test_case_insensitive_duplicate_is_blocked_for_direct_orm_creation(self):
        User.objects.create(
            email="Direct@Example.com", password=make_password("password-123")
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create(
                    email="direct@example.COM", password=make_password("password-456")
                )

        self.assertEqual(User.objects.count(), 1)

    def test_lower_email_unique_index_exists_in_postgresql(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT indexdef
                FROM pg_indexes
                WHERE schemaname = current_schema()
                  AND tablename = %s
                  AND indexname = %s
                """,
                [User._meta.db_table, "accounts_user_email_ci_unique"],
            )
            row = cursor.fetchone()

        self.assertIsNotNone(row, "case-insensitive email index is missing")
        self.assertIn("UNIQUE", row[0])
        self.assertIn("lower", row[0].lower())

    def test_email_has_plain_unique_constraint_in_postgresql(self):
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, User._meta.db_table
            )

        email_unique = [
            name
            for name, details in constraints.items()
            if details.get("unique") and details.get("columns") == ["email"]
        ]
        self.assertTrue(email_unique, "plain unique email constraint is missing")


class UserValidationAndAuthenticationTests(TestCase):
    def test_full_clean_normalizes_email(self):
        user = User(email="  Clean@Example.COM  ", password=make_password("pw"))
        user.full_clean()

        self.assertEqual(user.email, "clean@example.com")

    def test_full_clean_rejects_invalid_email(self):
        user = User(email="not-an-email", password=make_password("pw"))

        with self.assertRaises(ValidationError) as context:
            user.full_clean()

        self.assertIn("email", context.exception.message_dict)

    def test_full_clean_rejects_case_insensitive_duplicate(self):
        User.objects.create_user("duplicate@example.com", "password-123")
        user = User(email="DUPLICATE@EXAMPLE.COM", password=make_password("pw"))

        with self.assertRaises(ValidationError) as context:
            user.full_clean()

        self.assertIn("email", context.exception.message_dict)

    def test_native_backend_authenticates_normalized_email_and_rejects_inactive(self):
        user = User.objects.create_user("  Login@Example.com ", "secret-pass")

        self.assertEqual(
            authenticate(email=" LOGIN@example.COM ", password="secret-pass"), user
        )
        self.assertIsNone(
            authenticate(email="login@example.com", password="wrong-pass")
        )

        user.is_active = False
        user.save(update_fields=["is_active"])
        self.assertIsNone(
            authenticate(email="login@example.com", password="secret-pass")
        )

    def test_groups_can_be_assigned(self):
        user = User.objects.create_user("grouped@example.com", "password-123")
        group = Group.objects.create(name="legacy-group")

        user.groups.add(group)

        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["legacy-group"])
