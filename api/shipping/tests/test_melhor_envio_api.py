import json
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from accounts.tests.utils import APITestCase
from shipping.crypto import encrypt_token
from shipping.melhor_envio import AccountInfo, CompanyInfo, ServiceInfo, TokenSet
from shipping.melhor_envio_services import OAUTH_SESSION_KEY
from shipping.models import (
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
)

KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
REDIRECT = (
    "http://localhost:8000/api/management/shipping/"
    "melhor-envio/callback/"
)
CONNECTION_URL = "/api/management/shipping/melhor-envio/connection/"
AUTHORIZE_URL = "/api/management/shipping/melhor-envio/authorize/"
CALLBACK_URL = "/api/management/shipping/melhor-envio/callback/"
DISCONNECT_URL = "/api/management/shipping/melhor-envio/disconnect/"
SYNC_URL = "/api/management/shipping/melhor-envio/sync/"
SERVICES_URL = "/api/management/shipping/melhor-envio/services/"


def service_url(service_id):
    return f"{SERVICES_URL}{service_id}/"


class FakeOAuthClient:
    def __init__(self, config):
        self.config = config

    def authorization_url(self, state):
        return f"https://sandbox.melhorenvio.com.br/oauth/authorize?state={state}"

    def exchange_code(self, code):
        return TokenSet(
            access_token="fixture-callback-access-token",
            refresh_token="fixture-callback-refresh-token",
            expires_in=30 * 24 * 3600,
            refresh_expires_in=45 * 24 * 3600,
            scopes=(
                "users-read",
                "shipping-companies",
                "shipping-calculate",
                "cart-write",
                "shipping-checkout",
                "shipping-generate",
                "shipping-print",
                "shipping-tracking",
            ),
        )

    def get_me(self, token):
        return AccountInfo("account-api", "Conta API", "api@example.com")


class FakeSyncClient:
    def __init__(self, config):
        pass

    def get_me(self, token):
        return AccountInfo("account-api", "Conta API", "api@example.com")

    def list_companies(self, token):
        return [
            CompanyInfo(1, "Correios", "https://example.com/c.png"),
            CompanyInfo(2, "Jadlog", None),
        ]

    def list_services(self, token):
        return [
            ServiceInfo(10, "PAC", 1, "normal", "interstate"),
            ServiceInfo(20, ".Package", 2, "normal", "interstate"),
        ]


@override_settings(
    MELHOR_ENVIO_ENABLED=True,
    MELHOR_ENVIO_ENVIRONMENT="sandbox",
    MELHOR_ENVIO_CLIENT_ID="client-api-id",
    MELHOR_ENVIO_CLIENT_SECRET="client-api-secret-must-not-leak",
    MELHOR_ENVIO_REDIRECT_URI=REDIRECT,
    MELHOR_ENVIO_USER_AGENT="Amante Picanha (suporte@example.com)",
    MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY],
    MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS=2.0,
    MELHOR_ENVIO_READ_TIMEOUT_SECONDS=5.0,
)
class MelhorEnvioAPITests(APITestCase):
    def make_admin(self):
        user = self.create_user("admin-melhor@example.com", verified=True)
        self.grant_admin(user)
        self.client.force_login(user)
        return user

    def assert_private(self, response):
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])

    def assert_contains_no_secrets(self, response):
        text = response.content.decode("utf-8", errors="replace")
        for marker in (
            "client-api-secret-must-not-leak",
            "fixture-callback-access-token",
            "fixture-callback-refresh-token",
            "access_token_ciphertext",
            "refresh_token_ciphertext",
            "client_secret",
        ):
            self.assertNotIn(marker, text)

    def csrf_post(self, path, payload=None, token=None):
        if token is None:
            token = self.csrf_token()
        kwargs = {"HTTP_X_CSRFTOKEN": token}
        if payload is not None:
            kwargs["data"] = json.dumps(payload)
            kwargs["content_type"] = "application/json"
        return self.client.post(path, **kwargs)

    def csrf_patch(self, path, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.patch(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def connected(self, **overrides):
        now = timezone.now()
        values = {
            "environment": "sandbox",
            "status": "connected",
            "external_account_id": "account-api",
            "account_name": "Conta API",
            "account_email": "api@example.com",
            "granted_scopes": [
                "users-read",
                "shipping-companies",
                "shipping-calculate",
                "cart-write",
                "shipping-checkout",
                "shipping-generate",
                "shipping-print",
                "shipping-tracking",
            ],
            "access_token_ciphertext": encrypt_token(
                "fixture-api-access-token"
            ),
            "refresh_token_ciphertext": encrypt_token(
                "fixture-api-refresh-token"
            ),
            "access_token_expires_at": now + timedelta(days=10),
            "refresh_token_expires_at": now + timedelta(days=30),
            "connected_at": now - timedelta(days=1),
        }
        values.update(overrides)
        return MelhorEnvioConnection.objects.create(**values)

    def test_admin_grant_and_csrf_required(self):
        token = self.csrf_token()
        for method, url in (
            ("get", CONNECTION_URL),
            ("get", CALLBACK_URL),
            ("get", SERVICES_URL),
        ):
            with self.subTest(url=url, method=method):
                response = getattr(self.client, method)(url)
                self.assertEqual(response.status_code, 401)
        for url in (AUTHORIZE_URL, SYNC_URL):
            with self.subTest(url=url):
                response = self.csrf_post(url, token=token)
                self.assertEqual(response.status_code, 401)

        self.assertEqual(
            self.client.post(AUTHORIZE_URL).json()["code"], "csrf_failed"
        )

        plain = self.create_user("plain-melhor@example.com", verified=True)
        self.client.force_login(plain)
        response = self.client.get(CONNECTION_URL)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

        staff = self.create_user(
            "staff-melhor@example.com", verified=True, is_staff=True
        )
        self.client.force_login(staff)
        self.assertEqual(self.client.get(CONNECTION_URL).status_code, 403)
        self.assertEqual(
            self.client.get(CALLBACK_URL, {"code": "x", "state": "y"}).status_code,
            403,
        )

        self.make_admin()
        token = self.csrf_token()
        response = self.client.post(AUTHORIZE_URL)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
        self.assertEqual(self.client.post(SYNC_URL).status_code, 403)
        self.assertEqual(
            self.client.post(
                DISCONNECT_URL, data="{}", content_type="application/json"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.csrf_post(SYNC_URL, token=token).status_code, 409
        )

    def test_connection_get_disabled_and_unconfigured_are_fail_closed(self):
        self.make_admin()
        with override_settings(MELHOR_ENVIO_ENABLED=False):
            response = self.client.get(CONNECTION_URL)
            self.assertEqual(response.status_code, 200)
            self.assert_private(response)
            connection = response.json()["connection"]
            self.assertFalse(connection["enabled"])
            self.assertFalse(connection["configured"])
            self.assertEqual(connection["status"], "disconnected")
            self.assertEqual(connection["version"], 0)
            self.assertIsNone(connection["account"])
            self.assert_contains_no_secrets(response)
            self.assertEqual(
                self.csrf_post(AUTHORIZE_URL).json()["code"],
                "melhor_envio_disabled",
            )
            self.assertEqual(self.csrf_post(SYNC_URL).status_code, 503)

        with override_settings(MELHOR_ENVIO_ENABLED=True, MELHOR_ENVIO_CLIENT_ID=""):
            response = self.client.get(CONNECTION_URL)
            connection = response.json()["connection"]
            self.assertTrue(connection["enabled"])
            self.assertFalse(connection["configured"])
            self.assertEqual(
                self.csrf_post(AUTHORIZE_URL).json()["code"],
                "melhor_envio_not_configured",
            )

    def test_authorize_and_callback_flow_only_redirects_to_fixed_frontend_url(self):
        user = self.make_admin()
        token = self.csrf_token()
        response = self.csrf_post(AUTHORIZE_URL, token=token)
        self.assertEqual(response.status_code, 200)
        self.assert_private(response)
        url = response.json()["authorization_url"]
        self.assertTrue(url.startswith("https://sandbox.melhorenvio.com.br/oauth/authorize?"))
        self.assertIn("response_type=code", url)
        self.assertIn("client-api-id", url)
        self.assertNotIn("client-api-secret", url)
        session = self.client.session
        record = session[OAUTH_SESSION_KEY]
        self.assertEqual(record["user_id"], user.pk)
        state = record["state"]

        response = self.client.get(CALLBACK_URL, {"code": "auth-code-fixture"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"],
            "/management/shipping?melhor_envio=oauth_state_invalid",
        )
        # Missing state still consumes the pending state; replay is rejected.
        self.assertEqual(
            self.client.get(CALLBACK_URL, {"code": "x", "state": state})["Location"],
            "/management/shipping?melhor_envio=oauth_state_invalid",
        )

        self.csrf_post(AUTHORIZE_URL, token=token)
        state = self.client.session[OAUTH_SESSION_KEY]["state"]
        FakeOAuthClient.received_code = None
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeOAuthClient,
        ):
            response = self.client.get(CALLBACK_URL, {
                "code": "auth-code-fixture",
                "state": state,
            })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], "/management/shipping?melhor_envio=connected"
        )
        self.assertNotIn("auth-code-fixture", response["Location"])
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")
        self.assertEqual(connection.account_name, "Conta API")
        self.assertEqual(connection.version, 0)
        self.assertNotIn("fixture-callback-access-token", connection.access_token_ciphertext)

        connection_response = self.client.get(CONNECTION_URL)
        self.assertEqual(connection_response.status_code, 200)
        self.assert_private(connection_response)
        payload = connection_response.json()["connection"]
        self.assertTrue(payload["enabled"])
        self.assertTrue(payload["configured"])
        self.assertEqual(payload["environment"], "sandbox")
        self.assertEqual(payload["status"], "connected")
        self.assertEqual(payload["account"], {
            "id": "account-api",
            "name": "Conta API",
            "email": "api@example.com",
        })
        self.assertEqual(
            payload["granted_scopes"],
            [
                "users-read",
                "shipping-companies",
                "shipping-calculate",
                "cart-write",
                "shipping-checkout",
                "shipping-generate",
                "shipping-print",
                "shipping-tracking",
            ],
        )
        self.assertEqual(payload["version"], 0)
        self.assert_contains_no_secrets(connection_response)

        # Already connected refuses a new authorization without overwriting.
        conflict = self.csrf_post(AUTHORIZE_URL, token=token)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["code"], "melhor_envio_already_connected")

    def test_old_scope_connection_shows_reauthorization_and_authorize_asks_new_scopes(self):
        self.make_admin()
        self.connected(granted_scopes=[
            "users-read", "shipping-companies", "shipping-calculate"
        ])
        response = self.client.get(CONNECTION_URL)
        self.assertEqual(response.status_code, 200)
        connection = response.json()["connection"]
        self.assertEqual(connection["status"], "reauthorization_required")
        self.assertEqual(
            connection["last_error_code"],
            "melhor_envio_reauthorization_required",
        )
        self.assert_contains_no_secrets(response)

        token = self.csrf_token()
        response = self.csrf_post(AUTHORIZE_URL, token=token)
        self.assertEqual(response.status_code, 200)
        url = response.json()["authorization_url"]
        for scope in (
            "cart-write",
            "shipping-checkout",
            "shipping-generate",
            "shipping-print",
            "shipping-tracking",
        ):
            self.assertIn(scope, url)
        self.assertNotIn("client-api-secret", url)
        self.assert_contains_no_secrets(response)

    def test_callback_denied_provider_error_and_anonymous_are_safe(self):
        user = self.make_admin()
        token = self.csrf_token()
        self.csrf_post(AUTHORIZE_URL, token=token)
        state = self.client.session[OAUTH_SESSION_KEY]["state"]
        response = self.client.get(CALLBACK_URL, {
            "error": "access_denied",
            "error_description": "do-not-reflect-me",
            "state": state,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], "/management/shipping?melhor_envio=oauth_denied"
        )
        self.assertNotIn("do-not-reflect-me", response["Location"])

        self.csrf_post(AUTHORIZE_URL, token=token)
        state = self.client.session[OAUTH_SESSION_KEY]["state"]

        class FailingClient(FakeOAuthClient):
            def exchange_code(self, code):
                from shipping.melhor_envio import MelhorEnvioTimeout
                raise MelhorEnvioTimeout("raw provider detail")

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient", FailingClient
        ):
            response = self.client.get(CALLBACK_URL, {
                "code": "code", "state": state,
            })
        self.assertEqual(
            response["Location"],
            "/management/shipping?melhor_envio=provider_timeout",
        )

        self.client.logout()
        self.assertEqual(
            self.client.get(CALLBACK_URL, {"code": "x", "state": "y"}).status_code,
            401,
        )

    def test_callback_requires_admin_grant(self):
        plain = self.create_user("plain-cb@example.com", verified=True)
        self.client.force_login(plain)
        response = self.client.get(CALLBACK_URL, {"code": "x", "state": "y"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_services_list_sync_and_patch_contract(self):
        self.make_admin()
        token = self.csrf_token()
        self.connected()
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeSyncClient):
            response = self.csrf_post(SYNC_URL, token=token)
        self.assertEqual(response.status_code, 200)
        self.assert_private(response)
        body = response.json()
        self.assertEqual(set(body), {"connection", "services"})
        self.assertEqual(body["connection"]["status"], "connected")
        self.assertIsNotNone(body["connection"]["last_sync_at"])
        self.assertEqual(len(body["services"]), 2)
        self.assert_contains_no_secrets(response)
        service = body["services"][0]
        self.assertEqual(
            set(service),
            {
                "id",
                "external_id",
                "name",
                "type",
                "range",
                "is_available",
                "is_enabled",
                "version",
                "company",
                "first_seen_at",
                "last_seen_at",
                "updated_at",
            },
        )
        self.assertEqual(
            set(service["company"]),
            {"id", "external_id", "name", "picture", "is_available"},
        )
        self.assertFalse(service["is_enabled"])
        self.assertEqual(service["company"]["external_id"], 1)
        self.assertEqual(service["company"]["picture"], "https://example.com/c.png")

        listed = self.client.get(SERVICES_URL)
        self.assertEqual(listed.status_code, 200)
        self.assert_private(listed)
        self.assertEqual(len(listed.json()["services"]), 2)
        self.assert_contains_no_secrets(listed)

        detail_url = service_url(service["id"])
        # Missing CSRF fails.
        no_csrf = self.client.patch(
            detail_url,
            data=json.dumps({"is_enabled": True, "expected_version": 0}),
            content_type="application/json",
        )
        self.assertEqual(no_csrf.status_code, 403)
        # Wrong content type.
        wrong_ct = self.client.patch(
            detail_url,
            data=json.dumps({"is_enabled": True, "expected_version": 0}),
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(wrong_ct.status_code, 415)
        # Validation and unknown field.
        for payload, field in (
            ({"is_enabled": True}, "expected_version"),
            ({"expected_version": 0}, "is_enabled"),
            ({"is_enabled": "yes", "expected_version": 0}, "is_enabled"),
            ({"is_enabled": True, "expected_version": 0, "extra": 1}, "non_field_errors"),
        ):
            with self.subTest(field=field, payload=payload):
                res = self.client.patch(
                    detail_url,
                    data=json.dumps(payload),
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=token,
                )
                self.assertEqual(res.status_code, 400)
                self.assertIn(field, res.json()["fields"])

        patched = self.client.patch(
            detail_url,
            data=json.dumps({"is_enabled": True, "expected_version": 0}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(patched.status_code, 200)
        self.assertTrue(patched.json()["service"]["is_enabled"])
        self.assertEqual(patched.json()["service"]["version"], 1)
        self.assert_contains_no_secrets(patched)

        stale = self.client.patch(
            detail_url,
            data=json.dumps({"is_enabled": False, "expected_version": 0}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "melhor_envio_version_conflict")

        MelhorEnvioService.objects.filter(pk=service["id"]).update(is_available=False)
        unavailable = self.client.patch(
            detail_url,
            data=json.dumps({"is_enabled": True, "expected_version": 1}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(unavailable.status_code, 409)
        self.assertEqual(
            unavailable.json()["code"], "melhor_envio_service_unavailable"
        )

        missing = self.client.patch(
            service_url(99999),
            data=json.dumps({"is_enabled": True, "expected_version": 0}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "melhor_envio_service_not_found")


    def test_optional_empty_json_endpoints_accept_empty_text_plain_body(self):
        self.make_admin()
        token = self.csrf_token()
        # WSGI servers such as Django's runserver report a missing Content-Type
        # header as text/plain even when the body is empty.
        response = self.client.post(
            AUTHORIZE_URL,
            data="",
            content_type="text/plain",
            CONTENT_TYPE="text/plain",
            CONTENT_LENGTH="0",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.json()["authorization_url"].startswith(
                "https://sandbox.melhorenvio.com.br/oauth/authorize?"
            )
        )

        wrong = self.client.post(
            AUTHORIZE_URL,
            data="x",
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(wrong.status_code, 415)
        self.assertEqual(wrong.json()["code"], "unsupported_media_type")

        self.connected()
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeSyncClient):
            sync = self.client.post(
                SYNC_URL,
                data="",
                content_type="text/plain",
                CONTENT_TYPE="text/plain",
                CONTENT_LENGTH="0",
                HTTP_X_CSRFTOKEN=token,
            )
        self.assertEqual(sync.status_code, 200)
        self.assertEqual(len(sync.json()["services"]), 2)

    def test_sync_provider_failure_is_sanitized_and_records_error_code(self):
        self.make_admin()
        token = self.csrf_token()
        self.connected()

        class TimeoutClient(FakeSyncClient):
            def get_me(self, token):
                from shipping.melhor_envio import MelhorEnvioTimeout
                raise MelhorEnvioTimeout("secret provider body")

        with patch("shipping.melhor_envio_services.MelhorEnvioClient", TimeoutClient):
            response = self.csrf_post(SYNC_URL, token=token)
        self.assertEqual(response.status_code, 504)
        body = response.json()
        self.assertEqual(body["code"], "melhor_envio_provider_timeout")
        self.assertNotIn("secret provider body", response.content.decode())
        self.assert_contains_no_secrets(response)
        connection = self.client.get(CONNECTION_URL).json()["connection"]
        self.assertEqual(connection["status"], "connected")
        self.assertEqual(connection["last_error_code"], "melhor_envio_provider_timeout")

    def test_disconnect_requires_confirmation_clears_secrets_and_keeps_catalog(self):
        self.make_admin()
        self.connected()
        company = MelhorEnvioCompany.objects.create(
            external_id=1, name="Correios", is_available=True
        )
        service = MelhorEnvioService.objects.create(
            external_id=10,
            company=company,
            name="PAC",
            is_available=True,
            is_enabled=True,
        )
        token = self.csrf_token()
        for payload, field in (
            ({"expected_version": 0}, "confirm"),
            ({"confirm": False, "expected_version": 0}, "confirm"),
            ({"confirm": True, "expected_version": 0, "extra": 1}, "non_field_errors"),
        ):
            with self.subTest(payload=payload):
                res = self.csrf_post(DISCONNECT_URL, payload, token=token)
                self.assertEqual(res.status_code, 400)
                self.assertIn(field, res.json()["fields"])

        conflict = self.csrf_post(
            DISCONNECT_URL, {"confirm": True, "expected_version": 5}, token=token
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["code"], "melhor_envio_version_conflict")

        response = self.csrf_post(
            DISCONNECT_URL, {"confirm": True, "expected_version": 0}, token=token
        )
        self.assertEqual(response.status_code, 200)
        self.assert_private(response)
        connection = response.json()["connection"]
        self.assertEqual(connection["status"], "disconnected")
        self.assertEqual(connection["version"], 1)
        self.assertIsNone(connection["account"])
        self.assertEqual(connection["granted_scopes"], [])
        self.assertIsNone(connection["access_token_expires_at"])
        self.assert_contains_no_secrets(response)
        model = MelhorEnvioConnection.objects.get(pk=1)
        self.assertIsNone(model.access_token_ciphertext)
        self.assertIsNone(model.refresh_token_ciphertext)
        self.assertIsNone(model.external_account_id)
        self.assertIsNone(model.account_email)
        company.refresh_from_db()
        service.refresh_from_db()
        self.assertFalse(company.is_available)
        self.assertFalse(service.is_available)
        self.assertTrue(service.is_enabled)
        self.assertEqual(MelhorEnvioCompany.objects.count(), 1)
        self.assertEqual(MelhorEnvioService.objects.count(), 1)

        again = self.csrf_post(
            DISCONNECT_URL, {"confirm": True, "expected_version": 1}, token=token
        )
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["code"], "melhor_envio_not_connected")
