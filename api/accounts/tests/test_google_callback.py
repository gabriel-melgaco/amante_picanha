import time

import requests
from django.test import Client, override_settings

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialToken

from accounts.models import User

from .google_utils import (
    ALT_PRIVATE_PEM,
    GOOGLE_CALLBACK,
    GoogleAPITestCase,
)


def error_code(response):
    location = response.headers.get("Location", "")
    if "error=" not in location:
        return None
    return location.split("error=", 1)[1].split("&", 1)[0]


class GoogleCallbackFailureTests(GoogleAPITestCase):
    def start(self):
        return self.start_google("login")

    def assert_no_identity(self):
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(SocialAccount.objects.count(), 0)
        self.assertEqual(EmailAddress.objects.count(), 0)
        self.assertEqual(SocialToken.objects.count(), 0)

    def test_missing_wrong_expired_and_other_browser_state_fail_closed(self):
        for state in (None, "not-a-real-state"):
            response = self.client.get(GOOGLE_CALLBACK, {"code": "code", **({"state": state} if state else {})})
            self.assertEqual(response.status_code, 302)
            self.assertIsNotNone(error_code(response))
            self.assert_no_identity()
            self.assertIsNone(self.client.session.get("_auth_user_id"))

        _, query = self.start()
        other = Client()
        response = other.get(
            GOOGLE_CALLBACK,
            {"code": "code", "state": query["state"][0]},
        )
        self.assertEqual(response.status_code, 302)
        self.assert_no_identity()
        self.assertIsNone(other.session.get("_auth_user_id"))

        _, query = self.start()
        state_id = query["state"][0]
        session = self.client.session
        states = session["socialaccount_states"]
        state, timestamp, provider = states[state_id]
        states[state_id] = (state, timestamp - 601, provider)
        session["socialaccount_states"] = states
        session.save()
        response = self.google_callback(state_id)
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(error_code(response))
        self.assert_no_identity()

    def test_invalid_code_and_token_exchange_failure_do_not_authenticate(self):
        self.google.token_status = 400
        self.google.token_body = {"error": "invalid_grant"}
        _, query = self.start()
        response = self.google_callback(query["state"][0])
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(error_code(response))
        self.assert_no_identity()

        self.google.token_status = 200
        self.google.token_body = None
        self.google.token_exception = requests.RequestException("offline")
        _, query = self.start()
        response = self.google_callback(query["state"][0])
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(error_code(response))
        self.assert_no_identity()

    def test_invalid_claims_and_bad_signature_do_not_authenticate(self):
        claims = (
            {"iss": "https://evil.example"},
            {"aud": "another-client"},
            {"exp": int(time.time()) - 10},
        )
        for claim in claims:
            with self.subTest(claim=claim):
                self.google.claims = claim
                _, query = self.start()
                response = self.google_callback(query["state"][0])
                self.assertEqual(response.status_code, 302)
                self.assertIsNotNone(error_code(response))
                self.assert_no_identity()

        self.google.claims = {}
        self.google.algorithm = "RS256"
        self.google.signing_key = ALT_PRIVATE_PEM
        _, query = self.start()
        response = self.google_callback(query["state"][0])
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(error_code(response), response.headers)

        self.google.algorithm = "HS256"
        self.google.signing_key = "x" * 64
        _, query = self.start()
        response = self.google_callback(query["state"][0])
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(error_code(response), response.headers)
        self.assert_no_identity()

    def test_cancellation_and_technical_failure_are_distinct(self):
        _, query = self.start()
        cancelled = self.client.get(
            GOOGLE_CALLBACK,
            {"error": "access_denied", "state": query["state"][0]},
        )
        self.assertEqual(cancelled.status_code, 302)
        self.assertEqual(error_code(cancelled), "cancelled")
        self.assert_no_identity()

        _, query = self.start()
        technical = self.client.get(
            GOOGLE_CALLBACK,
            {"error": "server_error", "state": query["state"][0]},
        )
        self.assertEqual(technical.status_code, 302)
        self.assertEqual(error_code(technical), "unknown")
        self.assert_no_identity()

    def test_replayed_callback_does_not_create_a_second_identity(self):
        _, query = self.start()
        state = query["state"][0]
        first = self.google_callback(state)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.count(), 1)

        second = self.google_callback(state)
        self.assertEqual(second.status_code, 302)
        self.assertIsNotNone(error_code(second))
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.count(), 1)

    def test_callback_after_gate_is_disabled_creates_nothing(self):
        _, query = self.start()
        with override_settings(GOOGLE_OAUTH_ENABLED=False):
            response = self.google_callback(query["state"][0])
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "google_oauth_disabled")
        self.assert_no_identity()
        self.assertIsNone(self.client.session.get("_auth_user_id"))

    def test_pkce_verifier_is_sent_to_the_token_endpoint(self):
        _, query = self.start()
        challenge = query["code_challenge"][0]
        response = self.google_callback(query["state"][0])
        self.assertEqual(response.status_code, 302)
        token_request = self.google.token_requests[0]
        self.assertEqual(token_request["data"]["code"], "test-code")
        self.assertIn("code_verifier", token_request["data"])
        self.assertNotEqual(token_request["data"]["code_verifier"], challenge)
        self.assertEqual(token_request["data"]["redirect_uri"], "https://api.example.test/api/auth/google/callback/")
