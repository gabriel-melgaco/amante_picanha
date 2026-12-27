"""Read-only dashboard aggregations over the complete commercial base."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from orders.models import Order
from payments.models import PaymentAttempt, PaymentIncident
from shipping.progress import filter_orders_by_shipping_progress

from .audience import SAO_PAULO, local_day
from .models import DailyAudience

PERIOD_KEYS = ("today", "7d", "30d", "custom")
MAX_CUSTOM_RANGE_DAYS = 180
SHIPPING_STAGES = (
    "not_started",
    "cart",
    "purchased",
    "label_generated",
    "partially_posted",
    "posted",
    "delivered",
    "attention",
    "review",
)
SHIPPED_STAGES = frozenset({"posted", "delivered"})
BLOCKING_PAYMENT_STATUSES = (
    PaymentAttempt.Status.PREPARING,
    PaymentAttempt.Status.PENDING,
    PaymentAttempt.Status.ACTION_REQUIRED,
    PaymentAttempt.Status.UNCERTAIN,
)
MONEY_QUANT = Decimal("0.01")


def site_environment():
    value = str(getattr(settings, "SITE_ENVIRONMENT", "sandbox")).strip().lower()
    if value not in ("sandbox", "production"):
        return "sandbox"
    return value


def _money(value):
    amount = Decimal(value or "0")
    return format(amount.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP), ".2f")


def _parse_date(raw, field, errors):
    text = (raw or "").strip() if isinstance(raw, str) else ""
    if not text:
        errors[field] = ["Informe uma data no formato YYYY-MM-DD."]
        return None
    try:
        if len(text) != 10:
            raise ValueError
        return date.fromisoformat(text)
    except ValueError:
        errors[field] = ["Use uma data no formato YYYY-MM-DD."]
        return None


def resolve_period(period, start_raw, end_raw, *, today=None):
    today = today or local_day()
    key = period.strip() if isinstance(period, str) else ""
    if not key:
        key = "7d"
    if key not in PERIOD_KEYS:
        return None, {
            "period": ["Use today, 7d, 30d ou custom."],
        }
    if key == "today":
        start = end = today
    elif key == "7d":
        end = today
        start = today - timedelta(days=6)
    elif key == "30d":
        end = today
        start = today - timedelta(days=29)
    else:
        errors = {}
        start = _parse_date(start_raw, "from", errors)
        end = _parse_date(end_raw, "to", errors)
        if errors:
            return None, errors
        if start > end:
            return None, {"to": ["A data final deve ser igual ou posterior à inicial."]}
        if (end - start).days + 1 > MAX_CUSTOM_RANGE_DAYS:
            return None, {
                "to": [f"O intervalo máximo é de {MAX_CUSTOM_RANGE_DAYS} dias."],
            }
    return {
        "key": key,
        "start": start,
        "end": end,
        "days": (end - start).days + 1,
    }, {}


def _bounds(start, end):
    start_dt = datetime.combine(start, time.min, tzinfo=SAO_PAULO)
    end_dt = datetime.combine(end + timedelta(days=1), time.min, tzinfo=SAO_PAULO)
    return start_dt, end_dt


def _day_series(start, end):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def build_dashboard(start, end, period_key, *, now=None):
    current = now or timezone.now()
    if timezone.is_naive(current):
        current = timezone.make_aware(current)
    environment = site_environment()
    start_dt, end_dt = _bounds(start, end)

    origin_verified = Exists(
        PaymentAttempt.objects.filter(
            order_id=OuterRef("pk"),
            status=PaymentAttempt.Status.APPROVED,
            environment=environment,
        )
    )
    open_incident = Exists(
        PaymentIncident.objects.filter(
            order_id=OuterRef("pk"),
            status=PaymentIncident.Status.OPEN,
        )
    )
    paid_period = Order.objects.filter(
        status=Order.Status.PAID,
        paid_at__gte=start_dt,
        paid_at__lt=end_dt,
    ).annotate(
        _origin_verified=origin_verified,
        _open_incident=open_incident,
    )
    confirmed = paid_period.filter(
        _origin_verified=True,
        payment_review_required=False,
        _open_incident=False,
    )
    in_review = paid_period.filter(_origin_verified=True).filter(
        Q(payment_review_required=True) | Q(_open_incident=True)
    )
    pending_classification = paid_period.filter(_origin_verified=False)

    sales_totals = confirmed.aggregate(
        paid_orders=Count("pk"),
        revenue=Sum("total"),
        product_subtotal=Sum("subtotal"),
        contracted_shipping=Sum("shipping_amount"),
    )
    paid_orders = sales_totals["paid_orders"] or 0
    revenue = sales_totals["revenue"] or Decimal("0")
    average_ticket = (
        (revenue / Decimal(paid_orders)).quantize(
            MONEY_QUANT, rounding=ROUND_HALF_UP
        )
        if paid_orders
        else Decimal("0")
    )

    pending = pending_classification.aggregate(
        paid_orders=Count("pk"), total=Sum("total")
    )
    review = in_review.aggregate(paid_orders=Count("pk"), total=Sum("total"))

    sales_by_day = {
        row["day"]: row
        for row in confirmed.annotate(
            day=TruncDate("paid_at", tzinfo=SAO_PAULO)
        )
        .values("day")
        .annotate(paid_orders=Count("pk"), revenue=Sum("total"))
    }
    sales_series = []
    for day in _day_series(start, end):
        row = sales_by_day.get(day) or {}
        sales_series.append(
            {
                "date": day.isoformat(),
                "paid_orders": int(row.get("paid_orders") or 0),
                "revenue": _money(row.get("revenue")),
            }
        )

    audience_rows = {
        row.day: row
        for row in DailyAudience.objects.filter(day__gte=start, day__lte=end)
    }
    audience_series = []
    total_visits = 0
    total_daily_unique = 0
    for day in _day_series(start, end):
        row = audience_rows.get(day)
        visits = int(row.visits) if row else 0
        unique = int(row.estimated_daily_unique_visitors) if row else 0
        total_visits += visits
        total_daily_unique += unique
        audience_series.append(
            {
                "date": day.isoformat(),
                "visits": visits,
                "estimated_daily_unique": unique,
            }
        )

    created_period = Order.objects.filter(
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    blocking = PaymentAttempt.objects.filter(
        order_id=OuterRef("pk"),
        status__in=BLOCKING_PAYMENT_STATUSES,
    )
    past_deadline = (
        Q(payment_hold_until__isnull=True, reservation_expires_at__lte=current)
        | Q(
            payment_hold_until__lte=current,
            reservation_expires_at__lte=current,
        )
    )
    awaiting_expired = (
        created_period.annotate(_blocking=Exists(blocking))
        .filter(
            status=Order.Status.AWAITING_PAYMENT,
            payment_review_required=False,
        )
        .filter(past_deadline)
        .filter(_blocking=False)
        .count()
    )
    order_statuses = {
        "awaiting_payment": (
            created_period.filter(status=Order.Status.AWAITING_PAYMENT).count()
            - awaiting_expired
        ),
        "paid": created_period.filter(status=Order.Status.PAID).count(),
        "cancelled": created_period.filter(status=Order.Status.CANCELLED).count(),
        "expired": (
            created_period.filter(status=Order.Status.EXPIRED).count()
            + awaiting_expired
        ),
    }

    stages = {
        stage: filter_orders_by_shipping_progress(confirmed, stage).count()
        for stage in SHIPPING_STAGES
    }
    posted_or_delivered = sum(stages[stage] for stage in SHIPPED_STAGES)
    awaiting_action_or_shipment = sum(
        stages[stage] for stage in SHIPPING_STAGES if stage not in SHIPPED_STAGES
    )

    return {
        "environment": environment,
        "is_sandbox": environment == "sandbox",
        "financial_scope": "commercial_revenue",
        "generated_at": current.isoformat(),
        "timezone": "America/Sao_Paulo",
        "period": {
            "key": period_key,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "days": (end - start).days + 1,
        },
        "audience": {
            "enabled": bool(
                getattr(settings, "AUDIENCE_TRACKING_ENABLED", False)
            ),
            "visits": total_visits,
            "estimated_daily_unique_sum": total_daily_unique,
            "series": audience_series,
        },
        "sales": {
            "reference": "paid_at",
            "paid_orders": int(paid_orders),
            "revenue": _money(revenue),
            "average_ticket": _money(average_ticket),
            "product_subtotal": _money(sales_totals["product_subtotal"]),
            "contracted_shipping": _money(
                sales_totals["contracted_shipping"]
            ),
            "series": sales_series,
        },
        "orders": {
            "reference": "created_at",
            "statuses": order_statuses,
        },
        "shipping": {
            "reference": "paid_at",
            "stages": stages,
            "posted_or_delivered": posted_or_delivered,
            "awaiting_action_or_shipment": awaiting_action_or_shipment,
        },
        "pending_classification": {
            "paid_orders": int(pending["paid_orders"] or 0),
            "total": _money(pending["total"]),
        },
        "financial_review": {
            "paid_orders": int(review["paid_orders"] or 0),
            "total": _money(review["total"]),
        },
    }
