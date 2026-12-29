import hashlib
import json
import math
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import (
    DateTimeField,
    DurationField,
    ExpressionWrapper,
    F,
    Q,
)
from django.utils import timezone

from listings.models import ListingVariant
from orders.models import (
    CommercialLimitReservation,
    Order,
    OrderEmailNotification,
    StockReservation,
)
from orders.notifications import queue_order_email
from orders.services import OrderNotFound, effective_order_deadline
from products.models import StockMovement, Variant
from products.services import InsufficientStock, consume_reserved_stock

from .config import get_mercado_pago_runtime
from .gateway import PaymentProviderError, get_gateway
from .models import (
    PaymentAttempt,
    PaymentIncident,
    PaymentInstallmentRate,
    PaymentOperationRecovery,
    PaymentSettings,
    PaymentWebhookEvent,
)

PIX_VALIDITY_MINUTES = 30
CARD_CHALLENGE_HOLD_MINUTES = 45
CARD_CHALLENGE_REMOTE_MINUTES = 40
MAX_MONEY = Decimal("9999999999.99")
CENT = Decimal("0.01")
RATE_QUANT = Decimal("0.0001")
CONFIG_LOCK_KEY = 0x5041594D  # "PAYM"
MAX_VERSION = 2**31 - 1
MAX_REFERENCE_LENGTH = 64
CARD_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,33}$")
BRAND_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
RATE_PATTERN = re.compile(r"^(0|[1-9][0-9]{0,2})(?:\.([0-9]{1,4}))?$")
ORDER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SAFE_CODE_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")
UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
ALLOWED_MERCADO_PAGO_HOSTS = (
    "mercadopago.com.br",
    "mercadopago.com",
    "mercadopago.com.ar",
)
ACCENTED_HOST_SUFFIXES = tuple(f".{host}" for host in ALLOWED_MERCADO_PAGO_HOSTS)
TRANSIENT_REVIEW_REASONS = frozenset(
    {
        "payment_uncertain",
        "provider_uncertain",
        "cancel_requested",
        "expiry_reconcile",
        "method_change",
        "before_new_attempt",
        "reconciliation_required",
    }
)
TERMINAL_STATUSES = frozenset(
    {
        PaymentAttempt.Status.APPROVED,
        PaymentAttempt.Status.DECLINED,
        PaymentAttempt.Status.CANCELLED,
        PaymentAttempt.Status.EXPIRED,
    }
)
BLOCKING_STATUSES = (
    PaymentAttempt.Status.PREPARING,
    PaymentAttempt.Status.PENDING,
    PaymentAttempt.Status.ACTION_REQUIRED,
    PaymentAttempt.Status.UNCERTAIN,
)
RECONCILABLE_STATUSES = (
    PaymentAttempt.Status.PREPARING,
    PaymentAttempt.Status.PENDING,
    PaymentAttempt.Status.ACTION_REQUIRED,
    PaymentAttempt.Status.UNCERTAIN,
)
PIX_FIELDS = frozenset({"operation_id", "method", "settings_version"})
CARD_FIELDS = PIX_FIELDS | {
    "installments",
    "card_token",
    "payment_method_id",
}
WEBHOOK_ALLOWED_SANITIZED_KEYS = frozenset(
    {
        "action",
        "api_version",
        "type",
        "live_mode",
        "user_id",
        "data",
        "application_id",
        "date_created",
        "version",
        "id",
    }
)
SAFE_EVIDENCE_KEYS = frozenset(
    {
        "source",
        "provider_order_id",
        "provider_transaction_id",
        "provider_status",
        "provider_status_detail",
        "payment_status",
        "payment_status_detail",
        "payment_method_type",
        "installments",
        "installments_cost",
        "attempt_total_amount",
        "provider_total_amount",
        "provider_total_paid_amount",
        "payment_amount",
        "payment_paid_amount",
        "http_status",
        "failure_code",
        "event_id",
    }
)


class PaymentError(Exception):
    """Base payment refusal."""


class PaymentValidationError(PaymentError):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid payment data.")


class PaymentNotFound(PaymentError):
    pass


class PaymentConflict(PaymentError):
    def __init__(
        self,
        code,
        detail,
        *,
        attempt=None,
        retry_after=None,
        options=None,
    ):
        self.code = code
        self.detail = detail
        self.attempt = attempt
        self.retry_after = retry_after
        self.options = options
        super().__init__(detail)


class PaymentUnavailable(PaymentError):
    def __init__(self, code, detail):
        self.code = code
        self.detail = detail
        super().__init__(detail)


class PaymentRateLimited(PaymentError):
    def __init__(self, retry_after):
        self.retry_after = retry_after
        super().__init__("payment_rate_limited")


@dataclass(frozen=True)
class Classification:
    status: str
    failure_code: str = ""
    incident_kind: str = ""
    incident_detail: str = ""
    evidence: dict = None
    provider_order_id: str = ""
    provider_transaction_id: str = ""
    provider_account_id: str = ""
    card_brand: str = ""
    challenge_url: str = ""
    action_required: bool = False
    monetary_mismatches: tuple = ()

    def sanitized_evidence(self):
        return dict(self.evidence or {})


@dataclass(frozen=True)
class ReconciliationOutcome:
    status: str
    reviewed: int = 0


@dataclass(frozen=True)
class RemoteSearchOutcome:
    kind: str
    matches: tuple = ()
    code: str = ""


@dataclass(frozen=True)
class PaymentOperationRecoveryOutcome:
    state: str
    attempt: object = None
    retry_after_seconds: int = 0


def _now():
    return timezone.now()


def _money(value):
    return format(Decimal(value).quantize(CENT), ".2f")


def _rate_text(value):
    return format(Decimal(value).quantize(RATE_QUANT), ".4f")


def _safe_code(value, default="invalid"):
    if isinstance(value, str) and SAFE_CODE_PATTERN.fullmatch(value.strip().lower()):
        return value.strip().lower()[:64]
    return default


def _sha256(value):
    if isinstance(value, bytes):
        raw = value
    else:
        raw = str(value).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _positive_int(value, field, *, minimum=1, maximum=MAX_VERSION):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not minimum <= value <= maximum
    ):
        raise PaymentValidationError(
            {field: [f"Use um inteiro entre {minimum} e {maximum}."]}
        )
    return value


def _boolean(value, field):
    if not isinstance(value, bool):
        raise PaymentValidationError(
            {field: ["Deve ser verdadeiro ou falso."]}
        )
    return value


def _expected_version(value):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= MAX_VERSION
    ):
        raise PaymentValidationError(
            {"expected_version": ["Informe uma versão válida."]}
        )
    return value


def _parse_rate_percent(value, field="rate_percent"):
    if not isinstance(value, str):
        raise PaymentValidationError(
            {field: ["Informe a taxa como texto decimal."]}
        )
    text = value.strip()
    match = RATE_PATTERN.fullmatch(text)
    if match is None:
        raise PaymentValidationError(
            {field: ["Use uma taxa entre 0 e 100 com até 4 casas decimais."]}
        )
    parsed = Decimal(text)
    if parsed < 0 or parsed > Decimal("100"):
        raise PaymentValidationError(
            {field: ["Use uma taxa entre 0 e 100."]}
        )
    return parsed.quantize(RATE_QUANT, rounding=ROUND_HALF_UP)


def compute_plan(base_amount, rate_percent, installments):
    base = Decimal(base_amount).quantize(CENT, rounding=ROUND_HALF_UP)
    rate = Decimal(rate_percent).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)
    count = int(installments)
    surcharge = (
        (base * rate / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
        if rate
        else Decimal("0.00")
    )
    total = (base + surcharge).quantize(CENT, rounding=ROUND_HALF_UP)
    installment_amount = (
        (total / Decimal(count)).quantize(CENT, rounding=ROUND_HALF_UP)
        if count
        else total
    )
    return {
        "base_amount": base,
        "rate_percent": rate,
        "surcharge_amount": surcharge,
        "total_amount": total,
        "installment_amount": installment_amount,
    }


def compute_pix_plan(base_amount, discount_percent):
    base = Decimal(base_amount).quantize(CENT, rounding=ROUND_HALF_UP)
    rate = Decimal(discount_percent).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)
    discount = min(
        (base * rate / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP),
        max(base - CENT, Decimal("0.00")),
    )
    total = base - discount
    return {
        "base_amount": base,
        "rate_percent": rate,
        "surcharge_amount": -discount if discount else Decimal("0.00"),
        "total_amount": total,
        "installment_amount": total,
    }


def _lock_config():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CONFIG_LOCK_KEY])
        return
    list(
        PaymentSettings.objects.select_for_update()
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def get_payment_settings():
    settings_obj, _created = PaymentSettings.objects.get_or_create(pk=1)
    return settings_obj


def _installment_rates(settings_obj):
    return {
        row.installments: row.rate_percent
        for row in PaymentInstallmentRate.objects.filter(settings=settings_obj)
    }


def _validate_settings_changes(changes):
    if not isinstance(changes, dict):
        raise PaymentValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    allowed = {
        "card_enabled",
        "pix_enabled",
        "pix_discount_percent",
        "max_installments",
        "seller_absorbs_installments",
        "store_surcharge_enabled",
        "rates",
    }
    if set(changes) - allowed:
        raise PaymentValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise PaymentValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )
    clean = {}
    if "card_enabled" in changes:
        clean["card_enabled"] = _boolean(
            changes["card_enabled"], "card_enabled"
        )
    if "pix_enabled" in changes:
        clean["pix_enabled"] = _boolean(
            changes["pix_enabled"], "pix_enabled"
        )
    if "pix_discount_percent" in changes:
        discount = _parse_rate_percent(changes["pix_discount_percent"], "pix_discount_percent")
        if discount >= 100:
            raise PaymentValidationError(
                {"pix_discount_percent": ["Use um desconto menor que 100%."]}
            )
        clean["pix_discount_percent"] = discount
    if "seller_absorbs_installments" in changes:
        clean["seller_absorbs_installments"] = _boolean(
            changes["seller_absorbs_installments"],
            "seller_absorbs_installments",
        )
    if "store_surcharge_enabled" in changes:
        clean["store_surcharge_enabled"] = _boolean(
            changes["store_surcharge_enabled"],
            "store_surcharge_enabled",
        )
    if "max_installments" in changes:
        clean["max_installments"] = _positive_int(
            changes["max_installments"],
            "max_installments",
            minimum=0,
            maximum=36,
        )
    if "rates" in changes:
        rates = changes["rates"]
        if not isinstance(rates, list):
            raise PaymentValidationError(
                {"rates": ["Envie a tabela de taxas como lista."]}
            )
        parsed = {}
        for index, item in enumerate(rates):
            if not isinstance(item, dict) or set(item) != {
                "installments",
                "rate_percent",
            }:
                raise PaymentValidationError(
                    {"rates": ["Cada parcela deve ter installments e rate_percent."]}
                )
            installments = _positive_int(
                item["installments"],
                "installments",
                minimum=1,
                maximum=36,
            )
            if installments in parsed:
                raise PaymentValidationError(
                    {"rates": ["Não repita a mesma quantidade de parcelas."]}
                )
            parsed[installments] = _parse_rate_percent(
                item["rate_percent"], "rate_percent"
            )
        clean["rates"] = parsed
    return clean


def update_payment_settings(changes, expected_version):
    expected = _expected_version(expected_version)
    clean = _validate_settings_changes(changes)
    with transaction.atomic():
        _lock_config()
        current = (
            PaymentSettings.objects.select_for_update().filter(pk=1).first()
        )
        if current is None:
            current = PaymentSettings.objects.create(pk=1)
        if current.version != expected:
            raise PaymentConflict(
                "payment_settings_conflict",
                "As configurações mudaram em outra sessão. Recarregue antes de salvar.",
            )
        for field in (
            "card_enabled",
            "pix_enabled",
            "pix_discount_percent",
            "max_installments",
            "seller_absorbs_installments",
            "store_surcharge_enabled",
        ):
            if field in clean:
                setattr(current, field, clean[field])
        rates = (
            clean["rates"]
            if "rates" in clean
            else _installment_rates(current)
        )
        if current.card_enabled and current.max_installments < 1:
            raise PaymentValidationError(
                {"max_installments": ["Habilite cartão apenas com parcelas configuradas."]}
            )
        if current.max_installments == 0:
            if rates:
                raise PaymentValidationError(
                    {"rates": ["Remova as taxas quando o máximo for zero."]}
                )
        else:
            expected_numbers = set(range(1, current.max_installments + 1))
            if set(rates) != expected_numbers:
                raise PaymentValidationError(
                    {
                        "rates": [
                            "Configure explicitamente todas as parcelas de 1 até o máximo."
                        ]
                    }
                )
        if any(number > current.max_installments for number in rates):
            raise PaymentValidationError(
                {"rates": ["A taxa excede o número máximo de parcelas."]}
            )
        if not current.store_surcharge_enabled and any(
            rate != 0 for rate in rates.values()
        ):
            raise PaymentValidationError(
                {
                    "rates": [
                        "Zere as taxas ou habilite explicitamente o acréscimo da loja do comprador."
                    ]
                }
            )
        if "rates" in clean:
            PaymentInstallmentRate.objects.filter(settings=current).delete()
            PaymentInstallmentRate.objects.bulk_create(
                [
                    PaymentInstallmentRate(
                        settings=current,
                        installments=number,
                        rate_percent=rate,
                    )
                    for number, rate in sorted(rates.items())
                ]
            )
        current.version += 1
        current.save(
            update_fields=[
                "card_enabled",
                "pix_enabled",
                "pix_discount_percent",
                "max_installments",
                "seller_absorbs_installments",
                "store_surcharge_enabled",
                "version",
                "updated_at",
            ]
        )
        return current


def _settings_card_ready(settings_obj):
    if not settings_obj.card_enabled:
        return False, "card_disabled"
    if settings_obj.max_installments < 1:
        return False, "configuration_incomplete"
    rates = _installment_rates(settings_obj)
    if set(rates) != set(range(1, settings_obj.max_installments + 1)):
        return False, "configuration_incomplete"
    if not settings_obj.store_surcharge_enabled and any(
        rate != 0 for rate in rates.values()
    ):
        return False, "configuration_incomplete"
    return True, ""


def _multi_installment_block_reason(settings_obj, runtime):
    # Sandbox may exercise configured installments once the store surcharge is
    # explicit; production waits for proof of MP's final buyer total.
    if not settings_obj.store_surcharge_enabled:
        return "store_surcharge_disabled"
    if runtime.environment != "sandbox":
        return "seller_installment_interest_unverified"
    return ""


def public_payment_options(order, *, now=None):
    now = now or _now()
    settings_obj = get_payment_settings()
    runtime = get_mercado_pago_runtime()
    base = Decimal(order.total).quantize(CENT, rounding=ROUND_HALF_UP)
    pix_plan = compute_pix_plan(base, settings_obj.pix_discount_percent)
    pix_ready = bool(settings_obj.pix_enabled and runtime.ready)
    card_ready_setting, card_reason = _settings_card_ready(settings_obj)
    card_ready = bool(card_ready_setting and runtime.ready)
    if not runtime.ready:
        card_reason = runtime.error_code or "payment_provider_not_configured"
    options = {
        "order_id": str(order.pk),
        "settings_version": settings_obj.version,
        "base_amount": _money(base),
        "provider_ready": runtime.ready,
        "pix": {
            "enabled": pix_ready,
            "amount": _money(pix_plan["total_amount"]),
            "discount_percent": _rate_text(settings_obj.pix_discount_percent),
            "expires_minutes": PIX_VALIDITY_MINUTES,
            **(
                {}
                if pix_ready
                else {
                    "reason": (
                        "pix_disabled"
                        if not settings_obj.pix_enabled
                        else (runtime.error_code or "payment_provider_not_configured")
                    )
                }
            ),
        },
        "card": {
            "enabled": card_ready,
            "max_installments": settings_obj.max_installments if card_ready else 0,
            "seller_absorbs_installments": bool(
                settings_obj.seller_absorbs_installments
            ),
            "store_surcharge_enabled": bool(
                settings_obj.store_surcharge_enabled
            ),
            "installments": [],
            "blocked_installments": [],
            **({} if card_ready else {"reason": card_reason}),
        },
    }
    if not card_ready:
        return options
    rates = _installment_rates(settings_obj)
    multi_block_reason = _multi_installment_block_reason(settings_obj, runtime)
    for number in range(1, settings_obj.max_installments + 1):
        rate = rates[number]
        plan = compute_plan(base, rate, number)
        if plan["total_amount"] > MAX_MONEY:
            options["card"]["blocked_installments"].append(
                {
                    "installments": number,
                    "rate_percent": _rate_text(rate),
                    "reason": "amount_limit",
                }
            )
            continue
        if number > 1 and multi_block_reason:
            options["card"]["blocked_installments"].append(
                {
                    "installments": number,
                    "rate_percent": _rate_text(rate),
                    "reason": multi_block_reason,
                }
            )
            continue
        options["card"]["installments"].append(
            {
                "installments": number,
                "rate_percent": _rate_text(rate),
                "base_amount": _money(plan["base_amount"]),
                "surcharge_amount": _money(plan["surcharge_amount"]),
                "total_amount": _money(plan["total_amount"]),
                "installment_amount": _money(plan["installment_amount"]),
            }
        )
    return options


def serialize_payment_config():
    runtime = get_mercado_pago_runtime()
    settings_obj = get_payment_settings()
    return {
        "provider": "mercado_pago",
        "enabled": runtime.ready,
        "environment": runtime.environment,
        "public_key": runtime.public_key if runtime.ready else None,
        "settings_version": settings_obj.version,
    }


def consume_payment_rate_limit(user_id):
    try:
        limit = max(
            1, int(getattr(settings, "PAYMENTS_API_RATE_LIMIT_USER", 20))
        )
        window = max(
            1, int(getattr(settings, "PAYMENTS_API_RATE_WINDOW_SECONDS", 60))
        )
    except (TypeError, ValueError):
        limit, window = 20, 60
    key = f"payments:create:{user_id}"
    for _attempt in range(3):
        if cache.add(key, 1, timeout=window):
            return
        try:
            count = cache.incr(key)
        except ValueError:
            continue
        if count > limit:
            raise PaymentRateLimited(window)
        return
    raise PaymentRateLimited(window)


def parse_payment_attempt_payload(data):
    if not isinstance(data, dict):
        raise PaymentValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    method = data.get("method")
    if method not in (
        PaymentAttempt.Method.PIX,
        PaymentAttempt.Method.CARD,
    ):
        raise PaymentValidationError(
            {"method": ["Escolha Pix ou cartão de crédito."]}
        )
    allowed = (
        CARD_FIELDS
        if method == PaymentAttempt.Method.CARD
        else PIX_FIELDS
    )
    if set(data) - allowed:
        raise PaymentValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    errors = {}
    operation_id = None
    raw_operation = data.get("operation_id")
    if not isinstance(raw_operation, str) or not UUID_PATTERN.fullmatch(
        raw_operation
    ):
        errors["operation_id"] = ["Identificador da operação inválido."]
    else:
        operation_id = uuid.UUID(raw_operation)
    settings_version = None
    raw_version = data.get("settings_version")
    if (
        not isinstance(raw_version, int)
        or isinstance(raw_version, bool)
        or raw_version < 0
    ):
        errors["settings_version"] = ["Informe a versão das opções de pagamento."]
    else:
        settings_version = raw_version
    installments = 1
    card_token = ""
    payment_method_id = ""
    if method == PaymentAttempt.Method.CARD:
        raw_installments = data.get("installments")
        if (
            not isinstance(raw_installments, int)
            or isinstance(raw_installments, bool)
            or not 1 <= raw_installments <= 36
        ):
            errors["installments"] = ["Escolha as parcelas permitidas."]
        else:
            installments = raw_installments
        raw_token = data.get("card_token")
        if not isinstance(raw_token, str) or not CARD_TOKEN_PATTERN.fullmatch(
            raw_token
        ):
            errors["card_token"] = ["Token de cartão inválido."]
        else:
            card_token = raw_token
        raw_brand = data.get("payment_method_id")
        if (
            not isinstance(raw_brand, str)
            or not BRAND_PATTERN.fullmatch(raw_brand)
        ):
            errors["payment_method_id"] = ["Bandeira do cartão inválida."]
        else:
            payment_method_id = raw_brand
    if errors:
        raise PaymentValidationError(errors)
    return {
        "method": method,
        "operation_id": operation_id,
        "settings_version": settings_version,
        "installments": installments,
        "card_token": card_token,
        "payment_method_id": payment_method_id,
    }


def payment_intent_signature(
    *,
    order_id,
    method,
    installments,
    settings_version,
    card_token="",
    payment_method_id="",
):
    payload = {
        "version": 1,
        "order_id": str(order_id),
        "method": method,
        "installments": int(installments),
        "settings_version": int(settings_version),
        "card_token_sha256": _sha256(card_token) if card_token else "",
        "payment_method_id": payment_method_id,
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _order_for_user(user, order_id):
    parsed = uuid.UUID(str(order_id)) if order_id else None
    if parsed is None:
        raise PaymentNotFound("Order not found.")
    order = (
        Order.objects.select_related("user")
        .filter(pk=parsed, user_id=user.pk)
        .first()
    )
    if order is None:
        raise PaymentNotFound("Order not found.")
    return order


def _lock_order_and_resources(order_id):
    order = (
        Order.objects.select_for_update()
        .select_related("user")
        .filter(pk=order_id)
        .first()
    )
    if order is None:
        raise PaymentNotFound("Order not found.")
    # Deterministic order: order -> reservations -> stock/listing resources
    # -> payment attempts. Never lock an attempt before its order.
    list(
        StockReservation.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        CommercialLimitReservation.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    variant_ids = list(
        StockReservation.objects.filter(order_id=order.pk)
        .values_list("variant_id", flat=True)
        .distinct()
        .order_by("variant_id")
    )
    list(
        Variant.objects.select_for_update()
        .filter(pk__in=variant_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    listing_variant_ids = list(
        CommercialLimitReservation.objects.filter(order_id=order.pk)
        .values_list("listing_variant_id", flat=True)
        .distinct()
        .order_by("listing_variant_id")
    )
    list(
        ListingVariant.objects.select_for_update()
        .filter(pk__in=listing_variant_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        PaymentAttempt.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    return order


def _lock_order_and_attempt_for_update(attempt_id):
    """Lock order/resources before the attempt; callers must hold a transaction."""
    current = (
        PaymentAttempt.objects.filter(pk=attempt_id)
        .only("pk", "order_id")
        .first()
    )
    if current is None:
        return None, None
    order = _lock_order_and_resources(current.order_id)
    attempt = (
        PaymentAttempt.objects.select_for_update()
        .select_related("order", "user")
        .filter(pk=attempt_id, order_id=order.pk)
        .first()
    )
    return order, attempt


def _attempt_by_operation(user_id, operation_id, *, lock=False):
    queryset = PaymentAttempt.objects.filter(
        user_id=user_id, operation_id=operation_id
    )
    if lock:
        queryset = queryset.select_for_update()
    return queryset.first()


def _blocking_attempts_for_order(order_id, *, lock=False):
    queryset = PaymentAttempt.objects.filter(
        order_id=order_id, status__in=BLOCKING_STATUSES
    ).order_by("created_at", "pk")
    if lock:
        queryset = queryset.select_for_update()
    return list(queryset)


def _reservations_eligible_locked(order, now, *, allow_expired=False):
    stock = list(
        StockReservation.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
    )
    commercial = list(
        CommercialLimitReservation.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
    )
    if not stock:
        return False
    if any(item.status != StockReservation.Status.ACTIVE for item in stock):
        return False
    if not allow_expired and any(item.expires_at <= now for item in stock):
        return False
    if any(
        item.status != CommercialLimitReservation.Status.ACTIVE
        for item in commercial
    ):
        return False
    if not allow_expired and any(
        item.expires_at <= now for item in commercial
    ):
        return False
    return True


def _extend_order_hold_locked(order, target_deadline, now):
    if order.status != Order.Status.AWAITING_PAYMENT:
        return None
    if order.payment_review_required:
        return None
    if not _reservations_eligible_locked(order, now, allow_expired=True):
        return None
    current_deadline = effective_order_deadline(order)
    new_deadline = max(current_deadline, target_deadline)
    if order.payment_hold_until is None or new_deadline > order.payment_hold_until:
        order.payment_hold_until = new_deadline
        order.save(
            update_fields=["payment_hold_until", "updated_at"]
        )
    StockReservation.objects.filter(
        order_id=order.pk,
        status=StockReservation.Status.ACTIVE,
        expires_at__lt=new_deadline,
    ).update(expires_at=new_deadline, updated_at=now)
    CommercialLimitReservation.objects.filter(
        order_id=order.pk,
        status=CommercialLimitReservation.Status.ACTIVE,
        expires_at__lt=new_deadline,
    ).update(expires_at=new_deadline, updated_at=now)
    return new_deadline


def _sanitize_evidence(evidence):
    clean = {}
    for key, value in (evidence or {}).items():
        if key not in SAFE_EVIDENCE_KEYS:
            continue
        if isinstance(value, bool) or isinstance(value, int):
            clean[key] = value
        elif isinstance(value, str):
            clean[key] = value[:128]
        elif value is not None:
            clean[key] = str(value)[:128]
    return clean


def _create_incident(order, attempt, kind, detail_code, evidence, now=None):
    now = now or _now()
    key = _sha256(
        f"{order.pk}|{getattr(attempt, 'pk', '')}|{kind}|{detail_code}"
    )
    incident, created = PaymentIncident.objects.get_or_create(
        dedupe_key=key,
        defaults={
            "order": order,
            "attempt": attempt,
            "kind": kind[:48],
            "detail_code": _safe_code(detail_code, "incident")[:64],
            "evidence": _sanitize_evidence(evidence),
        },
    )
    return incident, created


def _safe_https_url(value, *, allowed_suffixes=ACCENTED_HOST_SUFFIXES):
    if not isinstance(value, str) or not value or len(value) > 2000:
        return None
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    host = parsed.hostname.lower()
    if host not in ALLOWED_MERCADO_PAGO_HOSTS and not any(
        host.endswith(suffix) for suffix in ACCENTED_HOST_SUFFIXES
    ):
        return None
    try:
        parsed.port
    except ValueError:
        return None
    return value


def _remote_order_id(value):
    if not isinstance(value, str):
        return ""
    cleaned = value.strip()
    if not ORDER_ID_PATTERN.fullmatch(cleaned):
        return ""
    return cleaned


def _remote_currency_ok(data):
    currency = data.get("currency")
    if currency is None:
        currency = data.get("currency_id")
    if currency is not None:
        return isinstance(currency, str) and currency.upper() == "BRL"
    country = data.get("country_code")
    return isinstance(country, str) and country.upper() in ("BRA", "BR")


def _parse_remote_money(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,2})?", text):
        return None
    try:
        return Decimal(text).quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def _payment_from_remote(data):
    transactions = data.get("transactions")
    if not isinstance(transactions, dict):
        return None, "transactions_missing"
    payments = transactions.get("payments")
    if not isinstance(payments, list):
        return None, "payments_missing"
    if len(payments) != 1:
        return None, "payments_count_invalid"
    payment = payments[0]
    if not isinstance(payment, dict):
        return None, "payment_invalid"
    return payment, ""


def _transaction_security_url(payment):
    payment_method = payment.get("payment_method")
    if not isinstance(payment_method, dict):
        return None
    security = payment_method.get("transaction_security")
    if not isinstance(security, dict):
        return None
    return _safe_https_url(security.get("url"))


def classify_remote_order(attempt, order, runtime, data, *, source, now=None):
    now = now or _now()
    base_evidence = {
        "source": source,
    }
    if not isinstance(data, dict):
        return Classification(
            status=PaymentAttempt.Status.UNCERTAIN,
            failure_code="provider_invalid_response",
            incident_kind="provider_contract",
            incident_detail="invalid_response",
            evidence={**base_evidence, "failure_code": "provider_invalid_response"},
        )
    provider_order_id = _remote_order_id(data.get("id"))
    remote_order_status = _safe_code(data.get("status"), "")[:32]
    remote_order_detail = _safe_code(data.get("status_detail"), "")[:64]
    config = data.get("config")
    payment_config = (
        config.get("payment_method")
        if isinstance(config, dict)
        and isinstance(config.get("payment_method"), dict)
        else {}
    )
    installments_cost = _safe_code(
        payment_config.get("installments_cost"), ""
    )[:32]
    evidence = {
        **base_evidence,
        "provider_order_id": provider_order_id,
        "provider_status": remote_order_status,
        "provider_status_detail": remote_order_detail,
        "installments_cost": installments_cost,
        "attempt_total_amount": _money(attempt.total_amount),
    }
    safe_order_id = ""
    safe_transaction_id = ""

    def incident(kind, detail, failure_code=None):
        return Classification(
            status=PaymentAttempt.Status.UNCERTAIN,
            failure_code=failure_code or detail,
            incident_kind=kind,
            incident_detail=detail,
            evidence={**evidence, "failure_code": failure_code or detail},
            provider_order_id=safe_order_id,
            provider_transaction_id=safe_transaction_id,
        )

    if not provider_order_id:
        return incident("provider_contract", "order_id_missing")
    if attempt.provider_order_id and attempt.provider_order_id != provider_order_id:
        return incident("reference_mismatch", "provider_order_id_mismatch")
    reference = data.get("external_reference")
    if not isinstance(reference, str) or reference != attempt.reference:
        return incident("reference_mismatch", "external_reference_mismatch")
    safe_order_id = provider_order_id

    expected_total = Decimal(attempt.total_amount)
    monetary_mismatches = []
    remote_total = _parse_remote_money(data.get("total_amount"))
    if remote_total is None:
        return incident("amount_mismatch", "total_amount_mismatch")
    evidence["provider_total_amount"] = _money(remote_total)
    if remote_total != expected_total:
        monetary_mismatches.append("total_amount_mismatch")
    if not _remote_currency_ok(data):
        return incident("currency_mismatch", "currency_not_brl")
    remote_account = data.get("user_id")
    if not isinstance(remote_account, (str, int)) or str(remote_account) != runtime.seller_user_id:
        return incident("account_mismatch", "seller_account_mismatch")
    if attempt.environment != runtime.environment:
        return incident("environment_mismatch", "environment_not_current")
    if "live_mode" in data and data["live_mode"] is not None:
        if bool(data["live_mode"]) != (runtime.environment == "production"):
            return incident("environment_mismatch", "live_mode_mismatch")
    payment, payment_error = _payment_from_remote(data)
    payment_status = ""
    payment_detail = ""
    payment_amount = None
    payment_paid = None
    if not payment_error and payment is not None:
        payment_status = _safe_code(payment.get("status"), "")[:32]
        payment_detail = _safe_code(payment.get("status_detail"), "")[:64]
        evidence.update(
            {
                "payment_status": payment_status,
                "payment_status_detail": payment_detail,
            }
        )
        transaction_id = payment.get("id")
        if isinstance(
            transaction_id, str
        ) and ORDER_ID_PATTERN.fullmatch(transaction_id):
            safe_transaction_id = transaction_id
            evidence["provider_transaction_id"] = transaction_id
        payment_method = payment.get("payment_method")
        if isinstance(payment_method, dict):
            method_type = payment_method.get("type")
            if isinstance(method_type, str):
                evidence["payment_method_type"] = _safe_code(
                    method_type, ""
                )[:32]
            remote_installments = payment_method.get("installments")
            if isinstance(remote_installments, int) and not isinstance(
                remote_installments, bool
            ):
                evidence["installments"] = remote_installments
        payment_amount = _parse_remote_money(payment.get("amount"))
        if payment_amount is not None:
            evidence["payment_amount"] = _money(payment_amount)
        payment_paid = _parse_remote_money(payment.get("paid_amount"))
        if payment_paid is not None:
            evidence["payment_paid_amount"] = _money(payment_paid)

    if payment_error:
        return incident("provider_contract", payment_error)

    remote_total_paid = data.get("total_paid_amount")
    parsed_paid = None
    if remote_total_paid is not None:
        parsed_paid = _parse_remote_money(remote_total_paid)
        if parsed_paid is not None:
            evidence["provider_total_paid_amount"] = _money(parsed_paid)
        if parsed_paid is None and remote_order_status == "processed":
            return incident("amount_mismatch", "total_paid_amount_mismatch")
    if (
        parsed_paid is not None
        and parsed_paid != expected_total
        and remote_order_status == "processed"
    ):
        monetary_mismatches.append("total_paid_amount_mismatch")

    if attempt.method == PaymentAttempt.Method.CARD and attempt.installments > 1:
        if installments_cost == "buyer":
            return incident(
                "installment_policy_mismatch",
                "provider_would_charge_buyer_interest",
            )
        if installments_cost not in ("", "seller"):
            return incident(
                "provider_contract", "unexpected_installments_cost"
            )
        paid_proven = (
            parsed_paid is not None
            and parsed_paid == expected_total
        )
        if (
            installments_cost == ""
            and remote_order_status == "processed"
            and remote_order_detail == "accredited"
            and not paid_proven
        ):
            return incident(
                "installment_policy_mismatch",
                "installments_cost_unverified",
            )

    if payment_amount is None:
        return incident("amount_mismatch", "payment_amount_mismatch")
    if payment_amount != expected_total:
        monetary_mismatches.append("payment_amount_mismatch")
    raw_payment_paid = payment.get("paid_amount")
    if raw_payment_paid is not None:
        parsed_payment_paid = _parse_remote_money(raw_payment_paid)
        if parsed_payment_paid is None:
            return incident(
                "amount_mismatch", "payment_paid_amount_mismatch"
            )
        if (
            remote_order_status == "processed"
            and parsed_payment_paid != expected_total
        ):
            monetary_mismatches.append("payment_paid_amount_mismatch")
    payment_method = payment.get("payment_method")
    if not isinstance(payment_method, dict):
        return incident("provider_contract", "payment_method_missing")
    method_type = payment_method.get("type")
    method_id = payment_method.get("id")
    expected_type = (
        "bank_transfer"
        if attempt.method == PaymentAttempt.Method.PIX
        else "credit_card"
    )
    expected_id = (
        "pix"
        if attempt.method == PaymentAttempt.Method.PIX
        else (attempt.card_brand or method_id)
    )
    if isinstance(method_type, str):
        evidence["payment_method_type"] = _safe_code(method_type, "")[:32]
        if method_type != expected_type:
            return incident("method_mismatch", "payment_method_type_mismatch")
    if isinstance(method_id, str) and expected_id:
        if attempt.method == PaymentAttempt.Method.PIX and method_id != "pix":
            return incident("method_mismatch", "payment_method_id_mismatch")
        if (
            attempt.method == PaymentAttempt.Method.CARD
            and attempt.card_brand
            and method_id != attempt.card_brand
        ):
            return incident("method_mismatch", "card_brand_mismatch")
    remote_installments = payment_method.get("installments")
    if remote_installments is not None:
        if remote_installments != attempt.installments:
            return incident("installment_mismatch", "installments_mismatch")
        evidence["installments"] = remote_installments
    transaction_id = payment.get("id")
    if not isinstance(transaction_id, str) or not ORDER_ID_PATTERN.fullmatch(
        transaction_id
    ):
        transaction_id = ""
    else:
        safe_transaction_id = transaction_id
        evidence["provider_transaction_id"] = transaction_id
    evidence.update(
        {
            "provider_status": remote_order_status,
            "provider_status_detail": remote_order_detail,
        }
    )
    challenge_url = ""

    def result(status, **extra):
        return Classification(
            status=status,
            evidence=evidence,
            provider_order_id=provider_order_id,
            provider_transaction_id=transaction_id,
            provider_account_id=str(remote_account)[:64],
            card_brand=(
                method_id[:32]
                if attempt.method == PaymentAttempt.Method.CARD
                and isinstance(method_id, str)
                else ""
            ),
            **extra,
        )

    reversal_detail = ""
    for candidate in (
        remote_order_status,
        remote_order_detail,
        payment_status,
        payment_detail,
    ):
        if candidate in ("refunded", "partially_refunded", "charged_back"):
            reversal_detail = candidate
            break
    if reversal_detail:
        reversal_code = {
            "charged_back": "provider_charged_back",
            "partially_refunded": "provider_partially_refunded",
        }.get(reversal_detail, "provider_refunded")
        return incident(
            "post_approval_incident",
            reversal_detail,
            failure_code=reversal_code,
        )

    remote_approved = bool(
        remote_order_status == "processed"
        and remote_order_detail == "accredited"
        and payment_status == "processed"
        and payment_detail == "accredited"
    )
    if monetary_mismatches and not remote_approved:
        return incident("amount_mismatch", monetary_mismatches[0])

    if remote_order_status == "processed":
        if remote_order_detail != "accredited":
            return incident("provider_contract", "unexpected_order_detail")
        if payment_status == "processed" and payment_detail == "accredited":
            if parsed_paid is None:
                return incident("amount_mismatch", "total_paid_amount_mismatch")
            if payment_paid is None:
                return incident(
                    "amount_mismatch", "payment_paid_amount_mismatch"
                )
            return result(
                PaymentAttempt.Status.APPROVED,
                monetary_mismatches=tuple(monetary_mismatches),
            )
        return incident("provider_contract", "approval_transaction_not_accredited")

    if remote_order_status == "action_required":
        if remote_order_detail == "pending_challenge":
            if attempt.method != PaymentAttempt.Method.CARD:
                return incident("provider_contract", "challenge_for_non_card")
            challenge_url = _transaction_security_url(payment)
            if not challenge_url:
                return incident("provider_contract", "invalid_challenge_url")
            return result(
                PaymentAttempt.Status.ACTION_REQUIRED,
                challenge_url=challenge_url,
                action_required=True,
            )
        if remote_order_detail in ("waiting_transfer", "waiting_payment"):
            if attempt.method == PaymentAttempt.Method.PIX:
                return result(PaymentAttempt.Status.PENDING)
            return result(PaymentAttempt.Status.PENDING)
        if remote_order_detail in ("waiting_retry", "pending_challenge"):
            if remote_order_detail == "waiting_retry":
                return result(PaymentAttempt.Status.PENDING)
        if remote_order_detail == "waiting_capture":
            return incident("provider_contract", "unexpected_manual_capture")
        return incident("provider_contract", "unexpected_action_required_detail")

    if remote_order_status in ("created", "processing"):
        if remote_order_detail == "expired":
            return result(PaymentAttempt.Status.EXPIRED, failure_code="provider_expired")
        return result(PaymentAttempt.Status.PENDING)

    if remote_order_status == "failed":
        if remote_order_detail == "expired":
            return result(PaymentAttempt.Status.EXPIRED, failure_code="provider_expired")
        failure = _safe_code(remote_order_detail, "provider_failed")
        return result(
            PaymentAttempt.Status.DECLINED,
            failure_code=f"provider_{failure}"[:64],
        )

    if remote_order_status == "canceled":
        if remote_order_detail == "expired":
            return result(PaymentAttempt.Status.EXPIRED, failure_code="provider_expired")
        return result(PaymentAttempt.Status.CANCELLED, failure_code="provider_canceled")

    return incident("provider_contract", "unexpected_order_status")


def _lock_all_resources_for_apply(order_id):
    order = _lock_order_and_resources(order_id)
    return order


def _sync_attempt_identity(attempt, classification):
    if classification.provider_order_id:
        attempt.provider_order_id = classification.provider_order_id
    if classification.provider_transaction_id:
        attempt.provider_transaction_id = classification.provider_transaction_id
    if classification.provider_account_id:
        attempt.provider_account_id = classification.provider_account_id
    if classification.card_brand:
        attempt.card_brand = classification.card_brand


def _merge_evidence(attempt, classification):
    merged = dict(attempt.evidence or {})
    merged.update(_sanitize_evidence(classification.sanitized_evidence()))
    # Keep the evidence bounded to the whitelist only.
    attempt.evidence = _sanitize_evidence(merged)


def _mark_review_required_locked(order, reason, now):
    if order.status != Order.Status.AWAITING_PAYMENT:
        return False
    if (
        order.payment_review_required
        and order.payment_review_reason
        and order.payment_review_reason not in TRANSIENT_REVIEW_REASONS
    ):
        return False
    clean_reason = _safe_code(reason, "payment_review_required")[:64]
    if (
        order.payment_review_required
        and order.payment_review_reason == clean_reason
    ):
        return False
    order.payment_review_required = True
    order.payment_review_reason = clean_reason
    order.save(
        update_fields=[
            "payment_review_required",
            "payment_review_reason",
            "updated_at",
        ]
    )
    return True


def _clear_review_if_no_blocking_locked(order, reason_allowed, now):
    if not order.payment_review_required:
        return False
    if order.payment_review_reason not in reason_allowed:
        return False
    if PaymentAttempt.objects.filter(
        order_id=order.pk, status__in=BLOCKING_STATUSES
    ).exists():
        return False
    order.payment_review_required = False
    order.payment_review_reason = ""
    order.save(
        update_fields=[
            "payment_review_required",
            "payment_review_reason",
            "updated_at",
        ]
    )
    return True


def _release_hold_if_no_blocking_locked(order, now):
    if order.payment_review_required:
        return False
    if PaymentAttempt.objects.filter(
        order_id=order.pk, status__in=BLOCKING_STATUSES
    ).exists():
        return False
    if order.payment_hold_until is None:
        return False
    order.payment_hold_until = None
    order.save(update_fields=["payment_hold_until", "updated_at"])
    return True


def _consume_order_reservations_locked(order, now, attempt):
    stock_reservations = list(
        StockReservation.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
    )
    commercial_reservations = list(
        CommercialLimitReservation.objects.select_for_update()
        .filter(order_id=order.pk)
        .order_by("pk")
    )
    if not stock_reservations or any(
        item.status != StockReservation.Status.ACTIVE
        for item in stock_reservations
    ):
        raise _ReservationUnavailable()
    if any(
        item.status != CommercialLimitReservation.Status.ACTIVE
        for item in commercial_reservations
    ):
        raise _ReservationUnavailable()
    from orders.availability import reserved_stock_by_variant

    own_by_variant = {}
    for reservation in stock_reservations:
        own_by_variant[reservation.variant_id] = (
            own_by_variant.get(reservation.variant_id, 0)
            + reservation.quantity
        )
    variant_ids = sorted(own_by_variant)
    locked_variants = {
        variant.pk: variant
        for variant in Variant.objects.select_for_update()
        .filter(pk__in=variant_ids)
        .order_by("pk")
    }
    reserved = reserved_stock_by_variant(variant_ids, now=now)
    for variant_id, own_quantity in own_by_variant.items():
        variant = locked_variants.get(variant_id)
        if variant is None:
            raise _ReservationUnavailable()
        total_reserved = reserved.get(variant_id, 0)
        if variant.stock_quantity < total_reserved:
            raise InsufficientStock(
                max(variant.stock_quantity - (total_reserved - own_quantity), 0)
            )
    reason = "Baixa automática por pagamento confirmado"
    with transaction.atomic():
        for reservation in stock_reservations:
            total_reserved = reserved.get(reservation.variant_id, 0)
            own_quantity = own_by_variant[reservation.variant_id]
            other_reserved = max(0, total_reserved - own_quantity)
            operation_id = uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"amante-picanha:reservation:{reservation.pk}",
            )
            consume_reserved_stock(
                variant_id=reservation.variant_id,
                reservation_id=reservation.pk,
                quantity=reservation.quantity,
                reason=reason,
                operation_id=str(operation_id),
                minimum_resulting=other_reserved,
            )
    StockReservation.objects.filter(
        pk__in=[item.pk for item in stock_reservations]
    ).update(
        status=StockReservation.Status.CONSUMED,
        consumed_at=now,
        updated_at=now,
    )
    CommercialLimitReservation.objects.filter(
        pk__in=[item.pk for item in commercial_reservations]
    ).update(
        status=CommercialLimitReservation.Status.CONSUMED,
        consumed_at=now,
        updated_at=now,
    )


class _ReservationUnavailable(Exception):
    pass


def _apply_classification_locked(
    attempt_id, classification, *, source, now, webhook_live_mode=None
):
    attempt = (
        PaymentAttempt.objects.select_related("order", "user")
        .filter(pk=attempt_id)
        .first()
    )
    if attempt is None:
        raise PaymentNotFound("Payment attempt not found.")
    order = _lock_all_resources_for_apply(attempt.order_id)
    attempt = (
        PaymentAttempt.objects.select_for_update()
        .select_related("order", "user")
        .filter(pk=attempt_id)
        .first()
    )
    if attempt is None or attempt.order_id != order.pk:
        raise PaymentNotFound("Payment attempt not found.")
    runtime = get_mercado_pago_runtime()
    _sync_attempt_identity(attempt, classification)
    _merge_evidence(attempt, classification)
    for detail in classification.monetary_mismatches:
        _create_incident(
            order,
            attempt,
            "amount_mismatch",
            detail,
            classification.sanitized_evidence(),
            now=now,
        )
    changed = True
    is_terminal_approved = attempt.status == PaymentAttempt.Status.APPROVED

    if classification.incident_kind:
        if is_terminal_approved and classification.incident_kind == "post_approval_incident":
            _create_incident(
                order,
                attempt,
                classification.incident_kind,
                classification.incident_detail,
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.failure_code = classification.failure_code[:64]
            attempt.save(
                update_fields=[
                    "provider_order_id",
                    "provider_transaction_id",
                    "provider_account_id",
                    "card_brand",
                    "failure_code",
                    "evidence",
                    "updated_at",
                ]
            )
            return attempt
        if is_terminal_approved:
            _create_incident(
                order,
                attempt,
                "post_approval_incident",
                classification.incident_detail,
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.save(
                update_fields=[
                    "provider_order_id",
                    "provider_transaction_id",
                    "provider_account_id",
                    "card_brand",
                    "evidence",
                    "updated_at",
                ]
            )
            return attempt
        _create_incident(
            order,
            attempt,
            classification.incident_kind,
            classification.incident_detail,
            classification.sanitized_evidence(),
            now=now,
        )
        attempt.status = PaymentAttempt.Status.UNCERTAIN
        attempt.failure_code = classification.failure_code[:64]
        attempt.preparing_until = None
        _mark_review_required_locked(
            order, classification.incident_kind, now
        )
        attempt.save()
        return attempt

    if is_terminal_approved:
        # Duplicate/out-of-order update after approval: never move stock again.
        # A stale pending/action_required create response is ignored; a
        # contradictory terminal status remains auditable.
        if classification.status not in (
            PaymentAttempt.Status.APPROVED,
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.ACTION_REQUIRED,
        ):
            _create_incident(
                order,
                attempt,
                "post_approval_incident",
                "provider_status_after_approval",
                classification.sanitized_evidence(),
                now=now,
            )
        attempt.save(
            update_fields=[
                "provider_order_id",
                "provider_transaction_id",
                "provider_account_id",
                "card_brand",
                "evidence",
                "updated_at",
            ]
        )
        return attempt

    if attempt.status in (
        PaymentAttempt.Status.DECLINED,
        PaymentAttempt.Status.CANCELLED,
        PaymentAttempt.Status.EXPIRED,
    ):
        previous_status = attempt.status
        if classification.status == PaymentAttempt.Status.APPROVED:
            _create_incident(
                order,
                attempt,
                "late_approval",
                f"approved_after_{previous_status}",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.APPROVED
            attempt.approved_at = now
            attempt.post_approval_next_check_at = now
            attempt.failure_code = f"approved_after_{previous_status}"[:64]
            if order.status == Order.Status.AWAITING_PAYMENT:
                order.payment_review_required = True
                order.payment_review_reason = "late_approval"
                order.save(
                    update_fields=[
                        "payment_review_required",
                        "payment_review_reason",
                        "updated_at",
                    ]
                )
            attempt.save()
        else:
            # Stale/out-of-order pending update cannot resurrect a terminal
            # declined/cancelled/expired attempt.
            attempt.save(
                update_fields=[
                    "provider_order_id",
                    "provider_transaction_id",
                    "provider_account_id",
                    "card_brand",
                    "evidence",
                    "updated_at",
                ]
            )
        return attempt

    if classification.status == PaymentAttempt.Status.APPROVED:
        if order.status == Order.Status.PAID:
            _create_incident(
                order,
                attempt,
                "duplicate_approval",
                "order_already_paid",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.APPROVED
            attempt.approved_at = attempt.approved_at or now
            attempt.post_approval_next_check_at = (
                attempt.post_approval_next_check_at or now
            )
            attempt.preparing_until = None
            attempt.failure_code = "duplicate_approval"
            attempt.save()
            return attempt
        if order.status != Order.Status.AWAITING_PAYMENT:
            _create_incident(
                order,
                attempt,
                "late_approval",
                "order_not_awaiting_payment",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.APPROVED
            attempt.approved_at = now
            attempt.post_approval_next_check_at = now
            attempt.preparing_until = None
            attempt.failure_code = "approved_after_close"
            attempt.save()
            return attempt

        deadline = effective_order_deadline(order)
        preparing_protected = bool(
            attempt.status == PaymentAttempt.Status.PREPARING
            and attempt.created_at <= deadline
            and attempt.preparing_until is not None
            and attempt.preparing_until > now
        )
        hold_protected = bool(
            attempt.created_at <= deadline
            and attempt.hold_expires_at is not None
            and attempt.hold_expires_at >= now
        )
        protected = bool(
            now <= deadline
            or preparing_protected
            or hold_protected
        )
        if not protected:
            _create_incident(
                order,
                attempt,
                "late_approval",
                "order_expired",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.APPROVED
            attempt.approved_at = now
            attempt.post_approval_next_check_at = now
            attempt.preparing_until = None
            attempt.failure_code = "approved_after_expiry"
            order.payment_review_required = True
            order.payment_review_reason = "late_approval"
            order.save(
                update_fields=[
                    "payment_review_required",
                    "payment_review_reason",
                    "updated_at",
                ]
            )
            attempt.save()
            return attempt

        try:
            _consume_order_reservations_locked(order, now, attempt)
        except (_ReservationUnavailable, InsufficientStock):
            _create_incident(
                order,
                attempt,
                "stock_unavailable",
                "reservation_or_stock_compromised",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.APPROVED
            attempt.approved_at = now
            attempt.post_approval_next_check_at = now
            attempt.preparing_until = None
            attempt.failure_code = "paid_stock_unavailable"
            order.payment_review_required = True
            order.payment_review_reason = "paid_stock_unavailable"
            order.save(
                update_fields=[
                    "payment_review_required",
                    "payment_review_reason",
                    "updated_at",
                ]
            )
            attempt.save()
            return attempt
        order.status = Order.Status.PAID
        order.paid_at = now
        order.payment_review_required = False
        order.payment_review_reason = ""
        order.expired_at = None
        order.cancelled_at = None
        order.save(
            update_fields=[
                "status",
                "paid_at",
                "payment_review_required",
                "payment_review_reason",
                "expired_at",
                "cancelled_at",
                "updated_at",
            ]
        )
        attempt.status = PaymentAttempt.Status.APPROVED
        attempt.approved_at = now
        # Recording the first due check in the same approval transaction marks
        # the monitoring obligation, including for attempts that never tick.
        attempt.post_approval_next_check_at = now
        attempt.preparing_until = None
        attempt.failure_code = ""
        attempt.save()
        queue_order_email(order, OrderEmailNotification.Kind.PAID)
        return attempt

    if classification.status == PaymentAttempt.Status.ACTION_REQUIRED:
        if attempt.method != PaymentAttempt.Method.CARD:
            _create_incident(
                order,
                attempt,
                "provider_contract",
                "challenge_for_non_card",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.UNCERTAIN
            attempt.failure_code = "challenge_for_non_card"
            attempt.save()
            return attempt
        challenge_started = attempt.challenge_started_at or now
        hold_until = challenge_started + timedelta(
            minutes=CARD_CHALLENGE_HOLD_MINUTES
        )
        remote_expires = challenge_started + timedelta(
            minutes=CARD_CHALLENGE_REMOTE_MINUTES
        )
        extended = _extend_order_hold_locked(order, hold_until, now)
        if extended is None:
            _create_incident(
                order,
                attempt,
                "hold_extension_failed",
                "challenge_hold_rejected",
                classification.sanitized_evidence(),
                now=now,
            )
            attempt.status = PaymentAttempt.Status.UNCERTAIN
            attempt.failure_code = "hold_extension_failed"
            attempt.preparing_until = None
            attempt.action_required_at = attempt.action_required_at or now
            attempt.challenge_started_at = challenge_started
            attempt.hold_expires_at = hold_until
            attempt.remote_expires_at = remote_expires
            if order.status == Order.Status.AWAITING_PAYMENT:
                order.payment_review_required = True
                order.payment_review_reason = "hold_extension_failed"
                order.save(
                    update_fields=[
                        "payment_review_required",
                        "payment_review_reason",
                        "updated_at",
                    ]
                )
            attempt.save()
            return attempt
        attempt.status = PaymentAttempt.Status.ACTION_REQUIRED
        attempt.action_required_at = attempt.action_required_at or now
        attempt.challenge_started_at = challenge_started
        attempt.hold_expires_at = hold_until
        attempt.remote_expires_at = remote_expires
        attempt.preparing_until = None
        attempt.failure_code = ""
        attempt.save()
        return attempt

    if classification.status == PaymentAttempt.Status.PENDING:
        if attempt.method == PaymentAttempt.Method.PIX:
            hold_until = attempt.hold_expires_at
            remote_expires = attempt.remote_expires_at
            if hold_until is None:
                hold_until = now + timedelta(minutes=PIX_VALIDITY_MINUTES)
                remote_expires = hold_until
                extended = _extend_order_hold_locked(order, hold_until, now)
                if extended is None:
                    _create_incident(
                        order,
                        attempt,
                        "hold_extension_failed",
                        "pix_hold_rejected",
                        classification.sanitized_evidence(),
                        now=now,
                    )
                    attempt.status = PaymentAttempt.Status.UNCERTAIN
                    attempt.failure_code = "hold_extension_failed"
                    attempt.preparing_until = None
                    if order.status == Order.Status.AWAITING_PAYMENT:
                        order.payment_review_required = True
                        order.payment_review_reason = "hold_extension_failed"
                        order.save(
                            update_fields=[
                                "payment_review_required",
                                "payment_review_reason",
                                "updated_at",
                            ]
                        )
                    attempt.save()
                    return attempt
            attempt.status = PaymentAttempt.Status.PENDING
            attempt.hold_expires_at = hold_until
            attempt.remote_expires_at = remote_expires
            attempt.preparing_until = None
            attempt.failure_code = ""
            attempt.save()
            return attempt
        # Card processing / manual review pending: bounded 45 min hold.
        if attempt.hold_expires_at is None:
            hold_until = now + timedelta(minutes=CARD_CHALLENGE_HOLD_MINUTES)
            extended = _extend_order_hold_locked(order, hold_until, now)
            if extended is None:
                _create_incident(
                    order,
                    attempt,
                    "hold_extension_failed",
                    "card_pending_hold_rejected",
                    classification.sanitized_evidence(),
                    now=now,
                )
                attempt.status = PaymentAttempt.Status.UNCERTAIN
                attempt.failure_code = "hold_extension_failed"
                attempt.preparing_until = None
                if order.status == Order.Status.AWAITING_PAYMENT:
                    order.payment_review_required = True
                    order.payment_review_reason = "hold_extension_failed"
                    order.save(
                        update_fields=[
                            "payment_review_required",
                            "payment_review_reason",
                            "updated_at",
                        ]
                    )
                attempt.save()
                return attempt
            attempt.hold_expires_at = hold_until
            attempt.remote_expires_at = hold_until
        attempt.status = PaymentAttempt.Status.PENDING
        attempt.preparing_until = None
        attempt.failure_code = ""
        attempt.save()
        return attempt

    # Terminal non-approved states.
    attempt.status = classification.status
    attempt.failure_code = classification.failure_code[:64]
    attempt.preparing_until = None
    if classification.status == PaymentAttempt.Status.DECLINED:
        attempt.approved_at = None
    attempt.save()
    if classification.status in (
        PaymentAttempt.Status.DECLINED,
        PaymentAttempt.Status.CANCELLED,
        PaymentAttempt.Status.EXPIRED,
    ):
        _clear_review_if_no_blocking_locked(
            order,
            TRANSIENT_REVIEW_REASONS,
            now,
        )
        _release_hold_if_no_blocking_locked(order, now)
    return attempt


def _apply_remote_snapshot(attempt_id, data, *, source, now=None, runtime=None):
    now = now or _now()
    runtime = runtime or get_mercado_pago_runtime()
    attempt = (
        PaymentAttempt.objects.select_related("order", "user")
        .filter(pk=attempt_id)
        .first()
    )
    if attempt is None:
        raise PaymentNotFound("Payment attempt not found.")
    classification = classify_remote_order(
        attempt, attempt.order, runtime, data, source=source, now=now
    )
    with transaction.atomic():
        attempt = _apply_classification_locked(
            attempt_id, classification, source=source, now=now
        )
    return attempt, classification


def _build_provider_payload(attempt, order, *, card_token="", card_brand=""):
    user = order.user
    buyer = order.buyer_snapshot or {}
    address = order.address_snapshot or {}
    total = _money(attempt.total_amount)
    payer = {"email": user.email}
    full_name = (
        buyer.get("full_name")
        if buyer.get("person_type") == "PF"
        else buyer.get("legal_name")
    )
    if isinstance(full_name, str) and full_name.strip():
        parts = full_name.strip().split()
        payer["first_name"] = parts[0][:60]
        if len(parts) > 1:
            payer["last_name"] = " ".join(parts[1:])[:60]
    document = buyer.get("document")
    if isinstance(document, str) and document.strip():
        payer["identification"] = {
            "type": "CPF" if buyer.get("person_type") == "PF" else "CNPJ",
            "number": document.strip()[:20],
        }
    phone = buyer.get("phone")
    if isinstance(phone, str) and len(phone) >= 10 and phone.isdigit():
        payer["phone"] = {
            "area_code": phone[:2],
            "number": phone[2:],
        }
    config = {}
    state = address.get("state")
    if isinstance(state, str) and re.fullmatch(r"[A-Za-z]{2}", state):
        config["location"] = {"state_id": f"BR-{state.upper()}"}
    if attempt.method == PaymentAttempt.Method.PIX:
        config_payload = config or None
        payload = {
            "type": "online",
            "processing_mode": "automatic",
            "external_reference": attempt.reference,
            "total_amount": total,
            "payer": payer,
            "transactions": {
                "payments": [
                    {
                        "amount": total,
                        "payment_method": {
                            "id": "pix",
                            "type": "bank_transfer",
                        },
                        "expiration_time": "PT30M",
                    }
                ]
            },
        }
        if config_payload:
            payload["config"] = config_payload
        return payload
    if not card_token or not card_brand:
        raise PaymentValidationError(
            {"card_token": ["Token de cartão obrigatório."]}
        )
    config["online"] = {
        "transaction_security": {
            "validation": "on_fraud_risk",
            "liability_shift": "required",
        }
    }
    # Checkout API Orders derives the installments cost policy from the
    # Mercado Pago account; the documented create request has no policy field.
    # The amount sent is always the real total to charge, including any
    # explicitly enabled store surcharge; response policy is validated above.
    return {
        "type": "online",
        "processing_mode": "automatic",
        "capture_mode": "automatic_async",
        "external_reference": attempt.reference,
        "total_amount": total,
        "payer": payer,
        "config": config,
        "transactions": {
            "payments": [
                {
                    "amount": total,
                    "payment_method": {
                        "id": card_brand,
                        "type": "credit_card",
                        "token": card_token,
                        "installments": attempt.installments,
                    },
                }
            ]
        },
    }


def _mark_uncertain_after_provider_error(attempt_id, code, *, now, incident=False):
    current = (
        PaymentAttempt.objects.filter(pk=attempt_id)
        .only("pk", "order_id")
        .first()
    )
    if current is None:
        raise PaymentNotFound("Payment attempt not found.")
    with transaction.atomic():
        order = _lock_order_and_resources(current.order_id)
        attempt = (
            PaymentAttempt.objects.select_for_update()
            .select_related("order")
            .filter(pk=attempt_id)
            .first()
        )
        if attempt is None:
            raise PaymentNotFound("Payment attempt not found.")
        if attempt.status == PaymentAttempt.Status.APPROVED:
            return attempt
        attempt.status = PaymentAttempt.Status.UNCERTAIN
        attempt.failure_code = _safe_code(code, "provider_uncertain")[:64]
        attempt.preparing_until = None
        attempt.evidence = _sanitize_evidence(
            {
                **(attempt.evidence or {}),
                "failure_code": attempt.failure_code,
            }
        )
        _mark_review_required_locked(order, "payment_uncertain", now)
        if incident:
            _create_incident(
                order,
                attempt,
                "provider_uncertain",
                code,
                attempt.evidence,
                now=now,
            )
        attempt.save()
        return attempt


def _mark_declined_response(attempt_id, *, code, now):
    current = (
        PaymentAttempt.objects.filter(pk=attempt_id)
        .only("pk", "order_id")
        .first()
    )
    if current is None:
        raise PaymentNotFound("Payment attempt not found.")
    with transaction.atomic():
        order = _lock_order_and_resources(current.order_id)
        attempt = (
            PaymentAttempt.objects.select_for_update()
            .select_related("order")
            .filter(pk=attempt_id)
            .first()
        )
        if attempt is None:
            raise PaymentNotFound("Payment attempt not found.")
        if attempt.status in TERMINAL_STATUSES:
            return attempt
        attempt.status = PaymentAttempt.Status.DECLINED
        attempt.failure_code = _safe_code(code, "provider_rejected")[:64]
        attempt.preparing_until = None
        attempt.evidence = _sanitize_evidence(
            {
                **(attempt.evidence or {}),
                "failure_code": attempt.failure_code,
            }
        )
        attempt.save()
        _clear_review_if_no_blocking_locked(
            order,
            TRANSIENT_REVIEW_REASONS,
            now,
        )
        _release_hold_if_no_blocking_locked(order, now)
        return attempt


def _provider_error_is_uncertain(code):
    return code in {
        "payment_provider_timeout",
        "payment_provider_unavailable",
        "payment_provider_invalid_response",
    }


def _submit_attempt(attempt_id, *, card_token="", card_brand="", now=None, gateway=None):
    now = now or _now()
    runtime = get_mercado_pago_runtime()
    attempt = (
        PaymentAttempt.objects.select_related("order", "user")
        .filter(pk=attempt_id)
        .first()
    )
    if attempt is None:
        raise PaymentNotFound("Payment attempt not found.")
    if not runtime.ready:
        return _mark_uncertain_after_provider_error(
            attempt.id,
            runtime.error_code or "payment_provider_not_configured",
            now=now,
            incident=True,
        )
    if (
        attempt.environment != runtime.environment
        or attempt.credential_fingerprint != _sha256(runtime.access_token)
    ):
        return _mark_uncertain_after_provider_error(
            attempt.id, "payment_credentials_changed", now=now, incident=True
        )
    try:
        payload = _build_provider_payload(
            attempt,
            attempt.order,
            card_token=card_token,
            card_brand=card_brand,
        )
    except PaymentValidationError as exc:
        return _mark_declined_response(
            attempt.id, code="invalid_card_fields", now=now
        )
    gateway = gateway or get_gateway(runtime)
    try:
        response = gateway.create_order(
            payload, idempotency_key=attempt.provider_idempotency_key
        )
    except PaymentProviderError as exc:
        if exc.retryable or exc.status_code >= 500 or exc.status_code in (0, 409, 423, 424, 429):
            return _mark_uncertain_after_provider_error(
                attempt.id, exc.code, now=now, incident=True
            )
        return _mark_declined_response(attempt.id, code=exc.code, now=now)
    if 200 <= response.status_code < 300:
        attempt, classification = _apply_remote_snapshot(
            attempt.id,
            response.data,
            source="create",
            now=now,
            runtime=runtime,
        )
        return attempt
    if response.status_code in (400, 401, 402, 403, 404, 422):
        return _mark_declined_response(
            attempt.id,
            code=f"provider_http_{response.status_code}",
            now=now,
        )
    return _mark_uncertain_after_provider_error(
        attempt.id,
        "provider_uncertain_http_status",
        now=now,
        incident=True,
    )


def _existing_attempt_replay(user, operation_id, signature):
    existing = _attempt_by_operation(user.pk, operation_id)
    if existing is None:
        return None, False
    if existing.intent_signature != signature:
        raise PaymentConflict(
            "payment_operation_conflict",
            "Esta operação já foi usada com outra intenção.",
        )
    return existing, True


def _parse_operation_uuid(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise PaymentNotFound("Payment operation not found.") from None


def _operation_recovery_window_seconds():
    try:
        return max(
            1,
            min(
                86400,
                int(
                    getattr(
                        settings,
                        "PAYMENTS_OPERATION_RECOVERY_WINDOW_SECONDS",
                        120,
                    )
                ),
            ),
        )
    except (TypeError, ValueError):
        return 120


def consume_payment_operation_recovery_rate_limit(user_id):
    try:
        limit = max(
            1,
            int(
                getattr(
                    settings,
                    "PAYMENTS_OPERATION_RECOVERY_RATE_LIMIT_USER",
                    60,
                )
            ),
        )
        window = max(
            1,
            int(
                getattr(
                    settings,
                    "PAYMENTS_OPERATION_RECOVERY_RATE_WINDOW_SECONDS",
                    60,
                )
            ),
        )
    except (TypeError, ValueError):
        limit, window = 60, 60
    key = f"payments:recovery:{user_id}"
    for _attempt in range(3):
        if cache.add(key, 1, timeout=window):
            return
        try:
            count = cache.incr(key)
        except ValueError:
            continue
        if count > limit:
            raise PaymentRateLimited(window)
        return
    raise PaymentRateLimited(window)


def _operation_recovery_closed(user_id, order_id, operation_id):
    return PaymentOperationRecovery.objects.filter(
        user_id=user_id,
        order_id=order_id,
        operation_id=operation_id,
        state=PaymentOperationRecovery.State.CLOSED,
    ).exists()


def _operation_recovery_attempt_outcome(attempt, *, now):
    if attempt.status == PaymentAttempt.Status.UNCERTAIN:
        return PaymentOperationRecoveryOutcome(
            "inconclusive", attempt=attempt, retry_after_seconds=5
        )
    if (
        attempt.status == PaymentAttempt.Status.PREPARING
        and attempt.preparing_until is not None
        and attempt.preparing_until > now
    ):
        return PaymentOperationRecoveryOutcome(
            "in_flight", attempt=attempt, retry_after_seconds=5
        )
    return PaymentOperationRecoveryOutcome(
        "attempt_found", attempt=attempt, retry_after_seconds=0
    )


def recover_payment_operation(
    user, order_id, operation_id, *, now=None
):
    now = now or _now()
    parsed_operation = _parse_operation_uuid(operation_id)
    consume_payment_operation_recovery_rate_limit(user.pk)
    order = _order_for_user(user, order_id)
    existing = (
        PaymentAttempt.objects.select_related("order", "user")
        .filter(user_id=user.pk, operation_id=parsed_operation)
        .first()
    )
    if existing is not None:
        if existing.order_id != order.pk:
            raise PaymentConflict(
                "payment_operation_conflict",
                "Esta operação pertence a outro pedido.",
            )
        return _operation_recovery_attempt_outcome(existing, now=now)
    with transaction.atomic():
        locked_order = (
            Order.objects.select_for_update()
            .filter(pk=order.pk, user_id=user.pk)
            .first()
        )
        if locked_order is None:
            raise PaymentNotFound("Order not found.")
        existing = (
            PaymentAttempt.objects.select_related("order", "user")
            .filter(user_id=user.pk, operation_id=parsed_operation)
            .order_by("-created_at")
            .first()
        )
        if existing is not None:
            if existing.order_id != locked_order.pk:
                raise PaymentConflict(
                    "payment_operation_conflict",
                    "Esta operação pertence a outro pedido.",
                )
            return _operation_recovery_attempt_outcome(existing, now=now)
        if (
            locked_order.status != Order.Status.AWAITING_PAYMENT
            or locked_order.payment_review_required
        ):
            return PaymentOperationRecoveryOutcome(
                "order_not_payable", retry_after_seconds=0
            )
        guard = (
            PaymentOperationRecovery.objects.select_for_update()
            .filter(
                user_id=user.pk,
                order_id=locked_order.pk,
                operation_id=parsed_operation,
            )
            .first()
        )
        if guard is None:
            guard = PaymentOperationRecovery.objects.create(
                user_id=user.pk,
                order=locked_order,
                operation_id=parsed_operation,
                state=PaymentOperationRecovery.State.OBSERVING,
                first_observed_at=now,
            )
        if guard.state == PaymentOperationRecovery.State.CLOSED:
            return PaymentOperationRecoveryOutcome(
                "absence_confirmed", retry_after_seconds=0
            )
        deadline = guard.first_observed_at + timedelta(
            seconds=_operation_recovery_window_seconds()
        )
        if now >= deadline:
            guard.state = PaymentOperationRecovery.State.CLOSED
            guard.closed_at = now
            guard.save(update_fields=["state", "closed_at", "updated_at"])
            return PaymentOperationRecoveryOutcome(
                "absence_confirmed", retry_after_seconds=0
            )
        remaining = max(
            1, int(math.ceil((deadline - now).total_seconds()))
        )
        return PaymentOperationRecoveryOutcome(
            "pending_observation",
            retry_after_seconds=min(86400, remaining),
        )


def _operation_closed_conflict():
    return PaymentConflict(
        "payment_operation_closed",
        "Esta operação foi encerrada sem cobrança. Inicie uma nova operação de pagamento.",
    )


def _preflight_blocking_attempts(order, *, method, now):
    blocking = _blocking_attempts_for_order(order.pk)
    if not blocking:
        return
    if any(
        item.status == PaymentAttempt.Status.PREPARING
        for item in blocking
    ):
        raise PaymentConflict(
            "payment_in_progress",
            "Uma cobrança deste pedido ainda está em andamento. Tente novamente.",
            retry_after=2,
        )
    if any(item.status == PaymentAttempt.Status.UNCERTAIN for item in blocking):
        for item in blocking:
            if item.status == PaymentAttempt.Status.UNCERTAIN:
                reconcile_attempt(item.pk, now=now)
        blocking = _blocking_attempts_for_order(order.pk)
        if not blocking:
            return
    if blocking:
        current = blocking[0]
        if any(item.status == PaymentAttempt.Status.UNCERTAIN for item in blocking):
            raise PaymentConflict(
                "payment_review_required",
                "Há uma cobrança em análise. O pedido não foi liberado.",
                attempt=current,
                retry_after=5,
            )
        if current.method != method:
            outcome = reconcile_and_cancel_order(
                order.pk,
                reason="method_change",
                cancel_if_pending=True,
                now=now,
            )
            if outcome.status == "paid":
                raise PaymentConflict(
                    "order_already_paid",
                    "O pedido já foi pago.",
                    attempt=current,
                )
            if outcome.status == "review":
                raise PaymentConflict(
                    "payment_review_required",
                    "Não foi possível trocar o meio de pagamento enquanto a cobrança anterior não é encerrada.",
                    attempt=current,
                    retry_after=5,
                )
            remaining = _blocking_attempts_for_order(order.pk)
            if remaining:
                raise PaymentConflict(
                    "payment_in_progress",
                    "A cobrança anterior ainda está ativa.",
                    attempt=remaining[0],
                    retry_after=5,
                )
            return
        raise PaymentConflict(
            "payment_in_progress",
            "Já existe uma cobrança ativa para este pedido.",
            attempt=current,
            retry_after=5,
        )


def create_payment_attempt(user, order_id, data, *, now=None, gateway=None):
    now = now or _now()
    parsed = parse_payment_attempt_payload(data)
    order = _order_for_user(user, order_id)
    signature = payment_intent_signature(
        order_id=order.pk,
        method=parsed["method"],
        installments=parsed["installments"],
        settings_version=parsed["settings_version"],
        card_token=parsed["card_token"],
        payment_method_id=parsed["payment_method_id"],
    )
    existing, replayed = _existing_attempt_replay(
        user, parsed["operation_id"], signature
    )
    if existing is not None:
        return existing, True
    if _operation_recovery_closed(
        user.pk, order.pk, parsed["operation_id"]
    ):
        raise _operation_closed_conflict()

    consume_payment_rate_limit(user.pk)
    _preflight_blocking_attempts(
        order, method=parsed["method"], now=now
    )
    settings_obj = get_payment_settings()
    runtime = get_mercado_pago_runtime()
    if runtime.ready is False:
        raise PaymentUnavailable(
            runtime.error_code or "payment_provider_not_configured",
            "O pagamento está indisponível no momento.",
        )
    if parsed["settings_version"] != settings_obj.version:
        raise PaymentConflict(
            "payment_options_changed",
            "As condições de pagamento mudaram. Confira os novos valores.",
            options=public_payment_options(order, now=now),
        )
    if parsed["method"] == PaymentAttempt.Method.PIX:
        if not settings_obj.pix_enabled:
            raise PaymentConflict(
                "payment_method_unavailable",
                "O pagamento via Pix não está habilitado.",
            )
        plan = compute_pix_plan(order.total, settings_obj.pix_discount_percent)
        rate_percent = settings_obj.pix_discount_percent
    else:
        card_ready, reason = _settings_card_ready(settings_obj)
        if not card_ready:
            raise PaymentConflict(
                "payment_method_unavailable",
                "O pagamento com cartão não está habilitado.",
            )
        rates = _installment_rates(settings_obj)
        installments = parsed["installments"]
        if installments not in rates:
            raise PaymentConflict(
                "installment_unavailable",
                "Escolha uma quantidade de parcelas configurada.",
            )
        if installments > 1:
            block_reason = _multi_installment_block_reason(settings_obj, runtime)
            if block_reason == "store_surcharge_disabled":
                raise PaymentConflict(
                    "store_surcharge_disabled",
                    "Parcelas acima de 1x estão desabilitadas pela configuração da loja.",
                )
            if block_reason:
                raise PaymentConflict(
                    "installment_interest_unverified",
                    "Parcelas acima de 1x estão suspensas até a loja validar o custo de financiamento e o valor final cobrado pelo Mercado Pago.",
                )
        rate_percent = rates[installments]
        plan = compute_plan(order.total, rate_percent, installments)
        if plan["total_amount"] > MAX_MONEY:
            raise PaymentConflict(
                "payment_amount_unavailable",
                "O valor final excede o limite permitido.",
            )

    try:
        with transaction.atomic():
            locked_order = _lock_order_and_resources(order.pk)
            if locked_order.user_id != user.pk:
                raise PaymentNotFound("Order not found.")
            existing = _attempt_by_operation(
                user.pk, parsed["operation_id"], lock=True
            )
            if existing is not None:
                if existing.intent_signature != signature:
                    raise PaymentConflict(
                        "payment_operation_conflict",
                        "Esta operação já foi usada com outra intenção.",
                    )
                return existing, True
            if _operation_recovery_closed(
                user.pk, locked_order.pk, parsed["operation_id"]
            ):
                raise _operation_closed_conflict()
            if locked_order.status == Order.Status.PAID:
                raise PaymentConflict(
                    "order_already_paid", "O pedido já foi pago."
                )
            if locked_order.status != Order.Status.AWAITING_PAYMENT:
                raise PaymentConflict(
                    "order_not_payable",
                    "Este pedido não está mais aguardando pagamento.",
                )
            if locked_order.payment_review_required:
                raise PaymentConflict(
                    "payment_review_required",
                    "Há uma cobrança em análise para este pedido.",
                    retry_after=5,
                )
            if effective_order_deadline(locked_order) <= now:
                raise PaymentConflict(
                    "order_expired",
                    "A reserva deste pedido expirou. Crie um novo pedido.",
                )
            if _blocking_attempts_for_order(locked_order.pk, lock=True):
                raise PaymentConflict(
                    "payment_in_progress",
                    "Já existe uma cobrança ativa para este pedido.",
                    retry_after=5,
                )
            if not _reservations_eligible_locked(locked_order, now):
                raise PaymentConflict(
                    "order_reservation_unavailable",
                    "As reservas deste pedido não estão mais elegíveis.",
                )
            current_settings = (
                PaymentSettings.objects.select_for_update()
                .filter(pk=1)
                .first()
            )
            if (
                current_settings is None
                or current_settings.version != settings_obj.version
            ):
                raise PaymentConflict(
                    "payment_options_changed",
                    "As condições de pagamento mudaram. Confira os novos valores.",
                    options=public_payment_options(locked_order, now=now),
                )
            attempt_id = uuid.uuid4()
            attempt = PaymentAttempt.objects.create(
                id=attempt_id,
                order=locked_order,
                user=user,
                method=parsed["method"],
                operation_id=parsed["operation_id"],
                intent_signature=signature,
                reference=f"AP{attempt_id.hex}",
                provider_idempotency_key=str(attempt_id),
                status=PaymentAttempt.Status.PREPARING,
                base_amount=plan["base_amount"],
                rate_percent=rate_percent,
                surcharge_amount=plan["surcharge_amount"],
                total_amount=plan["total_amount"],
                installment_amount=plan["installment_amount"],
                installments=parsed["installments"]
                if parsed["method"] == PaymentAttempt.Method.CARD
                else 1,
                settings_version=current_settings.version,
                environment=runtime.environment,
                credential_fingerprint=_sha256(runtime.access_token),
                card_brand=parsed["payment_method_id"],
                preparing_until=now
                + timedelta(
                    seconds=max(
                        1,
                        int(
                            getattr(
                                settings,
                                "PAYMENTS_PREPARING_LEASE_SECONDS",
                                120,
                            )
                        ),
                    )
                ),
            )
    except IntegrityError:
        existing = _attempt_by_operation(user.pk, parsed["operation_id"])
        if existing is not None:
            if existing.intent_signature != signature:
                raise PaymentConflict(
                    "payment_operation_conflict",
                    "Esta operação já foi usada com outra intenção.",
                )
            return existing, True
        raise
    except PaymentConflict:
        raise

    attempt = _submit_attempt(
        attempt.pk,
        card_token=parsed["card_token"],
        card_brand=parsed["payment_method_id"],
        now=now,
        gateway=gateway,
    )
    return PaymentAttempt.objects.select_related("order", "user").get(
        pk=attempt.pk
    ), False


def _attempt_for_owner(user, order_id, attempt_id):
    order = _order_for_user(user, order_id)
    try:
        parsed_attempt = uuid.UUID(str(attempt_id))
    except (ValueError, TypeError, AttributeError):
        raise PaymentNotFound("Payment attempt not found.") from None
    attempt = (
        PaymentAttempt.objects.select_related("order", "user")
        .filter(pk=parsed_attempt, order_id=order.pk, user_id=user.pk)
        .first()
    )
    if attempt is None:
        raise PaymentNotFound("Payment attempt not found.")
    return attempt


def _search_paging_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value.strip()):
        return int(value.strip())
    return None


def _parse_search_response(data):
    if not isinstance(data, dict):
        return None
    items = data.get("data")
    if not isinstance(items, list):
        return None
    if any(not isinstance(item, dict) for item in items):
        return None
    paging = data.get("paging")
    if paging is None:
        return items, None
    if not isinstance(paging, dict):
        return None
    clean = {}
    for key in ("total", "total_pages", "offset", "limit"):
        if key not in paging:
            continue
        parsed = _search_paging_int(paging.get(key))
        if parsed is None:
            return None
        if key == "limit" and parsed <= 0:
            return None
        clean[key] = parsed
    return items, clean


def _search_remote_by_reference(attempt, gateway, runtime, now):
    begin = (now - timedelta(days=1)).astimezone(dt_timezone.utc)
    end = (now + timedelta(minutes=5)).astimezone(dt_timezone.utc)
    begin_text = begin.isoformat().replace("+00:00", "Z")
    end_text = end.isoformat().replace("+00:00", "Z")
    try:
        max_pages = max(
            1,
            min(
                50,
                int(getattr(settings, "PAYMENTS_SEARCH_MAX_PAGES", 10)),
            ),
        )
    except (TypeError, ValueError):
        max_pages = 10
    page = 1
    page_size = 20
    all_items = []
    total_expected = None
    total_pages = None
    while True:
        try:
            if page == 1:
                response = gateway.search_order_by_reference(
                    attempt.reference,
                    begin_date=begin_text,
                    end_date=end_text,
                )
            else:
                response = gateway.search_order_by_reference(
                    attempt.reference,
                    begin_date=begin_text,
                    end_date=end_text,
                    page=page,
                    page_size=page_size,
                )
        except PaymentProviderError as exc:
            return RemoteSearchOutcome(
                "error",
                code=_safe_code(exc.code, "search_transport_error"),
            )
        except Exception:
            return RemoteSearchOutcome(
                "error", code="search_transport_error"
            )
        status_code = getattr(response, "status_code", 0)
        if (
            not isinstance(status_code, int)
            or isinstance(status_code, bool)
            or not 200 <= status_code < 300
        ):
            safe_status = (
                status_code
                if isinstance(status_code, int)
                and not isinstance(status_code, bool)
                and 100 <= status_code <= 599
                else 0
            )
            return RemoteSearchOutcome(
                "error",
                code=(
                    f"search_http_{safe_status}"
                    if safe_status
                    else "search_http_error"
                ),
            )
        parsed = _parse_search_response(getattr(response, "data", None))
        if parsed is None:
            return RemoteSearchOutcome(
                "error", code="search_invalid_response"
            )
        items, paging = parsed
        all_items.extend(items)
        if paging is not None:
            if "total" in paging:
                if total_expected is None:
                    total_expected = paging["total"]
                elif total_expected != paging["total"]:
                    return RemoteSearchOutcome(
                        "error", code="search_inconsistent_paging"
                    )
            if "total_pages" in paging:
                if total_pages is None:
                    total_pages = paging["total_pages"]
                elif total_pages != paging["total_pages"]:
                    return RemoteSearchOutcome(
                        "error", code="search_inconsistent_paging"
                    )
            if "limit" in paging:
                page_size = paging["limit"]
            elif page == 1:
                page_size = 20
        if paging is None:
            has_more = False
        else:
            if total_pages is None and total_expected is not None:
                total_pages = (
                    (total_expected + page_size - 1) // page_size
                    if page_size
                    else 1
                )
            if total_pages is not None:
                has_more = page < total_pages
            elif total_expected is not None:
                has_more = len(all_items) < total_expected
            elif len(items) >= page_size:
                return RemoteSearchOutcome(
                    "error", code="search_pagination_unknown"
                )
            else:
                has_more = False
        if not has_more:
            break
        if page >= max_pages:
            return RemoteSearchOutcome(
                "error", code="search_pagination_limit"
            )
        page += 1
    if total_expected is not None and len(all_items) < total_expected:
        return RemoteSearchOutcome(
            "error", code="search_partial_results"
        )
    matches = [
        item
        for item in all_items
        if item.get("external_reference") == attempt.reference
    ]
    if matches:
        return RemoteSearchOutcome("found", tuple(matches))
    return RemoteSearchOutcome("empty")


def _reconcile_attempt_with_data(
    attempt_id,
    *,
    now=None,
    gateway=None,
    cancel_if_pending=False,
    provider_order_id_override=None,
    include_terminal=False,
    raise_errors=False,
    source="reconcile",
):
    now = now or _now()
    attempt = (
        PaymentAttempt.objects.select_related("order", "user")
        .filter(pk=attempt_id)
        .first()
    )
    if attempt is None:
        raise PaymentNotFound("Payment attempt not found.")
    if attempt.status in TERMINAL_STATUSES and not include_terminal:
        return attempt, None
    lookup_order_id = attempt.provider_order_id or provider_order_id_override
    runtime = get_mercado_pago_runtime()
    if not runtime.ready:
        code = runtime.error_code or "payment_provider_not_configured"
        if attempt.status not in TERMINAL_STATUSES:
            attempt = _mark_uncertain_after_provider_error(
                attempt.pk, code, now=now
            )
        if raise_errors:
            raise PaymentProviderError(code, retryable=True)
        return attempt, None
    if (
        attempt.environment != runtime.environment
        or attempt.credential_fingerprint != _sha256(runtime.access_token)
    ):
        code = "payment_credentials_changed"
        if attempt.status not in TERMINAL_STATUSES:
            attempt = _mark_uncertain_after_provider_error(
                attempt.pk, code, now=now, incident=True
            )
        if raise_errors:
            raise PaymentProviderError(code, retryable=True)
        return attempt, None
    gateway = gateway or get_gateway(runtime)

    def fail(
        code,
        *,
        incident=False,
        force_review=False,
        mark_uncertain=False,
        retryable=True,
    ):
        updated = _record_reconcile_failure(
            attempt.pk,
            code,
            now=now,
            incident=incident,
            force_review=force_review,
            mark_uncertain=mark_uncertain,
            include_terminal=True,
        )
        if raise_errors:
            exc = PaymentProviderError(
                _safe_code(code, "provider_error"), retryable=retryable
            )
            exc._reconcile_recorded = True
            raise exc
        return updated, None

    data = None
    try:
        if lookup_order_id:
            response = gateway.get_order(lookup_order_id)
            if 200 <= response.status_code < 300:
                if not isinstance(response.data, dict):
                    return fail(
                        "payment_provider_invalid_response",
                        incident=True,
                        mark_uncertain=True,
                    )
                data = response.data
            elif response.status_code == 404:
                data = None
            elif response.status_code in (401, 403):
                return fail(
                    f"provider_http_{response.status_code}",
                    incident=True,
                    mark_uncertain=True,
                )
            elif response.status_code == 429 or response.status_code >= 500:
                raise PaymentProviderError(
                    "payment_provider_unavailable",
                    retryable=True,
                    status_code=response.status_code,
                )
            else:
                return fail(
                    f"provider_http_{response.status_code}",
                    incident=True,
                    mark_uncertain=True,
                )
        else:
            outcome = _search_remote_by_reference(
                attempt, gateway, runtime, now
            )
            if outcome.kind == "error":
                return fail(
                    outcome.code,
                    incident=True,
                    force_review=True,
                    mark_uncertain=True,
                )
            if outcome.kind == "empty":
                if (
                    attempt.status == PaymentAttempt.Status.PREPARING
                    and attempt.preparing_until is not None
                    and attempt.preparing_until > now
                ):
                    # The original POST may still be in flight.
                    return attempt, None
                return fail(
                    "remote_order_absence_unproven",
                    force_review=True,
                    mark_uncertain=True,
                )
            matches = list(outcome.matches)
            if len(matches) > 1:
                with transaction.atomic():
                    order = _lock_order_and_resources(attempt.order_id)
                    locked = (
                        PaymentAttempt.objects.select_for_update()
                        .filter(pk=attempt.pk)
                        .first()
                    )
                    _create_incident(
                        order,
                        locked,
                        "reference_mismatch",
                        "multiple_remote_orders",
                        {"source": source},
                        now=now,
                    )
                    locked.status = PaymentAttempt.Status.UNCERTAIN
                    locked.failure_code = "multiple_remote_orders"
                    locked.preparing_until = None
                    locked.save()
                    order.payment_review_required = True
                    order.payment_review_reason = "reference_mismatch"
                    order.save(
                        update_fields=[
                            "payment_review_required",
                            "payment_review_reason",
                            "updated_at",
                        ]
                    )
                updated = PaymentAttempt.objects.get(pk=attempt.pk)
                if raise_errors:
                    exc = PaymentProviderError(
                        "multiple_remote_orders", retryable=False
                    )
                    exc._reconcile_recorded = True
                    raise exc
                return updated, None
            data = matches[0]
        if data is None:
            raise PaymentProviderError(
                "payment_provider_invalid_response", retryable=True
            )
        attempt, classification = _apply_remote_snapshot(
            attempt.pk,
            data,
            source=source,
            now=now,
            runtime=runtime,
        )
        if classification.incident_kind:
            return attempt, None
        if cancel_if_pending and attempt.status in (
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.ACTION_REQUIRED,
        ):
            if not attempt.provider_order_id:
                return attempt, data
            cancel_key = f"cancel-{attempt.id.hex}"[:64]
            cancel_response = gateway.cancel_order(
                attempt.provider_order_id, idempotency_key=cancel_key
            )
            if 200 <= cancel_response.status_code < 300:
                cancel_data = cancel_response.data
                if isinstance(cancel_data, dict) and cancel_data:
                    status = _safe_code(cancel_data.get("status"), "")
                    if status == "canceled":
                        attempt, classification = _apply_remote_snapshot(
                            attempt.pk,
                            cancel_data,
                            source="cancel",
                            now=now,
                            runtime=runtime,
                        )
                        return attempt, None
                refreshed = gateway.get_order(attempt.provider_order_id)
                if 200 <= refreshed.status_code < 300:
                    if not isinstance(refreshed.data, dict):
                        raise PaymentProviderError(
                            "payment_provider_invalid_response", retryable=True
                        )
                    attempt, classification = _apply_remote_snapshot(
                        attempt.pk,
                        refreshed.data,
                        source="cancel_verify",
                        now=now,
                        runtime=runtime,
                    )
                    return attempt, None
                raise PaymentProviderError(
                    "payment_provider_invalid_response", retryable=True
                )
            if cancel_response.status_code == 404:
                refreshed = gateway.get_order(attempt.provider_order_id)
                if 200 <= refreshed.status_code < 300:
                    if not isinstance(refreshed.data, dict):
                        raise PaymentProviderError(
                            "payment_provider_invalid_response", retryable=True
                        )
                    attempt, classification = _apply_remote_snapshot(
                        attempt.pk,
                        refreshed.data,
                        source="cancel_verify",
                        now=now,
                        runtime=runtime,
                    )
                    return attempt, (
                        refreshed.data if not classification.incident_kind else None
                    )
            raise PaymentProviderError(
                "payment_cancel_failed",
                retryable=cancel_response.status_code
                in (409, 423, 424, 429)
                or cancel_response.status_code >= 500,
                status_code=cancel_response.status_code,
            )
        return attempt, data if not classification.incident_kind else None
    except PaymentProviderError as exc:
        if not getattr(exc, "_reconcile_recorded", False):
            attempt = _record_reconcile_failure(
                attempt.pk,
                exc.code,
                now=now,
                incident=exc.retryable or cancel_if_pending,
                force_review=cancel_if_pending,
                include_terminal=True,
            )
        if raise_errors:
            raise
        return attempt, None


def reconcile_attempt(
    attempt_id,
    *,
    now=None,
    gateway=None,
    cancel_if_pending=False,
    provider_order_id_override=None,
    include_terminal=False,
    raise_errors=False,
    source="reconcile",
):
    attempt, _data = _reconcile_attempt_with_data(
        attempt_id,
        now=now,
        gateway=gateway,
        cancel_if_pending=cancel_if_pending,
        provider_order_id_override=provider_order_id_override,
        include_terminal=include_terminal,
        raise_errors=raise_errors,
        source=source,
    )
    return attempt


def _record_reconcile_failure(
    attempt_id,
    code,
    *,
    now,
    incident=False,
    force_review=False,
    mark_uncertain=False,
    include_terminal=False,
):
    clean_code = _safe_code(code, "provider_error")[:64]
    with transaction.atomic():
        current = (
            PaymentAttempt.objects.filter(pk=attempt_id)
            .only("pk", "order_id", "status")
            .first()
        )
        if current is None:
            raise PaymentNotFound("Payment attempt not found.")
        if current.status in TERMINAL_STATUSES:
            return PaymentAttempt.objects.select_related("order", "user").get(
                pk=attempt_id
            )
        order = _lock_order_and_resources(current.order_id)
        attempt = (
            PaymentAttempt.objects.select_for_update()
            .select_related("order")
            .filter(pk=attempt_id)
            .first()
        )
        if attempt is None:
            raise PaymentNotFound("Payment attempt not found.")
        if attempt.status in TERMINAL_STATUSES:
            return attempt
        attempt.reconcile_attempts += 1
        attempt.last_reconciled_at = now
        attempt.evidence = _sanitize_evidence(
            {**(attempt.evidence or {}), "failure_code": clean_code}
        )
        if mark_uncertain:
            attempt.status = PaymentAttempt.Status.UNCERTAIN
            attempt.preparing_until = None
            attempt.failure_code = clean_code
        max_attempts = max(
            1,
            int(
                getattr(settings, "PAYMENTS_RECONCILE_MAX_ATTEMPTS", 10)
            ),
        )
        if force_review:
            _mark_review_required_locked(
                order, "reconciliation_required", now
            )
        if attempt.reconcile_attempts >= max_attempts:
            attempt.status = PaymentAttempt.Status.UNCERTAIN
            attempt.failure_code = "reconciliation_exhausted"
            attempt.preparing_until = None
            _mark_review_required_locked(
                order, "reconciliation_exhausted", now
            )
            _create_incident(
                order,
                attempt,
                "reconciliation_exhausted",
                clean_code,
                attempt.evidence,
                now=now,
            )
        elif incident:
            _create_incident(
                order,
                attempt,
                "provider_uncertain",
                clean_code,
                attempt.evidence,
                now=now,
            )
        attempt.save()
        return attempt


def _cleanup_review_after_terminal_locked(order, now):
    _clear_review_if_no_blocking_locked(
        order, TRANSIENT_REVIEW_REASONS, now
    )
    _release_hold_if_no_blocking_locked(order, now)


def reconcile_and_cancel_order(
    order_id, *, reason, cancel_if_pending=True, now=None, gateway=None
):
    now = now or _now()
    order = Order.objects.filter(pk=order_id).first()
    if order is None:
        return ReconciliationOutcome("missing")
    if order.status == Order.Status.PAID:
        return ReconciliationOutcome("paid")
    blocking = _blocking_attempts_for_order(order.pk)
    if not blocking:
        with transaction.atomic():
            locked_order = _lock_order_and_resources(order.pk)
            if locked_order.status == Order.Status.PAID:
                return ReconciliationOutcome("paid")
            attempts = _blocking_attempts_for_order(
                locked_order.pk, lock=True
            )
            if attempts:
                active_preparing = any(
                    item.status == PaymentAttempt.Status.PREPARING
                    and item.preparing_until is not None
                    and item.preparing_until > now
                    for item in attempts
                )
                return ReconciliationOutcome(
                    "in_progress" if active_preparing else "review",
                    reviewed=1,
                )
            _cleanup_review_after_terminal_locked(locked_order, now)
            if locked_order.payment_review_required:
                return ReconciliationOutcome("review")
            return ReconciliationOutcome("clear")
    if any(
        item.status == PaymentAttempt.Status.PREPARING
        and item.preparing_until is not None
        and item.preparing_until > now
        for item in blocking
    ):
        # Creation POST is still in flight: never expire/cancel or mark
        # review underneath it; the local preparing lease protects holds.
        return ReconciliationOutcome("in_progress", reviewed=1)
    # Mark review while network work runs so no new attempt can slip in.
    with transaction.atomic():
        locked_order = _lock_order_and_resources(order.pk)
        attempts = _blocking_attempts_for_order(locked_order.pk)
        if not attempts:
            _cleanup_review_after_terminal_locked(locked_order, now)
            if locked_order.status == Order.Status.PAID:
                return ReconciliationOutcome("paid")
            if locked_order.payment_review_required:
                return ReconciliationOutcome("review")
            return ReconciliationOutcome("clear")
        if locked_order.status == Order.Status.PAID:
            return ReconciliationOutcome("paid")
        if any(
            item.status == PaymentAttempt.Status.PREPARING
            and item.preparing_until is not None
            and item.preparing_until > now
            for item in attempts
        ):
            return ReconciliationOutcome("in_progress", reviewed=1)
        _mark_review_required_locked(
            locked_order,
            reason if reason is not None else "reconciliation_required",
            now,
        )
    reviewed = 0
    for item in attempts:
        if item.status == PaymentAttempt.Status.PREPARING:
            if (
                item.preparing_until is not None
                and item.preparing_until > now
            ):
                reviewed += 1
                continue
        reconciled = reconcile_attempt(
            item.pk,
            now=now,
            gateway=gateway,
            cancel_if_pending=cancel_if_pending,
        )
        if reconciled.status in BLOCKING_STATUSES:
            reviewed += 1
    remaining = _blocking_attempts_for_order(order.pk)
    current = Order.objects.filter(pk=order.pk).first()
    if current is None:
        return ReconciliationOutcome("missing")
    if current.status == Order.Status.PAID:
        with transaction.atomic():
            locked_order = _lock_order_and_resources(current.pk)
            if locked_order.payment_review_required:
                locked_order.payment_review_required = False
                locked_order.payment_review_reason = ""
                locked_order.save(
                    update_fields=[
                        "payment_review_required",
                        "payment_review_reason",
                        "updated_at",
                    ]
                )
            if locked_order.payment_hold_until is not None:
                locked_order.payment_hold_until = None
                locked_order.save(
                    update_fields=["payment_hold_until", "updated_at"]
                )
        return ReconciliationOutcome("paid", reviewed=reviewed)
    if remaining:
        with transaction.atomic():
            locked_order = _lock_order_and_resources(current.pk)
            if locked_order.status == Order.Status.PAID:
                return ReconciliationOutcome("paid", reviewed=reviewed)
            _mark_review_required_locked(
                locked_order,
                reason if reason is not None else "reconciliation_required",
                now,
            )
        return ReconciliationOutcome("review", reviewed=reviewed)
    with transaction.atomic():
        locked_order = _lock_order_and_resources(current.pk)
        if locked_order.status == Order.Status.PAID:
            if locked_order.payment_review_required:
                locked_order.payment_review_required = False
                locked_order.payment_review_reason = ""
                locked_order.save(
                    update_fields=[
                        "payment_review_required",
                        "payment_review_reason",
                        "updated_at",
                    ]
                )
            return ReconciliationOutcome("paid", reviewed=reviewed)
        if _blocking_attempts_for_order(locked_order.pk, lock=True):
            _mark_review_required_locked(
                locked_order,
                reason if reason is not None else "reconciliation_required",
                now,
            )
            return ReconciliationOutcome("review", reviewed=reviewed)
        _cleanup_review_after_terminal_locked(locked_order, now)
        if locked_order.payment_review_required:
            return ReconciliationOutcome("review", reviewed=reviewed)
    return ReconciliationOutcome("clear", reviewed=reviewed)


def refresh_attempt_for_owner(user, order_id, attempt_id, *, now=None, gateway=None):
    now = now or _now()
    attempt = _attempt_for_owner(user, order_id, attempt_id)
    remote_data = None
    sync_error = ""
    if attempt.status not in TERMINAL_STATUSES:
        hold_expired = bool(
            attempt.hold_expires_at is not None
            and attempt.hold_expires_at <= now
        )
        try:
            attempt, remote_data = _reconcile_attempt_with_data(
                attempt.pk,
                now=now,
                gateway=gateway,
                cancel_if_pending=hold_expired,
            )
        except PaymentProviderError as exc:
            attempt = PaymentAttempt.objects.select_related("order", "user").get(
                pk=attempt.pk
            )
            sync_error = exc.code
        if (
            attempt.status
            in (
                PaymentAttempt.Status.PENDING,
                PaymentAttempt.Status.ACTION_REQUIRED,
            )
            and attempt.hold_expires_at is not None
            and attempt.hold_expires_at <= now
        ):
            remote_data = None
            sync_error = sync_error or "payment_hold_expired"
    return attempt, remote_data, sync_error


def serialize_attempt_for_owner(attempt, *, remote_data=None, sync_error=""):
    from .http import serialize_attempt_detail

    return serialize_attempt_detail(
        attempt, remote_data=remote_data, sync_error=sync_error
    )


def webhook_max_attempts():
    try:
        return max(
            1,
            int(getattr(settings, "PAYMENTS_WEBHOOK_MAX_ATTEMPTS", 6)),
        )
    except (TypeError, ValueError):
        return 6


def _webhook_claim_lease_seconds():
    try:
        return max(
            1,
            int(
                getattr(
                    settings, "PAYMENTS_WEBHOOK_CLAIM_LEASE_SECONDS", 120
                )
            ),
        )
    except (TypeError, ValueError):
        return 120


def _webhook_backoff_seconds(attempts):
    try:
        base = max(
            1,
            int(getattr(settings, "PAYMENTS_WEBHOOK_RETRY_BASE_SECONDS", 60)),
        )
        cap = max(
            base,
            int(getattr(settings, "PAYMENTS_WEBHOOK_RETRY_MAX_SECONDS", 3600)),
        )
    except (TypeError, ValueError):
        base, cap = 60, 3600
    exponent = max(0, min(int(attempts) - 1, 10))
    return min(cap, base * (2**exponent))


def _finalize_exhausted_webhook_locked(event, *, now):
    code = _safe_code(
        event.last_error_code or "webhook_claim_lease_expired",
        "webhook_claim_lease_expired",
    )[:64]
    event.status = PaymentWebhookEvent.Status.FAILED
    event.last_error_code = code
    event.next_attempt_at = None
    event.save(
        update_fields=["status", "last_error_code", "next_attempt_at"]
    )
    if event.attempt_id:
        order, attempt = _lock_order_and_attempt_for_update(event.attempt_id)
        if attempt is not None:
            _create_incident(
                order,
                attempt,
                "webhook_retry_exhausted",
                code,
                {
                    "source": "webhook",
                    "event_id": str(event.pk),
                    "failure_code": code,
                },
                now=now,
            )


def _claim_webhook_event(event_id, *, now):
    with transaction.atomic():
        event = (
            PaymentWebhookEvent.objects.select_for_update()
            .filter(pk=event_id)
            .first()
        )
        if event is None:
            return None, "missing"
        event_attempt = (
            PaymentAttempt.objects.select_related("order")
            .filter(pk=event.attempt_id)
            .first()
            if event.attempt_id
            else None
        )
        if event.status in (
            PaymentWebhookEvent.Status.PROCESSED,
            PaymentWebhookEvent.Status.IGNORED,
        ):
            return None, "duplicate"
        if (
            event.status == PaymentWebhookEvent.Status.QUEUED
            and event.next_attempt_at is not None
            and event.next_attempt_at > now
        ):
            return None, "in_progress"
        if (
            event.status == PaymentWebhookEvent.Status.QUEUED
            and event.attempts >= webhook_max_attempts()
        ):
            _finalize_exhausted_webhook_locked(event, now=now)
            return None, "exhausted"
        if event.attempts >= webhook_max_attempts():
            return None, "exhausted"
        if (
            event.status == PaymentWebhookEvent.Status.FAILED
            and event.next_attempt_at is None
            and event.attempts > 0
        ):
            return None, "exhausted"
        attempt = event_attempt
        if attempt is None:
            if event.provider_order_id:
                attempt = PaymentAttempt.objects.filter(
                    provider_order_id=event.provider_order_id
                ).first()
            if attempt is None and event.external_reference:
                attempt = PaymentAttempt.objects.filter(
                    reference=event.external_reference
                ).first()
        if attempt is None:
            event.attempt = None
            event.status = PaymentWebhookEvent.Status.IGNORED
            event.processed_at = now
            event.last_error_code = "unknown_order"
            event.next_attempt_at = None
            event.save(
                update_fields=[
                    "attempt",
                    "status",
                    "processed_at",
                    "last_error_code",
                    "next_attempt_at",
                ]
            )
            return None, "ignored"
        if (
            event.provider_order_id
            and attempt.provider_order_id
            and event.provider_order_id != attempt.provider_order_id
        ):
            event.attempt = attempt
            event.status = PaymentWebhookEvent.Status.IGNORED
            event.processed_at = now
            event.last_error_code = "reference_mismatch"
            event.next_attempt_at = None
            event.save(
                update_fields=[
                    "attempt",
                    "status",
                    "processed_at",
                    "last_error_code",
                    "next_attempt_at",
                ]
            )
            return None, "ignored"
        event.attempt = attempt
        event.status = PaymentWebhookEvent.Status.QUEUED
        event.attempts += 1
        event.next_attempt_at = now + timedelta(
            seconds=_webhook_claim_lease_seconds()
        )
        event.save(
            update_fields=[
                "attempt",
                "status",
                "attempts",
                "next_attempt_at",
            ]
        )
        return event, ""


def _record_webhook_failure(event_id, exc, *, now):
    code = _safe_code(getattr(exc, "code", "provider_error"), "provider_error")[:64]
    exhausted = False
    with transaction.atomic():
        locked = (
            PaymentWebhookEvent.objects.select_for_update()
            .filter(pk=event_id)
            .first()
        )
        if locked is None:
            return {"status": "missing"}
        if locked.status in (
            PaymentWebhookEvent.Status.PROCESSED,
            PaymentWebhookEvent.Status.IGNORED,
        ):
            return {"status": "duplicate"}
        locked.status = PaymentWebhookEvent.Status.FAILED
        locked.last_error_code = code
        exhausted = locked.attempts >= webhook_max_attempts()
        if exhausted:
            locked.next_attempt_at = None
            if locked.attempt_id:
                order, attempt = _lock_order_and_attempt_for_update(
                    locked.attempt_id
                )
                if attempt is not None:
                    _create_incident(
                        order,
                        attempt,
                        "webhook_retry_exhausted",
                        code,
                        {
                            "source": "webhook",
                            "event_id": str(locked.pk),
                            "failure_code": code,
                        },
                        now=now,
                    )
        else:
            locked.next_attempt_at = now + timedelta(
                seconds=_webhook_backoff_seconds(locked.attempts)
            )
        locked.save(
            update_fields=[
                "status",
                "last_error_code",
                "next_attempt_at",
            ]
        )
    return {"status": "retry", "code": code, "exhausted": exhausted}


def process_webhook_event(event_id, *, now=None, gateway=None):
    now = now or _now()
    event, outcome = _claim_webhook_event(event_id, now=now)
    if event is None:
        if outcome == "in_progress":
            return {"status": "retry", "code": "webhook_in_progress"}
        if outcome == "exhausted":
            return {"status": "exhausted"}
        return {"status": outcome}
    attempt = event.attempt
    lookup_override = (
        event.provider_order_id if not attempt.provider_order_id else None
    )
    try:
        runtime = get_mercado_pago_runtime()
        if not runtime.ready:
            raise PaymentProviderError(
                runtime.error_code or "payment_provider_not_configured",
                retryable=True,
            )
        attempt = reconcile_attempt(
            attempt.pk,
            now=now,
            gateway=gateway,
            cancel_if_pending=False,
            provider_order_id_override=lookup_override,
            include_terminal=True,
            raise_errors=True,
            source=(
                "webhook_late"
                if attempt.status in TERMINAL_STATUSES
                else "webhook"
            ),
        )
    except PaymentProviderError as exc:
        return _record_webhook_failure(event.pk, exc, now=now)
    with transaction.atomic():
        locked = (
            PaymentWebhookEvent.objects.select_for_update()
            .filter(pk=event.pk)
            .first()
        )
        if locked is None:
            return {"status": "missing"}
        if locked.status in (
            PaymentWebhookEvent.Status.PROCESSED,
            PaymentWebhookEvent.Status.IGNORED,
        ):
            return {"status": "duplicate"}
        locked.status = PaymentWebhookEvent.Status.PROCESSED
        locked.processed_at = now
        locked.last_error_code = attempt.failure_code[:64]
        locked.attempt = attempt
        locked.next_attempt_at = None
        locked.save(
            update_fields=[
                "status",
                "processed_at",
                "last_error_code",
                "attempt",
                "next_attempt_at",
            ]
        )
    return {"status": "processed", "attempt_id": str(attempt.pk)}


def _post_approval_retry_delay_seconds(failures):
    try:
        base = max(
            1,
            int(
                getattr(
                    settings,
                    "PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS",
                    60,
                )
            ),
        )
        cap = max(
            base,
            int(
                getattr(
                    settings,
                    "PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS",
                    3600,
                )
            ),
        )
    except (TypeError, ValueError):
        base, cap = 60, 3600
    exponent = max(0, min(int(failures) - 1, 10))
    return min(cap, base * (2**exponent))


def _post_approval_failure_code(exc):
    status = getattr(exc, "status_code", 0)
    if (
        isinstance(status, int)
        and not isinstance(status, bool)
        and (status == 429 or 500 <= status <= 599)
    ):
        return f"provider_http_{status}"[:64]
    return _safe_code(
        getattr(exc, "code", "provider_error"), "provider_error"
    )[:64]


POST_APPROVAL_COUNTER_CAPACITY = 2_147_483_647


def _post_approval_counter_capacity():
    try:
        field = PaymentAttempt._meta.get_field("post_approval_checks")
        limits = []
        for validator in getattr(field, "validators", ()):
            limit = getattr(validator, "limit_value", None)
            if (
                isinstance(limit, int)
                and not isinstance(limit, bool)
                and limit > 0
            ):
                limits.append(limit)
    except Exception:
        limits = []
    return min(limits) if limits else POST_APPROVAL_COUNTER_CAPACITY


def _post_approval_grace_seconds():
    try:
        value = int(
            getattr(
                settings,
                "PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS",
                300,
            )
        )
    except (TypeError, ValueError):
        value = 300
    return max(0, min(86400, value))


def _post_approval_required_checks(interval, window_days):
    try:
        window_seconds = max(1, int(window_days)) * 86400
        interval_seconds = max(1, int(interval))
    except (TypeError, ValueError):
        return 121
    return max(1, math.ceil(window_seconds / interval_seconds) + 1)


def _alert_post_approval_configuration(
    order, locked, *, code, now
):
    locked.post_approval_alerted_at = now
    locked.post_approval_next_check_at = None
    locked.save(
        update_fields=[
            "post_approval_alerted_at",
            "post_approval_next_check_at",
            "updated_at",
        ]
    )
    _create_incident(
        order,
        locked,
        "post_approval_reconciliation_exhausted",
        code,
        {
            "source": "post_approval",
            "failure_code": code,
        },
        now=now,
    )


def _post_approval_coverage_complete(locked, window_end):
    return bool(
        window_end is not None
        and locked.post_approval_checks > 0
        and locked.post_approval_failures == 0
        and locked.post_approval_checked_at is not None
        and locked.post_approval_checked_at >= window_end
        and locked.post_approval_next_check_at is None
    )


def _record_post_approval_success(
    attempt_id,
    *,
    now,
    interval,
    window_days,
    max_checks,
    required_checks,
):
    capacity = _post_approval_counter_capacity()
    with transaction.atomic():
        order, locked = _lock_order_and_attempt_for_update(attempt_id)
        if (
            locked is None
            or locked.status != PaymentAttempt.Status.APPROVED
            or order.status != Order.Status.PAID
            or locked.post_approval_alerted_at is not None
        ):
            return False
        window_end = (
            locked.approved_at + timedelta(days=window_days)
            if locked.approved_at is not None
            else None
        )
        if _post_approval_coverage_complete(locked, window_end):
            return False
        if locked.post_approval_checks >= capacity:
            _alert_post_approval_configuration(
                order,
                locked,
                code="post_approval_config_inconsistent",
                now=now,
            )
            return True
        locked.post_approval_checks += 1
        locked.post_approval_failures = 0
        locked.post_approval_last_error = ""
        locked.post_approval_checked_at = now
        next_check_at = now + timedelta(seconds=interval)
        if window_end is not None and (
            now >= window_end or next_check_at >= window_end
        ):
            next_check_at = window_end if now < window_end else None
        config_inconsistent = (
            max_checks < required_checks
            and locked.post_approval_checks >= max_checks
            and (window_end is None or now < window_end)
        )
        if config_inconsistent:
            locked.post_approval_next_check_at = None
            locked.post_approval_alerted_at = now
            locked.save(
                update_fields=[
                    "post_approval_checks",
                    "post_approval_failures",
                    "post_approval_last_error",
                    "post_approval_checked_at",
                    "post_approval_next_check_at",
                    "post_approval_alerted_at",
                    "updated_at",
                ]
            )
            _create_incident(
                order,
                locked,
                "post_approval_reconciliation_exhausted",
                "post_approval_config_inconsistent",
                {
                    "source": "post_approval",
                    "failure_code": "post_approval_config_inconsistent",
                },
                now=now,
            )
            return True
        locked.post_approval_next_check_at = next_check_at
        locked.save(
            update_fields=[
                "post_approval_checks",
                "post_approval_failures",
                "post_approval_last_error",
                "post_approval_checked_at",
                "post_approval_next_check_at",
                "post_approval_alerted_at",
                "updated_at",
            ]
        )
        return True


def _record_post_approval_failure(
    attempt_id, code, *, now, max_checks, window_days
):
    clean_code = _safe_code(code, "provider_error")[:64]
    capacity = _post_approval_counter_capacity()
    with transaction.atomic():
        order, locked = _lock_order_and_attempt_for_update(attempt_id)
        if (
            locked is None
            or locked.status != PaymentAttempt.Status.APPROVED
            or order.status != Order.Status.PAID
        ):
            return False
        if locked.post_approval_alerted_at is not None:
            return False
        window_end = (
            locked.approved_at + timedelta(days=window_days)
            if locked.approved_at is not None
            else None
        )
        if _post_approval_coverage_complete(locked, window_end):
            return False
        if locked.post_approval_failures >= capacity:
            _alert_post_approval_configuration(
                order,
                locked,
                code="post_approval_config_inconsistent",
                now=now,
            )
            return True
        locked.post_approval_failures += 1
        locked.post_approval_last_error = clean_code
        locked.post_approval_checked_at = now
        deadline = (
            window_end
            + timedelta(seconds=_post_approval_grace_seconds())
            if window_end is not None
            else None
        )
        # A failed GET inside grace still has a retry due (capped at the
        # inclusive deadline). Once the deadline itself fails, coverage is
        # exhausted and the incident is created in this same transaction.
        if (
            locked.post_approval_failures >= max_checks
            or (deadline is not None and now >= deadline)
        ):
            locked.post_approval_next_check_at = None
            locked.post_approval_alerted_at = now
            locked.save(
                update_fields=[
                    "post_approval_failures",
                    "post_approval_last_error",
                    "post_approval_checked_at",
                    "post_approval_next_check_at",
                    "post_approval_alerted_at",
                    "updated_at",
                ]
            )
            _create_incident(
                order,
                locked,
                "post_approval_reconciliation_exhausted",
                clean_code,
                {
                    "source": "post_approval",
                    "failure_code": clean_code,
                },
                now=now,
            )
            return True
        next_check_at = now + timedelta(
            seconds=_post_approval_retry_delay_seconds(
                locked.post_approval_failures
            )
        )
        if deadline is not None and next_check_at > deadline:
            next_check_at = deadline
        locked.post_approval_next_check_at = next_check_at
        locked.save(
            update_fields=[
                "post_approval_failures",
                "post_approval_last_error",
                "post_approval_checked_at",
                "post_approval_next_check_at",
                "post_approval_alerted_at",
                "updated_at",
            ]
        )
        return True


def _alert_post_approval_window_gaps(
    *,
    now,
    window_cutoff,
    window_days,
    grace_seconds,
    batch_size,
    max_checks,
    required_checks,
):
    config_inconsistent = max_checks < required_checks
    window_delta = timedelta(days=window_days)
    grace_cutoff = window_cutoff - timedelta(seconds=grace_seconds)
    # Failures during grace still have a retry due (capped at the inclusive
    # deadline); only past it is the uncovered window an incident.
    queryset = PaymentAttempt.objects.select_related("order").filter(
        status=PaymentAttempt.Status.APPROVED,
        order__status=Order.Status.PAID,
        approved_at__lt=grace_cutoff,
        post_approval_alerted_at__isnull=True,
    )
    if config_inconsistent:
        queryset = queryset.filter(
            Q(post_approval_failures__gt=0)
            | Q(post_approval_checks__gte=max_checks)
        )
    else:
        queryset = queryset.filter(post_approval_failures__gt=0)
    attempts = list(queryset.order_by("approved_at", "pk")[:batch_size])
    alerted = 0
    for attempt in attempts:
        with transaction.atomic():
            order, locked = _lock_order_and_attempt_for_update(attempt.pk)
            if (
                locked is None
                or locked.status != PaymentAttempt.Status.APPROVED
                or order.status != Order.Status.PAID
                or locked.post_approval_alerted_at is not None
                or locked.approved_at is None
                or locked.approved_at >= grace_cutoff
            ):
                continue
            if locked.post_approval_failures > 0:
                code = _safe_code(
                    locked.post_approval_last_error,
                    "post_approval_monitoring_failed",
                )[:64]
            elif config_inconsistent and (
                locked.post_approval_checks >= max_checks
            ):
                code = "post_approval_config_inconsistent"
            else:
                continue
            locked.post_approval_alerted_at = now
            locked.post_approval_next_check_at = None
            locked.save(
                update_fields=[
                    "post_approval_alerted_at",
                    "post_approval_next_check_at",
                    "updated_at",
                ]
            )
            _create_incident(
                order,
                locked,
                "post_approval_reconciliation_exhausted",
                code,
                {
                    "source": "post_approval",
                    "failure_code": code,
                },
                now=now,
            )
            alerted += 1

    # The exact grace boundary is still eligible for a final observation;
    # alert a coverage gap only once the window+grace deadline has passed.
    gap_attempts = list(
        PaymentAttempt.objects.select_related("order")
        .annotate(
            post_approval_window_end=ExpressionWrapper(
                F("approved_at") + window_delta,
                output_field=DateTimeField(),
            )
        )
        .filter(
            status=PaymentAttempt.Status.APPROVED,
            order__status=Order.Status.PAID,
            approved_at__isnull=False,
            approved_at__lt=grace_cutoff,
            post_approval_alerted_at__isnull=True,
            post_approval_failures=0,
        )
        .filter(
            Q(post_approval_checks__gt=0)
            | Q(post_approval_checked_at__isnull=False)
            | Q(post_approval_next_check_at__isnull=False)
        )
        .filter(
            Q(post_approval_checked_at__isnull=True)
            | Q(
                post_approval_checked_at__lt=F(
                    "post_approval_window_end"
                )
            )
        )
        .order_by("approved_at", "pk")[:batch_size]
    )
    for attempt in gap_attempts:
        with transaction.atomic():
            order, locked = _lock_order_and_attempt_for_update(attempt.pk)
            if (
                locked is None
                or locked.status != PaymentAttempt.Status.APPROVED
                or order.status != Order.Status.PAID
                or locked.post_approval_alerted_at is not None
                or locked.approved_at is None
                or locked.approved_at >= grace_cutoff
                or locked.post_approval_failures > 0
            ):
                continue
            window_end = locked.approved_at + window_delta
            if (
                locked.post_approval_checked_at is not None
                and locked.post_approval_checked_at >= window_end
            ):
                continue
            if not (
                locked.post_approval_checks
                or locked.post_approval_checked_at is not None
                or locked.post_approval_next_check_at is not None
            ):
                continue
            code = "post_approval_coverage_gap"
            locked.post_approval_alerted_at = now
            locked.post_approval_next_check_at = None
            locked.save(
                update_fields=[
                    "post_approval_alerted_at",
                    "post_approval_next_check_at",
                    "updated_at",
                ]
            )
            _create_incident(
                order,
                locked,
                "post_approval_reconciliation_exhausted",
                code,
                {
                    "source": "post_approval",
                    "failure_code": code,
                },
                now=now,
            )
            alerted += 1
    return alerted


def _reconcile_post_approval_payments(*, now, gateway=None):
    try:
        interval = max(
            60,
            int(
                getattr(
                    settings,
                    "PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS",
                    21600,
                )
            ),
        )
    except (TypeError, ValueError):
        interval = 21600
    try:
        window_days = max(
            1,
            int(
                getattr(
                    settings,
                    "PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS",
                    30,
                )
            ),
        )
    except (TypeError, ValueError):
        window_days = 30
    try:
        batch_size = max(
            1,
            min(
                100,
                int(
                    getattr(
                        settings,
                        "PAYMENTS_POST_APPROVAL_RECONCILE_BATCH_SIZE",
                        20,
                    )
                ),
            ),
        )
    except (TypeError, ValueError):
        batch_size = 20
    try:
        configured_max_checks = max(
            1,
            int(
                getattr(
                    settings,
                    "PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS",
                    121,
                )
            ),
        )
    except (TypeError, ValueError):
        configured_max_checks = 121
    required_checks = _post_approval_required_checks(interval, window_days)
    capacity = _post_approval_counter_capacity()
    if (
        configured_max_checks > capacity
        or required_checks > capacity
    ):
        max_checks = 1
        required_checks = max(required_checks, 2)
    else:
        max_checks = configured_max_checks
    grace_seconds = _post_approval_grace_seconds()
    interval_cutoff = now - timedelta(seconds=interval)
    window_cutoff = now - timedelta(days=window_days)
    grace_cutoff = window_cutoff - timedelta(seconds=grace_seconds)
    _alert_post_approval_window_gaps(
        now=now,
        window_cutoff=window_cutoff,
        window_days=window_days,
        grace_seconds=grace_seconds,
        batch_size=batch_size,
        max_checks=max_checks,
        required_checks=required_checks,
    )
    attempts = list(
        PaymentAttempt.objects.select_related("order")
        .filter(
            status=PaymentAttempt.Status.APPROVED,
            order__status=Order.Status.PAID,
            post_approval_alerted_at__isnull=True,
        )
        .filter(
            Q(approved_at__gte=window_cutoff)
            | Q(
                approved_at__lt=window_cutoff,
                approved_at__gte=grace_cutoff,
                post_approval_next_check_at__lte=now,
            )
        )
        .filter(
            Q(post_approval_next_check_at__lte=now)
            | Q(
                post_approval_next_check_at__isnull=True,
                post_approval_checked_at__isnull=True,
            )
            | Q(
                post_approval_next_check_at__isnull=True,
                post_approval_checked_at__lte=interval_cutoff,
            )
        )
        .order_by("post_approval_checked_at", "created_at", "pk")[:batch_size]
    )
    checked = 0
    for attempt in attempts:
        if (
            max_checks < required_checks
            and attempt.post_approval_checks >= max_checks
        ):
            with transaction.atomic():
                order, locked = _lock_order_and_attempt_for_update(
                    attempt.pk
                )
                if (
                    locked is not None
                    and locked.status == PaymentAttempt.Status.APPROVED
                    and order.status == Order.Status.PAID
                    and locked.post_approval_alerted_at is None
                    and locked.approved_at is not None
                    and locked.approved_at >= window_cutoff
                ):
                    _alert_post_approval_configuration(
                        order,
                        locked,
                        code="post_approval_config_inconsistent",
                        now=now,
                    )
            continue
        checked += 1
        try:
            reconcile_attempt(
                attempt.pk,
                now=now,
                gateway=gateway,
                cancel_if_pending=False,
                include_terminal=True,
                raise_errors=True,
                source="post_approval",
            )
        except PaymentProviderError as exc:
            _record_post_approval_failure(
                attempt.pk,
                _post_approval_failure_code(exc),
                now=now,
                max_checks=max_checks,
                window_days=window_days,
            )
        else:
            _record_post_approval_success(
                attempt.pk,
                now=now,
                interval=interval,
                window_days=window_days,
                max_checks=max_checks,
                required_checks=required_checks,
            )
    return checked


def reconcile_pending_payments(*, limit=None, now=None, gateway=None):
    now = now or _now()
    if limit is None:
        try:
            limit = max(
                1,
                min(
                    1000,
                    int(getattr(settings, "PAYMENTS_RECONCILE_BATCH_SIZE", 100)),
                ),
            )
        except (TypeError, ValueError):
            limit = 100
    interval = max(
        0, int(getattr(settings, "PAYMENTS_RECONCILE_INTERVAL_SECONDS", 60))
    )
    max_attempts = max(
        1, int(getattr(settings, "PAYMENTS_RECONCILE_MAX_ATTEMPTS", 10))
    )
    cutoff = now - timedelta(seconds=interval)
    attempts = list(
        PaymentAttempt.objects.filter(
            status__in=RECONCILABLE_STATUSES,
            reconcile_attempts__lt=max_attempts,
        )
        .filter(
            Q(last_reconciled_at__isnull=True)
            | Q(last_reconciled_at__lte=cutoff)
        )
        .order_by("created_at", "pk")[:limit]
    )
    results = {"processed": 0, "review": 0}
    for attempt in attempts:
        results["processed"] += 1
        cancel_pending = bool(
            (
                attempt.hold_expires_at is not None
                and attempt.hold_expires_at <= now
            )
            or (
                attempt.status == PaymentAttempt.Status.ACTION_REQUIRED
                and attempt.hold_expires_at is not None
                and attempt.hold_expires_at <= now
            )
            or attempt.order.status != Order.Status.AWAITING_PAYMENT
        )
        updated = reconcile_attempt(
            attempt.pk,
            now=now,
            gateway=gateway,
            cancel_if_pending=cancel_pending,
        )
        if updated.status in BLOCKING_STATUSES:
            results["review"] += 1
    results["post_approval_checked"] = _reconcile_post_approval_payments(
        now=now, gateway=gateway
    )
    return results


def cleanup_webhook_events(*, now=None):
    now = now or _now()
    try:
        days = max(
            1, int(getattr(settings, "PAYMENTS_WEBHOOK_RETENTION_DAYS", 30))
        )
    except (TypeError, ValueError):
        days = 30
    cutoff = now - timedelta(days=days)
    deleted, _detail = PaymentWebhookEvent.objects.filter(
        received_at__lt=cutoff
    ).delete()
    return {"deleted": deleted}


def parse_and_store_webhook(headers, query, body, *, now=None):
    from mercadopago.webhook import (
        InvalidWebhookSignatureError,
        WebhookSignatureValidator,
    )

    now = now or _now()
    runtime = get_mercado_pago_runtime()
    if not runtime.ready or not runtime.webhook_secret:
        raise PaymentUnavailable(
            "payment_webhook_unavailable",
            "Webhook indisponível.",
        )
    x_signature = headers.get("x-signature") or headers.get("X-Signature") or ""
    x_request_id = (
        headers.get("x-request-id") or headers.get("X-Request-Id") or ""
    )
    data_id = (query.get("data.id") or query.get("data_id") or "").strip()
    if not data_id or not ORDER_ID_PATTERN.fullmatch(data_id):
        raise PaymentValidationError(
            {"data_id": ["data.id inválido."]}
        )
    query_type = query.get("type") or ""
    if query_type and query_type != "order":
        raise PaymentValidationError({"type": ["Tipo de evento inválido."]})
    try:
        WebhookSignatureValidator.validate(
            x_signature,
            x_request_id,
            data_id.lower(),
            runtime.webhook_secret,
            tolerance_seconds=None,
        )
    except InvalidWebhookSignatureError:
        raise PermissionError("invalid_signature") from None
    except ValueError:
        raise PermissionError("invalid_signature") from None
    # Timestamp tolerance is checked independently; ts is documented in ms
    # (accept seconds for compatibility with older deliveries).
    ts, _hash = _parse_signature_parts(x_signature)
    try:
        tolerance = max(
            0,
            int(
                getattr(
                    settings,
                    "PAYMENTS_WEBHOOK_SIGNATURE_TOLERANCE_SECONDS",
                    300,
                )
            ),
        )
        if tolerance:
            raw_ts = int(ts)
            ts_ms = raw_ts if raw_ts > 10**11 else raw_ts * 1000
            now_ms = int(now.timestamp() * 1000)
            if abs(now_ms - ts_ms) > tolerance * 1000:
                raise PermissionError("invalid_signature")
    except (TypeError, ValueError, AttributeError):
        raise PermissionError("invalid_signature") from None

    if not isinstance(body, dict):
        raise PaymentValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(body) - WEBHOOK_ALLOWED_SANITIZED_KEYS:
        raise PaymentValidationError(
            {"non_field_errors": ["Evento com campos desconhecidos."]}
        )
    if body.get("type") not in (None, "order"):
        raise PaymentValidationError({"type": ["Tipo de evento inválido."]})
    if "live_mode" in body and body["live_mode"] is not None:
        if bool(body["live_mode"]) != (runtime.environment == "production"):
            raise PaymentValidationError(
                {"live_mode": ["Ambiente do evento divergente."]}
            )
    if "user_id" in body and body["user_id"] is not None:
        if str(body["user_id"]) != runtime.seller_user_id:
            raise PaymentValidationError(
                {"user_id": ["Conta do evento divergente."]}
            )
    data = body.get("data")
    if not isinstance(data, dict):
        raise PaymentValidationError({"data": ["Recurso ausente."]})
    body_data_id = data.get("id")
    if body_data_id is not None:
        if not isinstance(body_data_id, str) or body_data_id != data_id:
            raise PaymentValidationError({"data.id": ["Recurso divergente."]})
    provider_order_id = data_id
    action = _safe_code(body.get("action"), "")[:64]
    status = _safe_code(data.get("status"), "")[:32]
    status_detail = _safe_code(data.get("status_detail"), "")[:64]
    external_reference = data.get("external_reference")
    if not isinstance(external_reference, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,64}", external_reference
    ):
        external_reference = ""
    payment_sanitized = []
    transactions = data.get("transactions")
    payments = (
        transactions.get("payments")
        if isinstance(transactions, dict)
        else None
    )
    if isinstance(payments, list):
        for payment in payments[:2]:
            if not isinstance(payment, dict):
                continue
            pm = payment.get("payment_method")
            payment_sanitized.append(
                {
                    "id": (
                        payment.get("id")
                        if isinstance(payment.get("id"), str)
                        and ORDER_ID_PATTERN.fullmatch(payment.get("id"))
                        else ""
                    ),
                    "status": _safe_code(payment.get("status"), "")[:32],
                    "status_detail": _safe_code(
                        payment.get("status_detail"), ""
                    )[:64],
                    "amount": (
                        payment.get("amount")
                        if isinstance(payment.get("amount"), str)
                        else ""
                    )[:32],
                    "payment_method_type": (
                        _safe_code(pm.get("type"), "")[:32]
                        if isinstance(pm, dict)
                        else ""
                    ),
                    "installments": (
                        pm.get("installments")
                        if isinstance(pm, dict)
                        and isinstance(pm.get("installments"), int)
                        and not isinstance(pm.get("installments"), bool)
                        else None
                    ),
                }
            )
    sanitized = {
        "action": action,
        "api_version": _safe_code(body.get("api_version"), "")[:16],
        "type": "order" if body.get("type") in (None, "order") else "",
        "live_mode": (
            bool(body["live_mode"])
            if isinstance(body.get("live_mode"), bool)
            else None
        ),
        "user_id": (
            str(body["user_id"])[:64]
            if body.get("user_id") is not None
            else ""
        ),
        "data": {
            "id": provider_order_id,
            "external_reference": external_reference,
            "status": status,
            "status_detail": status_detail,
            "total_amount": (
                data.get("total_amount")
                if isinstance(data.get("total_amount"), str)
                else ""
            )[:32],
            "currency_id": (
                data.get("currency_id") or data.get("currency") or ""
                if isinstance(
                    data.get("currency_id") or data.get("currency") or "", str
                )
                else ""
            )[:8],
            "transactions": {"payments": payment_sanitized},
        },
    }
    dedupe_key = _sha256(
        json.dumps(
            {
                "order": provider_order_id,
                "action": action,
                "status": status,
                "detail": status_detail,
                "payments": payment_sanitized,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    attempt = PaymentAttempt.objects.filter(
        provider_order_id=provider_order_id
    ).first()
    if attempt is None and external_reference:
        attempt = PaymentAttempt.objects.filter(
            reference=external_reference
        ).first()
    request_id_hash = _sha256(x_request_id) if x_request_id else ""
    try:
        with transaction.atomic():
            event, created = PaymentWebhookEvent.objects.get_or_create(
                dedupe_key=dedupe_key,
                defaults={
                    "provider_order_id": provider_order_id,
                    "external_reference": external_reference,
                    "action": action,
                    "provider_status": status,
                    "provider_status_detail": status_detail,
                    "attempt": attempt,
                    "status": PaymentWebhookEvent.Status.RECEIVED,
                    "payload_sanitized": sanitized,
                    "request_id_hash": request_id_hash,
                },
            )
            if not created:
                return event, False
            return event, True
    except IntegrityError:
        return PaymentWebhookEvent.objects.get(dedupe_key=dedupe_key), False


def _parse_signature_parts(header):
    ts = None
    hash_value = None
    for part in str(header or "").split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "ts":
            ts = value
        elif key == "v1":
            hash_value = value
    return ts, hash_value
