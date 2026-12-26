from datetime import timedelta

from cryptography.fernet import Fernet
from django.contrib import admin
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from shipping.crypto import (
    MelhorEnvioTokenError,
    decrypt_token,
    encrypt_token,
)
from shipping.models import (
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
)

KEY_OLD = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def future(days=30):
    return timezone.now() + timedelta(days=days)


class MelhorEnvioCryptoTests(TestCase):
    def test_multifernet_encrypts_with_primary_and_decrypts_with_any_key(self):
        new_key = Fernet.generate_key().decode()
        plaintext = "fixture-access-token-not-real"
        with override_settings(
            MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[new_key, KEY_OLD]
        ):
            encrypted = encrypt_token(plaintext)
            self.assertNotEqual(encrypted, plaintext)
            self.assertNotIn(plaintext, encrypted)
            self.assertEqual(decrypt_token(encrypted), plaintext)
            with override_settings(
                MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[new_key]
            ):
                self.assertEqual(decrypt_token(encrypted), plaintext)
            with override_settings(
                MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY_OLD]
            ):
                with self.assertRaises(MelhorEnvioTokenError):
                    decrypt_token(encrypted)

    def test_decrypt_failure_never_exposes_ciphertext_or_keys(self):
        ciphertext = "totally-invalid-ciphertext"
        with override_settings(MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY_OLD]):
            with self.assertRaises(MelhorEnvioTokenError) as caught:
                decrypt_token(ciphertext)
            self.assertNotIn(ciphertext, str(caught.exception))
            self.assertNotIn(KEY_OLD, str(caught.exception))

    def test_encrypt_rejects_empty_or_non_string_and_invalid_keys(self):
        with override_settings(MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY_OLD]):
            for value in ("", "   ", None, 123):
                with self.subTest(value=value):
                    with self.assertRaises(MelhorEnvioTokenError):
                        encrypt_token(value)
        with override_settings(MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=["not-a-key"]):
            with self.assertRaises(MelhorEnvioTokenError) as caught:
                encrypt_token("fixture-token")
            self.assertNotIn("not-a-key", str(caught.exception))


class MelhorEnvioModelTests(TestCase):
    def connected_values(self, **overrides):
        values = {
            "environment": "sandbox",
            "status": "connected",
            "external_account_id": "account-fixture-1",
            "account_name": "Conta Teste",
            "account_email": "conta@example.com",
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
            "access_token_ciphertext": "ciphertext-access",
            "refresh_token_ciphertext": "ciphertext-refresh",
            "access_token_expires_at": future(30),
            "refresh_token_expires_at": future(45),
        }
        values.update(overrides)
        return values

    def test_connection_singleton_and_safe_str_repr(self):
        connection = MelhorEnvioConnection.objects.create(
            **self.connected_values()
        )
        self.assertEqual(connection.pk, 1)
        self.assertEqual(connection.status, "connected")
        self.assertEqual(connection.version, 0)
        text = f"{connection!s} {connection!r}"
        self.assertNotIn("ciphertext-access", text)
        self.assertNotIn("ciphertext-refresh", text)
        self.assertNotIn("conta@example.com", text)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioConnection.objects.create()

    def test_connection_constraints_for_disconnected_and_connected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioConnection.objects.create(
                    status="connected",
                    environment="sandbox",
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioConnection.objects.create(
                    status="disconnected",
                    environment="sandbox",
                    access_token_ciphertext="leaked",
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioConnection.objects.create(
                    status="connected",
                    environment="sandbox",
                    access_token_ciphertext="a",
                    refresh_token_ciphertext="r",
                    access_token_expires_at=future(),
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioConnection.objects.create(
                    status="reauthorization_required",
                    environment="sandbox",
                    access_token_ciphertext="a",
                )
        for value in ("invalid", ""):
            with self.subTest(value=value):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        MelhorEnvioConnection.objects.create(
                            status=value, environment="sandbox"
                        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioConnection.objects.create(
                    status="disconnected",
                    environment="staging",
                )

    def test_company_service_relation_defaults_and_unique_ids(self):
        company = MelhorEnvioCompany.objects.create(
            external_id=10,
            name="Transportadora Teste",
            picture_url="https://example.com/logo.png",
        )
        self.assertTrue(company.is_available)
        self.assertIsNotNone(company.first_seen_at)
        self.assertIsNotNone(company.last_seen_at)
        self.assertFalse(company._meta.get_field("external_id").primary_key)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioCompany.objects.create(
                    external_id=10, name="Duplicada"
                )

        service = MelhorEnvioService.objects.create(
            external_id=20,
            company=company,
            name="Serviço Teste",
            type="normal",
            range="interstate",
        )
        self.assertFalse(service.is_enabled)
        self.assertTrue(service.is_available)
        self.assertEqual(service.version, 0)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioService.objects.create(
                    external_id=20,
                    company=company,
                    name="Duplicado",
                )

    def test_admin_exposes_only_safe_fields(self):
        connection_admin = admin.site._registry[MelhorEnvioConnection]
        company_admin = admin.site._registry[MelhorEnvioCompany]
        service_admin = admin.site._registry[MelhorEnvioService]
        self.assertNotIn(
            "access_token_ciphertext", connection_admin.fields
        )
        self.assertNotIn(
            "refresh_token_ciphertext", connection_admin.fields
        )
        self.assertNotIn(
            "access_token_ciphertext", connection_admin.readonly_fields
        )
        for model_admin in (connection_admin, company_admin, service_admin):
            for field in model_admin.fields:
                self.assertNotIn("ciphertext", field)
                self.assertNotIn("secret", field)
                self.assertNotIn(field, {"access_token", "refresh_token"})
