import uuid

from django.db import DatabaseError
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from accounts.admin_access import admin_user_or_error
from accounts.views import private_json

from .http import (
    error_response,
    field_error_response,
    parse_json_object,
    parse_pagination,
    parse_webhook_json,
    serialize_admin_attempt,
    serialize_admin_incident,
    serialize_attempt_detail,
    serialize_attempt_summary,
    serialize_operation_recovery,
    serialize_settings,
)
from orders.http import paginated_payload
from .models import PaymentAttempt, PaymentIncident
from .services import (
    PaymentConflict,
    PaymentNotFound,
    PaymentRateLimited,
    PaymentUnavailable,
    PaymentValidationError,
    create_payment_attempt,
    get_payment_settings,
    parse_and_store_webhook,
    public_payment_options,
    recover_payment_operation,
    refresh_attempt_for_owner,
    serialize_payment_config,
    update_payment_settings,
)
from .tasks import process_payment_webhook_event


def _authorized_user(request):
    from orders.views import _authorized_user as orders_authorized_user

    return orders_authorized_user(request)


def _parse_uuid(raw):
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError, AttributeError):
        return None


def _service_error(exc):
    if isinstance(exc, PaymentValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, PaymentNotFound):
        return error_response(
            404, "payment_not_found", "Pedido ou tentativa não encontrada."
        )
    if isinstance(exc, PaymentRateLimited):
        response = error_response(
            429,
            "payment_rate_limited",
            "Muitas tentativas de pagamento. Tente novamente em instantes.",
        )
        response["Retry-After"] = str(exc.retry_after)
        return response
    if isinstance(exc, PaymentUnavailable):
        return error_response(503, exc.code, exc.detail)
    if isinstance(exc, PaymentConflict):
        extra = {}
        if exc.attempt is not None:
            extra["attempt"] = serialize_attempt_summary(exc.attempt)
        if exc.options is not None:
            extra["options"] = exc.options
        response = error_response(409, exc.code, exc.detail, **extra)
        if exc.retry_after is not None:
            response["Retry-After"] = str(exc.retry_after)
        return response
    if isinstance(exc, DatabaseError):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    raise exc


def _method_not_allowed():
    return error_response(405, "method_not_allowed", "Método não permitido.")


def _authorized_dispatch(view, request, *args, **kwargs):
    user, error = _authorized_user(request)
    if error is not None:
        return error
    if request.method.lower() not in view.http_method_names:
        return _method_not_allowed()
    view.user = user
    return View.dispatch(view, request, *args, **kwargs)


def _admin_dispatch(view, request, *args, **kwargs):
    user, error = admin_user_or_error(request)
    if error is not None:
        return error
    if request.method.lower() not in view.http_method_names:
        return _method_not_allowed()
    view.user = user
    return View.dispatch(view, request, *args, **kwargs)


class PaymentConfigView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        return private_json(serialize_payment_config())


class OrderPaymentOptionsView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request, order_id):
        parsed = _parse_uuid(order_id)
        if parsed is None:
            return _service_error(PaymentNotFound())
        from orders.models import Order

        order = Order.objects.filter(pk=parsed, user_id=self.user.pk).first()
        if order is None:
            return _service_error(PaymentNotFound())
        return private_json({"options": public_payment_options(order)})


class OrderPaymentAttemptCreateView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def post(self, request, order_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        try:
            attempt, replayed = create_payment_attempt(
                self.user, order_id, data
            )
        except (
            PaymentValidationError,
            PaymentNotFound,
            PaymentConflict,
            PaymentUnavailable,
            PaymentRateLimited,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        return private_json(
            {
                "attempt": serialize_attempt_summary(attempt),
                "replayed": replayed,
            },
            status=200 if replayed else 201,
        )


class OrderPaymentAttemptDetailView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request, order_id, attempt_id):
        try:
            attempt, remote_data, sync_error = refresh_attempt_for_owner(
                self.user, order_id, attempt_id
            )
        except (PaymentNotFound, DatabaseError) as exc:
            return _service_error(exc)
        return private_json(
            {
                "attempt": serialize_attempt_detail(
                    attempt,
                    remote_data=remote_data,
                    sync_error=sync_error,
                )
            }
        )


class OrderPaymentOperationRecoveryView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request, order_id, operation_id):
        parsed_order = _parse_uuid(order_id)
        parsed_operation = _parse_uuid(operation_id)
        if parsed_order is None or parsed_operation is None:
            return _service_error(PaymentNotFound())
        try:
            outcome = recover_payment_operation(
                self.user, parsed_order, parsed_operation
            )
        except (
            PaymentNotFound,
            PaymentConflict,
            PaymentRateLimited,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        return private_json(
            {
                "recovery": serialize_operation_recovery(
                    parsed_order, parsed_operation, outcome
                )
            }
        )


class ManagementPaymentSettingsView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        return private_json(
            {"settings": serialize_settings(get_payment_settings())}
        )

    def patch(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        if "expected_version" not in data:
            return field_error_response(
                {"expected_version": ["Informe a versão atual."]}
            )
        expected_version = data.pop("expected_version")
        try:
            settings_obj = update_payment_settings(data, expected_version)
        except (PaymentValidationError, PaymentConflict) as exc:
            return _service_error(exc)
        return private_json({"settings": serialize_settings(settings_obj)})


class ManagementPaymentAttemptListView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return field_error_response(errors)
        attempts = PaymentAttempt.objects.all().order_by(
            "-created_at", "-pk"
        )
        status = request.GET.get("status", "").strip()
        if status:
            if status not in PaymentAttempt.Status.values:
                return field_error_response({"status": ["Status inválido."]})
            attempts = attempts.filter(status=status)
        return private_json(
            paginated_payload(
                attempts,
                page,
                page_size,
                serialize_admin_attempt,
            )
        )


class ManagementPaymentIncidentListView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return field_error_response(errors)
        incidents = PaymentIncident.objects.all().order_by(
            "-created_at", "-pk"
        )
        status = request.GET.get("status", "").strip()
        if status:
            if status not in PaymentIncident.Status.values:
                return field_error_response({"status": ["Status inválido."]})
            incidents = incidents.filter(status=status)
        return private_json(
            paginated_payload(
                incidents,
                page,
                page_size,
                serialize_admin_incident,
            )
        )


@method_decorator(csrf_exempt, name="dispatch")
class PaymentWebhookView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return _method_not_allowed()
        return View.dispatch(self, request, *args, **kwargs)

    def post(self, request):
        body, error = parse_webhook_json(request)
        if error is not None:
            return error
        headers = {
            "x-signature": request.headers.get("X-Signature", ""),
            "x-request-id": request.headers.get("X-Request-ID", ""),
        }
        query = request.GET.dict()
        try:
            event, created = parse_and_store_webhook(
                headers, query, body
            )
        except PermissionError:
            return error_response(
                401, "invalid_signature", "Assinatura inválida."
            )
        except PaymentValidationError as exc:
            return _service_error(exc)
        except PaymentUnavailable as exc:
            return _service_error(exc)
        if created:
            try:
                event.status = "queued"
                event.save(update_fields=["status"])
                process_payment_webhook_event.delay(str(event.pk))
            except Exception:
                event.status = "received"
                event.last_error_code = "queue_unavailable"
                event.save(update_fields=["status", "last_error_code"])
        return JsonResponse(
            {"received": True, "duplicate": not created},
            status=200,
        )
