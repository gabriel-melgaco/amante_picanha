import json

from django.conf import settings
from django.core.exceptions import RequestDataTooBig

from accounts.views import private_json

from .selectors import path_label

CREATE_FIELDS = frozenset(
    {"name", "description", "slug", "parent", "sort_order", "is_active"}
)
PATCH_FIELDS = CREATE_FIELDS
KNOWN_ERROR_FIELDS = frozenset(
    {
        "name",
        "description",
        "slug",
        "parent",
        "sort_order",
        "is_active",
        "non_field_errors",
    }
)

UNKNOWN_MESSAGE = "Campo desconhecido."


def _safe_fields(fields):
    safe = {}
    for field, messages in fields.items():
        key = field if field in KNOWN_ERROR_FIELDS else "non_field_errors"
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

    limit = getattr(settings, "CATEGORIES_API_MAX_BODY_BYTES", 16384)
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


def _check_text(data, field, required=False):
    if field not in data:
        if required:
            return {field: ["Este campo é obrigatório."]}
        return {}
    value = data[field]
    if not isinstance(value, str):
        return {field: ["Deve ser um texto."]}
    if "\x00" in value:
        return {field: ["Texto inválido."]}
    if required and not value.strip():
        return {field: ["Este campo é obrigatório."]}
    return {}


def _check_parent(value):
    if value is None:
        return {}
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= 2**63 - 1
    ):
        return {"parent": ["ID de categoria pai inválido."]}
    return {}


def validate_payload(data, *, create):
    allowed = CREATE_FIELDS if create else PATCH_FIELDS
    if any(field not in allowed for field in data):
        return {"non_field_errors": [UNKNOWN_MESSAGE]}
    if not create and not data:
        return {"non_field_errors": ["Nenhum campo para atualizar."]}

    errors = {}
    errors.update(_check_text(data, "name", required=create))
    errors.update(_check_text(data, "description"))
    if "slug" in data:
        errors.update(_check_text(data, "slug", required=False))
    if "parent" in data:
        errors.update(_check_parent(data["parent"]))
    if "sort_order" in data:
        value = data["sort_order"]
        if not isinstance(value, int) or isinstance(value, bool):
            errors["sort_order"] = ["Deve ser um inteiro não negativo."]
        elif not 0 <= value <= 2**31 - 1:
            errors["sort_order"] = ["Deve ser um inteiro não negativo."]
    if "is_active" in data and not isinstance(data["is_active"], bool):
        errors["is_active"] = ["Deve ser verdadeiro ou falso."]
    return errors


def build_create_values(data):
    values = {}
    for field in CREATE_FIELDS:
        if field in data:
            values[field] = data[field]
    return values


def serialize_public(node):
    category = node.category
    return {
        "id": category.pk,
        "name": category.name,
        "slug": category.slug,
        "parent_id": category.parent_id,
        "path": path_label(node),
        "depth": node.depth,
    }


def serialize_management(node):
    category = node.category
    return {
        "id": category.pk,
        "name": category.name,
        "description": category.description,
        "slug": category.slug,
        "parent_id": category.parent_id,
        "sort_order": category.sort_order,
        "is_active": category.is_active,
        "effective_active": node.effective_active,
        "blocked_by": (
            {"id": node.blocked_by.pk, "name": node.blocked_by.name}
            if node.blocked_by is not None
            else None
        ),
        "path": path_label(node),
        "depth": node.depth,
        "created_at": category.created_at.isoformat(),
        "updated_at": category.updated_at.isoformat(),
    }
