from django.db import DatabaseError
from django.views import View

from accounts.admin_access import admin_user_or_error
from accounts.views import private_json

from .http import (
    error_response,
    field_error_response,
    parse_json_object,
    serialize_box,
    serialize_origin,
    serialize_settings,
)
from .selectors import current_shipping_origin, dispatch_box, dispatch_boxes
from .services import (
    ShippingConflict,
    ShippingNotFound,
    ShippingValidationError,
    create_dispatch_box,
    get_shipping_settings,
    save_shipping_origin,
    update_dispatch_box,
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
