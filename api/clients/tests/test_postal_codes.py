import http.client
import io
import json
import threading
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from django.core.cache import cache
from django.core.cache.backends.locmem import LocMemCache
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
    _retry_after,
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


def run_concurrent_lookups(cache_instance, ceps, user_id):
    start = threading.Barrier(len(ceps), timeout=2)
    results = []
    results_lock = threading.Lock()
    calls = []
    calls_lock = threading.Lock()

    def fake_fetch(cep):
        with calls_lock:
            calls.append(cep)
        return body_for(cep)

    def request(cep):
        try:
            start.wait()
            result = lookup_postal_code(cep, user_id=user_id)
            with results_lock:
                results.append(("ok", result))
        except Exception as exc:
            with results_lock:
                results.append(("error", exc))

    with patch("clients.postal_codes.cache", cache_instance), patch(
        "clients.postal_codes._fetch_provider", side_effect=fake_fetch
    ):
        threads = [
            threading.Thread(target=request, args=(cep,)) for cep in ceps
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
    return results, calls, threads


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


class MemorySocket:
    def __init__(self, payload):
        self.payload = payload

    def makefile(self, *args, **kwargs):
        return io.BytesIO(self.payload)


def chunked_parser_response():
    raw = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        b"zz\r\n"
        b"not-json\r\n"
        b"0\r\n\r\n"
    )
    response = http.client.HTTPResponse(MemorySocket(raw))
    response.begin()
    return response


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

    def test_retry_after_is_bounded_ascii_and_never_raises(self):
        cases = (
            ({"Retry-After": "1"}, 1),
            ({"Retry-After": "30"}, 30),
            ({"Retry-After": "3600"}, 3600),
            ({"Retry-After": "0"}, None),
            ({"Retry-After": "3601"}, None),
            ({"Retry-After": "-1"}, None),
            ({"Retry-After": "３０"}, None),
            ({"Retry-After": "9" * 5000}, None),
            ({"Retry-After": ""}, None),
            ({}, None),
            (None, None),
        )
        for index, (headers, expected) in enumerate(cases):
            with self.subTest(index=index):
                self.assertEqual(_retry_after(headers), expected)

    def test_chunked_parser_failure_is_unavailable(self):
        response = chunked_parser_response()
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=FakeOpener(response=response),
        ):
            with self.assertRaises(PostalCodeUnavailable):
                _fetch_provider("01001000")

    def test_protocol_parser_errors_are_unavailable(self):
        errors = (
            http.client.BadStatusLine("bad status"),
            http.client.LineTooLong("too long"),
            http.client.IncompleteRead(b""),
        )
        for index, error in enumerate(errors):
            with self.subTest(index=index):
                with patch(
                    "clients.postal_codes.urllib.request.build_opener",
                    return_value=FakeOpener(error=error),
                ):
                    with self.assertRaises(PostalCodeUnavailable):
                        _fetch_provider("01001000")

    def test_provider_429_with_oversized_retry_after_is_safe(self):
        error = HTTPError(
            "https://viacep.com.br/ws/01001000/json/",
            429,
            "Too Many Requests",
            {"Retry-After": "9" * 5000},
            None,
        )
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=FakeOpener(error=error),
        ):
            with self.assertRaises(PostalCodeRateLimited) as caught:
                _fetch_provider("01001000")
        self.assertIsNone(caught.exception.retry_after)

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


    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=1,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_concurrent_missing_key_allows_exactly_one_request(self):
        local_cache = LocMemCache("postal-rate-create", {})
        local_cache.clear()

        results, calls, threads = run_concurrent_lookups(
            local_cache,
            ("01001000", "01001001"),
            user_id=71,
        )

        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(len(calls), 1)
        self.assertIn(calls[0], ("01001000", "01001001"))
        self.assertEqual(
            sorted(kind for kind, _value in results), ["error", "ok"]
        )
        error = next(
            value for kind, value in results if kind == "error"
        )
        self.assertIsInstance(error, PostalCodeRateLimited)

    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=2,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_concurrent_increment_inside_window_rejects_only_the_excess(
        self,
    ):
        local_cache = LocMemCache("postal-rate-window", {})
        local_cache.clear()
        key = f"{postal_codes.RATE_KEY_PREFIX}72"
        local_cache.set(key, 1, timeout=60)

        results, calls, threads = run_concurrent_lookups(
            local_cache,
            ("01001000", "01001001"),
            user_id=72,
        )

        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            sorted(kind for kind, _value in results), ["error", "ok"]
        )
        error = next(
            value for kind, value in results if kind == "error"
        )
        self.assertIsInstance(error, PostalCodeRateLimited)
        self.assertEqual(local_cache.get(key), 3)

    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=1,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_normal_expiration_reopens_the_window(self):
        local_cache = LocMemCache("postal-rate-expired", {})
        local_cache.clear()
        key = f"{postal_codes.RATE_KEY_PREFIX}73"
        local_cache.set(key, 1, timeout=0)
        self.assertIsNone(local_cache.get(key))

        with patch("clients.postal_codes.cache", local_cache), patch(
            "clients.postal_codes._fetch_provider",
            return_value=provider_body(),
        ):
            result = lookup_postal_code("01001000", user_id=73)

        self.assertEqual(result, EXPECTED)
        self.assertEqual(local_cache.get(key), 1)

    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=1,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_expiry_race_allows_exactly_one_request(self):
        local_cache = LocMemCache("postal-rate-expiry-race", {})
        local_cache.clear()
        rate_key = f"{postal_codes.RATE_KEY_PREFIX}74"
        local_cache.set(rate_key, 1, timeout=60)

        first_incr = threading.Barrier(2, timeout=2)
        after_delete = threading.Barrier(2, timeout=2)
        after_incr = threading.Barrier(2, timeout=2)
        state = {"first_calls": 0}
        state_lock = threading.Lock()
        original_incr = local_cache.incr

        def instrumented_incr(cache_key, delta=1, version=None):
            with state_lock:
                first = state["first_calls"] < 2
                if first:
                    state["first_calls"] += 1
                    leader = state["first_calls"] == 1
                else:
                    leader = False
            if not first:
                return original_incr(cache_key, delta, version=version)
            first_incr.wait()
            if leader:
                local_cache.delete(rate_key)
            after_delete.wait()
            try:
                return original_incr(cache_key, delta, version=version)
            finally:
                after_incr.wait()

        local_cache.incr = instrumented_incr

        original_set = local_cache.set
        set_barrier = threading.Barrier(2, timeout=2)
        set_state = {"rate_sets": 0}
        set_lock = threading.Lock()

        def instrumented_set(cache_key, value, timeout=None, version=None):
            if cache_key == rate_key:
                with set_lock:
                    first = set_state["rate_sets"] < 2
                    if first:
                        set_state["rate_sets"] += 1
                if first:
                    set_barrier.wait()
            return original_set(
                cache_key, value, timeout=timeout, version=version
            )

        local_cache.set = instrumented_set

        start = threading.Barrier(2, timeout=2)
        results = []
        results_lock = threading.Lock()
        calls = []
        calls_lock = threading.Lock()

        def fake_fetch(cep):
            with calls_lock:
                calls.append(cep)
            return body_for(cep)

        def request(cep):
            try:
                start.wait()
                result = lookup_postal_code(cep, user_id=74)
                with results_lock:
                    results.append(("ok", result))
            except Exception as exc:
                with results_lock:
                    results.append(("error", exc))

        with patch("clients.postal_codes.cache", local_cache), patch(
            "clients.postal_codes._fetch_provider",
            side_effect=fake_fetch,
        ):
            threads = [
                threading.Thread(target=request, args=(cep,))
                for cep in ("01001000", "01001001")
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)

        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(len(calls), 1)
        self.assertIn(calls[0], ("01001000", "01001001"))
        self.assertEqual(set_state["rate_sets"], 0)
        self.assertEqual(
            sorted(kind for kind, _value in results), ["error", "ok"]
        )
        error = next(
            value for kind, value in results if kind == "error"
        )
        self.assertIsInstance(error, PostalCodeRateLimited)

    @override_settings(
        CLIENTS_POSTAL_CODE_RATE_LIMIT=1,
        CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS=60,
    )
    def test_unresolvable_contention_refuses_safely(self):
        class UnresolvableCache:
            def __init__(self):
                self.add_calls = 0
                self.incr_calls = 0
                self.set_calls = 0

            def add(self, *args, **kwargs):
                self.add_calls += 1
                return False

            def incr(self, *args, **kwargs):
                self.incr_calls += 1
                raise ValueError

            def set(self, *args, **kwargs):
                self.set_calls += 1

        fake_cache = UnresolvableCache()
        with patch("clients.postal_codes.cache", fake_cache):
            with self.assertRaises(PostalCodeRateLimited):
                postal_codes._consume_rate_limit(75)

        self.assertEqual(fake_cache.add_calls, 3)
        self.assertEqual(fake_cache.incr_calls, 3)
        self.assertEqual(fake_cache.set_calls, 0)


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

    def test_chunked_parser_failure_is_503_private_json(self):
        self.client.raise_request_exception = False
        parser_response = chunked_parser_response()
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=FakeOpener(response=parser_response),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["code"], "postal_lookup_unavailable"
        )
        self.assert_private(response)
        self.assertNotIn(b"IncompleteRead", response.content)

    def test_provider_429_with_oversized_retry_after_is_safe_429(self):
        self.client.raise_request_exception = False
        error = HTTPError(
            "https://viacep.com.br/ws/01001000/json/",
            429,
            "Too Many Requests",
            {"Retry-After": "9" * 5000},
            None,
        )
        with patch(
            "clients.postal_codes.urllib.request.build_opener",
            return_value=FakeOpener(error=error),
        ):
            response = self.client.get(self.url())

        self.assertEqual(response.status_code, 429)
        self.assertEqual(
            response.json()["code"], "postal_lookup_rate_limited"
        )
        self.assertEqual(response["Retry-After"], "60")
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
