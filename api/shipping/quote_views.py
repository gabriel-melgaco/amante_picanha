from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.views import View

from accounts.permissions import has_verified_primary_email
from accounts.views import private_json
from clients.services import (
    AddressIncomplete,
    AddressNotFound,
    InactiveAccount,
    ProfileIncomplete,
    ProfileNotFound,
)

from .errors import (
    MelhorEnvioDomainError,
    ShippingConflict,
    ShippingQuoteRateLimited,
    ShippingValidationError,
)
from .http import (
    error_response,
    field_error_response,
    parse_json_object,
)
from .quote_services import (
    consume_estimate_rate_limit,
    consume_quote_rate_limit,
    create_shipping_estimate,
    create_shipping_quote,
    get_owned_quote,
    quote_is_expired,
    serialize_estimate_public,
    serialize_quote_public,
)

User = get_user_model()


def _authorized_user(request):
    user = request.user
    if not user.is_authenticated:
        return None, error_response(
            401,
            "authentication_required",
            "Autenticação necessária.",
        )
    fresh = (
        User.objects.filter(pk=user.pk, is_active=True).only("pk").first()
    )
    if fresh is None:
        return None, error_response(
            403, "account_inactive", "Conta inativa."
        )
    if not has_verified_primary_email(fresh):
        return None, error_response(
            403,
            "email_verification_required",
            "É necessário confirmar o e-mail.",
        )
    return fresh, None


def _incomplete_fields(fields):
    return {field: ["Dados incompletos."] for field in fields}


def _quote_error(exc):
    if isinstance(exc, ShippingValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, ShippingConflict):
        return error_response(409, exc.code, exc.detail)
    if isinstance(exc, MelhorEnvioDomainError):
        response = error_response(exc.status, exc.code, exc.detail)
        if exc.retry_after_seconds is not None:
            try:
                seconds = int(exc.retry_after_seconds)
            except (TypeError, ValueError):
                seconds = None
            if seconds is not None and seconds > 0:
                response["Retry-After"] = str(min(seconds, 86400))
        return response
    if isinstance(exc, ProfileNotFound):
        return error_response(
            409,
            "profile_required",
            "É necessário confirmar o cadastro comercial.",
        )
    if isinstance(exc, ProfileIncomplete):
        return error_response(
            409,
            "profile_incomplete",
            "Complete os dados do comprador.",
            fields=_incomplete_fields(exc.fields),
        )
    if isinstance(exc, AddressIncomplete):
        return error_response(
            409,
            "address_incomplete",
            "Complete o endereço escolhido.",
            fields=_incomplete_fields(exc.fields),
        )
    if isinstance(exc, AddressNotFound):
        return error_response(404, "not_found", "Endereço não encontrado.")
    if isinstance(exc, InactiveAccount):
        return error_response(403, "account_inactive", "Conta inativa.")
    if isinstance(exc, DatabaseError):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    raise exc


def _authorized_dispatch(view, request, *args, **kwargs):
    user, error = _authorized_user(request)
    if error is not None:
        return error
    if request.method.lower() not in view.http_method_names:
        return error_response(
            405, "method_not_allowed", "Método não permitido."
        )
    view.user = user
    return View.dispatch(view, request, *args, **kwargs)


class ShippingQuoteListCreateView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def post(self, request):
        try:
            consume_quote_rate_limit(
                self.user.pk, request.META.get("REMOTE_ADDR")
            )
        except ShippingQuoteRateLimited as exc:
            response = error_response(
                429,
                "shipping_quote_rate_limited",
                "Muitas cotações em pouco tempo. Aguarde antes de tentar novamente.",
            )
            response["Retry-After"] = str(exc.retry_after)
            return response
        data, error = parse_json_object(
            request,
            max_body_setting="SHIPPING_QUOTE_API_MAX_BODY_BYTES",
            default_limit=32768,
        )
        if error is not None:
            return error
        try:
            quote = create_shipping_quote(self.user, data)
        except (
            ShippingValidationError,
            ShippingConflict,
            MelhorEnvioDomainError,
            ProfileNotFound,
            ProfileIncomplete,
            AddressIncomplete,
            AddressNotFound,
            InactiveAccount,
            DatabaseError,
        ) as exc:
            return _quote_error(exc)
        return private_json(
            {"quote": serialize_quote_public(quote)}, status=201
        )


class ShippingQuoteEstimateView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return error_response(
                405, "method_not_allowed", "Método não permitido."
            )
        return View.dispatch(self, request, *args, **kwargs)

    def post(self, request):
        try:
            consume_estimate_rate_limit(request.META.get("REMOTE_ADDR"))
        except ShippingQuoteRateLimited as exc:
            response = error_response(
                429,
                "shipping_quote_rate_limited",
                "Muitas cotações em pouco tempo. Aguarde antes de tentar novamente.",
            )
            response["Retry-After"] = str(exc.retry_after)
            return response
        data, error = parse_json_object(
            request,
            max_body_setting="SHIPPING_QUOTE_API_MAX_BODY_BYTES",
            default_limit=32768,
        )
        if error is not None:
            return error
        try:
            estimate = create_shipping_estimate(data)
        except (
            ShippingValidationError,
            ShippingConflict,
            MelhorEnvioDomainError,
            DatabaseError,
        ) as exc:
            return _quote_error(exc)
        return private_json(
            {"estimate": serialize_estimate_public(estimate)}
        )


class ShippingQuoteDetailView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request, quote_id):
        quote = get_owned_quote(self.user, quote_id)
        if quote is None:
            return error_response(
                404,
                "shipping_quote_not_found",
                "Cotação não encontrada.",
            )
        if quote_is_expired(quote):
            return error_response(
                410,
                "shipping_quote_expired",
                "A cotação expirou. Calcule o frete novamente.",
            )
        return private_json({"quote": serialize_quote_public(quote)})
