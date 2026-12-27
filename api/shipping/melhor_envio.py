from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
import json
import re
from urllib.parse import urlencode, urlsplit

import requests

from .melhor_envio_config import (
    CALCULATE_PATH,
    CART_PATH,
    CHECKOUT_PATH,
    COMPANIES_PATH,
    DEFAULT_ACCESS_TOKEN_LIFETIME_SECONDS,
    DEFAULT_REFRESH_TOKEN_LIFETIME_SECONDS,
    GENERATE_PATH,
    ME_PATH,
    OAUTH_AUTHORIZE_PATH,
    OAUTH_TOKEN_PATH,
    PRINT_PATH,
    REQUIRED_SCOPES,
    SERVICES_PATH,
    TRACKING_PATH,
)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_TOKEN_LENGTH = 8192
MAX_TOKEN_LIFETIME_SECONDS = 400 * 24 * 60 * 60
MAX_ITEMS = 2000
MAX_SCOPE_COUNT = 64
MAX_QUOTE_ITEMS = 500
MAX_QUOTE_PACKAGES = 100
MAX_QUOTE_PACKAGE_PRODUCTS = 500
MAX_MONEY = Decimal("9999999999.99")
MAX_DELIVERY_TIME = 3650
MAX_PACKAGE_WEIGHT = Decimal("99999.999")
MONEY_PATTERN = re.compile(r"^(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,2})?$")
WEIGHT_PATTERN = re.compile(r"^(?:0|[1-9][0-9]{0,4})(?:\.[0-9]{1,3})?$")
SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
ACCOUNT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CONTROL_PATTERN = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
MAX_VALIDATION_ERROR_FIELDS = 32
MAX_VALIDATION_FIELD_PATH = 80
CART_VALIDATION_FIELDS = {
    "service": frozenset(),
    "agency": frozenset(),
    "from": frozenset(
        {
            "name",
            "phone",
            "email",
            "document",
            "company_document",
            "state_register",
            "economic_activity_code",
            "address",
            "complement",
            "number",
            "district",
            "city",
            "country_id",
            "postal_code",
            "state_abbr",
            "note",
        }
    ),
    "to": frozenset(
        {
            "name",
            "phone",
            "email",
            "document",
            "company_document",
            "state_register",
            "economic_activity_code",
            "address",
            "complement",
            "number",
            "district",
            "city",
            "country_id",
            "postal_code",
            "state_abbr",
            "note",
        }
    ),
    "products": frozenset({"name", "quantity", "unitary_value"}),
    "volumes": frozenset({"height", "width", "length", "weight"}),
    "options": frozenset(
        {
            "insurance_value",
            "receipt",
            "own_hand",
            "reverse",
            "non_commercial",
            "invoice",
            "dce",
            "platform",
            "plataform",
            "reminder",
            "tags",
        }
    ),
}
CART_VALIDATION_NESTED_FIELDS = frozenset(
    {
        "options.invoice.key",
        "options.invoice.xml_content",
        "options.dce.key",
    }
)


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
    def __init__(self, message, *, http_status=422, validation_fields=()):
        self.http_status = (
            http_status
            if isinstance(http_status, int)
            and not isinstance(http_status, bool)
            and 400 <= http_status <= 599
            else None
        )
        self.validation_fields = sanitize_validation_fields(validation_fields)
        super().__init__(message)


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


@dataclass(frozen=True)
class CartShipmentInfo:
    id: str
    protocol: str
    price: Decimal
    status: str


@dataclass(frozen=True)
class CheckoutShipmentInfo:
    id: str
    status: str
    price: Decimal


@dataclass(frozen=True)
class PurchaseInfo:
    id: str
    total: Decimal
    status: str
    shipments: tuple[CheckoutShipmentInfo, ...]


@dataclass(frozen=True)
class TrackingInfo:
    id: str
    status: str
    tracking_code: str | None
    tracking_url: str | None
    protocol: str
    posted_at: str | None
    delivered_at: str | None


def _clean_text(value, maximum):
    if not isinstance(value, str):
        return None
    cleaned = CONTROL_PATTERN.sub(" ", value)
    cleaned = " ".join(cleaned.split())
    cleaned = cleaned.strip()[:maximum]
    return cleaned or None


def sanitize_provider_text(value, maximum=255):
    return _clean_text(value, maximum)


def _sanitize_validation_field(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= MAX_VALIDATION_FIELD_PATH
        or CONTROL_PATTERN.search(value)
    ):
        return None
    parts = value.split(".")
    if not 1 <= len(parts) <= 3:
        return None
    if any(
        not re.fullmatch(r"[a-z][a-z0-9_]*", part)
        for part in parts
    ):
        return None
    root = parts[0]
    allowed = CART_VALIDATION_FIELDS.get(root)
    if allowed is None:
        return None
    if len(parts) == 1:
        return root
    if parts[1] not in allowed:
        return None
    path = ".".join(parts)
    if len(parts) == 2:
        return path
    return path if path in CART_VALIDATION_NESTED_FIELDS else None


def sanitize_validation_fields(values):
    if isinstance(values, str):
        values = (values,)
    if not isinstance(values, (list, tuple, set, frozenset)):
        return ()
    cleaned = set()
    for value in values:
        path = _sanitize_validation_field(value)
        if path is not None:
            cleaned.add(path)
    return tuple(sorted(cleaned)[:MAX_VALIDATION_ERROR_FIELDS])


def _collect_validation_fields(node, prefix, paths, depth):
    if depth > 2 or len(paths) >= MAX_VALIDATION_ERROR_FIELDS * 2:
        return
    for key, value in node.items():
        if len(paths) >= MAX_VALIDATION_ERROR_FIELDS * 2:
            break
        if not isinstance(key, str):
            continue
        raw_path = ".".join((*prefix, key)) if prefix else key
        if isinstance(value, dict) and depth < 2:
            _collect_validation_fields(
                value, (*prefix, key), paths, depth + 1
            )
        else:
            paths.append(raw_path)


def _extract_validation_fields(data):
    if not isinstance(data, dict):
        return ()
    container = data.get("error")
    if not isinstance(container, dict):
        container = data.get("errors")
    if not isinstance(container, dict):
        container = data
    paths = []
    _collect_validation_fields(container, (), paths, 0)
    return sanitize_validation_fields(paths)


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


@dataclass(frozen=True)
class ShippingServiceQuote:
    service_id: int
    company_id: int | None
    custom_price: Decimal
    original_price: Decimal
    custom_delivery_time: int
    original_delivery_time: int
    packages: tuple = ()

    def __str__(self):
        return f"ShippingServiceQuote({self.service_id})"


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


def encode_provider_json(value):
    """Encode JSON without converting Decimal values to float."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Decimal não finito.")
        text = format(value, "f")
        if value == 0 and text.startswith("-"):
            text = text[1:]
        return text
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(encode_provider_json(item) for item in value) + "]"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Chave JSON inválida.")
            parts.append(
                json.dumps(key, ensure_ascii=False)
                + ":"
                + encode_provider_json(item)
            )
        return "{" + ",".join(parts) + "}"
    raise TypeError("Tipo JSON inválido.")


def _parse_quote_money(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        if not MONEY_PATTERN.fullmatch(value):
            return None
        try:
            parsed = Decimal(value)
        except Exception:
            return None
    elif isinstance(value, int):
        if value < 0:
            return None
        parsed = Decimal(value)
    elif isinstance(value, Decimal):
        if not value.is_finite() or value < 0:
            return None
        if value.as_tuple().exponent < -2:
            return None
        parsed = value
    else:
        return None
    if not parsed.is_finite() or parsed < 0 or parsed > MAX_MONEY:
        return None
    return parsed.quantize(Decimal("0.01"))


def _parse_quote_weight(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        if not WEIGHT_PATTERN.fullmatch(value):
            return None
        try:
            parsed = Decimal(value)
        except Exception:
            return None
    elif isinstance(value, int):
        if value <= 0:
            return None
        parsed = Decimal(value)
    elif isinstance(value, Decimal):
        if not value.is_finite() or value <= 0:
            return None
        if value.as_tuple().exponent < -3:
            return None
        parsed = value
    else:
        return None
    if not parsed.is_finite() or parsed <= 0 or parsed > MAX_PACKAGE_WEIGHT:
        return None
    return parsed.quantize(Decimal("0.001"))


def _parse_quote_delivery_time(value):
    if not _is_int(value, minimum=0, maximum=MAX_DELIVERY_TIME):
        return None
    return value


def _parse_quote_package(raw):
    if not isinstance(raw, dict):
        return None
    dimensions = raw.get("dimensions")
    if not isinstance(dimensions, dict):
        return None
    parsed_dims = {}
    for key in ("height", "width", "length"):
        value = dimensions.get(key)
        if not _is_int(value, minimum=1, maximum=2**31 - 1):
            return None
        parsed_dims[key] = value
    weight = _parse_quote_weight(raw.get("weight"))
    insurance = _parse_quote_money(raw.get("insurance_value"))
    if weight is None or insurance is None:
        return None
    fmt = raw.get("format")
    if fmt is not None:
        if not isinstance(fmt, str):
            return None
        fmt = _clean_text(fmt, 32) or ""
    else:
        fmt = ""
    raw_products = raw.get("products")
    if raw_products is None:
        raw_products = []
    if (
        not isinstance(raw_products, list)
        or len(raw_products) > MAX_QUOTE_PACKAGE_PRODUCTS
    ):
        return None
    products = []
    for product in raw_products:
        if not isinstance(product, dict):
            return None
        raw_id = product.get("id")
        if isinstance(raw_id, str):
            product_id = _clean_text(raw_id, 128)
        elif _is_int(raw_id, minimum=0, maximum=2**63 - 1):
            product_id = str(raw_id)
        else:
            product_id = None
        quantity = product.get("quantity")
        if product_id is None or not _is_int(
            quantity, minimum=1, maximum=2**31 - 1
        ):
            return None
        products.append({"id": product_id, "quantity": quantity})
    return {
        "format": fmt,
        "dimensions": parsed_dims,
        "weight": format(weight, ".3f"),
        "insurance_value": format(insurance, ".2f"),
        "products": products,
    }


def parse_shipping_quote_response(data, *, expected_insurance):
    """Normalize valid quote services, dropping individual invalid entries."""
    if (
        not isinstance(data, list)
        or len(data) > MAX_QUOTE_ITEMS
        or not isinstance(expected_insurance, Decimal)
        or not expected_insurance.is_finite()
        or expected_insurance < 0
    ):
        raise MelhorEnvioInvalidResponse("Resposta de cotação inválida.")
    expected = expected_insurance.quantize(Decimal("0.01"))
    parsed_by_id = {}
    duplicate_ids = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        service_id = item.get("id")
        if not _is_int(service_id, minimum=1, maximum=2**63 - 1):
            continue
        if service_id in parsed_by_id or service_id in duplicate_ids:
            duplicate_ids.add(service_id)
            parsed_by_id.pop(service_id, None)
            continue
        company_id = None
        if "company" in item and item["company"] is not None:
            company = item["company"]
            if not isinstance(company, dict):
                continue
            company_id = company.get("id")
            if not _is_int(company_id, minimum=1, maximum=2**63 - 1):
                continue
        custom_price = _parse_quote_money(item.get("custom_price"))
        original_price = _parse_quote_money(item.get("price"))
        custom_time = _parse_quote_delivery_time(
            item.get("custom_delivery_time")
        )
        original_time = _parse_quote_delivery_time(item.get("delivery_time"))
        if (
            custom_price is None
            or original_price is None
            or custom_time is None
            or original_time is None
        ):
            continue
        raw_packages = item.get("packages")
        if (
            not isinstance(raw_packages, list)
            or not 1 <= len(raw_packages) <= MAX_QUOTE_PACKAGES
        ):
            continue
        packages = []
        invalid_package = False
        insured_total = Decimal("0.00")
        for raw_package in raw_packages:
            package = _parse_quote_package(raw_package)
            if package is None:
                invalid_package = True
                break
            insured_total += Decimal(package["insurance_value"])
            packages.append(package)
        if invalid_package or insured_total != expected:
            continue
        parsed_by_id[service_id] = ShippingServiceQuote(
            service_id=service_id,
            company_id=company_id,
            custom_price=custom_price,
            original_price=original_price,
            custom_delivery_time=custom_time,
            original_delivery_time=original_time,
            packages=tuple(packages),
        )
    result = [
        value
        for service_id, value in parsed_by_id.items()
        if service_id not in duplicate_ids
    ]
    if data and not result:
        raise MelhorEnvioInvalidResponse("Resposta de cotação inválida.")
    return result


def _parse_external_id(value):
    if isinstance(value, str):
        cleaned = value.strip()
        if ACCOUNT_ID_PATTERN.fullmatch(cleaned):
            return cleaned
    elif _is_int(value):
        return str(value)
    return None


def _order_id_list(order_ids):
    if (
        not isinstance(order_ids, (list, tuple))
        or not 1 <= len(order_ids) <= MAX_ITEMS
    ):
        raise MelhorEnvioInvalidResponse("Requisição inválida.")
    seen = set()
    for item in order_ids:
        if not isinstance(item, str) or not ACCOUNT_ID_PATTERN.fullmatch(item):
            raise MelhorEnvioInvalidResponse("Requisição inválida.")
        if item in seen:
            raise MelhorEnvioInvalidResponse("Requisição inválida.")
        seen.add(item)
    return list(order_ids)


def _parse_cart_shipment(data):
    if not isinstance(data, dict):
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    shipment_id = _parse_external_id(data.get("id"))
    protocol = _clean_text(data.get("protocol"), 64)
    price = _parse_quote_money(data.get("price"))
    status = _clean_text(data.get("status"), 64)
    if shipment_id is None or not protocol or price is None or not status:
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    return CartShipmentInfo(
        id=shipment_id, protocol=protocol, price=price, status=status
    )


def _parse_purchase(data):
    if not isinstance(data, dict) or not isinstance(data.get("purchase"), dict):
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    purchase = data["purchase"]
    purchase_id = _parse_external_id(purchase.get("id"))
    total = _parse_quote_money(purchase.get("total"))
    status = _clean_text(purchase.get("status"), 64)
    raw_orders = purchase.get("orders")
    if (
        purchase_id is None
        or total is None
        or not status
        or not isinstance(raw_orders, list)
        or not 1 <= len(raw_orders) <= MAX_ITEMS
    ):
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    shipments = []
    seen = set()
    for item in raw_orders:
        if not isinstance(item, dict):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        order_id = _parse_external_id(item.get("id"))
        order_status = _clean_text(item.get("status"), 64)
        price = _parse_quote_money(item.get("price"))
        if (
            order_id is None
            or order_id in seen
            or not order_status
            or price is None
        ):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        seen.add(order_id)
        shipments.append(
            CheckoutShipmentInfo(id=order_id, status=order_status, price=price)
        )
    return PurchaseInfo(
        id=purchase_id,
        total=total,
        status=status,
        shipments=tuple(shipments),
    )


def _parse_tracking_entry(order_id, entry):
    if not isinstance(entry, dict):
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    status = _clean_text(entry.get("status"), 64)
    if not status:
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    # Unposted shipments (pending/released/generated) may lack tracking data.
    tracking_code = entry.get("tracking")
    if tracking_code is not None:
        if not isinstance(tracking_code, str):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        tracking_code = _clean_text(tracking_code, 64)
    protocol = entry.get("protocol")
    if protocol is None:
        protocol = ""
    elif isinstance(protocol, str):
        protocol = _clean_text(protocol, 64) or ""
    else:
        raise MelhorEnvioInvalidResponse("Resposta inválida.")
    tracking_url = entry.get("url")
    if tracking_url is not None:
        if isinstance(tracking_url, str) and not tracking_url.strip():
            tracking_url = None
        elif not _valid_http_url(tracking_url):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
    timestamps = {}
    for key in ("posted_at", "delivered_at"):
        value = entry.get(key)
        if value is None:
            timestamps[key] = None
        elif isinstance(value, str):
            timestamps[key] = _clean_text(value, 64)
        else:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
    return TrackingInfo(
        id=order_id,
        status=status,
        tracking_code=tracking_code,
        tracking_url=tracking_url,
        protocol=protocol,
        posted_at=timestamps["posted_at"],
        delivered_at=timestamps["delivered_at"],
    )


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

    def _headers(self, access_token=None, *, json_body=False):
        headers = {
            "Accept": "application/json",
            "User-Agent": self.config.user_agent,
        }
        if access_token is not None:
            headers["Authorization"] = f"Bearer {access_token}"
        if json_body:
            headers["Content-Type"] = "application/json"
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

    def _api_post(self, path, access_token, payload, *, success_statuses=(200, 201)):
        token = _token_string(access_token)
        if token is None:
            raise MelhorEnvioUnauthorized("Token ausente.")
        try:
            body = encode_provider_json(payload).encode("utf-8")
        except (TypeError, ValueError, RecursionError):
            raise MelhorEnvioInvalidResponse("Requisição inválida.") from None
        response = self._perform(
            "POST",
            path,
            headers=self._headers(token, json_body=True),
            data=body,
        )
        if response.status_code in success_statuses:
            return self._json_body(response)
        self._raise_for_status(response)
        raise MelhorEnvioInvalidResponse("Resposta inválida.")

    def calculate_shipping(self, access_token, payload):
        data = self._api_post(
            CALCULATE_PATH, access_token, payload, success_statuses=(200,)
        )
        if isinstance(data, dict) and "id" in data:
            # Sandbox returns a bare service object when only one is quoted.
            data = [data]
        if not isinstance(data, list) or len(data) > MAX_QUOTE_ITEMS:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        return data

    def add_to_cart(self, access_token, payload):
        data = self._api_post(CART_PATH, access_token, payload)
        return _parse_cart_shipment(data)

    def purchase_shipments(self, access_token, order_ids):
        ids = _order_id_list(order_ids)
        data = self._api_post(CHECKOUT_PATH, access_token, {"orders": ids})
        return _parse_purchase(data)

    def generate_labels(self, access_token, order_ids):
        ids = _order_id_list(order_ids)
        data = self._api_post(GENERATE_PATH, access_token, {"orders": ids})
        if not isinstance(data, dict) or len(data) > MAX_ITEMS:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        result = {}
        for order_id in ids:
            entry = data.get(order_id)
            if not isinstance(entry, dict) or not isinstance(
                entry.get("status"), bool
            ):
                raise MelhorEnvioInvalidResponse("Resposta inválida.")
            message = _clean_text(entry.get("message"), 255) or ""
            result[order_id] = (entry["status"], message)
        return result

    def print_labels(self, access_token, order_ids, *, mode="public"):
        ids = _order_id_list(order_ids)
        if mode not in ("public", "private"):
            raise MelhorEnvioInvalidResponse("Requisição inválida.")
        data = self._api_post(
            PRINT_PATH, access_token, {"mode": mode, "orders": ids}
        )
        if not isinstance(data, dict):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        url = data.get("url")
        if not _valid_http_url(url, maximum=2000):
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        if urlsplit(url).hostname != urlsplit(self.config.base_url).hostname:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        return url

    def get_tracking(self, access_token, order_ids):
        ids = _order_id_list(order_ids)
        data = self._api_post(TRACKING_PATH, access_token, {"orders": ids})
        if not isinstance(data, dict) or len(data) > MAX_ITEMS:
            raise MelhorEnvioInvalidResponse("Resposta inválida.")
        return {
            order_id: _parse_tracking_entry(order_id, data.get(order_id))
            for order_id in ids
        }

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
            return json.loads(
                body.decode("utf-8"),
                parse_constant=reject_constant,
                parse_float=Decimal,
            )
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
            raise MelhorEnvioUnprocessable(
                "Requisição recusada.", http_status=status
            )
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
            fields = self._validation_fields_for_response(response)
            raise MelhorEnvioUnprocessable(
                "Requisição recusada.",
                http_status=422,
                validation_fields=fields,
            )
        if status == 429:
            retry_after = _retry_after(response)
            self._close(response)
            raise MelhorEnvioRateLimited(retry_after)
        if status >= 500:
            self._close(response)
            raise MelhorEnvioServerError("Provedor indisponível.")
        self._close(response)
        raise MelhorEnvioInvalidResponse("Resposta inválida.")

    def _validation_fields_for_response(self, response):
        try:
            headers = getattr(response, "headers", None) or {}
            content_type = None
            for key, value in headers.items():
                if str(key).lower() == "content-type":
                    content_type = value
                    break
            if (
                not isinstance(content_type, str)
                or content_type.split(";", 1)[0].strip().lower()
                != "application/json"
            ):
                self._close(response)
                return ()
            body = self._read_body(response)
            if not body or len(body) > 16384:
                return ()

            def reject_constant(_value):
                raise ValueError("invalid constant")

            parsed = json.loads(
                body.decode("utf-8"),
                parse_constant=reject_constant,
                parse_float=Decimal,
            )
        except Exception:
            self._close(response)
            return ()
        return _extract_validation_fields(parsed)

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
