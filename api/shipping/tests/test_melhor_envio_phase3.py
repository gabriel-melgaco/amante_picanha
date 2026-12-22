import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import requests
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from urllib.parse import parse_qs, urlsplit

from shipping.crypto import decrypt_token, encrypt_token
from shipping.melhor_envio import (
    MelhorEnvioClient,
    MelhorEnvioInvalidResponse,
    MelhorEnvioUnauthorized,
    parse_shipping_quote_response,
)
from shipping.melhor_envio_config import (
    REQUIRED_SCOPES,
    MelhorEnvioConfig,
)
from shipping.melhor_envio_services import (
    OAUTH_SESSION_KEY,
    MelhorEnvioDomainError,
    get_valid_access_token,
    start_melhor_envio_authorization,
)
from shipping.models import MelhorEnvioConnection

KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
REDIRECT = (
    "http://localhost:8000/api/management/shipping/melhor-envio/callback/"
)


def make_config(environment="sandbox"):
    return MelhorEnvioConfig(
        environment=environment,
        client_id="client-fixture-id",
        client_secret="client-fixture-secret",
        redirect_uri=REDIRECT,
        user_agent="Amante Picanha (suporte@example.com)",
        encryption_keys=(KEY,),
        connect_timeout=2.0,
        read_timeout=5.0,
    )


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code = status
        self.headers = headers or {}
        if body is None:
            self._body = b""
        elif isinstance(body, (dict, list)):
            self._body = json.dumps(body).encode()
            self.headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            self._body = body.encode()
        else:
            self._body = body
        self.closed = False

    @property
    def content(self):
        return self._body

    def iter_content(self, chunk_size=65536):
        for offset in range(0, len(self._body), chunk_size):
            yield self._body[offset:offset + chunk_size]

    def close(self):
        self.closed = True


class ScopeExpansionTests(SimpleTestCase):
    def test_required_scopes_add_only_shipping_calculate(self):
        self.assertEqual(
            REQUIRED_SCOPES,
            ("users-read", "shipping-companies", "shipping-calculate"),
        )

    def test_authorization_url_requests_shipping_calculate(self):
        client = MelhorEnvioClient(make_config())
        url = client.authorization_url("state-fixture-123")
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(
            query["scope"],
            ["users-read shipping-companies shipping-calculate"],
        )
        self.assertNotIn("cart", url)
        self.assertNotIn("label", url)


class ShippingQuoteClientTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.session = requests.Session()
        self.client = MelhorEnvioClient(make_config(), session=self.session)
        patcher = patch.object(self.session, "request")
        self.request = patcher.start()
        self.addCleanup(patcher.stop)

    def test_calculate_ships_json_volumes_without_float_money(self):
        self.request.return_value = FakeResponse(200, [])
        payload = {
            "from": {"postal_code": "01001000"},
            "to": {"postal_code": "02002000"},
            "volumes": [
                {
                    "width": Decimal("20.00"),
                    "height": Decimal("10.00"),
                    "length": Decimal("30.00"),
                    "weight": Decimal("1.250"),
                    "insurance": Decimal("37.90"),
                }
            ],
            "options": {"receipt": False, "own_hand": False},
            "services": "1,2",
        }
        result = self.client.calculate_shipping("fixture-token", payload)
        self.assertEqual(result, [])
        args, kwargs = self.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1],
            "https://sandbox.melhorenvio.com.br/api/v2/me/shipment/calculate",
        )
        self.assertEqual(kwargs["headers"]["Accept"], "application/json")
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Bearer fixture-token"
        )
        self.assertEqual(
            kwargs["headers"]["User-Agent"],
            "Amante Picanha (suporte@example.com)",
        )
        raw = kwargs["data"]
        self.assertIsInstance(raw, bytes)
        self.assertIn(b'"insurance":37.90', raw)
        self.assertIn(b'"weight":1.250', raw)
        self.assertNotIn(b'"insurance":"', raw)
        self.assertNotIn(b'"products"', raw)
        self.assertNotIn(b'"package"', raw)
        decoded = json.loads(raw, parse_float=Decimal)
        self.assertEqual(decoded["volumes"][0]["insurance"], Decimal("37.90"))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], (2.0, 5.0))

    def test_calculate_requires_token_and_maps_unauthorized(self):
        with self.assertRaises(MelhorEnvioUnauthorized):
            self.client.calculate_shipping("", {})
        self.request.assert_not_called()
        self.request.return_value = FakeResponse(401, {})
        with self.assertRaises(MelhorEnvioUnauthorized):
            self.client.calculate_shipping("fixture-token", {})

    def test_calculate_accepts_single_service_object_from_sandbox(self):
        item = {
            "id": 1,
            "name": "PAC",
            "price": "20.03",
            "custom_price": "20.03",
            "delivery_time": 6,
            "custom_delivery_time": 6,
            "packages": [{
                "format": "box",
                "dimensions": {"height": 10, "width": 20, "length": 30},
                "weight": "0.55",
                "insurance_value": "189.90",
            }],
            "company": {"id": 1, "name": "Correios"},
        }
        self.request.return_value = FakeResponse(200, item)
        result = self.client.calculate_shipping("fixture-token", {})
        self.assertEqual(result, [item])

    def test_calculate_rejects_non_list_or_oversized_response(self):
        self.request.return_value = FakeResponse(200, {"not": "a list"})
        with self.assertRaises(MelhorEnvioInvalidResponse):
            self.client.calculate_shipping("fixture-token", {})
        self.request.return_value = FakeResponse(
            200,
            b" " * (2 * 1024 * 1024 + 1),
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(MelhorEnvioInvalidResponse):
            self.client.calculate_shipping("fixture-token", {})


def service_item(**overrides):
    values = {
        "id": 1,
        "name": "PAC",
        "price": "37.79",
        "custom_price": "35.79",
        "delivery_time": 9,
        "custom_delivery_time": 7,
        "packages": [
            {
                "format": "box",
                "dimensions": {"height": 2, "width": 11, "length": 16},
                "weight": "1.250",
                "insurance_value": "50.00",
                "products": [{"id": "linha-1", "quantity": 1}],
            },
            {
                "format": "box",
                "dimensions": {"height": 3, "width": 12, "length": 17},
                "weight": "0.500",
                "insurance_value": "70.00",
                "products": [],
            },
        ],
        "company": {"id": 10, "name": "Correios"},
    }
    values.update(overrides)
    return values


class QuoteResponseParserTests(SimpleTestCase):
    def parse(self, data, expected="120.00"):
        return parse_shipping_quote_response(
            data, expected_insurance=Decimal(expected)
        )

    def test_parses_custom_values_separately_from_original(self):
        parsed = self.parse([service_item()])
        self.assertEqual(len(parsed), 1)
        quote = parsed[0]
        self.assertEqual(quote.service_id, 1)
        self.assertEqual(quote.company_id, 10)
        self.assertEqual(quote.custom_price, Decimal("35.79"))
        self.assertEqual(quote.original_price, Decimal("37.79"))
        self.assertEqual(quote.custom_delivery_time, 7)
        self.assertEqual(quote.original_delivery_time, 9)
        self.assertEqual(len(quote.packages), 2)
        self.assertEqual(
            quote.packages[0]["insurance_value"], "50.00"
        )
        self.assertEqual(
            sum(
                (Decimal(pkg["insurance_value"]) for pkg in quote.packages),
                Decimal("0"),
            ),
            Decimal("120.00"),
        )

    def test_partial_response_skips_invalid_services(self):
        valid = service_item(id=2, custom_price="20.00", price="22.00")
        invalid_cases = [
            service_item(id=3, custom_price=None),
            service_item(id=4, custom_price="-1.00"),
            service_item(id=5, custom_delivery_time=None),
            service_item(id=6, custom_delivery_time="9"),
            service_item(id=7, price=None),
            service_item(id=8, delivery_time=-1),
            service_item(id=9, packages=[]),
            service_item(id=10, company={"id": "bad"}),
            service_item(id=11, packages=[{
                "dimensions": {"height": 0, "width": 1, "length": 1},
                "weight": "1.000",
                "insurance_value": "120.00",
            }]),
        ]
        data = [service_item(id=1, custom_price="10.00", price="12.00")]
        data.extend(invalid_cases)
        data.append(valid)
        parsed = self.parse(data)
        self.assertEqual([item.service_id for item in parsed], [1, 2])

    def test_package_insurance_must_match_quoted_volumes(self):
        bad = service_item(id=1, packages=[{
            "dimensions": {"height": 2, "width": 11, "length": 16},
            "weight": "1.000",
            "insurance_value": "119.99",
        }])
        with self.assertRaises(MelhorEnvioInvalidResponse):
            self.parse([bad])
        mixed = self.parse([bad, service_item(id=2)])
        self.assertEqual([item.service_id for item in mixed], [2])

    def test_rejects_top_level_shape_and_duplicate_invalid_only(self):
        for bad in ({"a": 1}, "x", 1, None):
            with self.assertRaises(MelhorEnvioInvalidResponse):
                self.parse(bad)
        with self.assertRaises(MelhorEnvioInvalidResponse):
            self.parse([service_item(id=1), service_item(id=1)])
        mixed = self.parse([
            service_item(id=1),
            service_item(id=1),
            service_item(id=2),
        ])
        self.assertEqual([item.service_id for item in mixed], [2])

    def test_missing_custom_fields_reject_service_and_empty_ok(self):
        self.assertEqual(self.parse([]), [])
        for field in ("custom_price", "custom_delivery_time"):
            item = service_item()
            item.pop(field)
            with self.assertRaises(MelhorEnvioInvalidResponse):
                self.parse([item])
            mixed = self.parse([item, service_item(id=99)])
            self.assertEqual([entry.service_id for entry in mixed], [99])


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
class OldScopeConnectionTests(TransactionTestCase):
    reset_sequences = True

    def make_connection(self, scopes):
        now = timezone.now()
        return MelhorEnvioConnection.objects.create(
            pk=1,
            environment="sandbox",
            status="connected",
            external_account_id="account-1",
            account_name="Conta",
            account_email="conta@example.com",
            granted_scopes=scopes,
            access_token_ciphertext=encrypt_token("fixture-access-token"),
            refresh_token_ciphertext=encrypt_token("fixture-refresh-token"),
            access_token_expires_at=now + timedelta(days=20),
            refresh_token_expires_at=now + timedelta(days=30),
            connected_at=now - timedelta(days=1),
        )

    def test_old_token_without_calculate_scope_requires_reauthorization(self):
        self.make_connection(["users-read", "shipping-companies"])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            get_valid_access_token()
        self.assertEqual(
            caught.exception.code, "melhor_envio_reauthorization_required"
        )
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)

    def test_old_scope_connection_can_start_new_authorization(self):
        self.make_connection(["users-read", "shipping-companies"])
        session = {}

        class UserStub:
            pk = 7

        url = start_melhor_envio_authorization(UserStub(), session)
        self.assertIn("shipping-calculate", url)
        self.assertIn(OAUTH_SESSION_KEY, session)
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(
            decrypt_token(connection.access_token_ciphertext),
            "fixture-access-token",
        )


from accounts.tests.utils import APITestCase  # noqa: E402


@override_settings(
    MELHOR_ENVIO_ENABLED=True,
    MELHOR_ENVIO_ENVIRONMENT="sandbox",
    MELHOR_ENVIO_CLIENT_ID="client-fixture-id",
    MELHOR_ENVIO_CLIENT_SECRET="client-fixture-secret-must-not-leak",
    MELHOR_ENVIO_REDIRECT_URI=REDIRECT,
    MELHOR_ENVIO_USER_AGENT="Amante Picanha (suporte@example.com)",
    MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY],
    MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS=2.0,
    MELHOR_ENVIO_READ_TIMEOUT_SECONDS=5.0,
)
class OldScopePanelAPITests(APITestCase):
    def test_panel_shows_reauthorization_and_allows_reauthorize(self):
        admin = self.create_user(
            "admin-old-scope@example.com", verified=True
        )
        self.grant_admin(admin)
        self.client.force_login(admin)
        now = timezone.now()
        MelhorEnvioConnection.objects.create(
            pk=1,
            environment="sandbox",
            status="connected",
            external_account_id="account-old",
            account_name="Conta Antiga",
            account_email="old@example.com",
            granted_scopes=["users-read", "shipping-companies"],
            access_token_ciphertext=encrypt_token("old-access-token"),
            refresh_token_ciphertext=encrypt_token("old-refresh-token"),
            access_token_expires_at=now + timedelta(days=10),
            refresh_token_expires_at=now + timedelta(days=30),
            connected_at=now - timedelta(days=1),
        )
        response = self.client.get(
            "/api/management/shipping/melhor-envio/connection/"
        )
        self.assertEqual(response.status_code, 200)
        connection = response.json()["connection"]
        self.assertEqual(
            connection["status"], "reauthorization_required"
        )
        self.assertEqual(
            connection["last_error_code"],
            "melhor_envio_reauthorization_required",
        )
        self.assertNotIn("old-access-token", response.content.decode())
        self.assertNotIn("old-refresh-token", response.content.decode())
        self.assert_no_store(response)

        token = self.csrf_token()
        response = self.client.post(
            "/api/management/shipping/melhor-envio/authorize/",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        url = response.json()["authorization_url"]
        self.assertIn("shipping-calculate", url)
        self.assertNotIn("client-fixture-secret", url)
