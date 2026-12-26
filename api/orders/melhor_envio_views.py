from django.db import DatabaseError
from django.views import View

from accounts.views import private_json
from shipping import fulfillment_services
from shipping.errors import (
    MelhorEnvioDomainError,
    ShippingConflict,
    ShippingValidationError,
)

from .http import (
    error_response,
    field_error_response,
    parse_json_object,
    parse_optional_json_object,
    serialize_order_detail,
)
from .selectors import admin_order_detail
from .services import OrderConflict, OrderNotFound
from .views import _admin_dispatch, _service_error

UNKNOWN_FIELD = {"non_field_errors": ["Campo desconhecido."]}
INVALID_INVOICE_KEY = {
    "invoice_key": ["Informe uma chave de NF-e com 44 dígitos."]
}


def _parse_cart(request):
    data, error = parse_json_object(request)
    if error is not None:
        return None, error
    if set(data) - {"invoice_key"}:
        return None, field_error_response(UNKNOWN_FIELD)
    raw = data.get("invoice_key", "")
    if not isinstance(raw, str):
        return None, field_error_response(INVALID_INVOICE_KEY)
    try:
        return fulfillment_services.validate_invoice_key(raw), None
    except ShippingValidationError as exc:
        return None, _service_error(exc)


def _parse_confirm(request, message):
    data, error = parse_json_object(request)
    if error is not None:
        return error
    if set(data) - {"confirm"}:
        return field_error_response(UNKNOWN_FIELD)
    if data.get("confirm") is not True:
        return field_error_response({"confirm": [message]})
    return None


def _parse_empty(request):
    data, error = parse_optional_json_object(request)
    if error is not None:
        return error
    if data:
        return field_error_response(UNKNOWN_FIELD)
    return None


class _MelhorEnvioActionView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def _execute(self, action):
        try:
            order = action()
        except (
            OrderNotFound,
            OrderConflict,
            ShippingValidationError,
            ShippingConflict,
            MelhorEnvioDomainError,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        order = admin_order_detail(order.pk)
        if order is None:
            return error_response(
                404, "order_not_found", "Pedido não encontrado."
            )
        return private_json(
            {
                "order": serialize_order_detail(
                    order, include_melhor_envio=True
                )
            }
        )


class ManagementOrderMelhorEnvioCartView(_MelhorEnvioActionView):
    def post(self, request, order_id):
        invoice_key, error = _parse_cart(request)
        if error is not None:
            return error
        return self._execute(
            lambda: fulfillment_services.add_order_to_cart(
                order_id, invoice_key=invoice_key
            )
        )


class ManagementOrderMelhorEnvioDiscardUncertainView(_MelhorEnvioActionView):
    def post(self, request, order_id):
        error = _parse_confirm(
            request, "Confirme o descarte do carrinho incerto."
        )
        if error is not None:
            return error
        return self._execute(
            lambda: fulfillment_services.discard_uncertain_cart(
                order_id, confirm=True
            )
        )


class ManagementOrderMelhorEnvioPurchaseView(_MelhorEnvioActionView):
    def post(self, request, order_id):
        error = _parse_confirm(request, "Confirme a compra do frete.")
        if error is not None:
            return error
        return self._execute(
            lambda: fulfillment_services.purchase_order_shipments(
                order_id, confirm=True
            )
        )


class ManagementOrderMelhorEnvioGenerateView(_MelhorEnvioActionView):
    def post(self, request, order_id):
        error = _parse_empty(request)
        if error is not None:
            return error
        return self._execute(
            lambda: fulfillment_services.generate_order_labels(order_id)
        )


class ManagementOrderMelhorEnvioPrintView(_MelhorEnvioActionView):
    def post(self, request, order_id):
        error = _parse_empty(request)
        if error is not None:
            return error
        try:
            url = fulfillment_services.print_order_labels(order_id)
        except (
            OrderNotFound,
            OrderConflict,
            ShippingValidationError,
            ShippingConflict,
            MelhorEnvioDomainError,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        return private_json({"url": url})


class ManagementOrderMelhorEnvioSyncView(_MelhorEnvioActionView):
    def post(self, request, order_id):
        error = _parse_empty(request)
        if error is not None:
            return error
        return self._execute(
            lambda: fulfillment_services.sync_order_shipments(order_id)
        )
