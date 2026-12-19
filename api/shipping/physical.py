from dataclasses import dataclass
from decimal import Decimal
import re

SHIPPING_WEIGHT_FIELD = "shipping_weight_kg"
SHIPPING_LENGTH_FIELD = "shipping_length_cm"
SHIPPING_WIDTH_FIELD = "shipping_width_cm"
SHIPPING_HEIGHT_FIELD = "shipping_height_cm"
PHYSICAL_FIELDS = (
    SHIPPING_WEIGHT_FIELD,
    SHIPPING_LENGTH_FIELD,
    SHIPPING_WIDTH_FIELD,
    SHIPPING_HEIGHT_FIELD,
)

_FIELD_RULES = {
    SHIPPING_WEIGHT_FIELD: (
        "weight_kg",
        3,
        Decimal("99999.999"),
    ),
    SHIPPING_LENGTH_FIELD: (
        "length_cm",
        2,
        Decimal("999999.99"),
    ),
    SHIPPING_WIDTH_FIELD: (
        "width_cm",
        2,
        Decimal("999999.99"),
    ),
    SHIPPING_HEIGHT_FIELD: (
        "height_cm",
        2,
        Decimal("999999.99"),
    ),
}
_DECIMAL_PATTERN = re.compile(r"^(0|[1-9][0-9]*)(?:\.([0-9]+))?$")


class PhysicalProfileValidation(Exception):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid physical profile.")


@dataclass(frozen=True)
class PhysicalProfileValues:
    weight_kg: Decimal | None
    length_cm: Decimal | None
    width_cm: Decimal | None
    height_cm: Decimal | None


def _parse_decimal(value, field, places, maximum):
    if value is None:
        return None
    if not isinstance(value, str):
        raise PhysicalProfileValidation(
            {field: ["Deve ser um texto decimal."]}
        )
    if "," in value:
        raise PhysicalProfileValidation(
            {field: ["Use ponto como separador decimal."]}
        )
    if value.startswith("-"):
        raise PhysicalProfileValidation(
            {field: ["Deve ser maior que zero."]}
        )
    match = _DECIMAL_PATTERN.fullmatch(value)
    if match is None:
        raise PhysicalProfileValidation(
            {field: ["Informe um decimal finito, como 1.250."]}
        )
    whole, fraction = match.groups()
    if fraction is None:
        raise PhysicalProfileValidation(
            {field: [f"Informe o decimal com {places} casas decimais."]}
        )
    if len(fraction) > places:
        raise PhysicalProfileValidation(
            {field: [f"Use no máximo {places} casas decimais."]}
        )
    if len(fraction) < places:
        raise PhysicalProfileValidation(
            {field: [f"Informe o decimal com {places} casas decimais."]}
        )
    parsed = Decimal(f"{whole}.{fraction}")
    if parsed <= 0:
        raise PhysicalProfileValidation(
            {field: ["Deve ser maior que zero."]}
        )
    if parsed > maximum:
        raise PhysicalProfileValidation(
            {field: ["Valor acima do limite permitido."]}
        )
    return parsed


def normalize_physical_profile(payload, *, partial):
    if not isinstance(payload, dict):
        raise PhysicalProfileValidation(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    unknown = set(payload) - set(PHYSICAL_FIELDS)
    if unknown:
        raise PhysicalProfileValidation(
            {"non_field_errors": ["Campo desconhecido."]}
        )

    errors = {}
    values = {}
    for field, (attribute, places, maximum) in _FIELD_RULES.items():
        present = field in payload
        if not present:
            if partial:
                values[attribute] = None
                continue
            errors[field] = ["Este campo é obrigatório."]
            continue
        try:
            values[attribute] = _parse_decimal(
                payload[field], field, places, maximum
            )
        except PhysicalProfileValidation as exc:
            errors.update(exc.fields)

    if errors:
        raise PhysicalProfileValidation(errors)
    return PhysicalProfileValues(**values)


def serialize_physical_profile(obj):
    result = {}
    for field, (attribute, places, _maximum) in _FIELD_RULES.items():
        value = (
            obj.get(field)
            if isinstance(obj, dict)
            else getattr(obj, field, None)
        )
        if value is None and isinstance(obj, PhysicalProfileValues):
            value = getattr(obj, attribute, None)
        result[field] = (
            format(value, f".{places}f") if value is not None else None
        )
    return result


def has_complete_physical_profile(obj):
    for field, (attribute, _places, _maximum) in _FIELD_RULES.items():
        value = (
            obj.get(field)
            if isinstance(obj, dict)
            else getattr(obj, field, None)
        )
        if value is None and isinstance(obj, PhysicalProfileValues):
            value = getattr(obj, attribute, None)
        if value is None:
            return False
        try:
            if Decimal(value) <= 0:
                return False
        except Exception:
            return False
    return True
