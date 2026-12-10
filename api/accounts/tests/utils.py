import json
import re
from urllib.parse import unquote

from django.core import mail
from django.core.cache import cache
from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
from django.test import Client, TestCase, override_settings

from allauth.account.models import EmailAddress

from accounts.models import User

ADMIN_GROUP_NAME = "Administradores da aplicação"
ADMIN_PERMISSION_CODENAME = "access_admin_panel"


def extract_confirmation_key(message):
    match = re.search(r"/account/verify-email/([^/\s]+)", message.body)
    assert match, "confirmation link missing"
    return unquote(match.group(1))


def extract_reset_key(message):
    match = re.search(r"/account/password/reset/key/([^/\s]+)", message.body)
    assert match, "reset link missing"
    return unquote(match.group(1))


@override_settings(
    ACCOUNTS_API_ENABLED=True,
    ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"],
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
)
class APITestCase(TestCase):
    csrf_url = "/api/accounts/csrf/"
    signup_url = "/api/auth/browser/v1/auth/signup"
    login_url = "/api/auth/browser/v1/auth/login"
    session_url = "/api/auth/browser/v1/auth/session"

    def setUp(self):
        super().setUp()
        cache.clear()
        if not hasattr(mail, "outbox"):
            LocmemBackend()
        mail.outbox.clear()
        self.client = Client(enforce_csrf_checks=True)

    def csrf_token(self):
        response = self.client.get(self.csrf_url)
        self.assertEqual(response.status_code, 200)
        return response.json()["csrfToken"]

    def post_json(self, path, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.post(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def put_json(self, path, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.put(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def delete(self, path, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.delete(path, HTTP_X_CSRFTOKEN=token)

    def signup(self, email, password="StrongPass-123", token=None, **extra):
        payload = {"email": email, "password": password}
        payload.update(extra)
        return self.post_json(self.signup_url, payload, token=token)

    def login(self, email, password="StrongPass-123", token=None):
        return self.post_json(
            self.login_url,
            {"email": email, "password": password},
            token=token,
        )

    def create_user(self, email, password="StrongPass-123", verified=False, **extra):
        user = User.objects.create_user(email, password, **extra)
        EmailAddress.objects.create(
            user=user,
            email=user.email,
            primary=True,
            verified=verified,
        )
        return user

    def mark_email_verified(self, user):
        email_address = EmailAddress.objects.get(user=user, primary=True)
        email_address.set_verified()
        self.assertTrue(email_address.verified)
        return email_address

    def grant_admin(self, user):
        from django.contrib.auth.models import Group, Permission

        permission = Permission.objects.get(
            content_type__app_label="accounts",
            content_type__model="user",
            codename=ADMIN_PERMISSION_CODENAME,
        )
        group, _ = Group.objects.get_or_create(name=ADMIN_GROUP_NAME)
        group.permissions.add(permission)
        user.groups.add(group)
        return group

    def assert_no_store(self, response):
        cache_control = response.get("Cache-Control", "")
        self.assertIn("private", cache_control)
        self.assertIn("no-store", cache_control)
