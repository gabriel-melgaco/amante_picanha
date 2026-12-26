"""Signed Melhor Envio webhook intake, processing and cleanup."""

import base64
import binascii
import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from .fulfillment_services import (
    apply_shipment_status,
    parse_cart_tag,
    queue_fulfillment_emails,
)
from .models import MelhorEnvioShipment, MelhorEnvioWebhookEvent

MAX_TAGS = 20
MAX_TAG_LENGTH = 128
MAX_EVENT_LENGTH = 64
MAX_STATUS_LENGTH = 32
MAX_REMOTE_ORDER_ID_LENGTH = 64
MAX_PROTOCOL_LENGTH = 64
MAX_TRACKING_LENGTH = 128
MAX_TRACKING_URL_LENGTH = 500
MAX_TIMESTAMP_LENGTH = 64
MAX_USER_ID_LENGTH = 64

_EVENT_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_STATUS_PATTERN = re.compile(r"[A-Za-z0-9_-]{0,32}")

KNOWN_WEBHOOK_STATUSES = frozenset(
    {
        "created",
        "pending",
        "released",
        "generated",
        "received",
        "posted",
        "delivered",
        "cancelled",
        "undelivered",
        "paused",
        "suspended",
        "expired",
    }
)
KNOWN_EVENTS = frozenset(f"order.{status}" for status in KNOWN_WEBHOOK_STATUSES)
APPLICABLE_STATUSES = KNOWN_WEBHOOK_STATUSES - {"created"}
TIMESTAMP_FIELDS = (
    "created_at",
    "paid_at",
    "generated_at",
    "received_at",
    "posted_at",
    "delivered_at",
    "canceled_at",
    "cancelled_at",
    "expired_at",
    "undelivered_at",
    "paused_at",
    "suspended_at",
)
ALLOWED_PAYLOAD_FIELDS = frozenset(
    {
        "id",
        "protocol",
        "status",
        "tracking",
        "self_tracking",
        "tracking_url",
        "tags",
        "user_id",
        *TIMESTAMP_FIELDS,
    }
)
STATUS_TIMESTAMP_FIELDS = {
    "created": ("created_at",),
    "pending": ("created_at",),
    "released": ("paid_at",),
    "generated": ("generated_at",),
    "received": ("received_at", "generated_at", "created_at"),
    "posted": ("posted_at",),
    "delivered": ("delivered_at",),
    "cancelled": ("canceled_at", "cancelled_at"),
    "expired": ("expired_at",),
    "undelivered": ("undelivered_at", "created_at"),
    "paused": ("paused_at", "created_at"),
    "suspended": ("suspended_at", "created_at"),
}


class WebhookPayloadError(ValueError):
    """Invalid or unsupported webhook payload."""


def verify_signature(raw_body, signature, secret):
    """Validate X-ME-Signature HMAC-SHA256 over the exact raw body."""
    if not isinstance(raw_body, (bytes, bytearray)) or not raw_body:
        return False
    if not isinstance(secret, str) or not secret:
        return False
    if not isinstance(signature, str):
        return False
    candidate = signature.strip()
    if not candidate:
        return False
    expected = hmac.new(
        secret.encode("utf-8"), bytes(raw_body), hashlib.sha256
    ).digest()
    decoded_candidates = []
    if re.fullmatch(r"[0-9a-fA-F]{64}", candidate):
        try:
            decoded_candidates.append(bytes.fromhex(candidate))
        except ValueError:
            pass
    base64_candidates = [candidate]
    if len(candidate) % 4:
        base64_candidates.append(
            candidate + "=" * (4 - len(candidate) % 4)
        )
    for raw_candidate in base64_candidates:
        try:
            base64_value = base64.b64decode(raw_candidate, validate=True)
        except (binascii.Error, ValueError):
            base64_value = None
        if base64_value is not None and len(base64_value) == 32:
            decoded_candidates.append(base64_value)
    matched = False
    for value in decoded_candidates:
        if hmac.compare_digest(value, expected):
            matched = True
    return matched


def _invalid():
    return WebhookPayloadError("invalid webhook payload")


def _clean_remote_id(value):
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise _invalid()
    text = str(value).strip()
    if len(text) > MAX_REMOTE_ORDER_ID_LENGTH:
        raise _invalid()
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise _invalid()
    return text


def _clean_status(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _invalid()
    text = value.strip().lower()
    if len(text) > MAX_STATUS_LENGTH or not _STATUS_PATTERN.fullmatch(text):
        raise _invalid()
    return text


def _clean_text(value, *, maximum):
    if value is None:
        return None
    if not isinstance(value, str):
        raise _invalid()
    if len(value) > maximum:
        raise _invalid()
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise _invalid()
    return value


def _clean_scalar(value, *, maximum):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, int)):
        if isinstance(value, str):
            if len(value) > maximum:
                raise _invalid()
            if any(ord(char) < 32 or ord(char) == 127 for char in value):
                raise _invalid()
        return value
    raise _invalid()


def _validate_tags(value):
    if value is None:
        return
    if not isinstance(value, list) or len(value) > MAX_TAGS:
        raise _invalid()
    for item in value:
        if isinstance(item, str):
            tag = item
        elif isinstance(item, dict):
            tag = item.get("tag")
            url = item.get("url")
            if url is not None:
                _clean_text(url, maximum=MAX_TRACKING_URL_LENGTH)
        else:
            raise _invalid()
        if not isinstance(tag, str):
            raise _invalid()
        if len(tag) > MAX_TAG_LENGTH:
            raise _invalid()
        if any(ord(char) < 32 or ord(char) == 127 for char in tag):
            raise _invalid()


def _validate_payload(payload):
    if not isinstance(payload, dict):
        raise _invalid()
    event = payload.get("event")
    if (
        not isinstance(event, str)
        or not event.strip()
        or len(event.strip()) > MAX_EVENT_LENGTH
        or not _EVENT_PATTERN.fullmatch(event.strip())
    ):
        raise _invalid()
    data = payload.get("data")
    if not isinstance(data, dict):
        raise _invalid()
    _clean_remote_id(data.get("id"))
    _clean_status(data.get("status"))
    _clean_text(data.get("protocol"), maximum=MAX_PROTOCOL_LENGTH)
    _clean_text(data.get("tracking"), maximum=MAX_TRACKING_LENGTH)
    _clean_text(data.get("tracking_url"), maximum=MAX_TRACKING_URL_LENGTH)
    _clean_scalar(data.get("self_tracking"), maximum=MAX_TRACKING_LENGTH)
    _clean_scalar(data.get("user_id"), maximum=MAX_USER_ID_LENGTH)
    _validate_tags(data.get("tags"))
    for field in TIMESTAMP_FIELDS:
        value = data.get(field)
        if value is not None:
            _clean_text(value, maximum=MAX_TIMESTAMP_LENGTH)


def parse_webhook_payload(raw_body):
    """Parse strict JSON object webhook payload with bounded fields."""
    if isinstance(raw_body, bytearray):
        raw_body = bytes(raw_body)
    if isinstance(raw_body, str):
        try:
            raw_body = raw_body.encode("utf-8")
        except UnicodeEncodeError:
            raise _invalid() from None
    if not isinstance(raw_body, bytes) or not raw_body:
        raise _invalid()
    try:
        text = raw_body.decode("utf-8")
    except UnicodeDecodeError:
        raise _invalid() from None
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        raise _invalid() from None
    _validate_payload(payload)
    return payload


def _sanitize_tags(value):
    if not isinstance(value, list):
        return []
    sanitized = []
    for item in value:
        if isinstance(item, str):
            sanitized.append(item)
        elif isinstance(item, dict):
            entry = {"tag": item["tag"]}
            url = item.get("url")
            if isinstance(url, str):
                entry["url"] = url
            sanitized.append(entry)
    return sanitized


def _sanitize_payload(payload):
    data = payload["data"]
    sanitized = {}
    remote_id = _clean_remote_id(data.get("id"))
    if remote_id:
        sanitized["id"] = remote_id
    protocol = _clean_text(data.get("protocol"), maximum=MAX_PROTOCOL_LENGTH)
    if protocol is not None:
        sanitized["protocol"] = protocol
    status = _clean_status(data.get("status"))
    if status:
        sanitized["status"] = status
    for field, maximum in (
        ("tracking", MAX_TRACKING_LENGTH),
        ("tracking_url", MAX_TRACKING_URL_LENGTH),
    ):
        value = _clean_text(data.get(field), maximum=maximum)
        if value is not None:
            sanitized[field] = value
    self_tracking = _clean_scalar(
        data.get("self_tracking"), maximum=MAX_TRACKING_LENGTH
    )
    if self_tracking is not None:
        sanitized["self_tracking"] = self_tracking
    if data.get("tags") is not None:
        sanitized["tags"] = _sanitize_tags(data.get("tags"))
    user_id = _clean_scalar(data.get("user_id"), maximum=MAX_USER_ID_LENGTH)
    if user_id is not None:
        sanitized["user_id"] = user_id
    for field in TIMESTAMP_FIELDS:
        value = _clean_text(data.get(field), maximum=MAX_TIMESTAMP_LENGTH)
        if value is not None:
            sanitized[field] = value
    return sanitized


def _effective_status(event_name, sanitized):
    if event_name.startswith("order."):
        return event_name[6:]
    payload_status = sanitized.get("status", "")
    return payload_status if isinstance(payload_status, str) else ""


def _dedupe_key(event_name, remote_id, status, sanitized):
    timestamp = ""
    for field in STATUS_TIMESTAMP_FIELDS.get(status, ()):
        value = sanitized.get(field)
        if isinstance(value, str) and value:
            timestamp = value
            break
    if not timestamp:
        timestamp = sanitized.get("created_at", "") or ""
    components = [event_name, remote_id, status, timestamp]
    if not remote_id:
        tags = sanitized.get("tags")
        components.append(
            json.dumps(tags, sort_keys=True, separators=(",", ":"))
            if isinstance(tags, list)
            else ""
        )
    material = "\x1f".join(components)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def store_webhook_event(payload, *, now=None):
    """Sanitize and deduplicate a webhook event."""
    _validate_payload(payload)
    now = now or timezone.now()
    event_name = payload["event"].strip()
    sanitized = _sanitize_payload(payload)
    remote_id = sanitized.get("id", "")
    status = _effective_status(event_name, sanitized)
    if len(status) > MAX_STATUS_LENGTH:
        status = status[:MAX_STATUS_LENGTH]
    dedupe_key = _dedupe_key(event_name, remote_id, status, sanitized)
    with transaction.atomic():
        event, created = MelhorEnvioWebhookEvent.objects.get_or_create(
            dedupe_key=dedupe_key,
            defaults={
                "event": event_name,
                "remote_order_id": remote_id,
                "status": status,
                "payload": sanitized,
                "received_at": now,
            },
        )
    return event, created


def webhook_max_attempts():
    try:
        value = int(
            getattr(settings, "MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS", 5)
        )
    except (TypeError, ValueError):
        value = 5
    return max(1, value)


def _record_event_failure(event_id, *, now):
    try:
        with transaction.atomic():
            try:
                event = (
                    MelhorEnvioWebhookEvent.objects.select_for_update()
                    .filter(pk=event_id)
                    .first()
                )
            except (ValueError, TypeError, ValidationError):
                return
            if event is None or event.processing_status in (
                MelhorEnvioWebhookEvent.ProcessingStatus.PROCESSED,
                MelhorEnvioWebhookEvent.ProcessingStatus.IGNORED,
            ):
                return
            event.attempts += 1
            event.processing_status = (
                MelhorEnvioWebhookEvent.ProcessingStatus.FAILED
            )
            event.last_error_code = (
                "webhook_retry_exhausted"
                if event.attempts >= webhook_max_attempts()
                else "database_error"
            )
            event.save(
                update_fields=[
                    "attempts",
                    "processing_status",
                    "last_error_code",
                ]
            )
    except DatabaseError:
        pass


def _parse_timestamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _event_timestamp(status, sanitized):
    for field in STATUS_TIMESTAMP_FIELDS.get(status, ()):
        parsed = _parse_timestamp(sanitized.get(field))
        if parsed is not None:
            return parsed
    return None


def _shipment_from_tags(event):
    payload = event.payload if isinstance(event.payload, dict) else {}
    tags = payload.get("tags")
    if not isinstance(tags, list):
        return None
    parsed_tags = set()
    for item in tags:
        tag = item.get("tag") if isinstance(item, dict) else item
        parsed = parse_cart_tag(tag)
        if parsed is not None:
            parsed_tags.add(parsed)
    if len(parsed_tags) != 1:
        return None
    order_id, attempt, volume_index = next(iter(parsed_tags))
    try:
        order_uuid = uuid.UUID(order_id)
    except ValueError:
        return None
    return (
        MelhorEnvioShipment.objects.select_for_update()
        .select_related("order")
        .filter(
            order_id=order_uuid,
            attempt=attempt,
            volume_index=volume_index,
        )
        .first()
    )


def _mark_terminal(event, status, *, now):
    event.attempts += 1
    event.processing_status = status
    event.processed_at = now
    event.last_error_code = ""
    event.save(
        update_fields=[
            "attempts",
            "processing_status",
            "processed_at",
            "last_error_code",
        ]
    )


def _apply_webhook_event_locked(event_id, *, now):
    try:
        event = (
            MelhorEnvioWebhookEvent.objects.select_for_update()
            .filter(pk=event_id)
            .first()
        )
    except (ValueError, TypeError, ValidationError):
        event = None
    if event is None:
        return {"status": "ignored"}
    if event.processing_status == (
        MelhorEnvioWebhookEvent.ProcessingStatus.IGNORED
    ):
        return {"status": "ignored"}
    if event.processing_status == (
        MelhorEnvioWebhookEvent.ProcessingStatus.PROCESSED
    ):
        return {"status": "ok"}

    event_name = event.event
    if event_name not in KNOWN_EVENTS:
        _mark_terminal(
            event,
            MelhorEnvioWebhookEvent.ProcessingStatus.IGNORED,
            now=now,
        )
        return {"status": "ignored"}

    payload = event.payload if isinstance(event.payload, dict) else {}
    status = _effective_status(event_name, payload)
    shipment = None
    if event.remote_order_id:
        shipment = (
            MelhorEnvioShipment.objects.select_for_update()
            .select_related("order")
            .filter(remote_order_id=event.remote_order_id)
            .first()
        )
    if shipment is None:
        shipment = _shipment_from_tags(event)
    if shipment is None:
        _mark_terminal(
            event,
            MelhorEnvioWebhookEvent.ProcessingStatus.IGNORED,
            now=now,
        )
        return {"status": "ignored"}

    changed = False
    if status in APPLICABLE_STATUSES:
        tracking_code = payload.get("tracking")
        if not isinstance(tracking_code, str):
            tracking_code = ""
        tracking_url = payload.get("tracking_url")
        if not isinstance(tracking_url, str):
            tracking_url = ""
        event_at = _event_timestamp(status, payload)
        changed = apply_shipment_status(
            shipment,
            status=status,
            event_at=event_at,
            tracking_code=tracking_code,
            tracking_url=tracking_url,
            now=now,
        )
        protocol = payload.get("protocol")
        if (
            changed
            and isinstance(protocol, str)
            and protocol
            and shipment.protocol != protocol[:MAX_PROTOCOL_LENGTH]
        ):
            shipment.protocol = protocol[:MAX_PROTOCOL_LENGTH]
            shipment.version += 1
            shipment.save(update_fields=["protocol", "version", "updated_at"])
    if changed:
        queue_fulfillment_emails(shipment.order)

    event.attempts += 1
    event.processing_status = MelhorEnvioWebhookEvent.ProcessingStatus.PROCESSED
    event.processed_at = now
    event.last_error_code = ""
    event.save(
        update_fields=[
            "attempts",
            "processing_status",
            "processed_at",
            "last_error_code",
        ]
    )
    return {
        "status": "ok",
        "event_id": str(event.pk),
        "shipment_id": str(shipment.pk),
        "changed": changed,
    }


def apply_webhook_event(event_id, *, now=None):
    """Apply a stored webhook event to its shipment and queue emails."""
    now = now or timezone.now()
    try:
        with transaction.atomic():
            return _apply_webhook_event_locked(event_id, now=now)
    except DatabaseError:
        _record_event_failure(event_id, now=now)
        raise


def cleanup_webhook_events(*, now=None):
    now = now or timezone.now()
    try:
        days = max(
            1,
            int(getattr(settings, "MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS", 30)),
        )
    except (TypeError, ValueError):
        days = 30
    cutoff = now - timedelta(days=days)
    deleted, _detail = MelhorEnvioWebhookEvent.objects.filter(
        processing_status__in=(
            MelhorEnvioWebhookEvent.ProcessingStatus.PROCESSED,
            MelhorEnvioWebhookEvent.ProcessingStatus.IGNORED,
        ),
        received_at__lt=cutoff,
    ).delete()
    return deleted


__all__ = [
    "ALLOWED_PAYLOAD_FIELDS",
    "KNOWN_EVENTS",
    "KNOWN_WEBHOOK_STATUSES",
    "WebhookPayloadError",
    "apply_webhook_event",
    "cleanup_webhook_events",
    "parse_webhook_payload",
    "store_webhook_event",
    "verify_signature",
    "webhook_max_attempts",
]
