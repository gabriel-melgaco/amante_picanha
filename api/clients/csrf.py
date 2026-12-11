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
    return django_csrf_failure(request, reason=reason)
