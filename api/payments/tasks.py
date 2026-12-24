from celery import shared_task
from django.conf import settings
from django.db import DatabaseError
from django.db.models import Q
from django.utils import timezone

from .models import PaymentWebhookEvent
from .services import (
    cleanup_webhook_events,
    process_webhook_event,
    reconcile_pending_payments as reconcile_payments,
    webhook_max_attempts,
)

MAX_TASK_RETRIES = 3
RETRY_DELAY_SECONDS = 60


@shared_task(
    bind=True,
    name="payments.tasks.process_payment_webhook_event",
    max_retries=MAX_TASK_RETRIES,
)
def process_payment_webhook_event(self, event_id):
    try:
        return process_webhook_event(event_id)
    except DatabaseError as exc:
        raise self.retry(
            countdown=RETRY_DELAY_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None


@shared_task(
    bind=True,
    name="payments.tasks.reconcile_pending_payments",
    max_retries=MAX_TASK_RETRIES,
)
def reconcile_pending_payments(self):
    try:
        result = reconcile_payments()
        now = timezone.now()
        max_attempts = webhook_max_attempts()
        try:
            batch_size = max(
                1,
                min(
                    1000,
                    int(
                        getattr(
                            settings,
                            "PAYMENTS_WEBHOOK_RECOVERY_BATCH_SIZE",
                            100,
                        )
                    ),
                ),
            )
        except (TypeError, ValueError):
            batch_size = 100
        pending_events = list(
            PaymentWebhookEvent.objects.filter(
                Q(
                    status__in=(
                        PaymentWebhookEvent.Status.RECEIVED,
                        PaymentWebhookEvent.Status.FAILED,
                    ),
                    attempts__lt=max_attempts,
                    next_attempt_at__isnull=True,
                )
                | Q(
                    status__in=(
                        PaymentWebhookEvent.Status.RECEIVED,
                        PaymentWebhookEvent.Status.FAILED,
                    ),
                    attempts__lt=max_attempts,
                    next_attempt_at__lte=now,
                )
                | Q(
                    status=PaymentWebhookEvent.Status.QUEUED,
                    next_attempt_at__isnull=True,
                )
                | Q(
                    status=PaymentWebhookEvent.Status.QUEUED,
                    next_attempt_at__lte=now,
                )
            )
            .order_by("received_at", "pk")
            .values_list("pk", flat=True)[:batch_size]
        )
        processed = 0
        for event_id in pending_events:
            try:
                process_webhook_event(event_id)
                processed += 1
            except DatabaseError:
                continue
        return {**result, "webhooks_processed": processed}
    except DatabaseError as exc:
        raise self.retry(
            countdown=RETRY_DELAY_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None


@shared_task(
    bind=True,
    name="payments.tasks.cleanup_payment_webhook_events",
    max_retries=MAX_TASK_RETRIES,
)
def cleanup_payment_webhook_events(self):
    try:
        return cleanup_webhook_events()
    except DatabaseError as exc:
        raise self.retry(
            countdown=RETRY_DELAY_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None
