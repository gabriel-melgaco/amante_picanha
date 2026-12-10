from io import StringIO
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount

from accounts.management.commands.create_admin import Command
from accounts.models import User

from .utils import (
    ADMIN_GROUP_NAME,
    ADMIN_PERMISSION_CODENAME,
    APITestCase,
    extract_confirmation_key,
)

COMMAND_PROMPT = "accounts.management.commands.create_admin.getpass.getpass"
ADMIN_PERMISSION = f"accounts.{ADMIN_PERMISSION_CODENAME}"
VERIFY_URL = "/api/auth/browser/v1/auth/email/verify"


class CreateAdminCommandTests(APITestCase):
    def run_command(self, email, passwords=("StrongPass-123", "StrongPass-123"), **options):
        stdout = StringIO()
        with mock.patch(COMMAND_PROMPT, side_effect=list(passwords)) as prompt:
            call_command("create_admin", email=email, stdout=stdout, **options)
        return stdout.getvalue(), prompt

    def assert_no_grant(self, user):
        self.assertFalse(user.groups.filter(name=ADMIN_GROUP_NAME).exists())

    def test_creates_active_react_admin_with_unverified_primary_email(self):
        output, prompt = self.run_command("  Admin@Example.COM ")

        user = User.objects.get(email="admin@example.com")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("StrongPass-123"))
        self.assertEqual(prompt.call_count, 2)
        self.assertNotIn("StrongPass-123", output)

        group = user.groups.get(name=ADMIN_GROUP_NAME)
        self.assertEqual(
            list(group.permissions.values_list("codename", flat=True)),
            [ADMIN_PERMISSION_CODENAME],
        )
        email_address = EmailAddress.objects.get(user=user, primary=True)
        self.assertEqual(email_address.email, "admin@example.com")
        self.assertFalse(email_address.verified)
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_email_is_rejected_before_prompting(self):
        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command("create_admin", email="not-an-email")

        prompt.assert_not_called()
        self.assertFalse(User.objects.filter(email="not-an-email").exists())

    def test_weak_password_is_rejected_before_saving(self):
        with mock.patch(
            COMMAND_PROMPT,
            side_effect=["123", "123"],
        ):
            with self.assertRaises(CommandError):
                call_command("create_admin", email="weak@example.com")

        self.assertFalse(User.objects.filter(email="weak@example.com").exists())

    def test_mismatched_password_is_rejected_before_saving(self):
        with mock.patch(
            COMMAND_PROMPT,
            side_effect=["StrongPass-123", "OtherPass-456"],
        ):
            with self.assertRaises(CommandError):
                call_command("create_admin", email="mismatch@example.com")

        self.assertFalse(User.objects.filter(email="mismatch@example.com").exists())

    def test_password_similar_to_the_email_is_rejected_with_user_context(self):
        with mock.patch(
            COMMAND_PROMPT,
            side_effect=["SimilarPass-123", "SimilarPass-123"],
        ):
            with self.assertRaises(CommandError):
                call_command(
                    "create_admin",
                    email="similarpass-123@example.com",
                )

        self.assertFalse(
            User.objects.filter(email="similarpass-123@example.com").exists()
        )

    def test_existing_account_requires_promote_existing(self):
        user = self.create_user("existing@example.com", verified=True)
        password_hash = user.password

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command("create_admin", email="existing@example.com")

        prompt.assert_not_called()
        user.refresh_from_db()
        self.assertEqual(user.password, password_hash)
        self.assert_no_grant(user)
        self.assertTrue(EmailAddress.objects.get(user=user, primary=True).verified)

    def test_valid_existing_group_permissions_are_preserved(self):
        group = Group.objects.create(name=ADMIN_GROUP_NAME)
        admin_permission = Permission.objects.get(
            content_type__app_label="accounts",
            content_type__model="user",
            codename=ADMIN_PERMISSION_CODENAME,
        )
        extra_permission = Permission.objects.get(
            content_type__app_label="accounts",
            content_type__model="user",
            codename="view_user",
        )
        group.permissions.add(admin_permission, extra_permission)

        self.run_command("group-preserved@example.com")

        group.refresh_from_db()
        self.assertEqual(
            set(group.permissions.values_list("codename", flat=True)),
            {"access_admin_panel", "view_user"},
        )
        self.assertEqual(group.permissions.count(), 2)

    def test_group_without_permission_refuses_new_account_and_keeps_members_revoked(self):
        group = Group.objects.create(name=ADMIN_GROUP_NAME)
        member_a = self.create_user("member-a@example.com", verified=True)
        member_b = self.create_user("member-b@example.com", verified=True)
        member_a.groups.add(group)
        member_b.groups.add(group)
        self.assertFalse(member_a.has_perm(ADMIN_PERMISSION))
        self.assertFalse(member_b.has_perm(ADMIN_PERMISSION))

        with mock.patch(
            COMMAND_PROMPT,
            side_effect=["StrongPass-123", "StrongPass-123"],
        ):
            with self.assertRaises(CommandError):
                call_command("create_admin", email="new-admin@example.com")

        self.assertFalse(User.objects.filter(email="new-admin@example.com").exists())
        self.assertFalse(
            EmailAddress.objects.filter(email="new-admin@example.com").exists()
        )
        group.refresh_from_db()
        self.assertFalse(
            group.permissions.filter(codename=ADMIN_PERMISSION_CODENAME).exists()
        )
        member_a.refresh_from_db()
        member_b.refresh_from_db()
        self.assertFalse(member_a.has_perm(ADMIN_PERMISSION))
        self.assertFalse(member_b.has_perm(ADMIN_PERMISSION))

    def test_group_without_permission_refuses_promotion_without_partial_changes(self):
        group = Group.objects.create(name=ADMIN_GROUP_NAME)
        target = User.objects.create_user(
            "promote-target@example.com",
            "ExistingPass-123",
        )

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command(
                    "create_admin",
                    email="promote-target@example.com",
                    promote_existing=True,
                )

        prompt.assert_not_called()
        target.refresh_from_db()
        self.assertEqual(target.email, "promote-target@example.com")
        self.assertFalse(target.groups.filter(name=ADMIN_GROUP_NAME).exists())
        self.assertFalse(EmailAddress.objects.filter(user=target).exists())
        group.refresh_from_db()
        self.assertFalse(group.permissions.exists())

    def test_group_without_permission_and_without_members_is_refused(self):
        group = Group.objects.create(name=ADMIN_GROUP_NAME)
        group_id = group.pk

        with mock.patch(
            COMMAND_PROMPT,
            side_effect=["StrongPass-123", "StrongPass-123"],
        ):
            with self.assertRaises(CommandError):
                call_command("create_admin", email="no-members@example.com")

        self.assertFalse(User.objects.filter(email="no-members@example.com").exists())
        group.refresh_from_db()
        self.assertEqual(group.pk, group_id)
        self.assertFalse(group.permissions.exists())

    def test_promote_existing_preserves_identity_and_grants_access(self):
        user = self.create_user(
            "existing@example.com",
            password="ExistingPass-123",
            is_staff=True,
            verified=True,
        )
        user_id = user.pk
        password_hash = user.password
        extra_group = Group.objects.create(name="Existing group")
        user.groups.add(extra_group)
        SocialAccount.objects.create(
            user=user,
            provider="google",
            uid="google-existing",
            extra_data={},
        )

        output, prompt = self.run_command(
            "EXISTING@example.com",
            passwords=(),
            promote_existing=True,
        )

        prompt.assert_not_called()
        self.assertNotIn("ExistingPass-123", output)
        user.refresh_from_db()
        self.assertEqual(user.pk, user_id)
        self.assertEqual(user.email, "existing@example.com")
        self.assertEqual(user.password, password_hash)
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertIn(extra_group, user.groups.all())
        self.assertIn(ADMIN_GROUP_NAME, user.groups.values_list("name", flat=True))
        self.assertTrue(user.socialaccount_set.filter(provider="google").exists())
        self.assertTrue(EmailAddress.objects.get(user=user, primary=True).verified)
        self.assertTrue(user.has_perm(ADMIN_PERMISSION))

    def test_email_changed_between_lookup_and_lock_is_not_restored_or_granted(self):
        user = User.objects.create_user(
            "before@example.test",
            "ExistingPass-123",
        )
        original = Command._handle_existing

        def change_email_before_lock(command, user_id, email, permission, promote_existing):
            User.objects.filter(pk=user_id).update(email="after@example.test")
            return original(command, user_id, email, permission, promote_existing)

        with mock.patch.object(
            Command,
            "_handle_existing",
            new=change_email_before_lock,
        ):
            with mock.patch(COMMAND_PROMPT) as prompt:
                with self.assertRaises(CommandError):
                    call_command(
                        "create_admin",
                        email="before@example.test",
                        promote_existing=True,
                    )

        prompt.assert_not_called()
        user.refresh_from_db()
        self.assertEqual(user.email, "after@example.test")
        self.assertFalse(EmailAddress.objects.filter(user=user).exists())
        self.assertFalse(
            EmailAddress.objects.filter(email="before@example.test").exists()
        )
        self.assertFalse(user.groups.filter(name=ADMIN_GROUP_NAME).exists())

    def test_email_changed_before_admin_noop_is_refused(self):
        user = self.create_user("noop-before@example.test", verified=True)
        self.grant_admin(user)
        SocialAccount.objects.create(
            user=user,
            provider="google",
            uid="google-noop",
            extra_data={},
        )
        original = Command._handle_existing

        def change_email_before_lock(command, user_id, email, permission, promote_existing):
            User.objects.filter(pk=user_id).update(email="noop-after@example.test")
            return original(command, user_id, email, permission, promote_existing)

        with mock.patch.object(
            Command,
            "_handle_existing",
            new=change_email_before_lock,
        ):
            with self.assertRaises(CommandError):
                call_command("create_admin", email="noop-before@example.test")

        user.refresh_from_db()
        self.assertEqual(user.email, "noop-after@example.test")
        self.assertTrue(user.groups.filter(name=ADMIN_GROUP_NAME).exists())
        self.assertTrue(user.socialaccount_set.filter(provider="google").exists())
        self.assertEqual(EmailAddress.objects.filter(user=user).count(), 1)

    def test_oauth_only_account_stays_without_a_usable_password(self):
        user = User.objects.create_user("oauth@example.com", password=None)
        EmailAddress.objects.create(
            user=user,
            email=user.email,
            primary=True,
            verified=True,
        )

        self.run_command(
            "oauth@example.com",
            passwords=(),
            promote_existing=True,
        )

        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.groups.filter(name=ADMIN_GROUP_NAME).exists())

    def test_inactive_existing_account_is_refused_without_reactivation(self):
        user = self.create_user("inactive@example.com", verified=True)
        user.is_active = False
        user.save(update_fields=["is_active"])

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command(
                    "create_admin",
                    email="inactive@example.com",
                    promote_existing=True,
                )

        prompt.assert_not_called()
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assert_no_grant(user)

    def test_missing_primary_email_is_created_unverified(self):
        user = User.objects.create_user(
            "canonical@example.com",
            "ExistingPass-123",
        )

        self.run_command(
            "canonical@example.com",
            passwords=(),
            promote_existing=True,
        )

        address = EmailAddress.objects.get(user=user, primary=True)
        self.assertEqual(address.email, "canonical@example.com")
        self.assertFalse(address.verified)
        self.assertEqual(len(mail.outbox), 0)

    def test_primary_email_pointing_to_another_address_is_refused(self):
        user = User.objects.create_user(
            "canonical@example.com",
            "ExistingPass-123",
        )
        EmailAddress.objects.create(
            user=user,
            email="other@example.com",
            primary=True,
            verified=True,
        )

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command(
                    "create_admin",
                    email="canonical@example.com",
                    promote_existing=True,
                )

        prompt.assert_not_called()
        self.assert_no_grant(user)
        self.assertEqual(
            EmailAddress.objects.get(user=user, primary=True).email,
            "other@example.com",
        )

    def test_email_address_collision_with_another_identity_is_refused(self):
        other = self.create_user("other@example.com", verified=True)
        EmailAddress.objects.create(
            user=other,
            email="collision@example.com",
            primary=False,
            verified=False,
        )

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command("create_admin", email="collision@example.com")

        prompt.assert_not_called()
        self.assertFalse(User.objects.filter(email="collision@example.com").exists())
        self.assertFalse(Group.objects.filter(name=ADMIN_GROUP_NAME).exists())

    def test_missing_permission_aborts_without_partial_changes(self):
        Permission.objects.filter(
            content_type__app_label="accounts",
            content_type__model="user",
            codename=ADMIN_PERMISSION_CODENAME,
        ).delete()

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command("create_admin", email="no-permission@example.com")

        prompt.assert_not_called()
        self.assertFalse(
            User.objects.filter(email="no-permission@example.com").exists()
        )
        self.assertFalse(Group.objects.filter(name=ADMIN_GROUP_NAME).exists())

    def test_transaction_failure_leaves_no_partial_records(self):
        with mock.patch(
            "allauth.account.models.EmailAddressManager.add_email",
            side_effect=RuntimeError("simulated failure"),
        ):
            with mock.patch(
                COMMAND_PROMPT,
                side_effect=["StrongPass-123", "StrongPass-123"],
            ):
                with self.assertRaises(RuntimeError):
                    call_command(
                        "create_admin",
                        email="transaction@example.com",
                    )

        self.assertFalse(User.objects.filter(email="transaction@example.com").exists())
        self.assertFalse(Group.objects.filter(name=ADMIN_GROUP_NAME).exists())

    def test_second_run_is_a_noop_for_a_provisioned_account(self):
        self.run_command("idempotent@example.com")
        user = User.objects.get(email="idempotent@example.com")
        password_hash = user.password
        address = EmailAddress.objects.get(user=user, primary=True)
        group_count = Group.objects.filter(name=ADMIN_GROUP_NAME).count()
        permission_count = Permission.objects.filter(
            codename=ADMIN_PERMISSION_CODENAME
        ).count()

        output, prompt = self.run_command(
            "idempotent@example.com",
            passwords=(),
        )

        prompt.assert_not_called()
        user.refresh_from_db()
        address.refresh_from_db()
        self.assertEqual(user.password, password_hash)
        self.assertFalse(address.verified)
        self.assertEqual(Group.objects.filter(name=ADMIN_GROUP_NAME).count(), group_count)
        self.assertEqual(
            Permission.objects.filter(codename=ADMIN_PERMISSION_CODENAME).count(),
            permission_count,
        )
        self.assertEqual(len(mail.outbox), 0)
        self.assertNotIn(password_hash, output)

    def test_removed_grant_requires_promote_existing_again(self):
        self.run_command("removed@example.com")
        user = User.objects.get(email="removed@example.com")
        user.groups.clear()

        with mock.patch(COMMAND_PROMPT) as prompt:
            with self.assertRaises(CommandError):
                call_command("create_admin", email="removed@example.com")

        prompt.assert_not_called()
        self.assert_no_grant(user)

    def test_created_admin_completes_the_real_email_confirmation_flow(self):
        self.run_command("flow@example.com")
        user = User.objects.get(email="flow@example.com")
        self.assertFalse(EmailAddress.objects.get(user=user, primary=True).verified)
        self.assertEqual(len(mail.outbox), 0)

        login = self.login("flow@example.com", password="StrongPass-123")
        self.assertEqual(login.status_code, 401)
        self.assertTrue(
            any(
                flow.get("id") == "verify_email" and flow.get("is_pending")
                for flow in login.json()["data"]["flows"]
            )
        )
        self.assertEqual(len(mail.outbox), 1)

        key = extract_confirmation_key(mail.outbox[0])
        confirm = self.post_json(VERIFY_URL, {"key": key})
        self.assertEqual(confirm.status_code, 401)
        address = EmailAddress.objects.get(user=user, primary=True)
        self.assertTrue(address.verified)

        second_login = self.login("flow@example.com", password="StrongPass-123")
        self.assertEqual(second_login.status_code, 200)
        self.assertTrue(
            self.client.get("/api/accounts/me/").json()["capabilities"][
                "can_access_admin"
            ]
        )
        self.assertEqual(
            self.client.get("/api/accounts/admin/access/").status_code,
            200,
        )

    def test_react_admin_cannot_enter_django_admin(self):
        self.run_command("react-admin@example.com")
        user = User.objects.get(email="react-admin@example.com")
        self.client.force_login(user)

        response = self.client.get("/admin/")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_technical_staff_keeps_django_admin_without_react_access(self):
        user = self.create_user(
            "technical@example.com",
            is_staff=True,
            verified=True,
        )
        self.client.force_login(user)

        self.assertFalse(
            self.client.get("/api/accounts/me/").json()["capabilities"][
                "can_access_admin"
            ]
        )
        self.assertEqual(
            self.client.get("/api/accounts/admin/access/").status_code,
            403,
        )
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_technical_staff_with_explicit_grant_can_use_both(self):
        user = self.create_user(
            "technical-admin@example.com",
            is_staff=True,
            verified=True,
        )
        self.grant_admin(user)
        self.client.force_login(user)

        self.assertTrue(
            self.client.get("/api/accounts/me/").json()["capabilities"][
                "can_access_admin"
            ]
        )
        self.assertEqual(
            self.client.get("/api/accounts/admin/access/").status_code,
            200,
        )
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_technical_superuser_with_explicit_grant_can_use_both(self):
        user = self.create_user(
            "technical-superuser@example.com",
            is_staff=True,
            is_superuser=True,
            verified=True,
        )
        self.grant_admin(user)
        self.client.force_login(user)

        self.assertTrue(
            self.client.get("/api/accounts/me/").json()["capabilities"][
                "can_access_admin"
            ]
        )
        self.assertEqual(
            self.client.get("/api/accounts/admin/access/").status_code,
            200,
        )
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_public_signup_never_grants_admin(self):
        self.signup("signup@example.com")

        user = User.objects.get(email="signup@example.com")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.groups.filter(name=ADMIN_GROUP_NAME).exists())
