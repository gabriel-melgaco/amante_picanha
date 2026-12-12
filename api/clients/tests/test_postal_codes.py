import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from clients import postal_codes
from clients.models import Address, ClientProfile
from clients.postal_codes import (
    InvalidPostalCode,
    PostalCodeNotFound,
    PostalCodeRateLimited,
    PostalCodeUnavailable,
    _NoRedirect,
    _decode_provider_body,
    _fetch_provider,
    _parse_provider_payload,
    lookup_postal_code,
)
from clients.services import create_address

from .api_utils import ClientsAPITestCase, address_payload

VALID = {
    "cep": "01001-000",
    "logradouro": "Praça da Sé",
    "complemento": "lado ímpar",
    "unidade": "",
    "bairro": "Sé",
    "localidade": "São Paulo",
    "uf": "SP",
    "estado": "São Paulo",
    "regiao": "Sudeste",
    "ibge": "3550308",
    "gia": "1004",
    "ddd": "11",
    "siafi": "7107",
}

EXPECTED = {
    "postal_code": "01001000",
    "street": "Praça da Sé",
    "district": "Sé",
    "city": "São Paulo",
    "state": "SP",
}


def provider_body(**overrides):
    payload = dict(VALID)
    payload.update(overrides)
    return json.dumps(payload).encode()


def body_for(cep):
    return provider_body(cep=f"{cep[:5]}-{cep[5:]}")


class FakeResponse:
    def __init__(self, body=b"", status=200):
        self.body = body
        self.status = status
        self.offset = 0

    def read(self, size=-1):
        if size is None or size < 0:
            chunk = self.body[self.offset :]
        else:
            chunk = self.body[self.offset : self.offset + size]
        self.offset += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def close(self):
        pass


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def open(self, request, timeout=None):
        self.calls.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


class PostalCodeAdapterTests(SimpleTestCase):
    def test_accepts_only_exactly_eight_ascii_digits(self):
        for value in ("01001000", "00000000", "99999999"):
            with self.subTest(value=value):
                self.assertEqual(
                    postal_codes._normalize_postal_code(value), value
                )

        for value in (
            "",
            "0100100",
            "010010000",
            "0100100a",
            "01001-000",
            " 01001000",
            "01001000 ",
            "٠١٠٠١٠٠٠",
            "０１００１０００",
            "0100\u0661000",
            None,
            101001000,
        ):
            with self.subTest(value=value):
                with self.assertRaises(InvalidPostalCode):
                    postal_codes._normalize_postal_code(value)

    @override_settings(CLIENTS_POSTAL_CODE_TIMEOUT_SECONDS=2.5)
    def test_uses_the_fixed_https_url_and_configured_timeout(self):
        opener = FakeOpener(FakeResponse(provider_body()))

        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=opener,
        ):
            body = _fetch_provider("01001000")

        self.assertEqual(body, provider_body())
        request, timeout = opener.calls[0]
        self.assertEqual(
            request.full_url, "https://viacep.com.br/ws/01001000/json/"
        )
        self.assertEqual(timeout, 2.5)

    def test_redirect_handler_refuses_to_follow(self):
        handler = _NoRedirect()
        self.assertIsNone(
            handler.redirect_request(
                None, None, 302, "Found", {}, "https://example.invalid/"
            )
        )

    def test_provider_http_404_is_not_found(self):
        error = HTTPError(
            "https://viacep.com.br/ws/01001000/json/",
            404,
            "Not Found",
            {},
            None,
        )
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=FakeOpener(error=error),
        ):
            with self.assertRaises(PostalCodeNotFound):
                _fetch_provider("01001000")

    def test_provider_http_429_keeps_retry_after(self):
        error = HTTPError(
            "https://viacep.com.br/ws/01001000/json/",
            429,
            "Too Many Requests",
            {"Retry-After": "30"},
            None,
        )
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=FakeOpener(error=error),
        ):
            with self.assertRaises(PostalCodeRateLimited) as caught:
                _fetch_provider("01001000")
        self.assertEqual(caught.exception.retry_after, 30)

    def test_redirect_and_provider_5xx_are_unavailable(self):
        for code in (301, 302, 307, 500, 503):
            with self.subTest(code=code):
                error = HTTPError(
                    "https://viacep.com.br/ws/01001000/json/",
                    code,
                    "error",
                    {},
                    None,
                )
                with patch(
                    "clients.postal_codes.urllib.request.build_opener",
                    return_value=FakeOpener(error=error),
                ):
                    with self.assertRaises(PostalCodeUnavailable):
                        _fetch_provider("01001000")

    def test_timeout_and_network_are_unavailable(self):
        for error in (TimeoutError(), URLError("offline")):
            with self.subTest(error=error):
                with patch(
                    "clients.postal_codes.urllib.request.build_opener",
                    return_value=FakeOpener(error=error),
                ):
                    with self.assertRaises(PostalCodeUnavailable):
                        _fetch_provider("01001000")

    def test_oversized_provider_body_is_refused(self):
        opener = FakeOpener(
            FakeResponse(b"x" * (postal_codes.MAX_PROVIDER_BODY_BYTES + 1))
        )
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=opener,
        ):
            with self.assertRaises(PostalCodeUnavailable):
                _fetch_provider("01001000")

    def test_decode_rejects_invalid_json_oversize_and_non_object(self):
        for body in (
            b"",
            b"{",
            b"[]",
            b"null",
            b"x" * (postal_codes.MAX_PROVIDER_BODY_BYTES + 1),
            b"\xff",
        ):
            with self.subTest(body=body[:20]):
                with self.assertRaises(PostalCodeUnavailable):
                    _decode_provider_body(body)

    def test_parse_success_returns_only_the_five_contract_fields(self):
        parsed = _parse_provider_payload(VALID, "01001000")

        self.assertEqual(parsed, EXPECTED)
        self.assertEqual(set(parsed), set(EXPECTED))

    def test_parse_accepts_plain_and_formatted_provider_cep(self):
        for cep in ("01001000", "01001-000"):
            with self.subTest(cep=cep):
                self.assertEqual(
                    _parse_provider_payload(
                        dict(VALID, cep=cep), "01001000"
                    ),
                    EXPECTED,
                )

    def test_parse_allows_empty_street_and_district(self):
        parsed = _parse_provider_payload(
            dict(VALID, logradouro="", bairro=""), "01001000"
        )

        self.assertEqual(parsed["street"], "")
        self.assertEqual(parsed["district"], "")
        self.assertEqual(parsed["city"], "São Paulo")
        self.assertEqual(parsed["state"], "SP")

    def test_parse_recognizes_both_not_found_markers(self):
        for marker in (True, "true", "True"):
            with self.subTest(marker=marker):
                with self.assertRaises(PostalCodeNotFound):
                    _parse_provider_payload(
                        {"erro": marker}, "01001000"
                    )

    def test_parse_rejects_mismatched_provider_cep(self):
        with self.assertRaises(PostalCodeUnavailable):
            _parse_provider_payload(
                dict(VALID, cep="02002-000"), "01001000"
            )

    def test_parse_rejects_invalid_uf(self):
        for uf in ("", "XX", None, 1, ["SP"]):
            with self.subTest(uf=uf):
                with self.assertRaises(PostalCodeUnavailable):
                    _parse_provider_payload(dict(VALID, uf=uf), "01001000")

    def test_parse_rejects_invalid_types_and_lengths(self):
        cases = (
            dict(cep=101001000),
            dict(logradouro=1),
            dict(bairro=None),
            dict(localidade=None),
            dict(logradouro="x" * 256),
            dict(bairro="x" * 121),
            dict(localidade="x" * 121),
            dict(logradouro="Rua\x00Teste"),
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(PostalCodeUnavailable):
                    _parse_provider_payload(
                        dict(VALID, **overrides), "01001000"
                    )

    def test_parse_rejects_non_object_payload(self):
        with self.assertRaises(PostalCodeUnavailable):
            _parse_provider_payload([], "01001000")


class PostalCodeCacheAndLimitTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()

    def test_cache_hit_skips_provider_and_keeps_versioned_key(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ) as fetch:
            first = lookup_postal_code("01001000", user_id=1)
            second = lookup_postal_code("01001000", user_id=1)

        self.assertEqual(first, EXPECTED)
        self.assertEqual(second, EXPECTED)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(
            cache.get("clients:postal-code:v1:01001000"), EXPECTED
        )

    def test_transient_failure_is_not_cached_as_an_address(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            side_effect=[PostalCodeUnavailable(), provider_body()],
        ) as fetch:
            with self.assertRaises(PostalCodeUnavailable):
                lookup_postal_code("01001000", user_id=1)
            result = lookup_postal_code("01001000", user_id=1)

        self.assertEqual(result, EXPECTED)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(
            cache.get("clients:postal-code:v1:01001000"), EXPECTED
        )

    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=2,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_rate_limit_is_per_user_and_does_not_block_another_user(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            side_effect=body_for,
        ) as fetch:
            lookup_postal_code("01001000", user_id=1)
            lookup_postal_code("01001001", user_id=1)
            with self.assertRaises(PostalCodeRateLimited) as caught:
                lookup_postal_code("01001002", user_id=1)
            lookup_postal_code("01001003", user_id=2)

        self.assertEqual(caught.exception.retry_after, 60)
        self.assertEqual(fetch.call_count, 3)

    @override_settings(CLIENTS_POSTAL_CODE_RATE_LIMIT=1)
    def test_cached_lookup_does_not_consume_the_rate_limit(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ) as fetch:
            lookup_postal_code("01001000", user_id=1)
            lookup_postal_code("01001000", user_id=1)

        self.assertEqual(fetch.call_count, 1)


@override_settings(CLIENTS_POSTAL_CODE_RATE_LIMIT=1000)
class PostalCodeLookupAPITests(ClientsAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_user("postal-lookup@example.com", verified=True)
        self.client.force_login(self.user)

    def url(self, value="01001000"):
        return f"/api/clients/postal-codes/{value}/"

    def test_success_returns_the_exact_private_contract_and_uses_cache(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ) as fetch:
            response = self.client.get(self.url())
            second = self.client.get(self.url())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), EXPECTED)
        self.assertEqual(second.json(), EXPECTED)
        self.assert_private(response)
        self.assertEqual(fetch.call_count, 1)

    def test_invalid_formats_are_400_before_the_provider(self):
        values = (
            "0100100",
            "010010000",
            "0100100a",
            "01001-000",
            "0100100%20",
            quote("٠١٠٠١٠٠٠"),
            quote("０１００１０００"),
        )
        with patch("clients.postal_codes._fetch_provider") as fetch:
            for value in values:
                with self.subTest(value=value):
                    response = self.client.get(self.url(value))
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(
                        response.json()["code"], "validation_error"
                    )
                    self.assertIn("postal_code", response.json()["fields"])
                    self.assert_private(response)
        fetch.assert_not_called()

    def test_not_found_marker_is_404(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=json.dumps({"erro": True}).encode(),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "postal_code_not_found")
        self.assert_private(response)

    def test_provider_failure_is_503_and_not_authentication_disabled(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            side_effect=PostalCodeUnavailable(),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["code"], "postal_lookup_unavailable"
        )
        self.assertNotEqual(
            response.json()["code"], "authentication_api_disabled"
        )
        self.assert_private(response)

    def test_provider_rate_limit_is_429_with_retry_after(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            side_effect=PostalCodeRateLimited(retry_after=30),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 429)
        self.assertEqual(
            response.json()["code"], "postal_lookup_rate_limited"
        )
        self.assertEqual(response["Retry-After"], "30")
        self.assert_private(response)

    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=1,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_local_rate_limit_is_429_and_stops_before_the_provider(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            side_effect=body_for,
        ) as fetch:
            first = self.client.get(self.url("01001000"))
            limited = self.client.get(self.url("01001001"))

        self.assertEqual(first.status_code, 200)
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(
            limited.json()["code"], "postal_lookup_rate_limited"
        )
        self.assertEqual(limited["Retry-After"], "60")
        self.assertEqual(fetch.call_count, 1)

    def test_anonymous_is_401_before_cache_or_provider(self):
        cache.set(
            "clients:postal-code:v1:01001000",
            EXPECTED,
            timeout=60,
        )
        self.client.logout()
        with patch("clients.postal_codes._fetch_provider") as fetch:
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["code"], "authentication_required"
        )
        fetch.assert_not_called()

    def test_unverified_email_is_403_before_provider(self):
        user = self.create_user(
            "postal-unverified@example.com", verified=False
        )
        self.client.force_login(user)
        with patch("clients.postal_codes._fetch_provider") as fetch:
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )
        fetch.assert_not_called()

    def test_does_not_require_a_profile_or_write_anything(self):
        self.assertEqual(ClientProfile.objects.count(), 0)
        self.assertEqual(Address.objects.count(), 0)
        readiness_before = self.client.get(self.readiness_url).json()

        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ClientProfile.objects.count(), 0)
        self.assertEqual(Address.objects.count(), 0)
        self.assertEqual(
            self.client.get(self.readiness_url).json(), readiness_before
        )

    def test_does_not_change_an_existing_profile_or_address(self):
        profile = self.create_profile(self.user)
        address = create_address(self.user, **address_payload())
        profile_updated = profile.updated_at
        address_updated = address.updated_at

        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ):
            response = self.client.get(self.url())

        profile.refresh_from_db()
        address.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(profile.updated_at, profile_updated)
        self.assertEqual(address.updated_at, address_updated)
        self.assertEqual(ClientProfile.objects.count(), 1)
        self.assertEqual(Address.objects.count(), 1)

    def test_post_is_405_with_valid_auth_and_csrf(self):
        response = self.post_json(self.url(), {})

        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["code"], "method_not_allowed")
        self.assert_private(response)

    def test_confirmed_profile_is_not_required_for_lookup(self):
        self.assertFalse(
            ClientProfile.objects.filter(user=self.user).exists()
        )
        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 200)

    def test_provider_payload_with_extra_fields_is_sanitized(self):
        with patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(
                complemento="Apto 1",
                unidade="Bloco A",
                ddd="11",
            ),
        ):
            response = self.client.get(self.url())

        self.assertEqual(set(response.json()), set(EXPECTED))
        self.assertNotIn("complemento", response.json())
        self.assertNotIn("ddd", response.json())
