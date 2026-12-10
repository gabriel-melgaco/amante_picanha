from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings

from accounts.models import User

from .utils import ADMIN_GROUP_NAME, APITestCase

ME_URL = "/api/accounts/me/"
ADMIN_ACCESS_URL = "/api/accounts/admin/access/"
NATIVE_PATHS = (
    "/api/auth/browser/v1/config",
    "/api/auth/browser/v1/auth/session",
    "/api/auth/browser/v1/auth/login",
    "/api/auth/browser/v1/auth/signup",
    "/api/auth/browser/v1/auth/email/verify",
    "/api/auth/browser/v1/auth/email/verify/resend",
    "/api/auth/browser/v1/auth/password/request",
    "/api/auth/browser/v1/auth/password/reset",
    "/api/auth/browser/v1/account/email",
    "/api/auth/browser/v1/auth/provider/redirect",
    "/api/auth/browser/v1/auth/provider/token",
    "/api/auth/browser/v1/account/providers",
    "/api/auth/google/callback/",
    "/api/auth/app/v1/auth/login",
)
OWN_PATHS = (
    "/api/accounts/config/",
    "/api/accounts/csrf/",
    "/api/accounts/me/",
    "/api/accounts/google/",
    "/api/accounts/admin/access/",
)


@override_settings(SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class SettingsContractTests(SimpleTestCase):
    def test_gate_is_closed_by_default(self):
        self.assertFalse(settings.ACCOUNTS_API_ENABLED)

    def test_allauth_contract_settings(self):
        self.assertTrue(settings.HEADLESS_ONLY)
        self.assertEqual(settings.HEADLESS_CLIENTS, ("browser",))
        self.assertEqual(settings.ACCOUNT_LOGIN_METHODS, {"email"})
        self.assertEqual(settings.ACCOUNT_SIGNUP_FIELDS, ["email*", "password1*"])
        self.assertIsNone(settings.ACCOUNT_USER_MODEL_USERNAME_FIELD)
        self.assertEqual(settings.ACCOUNT_EMAIL_VERIFICATION, "mandatory")
        self.assertTrue(settings.ACCOUNT_PREVENT_ENUMERATION)
        self.assertEqual(settings.ALLAUTH_TRUSTED_PROXY_COUNT, 0)
        self.assertEqual(settings.ACCOUNT_ADAPTER, "accounts.adapters.UserAccountAdapter")
        self.assertEqual(
            settings.ACCOUNT_SIGNUP_FORM_CLASS,
            "accounts.forms.ForbiddenFieldsSignupForm",
        )
        self.assertFalse(settings.GOOGLE_OAUTH_ENABLED)
        self.assertFalse(settings.SOCIALACCOUNT_EMAIL_AUTHENTICATION)
        self.assertFalse(settings.SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT)
        self.assertFalse(settings.SOCIALACCOUNT_LOGIN_ON_GET)
        self.assertFalse(settings.SOCIALACCOUNT_STORE_TOKENS)
        self.assertIs(settings.SOCIALACCOUNT_PROVIDERS["google"]["VERIFIED_EMAIL"], False)
        self.assertEqual(
            settings.SOCIALACCOUNT_PROVIDERS["google"]["SCOPE"],
            ["openid", "profile", "email"],
        )

    def test_rate_limit_and_cookie_settings(self):
        self.assertEqual(
            settings.ACCOUNT_RATE_LIMITS,
            {
                "login": "30/m/ip",
                "login_failed": "10/m/ip,5/5m/key",
                "signup": "10/m/ip",
                "reset_password": "10/m/ip,3/m/key",
                "confirm_email": "1/60s/key",
            },
        )
        self.assertEqual(
            settings.CACHES["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertFalse(settings.SESSION_COOKIE_SECURE)
        self.assertFalse(settings.CSRF_COOKIE_SECURE)
        self.assertFalse(settings.CSRF_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")


class MeTests(APITestCase):
    def test_anonymous_me_is_401(self):
        response = self.client.get(ME_URL)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")
        self.assert_no_store(response)

    def test_verified_user_me_shape_and_display_name(self):
        user = self.create_user(
            "  Me@Example.COM ",
            first_name="Ana",
            last_name="Silva",
            verified=True,
        )
        self.client.force_login(user)

        response = self.client.get(ME_URL)

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            body,
            {
                "user": {
                    "id": user.pk,
                    "email": "me@example.com",
                    "display_name": "Ana Silva",
                },
                "capabilities": {"can_access_admin": False},
            },
        )
        self.assert_no_store(response)

    def test_display_name_falls_back_to_email(self):
        user = self.create_user("fallback@example.com", verified=True)
        self.client.force_login(user)

        self.assertEqual(
            self.client.get(ME_URL).json()["user"]["display_name"],
            "fallback@example.com",
        )

    def test_me_exposes_no_sensitive_fields_or_internal_flags(self):
        user = self.create_user("private@example.com", verified=True)
        self.client.force_login(user)

        body = self.client.get(ME_URL).json()
        self.assertEqual(set(body), {"user", "capabilities"})
        self.assertEqual(set(body["user"]), {"id", "email", "display_name"})
        self.assertNotIn("password", body["user"])
        self.assertNotIn("is_staff", body["user"])
        self.assertNotIn("groups", body["user"])
        self.assertNotIn("permissions", body["user"])

    def test_staff_without_explicit_grant_has_no_admin_capability(self):
        user = self.create_user(
            "staff@example.com",
            is_staff=True,
            verified=True,
        )
        self.client.force_login(user)

        body = self.client.get(ME_URL).json()
        self.assertFalse(body["capabilities"]["can_access_admin"])

    def test_superuser_without_explicit_grant_has_no_admin_capability(self):
        user = self.create_user(
            "superuser@example.com",
            is_staff=True,
            is_superuser=True,
            verified=True,
        )
        self.client.force_login(user)

        body = self.client.get(ME_URL).json()
        self.assertFalse(body["capabilities"]["can_access_admin"])

    def test_granted_verified_user_has_admin_capability(self):
        user = self.create_user("admin@example.com", verified=True)
        self.grant_admin(user)
        self.client.force_login(user)

        body = self.client.get(ME_URL).json()
        self.assertTrue(body["capabilities"]["can_access_admin"])

    def test_admin_group_name_without_permission_does_not_grant(self):
        user = self.create_user("group-only@example.com", verified=True)
        group = Group.objects.create(name=ADMIN_GROUP_NAME)
        user.groups.add(group)
        self.client.force_login(user)

        body = self.client.get(ME_URL).json()
        self.assertFalse(body["capabilities"]["can_access_admin"])

    def test_direct_permission_without_group_does_not_grant(self):
        user = self.create_user("direct@example.com", verified=True)
        permission = Permission.objects.get(
            content_type__app_label="accounts",
            content_type__model="user",
            codename="access_admin_panel",
        )
        user.user_permissions.add(permission)
        self.client.force_login(user)

        body = self.client.get(ME_URL).json()
        self.assertFalse(body["capabilities"]["can_access_admin"])

    def test_unverified_user_is_denied_me_and_admin_even_with_grant(self):
        user = self.create_user("pending@example.com", verified=False)
        self.grant_admin(user)
        self.client.force_login(user)

        me = self.client.get(ME_URL)
        admin = self.client.get(ADMIN_ACCESS_URL)

        self.assertEqual(me.status_code, 403)
        self.assertEqual(me.json()["code"], "email_verification_required")
        self.assertEqual(admin.status_code, 403)
        self.assertEqual(admin.json()["code"], "email_verification_required")
        self.assert_not_in_sensitive_fields(me)

    def test_inactive_user_loses_existing_session_access(self):
        user = self.create_user("inactive@example.com", verified=True)
        self.grant_admin(user)
        self.client.force_login(user)
        user.is_active = False
        user.save(update_fields=["is_active"])

        self.assertEqual(self.client.get(ME_URL).status_code, 401)
        self.assertEqual(self.client.get(ADMIN_ACCESS_URL).status_code, 401)

    def test_revoking_group_blocks_the_next_request_with_the_same_session(self):
        user = self.create_user("revoked@example.com", verified=True)
        group = self.grant_admin(user)
        self.client.force_login(user)

        self.assertTrue(
            self.client.get(ME_URL).json()["capabilities"]["can_access_admin"]
        )
        user.has_perm("accounts.access_admin_panel")
        user.groups.remove(group)

        body = self.client.get(ME_URL).json()
        self.assertFalse(body["capabilities"]["can_access_admin"])
        self.assertEqual(
            self.client.get(ADMIN_ACCESS_URL).json()["code"],
            "admin_access_denied",
        )

    def assert_not_in_sensitive_fields(self, response):
        self.assertNotIn("password", response.content.decode())
        self.assertNotIn("is_staff", response.content.decode())


class AdminAccessTests(APITestCase):
    def test_anonymous_admin_access_is_401(self):
        response = self.client.get(ADMIN_ACCESS_URL)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")
        self.assert_no_store(response)

    def test_regular_verified_client_is_403(self):
        user = self.create_user("client@example.com", verified=True)
        self.client.force_login(user)

        response = self.client.get(ADMIN_ACCESS_URL)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")
        self.assertEqual(set(response.json()), {"detail", "code"})

    def test_verified_staff_without_grant_is_denied(self):
        user = self.create_user(
            "admin@example.com",
            is_staff=True,
            verified=True,
        )
        self.client.force_login(user)

        response = self.client.get(ADMIN_ACCESS_URL)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_verified_granted_admin_is_allowed(self):
        user = self.create_user("granted@example.com", verified=True)
        self.grant_admin(user)
        self.client.force_login(user)

        response = self.client.get(ADMIN_ACCESS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"allowed": True})
        self.assert_no_store(response)

    def test_unverified_granted_admin_is_403(self):
        user = self.create_user(
            "unverified-admin@example.com",
            verified=False,
        )
        self.grant_admin(user)
        self.client.force_login(user)

        response = self.client.get(ADMIN_ACCESS_URL)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "email_verification_required")


@override_settings(
    ACCOUNTS_API_ENABLED=False,
    ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"],
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class GateDisabledTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)

    def test_own_routes_return_503_without_session_or_csrf_cookie(self):
        for path in OWN_PATHS:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["code"],
                    "authentication_api_disabled",
                )
                self.assertEqual(response.cookies, {})
                self.assertIn("no-store", response["Cache-Control"])

    def test_all_mounted_native_paths_are_blocked(self):
        for path in NATIVE_PATHS:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["code"],
                    "authentication_api_disabled",
                )
                self.assertEqual(response.cookies, {})

    def test_disabled_signup_does_not_create_user_or_session(self):
        response = self.client.post(
            "/api/auth/browser/v1/auth/signup",
            data='{"email":"blocked@example.com","password":"StrongPass-123"}',
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(User.objects.filter(email="blocked@example.com").exists())
        self.assertNotIn("sessionid", self.client.cookies)
        self.assertNotIn("csrftoken", self.client.cookies)


class GateEnabledNativeRoutesTests(APITestCase):
    def test_config_is_available_and_app_client_is_not_mounted(self):
        config = self.client.get("/api/auth/browser/v1/config")
        app = self.client.get("/api/auth/app/v1/auth/login")

        self.assertEqual(config.status_code, 200)
        self.assertEqual(app.status_code, 404)
