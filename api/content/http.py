import json

from django.core.exceptions import RequestDataTooBig

from accounts.views import private_json

from .services import EDITABLE_FIELDS

MAX_BODY_BYTES = 16384
KNOWN_FIELDS = frozenset(EDITABLE_FIELDS) | {
    "expected_version",
    "non_field_errors",
}


def _safe_fields(fields):
    safe = {}
    for field, messages in fields.items():
        key = field if field in KNOWN_FIELDS else "non_field_errors"
        bucket = safe.setdefault(key, [])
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
        if length > MAX_BODY_BYTES:
            return None, _payload_too_large()
    try:
        body = request.body
    except RequestDataTooBig:
        return None, _payload_too_large()
    if len(body) > MAX_BODY_BYTES:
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


def serialize_home_content(content):
    return {field: getattr(content, field) for field in EDITABLE_FIELDS}


def serialize_management_home_content(content):
    data = serialize_home_content(content)
    data["version"] = content.version
    data["updated_at"] = (
        content.updated_at.isoformat()
        if content.updated_at is not None
        else None
    )
    return data
