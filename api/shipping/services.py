from decimal import Decimal
import re

from django.db import IntegrityError, connection, transaction

from .models import DispatchBox, ShippingOrigin, ShippingSettings

CONFIG_LOCK_KEY = 0x53484950  # "SHIP"
SETTINGS_FIELDS = frozenset(
    {
        "reservation_minutes",
        "quote_ttl_minutes",
        "packing_algorithm_version",
    }
)
ORIGIN_FIELDS = frozenset(
    {
        "sender_name",
        "postal_code",
        "street",
        "number",
        "complement",
        "district",
        "city",
        "state",
        "phone",
        "email",
        "document",
        "state_register",
        "economic_activity_code",
    }
)
BOX_FIELDS = frozenset(
    {
        "name",
        "inner_length_cm",
        "inner_width_cm",
        "inner_height_cm",
        "tare_weight_kg",
        "max_gross_weight_kg",
        "is_active",
        "sort_order",
    }
)
DECIMAL_PATTERN = re.compile(r"^(0|[1-9][0-9]*)(?:\.([0-9]+))?$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STATE_PATTERN = re.compile(r"^[A-Z]{2}$")
POSTAL_PATTERN = re.compile(r"^[0-9]{5}-?[0-9]{3}$")
DOCUMENT_PATTERN = re.compile(r"^(?:[0-9]{11}|[0-9]{14})$")
STATE_REGISTER_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,30}$")
ECONOMIC_ACTIVITY_CODE_PATTERN = re.compile(r"^[0-9]{1,16}$")
MAX_VERSION = 2**31 - 1


from .errors import (
    ShippingConflict,
    ShippingError,
    ShippingNotFound,
    ShippingValidationError,
)


def _lock_config():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CONFIG_LOCK_KEY])
        return
    # shortcut: advisory lock covers PostgreSQL production/CI; fallback keeps
    # local sqlite/dev writers serialized on the singleton rows.
    list(ShippingSettings.objects.select_for_update().values_list("pk", flat=True))
    list(ShippingOrigin.objects.select_for_update().values_list("pk", flat=True))


def _expected_version(value):
    if (
        value is None
        or isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > MAX_VERSION
    ):
        raise ShippingValidationError(
            {"expected_version": ["Informe uma versão válida."]}
        )
    return value


def _positive_minutes(value, field):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= 10080
    ):
        raise ShippingValidationError(
            {field: ["Informe um inteiro entre 1 e 10080."]}
        )
    return value


def _nonnegative_int(value, field):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= MAX_VERSION
    ):
        raise ShippingValidationError(
            {field: ["Deve ser um inteiro não negativo."]}
        )
    return value


def _boolean(value, field):
    if not isinstance(value, bool):
        raise ShippingValidationError(
            {field: ["Deve ser verdadeiro ou falso."]}
        )
    return value


def _text(value, field, *, maximum, required=True):
    if not isinstance(value, str):
        raise ShippingValidationError({field: ["Deve ser um texto."]})
    if "\x00" in value:
        raise ShippingValidationError({field: ["Texto inválido."]})
    value = value.strip()
    if required and not value:
        raise ShippingValidationError(
            {field: ["Este campo é obrigatório."]}
        )
    if len(value) > maximum:
        raise ShippingValidationError({field: ["Texto muito longo."]})
    return value


def _decimal(value, field, *, places, maximum, allow_zero=False):
    if not isinstance(value, str):
        raise ShippingValidationError(
            {field: ["Deve ser um texto decimal."]}
        )
    if "," in value:
        raise ShippingValidationError(
            {field: ["Use ponto como separador decimal."]}
        )
    if value.startswith("-"):
        message = (
            "Deve ser maior ou igual a zero."
            if allow_zero
            else "Deve ser maior que zero."
        )
        raise ShippingValidationError({field: [message]})
    match = DECIMAL_PATTERN.fullmatch(value)
    if match is None:
        raise ShippingValidationError(
            {field: ["Informe um decimal finito."]}
        )
    whole, fraction = match.groups()
    if fraction is None or len(fraction) != places:
        raise ShippingValidationError(
            {field: [f"Informe o decimal com {places} casas decimais."]}
        )
    parsed = Decimal(f"{whole}.{fraction}")
    if allow_zero:
        if parsed < 0:
            raise ShippingValidationError(
                {field: ["Deve ser maior ou igual a zero."]}
            )
    elif parsed <= 0:
        raise ShippingValidationError(
            {field: ["Deve ser maior que zero."]}
        )
    if parsed > maximum:
        raise ShippingValidationError(
            {field: ["Valor acima do limite permitido."]}
        )
    return parsed


def _validate_settings_changes(changes):
    if not isinstance(changes, dict):
        raise ShippingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(changes) - SETTINGS_FIELDS:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise ShippingValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )
    clean = {}
    if "reservation_minutes" in changes:
        clean["reservation_minutes"] = _positive_minutes(
            changes["reservation_minutes"], "reservation_minutes"
        )
    if "quote_ttl_minutes" in changes:
        clean["quote_ttl_minutes"] = _positive_minutes(
            changes["quote_ttl_minutes"], "quote_ttl_minutes"
        )
    if "packing_algorithm_version" in changes:
        version = _text(
            changes["packing_algorithm_version"],
            "packing_algorithm_version",
            maximum=32,
            required=True,
        )
        if not re.fullmatch(r"[A-Za-z0-9._-]+", version):
            raise ShippingValidationError(
                {
                    "packing_algorithm_version": [
                        "Use letras, números, ponto, hífen ou sublinhado."
                    ]
                }
            )
        clean["packing_algorithm_version"] = version
    return clean


def get_shipping_settings():
    settings, _created = ShippingSettings.objects.get_or_create(pk=1)
    return settings


def update_shipping_settings(changes, expected_version):
    expected = _expected_version(expected_version)
    clean = _validate_settings_changes(changes)
    with transaction.atomic():
        _lock_config()
        current = ShippingSettings.objects.select_for_update().filter(pk=1).first()
        if current is None:
            current = ShippingSettings.objects.create(pk=1)
        if current.version != expected:
            raise ShippingConflict(
                "shipping_version_conflict",
                "As configurações mudaram em outra sessão. Recarregue antes de salvar.",
            )
        for field, value in clean.items():
            setattr(current, field, value)
        current.version += 1
        current.save()
        return current


def _validate_origin_payload(changes):
    if not isinstance(changes, dict):
        raise ShippingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(changes) - ORIGIN_FIELDS:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    required = ORIGIN_FIELDS - {
        "complement",
        "document",
        "state_register",
        "economic_activity_code",
    }
    missing = required - set(changes)
    if missing:
        raise ShippingValidationError(
            {field: ["Este campo é obrigatório."] for field in sorted(missing)}
        )
    clean = {
        "sender_name": _text(
            changes["sender_name"], "sender_name", maximum=120
        ),
        "street": _text(changes["street"], "street", maximum=160),
        "number": _text(changes["number"], "number", maximum=30),
        "complement": _text(
            changes.get("complement", ""),
            "complement",
            maximum=80,
            required=False,
        ),
        "district": _text(
            changes["district"], "district", maximum=120
        ),
        "city": _text(changes["city"], "city", maximum=120),
        "phone": _text(changes["phone"], "phone", maximum=32),
        "document": _text(
            changes.get("document", ""),
            "document",
            maximum=14,
            required=False,
        ),
        "state_register": _text(
            changes.get("state_register", ""),
            "state_register",
            maximum=30,
            required=False,
        ),
        "economic_activity_code": _text(
            changes.get("economic_activity_code", ""),
            "economic_activity_code",
            maximum=16,
            required=False,
        ),
    }
    if clean["document"] and not DOCUMENT_PATTERN.fullmatch(
        clean["document"]
    ):
        raise ShippingValidationError(
            {
                "document": [
                    "Informe CPF (11 dígitos) ou CNPJ (14 dígitos), somente números."
                ]
            }
        )
    if clean["state_register"] and not STATE_REGISTER_PATTERN.fullmatch(
        clean["state_register"]
    ):
        raise ShippingValidationError(
            {
                "state_register": [
                    "Use letras, números e hífen (até 30 caracteres)."
                ]
            }
        )
    if (
        clean["economic_activity_code"]
        and not ECONOMIC_ACTIVITY_CODE_PATTERN.fullmatch(
            clean["economic_activity_code"]
        )
    ):
        raise ShippingValidationError(
            {
                "economic_activity_code": [
                    "Informe somente números (até 16 dígitos)."
                ]
            }
        )
    postal = changes["postal_code"]
    if not isinstance(postal, str) or not POSTAL_PATTERN.fullmatch(postal.strip()):
        raise ShippingValidationError(
            {"postal_code": ["Informe um CEP com 8 dígitos."]}
        )
    clean["postal_code"] = postal.strip().replace("-", "")
    state = changes["state"]
    if not isinstance(state, str):
        raise ShippingValidationError({"state": ["Informe a UF com 2 letras."]})
    state = state.strip().upper()
    if not STATE_PATTERN.fullmatch(state):
        raise ShippingValidationError({"state": ["Informe a UF com 2 letras."]})
    clean["state"] = state
    email = changes["email"]
    if not isinstance(email, str):
        raise ShippingValidationError({"email": ["Informe um e-mail válido."]})
    email = email.strip()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise ShippingValidationError({"email": ["Informe um e-mail válido."]})
    clean["email"] = email
    return clean


def get_shipping_origin():
    return ShippingOrigin.objects.filter(pk=1).first()


def save_shipping_origin(changes, expected_version):
    expected = _expected_version(expected_version)
    clean = _validate_origin_payload(changes)
    with transaction.atomic():
        _lock_config()
        current = ShippingOrigin.objects.select_for_update().filter(pk=1).first()
        if current is None:
            if expected != 0:
                raise ShippingConflict(
                    "shipping_version_conflict",
                    "O endereço de origem mudou em outra sessão. Recarregue antes de salvar.",
                )
            try:
                with transaction.atomic():
                    return ShippingOrigin.objects.create(pk=1, **clean)
            except IntegrityError as exc:
                raise ShippingConflict(
                    "shipping_version_conflict",
                    "O endereço de origem mudou em outra sessão. Recarregue antes de salvar.",
                ) from exc
        if current.version != expected:
            raise ShippingConflict(
                "shipping_version_conflict",
                "O endereço de origem mudou em outra sessão. Recarregue antes de salvar.",
            )
        for field, value in clean.items():
            setattr(current, field, value)
        current.version += 1
        current.save()
        return current


def _validate_box_changes(changes, *, create, current=None):
    if not isinstance(changes, dict):
        raise ShippingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(changes) - BOX_FIELDS:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not create and not changes:
        raise ShippingValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )
    required = {
        "name",
        "inner_length_cm",
        "inner_width_cm",
        "inner_height_cm",
        "tare_weight_kg",
        "max_gross_weight_kg",
    }
    if create:
        missing = required - set(changes)
        if missing:
            raise ShippingValidationError(
                {field: ["Este campo é obrigatório."] for field in sorted(missing)}
            )
    clean = {}
    if "name" in changes:
        clean["name"] = _text(changes["name"], "name", maximum=120)
    for field in ("inner_length_cm", "inner_width_cm", "inner_height_cm"):
        if field in changes:
            clean[field] = _decimal(
                changes[field],
                field,
                places=2,
                maximum=Decimal("999999.99"),
            )
    if "tare_weight_kg" in changes:
        clean["tare_weight_kg"] = _decimal(
            changes["tare_weight_kg"],
            "tare_weight_kg",
            places=3,
            maximum=Decimal("99999.999"),
            allow_zero=True,
        )
    if "max_gross_weight_kg" in changes:
        clean["max_gross_weight_kg"] = _decimal(
            changes["max_gross_weight_kg"],
            "max_gross_weight_kg",
            places=3,
            maximum=Decimal("99999.999"),
        )
    if "is_active" in changes:
        clean["is_active"] = _boolean(changes["is_active"], "is_active")
    if "sort_order" in changes:
        clean["sort_order"] = _nonnegative_int(
            changes["sort_order"], "sort_order"
        )
    tare = clean.get(
        "tare_weight_kg",
        current.tare_weight_kg if current is not None else None,
    )
    gross = clean.get(
        "max_gross_weight_kg",
        current.max_gross_weight_kg if current is not None else None,
    )
    if tare is not None and gross is not None and tare >= gross:
        raise ShippingValidationError(
            {"tare_weight_kg": ["A tara deve ser menor que o peso bruto máximo."]}
        )
    return clean


def list_dispatch_boxes(*, include_inactive=True):
    queryset = DispatchBox.objects.all()
    if not include_inactive:
        queryset = queryset.filter(is_active=True)
    return queryset


def create_dispatch_box(data):
    clean = _validate_box_changes(data, create=True)
    with transaction.atomic():
        _lock_config()
        return DispatchBox.objects.create(**clean)


def update_dispatch_box(box_id, changes, expected_version):
    expected = _expected_version(expected_version)
    if not isinstance(changes, dict) or not changes:
        _validate_box_changes(changes, create=False)
    if set(changes) - BOX_FIELDS:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    with transaction.atomic():
        _lock_config()
        box = DispatchBox.objects.select_for_update().filter(pk=box_id).first()
        if box is None:
            raise ShippingNotFound("shipping box not found")
        if box.version != expected:
            raise ShippingConflict(
                "shipping_version_conflict",
                "A caixa mudou em outra sessão. Recarregue antes de salvar.",
            )
        clean = _validate_box_changes(changes, create=False, current=box)
        for field, value in clean.items():
            setattr(box, field, value)
        box.version += 1
        box.save()
        return box


# Phase 2 Melhor Envio domain services are re-exported here so the shipping
# service module remains the single import point for callers and tests.
from .melhor_envio_services import (  # noqa: E402
    MelhorEnvioDomainError,
    calculate_melhor_envio_shipping,
    disconnect_melhor_envio,
    ensure_melhor_envio_quote_scope,
    get_melhor_envio_connection,
    get_valid_access_token,
    handle_melhor_envio_callback,
    list_melhor_envio_services,
    start_melhor_envio_authorization,
    sync_melhor_envio_catalog,
    update_melhor_envio_service,
)
