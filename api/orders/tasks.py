from celery import shared_task
from django.db import DatabaseError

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
