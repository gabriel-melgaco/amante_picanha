import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path

from anymail.message import attach_inline_image
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template import Context
from django.template.loader import get_template, render_to_string
from django.utils import timezone

from .models import OrderEmailNotification

logger = logging.getLogger(__name__)

MAX_DELIVERY_ATTEMPTS = 5
LOGO_PATH = (
    Path(__file__).resolve().parent / "assets" / "amante-picanha-logo-red.png"
)

TEMPLATE_PREFIXES = {
    OrderEmailNotification.Kind.CREATED: "orders/email/order_created",
    OrderEmailNotification.Kind.PAID: "orders/email/order_paid",
    OrderEmailNotification.Kind.POSTED: "orders/email/order_posted",
    OrderEmailNotification.Kind.DELIVERED: "orders/email/order_delivered",
}


class OrderEmailDeliveryError(Exception):
    pass


def _format_brl(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return ""
    formatted = f"{amount:,.2f}"
    return "R$ " + formatted.translate(str.maketrans({",": ".", ".": ","}))


def _format_datetime(value):
    if value is None:
        return ""
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    return timezone.localtime(value).strftime("%d/%m/%Y às %H:%M")


def _buyer_name(order):
    snapshot = order.buyer_snapshot if isinstance(order.buyer_snapshot, dict) else {}
    for field in ("full_name", "legal_name", "trade_name", "responsible_name"):
        value = snapshot.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _delivery_context(notification):
    from payments.models import PaymentAttempt
    from shipping.fulfillment_services import (
        _safe_tracking_url,
        refreshed_active_attempt,
    )

    from .services import effective_order_deadline

    order = notification.order
    payment = (
        PaymentAttempt.objects.filter(order=order, status=PaymentAttempt.Status.APPROVED)
        .order_by("-approved_at")
        .first()
        if notification.kind == OrderEmailNotification.Kind.PAID
        else None
    )
    items = [
        {
            "name": item.name,
            "variant_label": item.variant_label,
            "quantity": item.quantity,
            "total_price": _format_brl(item.total_price),
        }
        for item in order.items.all()
    ]
    _attempt, shipments = refreshed_active_attempt(order)
    active = [
        shipment
        for shipment in shipments
        if shipment.status not in ("cancelled", "expired", "cart_failed")
    ]
    tracking_code = next(
        (
            shipment.tracking_code.strip()
            for shipment in active
            if shipment.tracking_code.strip()
        ),
        "",
    )
    tracking_url = next(
        (
            safe_url
            for shipment in active
            if (safe_url := _safe_tracking_url(shipment.tracking_url))
        ),
        "",
    )
    posted_dates = [
        shipment.posted_at for shipment in active if shipment.posted_at
    ]
    delivered_dates = [
        shipment.delivered_at
        for shipment in active
        if shipment.delivered_at
    ]
    base_url = settings.ACCOUNTS_FRONTEND_BASE_URL.rstrip("/")
    return {
        "order_id": str(order.pk),
        "buyer_name": _buyer_name(order),
        "items": items,
        "subtotal": _format_brl(order.subtotal),
        "shipping_amount": _format_brl(order.shipping_amount),
        "total": _format_brl(payment.total_amount if payment else order.total),
        "payment_adjustment_label": (
            "Desconto Pix" if payment and payment.method == PaymentAttempt.Method.PIX
            and payment.surcharge_amount < 0
            else "Acréscimo da loja" if payment and payment.surcharge_amount > 0
            else ""
        ),
        "payment_adjustment": _format_brl(abs(payment.surcharge_amount)) if payment else "",
        "order_url": f"{base_url}/account/orders/{order.pk}",
        "payment_deadline": _format_datetime(effective_order_deadline(order)),
        "paid_at": _format_datetime(order.paid_at or timezone.now()),
        "tracking_code": tracking_code,
        "tracking_url": tracking_url,
        "posted_at": _format_datetime(
            max(posted_dates) if posted_dates else None
        ),
        "delivered_at": _format_datetime(
            max(delivered_dates) if delivered_dates else None
        ),
    }


def _build_message(notification, context, recipient):
    prefix = TEMPLATE_PREFIXES.get(notification.kind)
    if prefix is None:
        raise ValueError("Unsupported order email kind.")
    subject = " ".join(
        render_to_string(f"{prefix}_subject.txt", context).split()
    )
    text_body = get_template(f"{prefix}_message.txt").template.render(
        Context(context, autoescape=False)
    )
    message = EmailMultiAlternatives(
        subject,
        text_body,
        settings.DEFAULT_FROM_EMAIL,
        [recipient],
    )
    logo_cid = attach_inline_image(
        message,
        LOGO_PATH.read_bytes(),
        filename=LOGO_PATH.name,
    )
    html_body = render_to_string(
        f"{prefix}_message.html", {**context, "logo_cid": logo_cid}
    )
    message.attach_alternative(html_body, "text/html")
    return message


def deliver_order_email(notification_id):
    failure = None
    delivered = False
    with transaction.atomic():
        notification = (
            OrderEmailNotification.objects.select_for_update(skip_locked=True)
            .select_related("order", "order__user")
            .filter(pk=notification_id)
            .first()
        )
        if (
            notification is None
            or notification.status != OrderEmailNotification.Status.PENDING
        ):
            return False
        try:
            recipient = (notification.order.user.email or "").strip()
            if not recipient:
                raise ValueError("missing recipient")
            context = _delivery_context(notification)
            message = _build_message(notification, context, recipient)
            message.send(fail_silently=False)
        except Exception as exc:
            notification.attempts += 1
            notification.last_error_code = "delivery_failed"
            if notification.attempts >= MAX_DELIVERY_ATTEMPTS:
                notification.status = OrderEmailNotification.Status.FAILED
            notification.save(
                update_fields=[
                    "attempts",
                    "last_error_code",
                    "status",
                    "updated_at",
                ]
            )
            logger.warning(
                "order_email_delivery_failed",
                extra={
                    "notification_id": notification.pk,
                    "kind": notification.kind,
                },
            )
            failure = exc
        else:
            notification.status = OrderEmailNotification.Status.SENT
            notification.sent_at = timezone.now()
            notification.save(
                update_fields=["status", "sent_at", "updated_at"]
            )
            delivered = True
    if failure is not None:
        raise OrderEmailDeliveryError("order email delivery failed") from failure
    return delivered


def enqueue_order_email(notification_id):
    from .tasks import send_order_email

    try:
        send_order_email.delay(notification_id)
    except Exception:
        logger.warning(
            "order_email_enqueue_failed",
            extra={"notification_id": notification_id},
        )
        return False
    return True


def queue_order_email(order, kind):
    notification, created = OrderEmailNotification.objects.get_or_create(
        order=order, kind=kind
    )
    if created:
        transaction.on_commit(
            lambda notification_id=notification.pk: enqueue_order_email(
                notification_id
            )
        )
    return notification


def dispatch_pending_order_emails(limit=100):
    notification_ids = list(
        OrderEmailNotification.objects.filter(
            status=OrderEmailNotification.Status.PENDING
        )
        .order_by("created_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    queued = sum(
        1
        for notification_id in notification_ids
        if enqueue_order_email(notification_id)
    )
    return {"pending": len(notification_ids), "queued": queued}
