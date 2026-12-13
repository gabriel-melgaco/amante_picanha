from django.contrib.auth import get_user_model

from accounts.permissions import can_access_admin, has_verified_primary_email
from accounts.views import error_response

User = get_user_model()


def admin_user_or_error(request):
    """Return the fresh administrator or the response that denies access.

    The server is the authority: a stale session or an old capability payload
    never substitutes for this check. ``is_staff``/``is_superuser`` do not
    replace the explicit administrative grant.
    """
    user = request.user
    if not user.is_authenticated:
        return None, error_response(
            401,
            "authentication_required",
            "Autenticação necessária.",
        )

    fresh = User.objects.filter(pk=user.pk).first()
    if fresh is None or not fresh.is_active:
        return None, error_response(403, "account_inactive", "Conta inativa.")
    if not has_verified_primary_email(fresh):
        return None, error_response(
            403,
            "email_verification_required",
            "É necessário confirmar o e-mail.",
        )
    if not can_access_admin(fresh):
        return None, error_response(
            403,
            "admin_access_denied",
            "Acesso administrativo negado.",
        )
    return fresh, None
