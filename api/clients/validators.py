import re

from django.core.exceptions import ValidationError

PERSON_TYPE_PF = "PF"
PERSON_TYPE_PJ = "PJ"
PERSON_TYPES = (PERSON_TYPE_PF, PERSON_TYPE_PJ)

UF_CHOICES = tuple(
    (uf, uf)
    for uf in (
        "AC",
        "AL",
        "AP",
        "AM",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MT",
        "MS",
        "MG",
        "PA",
        "PB",
        "PR",
        "PE",
        "PI",
        "RJ",
        "RN",
        "RS",
        "RO",
        "RR",
        "SC",
        "SP",
        "SE",
        "TO",
    )
)

_CPF_PUNCTUATION = str.maketrans("", "", ".-")
_CNPJ_PUNCTUATION = str.maketrans("", "", ".-/")
_PHONE_PUNCTUATION = str.maketrans("", "", "().- ")
_POSTAL_CODE_PUNCTUATION = str.maketrans("", "", "-")

_CPF_RE = re.compile(r"^[0-9]{11}$")
_CNPJ_RE = re.compile(r"^[0-9A-Z]{12}[0-9]{2}$")
_PHONE_RE = re.compile(r"^[0-9]+$")
_POSTAL_CODE_RE = re.compile(r"^[0-9]{8}$")


def _as_string(value, message):
    if not isinstance(value, str):
        raise ValidationError(message, code="invalid_document")
    return value.strip()


def normalize_cpf(value):
    """Return the CPF with its conventional mask removed; no checksum check."""
    return _as_string(value, "CPF must be a string.").translate(
        _CPF_PUNCTUATION
    )


def normalize_cnpj(value):
    """Return the uppercase CNPJ with its mask removed; no checksum check."""
    return (
        _as_string(value, "CNPJ must be a string.")
        .translate(_CNPJ_PUNCTUATION)
        .upper()
    )


def _cpf_check_digits(digits):
    total = sum(int(digit) * weight for digit, weight in zip(digits, range(10, 1, -1)))
    first = 0 if total % 11 < 2 else 11 - total % 11
    total = sum(
        int(digit) * weight
        for digit, weight in zip(digits + str(first), range(11, 1, -1))
    )
    second = 0 if total % 11 < 2 else 11 - total % 11
    return f"{first}{second}"


def validate_cpf(value):
    document = normalize_cpf(value)
    if not _CPF_RE.fullmatch(document):
        raise ValidationError("CPF must have 11 digits.", code="invalid_cpf")
    if len(set(document)) == 1:
        raise ValidationError("CPF is not valid.", code="invalid_cpf")
    if document[-2:] != _cpf_check_digits(document[:9]):
        raise ValidationError("CPF is not valid.", code="invalid_cpf")
    return document


def _cnpj_check_digits(base):
    values = [ord(character) - 48 for character in base]
    weights = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    total = sum(value * weight for value, weight in zip(values, weights))
    first = 0 if total % 11 < 2 else 11 - total % 11
    values.append(first)
    weights = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    total = sum(value * weight for value, weight in zip(values, weights))
    second = 0 if total % 11 < 2 else 11 - total % 11
    return f"{first}{second}"


def validate_cnpj(value):
    document = normalize_cnpj(value)
    if not _CNPJ_RE.fullmatch(document):
        raise ValidationError(
            "CNPJ must have 12 alphanumeric characters and 2 numeric check digits.",
            code="invalid_cnpj",
        )
    if len(set(document)) == 1:
        raise ValidationError("CNPJ is not valid.", code="invalid_cnpj")
    if document[-2:] != _cnpj_check_digits(document[:12]):
        raise ValidationError("CNPJ is not valid.", code="invalid_cnpj")
    return document


def validate_document(value, person_type):
    if person_type == PERSON_TYPE_PF:
        return validate_cpf(value)
    if person_type == PERSON_TYPE_PJ:
        return validate_cnpj(value)
    raise ValidationError("Unknown person type.", code="invalid_person_type")


def normalize_phone(value):
    """Remove the conventional Brazilian mask; validation happens separately."""
    return _as_string(value, "Phone must be a string.").translate(
        _PHONE_PUNCTUATION
    )


def validate_phone(value):
    # shortcut: DDD is range-checked (11-99), not matched to the official
    # assignment list. Add the official DDD set if false codes must be refused.
    digits = normalize_phone(value)
    if not _PHONE_RE.fullmatch(digits) or len(digits) not in (10, 11):
        raise ValidationError(
            "Phone must have 10 or 11 digits including the area code.",
            code="invalid_phone",
        )

    area_code = int(digits[:2])
    subscriber = digits[2:]
    if area_code < 11:
        raise ValidationError("Phone area code is not valid.", code="invalid_phone")
    if len(digits) == 11 and subscriber[0] != "9":
        raise ValidationError("Mobile phone must start with 9.", code="invalid_phone")
    if len(digits) == 10 and subscriber[0] not in "2345":
        raise ValidationError("Landline phone is not valid.", code="invalid_phone")
    return digits


def normalize_postal_code(value):
    postal_code = _as_string(value, "Postal code must be a string.").translate(
        _POSTAL_CODE_PUNCTUATION
    )
    if not _POSTAL_CODE_RE.fullmatch(postal_code):
        raise ValidationError(
            "Postal code must have exactly 8 digits.", code="invalid_postal_code"
        )
    return postal_code
