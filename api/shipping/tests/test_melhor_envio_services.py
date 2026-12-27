from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.db import connection as db_connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from shipping.crypto import decrypt_token
from shipping.melhor_envio import (
    AccountInfo,
    CartShipmentInfo,
    CheckoutShipmentInfo,
    CompanyInfo,
    MelhorEnvioForbidden,
    MelhorEnvioInvalidGrant,
    MelhorEnvioInvalidResponse,
    MelhorEnvioRateLimited,
    MelhorEnvioServerError,
    MelhorEnvioTimeout,
    MelhorEnvioUnauthorized,
    MelhorEnvioUnprocessable,
    PurchaseInfo,
    ServiceInfo,
    TokenSet,
    TrackingInfo,
)
from shipping.melhor_envio_config import OAUTH_STATE_TTL_SECONDS
from shipping.melhor_envio_services import (
    MelhorEnvioDomainError,
    add_melhor_envio_to_cart,
    disconnect_melhor_envio,
    ensure_melhor_envio_quote_scope,
    generate_melhor_envio_labels,
    get_melhor_envio_tracking,
    get_valid_access_token,
    handle_melhor_envio_callback,
    print_melhor_envio_labels,
    purchase_melhor_envio_shipments,
    start_melhor_envio_authorization,
    sync_melhor_envio_catalog,
    update_melhor_envio_service,
    OAUTH_SESSION_KEY,
)
from shipping.models import (
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
)
from shipping.services import ShippingValidationError

KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
REDIRECT = (
    "http://localhost:8000/api/management/shipping/"
    "melhor-envio/callback/"
)
FULL_SCOPES = (
    "users-read",
    "shipping-companies",
    "shipping-calculate",
    "cart-write",
    "shipping-checkout",
    "shipping-generate",
    "shipping-print",
    "shipping-tracking",
)
OLD_SCOPES = ["users-read", "shipping-companies", "shipping-calculate"]


@override_settings(
    MELHOR_ENVIO_ENABLED=True,
    MELHOR_ENVIO_ENVIRONMENT="sandbox",
    MELHOR_ENVIO_CLIENT_ID="client-fixture-id",
    MELHOR_ENVIO_CLIENT_SECRET="client-fixture-secret",
    MELHOR_ENVIO_REDIRECT_URI=REDIRECT,
    MELHOR_ENVIO_USER_AGENT="Amante Picanha (suporte@example.com)",
    MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY],
    MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS=2.0,
    MELHOR_ENVIO_READ_TIMEOUT_SECONDS=5.0,
)
class ServiceTestBase(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        now_patch = patch(
            "shipping.melhor_envio_services._now", side_effect=lambda: self.now
        )
        self.addCleanup(now_patch.stop)
        now_patch.start()

    def make_connection(self, **overrides):
        values = {
            "environment": "sandbox",
            "status": "connected",
            "external_account_id": "account-1",
            "account_name": "Conta",
            "account_email": "conta@example.com",
            "granted_scopes": list(FULL_SCOPES),
            "access_token_ciphertext": self.encrypt("fixture-access-token"),
            "refresh_token_ciphertext": self.encrypt("fixture-refresh-token"),
            "access_token_expires_at": self.now + timedelta(days=10),
            "refresh_token_expires_at": self.now + timedelta(days=30),
            "connected_at": self.now - timedelta(days=1),
        }
        values.update(overrides)
        return MelhorEnvioConnection.objects.create(**values)

    def encrypt(self, value):
        from shipping.crypto import encrypt_token
        return encrypt_token(value)

    def make_user(self):
        from accounts.tests.utils import APITestCase
        # Use a lightweight staff-like object with a pk for session binding.
        class UserStub:
            pk = 7
        return UserStub()

    def token_set(self, **overrides):
        values = {
            "access_token": "fixture-new-access-token",
            "refresh_token": "fixture-new-refresh-token",
            "expires_in": 30 * 24 * 3600,
            "refresh_expires_in": 45 * 24 * 3600,
            "scopes": FULL_SCOPES,
        }
        values.update(overrides)
        return TokenSet(**values)


class OAuthServiceTests(ServiceTestBase):
    def setUp(self):
        super().setUp()
        self.session = {}

    def test_authorization_creates_state_in_session_and_url(self):
        user = self.make_user()
        url = start_melhor_envio_authorization(user, self.session)
        record = self.session[OAUTH_SESSION_KEY]
        self.assertEqual(set(record), {"state", "issued_at", "user_id"})
        self.assertEqual(record["user_id"], user.pk)
        self.assertGreaterEqual(len(record["state"]), 32)
        self.assertIn(record["state"], url)
        self.assertIn(
            "scope=users-read+shipping-companies+shipping-calculate"
            "+cart-write+shipping-checkout+shipping-generate"
            "+shipping-print+shipping-tracking",
            url,
        )
        self.assertIn("client-fixture-id", url)
        self.assertNotIn("client-fixture-secret", url)
        self.assertNotIn("fixture-access-token", url)

    def test_authorization_refuses_when_already_connected(self):
        self.make_connection()
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            start_melhor_envio_authorization(self.make_user(), self.session)
        self.assertEqual(caught.exception.code, "melhor_envio_already_connected")
        self.assertNotIn(OAUTH_SESSION_KEY, self.session)

    def test_state_validation_rejects_missing_wrong_user_expired_and_replay(self):
        user = self.make_user()
        other = type("Other", (), {"pk": 8})()

        result = handle_melhor_envio_callback(
            user, self.session, {"code": "code-1"}
        )
        self.assertEqual(result, "oauth_state_invalid")

        start_melhor_envio_authorization(user, self.session)
        result = handle_melhor_envio_callback(
            user, self.session, {"code": "code-1", "state": "wrong-state"}
        )
        self.assertEqual(result, "oauth_state_invalid")
        self.assertNotIn(OAUTH_SESSION_KEY, self.session)

        start_melhor_envio_authorization(user, self.session)
        state = self.session[OAUTH_SESSION_KEY]["state"]
        result = handle_melhor_envio_callback(
            other, self.session, {"code": "code-1", "state": state}
        )
        self.assertEqual(result, "oauth_state_invalid")
        self.assertNotIn(OAUTH_SESSION_KEY, self.session)

        start_melhor_envio_authorization(user, self.session)
        self.session[OAUTH_SESSION_KEY]["issued_at"] = (
            int(self.now.timestamp()) - OAUTH_STATE_TTL_SECONDS - 1
        )
        state = self.session[OAUTH_SESSION_KEY]["state"]
        result = handle_melhor_envio_callback(
            user, self.session, {"code": "code-1", "state": state}
        )
        self.assertEqual(result, "oauth_state_invalid")
        self.assertNotIn(OAUTH_SESSION_KEY, self.session)

        start_melhor_envio_authorization(user, self.session)
        state = self.session[OAUTH_SESSION_KEY]["state"]
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeOAuthClient,
        ):
            first = handle_melhor_envio_callback(
                user, self.session, {"code": "code-1", "state": state}
            )
        second = handle_melhor_envio_callback(
            user, self.session, {"code": "code-1", "state": state}
        )
        self.assertEqual(first, "connected")
        self.assertEqual(second, "oauth_state_invalid")

    def test_successful_callback_encrypts_tokens_and_persists_account(self):
        user = self.make_user()
        start_melhor_envio_authorization(user, self.session)
        state = self.session[OAUTH_SESSION_KEY]["state"]
        FakeOAuthClient.last_instance = None
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeOAuthClient,
        ):
            result = handle_melhor_envio_callback(
                user, self.session, {"code": "code-1", "state": state}
            )
        self.assertEqual(result, "connected")
        self.assertNotIn(OAUTH_SESSION_KEY, self.session)
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")
        self.assertEqual(connection.environment, "sandbox")
        self.assertEqual(connection.external_account_id, "account-1")
        self.assertEqual(connection.account_name, "Conta Teste")
        self.assertEqual(connection.account_email, "conta@example.com")
        self.assertEqual(
            connection.granted_scopes, list(FULL_SCOPES)
        )
        self.assertNotEqual(
            connection.access_token_ciphertext, "fixture-access-token"
        )
        self.assertNotIn("fixture-access-token", connection.access_token_ciphertext)
        self.assertEqual(
            decrypt_token(connection.access_token_ciphertext),
            "fixture-access-token",
        )
        self.assertEqual(
            decrypt_token(connection.refresh_token_ciphertext),
            "fixture-refresh-token",
        )
        self.assertEqual(
            connection.access_token_expires_at,
            self.now + timedelta(seconds=30 * 24 * 3600),
        )
        self.assertEqual(
            connection.refresh_token_expires_at,
            self.now + timedelta(seconds=45 * 24 * 3600),
        )
        self.assertEqual(connection.version, 0)
        self.assertEqual(FakeOAuthClient.last_instance.exchanged_code, "code-1")

    def test_provider_error_and_scope_failure_do_not_leak_or_destroy_previous(self):
        user = self.make_user()

        def seed_state():
            state = "state-fixture-1234567890abcdef"
            self.session[OAUTH_SESSION_KEY] = {
                "state": state,
                "issued_at": int(self.now.timestamp()),
                "user_id": user.pk,
            }
            return state

        self.make_connection()
        original_access = MelhorEnvioConnection.objects.get(pk=1).access_token_ciphertext
        state = seed_state()
        # Direct callback with a valid state for an already connected account
        # must not overwrite credentials.
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeOAuthClient,
        ):
            result = handle_melhor_envio_callback(
                user, self.session, {"code": "code-1", "state": state}
            )
        self.assertEqual(result, "already_connected")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.access_token_ciphertext, original_access)

        # Failed exchange keeps an existing connection intact.
        state = seed_state()
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeFailingOAuthClient,
        ):
            result = handle_melhor_envio_callback(
                user, self.session, {"code": "code-1", "state": state}
            )
        self.assertEqual(result, "provider_timeout")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.access_token_ciphertext, original_access)
        self.assertEqual(connection.status, "connected")

        # Insufficient scopes mark reauthorization_required when no connection exists.
        MelhorEnvioConnection.objects.all().delete()
        state = seed_state()
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeScopeLimitedClient,
        ):
            result = handle_melhor_envio_callback(
                user, self.session, {"code": "code-1", "state": state}
            )
        self.assertEqual(result, "reauthorization_required")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)
        self.assertEqual(connection.last_error_code, "melhor_envio_reauthorization_required")

        # OAuth denial only redirects with an enumerated code.
        MelhorEnvioConnection.objects.all().delete()
        state = seed_state()
        result = handle_melhor_envio_callback(
            user,
            self.session,
            {"error": "access_denied", "error_description": "secret detail", "state": state},
        )
        self.assertEqual(result, "oauth_denied")


class FakeOAuthClient:
    instances = []
    last_instance = None

    def __init__(self, config):
        self.config = config
        self.exchanged_code = None
        FakeOAuthClient.instances.append(self)
        FakeOAuthClient.last_instance = self

    def authorization_url(self, state):
        return f"https://sandbox.melhorenvio.com.br/oauth/authorize?state={state}"

    def exchange_code(self, code):
        self.exchanged_code = code
        return TokenSet(
            access_token="fixture-access-token",
            refresh_token="fixture-refresh-token",
            expires_in=30 * 24 * 3600,
            refresh_expires_in=45 * 24 * 3600,
            scopes=FULL_SCOPES,
        )

    def get_me(self, token):
        if token != "fixture-access-token":
            raise MelhorEnvioUnauthorized("no")
        return AccountInfo(
            external_id="account-1",
            name="Conta Teste",
            email="conta@example.com",
        )


class FakeFailingOAuthClient(FakeOAuthClient):
    def exchange_code(self, code):
        raise MelhorEnvioTimeout("raw timeout")


class FakeScopeLimitedClient(FakeOAuthClient):
    def exchange_code(self, code):
        return TokenSet(
            access_token="fixture-access-token",
            refresh_token="fixture-refresh-token",
            expires_in=30 * 24 * 3600,
            refresh_expires_in=45 * 24 * 3600,
            scopes=("users-read",),
        )


class TokenRefreshTests(ServiceTestBase):
    def test_returns_valid_token_without_refresh_when_far_from_expiry(self):
        self.make_connection()
        with patch("shipping.melhor_envio_services.MelhorEnvioClient") as fake:
            token = get_valid_access_token()
        self.assertEqual(token, "fixture-access-token")
        fake.assert_not_called()

    def test_proactive_refresh_updates_encrypted_tokens_and_timestamps(self):
        self.make_connection(
            access_token_expires_at=self.now + timedelta(hours=1),
        )

        class FakeClient:
            calls = 0

            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                FakeClient.calls += 1
                self.seen_refresh_token = refresh_token
                assert not db_connection.in_atomic_block
                current = MelhorEnvioConnection.objects.get(pk=1)
                assert current.refresh_lease_id is not None
                assert current.refresh_lease_expires_at > timezone.now()
                return TokenSet(
                    access_token="fixture-refreshed-access",
                    refresh_token="fixture-refreshed-refresh",
                    expires_in=3600,
                    refresh_expires_in=7200,
                    scopes=FULL_SCOPES,
                )

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient", FakeClient
        ):
            token = get_valid_access_token()
        self.assertEqual(token, "fixture-refreshed-access")
        self.assertEqual(FakeClient.calls, 1)
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(
            decrypt_token(connection.access_token_ciphertext),
            "fixture-refreshed-access",
        )
        self.assertEqual(
            decrypt_token(connection.refresh_token_ciphertext),
            "fixture-refreshed-refresh",
        )
        self.assertEqual(
            connection.access_token_expires_at, self.now + timedelta(seconds=3600)
        )
        self.assertEqual(connection.last_refresh_at, self.now)
        self.assertIsNone(connection.refresh_lease_id)
        self.assertIsNone(connection.refresh_lease_expires_at)
        self.assertIsNone(connection.last_error_code)
        self.assertEqual(connection.version, 1)

    def test_expired_refresh_token_requires_reauthorization_without_network(self):
        self.make_connection(
            access_token_expires_at=self.now + timedelta(hours=1),
            refresh_token_expires_at=self.now - timedelta(seconds=1),
        )
        with patch("shipping.melhor_envio_services.MelhorEnvioClient") as fake:
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                get_valid_access_token()
        self.assertEqual(caught.exception.code, "melhor_envio_reauthorization_required")
        fake.assert_not_called()
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)
        self.assertIsNone(connection.access_token_expires_at)
        self.assertIsNone(connection.refresh_token_expires_at)

    def test_invalid_grant_requires_reauthorization_and_clears_tokens(self):
        self.make_connection(
            access_token_expires_at=self.now + timedelta(hours=1),
        )

        class FakeClient:
            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                raise MelhorEnvioInvalidGrant("invalid")

        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeClient):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                get_valid_access_token()
        self.assertEqual(caught.exception.code, "melhor_envio_reauthorization_required")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)
        self.assertIsNone(connection.refresh_lease_id)
        self.assertEqual(connection.last_error_code, "melhor_envio_reauthorization_required")

    def test_transient_refresh_failure_preserves_connection_and_records_code(self):
        self.make_connection(
            access_token_expires_at=self.now + timedelta(hours=1),
        )
        original = MelhorEnvioConnection.objects.get(pk=1)

        class FakeClient:
            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                raise MelhorEnvioTimeout("raw detail")

        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeClient):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                get_valid_access_token()
        self.assertEqual(caught.exception.code, "melhor_envio_provider_timeout")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")
        self.assertEqual(
            connection.access_token_ciphertext, original.access_token_ciphertext
        )
        self.assertEqual(
            connection.refresh_token_ciphertext, original.refresh_token_ciphertext
        )
        self.assertEqual(connection.last_error_code, "melhor_envio_provider_timeout")
        self.assertIsNotNone(connection.last_error_at)
        self.assertIsNone(connection.refresh_lease_id)
        self.assertEqual(connection.version, 1)

    def test_rate_limit_and_server_error_map_to_distinct_codes(self):
        for exc, code in (
            (MelhorEnvioRateLimited(10), "melhor_envio_rate_limited"),
            (MelhorEnvioServerError("down"), "melhor_envio_provider_server_error"),
        ):
            with self.subTest(code=code):
                MelhorEnvioConnection.objects.all().delete()
                self.make_connection(
                    access_token_expires_at=self.now + timedelta(hours=1),
                )

                class FakeClient:
                    def __init__(self, config):
                        pass

                    def refresh_token(self, refresh_token):
                        raise exc

                with patch(
                    "shipping.melhor_envio_services.MelhorEnvioClient", FakeClient
                ):
                    with self.assertRaises(MelhorEnvioDomainError) as caught:
                        get_valid_access_token()
                self.assertEqual(caught.exception.code, code)
                connection = MelhorEnvioConnection.objects.get(pk=1)
                self.assertEqual(connection.status, "connected")
                self.assertEqual(connection.last_error_code, code)

    def test_active_lease_blocks_concurrent_refresh_and_expired_lease_is_recoverable(self):
        connection = self.make_connection(
            access_token_expires_at=self.now - timedelta(hours=1),
            refresh_lease_id="other-lease",
            refresh_lease_expires_at=self.now + timedelta(seconds=30),
        )
        with patch("shipping.melhor_envio_services.MelhorEnvioClient") as fake:
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                get_valid_access_token()
        self.assertEqual(caught.exception.code, "melhor_envio_provider_unavailable")
        fake.assert_not_called()
        self.assertEqual(
            MelhorEnvioConnection.objects.get(pk=1).refresh_lease_id, "other-lease"
        )

        connection.refresh_lease_expires_at = self.now - timedelta(seconds=1)
        connection.save(update_fields=["refresh_lease_expires_at"])

        class FakeClient:
            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                return TokenSet(
                    access_token="fixture-recovered-access",
                    refresh_token="fixture-recovered-refresh",
                    expires_in=3600,
                    refresh_expires_in=7200,
                    scopes=FULL_SCOPES,
                )

        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeClient):
            token = get_valid_access_token()
        self.assertEqual(token, "fixture-recovered-access")
        connection.refresh_from_db()
        self.assertEqual(connection.refresh_lease_id, None)
        self.assertEqual(connection.status, "connected")

    def test_lease_lost_during_network_call_discards_result(self):
        self.make_connection(
            access_token_expires_at=self.now + timedelta(hours=1),
        )

        class FakeClient:
            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                MelhorEnvioConnection.objects.filter(pk=1).update(
                    refresh_lease_id="stolen-lease",
                    refresh_lease_expires_at=timezone.now()
                    + timedelta(seconds=30),
                )
                return TokenSet(
                    access_token="must-not-persist",
                    refresh_token="must-not-persist",
                    expires_in=3600,
                    refresh_expires_in=7200,
                    scopes=FULL_SCOPES,
                )

        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeClient):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                get_valid_access_token()
        self.assertEqual(caught.exception.code, "melhor_envio_provider_unavailable")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(
            decrypt_token(connection.access_token_ciphertext),
            "fixture-access-token",
        )
        self.assertEqual(connection.refresh_lease_id, "stolen-lease")

    def test_refresh_occurred_by_other_process_is_reused_on_forced_401_refresh(self):
        from shipping.melhor_envio_services import _refresh_with_lease
        from shipping.melhor_envio_config import MelhorEnvioConfig

        connection = self.make_connection()
        stale = connection.access_token_ciphertext

        class FakeClient:
            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                raise AssertionError("must not call network when already rotated")

        MelhorEnvioConnection.objects.filter(pk=1).update(
            access_token_ciphertext=self.encrypt("other-process-token"),
            access_token_expires_at=self.now + timedelta(days=5),
        )
        config = MelhorEnvioConfig(
            environment="sandbox",
            client_id="id",
            client_secret="secret",
            redirect_uri=REDIRECT,
            user_agent="Agent",
            encryption_keys=(KEY,),
            connect_timeout=2.0,
            read_timeout=5.0,
        )
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeClient):
            token, _ciphertext = _refresh_with_lease(
                config, proactive=False, stale_ciphertext=stale
            )
        self.assertEqual(token, "other-process-token")


class SyncServiceTests(ServiceTestBase):
    def setUp(self):
        super().setUp()
        self.make_connection()

    def fake_client(self, *, companies=None, services=None, me=None, calls=None):
        if companies is None:
            companies = [
                CompanyInfo(1, "Correios", "https://example.com/correios.png"),
                CompanyInfo(2, "Jadlog", None),
            ]
        if services is None:
            services = [
                ServiceInfo(10, "PAC", 1, "normal", "interstate"),
                ServiceInfo(11, "SEDEX", 1, "express", "interstate"),
                ServiceInfo(20, ".Package", 2, "normal", "interstate"),
            ]
        if me is None:
            me = AccountInfo("account-1", "Conta Nova", "nova@example.com")
        calls = calls if calls is not None else []

        class FakeClient:
            def __init__(self, config):
                pass

            def get_me(self, token):
                calls.append("me")
                if isinstance(me, Exception):
                    raise me
                return me

            def list_companies(self, token):
                calls.append("companies")
                if isinstance(companies, Exception):
                    raise companies
                return companies

            def list_services(self, token):
                calls.append("services")
                if isinstance(services, Exception):
                    raise services
                return services

        return FakeClient, calls

    def test_sync_creates_catalog_new_services_disabled_and_is_idempotent(self):
        fake, calls = self.fake_client()
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", fake):
            first = sync_melhor_envio_catalog()
        self.assertEqual(calls, ["me", "companies", "services"])
        self.assertEqual(first, {"companies": 2, "services": 3})
        self.assertEqual(MelhorEnvioCompany.objects.count(), 2)
        self.assertEqual(MelhorEnvioService.objects.count(), 3)
        self.assertEqual(
            list(MelhorEnvioService.objects.values_list("is_enabled", flat=True)),
            [False, False, False],
        )
        service = MelhorEnvioService.objects.get(external_id=10)
        self.assertEqual(service.company.external_id, 1)
        self.assertTrue(service.is_available)
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.account_name, "Conta Nova")
        self.assertEqual(connection.account_email, "nova@example.com")
        self.assertEqual(connection.last_sync_at, self.now)
        first_version = connection.version

        service.is_enabled = True
        service.save(update_fields=["is_enabled"])
        # Second sync must preserve local choice and not duplicate.
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", fake):
            sync_melhor_envio_catalog()
        self.assertEqual(MelhorEnvioCompany.objects.count(), 2)
        self.assertEqual(MelhorEnvioService.objects.count(), 3)
        service.refresh_from_db()
        self.assertTrue(service.is_enabled)
        self.assertTrue(service.is_available)
        self.assertEqual(service.version, 0)
        connection.refresh_from_db()
        self.assertEqual(connection.version, first_version + 1)

    def test_sync_marks_absent_services_and_companies_unavailable_without_deleting(self):
        fake, _ = self.fake_client()
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", fake):
            sync_melhor_envio_catalog()
        chosen = MelhorEnvioService.objects.get(external_id=20)
        chosen.is_enabled = True
        chosen.save(update_fields=["is_enabled"])

        companies = [CompanyInfo(1, "Correios", None)]
        services = [ServiceInfo(10, "PAC Atualizado", 1, "normal", "interstate")]
        fake2, _ = self.fake_client(companies=companies, services=services)
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", fake2):
            sync_melhor_envio_catalog()
        self.assertEqual(MelhorEnvioService.objects.count(), 3)
        self.assertEqual(MelhorEnvioCompany.objects.count(), 2)
        self.assertFalse(MelhorEnvioCompany.objects.get(external_id=2).is_available)
        chosen.refresh_from_db()
        self.assertFalse(chosen.is_available)
        self.assertTrue(chosen.is_enabled)
        self.assertEqual(chosen.version, 1)
        updated = MelhorEnvioService.objects.get(external_id=10)
        self.assertEqual(updated.name, "PAC Atualizado")
        self.assertTrue(updated.is_available)
        self.assertEqual(updated.version, 1)
        missing = MelhorEnvioService.objects.get(external_id=11)
        self.assertFalse(missing.is_available)
        self.assertFalse(missing.is_enabled)
        self.assertEqual(missing.version, 1)

    def test_sync_invalid_cross_reference_does_not_partially_update(self):
        companies = [CompanyInfo(1, "Correios", None)]
        services = [ServiceInfo(10, "PAC", 999, "normal", "interstate")]
        fake, _ = self.fake_client(companies=companies, services=services)
        with patch("shipping.melhor_envio_services.MelhorEnvioClient", fake):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                sync_melhor_envio_catalog()
        self.assertEqual(caught.exception.code, "melhor_envio_invalid_response")
        self.assertEqual(MelhorEnvioCompany.objects.count(), 0)
        self.assertEqual(MelhorEnvioService.objects.count(), 0)
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertIsNone(connection.last_sync_at)
        self.assertEqual(connection.last_error_code, "melhor_envio_invalid_response")

    def test_sync_http_401_refreshes_once_then_retries_and_second_401_reauthorizes(self):
        calls = {"refresh": 0, "me": 0}

        class FakeClient:
            def __init__(self, config):
                pass

            def get_me(self, token):
                calls["me"] += 1
                if token == "fixture-access-token":
                    raise MelhorEnvioUnauthorized("expired")
                return AccountInfo("account-1", "Conta Nova", "nova@example.com")

            def refresh_token(self, refresh_token):
                calls["refresh"] += 1
                return TokenSet(
                    access_token="fixture-retry-access",
                    refresh_token="fixture-retry-refresh",
                    expires_in=3600,
                    refresh_expires_in=7200,
                    scopes=FULL_SCOPES,
                )

            def list_companies(self, token):
                return []

            def list_services(self, token):
                return []

        with patch("shipping.melhor_envio_services.MelhorEnvioClient", FakeClient):
            result = sync_melhor_envio_catalog()
        self.assertEqual(result, {"companies": 0, "services": 0})
        self.assertEqual(calls, {"refresh": 1, "me": 2})
        self.assertEqual(
            decrypt_token(
                MelhorEnvioConnection.objects.get(pk=1).access_token_ciphertext
            ),
            "fixture-retry-access",
        )

        # If the retried call also returns 401, only one retry and reauth.
        MelhorEnvioConnection.objects.all().delete()
        self.make_connection()
        retry_calls = {"me": 0, "refresh": 0}

        class AlwaysUnauthorizedClient(FakeClient):
            def get_me(self, token):
                retry_calls["me"] += 1
                raise MelhorEnvioUnauthorized("still invalid")

            def refresh_token(self, refresh_token):
                retry_calls["refresh"] += 1
                return TokenSet(
                    access_token="fixture-retry-access",
                    refresh_token="fixture-retry-refresh",
                    expires_in=3600,
                    refresh_expires_in=7200,
                    scopes=FULL_SCOPES,
                )

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            AlwaysUnauthorizedClient,
        ):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                sync_melhor_envio_catalog()
        self.assertEqual(caught.exception.code, "melhor_envio_reauthorization_required")
        self.assertEqual(retry_calls, {"me": 2, "refresh": 1})
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)

    def test_sync_requires_connection_and_maps_provider_failures(self):
        MelhorEnvioConnection.objects.all().delete()
        with patch("shipping.melhor_envio_services.MelhorEnvioClient") as fake:
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                sync_melhor_envio_catalog()
        self.assertEqual(caught.exception.code, "melhor_envio_not_connected")
        fake.assert_not_called()

        self.make_connection()
        for exc, code in (
            (MelhorEnvioTimeout("t"), "melhor_envio_provider_timeout"),
            (MelhorEnvioForbidden("f"), "melhor_envio_reauthorization_required"),
            (MelhorEnvioInvalidResponse("bad"), "melhor_envio_invalid_response"),
        ):
            with self.subTest(code=code):
                MelhorEnvioConnection.objects.all().delete()
                self.make_connection()
                fake, _ = self.fake_client(me=exc)
                with patch("shipping.melhor_envio_services.MelhorEnvioClient", fake):
                    with self.assertRaises(MelhorEnvioDomainError) as caught:
                        sync_melhor_envio_catalog()
                self.assertEqual(caught.exception.code, code)
                connection = MelhorEnvioConnection.objects.get(pk=1)
                if code == "melhor_envio_reauthorization_required":
                    self.assertEqual(connection.status, "reauthorization_required")
                    self.assertIsNone(connection.access_token_ciphertext)
                else:
                    self.assertEqual(connection.status, "connected")
                    self.assertEqual(connection.last_error_code, code)


class ServiceToggleAndDisconnectTests(ServiceTestBase):
    def setUp(self):
        super().setUp()
        self.company = MelhorEnvioCompany.objects.create(
            external_id=1, name="Correios"
        )
        self.service = MelhorEnvioService.objects.create(
            external_id=10,
            company=self.company,
            name="PAC",
            is_available=True,
        )

    def test_patch_service_updates_enabled_with_version_and_refuses_unavailable(self):
        updated = update_melhor_envio_service(
            self.service.pk, is_enabled=True, expected_version=0
        )
        self.assertTrue(updated.is_enabled)
        self.assertEqual(updated.version, 1)
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            update_melhor_envio_service(
                self.service.pk, is_enabled=False, expected_version=0
            )
        self.assertEqual(caught.exception.code, "melhor_envio_version_conflict")

        MelhorEnvioService.objects.filter(pk=self.service.pk).update(
            is_available=False, is_enabled=False
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            update_melhor_envio_service(
                self.service.pk, is_enabled=True, expected_version=1
            )
        self.assertEqual(caught.exception.code, "melhor_envio_service_unavailable")
        # Disabling an unavailable service remains possible.
        disabled = update_melhor_envio_service(
            self.service.pk, is_enabled=False, expected_version=1
        )
        self.assertFalse(disabled.is_enabled)
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            update_melhor_envio_service(
                99999, is_enabled=True, expected_version=0
            )
        self.assertEqual(caught.exception.code, "melhor_envio_service_not_found")

    def test_patch_service_validates_types(self):
        for kwargs, field in (
            ({"is_enabled": "true", "expected_version": 0}, "is_enabled"),
            ({"is_enabled": 1, "expected_version": 0}, "is_enabled"),
            ({"is_enabled": True, "expected_version": -1}, "expected_version"),
            ({"is_enabled": True, "expected_version": "0"}, "expected_version"),
            ({"is_enabled": True, "expected_version": True}, "expected_version"),
        ):
            with self.subTest(field=field, kwargs=kwargs):
                with self.assertRaises(ShippingValidationError) as caught:
                    update_melhor_envio_service(self.service.pk, **kwargs)
                self.assertIn(field, caught.exception.fields)

    def test_disconnect_requires_confirmation_and_clears_tokens_keeps_history(self):
        self.make_connection()
        self.service.is_enabled = True
        self.service.save(update_fields=["is_enabled"])
        for data, field in (
            ({}, "confirm"),
            ({"confirm": False, "expected_version": 0}, "confirm"),
            ({"confirm": "true", "expected_version": 0}, "confirm"),
            ({"confirm": True}, "expected_version"),
            ({"confirm": True, "expected_version": "0"}, "expected_version"),
            ({"confirm": True, "expected_version": 0, "extra": 1}, "non_field_errors"),
        ):
            with self.subTest(data=data):
                with self.assertRaises(ShippingValidationError) as caught:
                    disconnect_melhor_envio(data)
                self.assertIn(field, caught.exception.fields)
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")

        with self.assertRaises(MelhorEnvioDomainError) as caught:
            disconnect_melhor_envio({"confirm": True, "expected_version": 5})
        self.assertEqual(caught.exception.code, "melhor_envio_version_conflict")

        disconnected = disconnect_melhor_envio({
            "confirm": True,
            "expected_version": 0,
        })
        self.assertEqual(disconnected.status, "disconnected")
        self.assertEqual(disconnected.version, 1)
        self.assertIsNone(disconnected.access_token_ciphertext)
        self.assertIsNone(disconnected.refresh_token_ciphertext)
        self.assertIsNone(disconnected.access_token_expires_at)
        self.assertIsNone(disconnected.refresh_token_expires_at)
        self.assertIsNone(disconnected.external_account_id)
        self.assertIsNone(disconnected.account_name)
        self.assertIsNone(disconnected.account_email)
        self.assertEqual(disconnected.granted_scopes, [])
        self.assertIsNotNone(disconnected.disconnected_at)
        self.assertTrue(MelhorEnvioCompany.objects.filter(pk=self.company.pk).exists())
        self.assertTrue(MelhorEnvioService.objects.filter(pk=self.service.pk).exists())
        self.assertFalse(MelhorEnvioCompany.objects.get(pk=self.company.pk).is_available)
        service = MelhorEnvioService.objects.get(pk=self.service.pk)
        self.assertFalse(service.is_available)
        self.assertTrue(service.is_enabled)
        self.assertEqual(service.version, 1)

        with self.assertRaises(MelhorEnvioDomainError) as caught:
            disconnect_melhor_envio({"confirm": True, "expected_version": 1})
        self.assertEqual(caught.exception.code, "melhor_envio_not_connected")


class FakeFulfillmentClient:
    def __init__(self, config):
        pass

    def add_to_cart(self, token, payload):
        assert token == "fixture-access-token"
        return CartShipmentInfo(
            "cart-1", "proto-1", Decimal("35.79"), "pending"
        )

    def purchase_shipments(self, token, order_ids):
        assert token == "fixture-access-token"
        assert order_ids == ["order-1"]
        return PurchaseInfo(
            "purchase-1",
            Decimal("35.79"),
            "pending",
            (CheckoutShipmentInfo("order-1", "pending", Decimal("35.79")),),
        )

    def generate_labels(self, token, order_ids):
        assert token == "fixture-access-token"
        return {"order-1": (True, "ok")}

    def print_labels(self, token, order_ids, *, mode="public"):
        assert token == "fixture-access-token"
        return "https://sandbox.melhorenvio.com.br/imprimir/abc"

    def get_tracking(self, token, order_ids):
        assert token == "fixture-access-token"
        return {
            "order-1": TrackingInfo(
                "order-1",
                "posted",
                "BR123456789BR",
                "https://rastreamento.correios.com.br/app/index.php",
                "proto-1",
                None,
                None,
            )
        }


class FulfillmentServiceTests(ServiceTestBase):
    def operations(self):
        return (
            ("cart", lambda: add_melhor_envio_to_cart({"service": 1})),
            ("purchase", lambda: purchase_melhor_envio_shipments(["order-1"])),
            ("generate", lambda: generate_melhor_envio_labels(["order-1"])),
            ("print", lambda: print_melhor_envio_labels(["order-1"])),
            ("tracking", lambda: get_melhor_envio_tracking(["order-1"])),
        )

    def test_old_scopes_mark_reauthorization_for_every_new_operation(self):
        for name, operation in self.operations():
            with self.subTest(operation=name):
                MelhorEnvioConnection.objects.all().delete()
                self.make_connection(granted_scopes=list(OLD_SCOPES))
                with patch(
                    "shipping.melhor_envio_services.MelhorEnvioClient"
                ) as fake:
                    with self.assertRaises(MelhorEnvioDomainError) as caught:
                        operation()
                self.assertEqual(
                    caught.exception.code,
                    "melhor_envio_reauthorization_required",
                )
                fake.assert_not_called()
                connection = MelhorEnvioConnection.objects.get(pk=1)
                self.assertEqual(connection.status, "reauthorization_required")
                self.assertIsNone(connection.access_token_ciphertext)
                self.assertIsNone(connection.refresh_token_ciphertext)

    def test_ensure_quote_scope_covers_new_scopes_and_accepts_full_grant(self):
        self.make_connection(granted_scopes=list(OLD_SCOPES))
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            ensure_melhor_envio_quote_scope()
        self.assertEqual(
            caught.exception.code, "melhor_envio_reauthorization_required"
        )
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)

        MelhorEnvioConnection.objects.all().delete()
        self.make_connection()
        self.assertIsNone(ensure_melhor_envio_quote_scope())
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")

    def test_wrappers_use_connected_token_and_return_client_results(self):
        self.make_connection()
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FakeFulfillmentClient,
        ):
            cart = add_melhor_envio_to_cart({"service": 1})
            purchase = purchase_melhor_envio_shipments(["order-1"])
            generated = generate_melhor_envio_labels(["order-1"])
            url = print_melhor_envio_labels(["order-1"])
            tracking = get_melhor_envio_tracking(["order-1"])
        self.assertEqual(cart.id, "cart-1")
        self.assertEqual(cart.price, Decimal("35.79"))
        self.assertEqual(purchase.id, "purchase-1")
        self.assertEqual(purchase.shipments[0].id, "order-1")
        self.assertEqual(generated, {"order-1": (True, "ok")})
        self.assertEqual(url, "https://sandbox.melhorenvio.com.br/imprimir/abc")
        self.assertEqual(tracking["order-1"].status, "posted")
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")

    def test_wrappers_map_provider_errors_and_require_connection(self):
        for exc, code in (
            (MelhorEnvioTimeout("t"), "melhor_envio_provider_timeout"),
            (MelhorEnvioInvalidResponse("bad"), "melhor_envio_invalid_response"),
            (MelhorEnvioServerError("down"), "melhor_envio_provider_server_error"),
            (
                MelhorEnvioUnprocessable("no"),
                "melhor_envio_provider_validation_error",
            ),
            (MelhorEnvioForbidden("f"), "melhor_envio_reauthorization_required"),
        ):
            with self.subTest(code=code):
                MelhorEnvioConnection.objects.all().delete()
                self.make_connection()

                class FailingClient:
                    def __init__(self, config):
                        pass

                    def purchase_shipments(self, token, order_ids):
                        raise exc

                with patch(
                    "shipping.melhor_envio_services.MelhorEnvioClient",
                    FailingClient,
                ):
                    with self.assertRaises(MelhorEnvioDomainError) as caught:
                        purchase_melhor_envio_shipments(["order-1"])
                self.assertEqual(caught.exception.code, code)
                connection = MelhorEnvioConnection.objects.get(pk=1)
                if code == "melhor_envio_reauthorization_required":
                    self.assertEqual(
                        connection.status, "reauthorization_required"
                    )
                    self.assertIsNone(connection.access_token_ciphertext)
                else:
                    self.assertEqual(connection.status, "connected")
                    if code == "melhor_envio_provider_validation_error":
                        self.assertIsNone(connection.last_error_code)
                    else:
                        self.assertEqual(connection.last_error_code, code)

        MelhorEnvioConnection.objects.all().delete()
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient"
        ) as fake:
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                add_melhor_envio_to_cart({})
        self.assertEqual(caught.exception.code, "melhor_envio_not_connected")
        fake.assert_not_called()

    def test_wrapper_preserves_sanitized_validation_metadata_without_connection_error(
        self,
    ):
        self.make_connection()

        class FailingClient:
            def __init__(self, config):
                pass

            def add_to_cart(self, token, payload):
                raise MelhorEnvioUnprocessable(
                    "Requisição recusada.",
                    http_status=422,
                    validation_fields=(
                        "volumes",
                        "from.document",
                        "token",
                        "unknown.field",
                    ),
                )

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            FailingClient,
        ):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                add_melhor_envio_to_cart({"service": 3})
        exc = caught.exception
        self.assertEqual(exc.code, "melhor_envio_provider_validation_error")
        self.assertEqual(exc.status, 422)
        self.assertEqual(exc.http_status, 422)
        self.assertEqual(
            tuple(exc.validation_fields), ("from.document", "volumes")
        )
        for secret in ("52998224725", "Rua Confidencial", "token"):
            self.assertNotIn(secret, str(exc))
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")
        self.assertIsNone(connection.last_error_code)

    def test_wrappers_fail_closed_when_disabled(self):
        with override_settings(MELHOR_ENVIO_ENABLED=False):
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                add_melhor_envio_to_cart({})
        self.assertEqual(caught.exception.code, "melhor_envio_disabled")

    def test_purchase_refreshes_once_on_401_and_retries(self):
        self.make_connection()
        calls = {"refresh": 0, "purchase": 0}

        class UnauthorizedOnceClient:
            def __init__(self, config):
                pass

            def refresh_token(self, refresh_token):
                calls["refresh"] += 1
                return TokenSet(
                    access_token="fixture-retry-access",
                    refresh_token="fixture-retry-refresh",
                    expires_in=3600,
                    refresh_expires_in=7200,
                    scopes=FULL_SCOPES,
                )

            def purchase_shipments(self, token, order_ids):
                calls["purchase"] += 1
                if token == "fixture-access-token":
                    raise MelhorEnvioUnauthorized("expired")
                return PurchaseInfo(
                    "purchase-1", Decimal("35.79"), "pending", ()
                )

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            UnauthorizedOnceClient,
        ):
            result = purchase_melhor_envio_shipments(["order-1"])
        self.assertEqual(result.id, "purchase-1")
        self.assertEqual(calls, {"refresh": 1, "purchase": 2})
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")
        self.assertEqual(
            decrypt_token(connection.access_token_ciphertext),
            "fixture-retry-access",
        )
