import json

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.urls import reverse

from accounts.views import private_json
from listings.models import Listing

from .models import Order

UNKNOWN_MESSAGE = "Campo desconhecido."
KNOWN_FIELDS = frozenset(
    {
        "non_field_errors",
        "quote_id",
        "service_id",
        "operation_id",
        "page",
        "page_size",
        "status",
        "shipping",
        "created_from",
        "created_to",
        "invoice_key",
        "confirm",
    }
)


def _safe_fields(fields):
    safe = {}
    for field, messages in fields.items():
        key = field if field in KNOWN_FIELDS else "non_field_errors"
        bucket = safe.setdefault(key, [])
        for message in messages:
            if message not in bucket:
                bucket.append(message)
    return safe


def error_response(status, code, detail, fields=None, **extra):
    data = {"code": code, "detail": detail}
    if fields is not None:
        data["fields"] = _safe_fields(fields)
    data.update(extra)
    response = private_json(data, status=status)
    return response


def field_error_response(fields):
    return error_response(
        400, "validation_error", "Dados inválidos.", fields=fields
    )


def _payload_too_large():
    return error_response(
        413, "payload_too_large", "Corpo da requisição muito grande."
    )


def parse_json_object(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return None, error_response(
            415,
            "unsupported_media_type",
            "Envie o corpo como application/json.",
        )
    limit = getattr(settings, "ORDERS_API_MAX_BODY_BYTES", 16384)
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length < 0:
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length > limit:
            return None, _payload_too_large()
    try:
        body = request.body
    except RequestDataTooBig:
        return None, _payload_too_large()
    if len(body) > limit:
        return None, _payload_too_large()
    if not body:
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
    if not isinstance(data, dict):
        return None, error_response(
            400, "invalid_payload", "O corpo deve ser um objeto JSON."
        )
    return data, None


def parse_optional_json_object(request):
    limit = getattr(settings, "ORDERS_API_MAX_BODY_BYTES", 16384)
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length < 0:
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length > limit:
            return None, _payload_too_large()
    try:
        body = request.body
    except RequestDataTooBig:
        return None, _payload_too_large()
    if len(body) > limit:
        return None, _payload_too_large()
    if not body:
        return {}, None
    return parse_json_object(request)


def parse_pagination(request):
    raw_page = request.GET.get("page", "1")
    raw_size = request.GET.get("page_size", "20")
    try:
        page = int(raw_page)
        page_size = int(raw_size)
    except (TypeError, ValueError):
        return None, None, {
            "page": ["Use números inteiros para página e tamanho."]
        }
    if page < 1:
        return None, None, {"page": ["A página deve ser no mínimo 1."]}
    if not 1 <= page_size <= 100:
        return None, None, {"page_size": ["Use um tamanho entre 1 e 100."]}
    return page, page_size, None


def _iso(value):
    return value.isoformat() if value is not None else None


def _money(value):
    return format(value, ".2f")


def _status_label(status):
    return Order.Status(status).label


def serialize_order_summary(order, *, now=None, include_shipping_progress=False):
    from .services import effective_order_status

    status = effective_order_status(order, now=now)
    item_count = getattr(order, "item_count", None)
    if item_count is None:
        item_count = order.items.count()
    summary = {
        "order_id": str(order.pk),
        "status": status,
        "status_label": _status_label(status),
        "fulfillment_method": order.fulfillment_method,
        "subtotal": _money(order.subtotal),
        "shipping_amount": _money(order.shipping_amount),
        "total": _money(order.total),
        "item_count": item_count,
        "created_at": _iso(order.created_at),
        "reservation_expires_at": _iso(order.reservation_expires_at),
        "payment": _serialize_latest_payment(order),
    }
    if include_shipping_progress:
        from shipping.progress import serialize_shipping_progress

        summary["shipping_progress"] = serialize_shipping_progress(order)
    return summary


def _serialize_latest_payment(order):
    from payments.http import serialize_attempt_summary
    from payments.models import PaymentAttempt

    attempt = (
        PaymentAttempt.objects.filter(order_id=order.pk)
        .order_by("-created_at", "-pk")
        .first()
    )
    if attempt is None:
        return None
    return serialize_attempt_summary(attempt)


def serialize_order_detail(order, *, now=None, include_melhor_envio=False):
    from django.utils import timezone

    from .services import effective_order_deadline, effective_order_status

    now = now or timezone.now()
    status = effective_order_status(order, now=now)
    timeline = [{"type": "created", "at": _iso(order.created_at)}]
    if status == Order.Status.CANCELLED:
        timeline.append(
            {"type": "cancelled", "at": _iso(order.cancelled_at or now)}
        )
    elif status == Order.Status.EXPIRED:
        timeline.append(
            {
                "type": "expired",
                "at": _iso(order.expired_at or order.reservation_expires_at),
            }
        )
    elif status == Order.Status.PAID:
        timeline.append(
            {"type": "paid", "at": _iso(order.paid_at or order.updated_at)}
        )
    expired_at = (
        order.expired_at or order.reservation_expires_at
        if status == Order.Status.EXPIRED
        else order.expired_at
    )
    order_items = list(order.items.all())
    # shortcut: thumbnails follow current public images, snapshot them if history needs permanence.
    listings = Listing.objects.select_related("product__image", "image").in_bulk(
        item.listing_id for item in order_items
    )
    items = []
    for item in order_items:
        listing = listings.get(item.listing_id)
        image = None
        if listing is not None:
            if item.kind == "single" and item.variant_id and item.variant.image_id:
                asset = item.variant.image
                path = reverse(
                    "listings:variant_image", args=[listing.slug, item.variant_id]
                )
            else:
                asset = (
                    listing.image if item.kind == "kit"
                    else listing.product.image if listing.product_id else None
                )
                path = reverse("listings:product_image", args=[listing.slug])
            if asset is not None:
                image = {
                    "url": f"{path}?v={asset.pk}",
                    "width": asset.width,
                    "height": asset.height,
                }
        components = list(item.components.all())
        items.append(
            {
                "id": item.pk,
                "kind": item.kind,
                "listing_id": item.listing_id,
                "variant_id": item.variant_id,
                "name": item.name,
                "image": image,
                "sku": item.sku,
                "variant_label": item.variant_label,
                "quantity": item.quantity,
                "unit_price": _money(item.unit_price),
                "total_price": _money(item.total_price),
                "options": item.options,
                "physical": item.physical_snapshot,
                "components": [
                    {
                        "variant_id": component.variant_id,
                        "product_id": component.product_id,
                        "product_name": component.product_name,
                        "sku": component.sku,
                        "variant_label": component.variant_label,
                        "quantity": component.quantity,
                    }
                    for component in components
                ],
            }
        )
    detail = {
        "order_id": str(order.pk),
        "status": status,
        "status_label": _status_label(status),
        "fulfillment_method": order.fulfillment_method,
        "subtotal": _money(order.subtotal),
        "shipping_amount": _money(order.shipping_amount),
        "total": _money(order.total),
        "created_at": _iso(order.created_at),
        "updated_at": _iso(order.updated_at),
        "reservation_expires_at": _iso(order.reservation_expires_at),
        "effective_expires_at": _iso(effective_order_deadline(order)),
        "payment_review_required": bool(order.payment_review_required),
        "paid_at": _iso(order.paid_at),
        "expired_at": _iso(expired_at),
        "cancelled_at": _iso(order.cancelled_at),
        "payment": _serialize_latest_payment(order),
        "buyer": dict(order.buyer_snapshot),
        "delivery_address": dict(order.address_snapshot),
        "service": dict(order.service_snapshot),
        "items": items,
        "local_boxes": order.local_boxes_snapshot,
        "provider_packages": order.provider_packages_snapshot,
        "packages_link": order.packages_link_snapshot,
        "packing_algorithm_version": order.packing_algorithm_version,
        "packing_settings_version": order.packing_settings_version,
        "timeline": timeline,
    }
    if include_melhor_envio:
        from shipping.http import serialize_melhor_envio_order

        detail["melhor_envio"] = serialize_melhor_envio_order(order, now=now)
    return detail


def paginated_payload(queryset, page, page_size, serializer):
    from products.http import paginate

    count, pages, items = paginate(queryset, page, page_size)
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "results": [serializer(item) for item in items],
    }
