import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.utils import timezone

from orders.models import Order
from shipping.fulfillment_services import SHIPMENT_STATUS_LABELS
from shipping.models import MelhorEnvioShipment
from shipping.progress import (
    SHIPPING_PROGRESS_LABELS,
    classify_shipping_progress,
)
from shipping.tests.test_fulfillment_services import FulfillmentTestBase

from .utils import MANAGEMENT_ORDERS_URL, management_order_url


def fake_order(status="paid"):
    return SimpleNamespace(status=status)


def fake_shipment(
    status="pending",
    *,
    attempt=1,
    volume_index=0,
    posted_at=None,
    delivered_at=None,
):
    return SimpleNamespace(
        attempt=attempt,
        volume_index=volume_index,
        status=status,
        posted_at=posted_at,
        delivered_at=delivered_at,
    )


class ShippingProgressClassificationTests(SimpleTestCase):
    def classify(self, statuses, *, order_status="paid", **extra):
        shipments = [
            fake_shipment(status, volume_index=index, **extra)
            if isinstance(status, str)
            else fake_shipment(**status)
            for index, status in enumerate(statuses)
        ]
        return classify_shipping_progress(fake_order(order_status), shipments)

    def assertStage(self, progress, stage, alert=""):
        self.assertEqual(progress["stage"], stage)
        self.assertEqual(progress["label"], SHIPPING_PROGRESS_LABELS[stage])
        self.assertEqual(progress["alert"], alert)

    def test_generated_label_without_posting_is_not_shipped(self):
        progress = self.classify(["generated"])
        self.assertStage(progress, "label_generated")
        self.assertEqual(
            progress["label"], "Etiqueta gerada — ainda não enviado"
        )

    def test_posted_and_delivered_aggregation_for_multiple_volumes(self):
        self.assertStage(
            self.classify(["posted", "pending"]), "partially_posted"
        )
        self.assertStage(self.classify(["posted", "delivered"]), "posted")
        self.assertStage(self.classify(["delivered", "delivered"]), "delivered")
        self.assertStage(self.classify(["received", "generated"]), "label_generated")
        self.assertStage(self.classify(["released", "generated"]), "purchased")
        self.assertStage(self.classify(["pending", "released"]), "cart")

    def test_pre_posting_stages_and_unpaid_orders(self):
        self.assertStage(self.classify([], order_status="paid"), "not_started")
        self.assertStage(self.classify([], order_status="awaiting_payment"), "not_paid")
        self.assertStage(self.classify(["generated"], order_status="awaiting_payment"), "not_paid")
        self.assertStage(self.classify(["pending"]), "cart")
        self.assertStage(self.classify(["cart_preparing"]), "cart")
        self.assertStage(self.classify(["released"]), "purchased")

    def test_alert_states_are_distinct(self):
        cases = {
            "cart_failed": "Falha no carrinho",
            "cart_uncertain": "Carrinho incerto",
            "purchase_uncertain": "Compra incerta",
            "generate_uncertain": "Geração incerta",
            "undelivered": "Não entregue",
            "paused": "Envio pausado",
            "suspended": "Envio suspenso",
        }
        for status, alert in cases.items():
            with self.subTest(status=status):
                self.assertStage(self.classify([status]), "attention", alert)

    def test_alert_alongside_progress_stays_distinct(self):
        self.assertStage(
            self.classify(["posted", "generate_uncertain"]),
            "partially_posted",
            "Geração incerta",
        )
        self.assertStage(
            self.classify(["released", "cart_failed"]),
            "purchased",
            "Falha no carrinho",
        )

    def test_previous_failed_attempt_does_not_override_current_attempt(self):
        shipments = [
            fake_shipment("cart_failed", attempt=1, volume_index=0),
            fake_shipment("cancelled", attempt=1, volume_index=1),
            fake_shipment("generated", attempt=2, volume_index=0),
        ]
        progress = classify_shipping_progress(fake_order(), shipments)
        self.assertStage(progress, "label_generated")

    def test_contradictory_history_requires_review(self):
        now = timezone.now()
        progress = self.classify(
            [{"status": "generated", "posted_at": now}]
        )
        self.assertStage(progress, "review", "Histórico de envio contraditório.")
        progress = self.classify(
            [{"status": "posted", "delivered_at": now}]
        )
        self.assertStage(progress, "review", "Histórico de envio contraditório.")
        progress = self.classify(
            [{
                "status": "delivered",
                "posted_at": now,
                "delivered_at": now - timedelta(hours=1),
            }]
        )
        self.assertStage(progress, "review", "Histórico de envio contraditório.")

    def test_cancelled_and_expired_volumes_are_not_eligible(self):
        self.assertStage(
            self.classify(["delivered", "cancelled"]), "delivered"
        )
        self.assertStage(
            self.classify(["cancelled", "expired"]),
            "attention",
            "Envio cancelado",
        )
        self.assertStage(
            self.classify(["expired"]), "attention", "Envio expirado"
        )


class ManagementShippingProgressAPITests(FulfillmentTestBase):
    def setUp(self):
        super().setUp()
        self.admin = self.create_user(
            "admin-shipping-progress@example.com", verified=True
        )
        self.grant_admin(self.admin)
        self.client.force_login(self.admin)

    def make_synthetic_order(self, *, status="paid", created_at=None):
        source = self.order
        order = Order.objects.create(
            user=source.user,
            quote_id=source.quote_id,
            quote_option_id=source.quote_option_id,
            address_id=source.address_id,
            status=status,
            buyer_snapshot=source.buyer_snapshot,
            address_snapshot=source.address_snapshot,
            service_snapshot=source.service_snapshot,
            local_boxes_snapshot=source.local_boxes_snapshot,
            provider_packages_snapshot=source.provider_packages_snapshot,
            packages_link_snapshot=source.packages_link_snapshot,
            quote_fingerprint="a" * 64,
            packing_algorithm_version=source.packing_algorithm_version,
            packing_settings_version=source.packing_settings_version,
            subtotal=source.subtotal,
            shipping_amount=source.shipping_amount,
            total=source.total,
            reservation_expires_at=source.reservation_expires_at,
        )
        if created_at is not None:
            Order.objects.filter(pk=order.pk).update(created_at=created_at)
        return order

    def add_shipment(self, order, status, *, attempt=1, volume_index=0, **extra):
        return MelhorEnvioShipment.objects.create(
            order=order,
            environment="sandbox",
            attempt=attempt,
            volume_index=volume_index,
            status=status,
            remote_order_id=f"ME-{uuid.uuid4().hex[:10]}",
            cart_price="20.00",
            **extra,
        )

    def get_list(self, query=""):
        return self.client.get(f"{MANAGEMENT_ORDERS_URL}{query}")

    def test_admin_list_shows_paid_and_generated_label_without_selling_as_shipped(
        self,
    ):
        self.add_shipment(self.order, "generated")
        response = self.get_list()
        self.assertEqual(response.status_code, 200, response.content)
        summary = response.json()["results"][0]
        self.assertEqual(summary["status"], "paid")
        self.assertEqual(summary["status_label"], "Pago")
        self.assertEqual(
            summary["shipping_progress"],
            {
                "stage": "label_generated",
                "label": "Etiqueta gerada — ainda não enviado",
                "alert": "",
            },
        )

    def test_admin_list_shows_multi_volume_stages(self):
        order = self.make_synthetic_order()
        self.add_shipment(order, "posted", volume_index=0)
        self.add_shipment(order, "pending", volume_index=1)
        response = self.get_list()
        by_id = {
            item["order_id"]: item for item in response.json()["results"]
        }
        self.assertEqual(
            by_id[str(order.pk)]["shipping_progress"]["stage"],
            "partially_posted",
        )

        MelhorEnvioShipment.objects.filter(order=order, volume_index=1).update(
            status="posted"
        )
        response = self.get_list()
        by_id = {
            item["order_id"]: item for item in response.json()["results"]
        }
        self.assertEqual(
            by_id[str(order.pk)]["shipping_progress"]["stage"], "posted"
        )

        MelhorEnvioShipment.objects.filter(order=order).update(
            status="delivered"
        )
        response = self.get_list()
        by_id = {
            item["order_id"]: item for item in response.json()["results"]
        }
        self.assertEqual(
            by_id[str(order.pk)]["shipping_progress"]["stage"], "delivered"
        )

    def test_admin_list_handles_failed_uncertain_and_old_attempts(self):
        failed = self.make_synthetic_order()
        self.add_shipment(failed, "cart_failed")
        uncertain = self.make_synthetic_order()
        self.add_shipment(uncertain, "purchase_uncertain")
        retried = self.make_synthetic_order()
        self.add_shipment(retried, "cart_failed", attempt=1, volume_index=0)
        self.add_shipment(retried, "cancelled", attempt=1, volume_index=1)
        self.add_shipment(retried, "generated", attempt=2, volume_index=0)
        response = self.get_list()
        by_id = {
            item["order_id"]: item["shipping_progress"]
            for item in response.json()["results"]
        }
        self.assertEqual(by_id[str(failed.pk)]["stage"], "attention")
        self.assertEqual(by_id[str(failed.pk)]["alert"], "Falha no carrinho")
        self.assertEqual(by_id[str(uncertain.pk)]["alert"], "Compra incerta")
        self.assertEqual(by_id[str(retried.pk)]["stage"], "label_generated")

    def test_admin_list_keeps_unpaid_and_no_shipment_distinct(self):
        unpaid = self.make_synthetic_order(status="awaiting_payment")
        unpaid.refresh_from_db()
        self.assertEqual(unpaid.status, "awaiting_payment")
        response = self.get_list()
        by_id = {
            item["order_id"]: item for item in response.json()["results"]
        }
        self.assertEqual(
            by_id[str(unpaid.pk)]["shipping_progress"]["stage"], "not_paid"
        )
        self.assertNotEqual(
            by_id[str(unpaid.pk)]["shipping_progress"]["stage"],
            "not_started",
        )
        self.assertEqual(
            by_id[str(self.order.pk)]["shipping_progress"]["stage"],
            "not_started",
        )

    def test_admin_list_filters_combine_authorize_and_paginate_before_slicing(
        self,
    ):
        self.client.logout()
        self.assertEqual(self.get_list().status_code, 401)
        plain = self.create_user(
            "plain-shipping-progress@example.com", verified=True
        )
        self.client.force_login(plain)
        self.assertEqual(self.get_list().status_code, 403)
        self.client.force_login(self.admin)

        base = timezone.now() - timedelta(days=1)
        label_orders = []
        for index in range(23):
            order = self.make_synthetic_order(
                created_at=base + timedelta(minutes=index)
            )
            self.add_shipment(order, "generated")
            label_orders.append(order)
        delivered = self.make_synthetic_order(created_at=base)
        self.add_shipment(delivered, "delivered")

        response = self.get_list(
            "?shipping=label_generated&status=paid&page=2&page_size=5"
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["count"], 23)
        self.assertEqual(body["pages"], 5)
        self.assertEqual(body["page"], 2)
        self.assertEqual(len(body["results"]), 5)
        self.assertTrue(
            all(
                item["shipping_progress"]["stage"] == "label_generated"
                for item in body["results"]
            )
        )
        self.assertTrue(
            all(item["status"] == "paid" for item in body["results"])
        )
        created_values = [
            item["created_at"] for item in body["results"]
        ]
        self.assertEqual(created_values, sorted(created_values, reverse=True))
        first_page = self.get_list(
            "?shipping=label_generated&status=paid&page=1&page_size=5"
        ).json()["results"]
        self.assertFalse(
            {item["order_id"] for item in first_page}
            & {item["order_id"] for item in body["results"]}
        )

        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        response = self.get_list(
            f"?shipping=label_generated&created_from={yesterday.isoformat()}"
            f"&created_to={today.isoformat()}"
        )
        self.assertEqual(response.json()["count"], 23)
        response = self.get_list(
            f"?shipping=label_generated&created_from={today.isoformat()}"
            f"&created_to={today.isoformat()}"
        )
        self.assertEqual(response.json()["count"], 0)

        response = self.get_list("?shipping=not_shipped&status=paid")
        self.assertEqual(response.json()["count"], 24)
        self.assertNotIn(
            str(delivered.pk),
            {item["order_id"] for item in response.json()["results"]},
        )

        response = self.get_list("?shipping=posted")
        self.assertEqual(response.json()["count"], 0)

        invalid = self.get_list("?shipping=unknown")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["code"], "validation_error")
        self.assertIn("shipping", invalid.json()["fields"])

    def test_admin_list_prefetches_shipments_without_n_plus_one(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        orders = []
        for index in range(6):
            orders.append(self.make_synthetic_order(
                created_at=timezone.now() + timedelta(seconds=index + 1)
            ))
        with CaptureQueriesContext(connection) as baseline:
            response = self.get_list("?page=1&page_size=7")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["results"]), 7)
        for order in orders:
            self.add_shipment(order, "generated")
        with CaptureQueriesContext(connection) as with_shipments:
            response = self.get_list("?page=1&page_size=7")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["results"]), 7)
        self.assertEqual(len(baseline), len(with_shipments))

    def test_admin_list_is_private_without_pii_and_does_not_mutate_on_read(
        self,
    ):
        stale_since = timezone.now() - timedelta(hours=1)
        stale = self.add_shipment(
            self.order,
            "cart_preparing",
            lease_expires_at=stale_since,
        )
        response = self.get_list()
        self.assertEqual(response.status_code, 200)
        self.assert_no_store(response)
        text = json.dumps(response.json())
        for forbidden in (
            "52998224725",
            "Ana Silva",
            "Avenida Paulista",
            "fixture-quote-access",
            "fixture-quote-refresh",
        ):
            self.assertNotIn(forbidden, text)
        stale.refresh_from_db()
        self.assertEqual(stale.status, "cart_preparing")
        self.assertEqual(stale.lease_expires_at, stale_since)
        progress = response.json()["results"][0]["shipping_progress"]
        self.assertEqual(progress["stage"], "cart")

        with patch(
            "shipping.fulfillment_services.shipment_capabilities",
            side_effect=AssertionError("must not call capabilities when listing"),
        ):
            with patch(
                "shipping.fulfillment_services.get_melhor_envio_runtime",
                side_effect=AssertionError("must not call provider runtime"),
            ):
                response = self.get_list()
        self.assertEqual(response.status_code, 200)
        detail = self.client.get(management_order_url(self.order.pk))
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("shipping_progress", detail.json()["order"])
        self.assertIn("melhor_envio", detail.json()["order"])
        self.assertEqual(
            detail.json()["order"]["melhor_envio"]["shipments"][0]["status_label"],
            SHIPMENT_STATUS_LABELS["cart_uncertain"],
        )
