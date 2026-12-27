import json
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import requests
from django.test import SimpleTestCase

from shipping.melhor_envio import (
    MelhorEnvioClient,
    MelhorEnvioConflict,
    MelhorEnvioForbidden,
    MelhorEnvioInvalidGrant,
    MelhorEnvioInvalidResponse,
    MelhorEnvioNetworkError,
    MelhorEnvioNotFound,
    MelhorEnvioRateLimited,
    MelhorEnvioServerError,
    MelhorEnvioTimeout,
    MelhorEnvioUnauthorized,
    MelhorEnvioUnexpectedRedirect,
    MelhorEnvioUnprocessable,
)
from shipping.melhor_envio_config import MelhorEnvioConfig

TEST_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def make_config(environment="sandbox"):
    return MelhorEnvioConfig(
        environment=environment,
        client_id="client-fixture-id",
        client_secret="client-fixture-secret",
        redirect_uri="http://localhost:8000/api/management/shipping/melhor-envio/callback/",
        user_agent="Amante Picanha (suporte@example.com)",
        encryption_keys=(TEST_KEY,),
        connect_timeout=2.0,
        read_timeout=5.0,
    )


class FakeResponse:
    def __init__(
        self,
        status=200,
        body=None,
        headers=None,
        *,
        chunks=None,
        error=None,
    ):
        self.status_code = status
        self.headers = headers or {}
        self._chunks = chunks
        self._error = error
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
        if self._error is not None:
            raise self._error
        if self._chunks is not None:
            for chunk in self._chunks:
                yield chunk
            return
        for offset in range(0, len(self._body), chunk_size):
            yield self._body[offset:offset + chunk_size]

    def close(self):
        self.closed = True


class ClientBase(SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.session = requests.Session()
        self.client = MelhorEnvioClient(make_config(), session=self.session)
        patcher = patch.object(self.session, "request")
        self.request = patcher.start()
        self.addCleanup(patcher.stop)

    def last_call(self):
        args, kwargs = self.request.call_args
        return args, kwargs


class AuthorizationUrlTests(ClientBase):
    def test_authorization_url_is_fixed_per_environment_with_required_params(self):
        for environment, host in (
            ("sandbox", "https://sandbox.melhorenvio.com.br"),
            ("production", "https://melhorenvio.com.br"),
        ):
            with self.subTest(environment=environment):
                client = MelhorEnvioClient(make_config(environment))
                url = client.authorization_url("state-fixture-123")
                parsed = urlsplit(url)
                self.assertEqual(f"{parsed.scheme}://{parsed.netloc}", host)
                self.assertEqual(parsed.path, "/oauth/authorize")
                query = parse_qs(parsed.query)
                self.assertEqual(query["client_id"], ["client-fixture-id"])
                self.assertEqual(query["response_type"], ["code"])
                self.assertEqual(
                    query["redirect_uri"],
                    ["http://localhost:8000/api/management/shipping/melhor-envio/callback/"],
                )
                self.assertEqual(
                    query["scope"],
                    [
                        "users-read shipping-companies shipping-calculate "
                        "cart-write shipping-checkout shipping-generate "
                        "shipping-print shipping-tracking"
                    ],
                )
                self.assertEqual(query["state"], ["state-fixture-123"])
                self.assertNotIn("client-fixture-secret", url)
        with self.assertRaises(Exception):
            self.client.authorization_url("")
        with self.assertRaises(Exception):
            self.client.authorization_url("bad\nstate")


class TokenClientTests(ClientBase):
    def token_body(self, **overrides):
        values = {
            "token_type": "Bearer",
            "expires_in": 2592000,
            "access_token": "fixture-access-token",
            "refresh_token": "fixture-refresh-token",
            "scope": (
                "users-read shipping-companies shipping-calculate "
                "cart-write shipping-checkout shipping-generate "
                "shipping-print shipping-tracking"
            ),
        }
        values.update(overrides)
        return values

    def test_exchange_code_posts_form_body_and_parses_tokens(self):
        self.request.return_value = FakeResponse(200, self.token_body())
        tokens = self.client.exchange_code("auth-code-fixture")
        self.assertEqual(tokens.access_token, "fixture-access-token")
        self.assertEqual(tokens.refresh_token, "fixture-refresh-token")
        self.assertEqual(tokens.expires_in, 2592000)
        self.assertEqual(
            tokens.scopes,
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
        self.assertNotIn("fixture-access-token", repr(tokens))
        args, kwargs = self.last_call()
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1], "https://sandbox.melhorenvio.com.br/oauth/token"
        )
        self.assertEqual(kwargs["data"], {
            "grant_type": "authorization_code",
            "client_id": "client-fixture-id",
            "client_secret": "client-fixture-secret",
            "redirect_uri": (
                "http://localhost:8000/api/management/shipping/"
                "melhor-envio/callback/"
            ),
            "code": "auth-code-fixture",
        })
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["timeout"], (2.0, 5.0))
        self.assertEqual(kwargs["headers"]["Accept"], "application/json")
        self.assertEqual(
            kwargs["headers"]["User-Agent"],
            "Amante Picanha (suporte@example.com)",
        )

    def test_refresh_token_and_optional_scope_and_expires_in(self):
        self.request.return_value = FakeResponse(200, self.token_body(
            scope=None,
            expires_in=3600,
        ))
        tokens = self.client.refresh_token("fixture-refresh-token")
        self.assertIsNone(tokens.scopes)
        self.assertEqual(tokens.expires_in, 3600)
        self.assertEqual(tokens.refresh_expires_in, 45 * 24 * 3600)
        args, kwargs = self.last_call()
        self.assertEqual(kwargs["data"]["grant_type"], "refresh_token")
        self.assertEqual(
            kwargs["data"]["refresh_token"], "fixture-refresh-token"
        )

        self.request.return_value = FakeResponse(
            200,
            self.token_body(expires_in=0, access_token="a", refresh_token="r"),
        )
        with self.assertRaises(MelhorEnvioInvalidResponse):
            self.client.exchange_code("code")

    def test_token_error_mapping_and_redirects(self):
        body = json.dumps({
            "error": "invalid_grant",
            "error_description": "sensitive-provider-detail",
        })
        self.request.return_value = FakeResponse(
            400, body, {"Content-Type": "application/json"}
        )
        with self.assertRaises(MelhorEnvioInvalidGrant) as caught:
            self.client.refresh_token("fixture-refresh-token")
        self.assertNotIn("sensitive-provider-detail", str(caught.exception))

        self.request.return_value = FakeResponse(302, headers={"Location": "https://evil.example"})
        with self.assertRaises(MelhorEnvioUnexpectedRedirect):
            self.client.exchange_code("code")
        self.assertFalse(self.request.call_args.kwargs["allow_redirects"])


class ApiClientTests(ClientBase):
    def test_me_parses_sanitized_account(self):
        self.request.return_value = FakeResponse(200, {
            "id": "779f4d62-c5b4-41e3-b0b0-ae2eb1509825",
            "firstname": "  Maria\n ",
            "lastname": "Teste",
            "email": "conta@example.com",
            "extra": "ignored",
        })
        account = self.client.get_me("fixture-access-token")
        self.assertEqual(
            account.external_id, "779f4d62-c5b4-41e3-b0b0-ae2eb1509825"
        )
        self.assertEqual(account.name, "Maria Teste")
        self.assertEqual(account.email, "conta@example.com")
        args, kwargs = self.last_call()
        self.assertEqual(args[0], "GET")
        self.assertEqual(args[1], "https://sandbox.melhorenvio.com.br/api/v2/me")
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Bearer fixture-access-token"
        )
        self.assertEqual(kwargs["headers"]["Accept"], "application/json")
        self.assertTrue(kwargs["headers"]["User-Agent"])

        for bad in (
            {},
            {"id": "", "email": "a@b.co"},
            {"id": "x", "email": "not-an-email"},
            {"id": "x", "email": "a@b.co", "firstname": 1},
        ):
            with self.subTest(bad=bad):
                self.request.return_value = FakeResponse(200, bad)
                with self.assertRaises(MelhorEnvioInvalidResponse):
                    self.client.get_me("fixture-access-token")

    def test_companies_and_services_strict_parsing(self):
        companies = [{
            "id": 1,
            "name": "Correios",
            "picture": "https://sandbox.melhorenvio.com.br/images/correios.png",
            "services": [{"id": 99, "name": "ignored nested"}],
        }]
        self.request.return_value = FakeResponse(200, companies)
        result = self.client.list_companies("fixture-access-token")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].external_id, 1)
        self.assertEqual(result[0].name, "Correios")
        self.assertEqual(result[0].picture_url, companies[0]["picture"])

        services = [
            {
                "id": 1,
                "name": "PAC",
                "type": "normal",
                "range": "interstate",
                "company": {"id": 1, "name": "Correios"},
            },
            {
                "id": 2,
                "name": "SEDEX",
                "company": {"id": 1, "name": "Correios"},
            },
        ]
        self.request.return_value = FakeResponse(200, services)
        result = self.client.list_services("fixture-access-token")
        self.assertEqual([s.external_id for s in result], [1, 2])
        self.assertEqual(result[0].company_external_id, 1)
        self.assertEqual(result[0].type, "normal")
        self.assertEqual(result[0].range, "interstate")
        self.assertEqual(result[1].type, "")
        self.assertEqual(result[1].range, "")

        for bad in (
            "not-a-list",
            [{"id": True, "name": "X", "picture": None}],
            [{"id": 1, "name": "", "picture": None}],
            [{"id": 1, "name": "X", "picture": "javascript:alert(1)"}],
            [
                {"id": 1, "name": "X", "picture": None},
                {"id": 1, "name": "Y", "picture": None},
            ],
        ):
            with self.subTest(bad=bad):
                self.request.return_value = FakeResponse(200, bad)
                with self.assertRaises(MelhorEnvioInvalidResponse):
                    self.client.list_companies("fixture-access-token")

        for bad in (
            [{"id": 1, "name": "PAC", "company": None}],
            [{"id": 1, "name": "PAC", "company": {"id": "1"}}],
            [{"id": True, "name": "PAC", "company": {"id": 1}}],
        ):
            with self.subTest(bad=bad):
                self.request.return_value = FakeResponse(200, bad)
                with self.assertRaises(MelhorEnvioInvalidResponse):
                    self.client.list_services("fixture-access-token")

    def test_http_errors_are_mapped_separately_without_leaking_body(self):
        cases = (
            (401, MelhorEnvioUnauthorized),
            (403, MelhorEnvioForbidden),
            (404, MelhorEnvioNotFound),
            (409, MelhorEnvioConflict),
            (422, MelhorEnvioUnprocessable),
            (500, MelhorEnvioServerError),
            (503, MelhorEnvioServerError),
        )
        for status, exc_type in cases:
            with self.subTest(status=status):
                self.request.return_value = FakeResponse(
                    status,
                    {"message": "provider-secret-detail", "token": "leak-me"},
                )
                with self.assertRaises(exc_type) as caught:
                    self.client.list_companies("fixture-access-token")
                text = str(caught.exception)
                self.assertNotIn("provider-secret-detail", text)
                self.assertNotIn("leak-me", text)

        self.request.return_value = FakeResponse(
            429,
            {"message": "slow down"},
            {"Retry-After": "120"},
        )
        with self.assertRaises(MelhorEnvioRateLimited) as caught:
            self.client.list_services("fixture-access-token")
        self.assertEqual(caught.exception.retry_after_seconds, 120)

    def test_unprocessable_retains_only_allowlisted_sanitized_fields(self):
        sensitive = (
            "provider-secret-detail",
            "52998224725",
            "Rua Confidencial",
            "token-leak",
            "Peso do pacote 1 não informado",
        )
        self.request.return_value = FakeResponse(
            422,
            {
                "error": {
                    "volumes": [[
                        "Peso do pacote 1 não informado - 52998224725",
                    ]],
                    "from.document": [["CPF 52998224725 inválido"]],
                    "from": {
                        "postal_code": ["CEP 01310-100 inválido"],
                        "street": ["Rua Confidencial"],
                        "secret": ["token-leak"],
                    },
                    "options.invoice.key": [["Chave inválida"]],
                    "options": {"token": ["token-leak"]},
                    "unknown_field": ["Rua Confidencial"],
                    "token": ["token-leak"],
                },
                "message": "provider-secret-detail",
                "cpf": "52998224725",
            },
        )
        with self.assertRaises(MelhorEnvioUnprocessable) as caught:
            self.client.add_to_cart("fixture-token", {"service": 3})
        exc = caught.exception
        self.assertEqual(exc.http_status, 422)
        self.assertEqual(
            exc.validation_fields,
            (
                "from.document",
                "from.postal_code",
                "options.invoice.key",
                "volumes",
            ),
        )
        text = str(exc)
        for secret in sensitive:
            self.assertNotIn(secret, text)

        for response in (
            FakeResponse(422, "not json"),
            FakeResponse(422, {"message": "provider-secret-detail"}),
            FakeResponse(422, {"error": {"token": ["token-leak"]}}),
        ):
            with self.subTest(response=response):
                self.request.return_value = response
                with self.assertRaises(MelhorEnvioUnprocessable) as caught:
                    self.client.add_to_cart("fixture-token", {"service": 3})
                self.assertEqual(caught.exception.http_status, 422)
                self.assertEqual(caught.exception.validation_fields, ())
                for secret in sensitive:
                    self.assertNotIn(secret, str(caught.exception))

    def test_timeouts_network_invalid_json_schema_and_size(self):
        self.request.side_effect = requests.Timeout("raw-detail")
        with self.assertRaises(MelhorEnvioTimeout) as caught:
            self.client.get_me("fixture-access-token")
        self.assertNotIn("raw-detail", str(caught.exception))

        self.request.side_effect = requests.ConnectionError("raw-detail")
        with self.assertRaises(MelhorEnvioNetworkError):
            self.client.get_me("fixture-access-token")

        self.request.side_effect = None
        for response in (
            FakeResponse(200, "not json"),
            FakeResponse(200, '{"x": NaN}'),
            FakeResponse(200, {"unexpected": True}),
            FakeResponse(200, {"id": "x", "email": "a@b.co"},
                         {"Content-Type": "text/html"}),
            FakeResponse(200, chunks=[b"[" + b" " * 20]),
        ):
            with self.subTest(response=response):
                self.request.return_value = response
                with self.assertRaises(MelhorEnvioInvalidResponse):
                    self.client.get_me("fixture-access-token")
        self.request.return_value = FakeResponse(
            200, b"x" * (2 * 1024 * 1024 + 10),
            {"Content-Type": "application/json",
             "Content-Length": str(2 * 1024 * 1024 + 10)},
        )
        with self.assertRaises(MelhorEnvioInvalidResponse):
            self.client.get_me("fixture-access-token")

        self.request.return_value = FakeResponse(200, {
            "id": "x", "email": "a@b.co",
        }, {"Content-Type": "application/json; charset=utf-8"})
        self.assertEqual(self.client.get_me("token").external_id, "x")
