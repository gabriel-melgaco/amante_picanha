import json
from unittest import mock

import requests
from anymail.exceptions import (
    AnymailDeprecationWarning,
    AnymailRequestsAPIError,
)
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.test import Client, SimpleTestCase, override_settings

from accounts.email import RESEND_EMAIL_BACKEND
from accounts.models import User

from .utils import APITestCase

SECRET = "re_test_secret_value_do_not_leak"
FROM = "Amante Picanha <no-reply@amantepicanha.test>"
TO = "user@example.test"


class FakeResponse:
    def __init__(self, status_code=200, payload=None, reason="OK"):
        self.status_code = status_code
        self.payload = payload if payload is not None else {"id": "email-id"}
        self.reason = reason
        self.headers = {"Content-Type": "application/json"}
        self.text = json.dumps(self.payload)

    def json(self):
        return self.payload


def message():
    email = EmailMultiAlternatives(
        "Confirme seu e-mail",
        "Texto do e-mail",
        FROM,
        [TO],
    )
    email.attach_alternative("<p>Texto do e-mail</p>", "text/html")
    return email


@override_settings(
    EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
    ANYMAIL={"RESEND_API_KEY": SECRET, "REQUESTS_TIMEOUT": 10},
    DEFAULT_FROM_EMAIL=FROM,
)
class EmailTransportTests(SimpleTestCase):
    def test_success_posts_once_with_timeout_and_returns_queued(self):
        response = FakeResponse()
        email = message()

        with mock.patch("requests.Session.request", return_value=response) as request:
            sent = email.send()

        self.assertEqual(sent, 1)
        self.assertEqual(email.anymail_status.status, {"queued"})
        self.assertEqual(request.call_count, 1)
        kwargs = request.call_args.kwargs
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(kwargs["url"], "https://api.resend.com/emails")
        self.assertEqual(kwargs["timeout"], 10)
        self.assertEqual(kwargs["headers"]["Authorization"], f"Bearer {SECRET}")
        payload = json.loads(kwargs["data"])
        self.assertEqual(payload["to"], [TO])
        self.assertEqual(payload["from"], FROM)
        self.assertEqual(payload["subject"], "Confirme seu e-mail")
        self.assertEqual(payload["text"], "Texto do e-mail")
        self.assertIn("<p>Texto do e-mail</p>", payload["html"])

    def test_http_errors_are_not_retried(self):
        for status_code, reason in (
            (401, "Unauthorized"),
            (403, "Forbidden"),
            (429, "Too Many Requests"),
            (500, "Internal Server Error"),
        ):
            with self.subTest(status_code=status_code):
                response = FakeResponse(
                    status_code=status_code,
                    payload={"message": "provider error"},
                    reason=reason,
                )
                with mock.patch(
                    "requests.Session.request",
                    return_value=response,
                ) as request:
                    with self.assertRaises(AnymailRequestsAPIError) as caught:
                        message().send()

                self.assertEqual(request.call_count, 1)
                self.assertEqual(caught.exception.status_code, status_code)
                self.assertNotIn(SECRET, str(caught.exception))

    def test_timeout_and_connection_errors_are_not_retried(self):
        for exception in (
            requests.Timeout("timed out"),
            requests.ConnectionError("connection refused"),
        ):
            with self.subTest(exception=type(exception).__name__):
                with mock.patch(
                    "requests.Session.request",
                    side_effect=exception,
                ) as request:
                    with self.assertRaises(AnymailRequestsAPIError) as caught:
                        message().send()

                self.assertEqual(request.call_count, 1)
                self.assertIsInstance(caught.exception, type(exception))
                self.assertNotIn(SECRET, str(caught.exception))

    def test_fail_silently_returns_zero_without_raising(self):
        response = FakeResponse(status_code=500, payload={"message": "error"})

        with mock.patch("requests.Session.request", return_value=response) as request:
            with self.assertWarns(AnymailDeprecationWarning):
                sent = message().send(fail_silently=True)

        self.assertEqual(sent, 0)
        self.assertEqual(request.call_count, 1)

    def test_api_key_never_appears_in_exception(self):
        response = FakeResponse(status_code=500, payload={"message": "invalid"})

        with mock.patch("requests.Session.request", return_value=response):
            with self.assertRaises(AnymailRequestsAPIError) as caught:
                message().send()

        self.assertNotIn(SECRET, str(caught.exception))
        self.assertNotIn(SECRET, repr(caught.exception))


@override_settings(
    EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
    ANYMAIL={"RESEND_API_KEY": SECRET, "REQUESTS_TIMEOUT": 10},
    DEFAULT_FROM_EMAIL=FROM,
    ACCOUNTS_API_ENABLED=True,
    ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"],
)
class SignupTransportFailureTests(APITestCase):
    def test_signup_transport_failure_keeps_user_pending_and_sanitized(self):
        client = Client(enforce_csrf_checks=True, raise_request_exception=False)
        token = client.get("/api/accounts/csrf/").json()["csrfToken"]
        response = FakeResponse(status_code=500, payload={"message": "invalid"})

        with mock.patch("requests.Session.request", return_value=response) as request:
            signup = client.post(
                "/api/auth/browser/v1/auth/signup",
                data=json.dumps(
                    {
                        "email": "resend-failure@example.com",
                        "password": "StrongPass-123",
                    }
                ),
                content_type="application/json",
                HTTP_X_CSRFTOKEN=token,
            )

        self.assertEqual(signup.status_code, 500)
        self.assertEqual(request.call_count, 1)
        content = signup.content.decode()
        self.assertNotIn(SECRET, content)
        self.assertNotIn("StrongPass-123", content)
        self.assertNotIn("resend-failure@example.com", content)

        user = User.objects.get(email="resend-failure@example.com")
        email_address = user.emailaddress_set.get(primary=True)
        self.assertFalse(email_address.verified)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(mail.outbox, [])
        self.assertIsNone(client.session.get("_auth_user_id"))
        self.assertEqual(client.get("/api/accounts/me/").status_code, 401)
