"""Fixed-boundary ViaCEP lookup with local cache and rate limiting.

The browser never talks to the provider. Only the five public address fields
below leave this module; provider extras, raw bodies and failures do not.

Cache and rate limit use Django's default locmem cache: they are bounded and
per-process until a shared cache is provisioned for a multi-worker rollout.
"""

import http.client
import json
import urllib.error
import urllib.request

from django.conf import settings
from django.core.cache import cache

from .validators import UF_CHOICES

PROVIDER_URL = "https://viacep.com.br/ws/{postal_code}/json/"
CACHE_KEY_PREFIX = "clients:postal-code:v1:"
RATE_KEY_PREFIX = "clients:postal-code-rate:v1:"
CONTRACT_FIELDS = ("postal_code", "street", "district", "city", "state")
MAX_PROVIDER_BODY_BYTES = 8192
ALLOWED_STATES = frozenset(uf for uf, _label in UF_CHOICES)
DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_CACHE_SECONDS = 86400
DEFAULT_RATE_LIMIT = 20
DEFAULT_RATE_WINDOW_SECONDS = 60
# Bounded retries for the atomic add/incr window reopening. Exhaustion is a
# safe refusal, never an unbounded loop or a silent allow.
RATE_LIMIT_ATTEMPTS = 3


class PostalCodeError(Exception):
    """Base class for safe lookup refusals."""


class InvalidPostalCode(PostalCodeError):
    pass


class PostalCodeNotFound(PostalCodeError):
    pass


class PostalCodeUnavailable(PostalCodeError):
    pass


class PostalCodeRateLimited(PostalCodeError):
    def __init__(self, retry_after=None):
        super().__init__("postal code lookup rate limited")
        self.retry_after = retry_after


def _normalize_postal_code(value):
    if (
        not isinstance(value, str)
        or len(value) != 8
        or not value.isascii()
        or not value.isdigit()
    ):
        raise InvalidPostalCode
    return value


def _timeout_seconds():
    try:
        return max(
            0.1,
            float(
                getattr(
                    settings,
                    "CLIENTS_POSTAL_CODE_TIMEOUT_SECONDS",
                    DEFAULT_TIMEOUT_SECONDS,
                )
            ),
        )
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SECONDS


def _cache_seconds():
    try:
        return max(
            0,
            int(
                getattr(
                    settings,
                    "CLIENTS_POSTAL_CODE_CACHE_SECONDS",
                    DEFAULT_CACHE_SECONDS,
                )
            ),
        )
    except (TypeError, ValueError):
        return DEFAULT_CACHE_SECONDS


def _positive_int_setting(name, default):
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return max(1, value)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_limited(response):
    chunks = []
    total = 0
    while total <= MAX_PROVIDER_BODY_BYTES:
        chunk = response.read(
            min(4096, MAX_PROVIDER_BODY_BYTES + 1 - total)
        )
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > MAX_PROVIDER_BODY_BYTES:
        raise PostalCodeUnavailable
    return b"".join(chunks)


def _retry_after(headers):
    raw = headers.get("Retry-After") if headers is not None else None
    if (
        isinstance(raw, str)
        and len(raw) <= 4
        and raw.isascii()
        and raw.isdigit()
    ):
        seconds = int(raw)
        if 1 <= seconds <= 3600:
            return seconds
    return None


def _fetch_provider(postal_code):
    request = urllib.request.Request(
        PROVIDER_URL.format(postal_code=postal_code),
        headers={
            "Accept": "application/json",
            "User-Agent": "AmantePicanha/1.0",
        },
        method="GET",
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=_timeout_seconds()) as response:
            if getattr(response, "status", 200) != 200:
                raise PostalCodeUnavailable
            return _read_limited(response)
    except urllib.error.HTTPError as exc:
        try:
            if exc.code == 404:
                raise PostalCodeNotFound from None
            if exc.code == 429:
                raise PostalCodeRateLimited(
                    retry_after=_retry_after(exc.headers)
                ) from None
            raise PostalCodeUnavailable from None
        finally:
            exc.close()
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        ValueError,
        http.client.HTTPException,
    ):
        raise PostalCodeUnavailable from None


def _decode_provider_body(body):
    if (
        not isinstance(body, (bytes, bytearray))
        or len(body) > MAX_PROVIDER_BODY_BYTES
    ):
        raise PostalCodeUnavailable
    try:
        payload = json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise PostalCodeUnavailable from None
    if not isinstance(payload, dict):
        raise PostalCodeUnavailable
    return payload


def _text_field(payload, key, max_length, *, allow_empty=True):
    value = payload.get(key, "")
    if not isinstance(value, str):
        raise PostalCodeUnavailable
    value = value.strip()
    if (
        len(value) > max_length
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
        or (not allow_empty and not value)
    ):
        raise PostalCodeUnavailable
    return value


def _parse_provider_payload(payload, postal_code):
    if not isinstance(payload, dict):
        raise PostalCodeUnavailable
    error = payload.get("erro", False)
    if error is True or (
        isinstance(error, str) and error.strip().lower() == "true"
    ):
        raise PostalCodeNotFound
    if error is not False and error is not None:
        raise PostalCodeUnavailable

    provider_cep = payload.get("cep")
    if not isinstance(provider_cep, str):
        raise PostalCodeUnavailable
    provider_cep = provider_cep.strip()
    if len(provider_cep) == 9 and provider_cep[5] == "-":
        provider_cep = provider_cep[:5] + provider_cep[6:]
    if provider_cep != postal_code:
        raise PostalCodeUnavailable

    state = payload.get("uf")
    if not isinstance(state, str):
        raise PostalCodeUnavailable
    state = state.strip().upper()
    if state not in ALLOWED_STATES:
        raise PostalCodeUnavailable

    return {
        "postal_code": postal_code,
        "street": _text_field(payload, "logradouro", 255),
        "district": _text_field(payload, "bairro", 120),
        "city": _text_field(payload, "localidade", 120, allow_empty=False),
        "state": state,
    }


def _valid_cached(value, postal_code):
    return (
        isinstance(value, dict)
        and value.get("postal_code") == postal_code
        and all(
            isinstance(value.get(field), str) for field in CONTRACT_FIELDS
        )
    )


def _consume_rate_limit(user_id):
    limit = _positive_int_setting(
        "CLIENTS_POSTAL_CODE_RATE_LIMIT", DEFAULT_RATE_LIMIT
    )
    window = _positive_int_setting(
        "CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS",
        DEFAULT_RATE_WINDOW_SECONDS,
    )
    key = f"{RATE_KEY_PREFIX}{user_id}"
    for _attempt in range(RATE_LIMIT_ATTEMPTS):
        if cache.add(key, 1, timeout=window):
            return
        try:
            count = cache.incr(key)
        except ValueError:
            continue
        if count > limit:
            raise PostalCodeRateLimited(retry_after=window)
        return
    raise PostalCodeRateLimited(retry_after=window)


def lookup_postal_code(postal_code, user_id):
    postal_code = _normalize_postal_code(postal_code)
    cache_key = f"{CACHE_KEY_PREFIX}{postal_code}"
    cached = cache.get(cache_key)
    if _valid_cached(cached, postal_code):
        return {field: cached[field] for field in CONTRACT_FIELDS}

    _consume_rate_limit(user_id)
    payload = _decode_provider_body(_fetch_provider(postal_code))
    result = _parse_provider_payload(payload, postal_code)

    cache_seconds = _cache_seconds()
    if cache_seconds > 0:
        cache.set(cache_key, result, timeout=cache_seconds)
    return dict(result)


__all__ = [
    "InvalidPostalCode",
    "PostalCodeNotFound",
    "PostalCodeRateLimited",
    "PostalCodeUnavailable",
    "lookup_postal_code",
]
