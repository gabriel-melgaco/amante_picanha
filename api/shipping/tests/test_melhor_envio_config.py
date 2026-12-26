from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from shipping.melhor_envio_config import (
    BASE_URLS,
    REQUIRED_SCOPES,
    get_melhor_envio_runtime,
    load_melhor_envio_settings,
)

TEST_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def valid_env(**overrides):
    values = {
        "MELHOR_ENVIO_ENABLED": "true",
        "MELHOR_ENVIO_ENVIRONMENT": "sandbox",
        "MELHOR_ENVIO_CLIENT_ID": "client-id-test",
        "MELHOR_ENVIO_CLIENT_SECRET": "super-secret-value-must-not-leak",
        "MELHOR_ENVIO_REDIRECT_URI": (
            "http://localhost:8000/api/management/shipping/"
            "melhor-envio/callback/"
        ),
        "MELHOR_ENVIO_USER_AGENT": "Amante Picanha (suporte@example.com)",
        "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": TEST_KEY,
        "MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": "3",
        "MELHOR_ENVIO_READ_TIMEOUT_SECONDS": "12.5",
    }
    values.update(overrides)
    return values


class MelhorEnvioConfigTests(SimpleTestCase):
    def test_disabled_allows_missing_or_invalid_configuration(self):
        for env in (
            {},
            {
                "MELHOR_ENVIO_ENABLED": "false",
                "MELHOR_ENVIO_ENVIRONMENT": "invalid",
                "MELHOR_ENVIO_REDIRECT_URI": "not-a-url",
                "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": "invalid",
            },
        ):
            with self.subTest(env=env):
                parsed = load_melhor_envio_settings(env)
                self.assertFalse(parsed["MELHOR_ENVIO_ENABLED"])
                self.assertEqual(parsed["MELHOR_ENVIO_ENVIRONMENT"], "sandbox")
                self.assertEqual(parsed["MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS"], [])

    def test_enabled_valid_configuration_is_parsed_without_exposing_repr(self):
        parsed = load_melhor_envio_settings(valid_env())
        self.assertTrue(parsed["MELHOR_ENVIO_ENABLED"])
        self.assertEqual(parsed["MELHOR_ENVIO_ENVIRONMENT"], "sandbox")
        self.assertEqual(parsed["MELHOR_ENVIO_CLIENT_ID"], "client-id-test")
        self.assertEqual(parsed["MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS"], [TEST_KEY])
        self.assertEqual(parsed["MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS"], 3.0)
        self.assertEqual(parsed["MELHOR_ENVIO_READ_TIMEOUT_SECONDS"], 12.5)
        self.assertEqual(
            REQUIRED_SCOPES,
            (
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
        self.assertEqual(
            BASE_URLS,
            {
                "sandbox": "https://sandbox.melhorenvio.com.br",
                "production": "https://melhorenvio.com.br",
            },
        )
        self.assertEqual(list(load_melhor_envio_settings(
            valid_env(MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=(
                TEST_KEY + "," + Fernet.generate_key().decode()
            ))
        )["MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS"])[0], TEST_KEY)

        with override_settings(
            MELHOR_ENVIO_ENABLED=True,
            MELHOR_ENVIO_ENVIRONMENT="sandbox",
            MELHOR_ENVIO_CLIENT_ID="client-id-test",
            MELHOR_ENVIO_CLIENT_SECRET="super-secret-value-must-not-leak",
            MELHOR_ENVIO_REDIRECT_URI=(
                "http://localhost:8000/api/management/shipping/"
                "melhor-envio/callback/"
            ),
            MELHOR_ENVIO_USER_AGENT="Amante Picanha (suporte@example.com)",
            MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[TEST_KEY],
            MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS=2.0,
            MELHOR_ENVIO_READ_TIMEOUT_SECONDS=8.0,
        ):
            runtime = get_melhor_envio_runtime()
            self.assertTrue(runtime["enabled"])
            self.assertTrue(runtime["configured"])
            config = runtime["config"]
            self.assertNotIn("super-secret-value", repr(config))
            self.assertNotIn("super-secret-value", str(config))
            self.assertNotIn(TEST_KEY, repr(config))

    def test_enabled_incomplete_or_invalid_fields_fail_closed_without_secret(self):
        secret = "super-secret-value-must-not-leak"
        cases = [
            ({"MELHOR_ENVIO_CLIENT_ID": ""}, "CLIENT_ID"),
            ({"MELHOR_ENVIO_CLIENT_SECRET": ""}, "CLIENT_SECRET"),
            ({"MELHOR_ENVIO_REDIRECT_URI": ""}, "REDIRECT_URI"),
            ({"MELHOR_ENVIO_USER_AGENT": "  "}, "USER_AGENT"),
            ({"MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": ""}, "ENCRYPTION_KEYS"),
            ({"MELHOR_ENVIO_ENVIRONMENT": "staging"}, "ENVIRONMENT"),
            ({"MELHOR_ENVIO_REDIRECT_URI": "/relative"}, "REDIRECT_URI"),
            (
                {"MELHOR_ENVIO_REDIRECT_URI": "https://example.com/cb#frag"},
                "REDIRECT_URI",
            ),
            (
                {
                    "MELHOR_ENVIO_ENVIRONMENT": "production",
                    "MELHOR_ENVIO_REDIRECT_URI": "http://example.com/cb",
                },
                "REDIRECT_URI",
            ),
            (
                {"MELHOR_ENVIO_REDIRECT_URI": "https://u:p@example.com/cb"},
                "REDIRECT_URI",
            ),
            (
                {"MELHOR_ENVIO_REDIRECT_URI": "javascript:alert(1)"},
                "REDIRECT_URI",
            ),
            ({"MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": "0"}, "CONNECT_TIMEOUT"),
            ({"MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": "-1"}, "CONNECT_TIMEOUT"),
            ({"MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": "9999"}, "CONNECT_TIMEOUT"),
            ({"MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": "nan"}, "CONNECT_TIMEOUT"),
            ({"MELHOR_ENVIO_READ_TIMEOUT_SECONDS": "0"}, "READ_TIMEOUT"),
            ({"MELHOR_ENVIO_READ_TIMEOUT_SECONDS": "9999"}, "READ_TIMEOUT"),
            ({"MELHOR_ENVIO_READ_TIMEOUT_SECONDS": "abc"}, "READ_TIMEOUT"),
            ({"MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": "not-a-fernet-key"}, "ENCRYPTION_KEYS"),
            (
                {"MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": TEST_KEY + ",," + TEST_KEY},
                "ENCRYPTION_KEYS",
            ),
            (
                {"MELHOR_ENVIO_USER_AGENT": "bad\nheader"},
                "USER_AGENT",
            ),
            ({"MELHOR_ENVIO_CLIENT_SECRET": "bad\nsecret"}, "CLIENT_SECRET"),
        ]
        for overrides, marker in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ImproperlyConfigured) as caught:
                    load_melhor_envio_settings(valid_env(**overrides))
                message = str(caught.exception)
                self.assertIn(marker, message)
                self.assertNotIn(secret, message)
                self.assertNotIn(TEST_KEY, message)
                self.assertNotIn("not-a-fernet-key", message)

    def test_production_requires_https_and_runtime_invalid_is_not_configured(self):
        parsed = load_melhor_envio_settings(valid_env(
            MELHOR_ENVIO_ENVIRONMENT="production",
            MELHOR_ENVIO_REDIRECT_URI="https://shop.example.com/callback/",
        ))
        self.assertEqual(parsed["MELHOR_ENVIO_ENVIRONMENT"], "production")
        self.assertEqual(load_melhor_envio_settings(valid_env())[
            "MELHOR_ENVIO_REDIRECT_URI"
        ], "http://localhost:8000/api/management/shipping/melhor-envio/callback/")

        with override_settings(MELHOR_ENVIO_ENABLED=True, MELHOR_ENVIO_CLIENT_ID=""):
            runtime = get_melhor_envio_runtime()
            self.assertTrue(runtime["enabled"])
            self.assertFalse(runtime["configured"])
            self.assertIsNone(runtime["config"])

        with override_settings(MELHOR_ENVIO_ENABLED=False):
            runtime = get_melhor_envio_runtime()
            self.assertFalse(runtime["enabled"])
            self.assertFalse(runtime["configured"])
