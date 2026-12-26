from dataclasses import dataclass, field
import math
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

ENVIRONMENTS = ("sandbox", "production")
BASE_URLS = {
    "sandbox": "https://sandbox.melhorenvio.com.br",
    "production": "https://melhorenvio.com.br",
}
REQUIRED_SCOPES = (
    "users-read",
    "shipping-companies",
    "shipping-calculate",
    "cart-write",
    "shipping-checkout",
    "shipping-generate",
    "shipping-print",
    "shipping-tracking",
)
OAUTH_AUTHORIZE_PATH = "/oauth/authorize"
OAUTH_TOKEN_PATH = "/oauth/token"
ME_PATH = "/api/v2/me"
COMPANIES_PATH = "/api/v2/me/shipment/companies"
SERVICES_PATH = "/api/v2/me/shipment/services"
CALCULATE_PATH = "/api/v2/me/shipment/calculate"
CART_PATH = "/api/v2/me/cart"
CHECKOUT_PATH = "/api/v2/me/shipment/checkout"
GENERATE_PATH = "/api/v2/me/shipment/generate"
PRINT_PATH = "/api/v2/me/shipment/print"
TRACKING_PATH = "/api/v2/me/shipment/tracking"
SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

DEFAULT_ACCESS_TOKEN_LIFETIME_SECONDS = 30 * 24 * 60 * 60
DEFAULT_REFRESH_TOKEN_LIFETIME_SECONDS = 45 * 24 * 60 * 60
ACCESS_TOKEN_REFRESH_SKEW_SECONDS = 24 * 60 * 60
REFRESH_LEASE_SECONDS = 60
OAUTH_STATE_TTL_SECONDS = 10 * 60

DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_READ_TIMEOUT_SECONDS = 20.0
MAX_CONNECT_TIMEOUT_SECONDS = 10.0
MAX_READ_TIMEOUT_SECONDS = 60.0
MAX_ENCRYPTION_KEYS = 10

INTERNAL_ERROR_CODES = frozenset(
    {
        "melhor_envio_disabled",
        "melhor_envio_not_configured",
        "melhor_envio_not_connected",
        "melhor_envio_already_connected",
        "melhor_envio_oauth_state_invalid",
        "melhor_envio_oauth_denied",
        "melhor_envio_reauthorization_required",
        "melhor_envio_provider_timeout",
        "melhor_envio_provider_unavailable",
        "melhor_envio_provider_server_error",
        "melhor_envio_rate_limited",
        "melhor_envio_invalid_response",
        "melhor_envio_version_conflict",
        "melhor_envio_service_not_found",
        "melhor_envio_service_unavailable",
    }
)
CONNECTION_ERROR_CODES = frozenset(
    {
        "melhor_envio_reauthorization_required",
        "melhor_envio_provider_timeout",
        "melhor_envio_provider_unavailable",
        "melhor_envio_provider_network",
        "melhor_envio_provider_server_error",
        "melhor_envio_rate_limited",
        "melhor_envio_invalid_response",
    }
)
CALLBACK_RESULT_CODES = frozenset(
    {
        "connected",
        "oauth_denied",
        "oauth_state_invalid",
        "provider_unavailable",
        "provider_timeout",
        "rate_limited",
        "invalid_response",
        "reauthorization_required",
        "not_configured",
        "already_connected",
    }
)


@dataclass(frozen=True)
class MelhorEnvioConfig:
    environment: str
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    user_agent: str
    encryption_keys: tuple[str, ...] = field(repr=False)
    connect_timeout: float
    read_timeout: float

    @property
    def base_url(self):
        return BASE_URLS[self.environment]

    def __str__(self):
        return f"MelhorEnvioConfig({self.environment})"


def scopes_satisfy(scopes):
    if not isinstance(scopes, (list, tuple)):
        return False
    if any(
        not isinstance(scope, str) or not SCOPE_PATTERN.fullmatch(scope)
        for scope in scopes
    ):
        return False
    return set(REQUIRED_SCOPES).issubset(set(scopes))


def _required_text(value, name, *, max_length):
    if not isinstance(value, str):
        raise ImproperlyConfigured(f"{name} deve ser um texto.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ImproperlyConfigured(f"{name} contém caracteres inválidos.")
    cleaned = value.strip()
    if not cleaned:
        raise ImproperlyConfigured(
            f"{name} é obrigatório quando MELHOR_ENVIO_ENABLED=true."
        )
    if len(cleaned) > max_length:
        raise ImproperlyConfigured(
            f"{name} excede o tamanho máximo permitido."
        )
    return cleaned


def _redirect_uri(value, environment):
    uri = _required_text(value, "MELHOR_ENVIO_REDIRECT_URI", max_length=500)
    if any(char.isspace() for char in uri):
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI não pode conter espaços."
        )
    parsed = urlsplit(uri)
    if not parsed.scheme or not parsed.netloc or not parsed.hostname:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI deve ser uma URL absoluta."
        )
    if parsed.scheme not in ("http", "https"):
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI deve usar http ou https."
        )
    if environment == "production" and parsed.scheme != "https":
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI deve usar HTTPS em produção."
        )
    if parsed.fragment:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI não pode conter fragmento."
        )
    if parsed.username is not None or parsed.password is not None:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI não pode conter credenciais."
        )
    try:
        parsed.port
    except ValueError:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_REDIRECT_URI contém uma porta inválida."
        ) from None
    return uri


def _encryption_keys(value):
    if isinstance(value, str):
        raw_keys = value.split(",")
    elif isinstance(value, (list, tuple)):
        raw_keys = list(value)
    else:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS deve ser uma lista de "
            "chaves Fernet separadas por vírgula."
        )
    if not raw_keys:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS é obrigatório quando "
            "MELHOR_ENVIO_ENABLED=true."
        )
    if len(raw_keys) > MAX_ENCRYPTION_KEYS:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS excede o máximo de chaves."
        )
    keys = []
    for raw_key in raw_keys:
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise ImproperlyConfigured(
                "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS contém uma chave vazia."
            )
        key = raw_key.strip()
        try:
            Fernet(key.encode("ascii"))
        except Exception:
            raise ImproperlyConfigured(
                "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS contém uma chave "
                "Fernet inválida."
            ) from None
        keys.append(key)
    return tuple(keys)


def _timeout(value, name, default, maximum):
    if value is None or value == "":
        value = default
    if isinstance(value, bool):
        raise ImproperlyConfigured(
            f"{name} deve ser um número positivo limitado."
        )
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        raise ImproperlyConfigured(
            f"{name} deve ser um número positivo limitado."
        ) from None
    if not math.isfinite(parsed) or parsed <= 0 or parsed > maximum:
        raise ImproperlyConfigured(
            f"{name} deve ser maior que zero e no máximo {maximum:g} segundos."
        )
    return parsed


def _validated_config(values):
    environment_raw = values.get("MELHOR_ENVIO_ENVIRONMENT", "sandbox")
    environment = _required_text(
        environment_raw, "MELHOR_ENVIO_ENVIRONMENT", max_length=16
    ).lower()
    if environment not in ENVIRONMENTS:
        raise ImproperlyConfigured(
            "MELHOR_ENVIO_ENVIRONMENT deve ser sandbox ou production."
        )
    client_id = _required_text(
        values.get("MELHOR_ENVIO_CLIENT_ID", ""),
        "MELHOR_ENVIO_CLIENT_ID",
        max_length=128,
    )
    client_secret = _required_text(
        values.get("MELHOR_ENVIO_CLIENT_SECRET", ""),
        "MELHOR_ENVIO_CLIENT_SECRET",
        max_length=512,
    )
    redirect_uri = _redirect_uri(
        values.get("MELHOR_ENVIO_REDIRECT_URI", ""), environment
    )
    user_agent = _required_text(
        values.get("MELHOR_ENVIO_USER_AGENT", ""),
        "MELHOR_ENVIO_USER_AGENT",
        max_length=255,
    )
    encryption_keys = _encryption_keys(
        values.get("MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS", "")
    )
    connect_timeout = _timeout(
        values.get("MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS"),
        "MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS",
        DEFAULT_CONNECT_TIMEOUT_SECONDS,
        MAX_CONNECT_TIMEOUT_SECONDS,
    )
    read_timeout = _timeout(
        values.get("MELHOR_ENVIO_READ_TIMEOUT_SECONDS"),
        "MELHOR_ENVIO_READ_TIMEOUT_SECONDS",
        DEFAULT_READ_TIMEOUT_SECONDS,
        MAX_READ_TIMEOUT_SECONDS,
    )
    return MelhorEnvioConfig(
        environment=environment,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        user_agent=user_agent,
        encryption_keys=encryption_keys,
        connect_timeout=connect_timeout,
        read_timeout=read_timeout,
    )


def _safe_environment(value):
    if isinstance(value, str) and value.strip().lower() in ENVIRONMENTS:
        return value.strip().lower()
    return "sandbox"


def load_melhor_envio_settings(environ):
    enabled = str(environ.get("MELHOR_ENVIO_ENABLED", "false")).strip().lower() == "true"
    if enabled:
        config = _validated_config(environ)
        return {
            "MELHOR_ENVIO_ENABLED": True,
            "MELHOR_ENVIO_ENVIRONMENT": config.environment,
            "MELHOR_ENVIO_CLIENT_ID": config.client_id,
            "MELHOR_ENVIO_CLIENT_SECRET": config.client_secret,
            "MELHOR_ENVIO_REDIRECT_URI": config.redirect_uri,
            "MELHOR_ENVIO_USER_AGENT": config.user_agent,
            "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": list(config.encryption_keys),
            "MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": config.connect_timeout,
            "MELHOR_ENVIO_READ_TIMEOUT_SECONDS": config.read_timeout,
        }
    return {
        "MELHOR_ENVIO_ENABLED": False,
        "MELHOR_ENVIO_ENVIRONMENT": _safe_environment(
            environ.get("MELHOR_ENVIO_ENVIRONMENT", "sandbox")
        ),
        "MELHOR_ENVIO_CLIENT_ID": "",
        "MELHOR_ENVIO_CLIENT_SECRET": "",
        "MELHOR_ENVIO_REDIRECT_URI": "",
        "MELHOR_ENVIO_USER_AGENT": "",
        "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": [],
        "MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": DEFAULT_CONNECT_TIMEOUT_SECONDS,
        "MELHOR_ENVIO_READ_TIMEOUT_SECONDS": DEFAULT_READ_TIMEOUT_SECONDS,
    }


def get_melhor_envio_runtime():
    enabled = bool(getattr(settings, "MELHOR_ENVIO_ENABLED", False))
    environment = _safe_environment(
        getattr(settings, "MELHOR_ENVIO_ENVIRONMENT", "sandbox")
    )
    if not enabled:
        return {
            "enabled": False,
            "configured": False,
            "environment": environment,
            "config": None,
        }
    values = {
        "MELHOR_ENVIO_ENVIRONMENT": getattr(
            settings, "MELHOR_ENVIO_ENVIRONMENT", "sandbox"
        ),
        "MELHOR_ENVIO_CLIENT_ID": getattr(
            settings, "MELHOR_ENVIO_CLIENT_ID", ""
        ),
        "MELHOR_ENVIO_CLIENT_SECRET": getattr(
            settings, "MELHOR_ENVIO_CLIENT_SECRET", ""
        ),
        "MELHOR_ENVIO_REDIRECT_URI": getattr(
            settings, "MELHOR_ENVIO_REDIRECT_URI", ""
        ),
        "MELHOR_ENVIO_USER_AGENT": getattr(
            settings, "MELHOR_ENVIO_USER_AGENT", ""
        ),
        "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS": getattr(
            settings, "MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS", []
        ),
        "MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS": getattr(
            settings, "MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS", None
        ),
        "MELHOR_ENVIO_READ_TIMEOUT_SECONDS": getattr(
            settings, "MELHOR_ENVIO_READ_TIMEOUT_SECONDS", None
        ),
    }
    try:
        config = _validated_config(values)
    except ImproperlyConfigured:
        return {
            "enabled": True,
            "configured": False,
            "environment": environment,
            "config": None,
        }
    return {
        "enabled": True,
        "configured": True,
        "environment": config.environment,
        "config": config,
    }
