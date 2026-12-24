import json

from django.conf import settings
from django.core.exceptions import RequestDataTooBig

from accounts.views import private_json

from .models import PaymentAttempt, PaymentIncident
from .services import (
    PaymentValidationError,
    _money,
    _parse_remote_money,
    _payment_from_remote,
    _rate_text,
    _safe_code,
    _safe_https_url,
    _transaction_security_url,
    get_payment_settings,
    _installment_rates,
)

UNKNOWN_MESSAGE = "Campo desconhecido."
PAYMENT_KNOWN_FIELDS = frozenset(
    {
        "non_field_errors",
        "operation_id",
        "method",
        "settings_version",
        "installments",
        "card_token",
        "payment_method_id",
        "expected_version",
        "card_enabled",
        "pix_enabled",
        "max_installments",
        "seller_absorbs_installments",
        "rates",
        "installments",
        "rate_percent",
        "status",
        "page",
        "page_size",
    }
)


def _safe_fields(fields):
    safe = {}
    for field, messages in fields.items():
        key = field if field in PAYMENT_KNOWN_FIELDS else "non_field_errors"
        bucket = safe.setdefault(key, [])
        for message in messages:
            if message not in bucket:
                bucket.append(message)
    return safe


def error_response(status, code, detail, fields=None, **extra):
    data = {"code": code, "detail": detail}
    if fields is not None:
        data["fields"] = _safe_fields(fields)
    data.update(extra)
    return private_json(data, status=status)


def field_error_response(fields):
    return error_response(
        400, "validation_error", "Dados inválidos.", fields=fields
    )


def _payload_too_large():
    return error_response(
        413, "payload_too_large", "Corpo da requisição muito grande."
    )


def parse_json_object(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return None, error_response(
            415,
            "unsupported_media_type",
            "Envie o corpo como application/json.",
        )
    limit = getattr(settings, "PAYMENTS_API_MAX_BODY_BYTES", 16384)
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length < 0:
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length > limit:
            return None, _payload_too_large()
    try:
        body = request.body
    except RequestDataTooBig:
        return None, _payload_too_large()
    if len(body) > limit:
        return None, _payload_too_large()
    if not body:
        return None, error_response(
            400, "invalid_json", "Corpo JSON inválido."
        )
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None, error_response(
            400, "invalid_json", "Corpo JSON inválido."
        )
    if not isinstance(data, dict):
        return None, error_response(
            400, "invalid_payload", "O corpo deve ser um objeto JSON."
        )
    return data, None


def parse_webhook_json(request):
    limit = getattr(settings, "PAYMENTS_WEBHOOK_MAX_BODY_BYTES", 65536)
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length < 0:
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length > limit:
            return None, _payload_too_large()
    try:
        body = request.body
    except RequestDataTooBig:
        return None, _payload_too_large()
    if len(body) > limit:
        return None, _payload_too_large()
    if not body:
        return None, error_response(
            400, "invalid_json", "Corpo JSON inválido."
        )
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None, error_response(
            400, "invalid_json", "Corpo JSON inválido."
        )
    if not isinstance(data, dict):
        return None, error_response(
            400, "invalid_payload", "O corpo deve ser um objeto JSON."
        )
    return data, None


def parse_pagination(request, *, default_size=20):
    raw_page = request.GET.get("page", "1")
    raw_size = request.GET.get("page_size", str(default_size))
    try:
        page = int(raw_page)
        page_size = int(raw_size)
    except (TypeError, ValueError):
        return None, None, {
            "page": ["Use números inteiros para página e tamanho."]
        }
    if page < 1:
        return None, None, {"page": ["A página deve ser no mínimo 1."]}
    if not 1 <= page_size <= 100:
        return None, None, {"page_size": ["Use um tamanho entre 1 e 100."]}
    return page, page_size, None


def _iso(value):
    return value.isoformat() if value is not None else None


def serialize_attempt_summary(attempt):
    return {
        "attempt_id": str(attempt.pk),
        "order_id": str(attempt.order_id),
        "method": attempt.method,
        "status": attempt.status,
        "status_label": PaymentAttempt.Status(attempt.status).label,
        "installments": attempt.installments,
        "base_amount": _money(attempt.base_amount),
        "rate_percent": _rate_text(attempt.rate_percent),
        "surcharge_amount": _money(attempt.surcharge_amount),
        "total_amount": _money(attempt.total_amount),
        "installment_amount": _money(attempt.installment_amount),
        "environment": attempt.environment,
        "settings_version": attempt.settings_version,
        "provider_order_id": attempt.provider_order_id or "",
        "provider_transaction_id": attempt.provider_transaction_id or "",
        "failure_code": attempt.failure_code or "",
        "created_at": _iso(attempt.created_at),
        "updated_at": _iso(attempt.updated_at),
        "approved_at": _iso(attempt.approved_at),
        "hold_expires_at": _iso(attempt.hold_expires_at),
        "remote_expires_at": _iso(attempt.remote_expires_at),
        "action_required_at": _iso(attempt.action_required_at),
    }


def _pix_data_from_remote(data):
    if not isinstance(data, dict):
        return None
    payment, error = _payment_from_remote(data)
    if error or payment is None:
        return None
    payment_method = payment.get("payment_method")
    if not isinstance(payment_method, dict):
        return None
    qr_code = payment_method.get("qr_code")
    qr_code_base64 = payment_method.get("qr_code_base64")
    if not isinstance(qr_code, str) or not qr_code or len(qr_code) > 8192:
        return None
    if (
        not isinstance(qr_code_base64, str)
        or not qr_code_base64
        or len(qr_code_base64) > 1_000_000
    ):
        return None
    ticket_url = payment_method.get("ticket_url")
    safe_ticket = _safe_https_url(ticket_url) if ticket_url else None
    return {
        "qr_code": qr_code,
        "qr_code_base64": qr_code_base64,
        "ticket_url": safe_ticket,
    }


def _challenge_data_from_remote(data):
    if not isinstance(data, dict):
        return None
    payment, error = _payment_from_remote(data)
    if error or payment is None:
        return None
    url = _transaction_security_url(payment)
    if not url:
        return None
    return {"challenge_url": url}


def serialize_attempt_detail(attempt, *, remote_data=None, sync_error=""):
    payload = serialize_attempt_summary(attempt)
    payload["sync_error"] = _safe_code(sync_error, "") if sync_error else ""
    pix = None
    three_ds = None
    if (
        attempt.method == PaymentAttempt.Method.PIX
        and attempt.status == PaymentAttempt.Status.PENDING
    ):
        pix = _pix_data_from_remote(remote_data)
        if pix is None and remote_data is None and not payload["sync_error"]:
            payload["sync_error"] = "pix_qr_unavailable"
    if (
        attempt.method == PaymentAttempt.Method.CARD
        and attempt.status == PaymentAttempt.Status.ACTION_REQUIRED
    ):
        three_ds = _challenge_data_from_remote(remote_data)
        if three_ds is None and remote_data is None and not payload["sync_error"]:
            payload["sync_error"] = "challenge_unavailable"
    payload["pix"] = pix
    payload["three_ds"] = three_ds
    return payload


def serialize_operation_recovery(order_id, operation_id, outcome):
    return {
        "order_id": str(order_id),
        "operation_id": str(operation_id),
        "state": outcome.state,
        "attempt": (
            serialize_attempt_summary(outcome.attempt)
            if outcome.attempt is not None
            else None
        ),
        "retry_after_seconds": int(outcome.retry_after_seconds),
    }


def serialize_settings(settings_obj):
    rates = _installment_rates(settings_obj)
    return {
        "id": settings_obj.pk,
        "card_enabled": bool(settings_obj.card_enabled),
        "pix_enabled": bool(settings_obj.pix_enabled),
        "max_installments": settings_obj.max_installments,
        "seller_absorbs_installments": bool(
            settings_obj.seller_absorbs_installments
        ),
        "rates": [
            {
                "installments": number,
                "rate_percent": _rate_text(rates[number]),
            }
            for number in sorted(rates)
        ],
        "version": settings_obj.version,
        "created_at": _iso(settings_obj.created_at),
        "updated_at": _iso(settings_obj.updated_at),
    }


def serialize_admin_attempt(attempt):
    return {
        "attempt_id": str(attempt.pk),
        "order_id": str(attempt.order_id),
        "method": attempt.method,
        "status": attempt.status,
        "status_label": PaymentAttempt.Status(attempt.status).label,
        "installments": attempt.installments,
        "base_amount": _money(attempt.base_amount),
        "rate_percent": _rate_text(attempt.rate_percent),
        "surcharge_amount": _money(attempt.surcharge_amount),
        "total_amount": _money(attempt.total_amount),
        "installment_amount": _money(attempt.installment_amount),
        "environment": attempt.environment,
        "failure_code": attempt.failure_code or "",
        "provider_order_id": attempt.provider_order_id or "",
        "reconcile_attempts": attempt.reconcile_attempts,
        "created_at": _iso(attempt.created_at),
        "updated_at": _iso(attempt.updated_at),
        "approved_at": _iso(attempt.approved_at),
        "hold_expires_at": _iso(attempt.hold_expires_at),
    }


def serialize_admin_incident(incident):
    evidence = {}
    if isinstance(incident.evidence, dict):
        allowed = {
            "source",
            "provider_order_id",
            "provider_status",
            "provider_status_detail",
            "payment_status",
            "payment_status_detail",
            "payment_method_type",
            "installments",
            "installments_cost",
            "failure_code",
        }
        for key, value in incident.evidence.items():
            if key not in allowed:
                continue
            if isinstance(value, (bool, int)):
                evidence[key] = value
            elif isinstance(value, str):
                evidence[key] = value[:128]
    return {
        "incident_id": str(incident.pk),
        "order_id": str(incident.order_id),
        "attempt_id": (
            str(incident.attempt_id) if incident.attempt_id is not None else None
        ),
        "kind": incident.kind,
        "detail_code": incident.detail_code,
        "status": incident.status,
        "status_label": PaymentIncident.Status(incident.status).label,
        "evidence": evidence,
        "created_at": _iso(incident.created_at),
        "resolved_at": _iso(incident.resolved_at),
    }
