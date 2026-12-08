import json
from datetime import datetime, timedelta
from unittest import mock

from django.core import mail
from django.test import Client

from allauth.account.models import EmailAddress

from accounts.models import User

from .utils import APITestCase, extract_reset_key

RESET_REQUEST_URL = "/api/auth/browser/v1/auth/password/request"
RESET_URL = "/api/auth/browser/v1/auth/password/reset"


class PasswordResetTests(APITestCase):
    def request_reset(self, email):
        return self.post_json(RESET_REQUEST_URL, {"email": email})

    def test_request_is_generic_for_known_unknown_and_inactive(self):
        self.create_user("known@example.com", verified=True)
        self.create_user(
            "inactive@example.com",
            verified=True,
            is_active=False,
        )

        known = self.request_reset("known@example.com")
        unknown = self.request_reset("nobody@example.com")
        inactive = self.request_reset("inactive@example.com")

        self.assertEqual(known.status_code, 200)
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(inactive.status_code, 200)
        self.assertEqual(known.json(), unknown.json())
        self.assertEqual(known.json(), inactive.json())
        self.assertNotIn("token", known.content.decode().lower())

        by_recipient = {message.to[0]: message for message in mail.outbox}
        self.assertIn("Redefina sua senha", by_recipient["known@example.com"].subject)
        self.assertIn(
            "Solicitação de conta",
            by_recipient["nobody@example.com"].subject,
        )
        self.assertIn(
            "Solicitação de conta",
            by_recipient["inactive@example.com"].subject,
        )
        self.assertNotIn(
            "/account/password/reset/key/",
            by_recipient["nobody@example.com"].body,
        )
        self.assertNotIn(
            "/account/password/reset/key/",
            by_recipient["inactive@example.com"].body,
        )

    def test_get_key_does_not_mutate_and_post_resets_without_login(self):
        user = self.create_user("reset@example.com", verified=True)
        request_response = self.request_reset("reset@example.com")
        key = extract_reset_key(mail.outbox[0])
        self.assertNotIn(key, request_response.content.decode())

        preview = self.client.get(
            RESET_URL,
            HTTP_X_PASSWORD_RESET_KEY=key,
        )
        self.assertEqual(preview.status_code, 200)
        self.assertNotIn(key, preview.content.decode())
        self.assertNotIn("NewStrongPass-456", preview.content.decode())
        user.refresh_from_db()
        self.assertTrue(user.check_password("StrongPass-123"))

        reset = self.post_json(
            RESET_URL,
            {"key": key, "password": "NewStrongPass-456"},
        )
        self.assertEqual(reset.status_code, 401)
        self.assertFalse(reset.json()["meta"]["is_authenticated"])
        self.assertNotIn(key, reset.content.decode())
        self.assertNotIn("NewStrongPass-456", reset.content.decode())
        self.assertNotIn("session_token", reset.content.decode())
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewStrongPass-456"))
        self.assertFalse(user.check_password("StrongPass-123"))
        self.assertIsNone(self.client.session.get("_auth_user_id"))
        self.assertEqual(self.client.get("/api/accounts/me/").status_code, 401)

    def test_weak_invalid_and_expired_password_are_rejected(self):
        user = self.create_user("reject@example.com", verified=True)
        self.request_reset("reject@example.com")
        key = extract_reset_key(mail.outbox[0])

        weak = self.post_json(
            RESET_URL,
            {"key": key, "password": "123"},
        )
        self.assertEqual(weak.status_code, 400)
        user.refresh_from_db()
        self.assertTrue(user.check_password("StrongPass-123"))

        invalid = self.post_json(
            RESET_URL,
            {"key": "invalid", "password": "NewStrongPass-456"},
        )
        self.assertEqual(invalid.status_code, 400)
        user.refresh_from_db()
        self.assertTrue(user.check_password("StrongPass-123"))

        expired_at = datetime.now() + timedelta(hours=2)
        with mock.patch(
            "django.contrib.auth.tokens.PasswordResetTokenGenerator._now",
            return_value=expired_at,
        ):
            expired = self.post_json(
                RESET_URL,
                {"key": key, "password": "NewStrongPass-456"},
            )
        self.assertEqual(expired.status_code, 400)
        user.refresh_from_db()
        self.assertTrue(user.check_password("StrongPass-123"))

    def test_reset_requires_csrf_and_does_not_mutate_without_it(self):
        user = self.create_user("csrf-reset@example.com", verified=True)
        self.request_reset("csrf-reset@example.com")
        key = extract_reset_key(mail.outbox[0])
        payload = json.dumps(
            {"key": key, "password": "NewStrongPass-456"}
        )

        for headers in ({}, {"HTTP_X_CSRFTOKEN": "invalid"}):
            with self.subTest(headers=headers):
                response = self.client.post(
                    RESET_URL,
                    data=payload,
                    content_type="application/json",
                    **headers,
                )
                self.assertEqual(response.status_code, 403)
                user.refresh_from_db()
                self.assertTrue(user.check_password("StrongPass-123"))

    def test_old_password_is_rejected_and_new_password_works(self):
        self.create_user("change@example.com", verified=True)
        self.request_reset("change@example.com")
        key = extract_reset_key(mail.outbox[0])
        reset = self.post_json(
            RESET_URL,
            {"key": key, "password": "NewStrongPass-456"},
        )
        self.assertEqual(reset.status_code, 401)

        old = self.login("change@example.com", password="StrongPass-123")
        self.assertEqual(old.status_code, 400)
        new = self.login("change@example.com", password="NewStrongPass-456")
        self.assertEqual(new.status_code, 200)

    def test_reusing_reset_key_after_change_is_rejected(self):
        self.create_user("reuse-reset@example.com", verified=True)
        self.request_reset("reuse-reset@example.com")
        key = extract_reset_key(mail.outbox[0])
        first = self.post_json(
            RESET_URL,
            {"key": key, "password": "NewStrongPass-456"},
        )
        self.assertEqual(first.status_code, 401)

        second = self.post_json(
            RESET_URL,
            {"key": key, "password": "AnotherStrongPass-789"},
        )

        self.assertEqual(second.status_code, 400)
        user = User.objects.get(email="reuse-reset@example.com")
        self.assertTrue(user.check_password("NewStrongPass-456"))
        self.assertFalse(user.check_password("AnotherStrongPass-789"))

    def test_reset_revokes_previous_sessions(self):
        self.create_user("sessions@example.com", verified=True)
        login = self.login("sessions@example.com")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/api/accounts/me/").status_code, 200)

        other = Client(enforce_csrf_checks=True)
        token = other.get(self.csrf_url).json()["csrfToken"]
        request = other.post(
            RESET_REQUEST_URL,
            data=json.dumps({"email": "sessions@example.com"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(request.status_code, 200)
        key = extract_reset_key(mail.outbox[0])
        reset = other.post(
            RESET_URL,
            data=json.dumps(
                {"key": key, "password": "NewStrongPass-456"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=other.get(self.csrf_url).json()["csrfToken"],
        )

        self.assertEqual(reset.status_code, 401)
        self.assertEqual(self.client.get("/api/accounts/me/").status_code, 401)
        self.assertIsNone(other.session.get("_auth_user_id"))
        new_login = other.post(
            self.login_url,
            data=json.dumps(
                {
                    "email": "sessions@example.com",
                    "password": "NewStrongPass-456",
                }
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=other.get(self.csrf_url).json()["csrfToken"],
        )
        self.assertEqual(new_login.status_code, 200)

    def test_reset_preserves_flags_email_and_verification(self):
        user = self.create_user(
            "staff-reset@example.com",
            is_staff=True,
            is_superuser=True,
            verified=True,
        )
        self.request_reset("staff-reset@example.com")
        key = extract_reset_key(mail.outbox[0])
        reset = self.post_json(
            RESET_URL,
            {"key": key, "password": "NewStrongPass-456"},
        )
        self.assertEqual(reset.status_code, 401)

        user.refresh_from_db()
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_active)
        self.assertEqual(user.email, "staff-reset@example.com")
        self.assertTrue(
            EmailAddress.objects.get(
                user=user,
                primary=True,
            ).verified
        )

    def test_inactive_and_unverified_accounts_keep_their_state(self):
        inactive = self.create_user(
            "inactive-key@example.com",
            verified=True,
        )
        self.request_reset("inactive-key@example.com")
        inactive_key = extract_reset_key(mail.outbox[0])
        inactive.is_active = False
        inactive.save(update_fields=["is_active"])

        inactive_reset = self.post_json(
            RESET_URL,
            {"key": inactive_key, "password": "NewStrongPass-456"},
        )
        self.assertEqual(inactive_reset.status_code, 401)
        inactive.refresh_from_db()
        self.assertFalse(inactive.is_active)
        self.assertTrue(inactive.check_password("NewStrongPass-456"))
        self.assertEqual(
            self.login(
                "inactive-key@example.com",
                password="NewStrongPass-456",
            ).status_code,
            401,
        )

        unverified = self.create_user("unverified-reset@example.com")
        self.request_reset("unverified-reset@example.com")
        unverified_key = extract_reset_key(mail.outbox[-1])
        unverified_reset = self.post_json(
            RESET_URL,
            {"key": unverified_key, "password": "NewStrongPass-456"},
        )
        self.assertEqual(unverified_reset.status_code, 401)
        self.assertFalse(
            EmailAddress.objects.get(
                user=unverified,
                primary=True,
            ).verified
        )
        self.assertEqual(
            self.login(
                "unverified-reset@example.com",
                password="NewStrongPass-456",
            ).status_code,
            401,
        )
