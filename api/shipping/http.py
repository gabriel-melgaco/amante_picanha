import json

from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import RequestDataTooBig

from accounts.views import private_json

from .melhor_envio import sanitize_provider_text
from .melhor_envio_config import CONNECTION_ERROR_CODES, scopes_satisfy

UNKNOWN_MESSAGE = "Campo desconhecido."


def _safe_fields(fields):
    safe = {}
    for field, messages in fields.items():
        bucket = safe.setdefault(field, [])
        for message in messages:
            if message not in bucket:
                bucket.append(message)
    return safe


def error_response(status, code, detail, fields=None):
    data = {"code": code, "detail": detail}
    if fields is not None:
        data["fields"] = _safe_fields(fields)
    return private_json(data, status=status)


def field_error_response(fields):
    return error_response(
        400, "validation_error", "Dados inválidos.", fields=fields
    )


def parse_json_object(
    request,
    *,
    max_body_setting="SHIPPING_API_MAX_BODY_BYTES",
    default_limit=16384,
):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return None, error_response(
            415,
            "unsupported_media_type",
            "Envie o corpo como application/json.",
        )
    limit = getattr(settings, max_body_setting, default_limit)
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
        if length < 0:
            return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
        if length > limit:
            return None, error_response(
                413, "payload_too_large", "Corpo da requisição muito grande."
            )
    try:
        body = request.body
    except RequestDataTooBig:
        return None, error_response(
            413, "payload_too_large", "Corpo da requisição muito grande."
        )
    if len(body) > limit:
        return None, error_response(
            413, "payload_too_large", "Corpo da requisição muito grande."
        )
    if not body:
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
    if not isinstance(data, dict):
        return None, error_response(
            400, "invalid_payload", "O corpo deve ser um objeto JSON."
        )
    return data, None


def _decimal(value, places):
    return format(value, f".{places}f") if value is not None else None


def serialize_settings(settings_obj):
    return {
        "id": settings_obj.pk,
        "reservation_minutes": settings_obj.reservation_minutes,
        "quote_ttl_minutes": settings_obj.quote_ttl_minutes,
        "packing_algorithm_version": settings_obj.packing_algorithm_version,
        "version": settings_obj.version,
        "created_at": settings_obj.created_at.isoformat(),
        "updated_at": settings_obj.updated_at.isoformat(),
    }


def serialize_origin(origin):
    return {
        "id": origin.pk,
        "sender_name": origin.sender_name,
        "postal_code": origin.postal_code,
        "street": origin.street,
        "number": origin.number,
        "complement": origin.complement,
        "district": origin.district,
        "city": origin.city,
        "state": origin.state,
        "phone": origin.phone,
        "email": origin.email,
        "document": origin.document,
        "state_register": origin.state_register,
        "economic_activity_code": origin.economic_activity_code,
        "version": origin.version,
        "created_at": origin.created_at.isoformat(),
        "updated_at": origin.updated_at.isoformat(),
    }


def _iso(value):
    return value.isoformat() if value is not None else None


def _safe_url(value):
    if not isinstance(value, str) or len(value) > 500:
        return None
    if any(char.isspace() or ord(char) < 32 for char in value):
        return None
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return value


def _serialize_melhor_envio_company(company):
    return {
        "id": company.pk,
        "external_id": company.external_id,
        "name": sanitize_provider_text(company.name, 255) or "",
        "picture": _safe_url(company.picture_url),
        "is_available": bool(company.is_available),
    }


def serialize_melhor_envio_service(service):
    return {
        "id": service.pk,
        "external_id": service.external_id,
        "name": sanitize_provider_text(service.name, 255) or "",
        "type": sanitize_provider_text(service.type, 64) or "",
        "range": sanitize_provider_text(service.range, 64) or "",
        "is_available": bool(service.is_available),
        "is_enabled": bool(service.is_enabled),
        "version": service.version,
        "company": _serialize_melhor_envio_company(service.company),
        "first_seen_at": _iso(service.first_seen_at),
        "last_seen_at": _iso(service.last_seen_at),
        "updated_at": _iso(service.updated_at),
    }


def serialize_melhor_envio_connection(connection, runtime):
    status = "disconnected"
    account = None
    granted_scopes = []
    access_expires = None
    refresh_expires = None
    connected_at = None
    disconnected_at = None
    last_refresh_at = None
    last_sync_at = None
    last_error_code = None
    last_error_at = None
    version = 0
    if connection is not None:
        status = connection.status
        if status not in (
            "disconnected",
            "connected",
            "reauthorization_required",
            "error",
        ):
            status = "error"
        if (
            connection.environment != runtime["environment"]
            and status in ("connected", "error")
        ):
            status = "reauthorization_required"
        account_id = sanitize_provider_text(
            connection.external_account_id or "", 128
        )
        account_name = sanitize_provider_text(
            connection.account_name or "", 255
        )
        account_email = sanitize_provider_text(
            connection.account_email or "", 254
        )
        if account_id or account_name or account_email:
            account = {
                "id": account_id or None,
                "name": account_name or None,
                "email": account_email or None,
            }
        scopes = connection.granted_scopes
        if isinstance(scopes, list):
            granted_scopes = [
                scope
                for scope in scopes
                if isinstance(scope, str)
                and 1 <= len(scope) <= 64
                and all(
                    char.isalnum() or char in "._-" for char in scope
                )
            ][:64]
        access_expires = _iso(connection.access_token_expires_at)
        refresh_expires = _iso(connection.refresh_token_expires_at)
        connected_at = _iso(connection.connected_at)
        disconnected_at = _iso(connection.disconnected_at)
        last_refresh_at = _iso(connection.last_refresh_at)
        last_sync_at = _iso(connection.last_sync_at)
        if connection.last_error_code in CONNECTION_ERROR_CODES:
            last_error_code = connection.last_error_code
        if status == "connected" and not scopes_satisfy(scopes):
            status = "reauthorization_required"
            last_error_code = "melhor_envio_reauthorization_required"
        last_error_at = _iso(connection.last_error_at)
        version = connection.version
    return {
        "enabled": bool(runtime["enabled"]),
        "configured": bool(runtime["configured"]),
        "environment": runtime["environment"],
        "status": status,
        "account": account,
        "granted_scopes": granted_scopes,
        "access_token_expires_at": access_expires,
        "refresh_token_expires_at": refresh_expires,
        "connected_at": connected_at,
        "disconnected_at": disconnected_at,
        "last_refresh_at": last_refresh_at,
        "last_sync_at": last_sync_at,
        "last_error_code": last_error_code,
        "last_error_at": last_error_at,
        "version": version,
    }


def serialize_box(box):
    return {
        "id": box.pk,
        "name": box.name,
        "inner_length_cm": _decimal(box.inner_length_cm, 2),
        "inner_width_cm": _decimal(box.inner_width_cm, 2),
        "inner_height_cm": _decimal(box.inner_height_cm, 2),
        "tare_weight_kg": _decimal(box.tare_weight_kg, 3),
        "max_gross_weight_kg": _decimal(box.max_gross_weight_kg, 3),
        "is_active": box.is_active,
        "sort_order": box.sort_order,
        "version": box.version,
        "created_at": box.created_at.isoformat(),
        "updated_at": box.updated_at.isoformat(),
    }


def serialize_melhor_envio_shipment(shipment):
    from .fulfillment_services import SHIPMENT_STATUS_LABELS

    status = shipment.status
    return {
        "id": str(shipment.pk),
        "attempt": shipment.attempt,
        "volume_index": shipment.volume_index,
        "status": status,
        "status_label": SHIPMENT_STATUS_LABELS.get(status, ""),
        "remote_order_id": shipment.remote_order_id or "",
        "protocol": shipment.protocol,
        "cart_price": _decimal(shipment.cart_price, 2),
        "purchase_price": _decimal(shipment.purchase_price, 2),
        "tracking_code": shipment.tracking_code,
        "tracking_url": _safe_url(shipment.tracking_url),
        "last_error_code": shipment.last_error_code,
        "status_changed_at": _iso(shipment.status_changed_at),
        "created_at": _iso(shipment.created_at),
        "updated_at": _iso(shipment.updated_at),
    }


def serialize_melhor_envio_order(order, *, now=None):
    from .fulfillment_services import shipment_capabilities

    capabilities = shipment_capabilities(order)
    return {
        "version": capabilities["version"],
        "attempt": capabilities["attempt"],
        "invoice_key": capabilities["invoice_key"],
        "price_mismatch": capabilities["price_mismatch"],
        "blocked_code": capabilities["blocked_code"],
        "can_add_to_cart": capabilities["can_add_to_cart"],
        "can_purchase": capabilities["can_purchase"],
        "can_generate": capabilities["can_generate"],
        "can_print": capabilities["can_print"],
        "can_sync": capabilities["can_sync"],
        "can_discard_uncertain": capabilities["can_discard_uncertain"],
        "shipments": [
            serialize_melhor_envio_shipment(shipment)
            for shipment in order.melhor_envio_shipments.filter(
                attempt=capabilities["attempt"]
            )
        ],
    }
