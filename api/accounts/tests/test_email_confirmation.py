import json
import time
from unittest import mock

from django.conf import settings
from django.core import mail
from django.test import Client, override_settings

from allauth.account.models import EmailAddress

from accounts.models import User

from .utils import APITestCase, extract_confirmation_key

VERIFY_URL = "/api/auth/browser/v1/auth/email/verify"
SIGNUP_URL = "/api/auth/browser/v1/auth/signup"


class EmailConfirmationTests(APITestCase):
    def test_signup_email_has_localized_text_and_html_and_subject(self):
        response = self.signup("Confirm@Example.COM")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertTrue(message.subject.startswith("[Amante Picanha]"))
        self.assertIn("Confirme seu e-mail", message.subject)
        self.assertIn("3 dias", message.body)
        self.assertIn("Amante Picanha", message.body)
        self.assertIn(
            settings.HEADLESS_FRONTEND_URLS["account_confirm_email"].split("{key}")[0],
            message.body,
        )
        self.assertTrue(
            any(content_type == "text/html" for _, content_type in message.alternatives)
        )
        self.assertNotIn("session_token", response.content.decode())
        self.assertNotIn("activate_url", response.content.decode())

    def test_get_link_does_not_mutate_and_post_confirms_without_login(self):
        self.signup("Flow@Example.COM")
        message = mail.outbox[0]
        key = extract_confirmation_key(message)
        user = User.objects.get(email="flow@example.com")
        email_address = EmailAddress.objects.get(user=user, primary=True)

        preview = self.client.get(
            VERIFY_URL,
            HTTP_X_EMAIL_VERIFICATION_KEY=key,
        )
        self.assertEqual(preview.status_code, 200)
        email_address.refresh_from_db()
        self.assertFalse(email_address.verified)

        confirm = self.post_json(VERIFY_URL, {"key": key})
        self.assertEqual(confirm.status_code, 401)
        self.assertFalse(confirm.json()["meta"]["is_authenticated"])
        email_address.refresh_from_db()
        self.assertTrue(email_address.verified)
        self.assertIsNone(self.client.session.get("_auth_user_id"))
        self.assertEqual(self.client.get("/api/accounts/me/").status_code, 401)

        login = self.login("FLOW@example.com")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/api/accounts/me/").status_code, 200)

    def test_confirmation_works_from_another_browser_without_pending_session(self):
        self.signup("Other@Example.COM")
        key = extract_confirmation_key(mail.outbox[0])

        other = Client(enforce_csrf_checks=True)
        token = other.get(self.csrf_url).json()["csrfToken"]
        confirm = other.post(
            VERIFY_URL,
            data=json.dumps({"key": key}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

        self.assertEqual(confirm.status_code, 401)
        self.assertIsNone(other.session.get("_auth_user_id"))
        self.assertIsNone(self.client.session.get("_auth_user_id"))
        self.assertEqual(
            User.objects.get(email="other@example.com").emailaddress_set.get(
                primary=True
            ).verified,
            True,
        )

        login = other.post(
            self.login_url,
            data=json.dumps(
                {"email": "other@example.com", "password": "StrongPass-123"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=other.get(self.csrf_url).json()["csrfToken"],
        )
        self.assertEqual(login.status_code, 200)

    def test_invalid_and_expired_keys_do_not_verify(self):
        self.signup("Expired@Example.COM")
        key = extract_confirmation_key(mail.outbox[0])

        invalid = self.post_json(VERIFY_URL, {"key": "invalid"})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(
            invalid.json()["errors"][0]["code"],
            "invalid_or_expired_key",
        )

        with mock.patch(
            "django.core.signing.time.time",
            return_value=time.time() + 4 * 24 * 60 * 60,
        ):
            expired = self.post_json(VERIFY_URL, {"key": key})
        self.assertEqual(expired.status_code, 400)
        self.assertEqual(
            expired.json()["errors"][0]["code"],
            "invalid_or_expired_key",
        )
        self.assertFalse(
            EmailAddress.objects.get(
                user__email="expired@example.com",
                primary=True,
            ).verified
        )

    def test_reusing_a_confirmation_key_has_no_extra_effect(self):
        self.signup("Reuse@Example.COM")
        key = extract_confirmation_key(mail.outbox[0])
        first = self.post_json(VERIFY_URL, {"key": key})
        self.assertEqual(first.status_code, 401)
        mailbox_count = len(mail.outbox)
        user_count = User.objects.count()

        second = self.post_json(VERIFY_URL, {"key": key})

        self.assertEqual(second.status_code, 400)
        self.assertEqual(second.json()["errors"][0]["code"], "invalid_or_expired_key")
        self.assertEqual(User.objects.count(), user_count)
        self.assertEqual(len(mail.outbox), mailbox_count)
        self.assertTrue(
            EmailAddress.objects.get(
                user__email="reuse@example.com",
                primary=True,
            ).verified
        )

    def test_key_confirms_only_its_own_address(self):
        self.signup("First@Example.COM")
        first_key = extract_confirmation_key(mail.outbox[0])
        self.signup("Second@Example.COM")

        confirm = self.post_json(VERIFY_URL, {"key": first_key})
        self.assertEqual(confirm.status_code, 401)

        self.assertTrue(
            EmailAddress.objects.get(
                user__email="first@example.com",
                primary=True,
            ).verified
        )
        self.assertFalse(
            EmailAddress.objects.get(
                user__email="second@example.com",
                primary=True,
            ).verified
        )

    def test_confirmation_requires_csrf_and_does_not_mutate_without_it(self):
        self.signup("CsrfConfirm@Example.COM")
        key = extract_confirmation_key(mail.outbox[0])
        payload = json.dumps({"key": key})

        for headers in ({}, {"HTTP_X_CSRFTOKEN": "invalid"}):
            with self.subTest(headers=headers):
                response = self.client.post(
                    VERIFY_URL,
                    data=payload,
                    content_type="application/json",
                    **headers,
                )
                self.assertEqual(response.status_code, 403)
                self.assertFalse(
                    EmailAddress.objects.get(
                        user__email="csrfconfirm@example.com",
                        primary=True,
                    ).verified
                )

    @override_settings(
        ALLOWED_HOSTS=["testserver", "evil.example"],
        CSRF_TRUSTED_ORIGINS=["https://evil.example"],
    )
    def test_link_domain_ignores_host_origin_and_next(self):
        expected_prefix = settings.HEADLESS_FRONTEND_URLS[
            "account_confirm_email"
        ].split("{key}")[0]
        cases = (
            ("host", {"HTTP_HOST": "evil.example"}, ""),
            ("origin", {"HTTP_ORIGIN": "https://evil.example"}, ""),
            ("next", {}, "?next=https://evil.example"),
        )

        for index, (name, headers, query) in enumerate(cases):
            with self.subTest(case=name):
                mail.outbox.clear()
                client = Client(enforce_csrf_checks=True)
                token_host = (
                    {"HTTP_HOST": "evil.example"} if name == "host" else {}
                )
                token = client.get(self.csrf_url, **token_host).json()[
                    "csrfToken"
                ]
                response = client.post(
                    SIGNUP_URL + query,
                    data=json.dumps(
                        {
                            "email": f"link-{index}@example.com",
                            "password": "StrongPass-123",
                        }
                    ),
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=token,
                    **headers,
                )

                self.assertEqual(response.status_code, 401, response.content)
                message = mail.outbox[0]
                html = next(
                    (
                        content
                        for content, content_type in message.alternatives
                        if content_type == "text/html"
                    ),
                    "",
                )
                self.assertIn(expected_prefix, message.body)
                self.assertNotIn("evil.example", message.body)
                self.assertNotIn("evil.example", html)

    def test_forwarded_host_does_not_change_link_domain(self):
        token = self.csrf_token()
        response = self.client.post(
            SIGNUP_URL,
            data=json.dumps(
                {"email": "hostile@example.com", "password": "StrongPass-123"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_X_FORWARDED_HOST="evil.example",
            HTTP_X_FORWARDED_PROTO="http",
        )

        self.assertEqual(response.status_code, 401)
        body = mail.outbox[0].body
        expected_prefix = settings.HEADLESS_FRONTEND_URLS[
            "account_confirm_email"
        ].split("{key}")[0]
        self.assertIn(expected_prefix, body)
        self.assertNotIn("evil.example", body)
