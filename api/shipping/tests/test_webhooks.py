import base64
import hashlib
import hmac
import json
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.db import DatabaseError
from django.test import Client, SimpleTestCase, override_settings
from django.utils import timezone

from config.celery import app
from orders.models import OrderEmailNotification
from orders.notifications import deliver_order_email
from shipping.fulfillment_services import cart_tag
from shipping.models import MelhorEnvioShipment, MelhorEnvioWebhookEvent
from shipping.tasks import (
    cleanup_melhor_envio_webhook_events,
    process_melhor_envio_webhook_event,
)
from shipping.webhook_services import (
    apply_webhook_event,
    cleanup_webhook_events,
    parse_webhook_payload,
    store_webhook_event,
    verify_signature,
)
from shipping.tests.test_fulfillment_services import FulfillmentTestBase

WEBHOOK_URL = "/api/shipping/webhooks/melhor-envio/"
WEBHOOK_SECRET = "webhook-secret"


class WebhookTestBase(FulfillmentTestBase):
    def setUp(self):
        super().setUp()
        secret_override = override_settings(
            MELHOR_ENVIO_CLIENT_SECRET=WEBHOOK_SECRET
        )
        secret_override.enable()
        self.addCleanup(secret_override.disable)

    def sign(self, raw_body, *, secret=WEBHOOK_SECRET, encoding="base64"):
        digest = hmac.new(
            secret.encode("utf-8"), raw_body, hashlib.sha256
        ).digest()
        if encoding == "hex":
            return digest.hex()
        return base64.b64encode(digest).decode("ascii")

    def post_webhook(
        self,
        payload,
        *,
        signature="auto",
        secret=WEBHOOK_SECRET,
        encoding="base64",
        client=None,
    ):
        raw = (
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload).encode("utf-8")
        )
        if signature == "auto":
            signature = self.sign(raw, secret=secret, encoding=encoding)
        extra = {}
        if signature is not None:
            extra["HTTP_X_ME_SIGNATURE"] = signature
        return (client or self.client).post(
            WEBHOOK_URL,
            data=raw,
            content_type="application/json",
            **extra,
        )

    def posted_payload(
        self,
        *,
        event="order.posted",
        remote_id="ME-1",
        status=None,
        tags=None,
        **extra,
    ):
        data = {
            "id": remote_id,
            "status": status or event.split(".", 1)[1],
        }
        if tags is not None:
            data["tags"] = tags
        data.update(extra)
        return {"event": event, "data": data}

    def store_event(self, payload):
        raw = json.dumps(payload).encode("utf-8")
        parsed = parse_webhook_payload(raw)
        return store_webhook_event(parsed)

    def make_order_shipment(self, **shipment_overrides):
        order = self.make_paid_order(
            [self.single_item(self.listing, self.variant)]
        )
        values = {
            "order": order,
            "environment": "sandbox",
            "attempt": 1,
            "volume_index": 0,
            "status": "pending",
            "remote_order_id": f"ME-{uuid.uuid4().hex[:12]}",
        }
        values.update(shipment_overrides)
        shipment = MelhorEnvioShipment.objects.create(**values)
        return order, shipment

    def delivery_notifications(self, order=None):
        queryset = OrderEmailNotification.objects.filter(
            kind__in=(
                OrderEmailNotification.Kind.POSTED,
                OrderEmailNotification.Kind.DELIVERED,
            )
        )
        if order is not None:
            queryset = queryset.filter(order=order)
        return queryset


class WebhookEndpointTests(WebhookTestBase):
    def test_webhook_requires_valid_signature_base64_and_hex(self):
        payload = self.posted_payload(
            remote_id="ME-SIG",
            posted_at=timezone.now().isoformat(),
        )
        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay"
        ) as delay:
            response = self.post_webhook(payload, signature=None)
            self.assertIn(response.status_code, (401, 403))
            self.assertFalse(MelhorEnvioWebhookEvent.objects.exists())
            delay.assert_not_called()

            response = self.post_webhook(payload, signature="not-a-signature")
            self.assertIn(response.status_code, (401, 403))
            self.assertFalse(MelhorEnvioWebhookEvent.objects.exists())
            delay.assert_not_called()

            response = self.post_webhook(
                payload, secret="wrong-secret", signature="auto"
            )
            self.assertIn(response.status_code, (401, 403))
            self.assertFalse(MelhorEnvioWebhookEvent.objects.exists())

            for encoding in ("base64", "hex"):
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.post_webhook(payload, encoding=encoding)
                self.assertEqual(
                    response.status_code, 200, response.content.decode()
                )
                self.assertEqual(response.json(), {"status": "ok"})
            self.assertEqual(MelhorEnvioWebhookEvent.objects.count(), 1)
            delay.assert_called_once()

        # Disabled/unconfigured integration fails closed without storage.
        with self.settings(MELHOR_ENVIO_ENABLED=False):
            response = self.post_webhook(payload)
            self.assertEqual(response.status_code, 503)
        with self.settings(
            MELHOR_ENVIO_ENABLED=True, MELHOR_ENVIO_CLIENT_SECRET=""
        ):
            response = self.post_webhook(payload)
            self.assertEqual(response.status_code, 503)
        self.assertEqual(MelhorEnvioWebhookEvent.objects.count(), 1)

        # Unknown event is accepted and later marked ignored.
        unknown = self.posted_payload(
            event="order.unknown",
            remote_id="ME-UNKNOWN",
            posted_at=timezone.now().isoformat(),
        )
        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay"
        ):
            response = self.post_webhook(unknown)
        self.assertEqual(response.status_code, 200)
        event = MelhorEnvioWebhookEvent.objects.get(remote_order_id="ME-UNKNOWN")
        result = apply_webhook_event(event.pk)
        self.assertEqual(result["status"], "ignored")
        event.refresh_from_db()
        self.assertEqual(event.processing_status, "ignored")
        self.assertFalse(self.delivery_notifications().exists())

        # Body limit is enforced before parsing.
        raw = json.dumps(payload).encode("utf-8")
        with self.settings(MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES=len(raw) - 1):
            response = self.post_webhook(payload)
        self.assertEqual(response.status_code, 413)

        # Invalid JSON with a valid signature is a bad request.
        invalid_raw = b'{"event": "order.posted",'
        response = self.post_webhook(invalid_raw)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(MelhorEnvioWebhookEvent.objects.count(), 2)

        # Only POST is allowed; CSRF is not required.
        response = self.client.get(WEBHOOK_URL)
        self.assertEqual(response.status_code, 405)

        csrf_client = Client(enforce_csrf_checks=True)
        fresh = self.posted_payload(
            remote_id="ME-NO-CSRF",
            posted_at=timezone.now().isoformat(),
        )
        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay"
        ):
            response = self.post_webhook(fresh, client=csrf_client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MelhorEnvioWebhookEvent.objects.count(), 3)

    def test_webhook_stores_sanitized_event_dedupes_and_enqueues_task(self):
        posted_at = timezone.now().replace(microsecond=0).isoformat()
        tag = cart_tag(self.order.pk, 1, 0)
        payload = self.posted_payload(
            remote_id="ME-SANITIZE",
            protocol="PROTO-1",
            status="posted",
            tracking="BR123456789",
            self_tracking="self-tracking-value",
            tracking_url="https://tracking.example/BR123456789",
            tags=[{"tag": tag, "url": "https://example.test/order"}],
            created_at=posted_at,
            paid_at=posted_at,
            generated_at=posted_at,
            posted_at=posted_at,
            delivered_at=None,
            canceled_at=None,
            expired_at=None,
            user_id=12345,
            document="52998224725",
            email="private@example.com",
            full_name="Cliente Secreto",
            extra_secret="SHOULD-NOT-BE-STORED",
        )
        payload["extra_top_level"] = "SHOULD-NOT-BE-STORED"

        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay"
        ) as delay, self.captureOnCommitCallbacks(execute=True):
            response = self.post_webhook(payload)
        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json(), {"status": "ok"})
        event = MelhorEnvioWebhookEvent.objects.get()
        self.assertEqual(event.event, "order.posted")
        self.assertEqual(event.remote_order_id, "ME-SANITIZE")
        self.assertEqual(event.status, "posted")
        self.assertEqual(event.processing_status, "received")
        self.assertRegex(event.dedupe_key, r"^[0-9a-f]{64}$")
        delay.assert_called_once_with(str(event.pk))

        allowed = {
            "id",
            "protocol",
            "status",
            "tracking",
            "self_tracking",
            "tracking_url",
            "tags",
            "created_at",
            "paid_at",
            "generated_at",
            "posted_at",
            "delivered_at",
            "canceled_at",
            "expired_at",
            "user_id",
        }
        self.assertLessEqual(set(event.payload), allowed)
        stored_text = json.dumps(event.payload)
        for forbidden in (
            "52998224725",
            "private@example.com",
            "Cliente Secreto",
            "SHOULD-NOT-BE-STORED",
            WEBHOOK_SECRET,
        ):
            self.assertNotIn(forbidden, stored_text)
            self.assertNotIn(forbidden, response.content.decode())
        self.assertEqual(event.payload["id"], "ME-SANITIZE")
        self.assertEqual(event.payload["protocol"], "PROTO-1")
        self.assertEqual(event.payload["tracking"], "BR123456789")
        self.assertEqual(event.payload["tags"][0]["tag"], tag)

        # Stable dedupe key and no new task on identical retry.
        parsed = parse_webhook_payload(json.dumps(payload).encode("utf-8"))
        same, created = store_webhook_event(parsed)
        self.assertFalse(created)
        self.assertEqual(same.pk, event.pk)
        self.assertEqual(same.dedupe_key, event.dedupe_key)
        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay"
        ) as duplicate_delay, self.captureOnCommitCallbacks(execute=True):
            duplicate = self.post_webhook(payload)
        self.assertEqual(duplicate.status_code, 200)
        duplicate_delay.assert_not_called()
        self.assertEqual(MelhorEnvioWebhookEvent.objects.count(), 1)

        # Enqueue failures are logged without secret or payload contents, and
        # a provider retry re-enqueues the stored received event.
        log_shipment = self.make_shipment(
            remote_order_id="ME-LOG", status="pending"
        )
        fresh = self.posted_payload(
            remote_id="ME-LOG",
            posted_at=timezone.now().isoformat(),
            email="another-private@example.com",
            tracking="BR999",
            tracking_url="https://tracking.example/BR999",
        )
        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay",
            side_effect=RuntimeError("broker unavailable"),
        ), self.assertLogs("shipping.webhook_views", level="WARNING") as logs, \
                self.captureOnCommitCallbacks(execute=True):
            response = self.post_webhook(fresh)
        self.assertEqual(response.status_code, 200)
        log_text = "\n".join(logs.output)
        self.assertNotIn(WEBHOOK_SECRET, log_text)
        self.assertNotIn("another-private@example.com", log_text)
        self.assertNotIn("BR999", log_text)
        log_event = MelhorEnvioWebhookEvent.objects.get(
            remote_order_id="ME-LOG"
        )
        self.assertEqual(log_event.processing_status, "failed")
        self.assertEqual(log_event.last_error_code, "queue_unavailable")

        with patch(
            "shipping.webhook_views.process_melhor_envio_webhook_event.delay"
        ) as retry_delay, self.captureOnCommitCallbacks(execute=True):
            retry_response = self.post_webhook(fresh)
        self.assertEqual(retry_response.status_code, 200)
        retry_delay.assert_called_once_with(str(log_event.pk))
        self.assertEqual(
            MelhorEnvioWebhookEvent.objects.filter(
                remote_order_id="ME-LOG"
            ).count(),
            1,
        )
        result = apply_webhook_event(log_event.pk)
        self.assertEqual(result["status"], "ok")
        log_event.refresh_from_db()
        log_shipment.refresh_from_db()
        self.assertEqual(log_event.processing_status, "processed")
        self.assertEqual(log_shipment.status, "posted")

    def test_process_posted_and_delivered_sends_one_email_per_order(self):
        first = self.make_shipment(
            volume_index=0,
            remote_order_id="ME-MAIL-1",
            status="pending",
        )
        second = self.make_shipment(
            volume_index=1,
            remote_order_id="ME-MAIL-2",
            status="pending",
        )
        posted_at = timezone.now().replace(microsecond=0) - timedelta(minutes=10)
        first_payload = self.posted_payload(
            remote_id="ME-MAIL-1",
            posted_at=posted_at.isoformat(),
            tracking="BR111111111",
            tracking_url="https://tracking.example/BR111111111",
        )
        second_payload = self.posted_payload(
            remote_id="ME-MAIL-2",
            posted_at=posted_at.isoformat(),
            tracking="BR222222222",
            tracking_url="https://tracking.example/BR222222222",
        )
        event_one, _ = self.store_event(first_payload)
        event_two, _ = self.store_event(second_payload)

        with patch("orders.tasks.send_order_email.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            result = apply_webhook_event(event_one.pk)
        self.assertEqual(result["status"], "ok")
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.POSTED
            ).exists()
        )
        self.assertEqual(self.shipments()[0].status, "posted")

        with patch("orders.tasks.send_order_email.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            result = apply_webhook_event(event_two.pk)
        self.assertEqual(result["status"], "ok")
        posted_notifications = OrderEmailNotification.objects.filter(
            order=self.order, kind=OrderEmailNotification.Kind.POSTED
        )
        self.assertEqual(posted_notifications.count(), 1)
        posted_notification = posted_notifications.get()
        self.assertEqual(
            posted_notification.status,
            OrderEmailNotification.Status.PENDING,
        )
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.DELIVERED
            ).exists()
        )

        # Replaying the same webhook does not duplicate emails.
        duplicate, created = self.store_event(first_payload)
        self.assertFalse(created)
        result = apply_webhook_event(duplicate.pk)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(posted_notifications.count(), 1)

        mail.outbox.clear()
        self.assertTrue(deliver_order_email(posted_notification.pk))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.order.user.email])
        for content in (message.body, message.alternatives[0][0]):
            self.assertIn("BR111111111", content)
            self.assertIn("https://tracking.example/BR111111111", content)
            self.assertIn(
                timezone.localtime(posted_at).strftime("%d/%m/%Y às %H:%M"),
                content,
            )

        delivered_at = posted_at + timedelta(hours=2)
        delivered_events = []
        for remote_id in ("ME-MAIL-1", "ME-MAIL-2"):
            payload = self.posted_payload(
                event="order.delivered",
                remote_id=remote_id,
                status="delivered",
                delivered_at=delivered_at.isoformat(),
            )
            event, _ = self.store_event(payload)
            delivered_events.append(event)
        with patch("orders.tasks.send_order_email.delay"):
            apply_webhook_event(delivered_events[0].pk)
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.DELIVERED
            ).exists()
        )
        with patch("orders.tasks.send_order_email.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            apply_webhook_event(delivered_events[1].pk)
        delivered_notification = OrderEmailNotification.objects.get(
            order=self.order, kind=OrderEmailNotification.Kind.DELIVERED
        )
        self.assertEqual(
            delivered_notification.status,
            OrderEmailNotification.Status.PENDING,
        )
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.POSTED
            ).count(),
            1,
        )
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.DELIVERED
            ).count(),
            1,
        )

        duplicate_delivered = apply_webhook_event(delivered_events[1].pk)
        self.assertEqual(duplicate_delivered["status"], "ok")
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.DELIVERED
            ).count(),
            1,
        )

        mail.outbox.clear()
        self.assertTrue(deliver_order_email(delivered_notification.pk))
        self.assertEqual(len(mail.outbox), 1)
        delivered_message = mail.outbox[0]
        self.assertEqual(delivered_message.to, [self.order.user.email])
        for content in (
            delivered_message.body,
            delivered_message.alternatives[0][0],
        ):
            self.assertIn("BR111111111", content)
            self.assertIn(
                timezone.localtime(delivered_at).strftime("%d/%m/%Y às %H:%M"),
                content,
            )

    def test_webhook_lookup_by_remote_id_and_tag_fallback_volume_disambiguation(
        self,
    ):
        id_shipment = self.make_shipment(
            volume_index=0,
            remote_order_id="ME-BY-ID",
            status="pending",
        )
        other_id_shipment = self.make_shipment(
            volume_index=1,
            remote_order_id="ME-OTHER",
            status="pending",
        )
        tag_order, unused = self.make_order_shipment(remote_order_id=None)
        unused.delete()
        volume_zero = MelhorEnvioShipment.objects.create(
            order=tag_order,
            environment="sandbox",
            attempt=2,
            volume_index=0,
            status="pending",
            remote_order_id=None,
        )
        volume_one = MelhorEnvioShipment.objects.create(
            order=tag_order,
            environment="sandbox",
            attempt=2,
            volume_index=1,
            status="pending",
            remote_order_id=None,
        )

        now = timezone.now()
        event, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-BY-ID",
                posted_at=now.isoformat(),
            )
        )
        result = apply_webhook_event(event.pk)
        self.assertEqual(result["status"], "ok")
        id_shipment.refresh_from_db()
        other_id_shipment.refresh_from_db()
        volume_zero.refresh_from_db()
        volume_one.refresh_from_db()
        self.assertEqual(id_shipment.status, "posted")
        self.assertEqual(other_id_shipment.status, "pending")
        self.assertEqual(volume_zero.status, "pending")
        self.assertEqual(volume_one.status, "pending")

        tag = cart_tag(tag_order.pk, 2, 1)
        event, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-NO-ID-MATCH",
                tags=[tag],
                posted_at=now.isoformat(),
            )
        )
        result = apply_webhook_event(event.pk)
        self.assertEqual(result["status"], "ok")
        volume_zero.refresh_from_db()
        volume_one.refresh_from_db()
        self.assertEqual(volume_zero.status, "pending")
        self.assertEqual(volume_one.status, "posted")
        self.assertFalse(self.delivery_notifications(tag_order).exists())

        # Tag with only order id, wrong attempt, wrong order, or ambiguous
        # tags never select a shipment.
        invalid_tag_cases = [
            [f"amante:{tag_order.pk}"],
            [f"amante:{tag_order.pk}:a2"],
            [cart_tag(tag_order.pk, 9, 0)],
            [cart_tag(self.order.pk, 2, 1)],
            [cart_tag(tag_order.pk, 2, 0), cart_tag(tag_order.pk, 2, 1)],
            ["not-a-tag"],
        ]
        for index, tags in enumerate(invalid_tag_cases):
            with self.subTest(tags=tags):
                event, _ = self.store_event(
                    self.posted_payload(
                        remote_id=f"ME-MISS-{index}",
                        status="delivered",
                        tags=tags,
                        delivered_at=now.isoformat(),
                    )
                )
                result = apply_webhook_event(event.pk)
                self.assertEqual(result["status"], "ignored")
                event.refresh_from_db()
                self.assertEqual(event.processing_status, "ignored")
        volume_zero.refresh_from_db()
        volume_one.refresh_from_db()
        self.assertEqual(volume_zero.status, "pending")
        self.assertEqual(volume_one.status, "posted")
        self.assertFalse(self.delivery_notifications(tag_order).exists())

        missing, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-NO-SHIPMENT",
                posted_at=now.isoformat(),
            )
        )
        result = apply_webhook_event(missing.pk)
        self.assertEqual(result["status"], "ignored")
        missing.refresh_from_db()
        self.assertEqual(missing.processing_status, "ignored")
        self.assertFalse(self.delivery_notifications(self.order).exists())

    def test_non_email_event_cannot_apply_posted_or_delivered(self):
        order, shipment = self.make_order_shipment(
            remote_order_id="ME-MISMATCH", status="pending"
        )
        now = timezone.now().replace(microsecond=0)
        event, _ = self.store_event(
            self.posted_payload(
                event="order.pending",
                remote_id="ME-MISMATCH",
                status="posted",
                posted_at=now.isoformat(),
                created_at=now.isoformat(),
            )
        )
        self.assertEqual(event.status, "pending")
        result = apply_webhook_event(event.pk)
        self.assertEqual(result["status"], "ok")
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "pending")
        self.assertIsNone(shipment.posted_at)
        self.assertFalse(self.delivery_notifications(order).exists())

        cancelled, _ = self.store_event(
            self.posted_payload(
                event="order.cancelled",
                remote_id="ME-MISMATCH",
                status="delivered",
                delivered_at=now.isoformat(),
                canceled_at=now.isoformat(),
            )
        )
        self.assertEqual(cancelled.status, "cancelled")
        result = apply_webhook_event(cancelled.pk)
        self.assertEqual(result["status"], "ok")
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "cancelled")
        self.assertIsNone(shipment.delivered_at)
        self.assertFalse(self.delivery_notifications(order).exists())

    def test_stale_same_status_protocol_update_is_ignored(self):
        now = timezone.now().replace(microsecond=0)
        t0 = now - timedelta(hours=2)
        t1 = now - timedelta(hours=1)
        t2 = now - timedelta(minutes=30)
        t3 = now - timedelta(minutes=10)
        order, shipment = self.make_order_shipment(
            remote_order_id="ME-PROTO", status="pending"
        )
        first_post, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-PROTO",
                protocol="PROTO-1",
                posted_at=t1.isoformat(),
            )
        )
        apply_webhook_event(first_post.pk)
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "posted")
        self.assertEqual(shipment.protocol, "PROTO-1")
        version = shipment.version
        self.assertEqual(self.delivery_notifications(order).count(), 1)

        stale_post, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-PROTO",
                protocol="PROTO-STALE",
                posted_at=t0.isoformat(),
            )
        )
        result = apply_webhook_event(stale_post.pk)
        self.assertEqual(result["status"], "ok")
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "posted")
        self.assertEqual(shipment.protocol, "PROTO-1")
        self.assertEqual(shipment.version, version)
        self.assertEqual(self.delivery_notifications(order).count(), 1)

        delivered, _ = self.store_event(
            self.posted_payload(
                event="order.delivered",
                remote_id="ME-PROTO",
                status="delivered",
                protocol="PROTO-DELIVERED",
                delivered_at=t2.isoformat(),
            )
        )
        apply_webhook_event(delivered.pk)
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "delivered")
        self.assertEqual(shipment.protocol, "PROTO-DELIVERED")
        version = shipment.version
        self.assertEqual(self.delivery_notifications(order).count(), 2)

        stale_delivered, _ = self.store_event(
            self.posted_payload(
                event="order.delivered",
                remote_id="ME-PROTO",
                status="delivered",
                protocol="PROTO-STALE-DELIVERED",
                delivered_at=t3.isoformat(),
            )
        )
        result = apply_webhook_event(stale_delivered.pk)
        self.assertEqual(result["status"], "ok")
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "delivered")
        self.assertEqual(shipment.protocol, "PROTO-DELIVERED")
        self.assertEqual(shipment.version, version)
        self.assertEqual(self.delivery_notifications(order).count(), 2)

    def test_tag_only_events_include_tags_in_dedupe_key(self):
        now = timezone.now().replace(microsecond=0)
        first_tag = cart_tag(uuid.uuid4(), 1, 0)
        second_tag = cart_tag(uuid.uuid4(), 1, 0)
        first_payload = self.posted_payload(
            remote_id="",
            tags=[first_tag],
            posted_at=now.isoformat(),
        )
        second_payload = self.posted_payload(
            remote_id="",
            tags=[second_tag],
            posted_at=now.isoformat(),
        )
        first_event, first_created = self.store_event(first_payload)
        second_event, second_created = self.store_event(second_payload)
        self.assertTrue(first_created)
        self.assertTrue(second_created)
        self.assertNotEqual(first_event.dedupe_key, second_event.dedupe_key)
        duplicate, duplicate_created = self.store_event(first_payload)
        self.assertFalse(duplicate_created)
        self.assertEqual(duplicate.pk, first_event.pk)

    def test_out_of_order_and_terminal_events_do_not_regress_or_resend(self):
        now = timezone.now().replace(microsecond=0)
        t0 = now - timedelta(hours=2)
        t1 = now - timedelta(hours=1)
        t2 = now - timedelta(minutes=30)
        t3 = now - timedelta(minutes=10)

        order, shipment = self.make_order_shipment(
            remote_order_id="ME-OOO", status="pending"
        )
        delivered, _ = self.store_event(
            self.posted_payload(
                event="order.delivered",
                remote_id="ME-OOO",
                status="delivered",
                delivered_at=t2.isoformat(),
            )
        )
        apply_webhook_event(delivered.pk)
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "delivered")
        self.assertEqual(shipment.delivered_at, t2)
        notifications = self.delivery_notifications(order)
        self.assertEqual(notifications.count(), 2)

        old_posted, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-OOO",
                posted_at=t1.isoformat(),
            )
        )
        result = apply_webhook_event(old_posted.pk)
        self.assertEqual(result["status"], "ok")
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "delivered")
        self.assertIsNone(shipment.posted_at)
        self.assertEqual(notifications.count(), 2)

        cancelled, _ = self.store_event(
            self.posted_payload(
                event="order.cancelled",
                remote_id="ME-OOO",
                status="cancelled",
                canceled_at=t3.isoformat(),
            )
        )
        apply_webhook_event(cancelled.pk)
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "delivered")
        self.assertIsNone(shipment.cancelled_at)
        self.assertEqual(notifications.count(), 2)

        # Duplicate status does not enqueue another email.
        dup_order, dup_shipment = self.make_order_shipment(
            remote_order_id="ME-DUP", status="pending"
        )
        first_post, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-DUP",
                posted_at=t1.isoformat(),
            )
        )
        apply_webhook_event(first_post.pk)
        dup_shipment.refresh_from_db()
        self.assertEqual(dup_shipment.status, "posted")
        self.assertEqual(
            self.delivery_notifications(dup_order).count(), 1
        )
        later_post, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-DUP",
                posted_at=t2.isoformat(),
            )
        )
        apply_webhook_event(later_post.pk)
        self.assertEqual(
            self.delivery_notifications(dup_order).count(), 1
        )

        # Exception states follow the matrix and never trigger new emails.
        exc_order, exc_shipment = self.make_order_shipment(
            remote_order_id="ME-EXC", status="posted"
        )
        for index, status in enumerate(("undelivered", "paused", "suspended")):
            event, _ = self.store_event(
                self.posted_payload(
                    event=f"order.{status}",
                    remote_id="ME-EXC",
                    status=status,
                    created_at=(t1 + timedelta(minutes=index)).isoformat(),
                )
            )
            apply_webhook_event(event.pk)
            exc_shipment.refresh_from_db()
            self.assertEqual(exc_shipment.status, status)
            self.assertFalse(
                self.delivery_notifications(exc_order).exists()
            )

        # Cancelling one volume excludes it; remaining delivered volume sends
        # delivered email through re-evaluation.
        cancel_order, _ = self.make_order_shipment(
            remote_order_id="ME-C0", volume_index=0, status="delivered"
        )
        cancel_shipment = MelhorEnvioShipment.objects.create(
            order=cancel_order,
            environment="sandbox",
            attempt=1,
            volume_index=1,
            status="posted",
            remote_order_id="ME-C1",
        )
        self.assertFalse(self.delivery_notifications(cancel_order).exists())
        cancel_event, _ = self.store_event(
            self.posted_payload(
                event="order.cancelled",
                remote_id="ME-C1",
                status="cancelled",
                canceled_at=t3.isoformat(),
            )
        )
        apply_webhook_event(cancel_event.pk)
        cancel_shipment.refresh_from_db()
        self.assertEqual(cancel_shipment.status, "cancelled")
        self.assertTrue(
            self.delivery_notifications(cancel_order).filter(
                kind=OrderEmailNotification.Kind.DELIVERED
            ).exists()
        )
        self.assertTrue(
            self.delivery_notifications(cancel_order).filter(
                kind=OrderEmailNotification.Kind.POSTED
            ).exists()
        )

    def test_process_task_retries_database_errors_and_cleanup_removes_old_events(
        self,
    ):
        sentinel = RuntimeError("retry-called")
        with patch(
            "shipping.tasks.apply_webhook_event",
            side_effect=DatabaseError("database unavailable"),
        ), patch.object(
            process_melhor_envio_webhook_event,
            "retry",
            side_effect=sentinel,
        ) as retry:
            with self.assertRaises(RuntimeError) as caught:
                process_melhor_envio_webhook_event.run(str(uuid.uuid4()))
        self.assertIs(caught.exception, sentinel)
        retry.assert_called_once()
        self.assertEqual(
            retry.call_args.kwargs["max_retries"],
            settings.MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS - 1,
        )
        self.assertGreaterEqual(retry.call_args.kwargs["countdown"], 1)

        with self.settings(MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS=2), patch(
            "shipping.tasks.apply_webhook_event",
            side_effect=DatabaseError("database unavailable"),
        ), patch.object(
            process_melhor_envio_webhook_event,
            "retry",
            side_effect=sentinel,
        ) as limited_retry:
            with self.assertRaises(RuntimeError) as limited_caught:
                process_melhor_envio_webhook_event.run(str(uuid.uuid4()))
        self.assertIs(limited_caught.exception, sentinel)
        limited_retry.assert_called_once()
        self.assertEqual(limited_retry.call_args.kwargs["max_retries"], 1)

        with self.settings(MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS=2), patch(
            "shipping.tasks.apply_webhook_event",
            side_effect=DatabaseError("database unavailable"),
        ), patch.object(
            process_melhor_envio_webhook_event, "retry"
        ) as exhausted_retry:
            process_melhor_envio_webhook_event.push_request(retries=1)
            try:
                exhausted = process_melhor_envio_webhook_event.run(
                    str(uuid.uuid4())
                )
            finally:
                process_melhor_envio_webhook_event.pop_request()
        exhausted_retry.assert_not_called()
        self.assertEqual(
            exhausted,
            {"status": "failed", "code": "webhook_retry_exhausted"},
        )

        with patch(
            "shipping.tasks.apply_webhook_event",
            return_value={"status": "ok"},
        ):
            self.assertEqual(
                process_melhor_envio_webhook_event.run(str(uuid.uuid4())),
                {"status": "ok"},
            )
        with patch(
            "shipping.tasks.apply_webhook_event",
            return_value={"status": "ignored"},
        ):
            self.assertEqual(
                process_melhor_envio_webhook_event.run(str(uuid.uuid4())),
                {"status": "ignored"},
            )

        # Database failure inside apply marks the event failed and retryable.
        now = timezone.now()
        shipment = self.make_shipment(
            remote_order_id="ME-DB-ERR", status="pending"
        )
        event, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-DB-ERR",
                posted_at=now.isoformat(),
            )
        )
        with patch(
            "shipping.webhook_services.apply_shipment_status",
            side_effect=DatabaseError("write failed"),
        ):
            with self.assertRaises(DatabaseError):
                apply_webhook_event(event.pk, now=now)
        event.refresh_from_db()
        shipment.refresh_from_db()
        self.assertEqual(event.processing_status, "failed")
        self.assertGreaterEqual(event.attempts, 1)
        self.assertEqual(event.last_error_code, "database_error")
        self.assertEqual(shipment.status, "pending")

        result = apply_webhook_event(event.pk, now=now + timedelta(seconds=1))
        self.assertEqual(result["status"], "ok")
        event.refresh_from_db()
        shipment.refresh_from_db()
        self.assertEqual(event.processing_status, "processed")
        self.assertEqual(shipment.status, "posted")

        # Configured max attempts marks the last retryable failure as
        # exhausted and keeps the event failed rather than stuck.
        _exhaust_order, exhaust_shipment = self.make_order_shipment(
            remote_order_id="ME-DB-EXHAUST", status="pending"
        )
        exhaust_event, _ = self.store_event(
            self.posted_payload(
                remote_id="ME-DB-EXHAUST",
                posted_at=(now + timedelta(seconds=2)).isoformat(),
            )
        )
        with self.settings(MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS=2):
            for expected_attempt, expected_code in (
                (1, "database_error"),
                (2, "webhook_retry_exhausted"),
            ):
                with patch(
                    "shipping.webhook_services.apply_shipment_status",
                    side_effect=DatabaseError("write failed"),
                ):
                    with self.assertRaises(DatabaseError):
                        apply_webhook_event(exhaust_event.pk, now=now)
                exhaust_event.refresh_from_db()
                self.assertEqual(exhaust_event.attempts, expected_attempt)
                self.assertEqual(
                    exhaust_event.last_error_code, expected_code
                )
                self.assertEqual(
                    exhaust_event.processing_status, "failed"
                )
        exhaust_shipment.refresh_from_db()
        self.assertEqual(exhaust_shipment.status, "pending")

        old = now - timedelta(days=31)
        recent = now - timedelta(days=1)

        def make_event(key, status, received_at):
            return MelhorEnvioWebhookEvent.objects.create(
                dedupe_key=key,
                event="order.posted",
                remote_order_id=key,
                status="posted",
                processing_status=status,
                received_at=received_at,
            )

        old_processed = make_event("old-processed", "processed", old)
        old_ignored = make_event("old-ignored", "ignored", old)
        old_failed = make_event("old-failed", "failed", old)
        old_received = make_event("old-received", "received", old)
        old_processing = make_event("old-processing", "processing", old)
        recent_processed = make_event("recent-processed", "processed", recent)
        recent_ignored = make_event("recent-ignored", "ignored", recent)
        deleted = cleanup_webhook_events(now=now)
        self.assertEqual(deleted, 2)
        remaining = set(MelhorEnvioWebhookEvent.objects.values_list("pk", flat=True))
        self.assertNotIn(old_processed.pk, remaining)
        self.assertNotIn(old_ignored.pk, remaining)
        for preserved in (
            old_failed,
            old_received,
            old_processing,
            recent_processed,
            recent_ignored,
            event,
        ):
            self.assertIn(preserved.pk, remaining)

        self.assertIn(
            "shipping.tasks.process_melhor_envio_webhook_event", app.tasks
        )
        self.assertIn(
            "shipping.tasks.cleanup_melhor_envio_webhook_events", app.tasks
        )
        beat = settings.CELERY_BEAT_SCHEDULE["melhor_envio_cleanup_webhooks"]
        self.assertEqual(
            beat["task"], "shipping.tasks.cleanup_melhor_envio_webhook_events"
        )
        self.assertEqual(set(beat["schedule"].minute), {45})
        self.assertEqual(set(beat["schedule"].hour), {4})

        with patch(
            "shipping.tasks.cleanup_webhook_events", return_value=3
        ) as cleanup:
            self.assertEqual(cleanup_melhor_envio_webhook_events.run(), 3)
        cleanup.assert_called_once_with()


class WebhookServiceUnitTests(SimpleTestCase):
    def test_verify_signature_accepts_base64_and_hex_and_rejects_invalid(self):
        body = b'{"event":"order.posted","data":{"id":"1"}}'
        secret = "unit-secret"
        digest = hmac.new(
            secret.encode("utf-8"), body, hashlib.sha256
        ).digest()
        self.assertTrue(verify_signature(body, base64.b64encode(digest).decode(), secret))
        unpadded = base64.b64encode(digest).decode().rstrip("=")
        self.assertTrue(verify_signature(body, unpadded, secret))
        self.assertTrue(verify_signature(body, digest.hex(), secret))
        self.assertTrue(verify_signature(body, digest.hex().upper(), secret))
        self.assertFalse(verify_signature(body, "wrong", secret))
        self.assertFalse(verify_signature(body, "", secret))
        self.assertFalse(verify_signature(body, digest.hex(), ""))
        self.assertFalse(verify_signature(b"", digest.hex(), secret))
        self.assertFalse(verify_signature(body, None, secret))
        self.assertFalse(verify_signature(body, "!!!", secret))
        self.assertFalse(verify_signature(body, digest.hex(), "other-secret"))

    def test_parse_webhook_payload_is_strict_json_and_bounded(self):
        valid = {
            "event": "order.posted",
            "data": {"id": "ME-1", "status": "posted"},
        }
        parsed = parse_webhook_payload(json.dumps(valid).encode("utf-8"))
        self.assertEqual(parsed["event"], "order.posted")
        for raw in (
            b"",
            b"not-json",
            b"[]",
            b'"text"',
            b'{"event":"order.posted"}',
            b'{"event":"order.posted","data":[]}',
            b'{"event":"","data":{}}',
            b'{"event":"order.posted","data":{"id":"x"*65}}',
            json.dumps(
                {
                    "event": "order.posted",
                    "data": {"id": "ME-1", "tags": [f"t{i}" for i in range(21)]},
                }
            ).encode("utf-8"),
        ):
            with self.subTest(raw=raw[:60]):
                with self.assertRaises(ValueError):
                    parse_webhook_payload(raw)

    def test_settings_and_deploy_documentation_expose_webhook_configuration(self):
        self.assertEqual(settings.MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES, 65536)
        self.assertEqual(settings.MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS, 30)
        self.assertEqual(settings.MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS, 5)
        deploy_dir = Path(settings.BASE_DIR).parent / "deploy"
        env_example = (deploy_dir / ".env.example").read_text(encoding="utf-8")
        readme = (deploy_dir / "README.md").read_text(encoding="utf-8")
        for key in (
            "MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES",
            "MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS",
            "MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS",
        ):
            self.assertIn(key, env_example)
            self.assertIn(key, readme)
        self.assertIn("/api/shipping/webhooks/melhor-envio/", readme)
