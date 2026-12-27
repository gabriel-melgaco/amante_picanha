from django.views.csrf import csrf_failure as django_csrf_failure

from accounts.middleware import is_clients_api_path

from .http import error_response


def csrf_failure(request, reason=""):
    if is_clients_api_path(request.path):
        return error_response(
            403,
            "csrf_failed",
            "Falha de verificação CSRF.",
        )
    if request.path == "/api/management/categories" or request.path.startswith(
        "/api/management/categories/"
    ) or request.path == "/api/management/products" or request.path.startswith(
        "/api/management/products/"
    ) or request.path == "/api/management/listings" or request.path.startswith(
        "/api/management/listings/"
    ) or request.path == "/api/management/shipping" or request.path.startswith(
        "/api/management/shipping/"
    ) or request.path == "/api/shipping" or request.path.startswith(
        "/api/shipping/"
    ) or request.path == "/api/orders" or request.path.startswith(
        "/api/orders/"
    ) or request.path == "/api/management/orders" or request.path.startswith(
        "/api/management/orders/"
    ) or request.path == "/api/payments" or request.path.startswith(
        "/api/payments/"
    ) or request.path == "/api/management/payments" or request.path.startswith(
        "/api/management/payments/"
    ) or request.path == "/api/management/content" or request.path.startswith(
        "/api/management/content/"
    ):
        from accounts.views import error_response as management_error_response

        return management_error_response(
            403,
            "csrf_failed",
            "Falha de verificação CSRF.",
        )
    return django_csrf_failure(request, reason=reason)
