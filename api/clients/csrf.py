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
    ):
        from categories.http import error_response as category_error_response

        return category_error_response(
            403,
            "csrf_failed",
            "Falha de verificação CSRF.",
        )
    return django_csrf_failure(request, reason=reason)
