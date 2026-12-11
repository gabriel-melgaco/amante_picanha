from django.conf import settings
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import ensure_csrf_cookie

from allauth.account.internal.flows.reauthentication import (
    did_recently_reauthenticate,
)
from allauth.socialaccount.models import SocialAccount

from .google import GOOGLE_PROVIDER_ID, google_oauth_ready, is_gmail_address
from .permissions import can_access_admin, has_verified_primary_email


def private_json(data, status=200):
    response = JsonResponse(data, status=status)
    add_never_cache_headers(response)
    patch_vary_headers(response, ("Cookie",))
    return response


def error_response(status, code, detail):
    return private_json({"detail": detail, "code": code}, status=status)


def api_disabled_response():
    return error_response(
        503,
        "authentication_api_disabled",
        "API de autenticação desativada.",
    )


class GetOnlyView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "ACCOUNTS_API_ENABLED", False):
            return api_disabled_response()
        if request.method.lower() not in self.http_method_names:
            return error_response(405, "method_not_allowed", "Método não permitido.")
        return super().dispatch(request, *args, **kwargs)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(GetOnlyView):
    def get(self, request):
        return private_json({"csrfToken": get_token(request)})


class PublicConfigView(GetOnlyView):
    def get(self, request):
        return private_json({"google_oauth_enabled": google_oauth_ready()})


class MeView(GetOnlyView):
    def get(self, request):
        user = request.user
        if not user.is_authenticated:
            return error_response(
                401,
                "authentication_required",
                "Autenticação necessária.",
            )
        if not user.is_active:
            return error_response(403, "account_inactive", "Conta inativa.")
        if not has_verified_primary_email(user):
            return error_response(
                403,
                "email_verification_required",
                "É necessário confirmar o e-mail.",
            )

        display_name = user.get_full_name().strip() or user.email
        return private_json(
            {
                "user": {
                    "id": user.pk,
                    "email": user.email,
                    "display_name": display_name,
                },
                "capabilities": {
                    "can_access_admin": can_access_admin(user),
                },
            }
        )


class AdminAccessView(GetOnlyView):
    def get(self, request):
        user = request.user
        if not user.is_authenticated:
            return error_response(
                401,
                "authentication_required",
                "Autenticação necessária.",
            )
        if not user.is_active:
            return error_response(403, "account_inactive", "Conta inativa.")
        if not has_verified_primary_email(user):
            return error_response(
                403,
                "email_verification_required",
                "É necessário confirmar o e-mail.",
            )
        if not can_access_admin(user):
            return error_response(
                403,
                "admin_access_denied",
                "Acesso administrativo negado.",
            )
        return private_json({"allowed": True})


class GoogleLinkView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "ACCOUNTS_API_ENABLED", False):
            return api_disabled_response()
        if not google_oauth_ready():
            return error_response(
                503,
                "google_oauth_disabled",
                "Login com Google desativado.",
            )
        if request.method.lower() not in self.http_method_names:
            return error_response(405, "method_not_allowed", "Método não permitido.")
        return super().dispatch(request, *args, **kwargs)

    def _authorized_user(self, request):
        user = request.user
        if not user.is_authenticated:
            return None, error_response(
                401,
                "authentication_required",
                "Autenticação necessária.",
            )
        if not user.is_active:
            return None, error_response(403, "account_inactive", "Conta inativa.")
        if not has_verified_primary_email(user):
            return None, error_response(
                403,
                "email_verification_required",
                "É necessário confirmar o e-mail.",
            )
        return user, None

    def _state(self, request, user):
        linked = SocialAccount.objects.filter(
            user=user,
            provider=GOOGLE_PROVIDER_ID,
        ).exists()
        can_connect = bool(
            not linked
            and user.has_usable_password()
            and is_gmail_address(user.email)
        )
        return {
            "linked": linked,
            "can_connect": can_connect,
            "prompt_required": can_connect and not user.google_link_prompt_seen,
            "reauthenticated": did_recently_reauthenticate(request),
        }

    def get(self, request):
        user, error = self._authorized_user(request)
        if error:
            return error
        return private_json(self._state(request, user))

    def post(self, request):
        user, error = self._authorized_user(request)
        if error:
            return error
        if not user.google_link_prompt_seen:
            user.google_link_prompt_seen = True
            user.save(update_fields=["google_link_prompt_seen"])
        return private_json(self._state(request, user))
