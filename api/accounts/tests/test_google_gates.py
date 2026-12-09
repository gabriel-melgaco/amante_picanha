from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.test import Client, SimpleTestCase, override_settings

from accounts.checks import google_oauth_check
from accounts.google import google_oauth_ready

from .google_utils import (
    CONFIG_URL,
    GOOGLE_CALLBACK,
    GOOGLE_CALLBACK_URL,
    GOOGLE_CLIENT_ID,
    GOOGLE_OVERRIDES,
    PROVIDER_REDIRECT,
    GoogleAPITestCase,
)
from .utils import APITestCase


class GoogleConfigContractTests(SimpleTestCase):
    def test_google_gate_is_closed_by_default(self):
        self.assertFalse(settings.GOOGLE_OAUTH_ENABLED)
        self.assertFalse(settings.ACCOUNTS_API_ENABLED)
        self.assertFalse(google_oauth_ready())
        self.assertIs(settings.SOCIALACCOUNT_EMAIL_AUTHENTICATION, False)
        self.assertIs(settings.SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT, False)
        self.assertIs(settings.SOCIALACCOUNT_LOGIN_ON_GET, False)
        self.assertIs(settings.SOCIALACCOUNT_STORE_TOKENS, False)

    def test_google_config_check_is_closed_without_credentials(self):
        with override_settings(
            GOOGLE_OAUTH_ENABLED=True,
            SOCIALACCOUNT_PROVIDERS={"google": {}},
            GOOGLE_OAUTH_CALLBACK_URL="",
        ):
            ids = {error.id for error in google_oauth_check()}
        self.assertEqual(ids, {"accounts.E006", "accounts.E007", "accounts.E008"})

    @override_settings(**GOOGLE_OVERRIDES)
    def test_google_config_check_accepts_valid_configuration(self):
        self.assertEqual(google_oauth_check(), [])
        self.assertTrue(google_oauth_ready())

    @override_settings(
        **{
            **GOOGLE_OVERRIDES,
            "DEBUG": False,
            "GOOGLE_OAUTH_CALLBACK_URL": "http://api.example.test/api/auth/google/callback/",
        }
    )
    def test_plain_http_callback_is_rejected_outside_debug(self):
        self.assertFalse(google_oauth_ready())
        self.assertEqual(
            {error.id for error in google_oauth_check()},
            {"accounts.E008"},
        )

    @override_settings(
        **{
            **GOOGLE_OVERRIDES,
            "GOOGLE_OAUTH_CALLBACK_URL": "https://api.example.test/wrong/callback/",
        }
    )
    def test_callback_path_is_fixed(self):
        self.assertFalse(google_oauth_ready())
        self.assertEqual(
            {error.id for error in google_oauth_check()},
            {"accounts.E008"},
        )


@override_settings(**{**GOOGLE_OVERRIDES, "GOOGLE_OAUTH_ENABLED": False})
class GoogleDisabledTests(APITestCase):
    def test_public_config_reports_disabled(self):
        response = self.client.get(CONFIG_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"google_oauth_enabled": False})
        self.assert_no_store(response)

    def test_google_paths_are_closed_without_mutation(self):
        token = self.csrf_token()
        redirect = self.client.post(
            PROVIDER_REDIRECT,
            data={
                "provider": "google",
                "process": "login",
                "callback_url": "/account/google/return/login",
                "csrfmiddlewaretoken": token,
            },
        )
        self.assertEqual(redirect.status_code, 503)
        self.assertEqual(redirect.json()["code"], "google_oauth_disabled")

        callback = self.client.get(GOOGLE_CALLBACK, {"code": "x", "state": "y"})
        self.assertEqual(callback.status_code, 503)
        self.assertEqual(callback.json()["code"], "google_oauth_disabled")

        for path in (
            "/api/auth/browser/v1/auth/provider/token",
            "/api/auth/browser/v1/auth/provider/signup",
            "/api/auth/browser/v1/account/providers",
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()["code"], "socialaccount_flow_disabled")

        self.assertEqual(self.client.session.get("_auth_user_id"), None)


class GoogleGateTests(GoogleAPITestCase):
    def test_public_config_and_link_endpoint_are_safe(self):
        config = self.client.get(CONFIG_URL)
        self.assertEqual(config.status_code, 200)
        self.assertEqual(config.json(), {"google_oauth_enabled": True})
        self.assert_no_store(config)

        link = self.client.get("/api/accounts/google/")
        self.assertEqual(link.status_code, 401)
        self.assertEqual(link.json()["code"], "authentication_required")

    def test_start_is_post_csrf_and_redirects_to_google(self):
        token = self.csrf_token()
        response = self.client.post(
            PROVIDER_REDIRECT,
            data={
                "provider": "google",
                "process": "login",
                "callback_url": "/account/google/return/login",
                "csrfmiddlewaretoken": token,
            },
        )

        self.assertEqual(response.status_code, 302)
        location = response["Location"]
        self.assertTrue(location.startswith("https://accounts.google.com/"))
        query = parse_qs(urlparse(location).query)
        self.assertEqual(query["client_id"], [GOOGLE_CLIENT_ID])
        self.assertEqual(query["redirect_uri"], [GOOGLE_CALLBACK_URL])
        self.assertIn("openid", query["scope"][0].split())
        self.assertIn("email", query["scope"][0].split())
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertTrue(query["state"][0])
        self.assertNotIn("client_secret", location)

    def test_start_without_csrf_fails_without_state(self):
        response = self.client.post(
            PROVIDER_REDIRECT,
            data={
                "provider": "google",
                "process": "login",
                "callback_url": "/account/google/return/login",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("socialaccount_states", self.client.session)

    def test_get_cannot_start_login(self):
        response = self.client.get(PROVIDER_REDIRECT)
        self.assertEqual(response.status_code, 405)

    @override_settings(
        **{**GOOGLE_OVERRIDES, "ALLOWED_HOSTS": ["testserver"]}
    )
    def test_absolute_callback_uses_configured_frontend_not_request_host(self):
        token = self.csrf_token()
        response = self.client.post(
            PROVIDER_REDIRECT,
            data={
                "provider": "google",
                "process": "login",
                "callback_url": "https://app.example.test/account/google/return/login",
                "csrfmiddlewaretoken": token,
            },
            HTTP_HOST="testserver",
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://accounts.google.com/"))

    def test_callback_url_outside_allowlist_is_refused(self):
        token = self.csrf_token()
        for callback_url in (
            "https://evil.example/account/google/return/login",
            "https://app.example.test/account/other",
            "/account/other",
            "https://app.example.test/account/google/return/login?next=https://evil.example",
        ):
            response = self.client.post(
                PROVIDER_REDIRECT,
                data={
                    "provider": "google",
                    "process": "login",
                    "callback_url": callback_url,
                    "csrfmiddlewaretoken": token,
                },
            )
            self.assertEqual(response.status_code, 302, callback_url)
            self.assertFalse(
                response["Location"].startswith("https://accounts.google.com/"),
                callback_url,
            )
            self.assertNotIn("socialaccount_states", self.client.session)
            token = self.csrf_token()

    def test_native_token_signup_and_disconnect_paths_stay_blocked(self):
        for path, method in (
            ("/api/auth/browser/v1/auth/provider/token", "post"),
            ("/api/auth/browser/v1/auth/provider/signup", "post"),
            ("/api/auth/browser/v1/account/providers", "delete"),
        ):
            response = getattr(self.client, method)(path)
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()["code"], "socialaccount_flow_disabled")

    def test_unknown_google_paths_are_blocked(self):
        client = Client(enforce_csrf_checks=True)
        for path in (
            "/api/auth/google/login/",
            "/api/auth/google/login/token/",
        ):
            response = client.get(path)
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()["code"], "socialaccount_flow_disabled")
