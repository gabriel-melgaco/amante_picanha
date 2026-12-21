from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import re
from urllib.parse import urlencode, urlsplit

import requests

from .melhor_envio_config import (
    COMPANIES_PATH,
    DEFAULT_ACCESS_TOKEN_LIFETIME_SECONDS,
    DEFAULT_REFRESH_TOKEN_LIFETIME_SECONDS,
    ME_PATH,
    OAUTH_AUTHORIZE_PATH,
    OAUTH_TOKEN_PATH,
    REQUIRED_SCOPES,
    SERVICES_PATH,
)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_TOKEN_LENGTH = 8192
MAX_TOKEN_LIFETIME_SECONDS = 400 * 24 * 60 * 60
MAX_ITEMS = 2000
MAX_SCOPE_COUNT = 64
SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
ACCOUNT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CONTROL_PATTERN = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


class MelhorEnvioError(Exception):
    """Base internal client error with a sanitized message only."""


class MelhorEnvioTimeout(MelhorEnvioError):
    pass


class MelhorEnvioNetworkError(MelhorEnvioError):
    pass


class MelhorEnvioUnauthorized(MelhorEnvioError):
    pass


class MelhorEnvioForbidden(MelhorEnvioError):
    pass


class MelhorEnvioInvalidGrant(MelhorEnvioError):
    pass


class MelhorEnvioNotFound(MelhorEnvioError):
    pass


class MelhorEnvioConflict(MelhorEnvioError):
    pass


class MelhorEnvioUnprocessable(MelhorEnvioError):
    pass


class MelhorEnvioServerError(MelhorEnvioError):
    pass


class MelhorEnvioUnexpectedRedirect(MelhorEnvioError):
    pass


class MelhorEnvioInvalidResponse(MelhorEnvioError):
    pass


class MelhorEnvioRateLimited(MelhorEnvioError):
    def __init__(self, retry_after_seconds=None):
        self.retry_after_seconds = retry_after_seconds
        super().__init__("Melhor Envio rate limit.")


@dataclass(frozen=True)
class TokenSet:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int
    refresh_expires_in: int
    scopes: tuple | None = None

    def __str__(self):
        return "TokenSet(redacted)"


@dataclass(frozen=True)
class AccountInfo:
    external_id: str
    name: str
    email: str


@dataclass(frozen=True)
class CompanyInfo:
    external_id: int
    name: str
    picture_url: str | None


@dataclass(frozen=True)
class ServiceInfo:
    external_id: int
    name: str
    company_external_id: int
    type: str
    range: str


def _clean_text(value, maximum):
    if not isinstance(value, str):
        return None
    cleaned = CONTROL_PATTERN.sub(" ", value)
    cleaned = " ".join(cleaned.split())
    cleaned = cleaned.strip()[:maximum]
    return cleaned or None


def sanitize_provider_text(value, maximum=255):
    return _clean_text(value, maximum)


def _valid_http_url(value, maximum=500):
    if not isinstance(value, str):
        return False
    if len(value) > maximum or CONTROL_PATTERN.search(value):
        return False
    if any(char.isspace() for char in value):
        return False
    parsed = urlsplit(value)
    return bool(
        parsed.scheme in ("http", "https")
        and parsed.netloc
        and parsed.hostname
        and parsed.username is None
        and parsed.password is None
    )


def _is_int(value, *, minimum=0, maximum=2**63 - 1):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and minimum <= value <= maximum
    )


def _token_string(value):
    if not isinstance(value, str) or not value or len(value) > MAX_TOKEN_LENGTH:
        return None
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    return value


def _parse_scopes(value):
    if value is None:
        return None
    if isinstance(value, str):
        raw = value.split()
    elif isinstance(value, list):
        raw = value
    else:
        raise MelhorEnvioInvalidResponse("Escopos inválidos.")
    if len(raw) > MAX_SCOPE_COUNT:
        raise MelhorEnvioInvalidResponse("Escopos inválidos.")
    scopes = []
    for item in raw:
        if not isinstance(item, str) or not SCOPE_PATTERN.fullmatch(item):
            raise MelhorEnvioInvalidResponse("Escopos inválidos.")
        if item not in scopes:
            scopes.append(item)
    return tuple(scopes)


def _parse_token_response(data):
    if not isinstance(data, dict):
        raise MelhorEnvioInvalidResponse("Resposta de token inválida.")
    token_type = data.get("token_type")
    if not isinstance(token_type, str) or token_type.lower() != "bearer":
        raise MelhorEnvioInvalidResponse("Resposta de token inválida.")
    access_token = _token_string(data.get("access_token"))
    refresh_token = _token_string(data.get("refresh_token"))
    if access_token is None or refresh_token is None:
        raise MelhorEnvioInvalidResponse("Resposta de token inválida.")
    expires_in = data.get("expires_in", DEFAULT_ACCESS_TOKEN_LIFETIME_SECONDS)
    if not _is_int(
        expires_in, minimum=1, maximum=MAX_TOKEN_LIFETIME_SECONDS
    ):
        raise MelhorEnvioInvalidResponse("Resposta de token inválida.")
    refresh_expires_in = data.get(
        "refresh_expires_in", DEFAULT_REFRESH_TOKEN_LIFETIME_SECONDS
    )
    if not _is_int(
        refresh_expires_in, minimum=1, maximum=MAX_TOKEN_LIFETIME_SECONDS
    ):
        raise MelhorEnvioInvalidResponse("Resposta de token inválida.")
    scopes = _parse_scopes(data.get("scope"))
    return TokenSet(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        refresh_expires_in=refresh_expires_in,
        scopes=scopes,
    )


def _retry_after(response):
    raw = None
    headers = getattr(response, "headers", None) or {}
    for key, value in headers.items():
        if str(key).lower() == "retry-after":
            raw = value
            break
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        seconds = int(text)
    except ValueError:
        try:
            when = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = int((when - datetime.now(timezone.utc)).total_seconds())
    if seconds <= 0:
        return None
    return min(seconds, 86400)


class MelhorEnvioClient:
    def __init__(self, config, *, session=None):
        self.config = config
        self._session = session if session is not None else requests.Session()

    def authorization_url(self, state):
        if (
            not isinstance(state, str)
            or not state
            or len(state) > 256
            or CONTROL_PATTERN.search(state)
            or any(char.isspace() for char in state)
        ):
            raise ValueError("Estado OAuth inválido.")
        query = urlencode(
            {
                "client_id": self.config.client_id,
                "redirect_uri": self.config.redirect_uri,
                "response_type": "code",
                "scope": " ".join(REQUIRED_SCOPES),
                "state": state,
            }
        )
        return (
            f"{self.config.base_url}{OAUTH_AUTHORIZE_PATH}?{query}"
        )

    def exchange_code(self, code):
        if (
            not isinstance(code, str)
            or not code
            or len(code) > 2048
            or CONTROL_PATTERN.search(code)
            or any(char.isspace() for char in code)
        ):
            raise MelhorEnvioInvalidResponse("Código OAuth inválido.")
        return self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "redirect_uri": self.config.redirect_uri,
                "code": code,
            }
        )

    def refresh_token(self, refresh_token):
        if _token_string(refresh_token) is None:
            raise MelhorEnvioInvalidResponse("Token inválido.")
        return self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "refresh_token": refresh_token,
            }
        )

    def get_me(self, access_token):
        data = self._api_get(ME_PATH, access_token)
        if not isinstance(data, dict):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        raw_id = data.get("id")
        if isinstance(raw_id, str):
            external_id = raw_id.strip()
            if not ACCOUNT_ID_PATTERN.fullmatch(external_id):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
        elif _is_int(raw_id):
            external_id = str(raw_id)
        else:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        email_raw = data.get("email")
        if not isinstance(email_raw, str):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        email = _clean_text(email_raw, 254)
        if not email or not EMAIL_PATTERN.fullmatch(email):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        names = []
        for key in ("firstname", "lastname"):
            value = data.get(key)
            if value is None:
                continue
            if not isinstance(value, str):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            cleaned = _clean_text(value, 128)
            if cleaned:
                names.append(cleaned)
        name = " ".join(names)[:255] or email
        return AccountInfo(external_id=external_id, name=name, email=email)

    def list_companies(self, access_token):
        data = self._api_get(COMPANIES_PATH, access_token)
        if not isinstance(data, list) or len(data) > MAX_ITEMS:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        seen = set()
        companies = []
        for item in data:
            if not isinstance(item, dict):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            external_id = item.get("id")
            if not _is_int(external_id):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            if external_id in seen:
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            seen.add(external_id)
            name = _clean_text(item.get("name"), 255)
            if not name:
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            picture = item.get("picture")
            if picture is not None and not _valid_http_url(picture):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            companies.append(
                CompanyInfo(
                    external_id=external_id,
                    name=name,
                    picture_url=picture,
                )
            )
        return companies

    def list_services(self, access_token):
        data = self._api_get(SERVICES_PATH, access_token)
        if not isinstance(data, list) or len(data) > MAX_ITEMS:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        seen = set()
        services = []
        for item in data:
            if not isinstance(item, dict):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            external_id = item.get("id")
            if not _is_int(external_id):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            if external_id in seen:
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            seen.add(external_id)
            name = _clean_text(item.get("name"), 255)
            if not name:
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            company = item.get("company")
            if not isinstance(company, dict):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            company_id = company.get("id")
            if not _is_int(company_id):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            cleaned = {}
            for key in ("type", "range"):
                value = item.get(key)
                if value is None:
                    cleaned[key] = ""
                elif isinstance(value, str):
                    cleaned[key] = _clean_text(value, 64) or ""
                else:
                    raise MelhorEnvioInvalidResponse("Resposta inválida.")
            services.append(
                ServiceInfo(
                    external_id=external_id,
                    name=name,
                    company_external_id=company_id,
                    type=cleaned["type"],
                    range=cleaned["range"],
                )
            )
        return services

    def _headers(self, access_token=None):
        headers = {
            "Accept": "application/json",
            "User-Agent": self.config.user_agent,
        }
        if access_token is not None:
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def _token_request(self, data):
        response = self._perform(
            "POST",
            OAUTH_TOKEN_PATH,
            headers=self._headers(),
            data=data,
        )
        status = response.status_code
        if status == 200:
            parsed = self._json_body(response)
            return _parse_token_response(parsed)
        self._raise_for_status(response, token_request=True)
        raise MelhorEnvioInvalidResponse("Resposta inválida.")

    def _api_get(self, path, access_token):
        token = _token_string(access_token)
        if token is None:
            raise MelhorEnvioUnauthorized("Token ausente.")
        response = self._perform(
            "GET",
            path,
            headers=self._headers(token),
        )
        if response.status_code == 200:
            return self._json_body(response)
        self._raise_for_status(response)
        raise MelhorEnvioInvalidResponse("Resposta inválida.")

    def _perform(self, method, path, *, headers, data=None):
        url = f"{self.config.base_url}{path}"
        try:
            response = self._session.request(
                method,
                url,
                headers=headers,
                data=data,
                timeout=(
                    self.config.connect_timeout,
                    self.config.read_timeout,
                ),
                allow_redirects=False,
                stream=True,
            )
        except requests.Timeout:
            raise MelhorEnvioTimeout("Tempo limite esgotado.") from None
        except requests.RequestException:
            raise MelhorEnvioNetworkError("Falha de rede.") from None
        except TimeoutError:
            raise MelhorEnvioTimeout("Tempo limite esgotado.") from None
        return response

    def _read_body(self, response):
        if not isinstance(response, requests.Response):
            content = getattr(response, "content", None)
            if isinstance(content, (bytes, bytearray)) and content:
                if len(content) > MAX_RESPONSE_BYTES:
                    self._close(response)
                    raise MelhorEnvioInvalidResponse("Resposta muito grande.")
                self._close(response)
                return bytes(content)
        headers = getattr(response, "headers", None) or {}
        content_length = None
        for key, value in headers.items():
            if str(key).lower() == "content-length":
                content_length = value
                break
        if content_length is not None:
            try:
                if int(content_length) > MAX_RESPONSE_BYTES:
                    self._close(response)
                    raise MelhorEnvioInvalidResponse("Resposta muito grande.")
            except (TypeError, ValueError):
                pass
        if not callable(getattr(response, "iter_content", None)):
            self._close(response)
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        chunks = []
        total = 0
        try:
            iterator = response.iter_content(chunk_size=32768)
            for chunk in iterator:
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise MelhorEnvioInvalidResponse("Resposta muito grande.")
                chunks.append(chunk)
        except MelhorEnvioInvalidResponse:
            self._close(response)
            raise
        except Exception:
            self._close(response)
            raise MelhorEnvioNetworkError("Falha ao ler resposta.") from None
        finally:
            self._close(response)
        return b"".join(chunks)

    @staticmethod
    def _close(response):
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def _json_body(self, response):
        headers = getattr(response, "headers", None) or {}
        content_type = None
        for key, value in headers.items():
            if str(key).lower() == "content-type":
                content_type = value
                break
        if not isinstance(content_type, str):
            self._close(response)
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            self._close(response)
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        body = self._read_body(response)
        if not body:
            raise MelhorEnvioInvalidResponse("Resposta vazia.")

        def reject_constant(_value):
            raise ValueError("invalid constant")

        try:
            return json.loads(body.decode("utf-8"), parse_constant=reject_constant)
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise MelhorEnvioInvalidResponse("JSON inválido.") from None

    def _raise_for_status(self, response, *, token_request=False):
        status = response.status_code
        if 300 <= status < 400:
            self._close(response)
            raise MelhorEnvioUnexpectedRedirect("Redirecionamento inesperado.")
        if status in (400, 401) and token_request:
            error_code = self._error_code(response)
            if error_code == "invalid_grant":
                raise MelhorEnvioInvalidGrant("Autorização inválida.")
            if status == 401:
                raise MelhorEnvioUnauthorized("Não autorizado.")
            raise MelhorEnvioUnprocessable("Requisição recusada.")
        if status == 401:
            self._close(response)
            raise MelhorEnvioUnauthorized("Não autorizado.")
        if status == 403:
            self._close(response)
            raise MelhorEnvioForbidden("Acesso negado.")
        if status == 404:
            self._close(response)
            raise MelhorEnvioNotFound("Recurso não encontrado.")
        if status == 409:
            self._close(response)
            raise MelhorEnvioConflict("Conflito no provedor.")
        if status == 422:
            self._close(response)
            raise MelhorEnvioUnprocessable("Requisição recusada.")
        if status == 429:
            retry_after = _retry_after(response)
            self._close(response)
            raise MelhorEnvioRateLimited(retry_after)
        if status >= 500:
            self._close(response)
            raise MelhorEnvioServerError("Provedor indisponível.")
        self._close(response)
        raise MelhorEnvioInvalidResponse("Resposta inválida.")

    def _error_code(self, response):
        try:
            headers = getattr(response, "headers", None) or {}
            content_type = None
            for key, value in headers.items():
                if str(key).lower() == "content-type":
                    content_type = value
                    break
            if (
                isinstance(content_type, str)
                and content_type.split(";", 1)[0].strip().lower()
                == "application/json"
            ):
                body = self._read_body(response)
                if len(body) <= 16384:
                    parsed = json.loads(body.decode("utf-8"))
                    if isinstance(parsed, dict):
                        error = parsed.get("error")
                        if isinstance(error, str):
                            return error
        except Exception:
            pass
        finally:
            self._close(response)
        return None
