import json
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.db import DatabaseError
from django.utils import timezone

from orders.models import Order
from orders.tests.utils import management_cancel_order_url, management_order_url
from orders.tests.utils import cancel_order_url, order_url
from shipping.errors import MelhorEnvioDomainError, ShippingValidationError
from shipping.fulfillment_services import SHIPMENT_STATUS_LABELS
from shipping.melhor_envio import CartShipmentInfo, MelhorEnvioUnprocessable
from shipping.models import MelhorEnvioShipment
from shipping.tests.test_fulfillment_services import (
    INVOICE_KEY,
    FulfillmentTestBase,
)

BASE_DETAIL_KEYS = {
    "order_id",
    "status",
    "status_label",
    "fulfillment_method",
    "subtotal",
    "shipping_amount",
    "total",
    "created_at",
    "updated_at",
    "reservation_expires_at",
    "effective_expires_at",
    "payment_review_required",
    "paid_at",
    "expired_at",
    "cancelled_at",
    "payment",
    "buyer",
    "delivery_address",
    "service",
    "items",
    "local_boxes",
    "provider_packages",
    "packages_link",
    "packing_algorithm_version",
    "packing_settings_version",
    "timeline",
}
SUMMARY_KEYS = {
    "order_id",
    "status",
    "status_label",
    "fulfillment_method",
    "subtotal",
    "shipping_amount",
    "total",
    "item_count",
    "created_at",
    "reservation_expires_at",
    "payment",
}
MELHOR_ENVIO_KEYS = {
    "version",
    "attempt",
    "invoice_key",
    "price_mismatch",
    "blocked_code",
    "can_add_to_cart",
    "can_purchase",
    "can_generate",
    "can_print",
    "can_sync",
    "can_discard_uncertain",
    "shipments",
}
SHIPMENT_KEYS = {
    "id",
    "attempt",
    "volume_index",
    "status",
    "status_label",
    "remote_order_id",
    "protocol",
    "cart_price",
    "purchase_price",
    "tracking_code",
    "tracking_url",
    "last_error_code",
    "status_changed_at",
    "created_at",
    "updated_at",
}
ACTION_BODIES = {
    "cart": {},
    "discard-uncertain": {"confirm": True},
    "purchase": {"confirm": True},
    "generate": {},
    "print": {},
    "sync": {},
}
EXTRA_FIELD_BODIES = {
    "cart": {"invoice_key": "", "extra": True},
    "discard-uncertain": {"confirm": True, "extra": True},
    "purchase": {"confirm": True, "extra": True},
    "generate": {"extra": True},
    "print": {"extra": True},
    "sync": {"extra": True},
}


class FulfillmentAPITestBase(FulfillmentTestBase):
    def setUp(self):
        super().setUp()
        self.admin = self.create_user(
            "admin-fulfillment-api@example.com", verified=True
        )
        self.grant_admin(self.admin)
        self.client.force_login(self.admin)

    def action_url(self, order_id, action):
        return (
            f"/api/management/orders/{order_id}/melhor-envio/{action}/"
        )

    def post_action(self, path, payload, *, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.post(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def refreshed_order(self):
        return Order.objects.get(pk=self.order.pk)


class FulfillmentAPIAuthAndContractTests(FulfillmentAPITestBase):
    def test_admin_auth_csrf_and_order_ownership(self):
        paths = {
            action: self.action_url(self.order.pk, action)
            for action in ACTION_BODIES
        }
        self.client.logout()
        token = self.csrf_token()
        for action, path in paths.items():
            with self.subTest(phase="anonymous", action=action):
                response = self.post_action(
                    path, ACTION_BODIES[action], token=token
                )
                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json()["code"], "authentication_required"
                )
                self.assert_no_store(response)

        plain = self.create_user(
            "plain-fulfillment-api@example.com", verified=True
        )
        self.client.force_login(plain)
        token = self.csrf_token()
        for action, path in paths.items():
            with self.subTest(phase="plain", action=action):
                response = self.post_action(
                    path, ACTION_BODIES[action], token=token
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    response.json()["code"], "admin_access_denied"
                )

        self.client.force_login(self.admin)
        token = self.csrf_token()
        response = self.client.post(
            paths["cart"],
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
        self.assert_no_store(response)

        for action, path in paths.items():
            with self.subTest(phase="get", action=action):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 405)
                self.assertEqual(
                    response.json()["code"], "method_not_allowed"
                )
                self.assert_no_store(response)

        missing = uuid.uuid4()
        for action in ACTION_BODIES:
            with self.subTest(phase="missing", action=action):
                response = self.post_action(
                    self.action_url(missing, action),
                    ACTION_BODIES[action],
                    token=token,
                )
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["code"], "order_not_found")
                self.assert_no_store(response)

        for action, path in paths.items():
            with self.subTest(phase="extra", action=action):
                response = self.post_action(
                    path, EXTRA_FIELD_BODIES[action], token=token
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertIn("non_field_errors", response.json()["fields"])
                self.assert_no_store(response)

    def test_cart_endpoint_accepts_optional_invoice_key_and_returns_order_detail(
        self,
    ):
        shipment = self.make_shipment(
            order=self.order,
            attempt=1,
            volume_index=0,
            status="pending",
            remote_order_id="ME-API-1",
            protocol="PROTO-API-1",
            cart_price=Decimal("20.00"),
            tracking_code="AB123BR",
            tracking_url="https://rastreio.example.com/AB123BR",
            version=2,
        )
        url = self.action_url(self.order.pk, "cart")
        with patch(
            "shipping.fulfillment_services.add_order_to_cart",
            return_value=self.refreshed_order(),
        ) as service:
            response = self.post_action(url, {})
            self.assertEqual(response.status_code, 200, response.content)
            self.assert_no_store(response)
            service.assert_called_once_with(
                str(self.order.pk), invoice_key=""
            )
            body = response.json()
            self.assertEqual(set(body), {"order"})
            order = body["order"]
            self.assertEqual(
                set(order), BASE_DETAIL_KEYS | {"melhor_envio"}
            )
            summary = order["melhor_envio"]
            self.assertEqual(set(summary), MELHOR_ENVIO_KEYS)
            self.assertEqual(summary["version"], 2)
            self.assertEqual(summary["attempt"], 1)
            self.assertEqual(summary["invoice_key"], "")
            self.assertIs(summary["price_mismatch"], False)
            self.assertEqual(summary["blocked_code"], "")
            self.assertIs(summary["can_purchase"], True)
            self.assertIs(summary["can_sync"], True)
            self.assertIs(summary["can_add_to_cart"], False)
            self.assertIs(summary["can_generate"], False)
            self.assertIs(summary["can_print"], False)
            self.assertIs(summary["can_discard_uncertain"], False)
            self.assertEqual(len(summary["shipments"]), 1)
            serialized = summary["shipments"][0]
            self.assertEqual(set(serialized), SHIPMENT_KEYS)
            self.assertEqual(serialized["id"], str(shipment.pk))
            self.assertEqual(serialized["attempt"], 1)
            self.assertEqual(serialized["volume_index"], 0)
            self.assertEqual(serialized["status"], "pending")
            self.assertEqual(
                serialized["status_label"],
                SHIPMENT_STATUS_LABELS["pending"],
            )
            self.assertEqual(serialized["remote_order_id"], "ME-API-1")
            self.assertEqual(serialized["protocol"], "PROTO-API-1")
            self.assertEqual(serialized["cart_price"], "20.00")
            self.assertIsNone(serialized["purchase_price"])
            self.assertEqual(serialized["tracking_code"], "AB123BR")
            self.assertEqual(
                serialized["tracking_url"],
                "https://rastreio.example.com/AB123BR",
            )
            self.assertEqual(serialized["last_error_code"], "")
            self.assertIsNone(serialized["status_changed_at"])
            self.assertIsInstance(
                datetime.fromisoformat(serialized["created_at"]),
                datetime,
            )
            self.assertIsInstance(
                datetime.fromisoformat(serialized["updated_at"]),
                datetime,
            )
            text = response.content.decode()
            for forbidden in (
                "fixture-quote-access",
                "fixture-quote-refresh",
                "client-quote-secret-must-not-leak",
                "client-quote-id",
            ):
                self.assertNotIn(forbidden, text)

            service.reset_mock()
            response = self.post_action(url, {"invoice_key": INVOICE_KEY})
            self.assertEqual(response.status_code, 200)
            service.assert_called_once_with(
                str(self.order.pk), invoice_key=INVOICE_KEY
            )

            service.reset_mock()
            for bad in (
                {"invoice_key": "123"},
                {"invoice_key": 123},
                {"invoice_key": None},
            ):
                with self.subTest(bad=bad):
                    response = self.post_action(url, bad)
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("invoice_key", response.json()["fields"])
                    service.assert_not_called()

    def test_cart_validation_rejection_is_sanitized_not_unavailable_and_retries_as_new_attempt(
        self,
    ):
        calls = []

        class FakeClient:
            def __init__(self, config):
                pass

            def add_to_cart(self, access_token, payload):
                calls.append(payload)
                if len(calls) == 1:
                    raise MelhorEnvioUnprocessable(
                        "Requisição recusada.",
                        http_status=422,
                        validation_fields=(
                            "volumes",
                            "from.document",
                            "token",
                            "52998224725",
                        ),
                    )
                return CartShipmentInfo(
                    id="ME-API-CART-2",
                    protocol="PROTO-API-CART-2",
                    price=Decimal("20.00"),
                    status="pending",
                )

        url = self.action_url(self.order.pk, "cart")
        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient", FakeClient
        ):
            response = self.post_action(url, {})
            self.assertEqual(response.status_code, 422, response.content)
            self.assert_no_store(response)
            body = response.json()
            self.assertEqual(
                body["code"], "melhor_envio_provider_validation_error"
            )
            self.assertNotEqual(
                body["code"], "melhor_envio_provider_unavailable"
            )
            text = response.content.decode()
            for secret in (
                "52998224725",
                "token",
                "Rua",
                "fixture-quote-access",
                "fixture-quote-refresh",
            ):
                self.assertNotIn(secret, text)

            shipment = MelhorEnvioShipment.objects.get(order=self.order)
            self.assertEqual(shipment.status, "cart_failed")
            self.assertIsNone(shipment.remote_order_id)
            self.assertEqual(
                shipment.last_error_code,
                "melhor_envio_provider_validation_error",
            )
            self.assertEqual(shipment.last_error_http_status, 422)
            self.assertEqual(
                shipment.last_error_fields, ["from.document", "volumes"]
            )
            self.assertIsNotNone(shipment.last_error_at)
            self.assertIsNone(shipment.lease_expires_at)

            retry = self.post_action(url, {})
            self.assertEqual(retry.status_code, 200, retry.content)
            self.assertEqual(len(calls), 2)
            shipments = list(
                MelhorEnvioShipment.objects.filter(order=self.order).order_by(
                    "attempt", "volume_index"
                )
            )
            self.assertEqual([row.attempt for row in shipments], [1, 2])
            self.assertEqual(shipments[0].status, "cart_failed")
            self.assertEqual(shipments[1].status, "pending")
            self.assertEqual(shipments[1].remote_order_id, "ME-API-CART-2")
            self.assertEqual(shipments[1].last_error_code, "")
            self.assertIsNone(shipments[1].last_error_http_status)
            self.assertEqual(shipments[1].last_error_fields, [])
            summary = retry.json()["order"]["melhor_envio"]
            self.assertEqual(summary["attempt"], 2)
            self.assertEqual(len(summary["shipments"]), 1)
            self.assertEqual(
                summary["shipments"][0]["remote_order_id"], "ME-API-CART-2"
            )

    def test_purchase_discard_generate_sync_require_confirm_and_return_updated_order(
        self,
    ):
        self.make_shipment(
            order=self.order,
            status="released",
            remote_order_id="ME-SYNC-1",
            cart_price=Decimal("20.00"),
            purchase_price=Decimal("25.00"),
            version=1,
        )
        confirm_actions = {
            "discard-uncertain": (
                "shipping.fulfillment_services.discard_uncertain_cart"
            ),
            "purchase": (
                "shipping.fulfillment_services.purchase_order_shipments"
            ),
        }
        for action, target in confirm_actions.items():
            url = self.action_url(self.order.pk, action)
            with patch(target, return_value=self.refreshed_order()) as service:
                for bad in ({}, {"confirm": False}, {"confirm": 1}, {"confirm": "true"}):
                    with self.subTest(action=action, body=bad):
                        response = self.post_action(url, bad)
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(
                            response.json()["code"], "validation_error"
                        )
                        self.assertIn("confirm", response.json()["fields"])
                        service.assert_not_called()
                response = self.post_action(url, {"confirm": True})
                self.assertEqual(response.status_code, 200, response.content)
                self.assert_no_store(response)
                service.assert_called_once_with(
                    str(self.order.pk), confirm=True
                )
                body = response.json()
                self.assertEqual(set(body), {"order"})
                self.assertEqual(
                    set(body["order"]),
                    BASE_DETAIL_KEYS | {"melhor_envio"},
                )
                self.assertEqual(
                    body["order"]["melhor_envio"]["version"], 1
                )

        simple_actions = {
            "generate": "shipping.fulfillment_services.generate_order_labels",
            "sync": "shipping.fulfillment_services.sync_order_shipments",
        }
        for action, target in simple_actions.items():
            url = self.action_url(self.order.pk, action)
            with patch(target, return_value=self.refreshed_order()) as service:
                response = self.post_action(url, {})
                self.assertEqual(response.status_code, 200, response.content)
                self.assert_no_store(response)
                service.assert_called_once_with(str(self.order.pk))
                body = response.json()
                self.assertEqual(set(body), {"order"})
                self.assertIn("melhor_envio", body["order"])
            with patch(target, return_value=self.refreshed_order()) as service:
                response = self.client.post(
                    url,
                    data="",
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=self.csrf_token(),
                )
                self.assertEqual(response.status_code, 200, response.content)
                service.assert_called_once_with(str(self.order.pk))

    def test_action_errors_are_mapped_to_sanitized_responses(self):
        cases = [
            (
                "purchase",
                {"confirm": True},
                "shipping.fulfillment_services.purchase_order_shipments",
                MelhorEnvioDomainError(
                    "melhor_envio_purchase_uncertain",
                    "Compra do frete incerta.",
                    status=409,
                ),
                409,
                "melhor_envio_purchase_uncertain",
            ),
            (
                "generate",
                {},
                "shipping.fulfillment_services.generate_order_labels",
                MelhorEnvioDomainError(
                    "melhor_envio_provider_timeout",
                    "Tempo esgotado no provedor.",
                    status=504,
                ),
                504,
                "melhor_envio_provider_timeout",
            ),
            (
                "sync",
                {},
                "shipping.fulfillment_services.sync_order_shipments",
                ShippingValidationError(
                    {"non_field_errors": ["Dados inválidos."]}
                ),
                400,
                "validation_error",
            ),
            (
                "sync",
                {},
                "shipping.fulfillment_services.sync_order_shipments",
                DatabaseError("database unavailable"),
                409,
                "request_conflict",
            ),
        ]
        for action, payload, target, exc, status, code in cases:
            with self.subTest(action=action, code=code):
                url = self.action_url(self.order.pk, action)
                with patch(target, side_effect=exc):
                    response = self.post_action(url, payload)
                self.assertEqual(response.status_code, status)
                body = response.json()
                self.assertEqual(body["code"], code)
                self.assertIsInstance(body["detail"], str)
                self.assertTrue(body["detail"])
                self.assert_no_store(response)

    def test_print_returns_validated_url_and_never_persists_it(self):
        shipment = self.make_shipment(
            order=self.order,
            status="generated",
            remote_order_id="ME-PRINT-1",
            cart_price=Decimal("20.00"),
            version=1,
        )
        url = self.action_url(self.order.pk, "print")
        valid_url = "https://sandbox.melhorenvio.com.br/etiqueta/abc"
        order_before = (
            Order.objects.filter(pk=self.order.pk)
            .values("updated_at", "status", "paid_at")
            .get()
        )
        shipment_before = (
            MelhorEnvioShipment.objects.filter(pk=shipment.pk)
            .values("updated_at", "status", "tracking_code", "tracking_url")
            .get()
        )
        with patch(
            "shipping.fulfillment_services.print_melhor_envio_labels",
            return_value=valid_url,
        ) as client_print:
            response = self.post_action(url, {})
        self.assertEqual(response.status_code, 200, response.content)
        self.assert_no_store(response)
        self.assertEqual(response.json(), {"url": valid_url})
        client_print.assert_called_once_with(["ME-PRINT-1"])
        self.assertEqual(
            Order.objects.filter(pk=self.order.pk)
            .values("updated_at", "status", "paid_at")
            .get(),
            order_before,
        )
        self.assertEqual(
            MelhorEnvioShipment.objects.filter(pk=shipment.pk)
            .values("updated_at", "status", "tracking_code", "tracking_url")
            .get(),
            shipment_before,
        )

        with patch(
            "shipping.fulfillment_services.print_melhor_envio_labels",
            return_value="javascript:alert(1)",
        ):
            response = self.post_action(url, {})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["code"], "melhor_envio_invalid_response"
        )
        self.assert_no_store(response)
        self.assertEqual(
            Order.objects.filter(pk=self.order.pk)
            .values("updated_at", "status", "paid_at")
            .get(),
            order_before,
        )

        with patch(
            "shipping.fulfillment_services.print_melhor_envio_labels",
            return_value=valid_url,
        ) as client_print:
            response = self.client.post(
                url,
                data="",
                content_type="application/json",
                HTTP_X_CSRFTOKEN=self.csrf_token(),
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"url": valid_url})
        client_print.assert_called_once_with(["ME-PRINT-1"])

    def test_management_order_detail_serializes_shipment_summary_while_customer_detail_stays_unchanged(
        self,
    ):
        self.make_shipment(
            order=self.order,
            attempt=1,
            volume_index=0,
            status="pending",
            remote_order_id="ME-DETAIL-1",
            protocol="PROTO-DETAIL-1",
            cart_price=Decimal("20.00"),
            version=2,
        )
        detail = self.client.get(management_order_url(self.order.pk))
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assert_no_store(detail)
        managed = detail.json()["order"]
        self.assertEqual(
            set(managed), BASE_DETAIL_KEYS | {"melhor_envio"}
        )
        summary = managed["melhor_envio"]
        self.assertEqual(set(summary), MELHOR_ENVIO_KEYS)
        self.assertEqual(summary["version"], 2)
        self.assertEqual(summary["attempt"], 1)
        self.assertEqual(summary["invoice_key"], "")
        self.assertEqual(len(summary["shipments"]), 1)
        self.assertEqual(
            set(summary["shipments"][0]), SHIPMENT_KEYS
        )
        self.assertEqual(
            summary["shipments"][0]["status_label"],
            SHIPMENT_STATUS_LABELS["pending"],
        )

        management_list = self.client.get("/api/management/orders/")
        self.assertEqual(management_list.status_code, 200)
        self.assertEqual(
            set(management_list.json()["results"][0]),
            SUMMARY_KEYS | {"shipping_progress"},
        )
        self.assertEqual(
            management_list.json()["results"][0]["shipping_progress"]["stage"],
            "cart",
        )
        self.assertNotIn("melhor_envio", management_list.json()["results"][0])

        self.client.force_login(self.user)
        customer_detail = self.client.get(order_url(self.order.pk))
        self.assertEqual(customer_detail.status_code, 200)
        self.assert_no_store(customer_detail)
        self.assertEqual(
            set(customer_detail.json()["order"]), BASE_DETAIL_KEYS
        )
        self.assertNotIn("melhor_envio", customer_detail.json()["order"])

        customer_list = self.client.get("/api/orders/")
        self.assertEqual(customer_list.status_code, 200)
        self.assertEqual(
            set(customer_list.json()["results"][0]), SUMMARY_KEYS
        )
        self.assertNotIn("melhor_envio", customer_list.json()["results"][0])

        customer_cancel = self.post_order(
            {}, path=cancel_order_url(self.order.pk)
        )
        self.assertEqual(
            customer_cancel.status_code, 200, customer_cancel.content
        )
        self.assertEqual(
            set(customer_cancel.json()["order"]), BASE_DETAIL_KEYS
        )
        self.assertNotIn(
            "melhor_envio", customer_cancel.json()["order"]
        )

        self.client.force_login(self.admin)
        management_cancel = self.post_order(
            {}, path=management_cancel_order_url(self.order.pk)
        )
        self.assertEqual(
            management_cancel.status_code, 200, management_cancel.content
        )
        self.assert_no_store(management_cancel)
        cancelled = management_cancel.json()["order"]
        self.assertEqual(
            set(cancelled), BASE_DETAIL_KEYS | {"melhor_envio"}
        )
        self.assertEqual(set(cancelled["melhor_envio"]), MELHOR_ENVIO_KEYS)

    def test_management_detail_serializes_only_active_attempt_shipments(self):
        old = self.make_shipment(
            order=self.order,
            attempt=1,
            volume_index=0,
            status="cancelled",
            remote_order_id="ME-OLD",
            cart_price=Decimal("20.00"),
            version=1,
        )
        active = self.make_shipment(
            order=self.order,
            attempt=2,
            volume_index=0,
            status="pending",
            remote_order_id="ME-ACTIVE",
            cart_price=Decimal("20.00"),
            version=2,
        )
        response = self.client.get(management_order_url(self.order.pk))
        self.assertEqual(response.status_code, 200, response.content)
        summary = response.json()["order"]["melhor_envio"]
        self.assertEqual(summary["attempt"], 2)
        self.assertEqual(summary["version"], 2)
        self.assertEqual(len(summary["shipments"]), 1)
        serialized = summary["shipments"][0]
        self.assertEqual(serialized["id"], str(active.pk))
        self.assertEqual(serialized["attempt"], 2)
        self.assertEqual(serialized["remote_order_id"], "ME-ACTIVE")
        self.assertNotIn(str(old.pk), response.content.decode())
        self.assertNotIn("ME-OLD", response.content.decode())

    def test_expired_cart_preparing_recovers_through_admin_detail_and_discard(
        self,
    ):
        shipment = self.make_shipment(
            order=self.order,
            attempt=1,
            volume_index=0,
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )
        detail = self.client.get(management_order_url(self.order.pk))
        self.assertEqual(detail.status_code, 200, detail.content)
        summary = detail.json()["order"]["melhor_envio"]
        self.assertEqual(summary["blocked_code"], "cart_uncertain")
        self.assertIs(summary["can_discard_uncertain"], True)
        serialized = summary["shipments"][0]
        self.assertEqual(serialized["status"], "cart_uncertain")
        self.assertEqual(
            serialized["last_error_code"], "melhor_envio_provider_timeout"
        )
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "cart_uncertain")
        self.assertIsNone(shipment.lease_expires_at)

        response = self.post_action(
            self.action_url(self.order.pk, "discard-uncertain"),
            {"confirm": True},
        )
        self.assertEqual(response.status_code, 200, response.content)
        updated = response.json()["order"]["melhor_envio"]
        self.assertEqual(updated["blocked_code"], "")
        self.assertIs(updated["can_add_to_cart"], True)
        self.assertEqual(updated["shipments"][0]["status"], "cart_failed")
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "cart_failed")

    def test_management_detail_normalizes_null_remote_order_id(self):
        self.make_shipment(
            order=self.order,
            attempt=1,
            volume_index=0,
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            version=0,
        )
        self.make_shipment(
            order=self.order,
            attempt=1,
            volume_index=1,
            status="cart_failed",
            remote_order_id=None,
            cart_price=None,
            version=1,
        )
        response = self.client.get(management_order_url(self.order.pk))
        self.assertEqual(response.status_code, 200, response.content)
        shipments = response.json()["order"]["melhor_envio"]["shipments"]
        self.assertEqual(len(shipments), 2)
        self.assertEqual(
            [shipment["remote_order_id"] for shipment in shipments],
            ["", ""],
        )
