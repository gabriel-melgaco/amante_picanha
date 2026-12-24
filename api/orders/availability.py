from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone

from .models import CommercialLimitReservation, Order, StockReservation


def _blocking_attempts(now):
    from payments.models import PaymentAttempt

    return PaymentAttempt.objects.filter(
        order_id=OuterRef("order_id"),
    ).filter(
        Q(
            status__in=(
                PaymentAttempt.Status.PENDING,
                PaymentAttempt.Status.ACTION_REQUIRED,
                PaymentAttempt.Status.UNCERTAIN,
            )
        )
        | Q(
            status=PaymentAttempt.Status.PREPARING,
            preparing_until__gt=now,
        )
    )


def _active_order_holds(now):
    blocking = Exists(_blocking_attempts(now))
    return (
        Q(order__payment_review_required=True)
        | blocking
        | Q(
            expires_at__gt=now,
            order__reservation_expires_at__gt=now,
        )
        | Q(
            expires_at__gt=now,
            order__payment_hold_until__gt=now,
        )
    )


def _active_stock_reservations(now):
    return StockReservation.objects.filter(
        status=StockReservation.Status.ACTIVE,
        order__status=Order.Status.AWAITING_PAYMENT,
    ).filter(_active_order_holds(now))


def _active_commercial_reservations(now):
    return CommercialLimitReservation.objects.filter(
        status=CommercialLimitReservation.Status.ACTIVE,
        order__status=Order.Status.AWAITING_PAYMENT,
    ).filter(_active_order_holds(now))


def reserved_stock_by_variant(variant_ids, now=None):
    ids = list({variant_id for variant_id in variant_ids if variant_id})
    if not ids:
        return {}
    now = now or timezone.now()
    rows = (
        _active_stock_reservations(now)
        .filter(variant_id__in=ids)
        .values("variant_id")
        .annotate(total=Sum("quantity"))
    )
    return {row["variant_id"]: row["total"] or 0 for row in rows}


def reserved_commercial_by_listing_variant(listing_variant_ids, now=None):
    ids = list({listing_variant_id for listing_variant_id in listing_variant_ids if listing_variant_id})
    if not ids:
        return {}
    now = now or timezone.now()
    active = {
        row["listing_variant_id"]: row["total"] or 0
        for row in (
            _active_commercial_reservations(now)
            .filter(listing_variant_id__in=ids)
            .values("listing_variant_id")
            .annotate(total=Sum("quantity"))
        )
    }
    consumed = {
        row["listing_variant_id"]: row["total"] or 0
        for row in (
            CommercialLimitReservation.objects.filter(
                status=CommercialLimitReservation.Status.CONSUMED,
                listing_variant_id__in=ids,
            )
            .values("listing_variant_id")
            .annotate(total=Sum("quantity"))
        )
    }
    return {
        listing_variant_id: active.get(listing_variant_id, 0)
        + consumed.get(listing_variant_id, 0)
        for listing_variant_id in ids
    }


def reserved_stock_for_variant(variant_id, now=None):
    return reserved_stock_by_variant([variant_id], now=now).get(variant_id, 0)


def reserved_commercial_for_listing_variant(listing_variant_id, now=None):
    return reserved_commercial_by_listing_variant(
        [listing_variant_id], now=now
    ).get(listing_variant_id, 0)


def free_stock_for_variant(variant, reserved_stock=None, *, now=None):
    if reserved_stock is None:
        reserved = reserved_stock_for_variant(variant.pk, now=now)
    else:
        reserved = reserved_stock.get(variant.pk, 0)
    return variant.stock_quantity - reserved


def free_commercial_limit(
    entry, reserved_commercial=None, *, now=None
):
    if entry.commercial_limit is None:
        return None
    if reserved_commercial is None:
        reserved = reserved_commercial_for_listing_variant(entry.pk, now=now)
    else:
        reserved = reserved_commercial.get(entry.pk, 0)
    return entry.commercial_limit - reserved
