from django.conf import settings
from django.http import JsonResponse
from django.utils.cache import add_never_cache_headers

from .google import google_oauth_ready

AUTH_API_PREFIXES = ("/api/auth", "/api/accounts")

GOOGLE_PROVIDER_PREFIX = "/api/auth/browser/v1/auth/provider/"
GOOGLE_REDIRECT_PATH = "/api/auth/browser/v1/auth/provider/redirect"
GOOGLE_PROVIDER_MANAGEMENT_PREFIX = "/api/auth/browser/v1/account/providers"
GOOGLE_CALLBACK_PATH = "/api/auth/google/callback"


def is_auth_api_path(path):
    return any(
        path == prefix or path.startswith(f"{prefix}/")
        for prefix in AUTH_API_PREFIXES
    )


def is_google_path(path):
    return (
        path == GOOGLE_PROVIDER_PREFIX.rstrip("/")
        or path.startswith(GOOGLE_PROVIDER_PREFIX)
        or path == GOOGLE_PROVIDER_MANAGEMENT_PREFIX
        or path.startswith(f"{GOOGLE_PROVIDER_MANAGEMENT_PREFIX}/")
        or path == "/api/auth/google"
        or path.startswith("/api/auth/google/")
    )


def is_always_blocked_google_path(path):
    if path.startswith(GOOGLE_PROVIDER_MANAGEMENT_PREFIX):
        return True
    if path.startswith(GOOGLE_PROVIDER_PREFIX) and path != GOOGLE_REDIRECT_PATH:
        return True
    if path.startswith("/api/auth/google"):
        return path not in {GOOGLE_CALLBACK_PATH, f"{GOOGLE_CALLBACK_PATH}/"}
    return False


def _private_error(status, code, detail):
    response = JsonResponse({"detail": detail, "code": code}, status=status)
    add_never_cache_headers(response)
    return response


class AccountsAPIGateMiddleware:
    """Fail closed while the public authentication API is not operational."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        enabled = getattr(settings, "ACCOUNTS_API_ENABLED", False)
        if not enabled and is_auth_api_path(request.path):
            return _private_error(
                503,
                "authentication_api_disabled",
                "API de autenticação desativada.",
            )

        if is_google_path(request.path):
            if is_always_blocked_google_path(request.path):
                return _private_error(
                    403,
                    "socialaccount_flow_disabled",
                    "Este fluxo social não está disponível.",
                )
            if not google_oauth_ready():
                return _private_error(
                    503,
                    "google_oauth_disabled",
                    "Login com Google desativado.",
                )

        return self.get_response(request)
