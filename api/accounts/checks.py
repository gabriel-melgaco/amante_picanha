from django.conf import settings
from django.core.checks import Error, register
from django.core.exceptions import ImproperlyConfigured

from .email import RESEND_EMAIL_BACKEND, mailbox_address
from .google import is_valid_google_callback_url

PLACEHOLDER_DOMAINS = {"localhost", "example.com", "example.invalid"}


def _domain(address):
    return address.rsplit("@", 1)[-1].lower()


@register()
def email_delivery_check(app_configs=None, **kwargs):
    """Fail closed before the public authentication API is activated."""
    errors = []
    if not getattr(settings, "ACCOUNTS_API_ENABLED", False):
        return errors

    if getattr(settings, "EMAIL_BACKEND", "") != RESEND_EMAIL_BACKEND:
        errors.append(
            Error(
                "EMAIL_BACKEND must use the Resend backend before activation.",
                id="accounts.E001",
            )
        )

    if not getattr(settings, "RESEND_API_KEY", ""):
        errors.append(
            Error(
                "RESEND_API_KEY is required before activation.",
                id="accounts.E002",
            )
        )

    for field_name in ("DEFAULT_FROM_EMAIL", "RESEND_REPLY_TO"):
        value = getattr(settings, field_name, "")
        if not value:
            continue
        try:
            address = mailbox_address(value)
        except ImproperlyConfigured:
            errors.append(
                Error(
                    f"{field_name} must be a valid mailbox.",
                    id="accounts.E003",
                )
            )
            continue
        if _domain(address) in PLACEHOLDER_DOMAINS:
            errors.append(
                Error(
                    f"{field_name} must use a verified sender domain.",
                    id="accounts.E003",
                )
            )

    if not getattr(settings, "DEBUG", True) and not getattr(
        settings, "ACCOUNTS_FRONTEND_BASE_URL", ""
    ).startswith("https://"):
        errors.append(
            Error(
                "ACCOUNTS_FRONTEND_BASE_URL must use HTTPS before activation.",
                id="accounts.E004",
            )
        )

    if getattr(settings, "DEBUG", True):
        errors.append(
            Error(
                "DEBUG must be false before activation.",
                id="accounts.E005",
            )
        )

    return errors


@register()
def google_oauth_check(app_configs=None, **kwargs):
    """Fail closed when Google is enabled with incomplete configuration."""
    if not getattr(settings, "GOOGLE_OAUTH_ENABLED", False):
        return []

    errors = []
    providers = getattr(settings, "SOCIALACCOUNT_PROVIDERS", {}) or {}
    app = (providers.get("google") or {}).get("APP") or {}

    if not app.get("client_id"):
        errors.append(
            Error(
                "GOOGLE_OAUTH_CLIENT_ID is required when Google is enabled.",
                id="accounts.E006",
            )
        )
    if not app.get("secret"):
        errors.append(
            Error(
                "GOOGLE_OAUTH_CLIENT_SECRET is required when Google is enabled.",
                id="accounts.E007",
            )
        )
    if not is_valid_google_callback_url(
        getattr(settings, "GOOGLE_OAUTH_CALLBACK_URL", "")
    ):
        errors.append(
            Error(
                "GOOGLE_OAUTH_CALLBACK_URL must be an absolute callback URL "
                "at /api/auth/google/callback/.",
                id="accounts.E008",
            )
        )
    return errors
