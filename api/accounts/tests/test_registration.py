from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.mail.backends.base import BaseEmailBackend
from django.test import Client, override_settings

from allauth.account.models import EmailAddress

from accounts.models import User

from .utils import APITestCase

FORBIDDEN_FIELDS = {
    "is_staff": True,
    "is_superuser": True,
    "is_active": False,
    "groups": [1],
    "user_permissions": [1],
    "verified": True,
    "id": 999,
    "user_id": 999,
    "pk": 999,
    "username": "attacker",
}


class FailingEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise OSError("smtp unavailable")


class RegistrationTests(APITestCase):
    def test_public_signup_creates_pending_common_user_and_sends_mail(self):
        response = self.signup("  New@Example.COM ")

        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()["meta"]["is_authenticated"])
        self.assertIn(
            {"id": "verify_email", "is_pending": True},
            response.json()["data"]["flows"],
        )

        user = User.objects.get(email="new@example.com")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        email_address = EmailAddress.objects.get(user=user, primary=True)
        self.assertEqual(email_address.email, "new@example.com")
        self.assertFalse(email_address.verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["new@example.com"])
        frontend_prefix = settings.HEADLESS_FRONTEND_URLS[
            "account_confirm_email"
        ].split("{key}")[0]
        self.assertIn(frontend_prefix, mail.outbox[0].body)
        self.assertIsNone(self.client.session.get("_auth_user_id"))
        self.assertEqual(self.client.get("/api/accounts/me/").status_code, 401)

    def test_weak_password_is_rejected_by_django_password_validators(self):
        response = self.signup("weak@example.com", password="123")

        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(email="weak@example.com").exists())
        self.assertEqual(len(mail.outbox), 0)
        errors = response.json()["errors"]
        self.assertTrue(any(error.get("param") == "password" for error in errors))

    def test_privileged_or_identity_fields_are_rejected_before_saving(self):
        for index, (field, value) in enumerate(FORBIDDEN_FIELDS.items()):
            with self.subTest(field=field):
                cache.clear()
                email = f"forbidden-{index}@example.com"
                response = self.signup(email, **{field: value})

                self.assertEqual(response.status_code, 400, response.content)
                self.assertFalse(User.objects.filter(email=email).exists())
                self.assertEqual(len(mail.outbox), 0)
                self.assertNotIn(str(value), response.content.decode())

    def test_duplicate_signup_does_not_create_a_second_user_or_reveal_it(self):
        first = self.signup("duplicate@example.com")
        second = self.signup("DUPLICATE@example.com")

        self.assertEqual(first.status_code, 401)
        self.assertEqual(second.status_code, 401)
        self.assertEqual(first.json()["data"], second.json()["data"])
        self.assertFalse(first.json()["meta"]["is_authenticated"])
        self.assertFalse(second.json()["meta"]["is_authenticated"])
        self.assertEqual(
            User.objects.filter(email__iexact="duplicate@example.com").count(),
            1,
        )
        self.assertEqual(
            EmailAddress.objects.filter(email__iexact="duplicate@example.com").count(),
            1,
        )

    @override_settings(
        EMAIL_BACKEND="accounts.tests.test_registration.FailingEmailBackend",
        DEBUG=False,
    )
    def test_email_transport_failure_keeps_user_pending_without_leaking_details(self):
        client = Client(enforce_csrf_checks=True, raise_request_exception=False)
        token_response = client.get("/api/accounts/csrf/")
        token = token_response.json()["csrfToken"]

        response = client.post(
            "/api/auth/browser/v1/auth/signup",
            data=(
                '{"email":"mail-failure@example.com",'
                '"password":"StrongPass-123"}'
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

        self.assertEqual(response.status_code, 500)
        content = response.content.decode()
        self.assertNotIn("smtp unavailable", content)
        self.assertNotIn("StrongPass-123", content)
        self.assertNotIn("mail-failure@example.com", content)
        user = User.objects.get(email="mail-failure@example.com")
        email_address = EmailAddress.objects.get(user=user, primary=True)
        self.assertFalse(email_address.verified)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
