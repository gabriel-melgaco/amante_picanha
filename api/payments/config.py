"""Server-only Mercado Pago credentials and fail-closed runtime configuration."""
from dataclasses import dataclass, field
import math
import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

ENVIRONMENTS = ("sandbox", "production")
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_TIMEOUT_SECONDS = 30.0
SELLER_ID_PATTERN = re.compile(r"^[0-9]{1,64}$")


@dataclass(frozen=True)
class MercadoPagoConfig:
    environment: str
    public_key: str = field(repr=False)
    access_token: str = field(repr=False)
    webhook_secret: str = field(repr=False)
    seller_user_id: str
    timeout_seconds: float

    def __str__(self):
        return f"MercadoPagoConfig({self.environment})"


@dataclass(frozen=True)
class PaymentRuntime:
    enabled: bool
    configured: bool
    environment: str
    public_key: str = field(default="", repr=False)
    access_token: str = field(default="", repr=False)
    webhook_secret: str = field(default="", repr=False)
    seller_user_id: str = ""
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    error_code: str = ""

    @property
    def ready(self):
        return bool(self.enabled and self.configured)

    def __str__(self):
        return f"PaymentRuntime({self.environment}, ready={self.ready})"


def _text(value, name, *, max_length=512):
    if not isinstance(value, str):
        raise ImproperlyConfigured(f"{name} deve ser um texto.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ImproperlyConfigured(f"{name} contém caracteres inválidos.")
    cleaned = value.strip()
    if not cleaned:
        raise ImproperlyConfigured(
            f"{name} é obrigatório quando MERCADOPAGO_ENABLED=true."
        )
    if len(cleaned) > max_length:
        raise ImproperlyConfigured(
            f"{name} excede o tamanho máximo permitido."
        )
    return cleaned


def _environment(value):
    if not isinstance(value, str):
        raise ImproperlyConfigured(
            "MERCADOPAGO_ENVIRONMENT deve ser sandbox ou production."
        )
    cleaned = value.strip().lower()
    if cleaned not in ENVIRONMENTS:
        raise ImproperlyConfigured(
            "MERCADOPAGO_ENVIRONMENT deve ser sandbox ou production."
        )
    return cleaned


def _timeout(value):
    if value is None or value == "":
        value = DEFAULT_TIMEOUT_SECONDS
    if isinstance(value, bool):
        raise ImproperlyConfigured(
            "MERCADOPAGO_TIMEOUT_SECONDS deve ser um número positivo limitado."
        )
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        raise ImproperlyConfigured(
            "MERCADOPAGO_TIMEOUT_SECONDS deve ser um número positivo limitado."
        ) from None
    if not math.isfinite(parsed) or parsed <= 0 or parsed > MAX_TIMEOUT_SECONDS:
        raise ImproperlyConfigured(
            "MERCADOPAGO_TIMEOUT_SECONDS deve ser maior que zero e no máximo "
            f"{MAX_TIMEOUT_SECONDS:g} segundos."
        )
    return parsed


def _validated_config(values):
    public_key = _text(values.get("MERCADOPAGO_PUBLIC_KEY", ""), "MERCADOPAGO_PUBLIC_KEY")
    access_token = _text(
        values.get("MERCADOPAGO_ACCESS_TOKEN", ""), "MERCADOPAGO_ACCESS_TOKEN"
    )
    webhook_secret = _text(
        values.get("MERCADOPAGO_WEBHOOK_SECRET", ""), "MERCADOPAGO_WEBHOOK_SECRET"
    )
    if webhook_secret == public_key:
        raise ImproperlyConfigured(
            "MERCADOPAGO_WEBHOOK_SECRET deve ser diferente da chave pública."
        )
    if webhook_secret == access_token:
        raise ImproperlyConfigured(
            "MERCADOPAGO_WEBHOOK_SECRET deve ser diferente do access token."
        )
    seller_user_id = _text(
        values.get("MERCADOPAGO_SELLER_USER_ID", ""),
        "MERCADOPAGO_SELLER_USER_ID",
        max_length=64,
    )
    if not SELLER_ID_PATTERN.fullmatch(seller_user_id):
        raise ImproperlyConfigured(
            "MERCADOPAGO_SELLER_USER_ID deve conter apenas números."
        )
    return MercadoPagoConfig(
        environment=_environment(values.get("MERCADOPAGO_ENVIRONMENT", "sandbox")),
        public_key=public_key,
        access_token=access_token,
        webhook_secret=webhook_secret,
        seller_user_id=seller_user_id,
        timeout_seconds=_timeout(values.get("MERCADOPAGO_TIMEOUT_SECONDS")),
    )


def load_mercado_pago_settings(environ):
    if str(environ.get("MERCADOPAGO_ENABLED", "false")).strip().lower() != "true":
        return {
            "MERCADOPAGO_ENABLED": False,
            "MERCADOPAGO_ENVIRONMENT": (
                str(environ.get("MERCADOPAGO_ENVIRONMENT", "sandbox"))
                .strip()
                .lower()
                if str(environ.get("MERCADOPAGO_ENVIRONMENT", "sandbox"))
                .strip()
                .lower()
                in ENVIRONMENTS
                else "sandbox"
            ),
            "MERCADOPAGO_PUBLIC_KEY": "",
            "MERCADOPAGO_ACCESS_TOKEN": "",
            "MERCADOPAGO_WEBHOOK_SECRET": "",
            "MERCADOPAGO_SELLER_USER_ID": "",
            "MERCADOPAGO_TIMEOUT_SECONDS": DEFAULT_TIMEOUT_SECONDS,
        }
    config = _validated_config(environ)
    return {
        "MERCADOPAGO_ENABLED": True,
        "MERCADOPAGO_ENVIRONMENT": config.environment,
        "MERCADOPAGO_PUBLIC_KEY": config.public_key,
        "MERCADOPAGO_ACCESS_TOKEN": config.access_token,
        "MERCADOPAGO_WEBHOOK_SECRET": config.webhook_secret,
        "MERCADOPAGO_SELLER_USER_ID": config.seller_user_id,
        "MERCADOPAGO_TIMEOUT_SECONDS": config.timeout_seconds,
    }


def get_mercado_pago_runtime():
    enabled = bool(getattr(settings, "MERCADOPAGO_ENABLED", False))
    environment = str(
        getattr(settings, "MERCADOPAGO_ENVIRONMENT", "sandbox")
    ).strip().lower()
    if environment not in ENVIRONMENTS:
        environment = "sandbox"
    if not enabled:
        return PaymentRuntime(
            enabled=False,
            configured=False,
            environment=environment,
            error_code="payment_provider_disabled",
        )
    values = {
        "MERCADOPAGO_ENVIRONMENT": environment,
        "MERCADOPAGO_PUBLIC_KEY": getattr(settings, "MERCADOPAGO_PUBLIC_KEY", ""),
        "MERCADOPAGO_ACCESS_TOKEN": getattr(
            settings, "MERCADOPAGO_ACCESS_TOKEN", ""
        ),
        "MERCADOPAGO_WEBHOOK_SECRET": getattr(
            settings, "MERCADOPAGO_WEBHOOK_SECRET", ""
        ),
        "MERCADOPAGO_SELLER_USER_ID": getattr(
            settings, "MERCADOPAGO_SELLER_USER_ID", ""
        ),
        "MERCADOPAGO_TIMEOUT_SECONDS": getattr(
            settings, "MERCADOPAGO_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS
        ),
    }
    try:
        config = _validated_config(values)
    except ImproperlyConfigured:
        return PaymentRuntime(
            enabled=True,
            configured=False,
            environment=environment,
            error_code="payment_provider_not_configured",
        )
    return PaymentRuntime(
        enabled=True,
        configured=True,
        environment=config.environment,
        public_key=config.public_key,
        access_token=config.access_token,
        webhook_secret=config.webhook_secret,
        seller_user_id=config.seller_user_id,
        timeout_seconds=config.timeout_seconds,
    )
