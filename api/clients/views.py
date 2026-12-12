from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.views import View

from accounts.permissions import has_verified_primary_email
from accounts.views import private_json

from .http import (
    ADDRESS_FORBIDDEN_FIELDS,
    ADDRESS_REQUIRED_FIELDS,
    ADDRESS_TEXT_FIELDS,
    EDITABLE_PROFILE_FIELDS,
    PROFILE_FIELDS,
    PROFILE_FORBIDDEN_FIELDS,
    boolean_fields_errors,
    error_response,
    field_error_response,
    forbidden_fields_errors,
    parse_json_object,
    parse_pagination,
    required_fields_errors,
    serialize_address,
    serialize_profile,
    string_fields_errors,
    unknown_fields_errors,
    validation_error_response,
)
from .models import ClientProfile, IdentityChangeNotAllowed
from .postal_codes import (
    InvalidPostalCode,
    PostalCodeNotFound,
    PostalCodeRateLimited,
    PostalCodeUnavailable,
    lookup_postal_code,
)
from .services import (
    AddressIncomplete,
    AddressNotFound,
    ClientServiceError,
    DocumentAlreadyInUse,
    InactiveAccount,
    ProfileAlreadyConfirmed,
    ProfileIncomplete,
    ProfileNotFound,
    checkout_readiness,
    confirm_client_profile,
    create_address,
    get_owned_address,
    list_addresses,
    review_checkout_selection,
    update_address,
    update_client_profile,
)

User = get_user_model()


def _service_error_response(exc, *, address=False):
    if isinstance(exc, IdentityChangeNotAllowed):
        return error_response(
            409,
            "identity_locked",
            "A identidade confirmada não pode ser alterada.",
        )
    if isinstance(exc, (ProfileNotFound, AddressNotFound)):
        if address:
            return error_response(404, "not_found", "Endereço não encontrado.")
        return error_response(404, "not_found", "Cadastro não encontrado.")
    if isinstance(exc, InactiveAccount):
        return error_response(403, "account_inactive", "Conta inativa.")
    if isinstance(exc, DocumentAlreadyInUse):
        return error_response(
            409,
            "document_unavailable",
            "Documento indisponível.",
        )
    if isinstance(exc, ProfileAlreadyConfirmed):
        return error_response(
            409,
            "identity_locked",
            "O cadastro já foi confirmado com outros dados.",
        )
    if isinstance(exc, ValidationError):
        return validation_error_response(exc)
    if isinstance(exc, DatabaseError):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    if isinstance(exc, ClientServiceError):
        return error_response(
            409,
            "profile_conflict",
            "Não foi possível salvar o cadastro.",
        )
    if isinstance(exc, ValueError):
        return error_response(400, "validation_error", "Dados inválidos.")
    raise exc


def _incomplete_fields(fields):
    return {
        field: ["Dados incompletos."]
        for field in fields
    }


class ClientsAPIView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "ACCOUNTS_API_ENABLED", False):
            return error_response(
                503,
                "authentication_api_disabled",
                "API de autenticação desativada.",
            )

        user, auth_error = self._authorized_user(request)
        if auth_error is not None:
            return auth_error
        if request.method.lower() not in self.http_method_names:
            return error_response(
                405, "method_not_allowed", "Método não permitido."
            )

        self.user = user
        return super().dispatch(request, *args, **kwargs)

    @staticmethod
    def _authorized_user(request):
        user = request.user
        if not user.is_authenticated:
            return None, error_response(
                401,
                "authentication_required",
                "Autenticação necessária.",
            )
        if not user.is_active:
            return None, error_response(
                403, "account_inactive", "Conta inativa."
            )
        if not User.objects.filter(pk=user.pk, is_active=True).exists():
            return None, error_response(
                403, "account_inactive", "Conta inativa."
            )
        if not has_verified_primary_email(user):
            return None, error_response(
                403,
                "email_verification_required",
                "É necessário confirmar o e-mail.",
            )
        return user, None


class MeView(ClientsAPIView):
    http_method_names = ["get", "patch"]

    def get(self, request):
        profile = ClientProfile.objects.filter(user_id=self.user.pk).first()
        return private_json(
            {
                "profile": (
                    serialize_profile(profile)
                    if profile is not None
                    else None
                )
            }
        )

    def patch(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error

        forbidden = forbidden_fields_errors(data, PROFILE_FORBIDDEN_FIELDS)
        if forbidden:
            return error_response(
                409,
                "identity_locked",
                "A identidade confirmada não pode ser alterada.",
                fields=forbidden,
            )

        unknown = unknown_fields_errors(data, set(EDITABLE_PROFILE_FIELDS))
        if unknown:
            return field_error_response(unknown)

        errors = string_fields_errors(data, set(EDITABLE_PROFILE_FIELDS))
        if errors:
            return field_error_response(errors)

        try:
            profile = update_client_profile(self.user, **data)
        except (ValidationError, ClientServiceError, DatabaseError) as exc:
            return _service_error_response(exc)
        return private_json({"profile": serialize_profile(profile)})


class ConfirmProfileView(ClientsAPIView):
    http_method_names = ["post"]

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error

        errors = {}
        errors.update(unknown_fields_errors(data, set(PROFILE_FIELDS)))
        errors.update(
            required_fields_errors(data, ("person_type", "document", "phone"))
        )
        errors.update(string_fields_errors(data, set(PROFILE_FIELDS)))
        if errors:
            return field_error_response(errors)

        values = {
            field: data.get(field, "")
            for field in PROFILE_FIELDS
        }
        try:
            profile = confirm_client_profile(self.user, **values)
        except (ValidationError, ClientServiceError, DatabaseError) as exc:
            return _service_error_response(exc)
        return private_json({"profile": serialize_profile(profile)})


class AddressListCreateView(ClientsAPIView):
    http_method_names = ["get", "post"]

    def get(self, request):
        page, page_size, error = parse_pagination(request)
        if error is not None:
            return error
        try:
            addresses = list_addresses(self.user).order_by("id")
        except ProfileNotFound:
            return private_json(
                {
                    "results": [],
                    "page": page,
                    "page_size": page_size,
                    "has_more": False,
                }
            )
        except ClientServiceError as exc:
            return _service_error_response(exc)

        total = addresses.count()
        start = (page - 1) * page_size
        if start >= total:
            results = []
        else:
            results = [
                serialize_address(address)
                for address in addresses[start : start + page_size]
            ]
        return private_json(
            {
                "results": results,
                "page": page,
                "page_size": page_size,
                "has_more": start + len(results) < total,
            }
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error

        forbidden = forbidden_fields_errors(data, ADDRESS_FORBIDDEN_FIELDS)
        if forbidden:
            return field_error_response(forbidden)
        unknown = unknown_fields_errors(
            data, set(ADDRESS_TEXT_FIELDS) | {"no_number"}
        )
        if unknown:
            return field_error_response(unknown)

        errors = {}
        errors.update(required_fields_errors(data, ADDRESS_REQUIRED_FIELDS))
        errors.update(string_fields_errors(data, set(ADDRESS_TEXT_FIELDS)))
        errors.update(boolean_fields_errors(data, {"no_number"}))
        if errors:
            return field_error_response(errors)

        values = {
            field: data.get(field, "")
            for field in ADDRESS_TEXT_FIELDS
        }
        values["no_number"] = data.get("no_number", False)
        try:
            address = create_address(self.user, **values)
        except ProfileNotFound:
            return error_response(
                409,
                "profile_required",
                "É necessário confirmar o cadastro comercial.",
            )
        except (ValidationError, ClientServiceError, DatabaseError) as exc:
            return _service_error_response(exc, address=True)
        return private_json({"address": serialize_address(address)}, status=201)


class AddressDetailView(ClientsAPIView):
    http_method_names = ["get", "patch"]

    def get(self, request, address_id):
        try:
            address = get_owned_address(self.user, address_id)
        except (ProfileNotFound, AddressNotFound) as exc:
            return _service_error_response(exc, address=True)
        except ClientServiceError as exc:
            return _service_error_response(exc, address=True)
        return private_json({"address": serialize_address(address)})

    def patch(self, request, address_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error

        forbidden = forbidden_fields_errors(data, ADDRESS_FORBIDDEN_FIELDS)
        if forbidden:
            return field_error_response(forbidden)
        unknown = unknown_fields_errors(
            data, set(ADDRESS_TEXT_FIELDS) | {"no_number"}
        )
        if unknown:
            return field_error_response(unknown)

        errors = {}
        errors.update(string_fields_errors(data, set(ADDRESS_TEXT_FIELDS)))
        errors.update(boolean_fields_errors(data, {"no_number"}))
        if errors:
            return field_error_response(errors)

        try:
            address = update_address(self.user, address_id, **data)
        except (ProfileNotFound, AddressNotFound) as exc:
            return _service_error_response(exc, address=True)
        except (ValidationError, ClientServiceError, DatabaseError) as exc:
            return _service_error_response(exc, address=True)
        return private_json({"address": serialize_address(address)})


class PostalCodeLookupView(ClientsAPIView):
    def get(self, request, postal_code):
        try:
            data = lookup_postal_code(postal_code, self.user.pk)
        except InvalidPostalCode:
            return field_error_response(
                {"postal_code": ["CEP deve ter 8 dígitos."]}
            )
        except PostalCodeNotFound:
            return error_response(
                404,
                "postal_code_not_found",
                "CEP não encontrado.",
            )
        except PostalCodeRateLimited as exc:
            response = error_response(
                429,
                "postal_lookup_rate_limited",
                "Muitas consultas de CEP. Aguarde um instante e tente novamente.",
            )
            response["Retry-After"] = str(exc.retry_after or 60)
            return response
        except PostalCodeUnavailable:
            return error_response(
                503,
                "postal_lookup_unavailable",
                "Consulta de CEP indisponível no momento.",
            )
        return private_json(data)


class PreCheckoutReviewView(ClientsAPIView):
    http_method_names = ["post"]

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error

        unknown = unknown_fields_errors(data, {"address_id"})
        if unknown:
            return field_error_response(unknown)
        missing = required_fields_errors(data, ("address_id",))
        if missing:
            return field_error_response(missing)

        address_id = data["address_id"]
        if (
            not isinstance(address_id, int)
            or isinstance(address_id, bool)
            or not 1 <= address_id <= 2**63 - 1
        ):
            return field_error_response(
                {"address_id": ["ID de endereço inválido."]}
            )

        try:
            review = review_checkout_selection(self.user, address_id)
        except ProfileNotFound:
            return error_response(
                409,
                "profile_required",
                "É necessário confirmar o cadastro comercial.",
            )
        except ProfileIncomplete as exc:
            return error_response(
                409,
                "profile_incomplete",
                "Complete os dados do comprador.",
                fields=_incomplete_fields(exc.fields),
            )
        except AddressIncomplete as exc:
            return error_response(
                409,
                "address_incomplete",
                "Complete o endereço escolhido.",
                fields=_incomplete_fields(exc.fields),
            )
        except AddressNotFound:
            return error_response(404, "not_found", "Endereço não encontrado.")
        except InactiveAccount:
            return error_response(
                403, "account_inactive", "Conta inativa."
            )
        except DatabaseError:
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir a operação.",
            )

        return private_json(
            {
                "ready": True,
                "profile": serialize_profile(review.profile),
                "address": serialize_address(review.address),
            }
        )


class ReadinessView(ClientsAPIView):
    def get(self, request):
        readiness = checkout_readiness(self.user)
        return private_json(
            {
                "ready": readiness.ready,
                "missing": list(readiness.missing),
            }
        )
