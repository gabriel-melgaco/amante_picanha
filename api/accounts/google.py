from __future__ import annotations

from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.http import HttpResponseRedirect

GOOGLE_PROVIDER_ID = "google"
GOOGLE_CALLBACK_PATH = "/api/auth/google/callback/"
GOOGLE_RETURN_LOGIN = "/account/google/return/login"
GOOGLE_RETURN_CONNECT = "/account/google/return/connect"
GOOGLE_RETURN_PATHS = frozenset({GOOGLE_RETURN_LOGIN, GOOGLE_RETURN_CONNECT})

LOCAL_CALLBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

GOOGLE_ERROR_ACCOUNT_EXISTS = "google_account_exists"
GOOGLE_ERROR_AUTHENTICATION_REQUIRED = "google_authentication_required"
GOOGLE_ERROR_ACCOUNT_INACTIVE = "google_account_inactive"
GOOGLE_ERROR_EMAIL_UNVERIFIED = "google_email_unverified"
GOOGLE_ERROR_EMAIL_VERIFICATION_REQUIRED = "google_email_verification_required"
GOOGLE_ERROR_REAUTHENTICATION_REQUIRED = "google_reauthentication_required"
GOOGLE_ERROR_REAUTHENTICATION_UNAVAILABLE = "google_reauthentication_unavailable"
GOOGLE_ERROR_LINK_CONFLICT = "google_link_conflict"
GOOGLE_ERROR_NOT_ELIGIBLE = "google_link_not_eligible"


def is_gmail_address(email: str | None) -> bool:
    return bool(email) and email.strip().lower().endswith("@gmail.com")


def _google_app_config() -> dict:
    providers = getattr(settings, "SOCIALACCOUNT_PROVIDERS", {}) or {}
    return (providers.get(GOOGLE_PROVIDER_ID) or {}).get("APP") or {}


def is_valid_google_callback_url(value: str) -> bool:
    if not isinstance(value, str) or not value:
        return False
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    if parsed.path != GOOGLE_CALLBACK_PATH:
        return False
    if parsed.query or parsed.fragment:
        return False
    hostname = parsed.hostname or ""
    if parsed.scheme == "https":
        return True
    return bool(getattr(settings, "DEBUG", False)) and hostname in LOCAL_CALLBACK_HOSTS


def google_oauth_ready() -> bool:
    if not getattr(settings, "GOOGLE_OAUTH_ENABLED", False):
        return False
    if not getattr(settings, "ACCOUNTS_API_ENABLED", False):
        return False
    app = _google_app_config()
    if not app.get("client_id") or not app.get("secret"):
        return False
    return is_valid_google_callback_url(
        getattr(settings, "GOOGLE_OAUTH_CALLBACK_URL", "")
    )


def google_return_path(process: str) -> str:
    return GOOGLE_RETURN_CONNECT if process == "connect" else GOOGLE_RETURN_LOGIN


def google_return_url(process: str, error: str | None = None) -> str:
    base = settings.ACCOUNTS_FRONTEND_BASE_URL.rstrip("/")
    path = google_return_path(process)
    if not error:
        return f"{base}{path}"
    query = urlencode(
        {
            "error": error,
            "error_process": "connect" if process == "connect" else "login",
        }
    )
    return f"{base}{path}?{query}"


def google_error_redirect(process: str, error: str) -> HttpResponseRedirect:
    return HttpResponseRedirect(google_return_url(process, error))
