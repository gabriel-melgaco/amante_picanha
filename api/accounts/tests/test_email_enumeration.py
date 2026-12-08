from django.conf import settings
from django.core import mail
from django.core.cache import cache

from allauth.account.models import EmailAddress

from accounts.models import User

from .utils import APITestCase, extract_confirmation_key

VERIFY_URL = "/api/auth/browser/v1/auth/email/verify"
RESEND_URL = "/api/auth/browser/v1/auth/email/verify/resend"
RESET_URL = "/api/auth/browser/v1/auth/password/request"


def html_body(message):
    return next(
        (
            content
            for content, content_type in message.alternatives
            if content_type == "text/html"
        ),
        "",
    )



class EmailEnumerationTests(APITestCase):
    def test_duplicate_signup_sends_account_already_exists_without_token(self):
        first = self.signup("Duplicate@Example.COM")
        self.assertEqual(first.status_code, 401)
        self.assertEqual(
            User.objects.filter(email__iexact="duplicate@example.com").count(),
            1,
        )

        mail.outbox.clear()
        cache.clear()
        second = self.signup("duplicate@example.com")

        self.assertEqual(second.status_code, 401)
        self.assertEqual(first.json()["data"], second.json()["data"])
        self.assertEqual(
            User.objects.filter(email__iexact="duplicate@example.com").count(),
            1,
        )
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        html = html_body(message)
        reset_request_url = settings.HEADLESS_FRONTEND_URLS["account_reset_password"]
        self.assertIn("Sua conta já existe", message.subject)
        self.assertIn("Amante Picanha", message.body)
        self.assertIn(reset_request_url, message.body)
        self.assertIn(reset_request_url, html)
        self.assertNotIn("/account/password/reset/key/", message.body)
        self.assertNotIn("/account/password/reset/key/", html)
        self.assertNotIn("/account/verify-email/", message.body)
        self.assertNotIn("/account/verify-email/", html)
        self.assertNotIn("StrongPass-123", message.body)
        self.assertNotIn("StrongPass-123", html)

    def test_duplicate_signup_for_unverified_address_does_not_create_second_user(self):
        self.signup("Unverified@Example.COM")
        mail.outbox.clear()
        cache.clear()

        response = self.signup("unverified@example.com")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            User.objects.filter(email__iexact="unverified@example.com").count(),
            1,
        )
        self.assertEqual(
            EmailAddress.objects.filter(email="unverified@example.com").count(),
            1,
        )
        self.assertFalse(
            EmailAddress.objects.get(email="unverified@example.com").verified
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Sua conta já existe", mail.outbox[0].subject)

    def test_login_resend_is_rate_limited_and_can_be_retried_after_window(self):
        self.signup("Resend@Example.COM")
        mail.outbox.clear()

        limited = self.login("resend@example.com")
        self.assertEqual(limited.status_code, 401)
        self.assertEqual(len(mail.outbox), 0)

        cache.clear()
        resent = self.login("resend@example.com")
        self.assertEqual(resent.status_code, 401)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Reenviamos", mail.outbox[0].body)

        key = extract_confirmation_key(mail.outbox[0])
        confirm = self.post_json(VERIFY_URL, {"key": key})
        self.assertEqual(confirm.status_code, 401)
        self.assertTrue(
            EmailAddress.objects.get(
                user__email="resend@example.com",
                primary=True,
            ).verified
        )

    def test_native_resend_endpoint_is_conflict_in_link_mode(self):
        self.signup("LinkMode@Example.COM")

        response = self.post_json(RESEND_URL, {})

        self.assertEqual(response.status_code, 409)

    def test_unknown_account_message_does_not_contain_reset_key(self):
        response = self.post_json(RESET_URL, {"email": "nobody@example.com"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        html = html_body(message)
        signup_url = settings.HEADLESS_FRONTEND_URLS["account_signup"]
        self.assertEqual(message.to, ["nobody@example.com"])
        self.assertIn("Solicitação de conta", message.subject)
        self.assertIn("Amante Picanha", message.body)
        self.assertIn(signup_url, message.body)
        self.assertIn(signup_url, html)
        self.assertNotIn("/account/password/reset/key/", message.body)
        self.assertNotIn("/account/password/reset/key/", html)
        self.assertNotIn("token", response.content.decode().lower())
