from celery import shared_task
from django.db import DatabaseError

from .notifications import (
    OrderEmailDeliveryError,
    deliver_order_email,
    dispatch_pending_order_emails as dispatch_pending_emails,
)
from .services import expire_overdue_orders

MAX_TASK_RETRIES = 3
RETRY_DELAY_SECONDS = 60


@shared_task(
    bind=True,
    name="orders.tasks.expire_pending_orders",
    max_retries=MAX_TASK_RETRIES,
)
def expire_pending_orders(self):
    try:
        return expire_overdue_orders()
    except DatabaseError as exc:
        raise self.retry(
            countdown=RETRY_DELAY_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None


@shared_task(
    bind=True,
    name="orders.tasks.send_order_email",
    max_retries=MAX_TASK_RETRIES,
)
def send_order_email(self, notification_id):
    try:
        return deliver_order_email(notification_id)
    except (OrderEmailDeliveryError, DatabaseError) as exc:
        raise self.retry(
            countdown=RETRY_DELAY_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None


@shared_task(
    bind=True,
    name="orders.tasks.dispatch_pending_order_emails",
    max_retries=MAX_TASK_RETRIES,
)
def dispatch_pending_order_emails(self):
    try:
        return dispatch_pending_emails()
    except DatabaseError as exc:
        raise self.retry(
            countdown=RETRY_DELAY_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None
