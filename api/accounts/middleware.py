from django.conf import settings
from django.http import JsonResponse
from django.utils.cache import add_never_cache_headers

AUTH_API_PREFIXES = ("/api/auth", "/api/accounts")


def is_auth_api_path(path):
    return any(
        path == prefix or path.startswith(f"{prefix}/")
        for prefix in AUTH_API_PREFIXES
    )


class AccountsAPIGateMiddleware:
    """Fail closed while the public authentication API is not operational."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        enabled = getattr(settings, "ACCOUNTS_API_ENABLED", False)
        if not enabled and is_auth_api_path(request.path):
            response = JsonResponse(
                {
                    "detail": "API de autenticação desativada.",
                    "code": "authentication_api_disabled",
                },
                status=503,
            )
            add_never_cache_headers(response)
            return response
        return self.get_response(request)
