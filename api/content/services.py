import re
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction

from .models import HomeContent

EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}")

TEXT_LIMITS = {
    "hero_eyebrow": 80,
    "hero_title_line1": 80,
    "hero_title_line2": 80,
    "cut_eyebrow": 80,
    "cut_title": 120,
    "cut_body": 600,
    "cup_identity_eyebrow": 80,
    "cup_identity_title": 120,
    "cup_identity_body": 600,
    "profile_eyebrow": 80,
    "profile_title": 120,
    "profile_body": 600,
    "cup_set_eyebrow": 80,
    "cup_set_title": 120,
    "cup_set_body": 600,
    "grip_eyebrow": 80,
    "grip_title": 120,
    "grip_body": 600,
    "scroll_cue": 60,
    "featured_title": 80,
    "collection_note": 200,
    "custom_order_title": 120,
    "custom_order_body": 400,
    "custom_order_cta_label": 80,
    "custom_order_url": 500,
    "footer_brand": 120,
    "footer_document": 120,
    "footer_about_prefix": 120,
    "footer_about_link_label": 120,
    "footer_about_url": 500,
    "footer_about_suffix": 300,
    "footer_contact_prefix": 80,
    "footer_whatsapp_label": 120,
    "footer_whatsapp_url": 500,
    "footer_contact_email_prefix": 80,
    "footer_email": 254,
    "social_instagram_url": 500,
    "social_facebook_url": 500,
    "social_whatsapp_url": 500,
}

EDITABLE_FIELDS = tuple(TEXT_LIMITS)
URL_FIELDS = frozenset(
    {
        "custom_order_url",
        "footer_about_url",
        "footer_whatsapp_url",
        "social_instagram_url",
        "social_facebook_url",
        "social_whatsapp_url",
    }
)
EMAIL_FIELDS = frozenset({"footer_email"})
MAX_VERSION = 2**31 - 1
LOCK_KEY = 0x484F4D45  # "HOME"


class HomeContentValidationError(Exception):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid home content data.")


class HomeContentConflict(Exception):
    code = "home_content_conflict"
    detail = (
        "Os textos mudaram em outra sessão. Recarregue antes de salvar."
    )

    def __init__(self):
        super().__init__(self.detail)


def get_home_content():
    existing = HomeContent.objects.filter(pk=1).first()
    return existing if existing is not None else HomeContent(pk=1)


def _has_control(value):
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def _js_length(value):
    # The frontend validates value.length (UTF-16 code units).
    return sum(2 if ord(char) > 0xFFFF else 1 for char in value)


def _trim(value):
    # Match JavaScript trim(), which also strips a leading/trailing BOM.
    text = value.strip()
    while text:
        trimmed = text.strip("\ufeff").strip()
        if trimmed == text:
            return text
        text = trimmed
    return text


def _validate_url(value):
    if (
        not value
        or _has_control(value)
        or any(char.isspace() for char in value)
    ):
        raise ValueError("Informe uma URL https válida.")
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        raise ValueError("Informe uma URL https válida.") from None
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Informe uma URL https válida.")
    return value


def _validate_email(value):
    if not EMAIL_PATTERN.fullmatch(value):
        raise ValueError("Informe um e-mail válido.")
    try:
        validate_email(value)
    except ValidationError:
        raise ValueError("Informe um e-mail válido.") from None
    return value


def _validate_field(field, value):
    if not isinstance(value, str):
        raise ValueError("Deve ser um texto.")
    if _has_control(value):
        raise ValueError("Caracteres inválidos.")
    text = _trim(value)
    if not text:
        raise ValueError("Este campo é obrigatório.")
    limit = TEXT_LIMITS[field]
    if _js_length(text) > limit:
        raise ValueError("Texto muito longo.")
    if field in URL_FIELDS:
        return _validate_url(text)
    if field in EMAIL_FIELDS:
        return _validate_email(text)
    return text


def _validate_expected_version(value):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= MAX_VERSION
    ):
        raise HomeContentValidationError(
            {"expected_version": ["Informe uma versão válida."]}
        )
    return value


def _validate_changes(changes):
    if not isinstance(changes, dict):
        raise HomeContentValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(changes) - set(EDITABLE_FIELDS):
        raise HomeContentValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise HomeContentValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )
    errors = {}
    clean = {}
    for field, value in changes.items():
        try:
            clean[field] = _validate_field(field, value)
        except ValueError as exc:
            errors[field] = [str(exc)]
    if errors:
        raise HomeContentValidationError(errors)
    return clean


def _lock_home_content():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_KEY])
        return
    # shortcut: this fallback only orders non-PostgreSQL development writers;
    # the concurrency guarantee is PostgreSQL advisory-lock based.
    list(
        HomeContent.objects.select_for_update().values_list("pk", flat=True)
    )


def update_home_content(changes, expected_version):
    expected = _validate_expected_version(expected_version)
    clean = _validate_changes(changes)
    with transaction.atomic():
        _lock_home_content()
        current = (
            HomeContent.objects.select_for_update().filter(pk=1).first()
        )
        if current is None:
            current = HomeContent(pk=1)
        if current.version != expected:
            raise HomeContentConflict()
        for field, value in clean.items():
            setattr(current, field, value)
        current.version = current.version + 1
        current.save()
        return current
