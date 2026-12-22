from urllib.parse import urlencode

from django.conf import settings
from django.db import DatabaseError
from django.http import HttpResponseRedirect
from django.utils.cache import add_never_cache_headers
from django.views import View

from accounts.admin_access import admin_user_or_error
from accounts.views import private_json

from .http import (
    error_response,
    field_error_response,
    parse_json_object,
    serialize_box,
    serialize_melhor_envio_connection,
    serialize_melhor_envio_service,
    serialize_origin,
    serialize_settings,
)
from .melhor_envio_config import CALLBACK_RESULT_CODES, get_melhor_envio_runtime
from .selectors import current_shipping_origin, dispatch_box, dispatch_boxes
from .services import (
    MelhorEnvioDomainError,
    ShippingConflict,
    ShippingNotFound,
    ShippingValidationError,
    create_dispatch_box,
    disconnect_melhor_envio,
    get_melhor_envio_connection,
    get_shipping_settings,
    handle_melhor_envio_callback,
    list_melhor_envio_services,
    save_shipping_origin,
    start_melhor_envio_authorization,
    sync_melhor_envio_catalog,
    update_dispatch_box,
    update_melhor_envio_service,
    update_shipping_settings,
)


def _service_error(exc):
    if isinstance(exc, ShippingValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, ShippingNotFound):
        return error_response(
            404,
            "shipping_box_not_found",
            "Caixa de expedição não encontrada.",
        )
    if isinstance(exc, ShippingConflict):
        return error_response(409, exc.code, exc.detail)
    if isinstance(exc, MelhorEnvioDomainError):
        return error_response(exc.status, exc.code, exc.detail)
    if isinstance(exc, DatabaseError):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    raise exc


def _admin_dispatch(view, request, *args, **kwargs):
    user, error = admin_user_or_error(request)
    if error is not None:
        return error
    if request.method.lower() not in view.http_method_names:
        return error_response(
            405, "method_not_allowed", "Método não permitido."
        )
    view.user = user
    return View.dispatch(view, request, *args, **kwargs)


def _require_expected_version(data):
    if "expected_version" not in data:
        return None, field_error_response(
            {"expected_version": ["Informe a versão atual."]}
        )
    return data.pop("expected_version"), None


class ManagementShippingSettingsView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        return self._json()

    def patch(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        expected_version, error = _require_expected_version(data)
        if error is not None:
            return error
        try:
            update_shipping_settings(data, expected_version)
        except (ShippingValidationError, ShippingConflict) as exc:
            return _service_error(exc)
        return self._json()

    def _json(self):
        return private_json(
            {"settings": serialize_settings(get_shipping_settings())}
        )


class ManagementShippingOriginView(View):
    http_method_names = ["get", "put"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        origin = current_shipping_origin()
        return private_json(
            {"origin": serialize_origin(origin) if origin is not None else None}
        )

    def put(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        expected_version, error = _require_expected_version(data)
        if error is not None:
            return error
        try:
            origin = save_shipping_origin(data, expected_version)
        except (ShippingValidationError, ShippingConflict) as exc:
            return _service_error(exc)
        return private_json({"origin": serialize_origin(origin)})


class ManagementDispatchBoxListView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        boxes = list(dispatch_boxes())
        return private_json(
            {"boxes": [serialize_box(box) for box in boxes]}
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        try:
            box = create_dispatch_box(data)
        except ShippingValidationError as exc:
            return _service_error(exc)
        return private_json({"box": serialize_box(box)}, status=201)


class ManagementDispatchBoxDetailView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, box_id):
        box = dispatch_box(box_id)
        if box is None:
            return _service_error(ShippingNotFound())
        return private_json({"box": serialize_box(box)})

    def patch(self, request, box_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        expected_version, error = _require_expected_version(data)
        if error is not None:
            return error
        try:
            box = update_dispatch_box(box_id, data, expected_version)
        except (ShippingValidationError, ShippingNotFound, ShippingConflict) as exc:
            return _service_error(exc)
        return private_json({"box": serialize_box(box)})


def _parse_optional_empty_json(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    raw_length = str(request.META.get("CONTENT_LENGTH") or "").strip()
    if raw_length not in ("", "0"):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
        limit = getattr(settings, "SHIPPING_API_MAX_BODY_BYTES", 16384)
        if length < 0:
            return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
        if length > limit:
            return None, error_response(
                413, "payload_too_large", "Corpo da requisição muito grande."
            )
    if content_type in ("application/json",):
        data, error = parse_json_object(request)
        if error is not None:
            return None, error
        if data:
            return None, field_error_response(
                {"non_field_errors": ["Campo desconhecido."]}
            )
        return data, None
    if content_type in (
        "",
        "application/x-www-form-urlencoded",
        "multipart/form-data",
    ) or (content_type == "text/plain" and raw_length in ("", "0")):
        # WSGI servers report a missing Content-Type as text/plain.
        return {}, None
    return None, error_response(
        415,
        "unsupported_media_type",
        "Envie o corpo como application/json.",
    )


def _melhor_envio_connection_json(connection=None):
    runtime = get_melhor_envio_runtime()
    if connection is None:
        connection = get_melhor_envio_connection()
    return serialize_melhor_envio_connection(connection, runtime)


class ManagementMelhorEnvioConnectionView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        return private_json(
            {"connection": _melhor_envio_connection_json()}
        )


class ManagementMelhorEnvioAuthorizeView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request):
        _data, error = _parse_optional_empty_json(request)
        if error is not None:
            return error
        try:
            authorization_url = start_melhor_envio_authorization(
                self.user, request.session
            )
        except (ShippingValidationError, MelhorEnvioDomainError) as exc:
            return _service_error(exc)
        except DatabaseError:
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir a operação.",
            )
        return private_json({"authorization_url": authorization_url})


class ManagementMelhorEnvioCallbackView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        try:
            result = handle_melhor_envio_callback(
                self.user, request.session, request.GET
            )
        except DatabaseError:
            result = "provider_unavailable"
        if result not in CALLBACK_RESULT_CODES:
            result = "provider_unavailable"
        query = urlencode({"melhor_envio": result})
        response = HttpResponseRedirect(
            f"/management/shipping?{query}"
        )
        add_never_cache_headers(response)
        return response


class ManagementMelhorEnvioDisconnectView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        try:
            connection = disconnect_melhor_envio(data)
        except (ShippingValidationError, MelhorEnvioDomainError) as exc:
            return _service_error(exc)
        except DatabaseError:
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir a operação.",
            )
        return private_json(
            {"connection": _melhor_envio_connection_json(connection)}
        )


class ManagementMelhorEnvioSyncView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request):
        _data, error = _parse_optional_empty_json(request)
        if error is not None:
            return error
        try:
            sync_melhor_envio_catalog()
        except (ShippingValidationError, MelhorEnvioDomainError) as exc:
            return _service_error(exc)
        except DatabaseError:
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir a operação.",
            )
        services = list(list_melhor_envio_services())
        return private_json(
            {
                "connection": _melhor_envio_connection_json(),
                "services": [
                    serialize_melhor_envio_service(service)
                    for service in services
                ],
            }
        )


class ManagementMelhorEnvioServicesView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        services = list(list_melhor_envio_services())
        return private_json(
            {
                "services": [
                    serialize_melhor_envio_service(service)
                    for service in services
                ]
            }
        )


class ManagementMelhorEnvioServiceDetailView(View):
    http_method_names = ["patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def patch(self, request, service_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        allowed = {"is_enabled", "expected_version"}
        if set(data) - allowed:
            return field_error_response(
                {"non_field_errors": ["Campo desconhecido."]}
            )
        missing = allowed - set(data)
        if missing:
            return field_error_response(
                {field: ["Este campo é obrigatório."] for field in sorted(missing)}
            )
        try:
            service = update_melhor_envio_service(
                service_id,
                is_enabled=data["is_enabled"],
                expected_version=data["expected_version"],
            )
        except (ShippingValidationError, MelhorEnvioDomainError) as exc:
            return _service_error(exc)
        except DatabaseError:
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir a operação.",
            )
        return private_json(
            {"service": serialize_melhor_envio_service(service)}
        )
