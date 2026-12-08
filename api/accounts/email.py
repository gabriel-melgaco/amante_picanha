from email.utils import getaddresses
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email

DUMMY_EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
RESEND_EMAIL_BACKEND = "anymail.backends.resend.EmailBackend"


def validate_frontend_base_url(value: str) -> str:
    """Validate the fixed frontend origin used in email links."""
    raw = (value or "").strip()
    parsed = urlsplit(raw)
    try:
        port = parsed.port
    except ValueError:
        invalid_port = True
    else:
        invalid_port = port == 0
    invalid = (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or invalid_port
        or any(character.isspace() for character in raw)
        or any(character in raw for character in ("?", "#", "\\"))
    )
    if invalid:
        raise ImproperlyConfigured(
            "ACCOUNTS_FRONTEND_BASE_URL must be an absolute http(s) URL "
            "without credentials, query, or fragment."
        )
    return raw.rstrip("/")


def validate_mailbox(value: str, field: str) -> str:
    """Validate one bare address or 'Name <address>' mailbox."""
    raw = (value or "").strip()
    if not raw or "\r" in raw or "\n" in raw:
        raise ImproperlyConfigured(f"{field} must be a valid mailbox.")

    addresses = getaddresses([raw])
    if len(addresses) != 1:
        raise ImproperlyConfigured(f"{field} must be a valid mailbox.")

    _, address = addresses[0]
    try:
        validate_email(address)
    except ValidationError as exc:
        raise ImproperlyConfigured(
            f"{field} must be a valid mailbox."
        ) from exc
    return raw


def mailbox_address(value: str) -> str:
    validate_mailbox(value, field="mailbox")
    return getaddresses([value])[0][1]
