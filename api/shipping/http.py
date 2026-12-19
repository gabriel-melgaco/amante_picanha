import json

from django.conf import settings
from django.core.exceptions import RequestDataTooBig

from accounts.views import private_json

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


def parse_json_object(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return None, error_response(
            415,
            "unsupported_media_type",
            "Envie o corpo como application/json.",
        )
    limit = getattr(settings, "SHIPPING_API_MAX_BODY_BYTES", 16384)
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
        "version": origin.version,
        "created_at": origin.created_at.isoformat(),
        "updated_at": origin.updated_at.isoformat(),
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
