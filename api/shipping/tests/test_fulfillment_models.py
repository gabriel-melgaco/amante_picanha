from decimal import Decimal

from django.contrib import admin
from django.db import IntegrityError, transaction
from django.test import TestCase

from orders.models import Order
from orders.tests.utils import OrderAPITestBase
from shipping.models import MelhorEnvioShipment, MelhorEnvioWebhookEvent


class MelhorEnvioShipmentModelTests(OrderAPITestBase):
    def setUp(self):
        super().setUp()
        listing, variant = self.make_single()
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([self.single_item(listing, variant)])
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(
            response.status_code, 201, response.content.decode()
        )
        self.order = Order.objects.get(
            pk=response.json()["order"]["order_id"]
        )

    def shipment_values(self, **overrides):
        values = {
            "order": self.order,
            "environment": "sandbox",
            "attempt": 1,
            "volume_index": 0,
            "status": "cart_preparing",
        }
        values.update(overrides)
        return values

    def test_shipment_defaults_unique_attempt_volume_and_constraints(self):
        shipment = MelhorEnvioShipment.objects.create(
            **self.shipment_values(remote_order_id="ME-1")
        )
        self.assertEqual(shipment.status, "cart_preparing")
        self.assertEqual(shipment.version, 0)
        self.assertEqual(shipment.invoice_key, "")
        self.assertEqual(shipment.protocol, "")
        self.assertEqual(shipment.tracking_code, "")
        self.assertEqual(shipment.tracking_url, "")
        self.assertEqual(shipment.last_error_code, "")
        self.assertIsNotNone(shipment.created_at)
        self.assertIsNotNone(shipment.updated_at)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioShipment.objects.create(
                    **self.shipment_values(remote_order_id="ME-2")
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioShipment.objects.create(
                    **self.shipment_values(
                        attempt=2,
                        volume_index=0,
                        remote_order_id="ME-1",
                    )
                )

        invalid_cases = [
            {"status": "invalid"},
            {"attempt": 0},
            {"volume_index": -1},
            {"cart_price": Decimal("-0.01")},
            {"purchase_price": Decimal("-0.01")},
            {"remote_order_id": ""},
        ]
        for index, changes in enumerate(invalid_cases):
            with self.subTest(changes=changes):
                values = self.shipment_values(
                    attempt=index + 2,
                    volume_index=0,
                    remote_order_id=None,
                )
                values.update(changes)
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        MelhorEnvioShipment.objects.create(**values)


class MelhorEnvioWebhookEventModelTests(TestCase):
    def event_values(self, **overrides):
        values = {
            "dedupe_key": "event-1",
            "event": "order.posted",
            "remote_order_id": "ME-1",
            "status": "posted",
        }
        values.update(overrides)
        return values

    def test_webhook_event_defaults_and_dedupe_constraint(self):
        event = MelhorEnvioWebhookEvent.objects.create(
            **self.event_values()
        )
        self.assertEqual(event.processing_status, "received")
        self.assertEqual(event.attempts, 0)
        self.assertEqual(event.last_error_code, "")
        self.assertIsNotNone(event.received_at)
        self.assertIsNone(event.processed_at)
        self.assertEqual(event.payload, {})

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioWebhookEvent.objects.create(
                    **self.event_values()
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MelhorEnvioWebhookEvent.objects.create(
                    **self.event_values(
                        dedupe_key="event-2",
                        processing_status="invalid",
                    )
                )


class MelhorEnvioFulfillmentAdminTests(TestCase):
    def test_admin_registers_readonly_models_without_tokens(self):
        for model in (MelhorEnvioShipment, MelhorEnvioWebhookEvent):
            model_admin = admin.site._registry[model]
            self.assertFalse(model_admin.has_add_permission(None))
            self.assertFalse(model_admin.has_delete_permission(None))
            fields = set(model_admin.fields or ())
            readonly = set(model_admin.readonly_fields or ())
            self.assertEqual(fields, readonly)
            for field in fields | readonly:
                self.assertNotIn("ciphertext", field)
                self.assertNotIn("secret", field)
                self.assertNotIn("token", field)
                self.assertNotIn(field, {"access_token", "refresh_token"})
            self.assertNotIn("payload", fields)
            self.assertNotIn("payload", readonly)
