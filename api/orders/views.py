import json
import uuid
from datetime import date, datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.views import View

from accounts.admin_access import admin_user_or_error
from accounts.permissions import has_verified_primary_email
from accounts.views import private_json
from clients.services import (
    AddressIncomplete,
    AddressNotFound,
    InactiveAccount,
    ProfileIncomplete,
    ProfileNotFound,
)
from shipping.errors import (
    MelhorEnvioDomainError,
    ShippingConflict,
    ShippingValidationError,
)
from shipping.models import MelhorEnvioShipment
from shipping.progress import (
    SHIPPING_PROGRESS_FILTERS,
    filter_orders_by_shipping_progress,
)
from shipping.quote_services import serialize_quote_public

from .http import (
    error_response,
    field_error_response,
    paginated_payload,
    parse_optional_json_object,
    parse_json_object,
    parse_pagination,
    serialize_order_detail,
    serialize_order_summary,
)
from .models import Order
from .selectors import (
    admin_order_detail,
    order_list_queryset,
    owned_order_detail,
)
from .services import (
    OrderConflict,
    OrderNotFound,
    OrderValidationError,
    ShippingQuoteNotFound,
    cancel_order_by_id,
    cancel_owned_order,
    create_order,
)

User = get_user_model()


def _authorized_user(request):
    user = request.user
    if not user.is_authenticated:
        return None, error_response(
            401, "authentication_required", "Autenticação necessária."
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


def _service_error(exc):
    if isinstance(exc, OrderValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, ShippingValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, OrderNotFound):
        return error_response(
            404, "order_not_found", "Pedido não encontrado."
        )
    if isinstance(exc, ShippingQuoteNotFound):
        return error_response(
            404, "shipping_quote_not_found", "Cotação não encontrada."
        )
    if isinstance(exc, OrderConflict):
        extra = {}
        if exc.quote is not None:
            extra["quote"] = serialize_quote_public(exc.quote)
        response = error_response(
            409, exc.code, exc.detail, **extra
        )
        if exc.retry_after is not None:
            response["Retry-After"] = str(exc.retry_after)
        return response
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
        return error_response(
            404, "not_found", "Endereço não encontrado."
        )
    if isinstance(exc, InactiveAccount):
        return error_response(
            403, "account_inactive", "Conta inativa."
        )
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


def _parse_uuid(raw):
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError, AttributeError):
        return None


class OrderListCreateView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return field_error_response(errors)
        orders = (
            order_list_queryset()
            .filter(user_id=self.user.pk)
            .order_by("-created_at", "-pk")
        )
        now = timezone.now()
        return private_json(
            paginated_payload(
                orders,
                page,
                page_size,
                lambda order: serialize_order_summary(order, now=now),
            )
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        try:
            order, replayed = create_order(self.user, data)
        except (
            OrderValidationError,
            OrderConflict,
            OrderNotFound,
            ShippingQuoteNotFound,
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
            return _service_error(exc)
        order = owned_order_detail(self.user, order.pk)
        if order is None:
            return error_response(
                404, "order_not_found", "Pedido não encontrado."
            )
        return private_json(
            {
                "order": serialize_order_detail(order),
                "replayed": replayed,
            },
            status=200 if replayed else 201,
        )


class OrderDetailView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def get(self, request, order_id):
        parsed = _parse_uuid(order_id)
        order = (
            owned_order_detail(self.user, parsed) if parsed is not None else None
        )
        if order is None:
            return error_response(
                404, "order_not_found", "Pedido não encontrado."
            )
        return private_json({"order": serialize_order_detail(order)})


class OrderCancelView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _authorized_dispatch(self, request, *args, **kwargs)

    def post(self, request, order_id):
        data, error = parse_optional_json_object(request)
        if error is not None:
            return error
        if data:
            return field_error_response(
                {"non_field_errors": ["Campo desconhecido."]}
            )
        try:
            order, _changed = cancel_owned_order(self.user, order_id)
        except (
            OrderNotFound,
            OrderConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        order = owned_order_detail(self.user, order.pk)
        if order is None:
            return error_response(
                404, "order_not_found", "Pedido não encontrado."
            )
        return private_json({"order": serialize_order_detail(order)})


class ManagementOrderListView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return field_error_response(errors)
        now = timezone.now()
        orders = order_list_queryset().order_by("-created_at", "-pk")
        status = request.GET.get("status", "").strip()
        if status and status not in Order.Status.values:
            return field_error_response({"status": ["Status inválido."]})
        shipping = request.GET.get("shipping", "").strip()
        if shipping and shipping not in SHIPPING_PROGRESS_FILTERS:
            return field_error_response(
                {"shipping": ["Andamento de envio inválido."]}
            )
        if status == Order.Status.EXPIRED:
            orders = orders.filter(
                Q(status=Order.Status.EXPIRED)
                | Q(
                    status=Order.Status.AWAITING_PAYMENT,
                    payment_review_required=False,
                    payment_hold_until__isnull=True,
                    reservation_expires_at__lte=now,
                )
                | Q(
                    status=Order.Status.AWAITING_PAYMENT,
                    payment_review_required=False,
                    payment_hold_until__lte=now,
                )
            )
        elif status == Order.Status.AWAITING_PAYMENT:
            orders = orders.filter(
                Q(status=Order.Status.AWAITING_PAYMENT),
                Q(payment_review_required=True)
                | Q(
                    payment_hold_until__isnull=True,
                    reservation_expires_at__gt=now,
                )
                | Q(payment_hold_until__gt=now),
            )
        elif status:
            orders = orders.filter(status=status)

        date_errors = {}
        raw_from = (
            request.GET.get("created_from")
            or request.GET.get("date_from")
            or request.GET.get("from")
            or ""
        )
        raw_to = (
            request.GET.get("created_to")
            or request.GET.get("date_to")
            or request.GET.get("to")
            or ""
        )
        parsed_from = self._parse_date(
            raw_from, "created_from", date_errors
        )
        parsed_to = self._parse_date(
            raw_to, "created_to", date_errors
        )
        if date_errors:
            return field_error_response(date_errors)
        if parsed_from is not None:
            orders = orders.filter(
                created_at__gte=self._day_start(parsed_from)
            )
        if parsed_to is not None:
            orders = orders.filter(
                created_at__lt=self._day_start(parsed_to + timedelta(days=1))
            )
        if shipping:
            orders = filter_orders_by_shipping_progress(orders, shipping)
        orders = orders.prefetch_related(
            Prefetch(
                "melhor_envio_shipments",
                queryset=MelhorEnvioShipment.objects.order_by(
                    "attempt", "volume_index"
                ),
            )
        )
        return private_json(
            paginated_payload(
                orders,
                page,
                page_size,
                lambda order: serialize_order_summary(
                    order, now=now, include_shipping_progress=True
                ),
            )
        )

    @staticmethod
    def _parse_date(raw, field, errors):
        text = (raw or "").strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text)
        except ValueError:
            errors[field] = ["Use uma data no formato YYYY-MM-DD."]
            return None

    @staticmethod
    def _day_start(day):
        value = datetime.combine(day, time.min)
        if timezone.is_naive(value):
            value = timezone.make_aware(value, timezone.get_current_timezone())
        return value


class ManagementOrderDetailView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, order_id):
        parsed = _parse_uuid(order_id)
        order = admin_order_detail(parsed) if parsed is not None else None
        if order is None:
            return error_response(
                404, "order_not_found", "Pedido não encontrado."
            )
        return private_json(
            {"order": serialize_order_detail(order, include_melhor_envio=True)}
        )


class ManagementOrderCancelView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, order_id):
        data, error = parse_optional_json_object(request)
        if error is not None:
            return error
        if data:
            return field_error_response(
                {"non_field_errors": ["Campo desconhecido."]}
            )
        try:
            order, _changed = cancel_order_by_id(order_id)
        except (OrderNotFound, OrderConflict, DatabaseError) as exc:
            return _service_error(exc)
        order = admin_order_detail(order.pk)
        if order is None:
            return error_response(
                404, "order_not_found", "Pedido não encontrado."
            )
        return private_json(
            {"order": serialize_order_detail(order, include_melhor_envio=True)}
        )
