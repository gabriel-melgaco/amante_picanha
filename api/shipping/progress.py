"""Read-only shipping progress for the admin order list.

Never queries Melhor Envio and never writes shipment rows, including stale
cart leases, so reading the list has no side effects.
"""

from django.db.models import Exists, F, Max, OuterRef, Q, Subquery

from .models import MelhorEnvioShipment

SHIPPING_PROGRESS_LABELS = {
    "not_paid": "Pagamento não confirmado",
    "not_started": "Não iniciado",
    "cart": "No carrinho",
    "purchased": "Frete comprado",
    "label_generated": "Etiqueta gerada — ainda não enviado",
    "partially_posted": "Parcialmente enviado",
    "posted": "Enviado",
    "delivered": "Entregue",
    "attention": "Atenção no envio",
    "review": "Revisar envio",
}
SHIPPING_PROGRESS_FILTERS = frozenset(
    (*SHIPPING_PROGRESS_LABELS, "not_shipped")
)
REVIEW_ALERT = "Histórico de envio contraditório."

_EXCLUDED_STATUSES = ("cancelled", "expired")
_CART_STATUSES = ("cart_preparing", "pending")
_PURCHASED_STATUSES = ("released",)
_LABEL_STATUSES = ("generated", "received")
_POSTED_STATUSES = ("posted", "delivered")
_ALERT_LABELS = {
    "cart_failed": "Falha no carrinho",
    "cart_uncertain": "Carrinho incerto",
    "purchase_uncertain": "Compra incerta",
    "generate_uncertain": "Geração incerta",
    "undelivered": "Não entregue",
    "paused": "Envio pausado",
    "suspended": "Envio suspenso",
}
_ALERT_ORDER = tuple(_ALERT_LABELS)
_NORMAL_STATUSES = (
    *_CART_STATUSES,
    *_PURCHASED_STATUSES,
    *_LABEL_STATUSES,
    *_POSTED_STATUSES,
)
_PRE_POST_STATUSES = (
    *_CART_STATUSES[:-1],
    "cart_failed",
    "cart_uncertain",
    "pending",
    "purchase_uncertain",
    *_PURCHASED_STATUSES,
    "generate_uncertain",
    *_LABEL_STATUSES,
    "cancelled",
    "expired",
)


def _progress(stage, alert=""):
    return {
        "stage": stage,
        "label": SHIPPING_PROGRESS_LABELS[stage],
        "alert": alert,
    }


def _contradictory(shipment):
    status = shipment.status
    posted_at = getattr(shipment, "posted_at", None)
    delivered_at = getattr(shipment, "delivered_at", None)
    if status in _PRE_POST_STATUSES and (posted_at or delivered_at):
        return True
    if status == "posted" and delivered_at:
        return True
    if posted_at and delivered_at and delivered_at < posted_at:
        return True
    return False


def classify_shipping_progress(order, shipments):
    """Classify the current attempt of persisted shipments, read-only."""
    if getattr(order, "status", None) != "paid":
        return _progress("not_paid")
    shipments = list(shipments or [])
    if not shipments:
        return _progress("not_started")
    attempt = max(shipment.attempt for shipment in shipments)
    current = [
        shipment for shipment in shipments if shipment.attempt == attempt
    ]
    if any(_contradictory(shipment) for shipment in current):
        return _progress("review", REVIEW_ALERT)
    eligible = [
        shipment
        for shipment in current
        if shipment.status not in _EXCLUDED_STATUSES
    ]
    if not eligible:
        if current and all(shipment.status == "expired" for shipment in current):
            return _progress("attention", "Envio expirado")
        return _progress("attention", "Envio cancelado")

    statuses = [shipment.status for shipment in eligible]
    alerts = [status for status in _ALERT_ORDER if status in statuses]
    alert = _ALERT_LABELS[alerts[0]] if alerts else ""
    normal = [status for status in statuses if status not in _ALERT_LABELS]
    if not normal:
        return _progress("attention", alert or "Verifique o envio no detalhe.")
    if not alerts and all(status == "delivered" for status in normal):
        return _progress("delivered")
    if not alerts and all(status in _POSTED_STATUSES for status in normal):
        return _progress("posted")
    if any(status in _POSTED_STATUSES for status in normal):
        return _progress("partially_posted", alert)
    if any(status in _CART_STATUSES for status in normal):
        return _progress("cart", alert)
    if any(status in _PURCHASED_STATUSES for status in normal):
        return _progress("purchased", alert)
    if any(status in _LABEL_STATUSES for status in normal):
        return _progress("label_generated", alert)
    return _progress("attention", alert or "Verifique o envio no detalhe.")


def serialize_shipping_progress(order):
    return classify_shipping_progress(order, order.melhor_envio_shipments.all())


def annotate_shipping_attempt(queryset):
    latest_attempt = (
        MelhorEnvioShipment.objects.filter(order_id=OuterRef("pk"))
        .order_by()
        .values("order_id")
        .annotate(latest=Max("attempt"))
        .values("latest")[:1]
    )
    return queryset.annotate(_shipping_attempt=latest_attempt)


def _active_shipments():
    return MelhorEnvioShipment.objects.filter(
        order_id=OuterRef("pk"),
        attempt=OuterRef("_shipping_attempt"),
    )


def _eligible_shipments():
    return _active_shipments().exclude(status__in=_EXCLUDED_STATUSES)


def _exists_active():
    return Q(Exists(_active_shipments()))


def _exists_eligible():
    return Q(Exists(_eligible_shipments()))


def _exists_eligible_where(**filters):
    return Q(Exists(_eligible_shipments().filter(**filters)))


def _exists_eligible_statuses(statuses):
    return _exists_eligible_where(status__in=statuses)


def _no_contradiction():
    contradiction = (
        Q(status__in=_PRE_POST_STATUSES, posted_at__isnull=False)
        | Q(status__in=_PRE_POST_STATUSES, delivered_at__isnull=False)
        | Q(status="posted", delivered_at__isnull=False)
        | (
            Q(posted_at__isnull=False, delivered_at__isnull=False)
            & Q(delivered_at__lt=F("posted_at"))
        )
    )
    return ~Q(Exists(_active_shipments().filter(contradiction)))


def _paid():
    return Q(status="paid")


def _no_posted_evidence():
    return ~_exists_eligible_statuses(_POSTED_STATUSES)


def _delivered_query():
    return (
        _paid()
        & _no_contradiction()
        & _exists_eligible()
        & ~Q(Exists(_eligible_shipments().exclude(status="delivered")))
    )


def _posted_query():
    return (
        _paid()
        & _no_contradiction()
        & _exists_eligible()
        & ~Q(Exists(_eligible_shipments().exclude(status__in=_POSTED_STATUSES)))
        & Q(Exists(_eligible_shipments().exclude(status="delivered")))
    )


def _stage_query(stage):
    if stage == "not_paid":
        return ~_paid()
    if stage == "not_started":
        return _paid() & ~_exists_active()
    if stage == "delivered":
        return _delivered_query()
    if stage == "posted":
        return _posted_query()
    if stage == "partially_posted":
        return (
            _paid()
            & _no_contradiction()
            & _exists_eligible_statuses(_POSTED_STATUSES)
            & Q(
                Exists(
                    _eligible_shipments().exclude(status__in=_POSTED_STATUSES)
                )
            )
        )
    if stage == "cart":
        return (
            _paid()
            & _no_contradiction()
            & _no_posted_evidence()
            & _exists_eligible_statuses(_CART_STATUSES)
        )
    if stage == "purchased":
        return (
            _paid()
            & _no_contradiction()
            & _no_posted_evidence()
            & ~_exists_eligible_statuses(_CART_STATUSES)
            & _exists_eligible_statuses(_PURCHASED_STATUSES)
        )
    if stage == "label_generated":
        return (
            _paid()
            & _no_contradiction()
            & _no_posted_evidence()
            & ~_exists_eligible_statuses(_CART_STATUSES)
            & ~_exists_eligible_statuses(_PURCHASED_STATUSES)
            & _exists_eligible_statuses(_LABEL_STATUSES)
        )
    if stage == "attention":
        return (
            _paid()
            & _no_contradiction()
            & (
                (
                    _exists_eligible()
                    & ~_exists_eligible_statuses(_NORMAL_STATUSES)
                )
                | (~_exists_eligible() & _exists_active())
            )
        )
    if stage == "review":
        return _paid() & ~_no_contradiction()
    raise ValueError(f"unknown shipping progress filter: {stage}")


def filter_orders_by_shipping_progress(queryset, value):
    if value not in SHIPPING_PROGRESS_FILTERS:
        raise ValueError(f"unknown shipping progress filter: {value}")
    queryset = annotate_shipping_attempt(queryset)
    if value == "not_shipped":
        return queryset.filter(
            _paid() & ~(_delivered_query() | _posted_query())
        )
    return queryset.filter(_stage_query(value))
