import json

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, ValidationError

from accounts.views import private_json

from .services import (
    ADDRESS_FIELDS,
    EDITABLE_PROFILE_FIELDS,
    PROFILE_FIELDS,
    PROFILE_NAME_FIELDS,
)

PROFILE_FORBIDDEN_FIELDS = frozenset(
    {
        "person_type",
        "document",
        "user",
        "user_id",
        "profile",
        "profile_id",
        "client_profile",
        "client_profile_id",
    }
)
ADDRESS_REQUIRED_FIELDS = ("postal_code", "street", "district", "city", "state")
ADDRESS_FORBIDDEN_FIELDS = frozenset(
    {
        "profile",
        "profile_id",
        "owner",
        "owner_id",
        "user",
        "user_id",
        "client_profile",
        "client_profile_id",
    }
)
ADDRESS_TEXT_FIELDS = frozenset(ADDRESS_FIELDS) - {"no_number"}
KNOWN_ERROR_FIELDS = frozenset(
    set(PROFILE_FIELDS)
    | set(ADDRESS_FIELDS)
    | set(PROFILE_FORBIDDEN_FIELDS)
    | set(ADDRESS_FORBIDDEN_FIELDS)
    | {
        "address_id",
        "no_number",
        "page",
        "page_size",
        "id",
        "created_at",
        "updated_at",
        "non_field_errors",
    }
)

FIELD_MESSAGES = {
    "person_type": "Tipo de pessoa inválido.",
    "document": "Documento inválido.",
    "phone": "Telefone inválido.",
    "full_name": "Nome completo inválido.",
    "legal_name": "Razão social inválida.",
    "trade_name": "Nome fantasia inválido.",
    "responsible_name": "Nome do responsável inválido.",
    "label": "Rótulo inválido.",
    "postal_code": "CEP inválido.",
    "street": "Logradouro inválido.",
    "number": "Número inválido.",
    "no_number": "Indicador de sem número inválido.",
    "complement": "Complemento inválido.",
    "district": "Bairro inválido.",
    "city": "Cidade inválida.",
    "state": "Estado inválido.",
    "address_id": "ID de endereço inválido.",
}
REQUIRED_MESSAGE = "Este campo é obrigatório."
UNKNOWN_MESSAGE = "Campo desconhecido."
FORBIDDEN_MESSAGE = "Este campo não pode ser alterado."
TYPE_MESSAGE = "Deve ser um texto."
TEXT_MESSAGE = "Texto inválido."
BOOL_MESSAGE = "Deve ser verdadeiro ou falso."


def _safe_error_fields(fields):
    """Keep only server-known field names; never echo arbitrary JSON keys."""
    safe = {}
    for field, messages in fields.items():
        if field == "__all__":
            key = "non_field_errors"
            safe_messages = list(messages)
        elif field in KNOWN_ERROR_FIELDS:
            key = field
            safe_messages = list(messages)
        else:
            key = "non_field_errors"
            safe_messages = [UNKNOWN_MESSAGE]

        bucket = safe.setdefault(key, [])
        for message in safe_messages:
            if message not in bucket:
                bucket.append(message)
    return safe


def error_response(status, code, detail, fields=None):
    data = {"code": code, "detail": detail}
    if fields is not None:
        data["fields"] = _safe_error_fields(fields)
    return private_json(data, status=status)


def _field_message(field):
    return FIELD_MESSAGES.get(field, "Valor inválido.")


def validation_fields(exc):
    if not hasattr(exc, "message_dict"):
        return {"non_field_errors": ["Dados inválidos."]}

    fields = {}
    for field in exc.message_dict:
        key = "non_field_errors" if field == "__all__" else field
        if key in KNOWN_ERROR_FIELDS:
            fields[key] = [_field_message(key)]
        else:
            fields["non_field_errors"] = [UNKNOWN_MESSAGE]
    return _safe_error_fields(fields)


def validation_error_response(exc):
    return error_response(
        400,
        "validation_error",
        "Dados inválidos.",
        fields=validation_fields(exc),
    )


def field_error_response(fields):
    return error_response(
        400, "validation_error", "Dados inválidos.", fields=fields
    )


def unknown_fields_errors(data, allowed):
    if any(field not in allowed for field in data):
        return {"non_field_errors": [UNKNOWN_MESSAGE]}
    return {}


def forbidden_fields_errors(data, forbidden):
    return {
        field: [FORBIDDEN_MESSAGE] for field in data if field in forbidden
    }


def required_fields_errors(data, required):
    return {field: [REQUIRED_MESSAGE] for field in required if field not in data}


def _invalid_text(value):
    if "\x00" in value:
        return True
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def string_fields_errors(data, fields):
    errors = {}
    for field in fields:
        if field not in data:
            continue
        value = data[field]
        if not isinstance(value, str):
            errors[field] = [TYPE_MESSAGE]
        elif _invalid_text(value):
            errors[field] = [TEXT_MESSAGE]
    return errors


def boolean_fields_errors(data, fields):
    return {
        field: [BOOL_MESSAGE]
        for field in fields
        if field in data and not isinstance(data[field], bool)
    }


def _payload_too_large():
    return error_response(
        413,
        "payload_too_large",
        "Corpo da requisição muito grande.",
    )


def parse_json_object(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return None, error_response(
            415,
            "unsupported_media_type",
            "Envie o corpo como application/json.",
        )

    limit = getattr(settings, "CLIENTS_API_MAX_BODY_BYTES", 16384)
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
        # ValueError also covers JSONDecodeError and Python's limit on
        # converting an absurdly long integer literal.
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
    if not isinstance(data, dict):
        return None, error_response(
            400, "invalid_payload", "O corpo deve ser um objeto JSON."
        )
    return data, None


def mask_document(profile):
    suffix = profile.document[-2:]
    if profile.person_type == "PF":
        return f"***.***.***-{suffix}"
    return f"**.***.***/****-{suffix}"


def serialize_profile(profile):
    data = {
        "id": profile.pk,
        "person_type": profile.person_type,
        "document_masked": mask_document(profile),
        "identity_locked": True,
    }
    for field in PROFILE_NAME_FIELDS.get(profile.person_type, ()):
        data[field] = getattr(profile, field)
    data["phone"] = profile.phone
    data["created_at"] = profile.created_at.isoformat()
    data["updated_at"] = profile.updated_at.isoformat()
    return data


def serialize_address(address):
    data = {"id": address.pk}
    for field in ADDRESS_FIELDS:
        data[field] = getattr(address, field)
    data["created_at"] = address.created_at.isoformat()
    data["updated_at"] = address.updated_at.isoformat()
    return data


def _positive_int(value, field):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(field) from None
    if number < 1:
        raise ValueError(field)
    return number


def parse_pagination(request):
    errors = {}
    try:
        page = _positive_int(request.GET.get("page", "1"), "page")
    except ValueError:
        errors["page"] = ["Página inválida."]
    try:
        page_size = _positive_int(
            request.GET.get("page_size", "20"), "page_size"
        )
        if page_size > 100:
            errors["page_size"] = ["Tamanho de página inválido."]
    except ValueError:
        errors["page_size"] = ["Tamanho de página inválido."]

    if errors:
        return None, None, field_error_response(errors)
    return page, page_size, None


__all__ = [
    "ADDRESS_FORBIDDEN_FIELDS",
    "ADDRESS_REQUIRED_FIELDS",
    "ADDRESS_TEXT_FIELDS",
    "EDITABLE_PROFILE_FIELDS",
    "PROFILE_FORBIDDEN_FIELDS",
    "PROFILE_FIELDS",
    "boolean_fields_errors",
    "error_response",
    "field_error_response",
    "forbidden_fields_errors",
    "parse_json_object",
    "parse_pagination",
    "required_fields_errors",
    "serialize_address",
    "serialize_profile",
    "string_fields_errors",
    "unknown_fields_errors",
    "validation_error_response",
]
