import random

from celery import shared_task
from django.db import DatabaseError

from .errors import MelhorEnvioDomainError
from .melhor_envio_services import (
    get_valid_access_token,
    sync_melhor_envio_catalog as sync_catalog,
)
from .webhook_services import (
    apply_webhook_event,
    cleanup_webhook_events,
    webhook_max_attempts,
)

MAX_TASK_RETRIES = 3
RETRY_BASE_SECONDS = 60
RETRY_MAX_SECONDS = 3600
TRANSIENT_ERROR_CODES = frozenset(
    {
        "melhor_envio_provider_timeout",
        "melhor_envio_provider_unavailable",
        "melhor_envio_provider_server_error",
        "melhor_envio_rate_limited",
    }
)
SKIPPED_ERROR_CODES = frozenset(
    {
        "melhor_envio_disabled",
        "melhor_envio_not_configured",
        "melhor_envio_not_connected",
        "melhor_envio_already_connected",
        "melhor_envio_reauthorization_required",
    }
)


class MelhorEnvioTaskError(Exception):
    """Sanitized task failure carrying only a stable internal code."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _retry_delay(retries, retry_after=None):
    base = min(RETRY_BASE_SECONDS * (2 ** retries), RETRY_MAX_SECONDS)
    delay = base + random.uniform(0, base * 0.25)
    if retry_after is not None:
        try:
            retry_after = float(retry_after)
        except (TypeError, ValueError):
            retry_after = None
        if retry_after is not None and retry_after > 0:
            delay = max(delay, min(retry_after, RETRY_MAX_SECONDS))
    return delay


def _execute(task, action):
    try:
        result = action()
    except MelhorEnvioDomainError as exc:
        code = exc.code
        if code in TRANSIENT_ERROR_CODES:
            retries = getattr(task.request, "retries", 0)
            max_retries = getattr(task, "max_retries", MAX_TASK_RETRIES)
            if max_retries is not None and retries >= max_retries:
                return {"status": "failed", "code": code}
            countdown = _retry_delay(
                retries,
                getattr(exc, "retry_after_seconds", None),
            )
            raise task.retry(
                countdown=countdown,
                exc=MelhorEnvioTaskError(code),
                max_retries=max_retries,
            )
        if code in SKIPPED_ERROR_CODES:
            return {"status": "skipped", "code": code}
        return {"status": "failed", "code": code}
    except DatabaseError:
        return {
            "status": "failed",
            "code": "melhor_envio_provider_unavailable",
        }
    return {"status": "ok", **result}


@shared_task(
    bind=True,
    name="shipping.tasks.refresh_melhor_envio_token",
    max_retries=MAX_TASK_RETRIES,
)
def refresh_melhor_envio_token(self):
    def action():
        get_valid_access_token()
        return {}

    return _execute(self, action)


@shared_task(
    bind=True,
    name="shipping.tasks.sync_melhor_envio_catalog",
    max_retries=MAX_TASK_RETRIES,
)
def sync_melhor_envio_catalog(self):
    def action():
        return sync_catalog()

    return _execute(self, action)


@shared_task(
    bind=True,
    name="shipping.tasks.process_melhor_envio_webhook_event",
    max_retries=None,
)
def process_melhor_envio_webhook_event(self, event_id):
    try:
        return apply_webhook_event(event_id)
    except DatabaseError as exc:
        max_retries = max(0, webhook_max_attempts() - 1)
        if getattr(self.request, "retries", 0) >= max_retries:
            return {"status": "failed", "code": "webhook_retry_exhausted"}
        raise self.retry(
            countdown=RETRY_BASE_SECONDS,
            exc=exc,
            max_retries=max_retries,
        ) from None


@shared_task(
    bind=True,
    name="shipping.tasks.cleanup_melhor_envio_webhook_events",
    max_retries=MAX_TASK_RETRIES,
)
def cleanup_melhor_envio_webhook_events(self):
    try:
        return cleanup_webhook_events()
    except DatabaseError as exc:
        raise self.retry(
            countdown=RETRY_BASE_SECONDS,
            exc=exc,
            max_retries=MAX_TASK_RETRIES,
        ) from None
