from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.test import override_settings
from django.utils import timezone

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialToken

from accounts.models import User

from .google_utils import (
    GOOGLE_CLIENT_SECRET,
    GOOGLE_LINK_URL,
    ME_URL,
    REAUTH_URL,
    GoogleAPITestCase,
)
from .utils import extract_reset_key

PASSWORD = "StrongPass-123"


def error_code(response):
    location = response.headers.get("Location", "")
    if "error=" not in location:
        return None
    return location.split("error=", 1)[1].split("&", 1)[0]


class GoogleLoginTests(GoogleAPITestCase):
    def test_new_verified_google_user_is_created_and_signed_in(self):
        response = self.login_with_google()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"],
            "/account/google/return/login",
        )
        user = User.objects.get(email="google@example.com")
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.groups.exists())
        self.assertFalse(user.user_permissions.exists())

        email = EmailAddress.objects.get(user=user)
        self.assertEqual(email.email, "google@example.com")
        self.assertTrue(email.verified)
        self.assertTrue(email.primary)

        account = SocialAccount.objects.get(user=user)
        self.assertEqual(account.provider, "google")
        self.assertEqual(account.uid, "google-sub-1")
        self.assertEqual(SocialToken.objects.count(), 0)

        me = self.client.get(ME_URL)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["user"]["id"], user.pk)
        self.assertNotIn("access_token", me.content.decode().lower())
        self.assertNotIn("id_token", me.content.decode().lower())

    def test_google_user_can_use_the_existing_password_recovery_flow(self):
        self.login_with_google()
        user = User.objects.get(email="google@example.com")
        self.assertFalse(user.has_usable_password())
        mail.outbox.clear()

        request = self.post_json(
            "/api/auth/browser/v1/auth/password/request",
            {"email": "google@example.com"},
        )
        self.assertEqual(request.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        key = extract_reset_key(mail.outbox[0])

        reset = self.post_json(
            "/api/auth/browser/v1/auth/password/reset",
            {"key": key, "password": "RecoveredPass-456"},
        )
        self.assertEqual(reset.status_code, 401)
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.check_password("RecoveredPass-456"))
        self.assertEqual(self.client.session.get("_auth_user_id"), None)

    def test_existing_identity_of_inactive_user_is_refused_and_not_reactivated(self):
        user = self.create_user("inactive@example.com", PASSWORD, verified=True)
        user.is_active = False
        user.save(update_fields=["is_active"])
        SocialAccount.objects.create(
            user=user,
            provider="google",
            uid="google-sub-inactive",
            extra_data={},
        )

        response = self.login_with_google(
            email="inactive@example.com",
            sub="google-sub-inactive",
        )

        self.assertEqual(error_code(response), "google_account_inactive")
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertIsNone(self.client.session.get("_auth_user_id"))

    def test_database_constraints_block_duplicate_identities_and_verified_emails(self):
        from django.db import IntegrityError, transaction

        user = self.make_verified_user()
        SocialAccount.objects.create(
            user=user,
            provider="google",
            uid="google-sub-1",
            extra_data={},
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SocialAccount.objects.create(
                    user=user,
                    provider="google",
                    uid="google-sub-1",
                    extra_data={},
                )

        other = self.create_user("other@example.com", PASSWORD, verified=False)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EmailAddress.objects.create(
                    user=other,
                    email=user.email,
                    verified=True,
                    primary=True,
                )

    def test_success_redirect_contains_no_oauth_material(self):
        response = self.login_with_google()
        location = response["Location"]
        self.assertNotIn("code=", location)
        self.assertNotIn("state=", location)
        self.assertNotIn("token", location)
        self.assertNotIn("google-access-token", self.client.session.items().__str__())

    def test_native_config_does_not_expose_google_secret(self):
        response = self.client.get("/api/auth/browser/v1/config")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertNotIn(GOOGLE_CLIENT_SECRET, body)
        self.assertNotIn("secret", body.lower())

    def test_repeat_login_reuses_the_same_user(self):
        self.login_with_google()
        user_id = User.objects.get(email="google@example.com").pk

        response = self.login_with_google()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertEqual(User.objects.get().pk, user_id)

    def test_changed_google_email_does_not_overwrite_the_linked_user(self):
        self.login_with_google(email="original@example.com")
        user = User.objects.get(email="original@example.com")

        response = self.login_with_google(email="changed@example.com")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.count(), 1)
        user.refresh_from_db()
        self.assertEqual(user.email, "original@example.com")
        self.assertFalse(
            EmailAddress.objects.filter(email="changed@example.com").exists()
        )
        self.assertEqual(SocialAccount.objects.get(user=user).uid, "google-sub-1")

    def test_missing_or_unverified_email_is_refused_without_partial_user(self):
        for claims, code in (
            ({"email": None}, "google_email_unverified"),
            ({"email_verified": False}, "google_email_unverified"),
        ):
            with self.subTest(claims=claims):
                response = self.login_with_google(**claims)

                self.assertEqual(response.status_code, 302)
                self.assertEqual(error_code(response), code)
                self.assertEqual(User.objects.count(), 0)
                self.assertEqual(SocialAccount.objects.count(), 0)
                self.assertEqual(EmailAddress.objects.count(), 0)
                self.assertEqual(self.client.session.get("_auth_user_id"), None)

    def test_collision_with_local_verified_or_pending_account_is_not_linked(self):
        for verified in (True, False):
            with self.subTest(verified=verified):
                User.objects.all().delete()
                EmailAddress.objects.all().delete()
                local = self.create_user("Google@Example.COM", PASSWORD, verified=verified)

                response = self.login_with_google(email="GOOGLE@example.com")

                self.assertEqual(response.status_code, 302)
                self.assertEqual(error_code(response), "google_account_exists")
                self.assertEqual(User.objects.count(), 1)
                self.assertEqual(SocialAccount.objects.count(), 0)
                local.refresh_from_db()
                self.assertEqual(local.email, "google@example.com")
                self.assertEqual(
                    EmailAddress.objects.get(user=local).verified,
                    verified,
                )
                self.assertEqual(self.client.session.get("_auth_user_id"), None)


class GoogleConnectTests(GoogleAPITestCase):
    def reauth(self, password=PASSWORD):
        token = self.csrf_token()
        return self.post_json(REAUTH_URL, {"password": password}, token=token)

    def start_connect(self, claims):
        self.google.claims = claims
        return self.start_google("connect")

    def test_non_gmail_local_account_cannot_connect_google(self):
        user = self.make_verified_user("person@example.com")
        self.client.force_login(user)
        self.assertEqual(self.reauth().status_code, 200)

        _, query = self.start_connect({"sub": "google-sub-2", "email": "linked@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(error_code(response), "google_link_not_eligible")
        self.assertEqual(SocialAccount.objects.count(), 0)

    def test_connect_requires_reauthentication(self):
        user = self.make_verified_user()
        self.client.force_login(user)

        _, query = self.start_connect({"sub": "google-sub-2", "email": "linked@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(response.status_code, 302)
        self.assertEqual(error_code(response), "google_reauthentication_required")
        self.assertEqual(SocialAccount.objects.count(), 0)
        self.assertEqual(User.objects.get().pk, user.pk)

    def test_connect_succeeds_with_recent_reauthentication_and_keeps_local_data(self):
        user = self.make_verified_user()
        user.first_name = "Local"
        user.save(update_fields=["first_name"])
        self.client.force_login(user)
        self.assertEqual(self.reauth().status_code, 200)

        _, query = self.start_connect({"sub": "google-sub-2", "email": "linked@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"],
            "/account/google/return/connect",
        )
        user.refresh_from_db()
        self.assertEqual(user.email, "gmail.user@gmail.com")
        self.assertEqual(user.first_name, "Local")
        self.assertTrue(user.check_password(PASSWORD))
        link = SocialAccount.objects.get(user=user)
        self.assertEqual(link.provider, "google")
        self.assertEqual(link.uid, "google-sub-2")
        self.assertEqual(SocialToken.objects.count(), 0)

        status = self.client.get(GOOGLE_LINK_URL).json()
        self.assertEqual(
            status,
            {"linked": True, "can_connect": False, "prompt_required": False, "reauthenticated": True},
        )

    def test_connect_anonymous_inactive_and_unverified_local_are_refused(self):
        anonymous = self.start_connect({"sub": "google-sub-2", "email": "x@example.com"})
        self.assertEqual(
            error_code(self.google_callback(anonymous[1]["state"][0])),
            "google_authentication_required",
        )
        self.assertEqual(SocialAccount.objects.count(), 0)

        inactive = self.make_verified_user("inactive@gmail.com")
        inactive.is_active = False
        inactive.save(update_fields=["is_active"])
        self.client.force_login(inactive)
        _, query = self.start_connect({"sub": "google-sub-3", "email": "x@example.com"})
        self.assertIn(
            error_code(self.google_callback(query["state"][0])),
            {"google_authentication_required", "google_account_inactive"},
        )
        self.assertEqual(SocialAccount.objects.count(), 0)
        inactive.refresh_from_db()
        self.assertFalse(inactive.is_active)

        unverified = self.create_user("unverified@gmail.com", PASSWORD, verified=False)
        self.client.force_login(unverified)
        self.client.session["account_authentication_methods"] = [
            {"method": "password", "reauthenticated": True, "at": timezone.now().timestamp()}
        ]
        self.client.session["account_authentication_methods_user"] = str(unverified.pk)
        _, query = self.start_connect({"sub": "google-sub-4", "email": "x@example.com"})
        self.assertEqual(
            error_code(self.google_callback(query["state"][0])),
            "google_email_verification_required",
        )
        self.assertEqual(SocialAccount.objects.count(), 0)

    def test_reconnecting_the_same_identity_is_idempotent(self):
        user = self.make_verified_user()
        SocialAccount.objects.create(
            user=user,
            provider="google",
            uid="google-sub-2",
            extra_data={},
        )
        self.client.force_login(user)
        self.assertEqual(self.reauth().status_code, 200)

        _, query = self.start_connect({"sub": "google-sub-2", "email": "local@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(response.status_code, 302)
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.get().user_id, user.pk)

    def test_connect_linked_to_another_user_is_refused_without_transfer(self):
        other = self.make_verified_user("other@example.com")
        SocialAccount.objects.create(
            user=other,
            provider="google",
            uid="google-sub-other",
            extra_data={},
        )
        current = self.make_verified_user("current@gmail.com")
        self.client.force_login(current)
        self.assertEqual(self.reauth().status_code, 200)

        _, query = self.start_connect({"sub": "google-sub-other", "email": "other@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(error_code(response), "google_link_conflict")
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.get().user_id, other.pk)
        self.assertFalse(SocialAccount.objects.filter(user=current).exists())

    def test_connect_third_account_email_collision_is_blocked(self):
        other = self.make_verified_user("third@example.com")
        current = self.make_verified_user("current@gmail.com")
        self.client.force_login(current)
        self.assertEqual(self.reauth().status_code, 200)

        _, query = self.start_connect({"sub": "google-sub-2", "email": "THIRD@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(error_code(response), "google_account_exists")
        self.assertEqual(SocialAccount.objects.count(), 0)
        self.assertTrue(other.check_password(PASSWORD))

    @override_settings(ACCOUNT_REAUTHENTICATION_TIMEOUT=0)
    def test_stale_reauthentication_is_refused(self):
        user = self.make_verified_user()
        self.client.force_login(user)
        self.assertEqual(self.reauth().status_code, 200)
        session = self.client.session
        records = session["account_authentication_methods"]
        records[-1]["at"] = timezone.now().timestamp() - timedelta(minutes=10).total_seconds()
        session["account_authentication_methods"] = records
        session.save()

        _, query = self.start_connect({"sub": "google-sub-2", "email": "linked@example.com"})
        response = self.google_callback(query["state"][0])

        self.assertEqual(error_code(response), "google_reauthentication_required")
        self.assertEqual(SocialAccount.objects.count(), 0)

    def test_admin_flags_and_groups_survive_connect(self):
        group = Group.objects.create(name="Admins")
        permission = Permission.objects.first()
        user = self.make_verified_user()
        user.is_staff = True
        user.save(update_fields=["is_staff"])
        user.groups.add(group)
        if permission:
            user.user_permissions.add(permission)
        self.client.force_login(user)
        self.assertEqual(self.reauth().status_code, 200)

        _, query = self.start_connect({"sub": "google-sub-2", "email": "linked@example.com"})
        self.google_callback(query["state"][0])

        user.refresh_from_db()
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.groups.filter(pk=group.pk).exists())
        if permission:
            self.assertTrue(user.user_permissions.filter(pk=permission.pk).exists())
