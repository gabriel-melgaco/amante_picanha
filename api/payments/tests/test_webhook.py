import json
import unittest
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.db import connection
from django.utils import timezone

from orders.models import (
    CommercialLimitReservation,
    Order,
    OrderEmailNotification,
    StockReservation,
)
from orders.services import cancel_owned_order, expire_overdue_orders
from payments.gateway import PaymentProviderError, ProviderResponse
from payments.models import (
    PaymentAttempt,
    PaymentIncident,
    PaymentWebhookEvent,
)
from payments.services import (
    _apply_remote_snapshot,
    cleanup_webhook_events,
    parse_and_store_webhook,
    process_webhook_event,
    reconcile_attempt,
    reconcile_pending_payments,
)
from payments.tasks import (
    process_payment_webhook_event,
    reconcile_pending_payments as reconcile_pending_payments_task,
)
from payments.tests.utils import (
    PaymentAPITestBase,
    pix_pending_order,
    provider_order,
    signed_webhook_headers,
    webhook_body,
)
from products.models import StockMovement, Variant


class PaymentWebhookTests(PaymentAPITestBase):
    webhook_url = "/api/payments/webhooks/mercado-pago/"

    def post_webhook(self, data_id, body, *, headers=None, query_extra=""):
        headers = headers or signed_webhook_headers(data_id)
        return self.client.post(
            f"{self.webhook_url}?data.id={data_id}&type=order{query_extra}",
            data=json.dumps(body),
            content_type="application/json",
            **headers,
        )

    def test_historical_three_x_extra_paid_and_one_cent_remote_disagreement_remain_blocked(self):
        order, _listing, variant, _quote = self.make_payment_order(
            price="59.90", shipping="17.13"
        )
        legacy = self.historical_card_attempt(order)
        self.assertEqual(str(legacy.base_amount), "77.03")
        self.assertEqual(str(legacy.surcharge_amount), "6.16")
        self.assertEqual(str(legacy.total_amount), "83.19")
        remote_id = "ORDTST01MAQ83N7G8XVA05YW7JEAZ6JQ"
        remote = self.historical_card_provider_order(
            legacy,
            order_id=remote_id,
            extra={"total_paid_amount": "92.53"},
        )
        remote["transactions"]["payments"][0]["paid_amount"] = "92.52"
        remote["transactions"]["payments"][0]["payment_method"]["installment_amount"] = "30.84"
        attempt, _ = _apply_remote_snapshot(legacy.pk, remote, source="create")
        self.assertEqual(attempt.status, PaymentAttempt.Status.UNCERTAIN)
        self.assertEqual(attempt.failure_code, "installments_cost_unverified")
        self.assertEqual(attempt.provider_order_id, remote_id)
        self.assertEqual(attempt.evidence["attempt_total_amount"], "83.19")
        self.assertEqual(attempt.evidence["provider_total_amount"], "83.19")
        self.assertEqual(attempt.evidence["payment_amount"], "83.19")
        self.assertEqual(attempt.evidence["provider_total_paid_amount"], "92.53")
        self.assertEqual(attempt.evidence["payment_paid_amount"], "92.52")
        self.assertEqual(attempt.evidence["installments_cost"], "")
        self.assertEqual(attempt.evidence["installments"], 3)
        self.assertNotIn("installment_amount", attempt.evidence)
        self.assertEqual(PaymentIncident.objects.count(), 1)
        incident = PaymentIncident.objects.get()
        self.assertEqual(incident.kind, "installment_policy_mismatch")
        self.assertEqual(incident.detail_code, "installments_cost_unverified")
        self.assertEqual(incident.evidence["source"], "create")
        self.assertEqual(incident.evidence["attempt_total_amount"], "83.19")
        self.assertEqual(incident.evidence["provider_total_amount"], "83.19")
        self.assertEqual(incident.evidence["provider_total_paid_amount"], "92.53")
        self.assertEqual(incident.evidence["payment_paid_amount"], "92.52")

        self.gateway.get_handler = lambda order_id: remote
        body = webhook_body(remote)
        with patch("payments.views.process_payment_webhook_event.delay"):
            first = self.post_webhook(remote_id, body)
            duplicate = self.post_webhook(remote_id, body)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 1)
        self.assertEqual(process_webhook_event(PaymentWebhookEvent.objects.get().pk)["status"], "processed")
        reconciled = reconcile_attempt(legacy.pk, now=timezone.now() + timedelta(seconds=1))
        self.assertEqual(reconciled.status, PaymentAttempt.Status.UNCERTAIN)
        self.assertEqual(reconciled.failure_code, "installments_cost_unverified")
        self.assertEqual(reconciled.evidence["provider_total_paid_amount"], "92.53")
        self.assertEqual(reconciled.evidence["payment_paid_amount"], "92.52")
        self.assertEqual(PaymentIncident.objects.count(), 1)
        blocked = self.post_attempt(order.pk, self.attempt_payload("card", installments=1))
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["code"], "payment_review_required")
        self.assertEqual(self.gateway.create_count, 0)
        self.assertEqual(PaymentAttempt.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "installment_policy_mismatch")
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)

    def test_invalid_signature_environment_account_and_payload_are_rejected_before_storage(self):
        body = webhook_body(
            provider_order(
                {
                    "total_amount": "120.00",
                    "external_reference": "APref",
                    "transactions": {
                        "payments": [
                            {
                                "amount": "120.00",
                                "payment_method": {
                                    "id": "pix",
                                    "type": "bank_transfer",
                                    "installments": 1,
                                },
                            }
                        ]
                    },
                }
            )
        )
        bad = signed_webhook_headers("ORD01BAD", secret="wrong")
        response = self.post_webhook("ORD01BAD", body, headers=bad)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "invalid_signature")
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

        response = self.post_webhook(
            "ORD01BAD",
            body,
            headers=signed_webhook_headers("ORD01BAD", timestamp_ms=1),
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

        wrong_live = webhook_body(
            body["data"] if "data" in body else body,
            live_mode=True,
        )
        response = self.post_webhook(
            "ORD01BAD",
            wrong_live,
            headers=signed_webhook_headers("ORD01BAD"),
        )
        self.assertEqual(response.status_code, 400)
        wrong_account = webhook_body(body["data"], user_id="999")
        response = self.post_webhook(
            "ORD01BAD",
            wrong_account,
            headers=signed_webhook_headers("ORD01BAD"),
        )
        self.assertEqual(response.status_code, 400)
        mismatched_body = webhook_body(
            {**body["data"], "id": "ORD01DIFFERENT"}
        )
        response = self.post_webhook(
            "ORD01BAD",
            mismatched_body,
            headers=signed_webhook_headers("ORD01BAD"),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

        # Size limit is enforced before parsing.
        with self.settings(PAYMENTS_WEBHOOK_MAX_BODY_BYTES=100):
            response = self.post_webhook(
                "ORD01BAD",
                body,
                headers=signed_webhook_headers("ORD01BAD"),
            )
            self.assertEqual(response.status_code, 413)

    def test_valid_webhook_persists_sanitized_deduplicated_event_before_200(self):
        order, listing, variant, quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01WEBHOOK01")

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        remote = pix_pending_order(
            captured["payload"], order_id="ORD01WEBHOOK01"
        )
        body = webhook_body(remote)
        body["data"]["payer"] = {
            "email": "secret@example.com",
            "identification": {"type": "CPF", "number": "52998224725"},
            "qr_code": "SHOULD-NOT-BE-STORED",
        }
        with patch(
            "payments.views.process_payment_webhook_event.delay"
        ) as delay:
            response = self.post_webhook(
                "ORD01WEBHOOK01",
                body,
                headers=signed_webhook_headers("ORD01WEBHOOK01"),
            )
            self.assertEqual(response.status_code, 200, response.content.decode())
            self.assertFalse(response.json()["duplicate"])
            delay.assert_called_once()
        event = PaymentWebhookEvent.objects.get()
        stored_attempt = PaymentAttempt.objects.get(order=order)
        self.assertEqual(event.attempt_id, stored_attempt.pk)
        self.assertEqual(event.provider_order_id, "ORD01WEBHOOK01")
        stored_text = json.dumps(event.payload_sanitized)
        for forbidden in (
            "52998224725",
            "secret@example.com",
            "SHOULD-NOT-BE-STORED",
            "TEST-access-secret",
            "TEST-webhook-secret",
        ):
            self.assertNotIn(forbidden, stored_text)
        self.assertNotIn("52998224725", str(event.payload_sanitized))

        with patch(
            "payments.views.process_payment_webhook_event.delay"
        ) as delay:
            duplicate = self.post_webhook(
                "ORD01WEBHOOK01",
                body,
                headers=signed_webhook_headers(
                    "ORD01WEBHOOK01", request_id="req-other"
                ),
            )
            self.assertEqual(duplicate.status_code, 200)
            self.assertTrue(duplicate.json()["duplicate"])
            delay.assert_not_called()
        self.assertEqual(PaymentWebhookEvent.objects.count(), 1)

    def test_pending_webhook_does_not_approve_and_verified_approval_is_idempotent(self):
        order, listing, variant, quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01WEBAPPROVE")

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        pending_remote = pix_pending_order(
            captured["payload"], order_id="ORD01WEBAPPROVE"
        )
        self.gateway.get_handler = lambda order_id: pending_remote
        event_body = webhook_body(pending_remote)
        with patch("payments.views.process_payment_webhook_event.delay"):
            response = self.post_webhook(
                "ORD01WEBAPPROVE",
                event_body,
                headers=signed_webhook_headers("ORD01WEBAPPROVE"),
            )
            self.assertEqual(response.status_code, 200)
        event = PaymentWebhookEvent.objects.get()
        result = process_webhook_event(event.pk)
        self.assertEqual(result["status"], "processed")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(
            PaymentAttempt.objects.get(order=order).status,
            PaymentAttempt.Status.PENDING,
        )

        approved_remote = provider_order(
            captured["payload"], order_id="ORD01WEBAPPROVE"
        )
        self.gateway.get_handler = lambda order_id: approved_remote
        response = self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        reservation = StockReservation.objects.get(order=order)
        self.assertEqual(reservation.status, StockReservation.Status.CONSUMED)
        commercial = CommercialLimitReservation.objects.get(order=order)
        self.assertEqual(
            commercial.status, CommercialLimitReservation.Status.CONSUMED
        )
        self.assertEqual(PaymentAttempt.objects.get(order=order).status, "approved")
        self.assertEqual(order.reservation_expires_at, order.reservation_expires_at)

        # Duplicate webhook and duplicate GET never move stock again.
        approved_body = webhook_body(approved_remote)
        approved_body["data"]["status"] = "processed"
        with patch("payments.views.process_payment_webhook_event.delay"):
            response = self.post_webhook(
                "ORD01WEBAPPROVE",
                approved_body,
                headers=signed_webhook_headers(
                    "ORD01WEBAPPROVE", request_id="req-approved"
                ),
            )
            self.assertEqual(response.status_code, 200)
        duplicate_event = PaymentWebhookEvent.objects.exclude(pk=event.pk).get()
        process_webhook_event(duplicate_event.pk)
        self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_amount_mismatch_webhook_reconcile_and_get_do_not_duplicate_side_effects(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            remote = provider_order(
                payload,
                order_id="ORD01WEBMISMATCH1",
                config={"payment_method": {"installments_cost": "seller"}},
            )
            remote["transactions"]["payments"][0]["paid_amount"] = "119.99"
            return remote

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["failure_code"], "")
        approved_remote = provider_order(
            captured["payload"],
            order_id="ORD01WEBMISMATCH1",
            config={"payment_method": {"installments_cost": "seller"}},
        )
        approved_remote["transactions"]["payments"][0]["paid_amount"] = "119.99"
        self.gateway.get_handler = lambda order_id: approved_remote
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order,
                kind="amount_mismatch",
                detail_code="payment_paid_amount_mismatch",
            ).count(),
            1,
        )
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).count(),
            1,
        )
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

        event = self._store_signed_event(approved_remote, action="order.updated")
        self.assertEqual(
            process_webhook_event(event.pk)["status"], "processed"
        )
        self.assertEqual(
            process_webhook_event(event.pk)["status"], "duplicate"
        )
        reconciled = reconcile_attempt(
            attempt["attempt_id"],
            include_terminal=True,
            now=timezone.now() + timedelta(seconds=1),
        )
        self.assertEqual(reconciled.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(reconciled.failure_code, "")
        detail = self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["attempt"]["status"], "approved")
        stored = PaymentAttempt.objects.get(pk=attempt["attempt_id"])
        self.assertEqual(stored.evidence["attempt_total_amount"], "120.00")
        self.assertEqual(stored.evidence["provider_total_amount"], "120.00")
        self.assertEqual(stored.evidence["provider_total_paid_amount"], "120.00")
        self.assertEqual(stored.evidence["payment_amount"], "120.00")
        self.assertEqual(stored.evidence["payment_paid_amount"], "119.99")
        self.assertEqual(
            PaymentIncident.objects.filter(order=order).count(), 1
        )
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).count(),
            1,
        )
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "")

    def test_commercial_limit_stays_consumed_after_paid_order(self):
        order, listing, variant, _quote = self.make_payment_order(
            stock=5, commercial_limit=1
        )
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id="ORD01LIMITPAID")

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 201)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        commercial = CommercialLimitReservation.objects.get(order=order)
        self.assertEqual(commercial.status, "consumed")
        listing_data = self.client.get(f"/api/listings/{listing.slug}/").json()["listing"]
        self.assertFalse(listing_data["available"])
        self.assertTrue(listing_data["sold_out"])
        # Stock still has units but the durable commercial limit blocks a new order.
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 4)
        self.use_priced_provider(custom_price="20.00")
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)

    def test_kit_components_consume_one_physical_movement_per_reservation(self):
        from listings.kit_services import create_kit_draft
        from listings.models import Listing
        from products.services import create_product, create_variant

        order, _listing, variant, quote = self.make_payment_order(stock=5)
        board_product = create_product(
            name="Tábua Kit Pay", category=self.category.pk
        )
        board = create_variant(
            board_product.pk,
            sku="KITPAY-BOARD",
            label="Grande",
            base_price="50.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="2.00",
        )
        Variant.objects.filter(pk=board.pk).update(stock_quantity=4)
        kit = create_kit_draft(
            title="Kit Pay",
            description="Kit",
            category_id=self.kit_category.pk,
            price="149.90",
            items=[
                {"variant": variant.pk, "quantity": 2},
                {"variant": board.pk, "quantity": 1},
            ],
            shipping_weight_kg="2.500",
            shipping_length_cm="45.00",
            shipping_width_cm="25.00",
            shipping_height_cm="12.00",
        )
        now = timezone.now()
        Listing.objects.filter(pk=kit.pk).update(
            state=Listing.State.PUBLISHED,
            starts_at=now - timedelta(minutes=1),
            published_at=now - timedelta(minutes=1),
            exposed_at=now - timedelta(minutes=1),
        )
        self.use_priced_provider(custom_price="18.00")
        kit_quote = self.create_quote(
            [
                {
                    "listing_id": kit.pk,
                    "kind": "kit",
                    "quantity": 1,
                }
            ]
        )
        kit_order = self.create_order(kit_quote)
        kit_order_obj = Order.objects.get(pk=kit_order["order_id"])
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id="ORD01KITPAID01")

        self.gateway.create_handler = create
        response = self.post_attempt(
            kit_order_obj.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        kit_order_obj.refresh_from_db()
        self.assertEqual(kit_order_obj.status, Order.Status.PAID)
        movements = list(StockMovement.objects.order_by("reservation_id"))
        self.assertEqual(len(movements), 2)
        self.assertTrue(all(item.origin == "order_payment" for item in movements))
        self.assertTrue(all(item.operator_id is None for item in movements))
        reservation_ids = set(
            StockReservation.objects.filter(order=kit_order_obj).values_list(
                "pk", flat=True
            )
        )
        self.assertEqual(
            {item.reservation_id for item in movements}, reservation_ids
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertEqual(Variant.objects.get(pk=board.pk).stock_quantity, 3)
        self.assertEqual(
            StockReservation.objects.filter(
                order=kit_order_obj, status="consumed"
            ).count(),
            2,
        )

    def test_late_approval_after_expiry_becomes_financial_incident_without_stock(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01LATEEXPIRED")

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        order.refresh_from_db()
        hold = order.payment_hold_until
        self.assertIsNotNone(hold)
        self.gateway.get_handler = lambda order_id: provider_order(
            captured["payload"], order_id="ORD01LATEEXPIRED"
        )
        expire_overdue_orders(limit=10, now=hold + timedelta(seconds=1))
        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.PAID)
        self.assertTrue(order.payment_review_required)
        incident = PaymentIncident.objects.get(order=order, kind="late_approval")
        self.assertEqual(incident.detail_code, "order_expired")
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        stored = PaymentAttempt.objects.get(order=order)
        self.assertEqual(stored.status, "approved")
        self.assertEqual(stored.failure_code, "approved_after_expiry")

    def test_late_approval_after_cancel_is_detected_from_signed_webhook(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01LATECANCEL")

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        self.gateway.get_handler = lambda order_id: pix_pending_order(
            captured["payload"], order_id=order_id
        )
        self.gateway.cancel_handler = lambda order_id: provider_order(
            captured["payload"],
            order_id=order_id,
            status="canceled",
            status_detail="canceled_transaction",
            payment_status="canceled",
            payment_status_detail="canceled_transaction",
        )
        cancelled_order, changed = cancel_owned_order(self.user, order.pk)
        self.assertTrue(changed)
        self.assertEqual(cancelled_order.status, Order.Status.CANCELLED)

        approved_remote = provider_order(
            captured["payload"], order_id="ORD01LATECANCEL"
        )
        self.gateway.get_handler = lambda order_id: approved_remote
        body = webhook_body(approved_remote)
        with patch("payments.views.process_payment_webhook_event.delay"):
            response = self.post_webhook(
                "ORD01LATECANCEL",
                body,
                headers=signed_webhook_headers("ORD01LATECANCEL"),
            )
            self.assertEqual(response.status_code, 200)
        event = PaymentWebhookEvent.objects.order_by("-received_at").first()
        process_webhook_event(event.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order, kind="late_approval"
            ).exists()
        )
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)

    def test_stock_compromised_and_other_reservations_protected(self):
        order_a, listing, variant, _quote = self.make_payment_order(
            stock=2, commercial_limit=5
        )
        self.use_priced_provider(custom_price="20.00")
        quote_b = self.create_quote(
            [self.single_item(listing, variant, quantity=1)]
        )
        order_b = self.create_order(quote_b)
        order_b = Order.objects.get(pk=order_b["order_id"])
        self.assertEqual(
            StockReservation.objects.filter(status="active").count(), 2
        )
        captured_a = {}
        captured_b = {}

        def create(payload, key):
            if order_a.pk and "payload" and not captured_a:
                captured_a["payload"] = payload
                return provider_order(payload, order_id="ORD01PROTECTEDA")
            captured_b["payload"] = payload
            return provider_order(payload, order_id="ORD01PROTECTEDB")

        self.gateway.create_handler = create
        response = self.post_attempt(
            order_a.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        order_a.refresh_from_db()
        self.assertEqual(order_a.status, Order.Status.PAID)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 1)
        self.assertEqual(
            StockReservation.objects.filter(order=order_b, status="active").count(),
            1,
        )
        # Manual adjustment cannot consume the other order's hold.
        admin = self.create_user("admin-stock-race@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        response = self.post_json(
            f"/api/management/products/{variant.product_id}/variants/{variant.pk}/movements/",
            {
                "type": "adjust",
                "target_balance": 0,
                "reason": "Contagem",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(response.status_code, 409)
        self.client.force_login(self.user)
        response = self.post_attempt(
            order_b.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 201)
        order_b.refresh_from_db()
        self.assertEqual(order_b.status, Order.Status.PAID)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 0)
        self.assertEqual(StockMovement.objects.count(), 2)
        self.assertEqual(
            StockMovement.objects.filter(origin="order_payment").count(), 2
        )
        self.assertEqual(StockMovement.objects.filter(operator__isnull=False).count(), 0)

    def test_stock_already_compromised_creates_incident_without_negative_stock(self):
        order, _listing, variant, _quote = self.make_payment_order(stock=1)
        Variant.objects.filter(pk=variant.pk).update(stock_quantity=0)
        self.gateway.create_handler = lambda payload, key: provider_order(
            payload, order_id="ORD01NOSTOCK001"
        )
        response = self.post_attempt(
            order.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assertEqual(response.json()["attempt"]["status"], "approved")
        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.PAID)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "paid_stock_unavailable")
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order, kind="stock_unavailable"
            ).exists()
        )
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 0)
        self.assertTrue(
            StockReservation.objects.filter(order=order, status="active").exists()
        )

    def test_webhook_arriving_before_create_response_is_verified_once(self):
        order, _listing, variant, _quote = self.make_payment_order()

        def create(payload, key):
            approved = provider_order(
                payload, order_id="ORD01EARLYWEB01"
            )
            self.gateway.get_handler = lambda order_id: approved
            raw_headers = signed_webhook_headers("ORD01EARLYWEB01")
            event, created = parse_and_store_webhook(
                {
                    "x-signature": raw_headers["HTTP_X_SIGNATURE"],
                    "x-request-id": raw_headers["HTTP_X_REQUEST_ID"],
                },
                {"data.id": "ORD01EARLYWEB01", "type": "order"},
                webhook_body(approved),
            )
            self.assertTrue(created)
            process_webhook_event(event.pk)
            return pix_pending_order(
                payload, order_id="ORD01EARLYWEB01"
            )

        self.gateway.create_handler = create
        attempt, _ = self.create_pix_attempt(order)
        self.assertEqual(attempt["status"], "approved")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertFalse(
            PaymentIncident.objects.filter(kind="post_approval_incident").exists()
        )
        # The stale POST response did not trigger another movement.
        self.assertEqual(PaymentAttempt.objects.get(order=order).status, "approved")

    def test_payment_verified_exactly_at_deadline_is_accepted(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01ATLIMIT001")

        self.gateway.create_handler = create
        attempt, _ = self.create_pix_attempt(order)
        order.refresh_from_db()
        hold = order.payment_hold_until
        self.assertIsNotNone(hold)
        approved = provider_order(
            captured["payload"], order_id="ORD01ATLIMIT001"
        )
        self.gateway.get_handler = lambda order_id: approved
        result = reconcile_attempt(attempt["attempt_id"], now=hold)
        self.assertEqual(result.status, "approved")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_webhook_retention_cleanup_removes_only_old_events(self):
        now = timezone.now()
        old = PaymentWebhookEvent.objects.create(
            dedupe_key="a" * 64,
            provider_order_id="ORD01OLD",
        )
        fresh = PaymentWebhookEvent.objects.create(
            dedupe_key="b" * 64,
            provider_order_id="ORD01FRESH",
        )
        PaymentWebhookEvent.objects.filter(pk=old.pk).update(
            received_at=now - timedelta(days=40)
        )
        PaymentWebhookEvent.objects.filter(pk=fresh.pk).update(
            received_at=now - timedelta(days=2)
        )
        result = cleanup_webhook_events(now=now)
        self.assertEqual(result["deleted"], 1)
        self.assertFalse(PaymentWebhookEvent.objects.filter(pk=old.pk).exists())
        self.assertTrue(PaymentWebhookEvent.objects.filter(pk=fresh.pk).exists())

    def test_management_attempts_and_incidents_are_admin_only_and_sanitized(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        self.gateway.create_handler = lambda payload, key: provider_order(
            payload, amount="1.00", order_id="ORD01ADMININC01"
        )
        self.create_card_attempt(order, installments=1)
        self.gateway.create_handler = lambda payload, key: provider_order(
            payload, order_id="ORD01ADMINOK001"
        )
        order2, _l2, _v2, _q2 = self.make_payment_order()
        self.create_pix_attempt(order2)
        self.gateway.create_handler = lambda payload, key: pix_pending_order(
            payload, order_id="ORD01ADMINPIX01"
        )
        order3, _l3, _v3, _q3 = self.make_payment_order()
        self.create_pix_attempt(order3)
        clean = self.create_user("clean-admin-pay@example.com", verified=True)
        self.client.force_login(clean)
        self.assertEqual(
            self.client.get("/api/management/payments/attempts/").status_code,
            403,
        )
        admin = self.create_user("admin-pay-list@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        attempts = self.client.get("/api/management/payments/attempts/")
        self.assertEqual(attempts.status_code, 200)
        text = json.dumps(attempts.json())
        for forbidden in (
            "TEST-access-secret",
            "TEST-webhook-secret",
            self.user.email,
            "52998224725",
            "a" * 32,
        ):
            self.assertNotIn(forbidden, text)
        self.assertEqual(attempts.json()["count"], 3)
        incidents = self.client.get("/api/management/payments/incidents/")
        self.assertEqual(incidents.status_code, 200)
        self.assertEqual(incidents.json()["count"], 4)
        incident_body = incidents.json()
        self.assertNotIn("52998224725", json.dumps(incident_body))
        results = incident_body["results"]
        self.assertEqual(
            {item["detail_code"] for item in results},
            {
                "total_amount_mismatch",
                "total_paid_amount_mismatch",
                "payment_amount_mismatch",
                "payment_paid_amount_mismatch",
            },
        )
        evidence = next(
            item["evidence"]
            for item in results
            if item["detail_code"] == "total_amount_mismatch"
        )
        self.assertEqual(evidence["provider_order_id"], "ORD01ADMININC01")
        self.assertEqual(evidence["attempt_total_amount"], "122.40")
        self.assertEqual(evidence["provider_total_amount"], "1.00")

    def _store_signed_event(self, remote, *, action="order.processed"):
        body = webhook_body(remote, action=action)
        data_id = body["data"]["id"]
        headers = signed_webhook_headers(data_id)
        event, created = parse_and_store_webhook(
            {
                "x-signature": headers["HTTP_X_SIGNATURE"],
                "x-request-id": headers["HTTP_X_REQUEST_ID"],
            },
            {"data.id": data_id, "type": "order"},
            body,
        )
        self.assertTrue(created)
        return event

    def test_verified_post_approval_reversal_is_audited_without_undoing_paid_stock(self):
        order, _listing, variant, _quote = self.make_payment_order(stock=3)
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id="ORD01REVERSAL01")

        self.gateway.create_handler = create
        response = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(response.status_code, 201, response.content.decode())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01REVERSAL01"
        )
        refunded_remote = provider_order(
            captured["payload"],
            order_id="ORD01REVERSAL01",
            status="refunded",
            status_detail="refunded",
            payment_status="refunded",
            payment_status_detail="refunded",
        )

        # A notification alone is not proof of reversal: the authenticated GET
        # still reports approved, so no incident is recorded.
        first_event = self._store_signed_event(
            refunded_remote, action="order_updated"
        )
        self.gateway.get_handler = lambda order_id: approved_remote
        first = process_webhook_event(first_event.pk)
        self.assertEqual(first["status"], "processed")
        self.assertFalse(
            PaymentIncident.objects.filter(
                order=order, kind="post_approval_incident"
            ).exists()
        )
        # The verified refunded resource becomes an auditable financial
        # incident; order/stock history stays intact and is not reversed.
        second_event = self._store_signed_event(
            refunded_remote, action="order_refunded"
        )
        self.gateway.get_handler = lambda order_id: refunded_remote
        second = process_webhook_event(second_event.pk)
        self.assertEqual(second["status"], "processed")
        incident = PaymentIncident.objects.get(
            order=order, kind="post_approval_incident"
        )
        self.assertEqual(incident.detail_code, "refunded")
        self.assertEqual(incident.evidence.get("provider_status"), "refunded")
        self.assertEqual(PaymentIncident.objects.count(), 1)
        attempt = PaymentAttempt.objects.get(order=order)
        self.assertEqual(attempt.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(attempt.failure_code, "provider_refunded")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )
        duplicate = process_webhook_event(second_event.pk)
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(PaymentIncident.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_missed_reversal_recovery_is_bounded_and_not_refetched_excessively(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id="ORD01MISSEDREV")

        self.gateway.create_handler = create
        response = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(response.status_code, 201, response.content.decode())
        refunded_remote = provider_order(
            captured["payload"],
            order_id="ORD01MISSEDREV",
            status="refunded",
            status_detail="refunded",
            payment_status="refunded",
            payment_status_detail="refunded",
        )
        get_calls = []

        def get_order(order_id):
            get_calls.append(order_id)
            return refunded_remote

        self.gateway.get_handler = get_order
        now = timezone.now() + timedelta(seconds=5)
        result = reconcile_pending_payments(now=now)
        self.assertEqual(result["post_approval_checked"], 1)
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order,
                kind="post_approval_incident",
                detail_code="refunded",
            ).exists()
        )
        attempt = PaymentAttempt.objects.get(order=order)
        self.assertEqual(attempt.post_approval_checks, 1)
        self.assertIsNotNone(attempt.post_approval_checked_at)
        self.assertEqual(len(get_calls), 1)
        # Within the interval the approved order is not polled again.
        reconcile_pending_payments(now=now + timedelta(seconds=30))
        self.assertEqual(len(get_calls), 1)
        self.assertEqual(StockMovement.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_failed_webhook_approval_is_persisted_retryable_and_processed_once(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01RETRYWEB1")

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01RETRYWEB1"
        )
        event = self._store_signed_event(approved_remote)
        now = timezone.now()
        self.gateway.get_handler = ProviderResponse(503, {"message": "down"})
        failed = process_webhook_event(event.pk, now=now)
        self.assertEqual(failed["status"], "retry")
        event.refresh_from_db()
        self.assertEqual(event.status, PaymentWebhookEvent.Status.FAILED)
        self.assertEqual(event.attempts, 1)
        self.assertIsNotNone(event.next_attempt_at)
        self.assertGreater(event.next_attempt_at, now)
        self.assertEqual(event.last_error_code, "payment_provider_unavailable")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(StockMovement.objects.count(), 0)

        self.gateway.get_handler = lambda order_id: approved_remote
        processed = process_webhook_event(
            event.pk, now=event.next_attempt_at + timedelta(seconds=1)
        )
        self.assertEqual(processed["status"], "processed")
        event.refresh_from_db()
        self.assertEqual(event.status, PaymentWebhookEvent.Status.PROCESSED)
        self.assertEqual(event.attempts, 2)
        self.assertIsNone(event.next_attempt_at)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            process_webhook_event(event.pk)["status"], "duplicate"
        )
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_stale_queued_webhook_recovers_after_claim_crash(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01STALEWEB1")

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01STALEWEB1"
        )
        event = self._store_signed_event(approved_remote)
        PaymentWebhookEvent.objects.filter(pk=event.pk).update(
            status=PaymentWebhookEvent.Status.QUEUED,
            attempts=1,
            next_attempt_at=timezone.now() - timedelta(seconds=1),
        )
        self.gateway.get_handler = lambda order_id: approved_remote
        result = reconcile_pending_payments_task.run()
        self.assertEqual(result["webhooks_processed"], 1)
        event.refresh_from_db()
        self.assertEqual(event.status, PaymentWebhookEvent.Status.PROCESSED)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_webhook_retry_exhaustion_creates_operational_incident(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01EXHAUSTW1")

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01EXHAUSTW1"
        )
        event = self._store_signed_event(approved_remote)
        self.gateway.get_handler = lambda order_id: ProviderResponse(500, {})
        with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1):
            result = process_webhook_event(event.pk)
        self.assertEqual(result["status"], "retry")
        self.assertTrue(result["exhausted"])
        event.refresh_from_db()
        self.assertEqual(event.status, PaymentWebhookEvent.Status.FAILED)
        self.assertEqual(event.attempts, 1)
        self.assertIsNone(event.next_attempt_at)
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order,
                kind="webhook_retry_exhausted",
                detail_code="payment_provider_unavailable",
            ).exists()
        )
        self.assertEqual(process_webhook_event(event.pk)["status"], "exhausted")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_final_queued_webhook_claim_crash_recovers_once_to_terminal_incident(self):
        order, _listing, variant, _quote = self.make_payment_order(stock=3)
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01FINALCLAIM1")

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01FINALCLAIM1"
        )
        event = self._store_signed_event(approved_remote)
        now = timezone.now()
        with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1):
            with patch(
                "payments.services.reconcile_attempt",
                side_effect=RuntimeError("worker crashed after claim"),
            ):
                with self.assertRaises(RuntimeError):
                    process_webhook_event(event.pk, now=now)
            event.refresh_from_db()
            self.assertEqual(event.status, PaymentWebhookEvent.Status.QUEUED)
            self.assertEqual(event.attempts, 1)
            self.assertGreater(event.next_attempt_at, now)

            # An active claim lease belongs to a live worker: neither the beat
            # nor a direct replay may finalize it as a failure.
            with patch(
                "payments.tasks.reconcile_payments", return_value={}
            ):
                self.assertEqual(
                    reconcile_pending_payments_task.run()[
                        "webhooks_processed"
                    ],
                    0,
                )
            self.assertEqual(
                process_webhook_event(event.pk, now=now)["status"],
                "retry",
            )
            event.refresh_from_db()
            self.assertEqual(event.status, PaymentWebhookEvent.Status.QUEUED)
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order, kind="webhook_retry_exhausted"
                ).count(),
                0,
            )
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )

            # Expired final lease: transition to explicit terminal failure and
            # create one auditable incident without any remote GET/POST.
            PaymentWebhookEvent.objects.filter(pk=event.pk).update(
                next_attempt_at=timezone.now() - timedelta(seconds=1)
            )
            self.gateway.get_handler = lambda order_id: approved_remote
            with patch(
                "payments.tasks.reconcile_payments", return_value={}
            ):
                result = reconcile_pending_payments_task.run()
            self.assertEqual(result["webhooks_processed"], 1)
            event.refresh_from_db()
            self.assertEqual(event.status, PaymentWebhookEvent.Status.FAILED)
            self.assertEqual(event.attempts, 1)
            self.assertIsNone(event.next_attempt_at)
            self.assertEqual(
                event.last_error_code, "webhook_claim_lease_expired"
            )
            incident = PaymentIncident.objects.get(
                order=order, kind="webhook_retry_exhausted"
            )
            self.assertEqual(
                incident.detail_code, "webhook_claim_lease_expired"
            )
            self.assertEqual(incident.evidence.get("source"), "webhook")
            self.assertEqual(
                incident.evidence.get("event_id"), str(event.pk)
            )
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )

            # Replaying the beat or a late worker is idempotent and keeps the
            # event and incident auditable.
            with patch(
                "payments.tasks.reconcile_payments", return_value={}
            ):
                self.assertEqual(
                    reconcile_pending_payments_task.run()[
                        "webhooks_processed"
                    ],
                    0,
                )
            self.assertEqual(
                process_webhook_event(event.pk)["status"], "exhausted"
            )
            self.assertTrue(
                PaymentWebhookEvent.objects.filter(pk=event.pk).exists()
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order, kind="webhook_retry_exhausted"
                ).count(),
                1,
            )
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
            self.assertEqual(StockMovement.objects.count(), 0)
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 3
            )

    def test_processed_webhook_at_attempt_limit_is_not_reclassified_as_failure(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01PROCESSED1")

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01PROCESSED1"
        )
        event = self._store_signed_event(approved_remote)
        PaymentWebhookEvent.objects.filter(pk=event.pk).update(
            status=PaymentWebhookEvent.Status.PROCESSED,
            attempts=1,
            next_attempt_at=None,
            processed_at=timezone.now(),
        )
        with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1):
            self.assertEqual(
                process_webhook_event(event.pk)["status"], "duplicate"
            )
            with patch(
                "payments.tasks.reconcile_payments", return_value={}
            ):
                self.assertEqual(
                    reconcile_pending_payments_task.run()[
                        "webhooks_processed"
                    ],
                    0,
                )
        event.refresh_from_db()
        self.assertEqual(event.status, PaymentWebhookEvent.Status.PROCESSED)
        self.assertFalse(
            PaymentIncident.objects.filter(
                order=order, kind="webhook_retry_exhausted"
            ).exists()
        )

    def test_task_database_lock_error_does_not_finalize_queued_webhook(self):
        from django.db import OperationalError

        order, _listing, _variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01LOCKERR0001")

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        approved_remote = provider_order(
            captured["payload"], order_id="ORD01LOCKERR0001"
        )
        event = self._store_signed_event(approved_remote)
        PaymentWebhookEvent.objects.filter(pk=event.pk).update(
            status=PaymentWebhookEvent.Status.QUEUED,
            attempts=1,
            next_attempt_at=timezone.now() - timedelta(seconds=1),
        )
        with self.settings(PAYMENTS_WEBHOOK_MAX_ATTEMPTS=1):
            with patch(
                "payments.tasks.reconcile_payments", return_value={}
            ), patch(
                "payments.services._claim_webhook_event",
                side_effect=OperationalError("could not obtain lock"),
            ):
                result = reconcile_pending_payments_task.run()
            self.assertEqual(result["webhooks_processed"], 0)
            event.refresh_from_db()
            self.assertEqual(event.status, PaymentWebhookEvent.Status.QUEUED)
            self.assertEqual(event.attempts, 1)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order, kind="webhook_retry_exhausted"
                ).exists()
            )
            with patch(
                "payments.tasks.reconcile_payments", return_value={}
            ):
                result = reconcile_pending_payments_task.run()
            self.assertEqual(result["webhooks_processed"], 1)
        event.refresh_from_db()
        self.assertEqual(event.status, PaymentWebhookEvent.Status.FAILED)
        self.assertEqual(
            PaymentIncident.objects.filter(
                order=order, kind="webhook_retry_exhausted"
            ).count(),
            1,
        )

    def _paid_attempt_fixture(self, order_id):
        order, _listing, variant, _quote = self.make_payment_order(stock=3)
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id=order_id)

        self.gateway.create_handler = create
        response = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(response.status_code, 201, response.content.decode())
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        attempt = PaymentAttempt.objects.get(order=order)
        self.assertTrue(attempt.approved_at is not None)
        return order, variant, attempt, captured["payload"], order_id

    def test_post_approval_get_errors_use_backoff_and_alert_once_on_exhaustion(self):
        order_id = f"ORD01POSTERR{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, _payload, _ = self._paid_attempt_fixture(
            order_id
        )
        calls = []
        responses = [
            ProviderResponse(429, {"message": "do-not-leak-secret-429"}),
            ProviderResponse(503, {"message": "do-not-leak-secret-503"}),
            PaymentProviderError("payment_provider_timeout", retryable=True),
        ]

        def get_order(order_key):
            calls.append(order_key)
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        self.gateway.get_handler = get_order
        base_time = timezone.now() + timedelta(seconds=5)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=3,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=21600,
        ):
            first = reconcile_pending_payments(now=base_time)
            self.assertEqual(first["post_approval_checked"], 1)
            self.assertEqual(len(calls), 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 0)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_429"
            )
            self.assertEqual(
                attempt.post_approval_next_check_at,
                base_time + timedelta(seconds=60),
            )
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )

            early = reconcile_pending_payments(
                now=base_time + timedelta(seconds=59)
            )
            self.assertEqual(early["post_approval_checked"], 0)
            self.assertEqual(len(calls), 1)

            second_time = base_time + timedelta(seconds=61)
            second = reconcile_pending_payments(now=second_time)
            self.assertEqual(second["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_failures, 2)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(
                attempt.post_approval_next_check_at,
                second_time + timedelta(seconds=120),
            )

            third_time = second_time + timedelta(seconds=121)
            third = reconcile_pending_payments(now=third_time)
            self.assertEqual(third["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 0)
            self.assertEqual(attempt.post_approval_failures, 3)
            self.assertEqual(
                attempt.post_approval_last_error, "payment_provider_timeout"
            )
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNotNone(attempt.post_approval_alerted_at)
            incident = PaymentIncident.objects.get(
                order=order, kind="post_approval_reconciliation_exhausted"
            )
            self.assertEqual(
                incident.detail_code, "payment_provider_timeout"
            )
            self.assertEqual(
                incident.evidence.get("failure_code"),
                "payment_provider_timeout",
            )
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            self.assertNotIn("secret", json.dumps(incident.evidence))

            after = reconcile_pending_payments(
                now=third_time + timedelta(hours=1)
            )
            self.assertEqual(after["post_approval_checked"], 0)
            self.assertEqual(len(calls), 3)
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )
            self.assertEqual(
                StockReservation.objects.get(order=order).status, "consumed"
            )

    def test_post_approval_get_failure_recovers_after_backoff_and_resets_error(self):
        order_id = f"ORD01POSTREC{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        self.gateway.get_handler = ProviderResponse(
            429, {"message": "do-not-leak-secret"}
        )
        start = timezone.now() + timedelta(seconds=5)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=3,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=30,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=21600,
        ):
            failed = reconcile_pending_payments(now=start)
            self.assertEqual(failed["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 0)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_429"
            )
            self.assertEqual(
                attempt.post_approval_next_check_at,
                start + timedelta(seconds=30),
            )

            next_time = start + timedelta(seconds=31)
            self.gateway.get_handler = lambda order_key: provider_order(
                payload, order_id=order_id
            )
            recovered = reconcile_pending_payments(now=next_time)
            self.assertEqual(recovered["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 1)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_last_error, "")
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertEqual(
                attempt.post_approval_next_check_at,
                next_time + timedelta(seconds=21600),
            )
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )

    def test_post_approval_post_grace_failure_alert_keeps_reversal_webhook_processable(self):
        order_id = f"ORD01POSTWIN{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        approved_at = attempt.approved_at
        self.gateway.get_handler = ProviderResponse(
            503, {"message": "do-not-leak-secret"}
        )
        now = timezone.now() + timedelta(seconds=5)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=10,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=21600,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            failed = reconcile_pending_payments(now=now)
            self.assertEqual(failed["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertIsNone(attempt.post_approval_alerted_at)

            after_grace = approved_at + timedelta(
                days=1, minutes=5, seconds=1
            )
            ended = reconcile_pending_payments(now=after_grace)
            self.assertEqual(ended["post_approval_checked"], 0)
            attempt.refresh_from_db()
            self.assertIsNotNone(attempt.post_approval_alerted_at)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            incident = PaymentIncident.objects.get(
                order=order, kind="post_approval_reconciliation_exhausted"
            )
            self.assertEqual(incident.detail_code, "provider_http_503")
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            self.assertNotIn("secret", json.dumps(incident.evidence))

            repeated = reconcile_pending_payments(
                now=after_grace + timedelta(hours=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )

            refunded_remote = provider_order(
                payload,
                order_id=order_id,
                status="refunded",
                status_detail="refunded",
                payment_status="refunded",
                payment_status_detail="refunded",
            )
            event = self._store_signed_event(
                refunded_remote, action="order_refunded"
            )
            self.gateway.get_handler = lambda order_key: refunded_remote
            processed = process_webhook_event(
                event.pk, now=after_grace + timedelta(hours=2)
            )
            self.assertEqual(processed["status"], "processed")
            reversal = PaymentIncident.objects.get(
                order=order, kind="post_approval_incident"
            )
            self.assertEqual(reversal.detail_code, "refunded")
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                StockReservation.objects.get(order=order).status, "consumed"
            )

    def test_post_approval_success_keeps_coverage_after_sixty_checks_until_window_end(self):
        order_id = f"ORD01POST60{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        approved_remote = provider_order(payload, order_id=order_id)
        self.gateway.get_handler = lambda order_key: approved_remote
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
        ):
            now = attempt.approved_at + timedelta(seconds=5)
            for index in range(60):
                result = reconcile_pending_payments(now=now)
                self.assertEqual(
                    result["post_approval_checked"], 1, index
                )
                attempt.refresh_from_db()
                if index < 59:
                    self.assertIsNotNone(
                        attempt.post_approval_next_check_at
                    )
                    now = attempt.post_approval_next_check_at
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertIsNotNone(attempt.post_approval_next_check_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )

            refunded_remote = provider_order(
                payload,
                order_id=order_id,
                status="refunded",
                status_detail="refunded",
                payment_status="refunded",
                payment_status_detail="refunded",
            )
            self.gateway.get_handler = lambda order_key: refunded_remote
            later = attempt.post_approval_next_check_at
            result = reconcile_pending_payments(now=later)
            self.assertEqual(result["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertTrue(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_incident",
                    detail_code="refunded",
                ).exists()
            )
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )

    def test_post_approval_inconsistent_cap_fails_closed_with_incident(self):
        order_id = f"ORD01POSTCFG{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        approved_remote = provider_order(payload, order_id=order_id)
        self.gateway.get_handler = lambda order_key: approved_remote
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=2,
        ):
            now = attempt.approved_at + timedelta(seconds=5)
            first = reconcile_pending_payments(now=now)
            self.assertEqual(first["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 1)
            self.assertIsNone(attempt.post_approval_alerted_at)

            second = reconcile_pending_payments(
                now=attempt.post_approval_next_check_at
            )
            self.assertEqual(second["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 2)
            self.assertIsNotNone(attempt.post_approval_alerted_at)
            self.assertIsNone(attempt.post_approval_next_check_at)
            incident = PaymentIncident.objects.get(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            )
            self.assertEqual(
                incident.detail_code, "post_approval_config_inconsistent"
            )
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            get_calls = [
                call for call in self.gateway.calls if call[0] == "get"
            ]
            self.assertEqual(len(get_calls), 2)

            repeated = reconcile_pending_payments(
                now=now + timedelta(hours=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertEqual(
                len([call for call in self.gateway.calls if call[0] == "get"]),
                2,
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )

    def test_post_approval_reaches_last_visit_and_ends_normally_at_window_boundary(self):
        order_id = f"ORD01POSTEND{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        approved_remote = provider_order(payload, order_id=order_id)
        self.gateway.get_handler = lambda order_key: approved_remote
        interval = 1200
        window_days = 1
        required_checks = 73
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=window_days,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=interval,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=required_checks,
        ):
            now = attempt.approved_at + timedelta(seconds=5)
            checks = 0
            for _ in range(required_checks + 5):
                attempt.refresh_from_db()
                if checks and attempt.post_approval_next_check_at is None:
                    break
                result = reconcile_pending_payments(now=now)
                checks += result["post_approval_checked"]
                attempt.refresh_from_db()
                if attempt.post_approval_next_check_at is None:
                    break
                now = attempt.post_approval_next_check_at
            self.assertEqual(checks, required_checks)
            self.assertEqual(attempt.post_approval_checks, required_checks)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertIsNone(attempt.post_approval_next_check_at)
            last_check_at = attempt.post_approval_checked_at
            self.assertEqual(
                last_check_at,
                attempt.approved_at + timedelta(days=window_days),
            )
            get_calls = [
                call for call in self.gateway.calls if call[0] == "get"
            ]
            self.assertEqual(len(get_calls), required_checks)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )

            after = reconcile_pending_payments(
                now=attempt.approved_at
                + timedelta(days=window_days, minutes=1)
            )
            self.assertEqual(after["post_approval_checked"], 0)
            self.assertEqual(
                len([call for call in self.gateway.calls if call[0] == "get"]),
                required_checks,
            )
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )

    def _prepare_post_approval_boundary(
        self,
        order_id,
        *,
        window_days=1,
        interval=1200,
        checks=60,
        failures=0,
    ):
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        window_end = attempt.approved_at + timedelta(days=window_days)
        PaymentAttempt.objects.filter(pk=attempt.pk).update(
            post_approval_checks=checks,
            post_approval_failures=failures,
            post_approval_checked_at=(
                window_end - timedelta(seconds=interval)
            ),
            post_approval_next_check_at=window_end,
            post_approval_alerted_at=None,
            post_approval_last_error=(
                "provider_http_503" if failures else ""
            ),
        )
        attempt.refresh_from_db()
        return order, variant, attempt, payload, window_end

    def test_post_approval_late_tick_within_grace_completes_final_observation(self):
        order_id = f"ORD01POSTGRACE{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        approved_remote = provider_order(payload, order_id=order_id)
        self.gateway.get_handler = lambda key: approved_remote
        late_now = window_end + timedelta(seconds=30)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=late_now)
            self.assertEqual(result["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_checked_at, late_now)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
            get_calls = [
                call for call in self.gateway.calls if call[0] == "get"
            ]
            self.assertEqual(len(get_calls), 1)

            after = reconcile_pending_payments(
                now=late_now + timedelta(seconds=301)
            )
            self.assertEqual(after["post_approval_checked"], 0)
            self.assertEqual(
                len([call for call in self.gateway.calls if call[0] == "get"]),
                1,
            )
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_post_approval_delayed_tick_beyond_grace_alerts_coverage_gap_and_preserves_reversal(self):
        order_id = f"ORD01POSTGAP{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        approved_remote = provider_order(payload, order_id=order_id)
        self.gateway.get_handler = lambda key: approved_remote
        late_now = window_end + timedelta(seconds=301)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=late_now)
            self.assertEqual(result["post_approval_checked"], 0)
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertIsNotNone(attempt.post_approval_alerted_at)
            self.assertIsNone(attempt.post_approval_next_check_at)
            incident = PaymentIncident.objects.get(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            )
            self.assertEqual(
                incident.detail_code, "post_approval_coverage_gap"
            )
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            self.assertEqual(
                incident.evidence.get("failure_code"),
                "post_approval_coverage_gap",
            )
            self.assertNotIn("secret", json.dumps(incident.evidence))

            repeated = reconcile_pending_payments(
                now=late_now + timedelta(hours=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )

            refunded_remote = provider_order(
                payload,
                order_id=order_id,
                status="refunded",
                status_detail="refunded",
                payment_status="refunded",
                payment_status_detail="refunded",
            )
            self.gateway.get_handler = lambda key: refunded_remote
            event = self._store_signed_event(
                refunded_remote, action="order_refunded"
            )
            processed = process_webhook_event(
                event.pk, now=late_now + timedelta(hours=2)
            )
            self.assertEqual(processed["status"], "processed")
            reversal = PaymentIncident.objects.get(
                order=order, kind="post_approval_incident"
            )
            self.assertEqual(reversal.detail_code, "refunded")
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )
            self.assertEqual(
                StockReservation.objects.get(order=order).status, "consumed"
            )

    def test_new_post_approval_records_monitoring_and_first_check_is_normal(self):
        order_id = f"ORD01POSTNEW{uuid.uuid4().hex[:8].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        self.assertEqual(
            attempt.post_approval_next_check_at, attempt.approved_at
        )
        self.assertEqual(attempt.post_approval_checks, 0)
        self.assertIsNone(attempt.post_approval_checked_at)
        self.assertIsNone(attempt.post_approval_alerted_at)
        self.gateway.get_handler = lambda key: provider_order(
            payload, order_id=order_id
        )
        now = attempt.approved_at + timedelta(seconds=5)
        interval = 1200
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=interval,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=now)
            self.assertEqual(result["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 1)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_checked_at, now)
            self.assertEqual(
                attempt.post_approval_next_check_at,
                now + timedelta(seconds=interval),
            )
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_new_post_approval_without_ticks_alerts_gap_once_and_keeps_reversal(self):
        order_id = f"ORD01POSTNOTICK{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        self.assertEqual(
            attempt.post_approval_next_check_at, attempt.approved_at
        )
        late_now = attempt.approved_at + timedelta(
            days=1, seconds=300, milliseconds=1
        )
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=late_now)
            self.assertEqual(result["post_approval_checked"], 0)
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 0)
            self.assertIsNotNone(attempt.post_approval_alerted_at)
            self.assertIsNone(attempt.post_approval_next_check_at)
            incident = PaymentIncident.objects.get(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            )
            self.assertEqual(
                incident.detail_code, "post_approval_coverage_gap"
            )
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            self.assertEqual(
                incident.evidence.get("failure_code"),
                "post_approval_coverage_gap",
            )
            self.assertNotIn("secret", json.dumps(incident.evidence))

            repeated = reconcile_pending_payments(
                now=late_now + timedelta(hours=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )

            refunded_remote = provider_order(
                payload,
                order_id=order_id,
                status="refunded",
                status_detail="refunded",
                payment_status="refunded",
                payment_status_detail="refunded",
            )
            self.gateway.get_handler = lambda key: refunded_remote
            event = self._store_signed_event(
                refunded_remote, action="order_refunded"
            )
            processed = process_webhook_event(
                event.pk, now=late_now + timedelta(hours=2)
            )
            self.assertEqual(processed["status"], "processed")
            reversal = PaymentIncident.objects.get(
                order=order, kind="post_approval_incident"
            )
            self.assertEqual(reversal.detail_code, "refunded")
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            self.assertEqual(
                StockMovement.objects.filter(variant_id=variant.pk).count(), 1
            )
            self.assertEqual(
                Variant.objects.get(pk=variant.pk).stock_quantity, 2
            )
            self.assertEqual(
                StockReservation.objects.get(order=order).status, "consumed"
            )

    def test_post_approval_exact_grace_boundary_allows_final_observation(self):
        order_id = f"ORD01POSTEXACT{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = lambda key: provider_order(
            payload, order_id=order_id
        )
        exact_now = window_end + timedelta(seconds=300)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=exact_now)
            self.assertEqual(result["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_checked_at, exact_now)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_post_approval_just_after_grace_boundary_alerts_without_consulting(self):
        order_id = f"ORD01POSTLATE{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = lambda key: provider_order(
            payload, order_id=order_id
        )
        after_grace = window_end + timedelta(seconds=300, milliseconds=1)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=after_grace)
            self.assertEqual(result["post_approval_checked"], 0)
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertIsNotNone(attempt.post_approval_alerted_at)
            incident = PaymentIncident.objects.get(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            )
            self.assertEqual(
                incident.detail_code, "post_approval_coverage_gap"
            )
            repeated = reconcile_pending_payments(
                now=after_grace + timedelta(hours=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 0
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )

    def test_post_approval_failure_at_exact_grace_boundary_alerts_once_with_sanitized_failure(self):
        order_id = f"ORD01POSTFAILG{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = ProviderResponse(
            503, {"message": "do-not-leak-secret"}
        )
        exact_now = window_end + timedelta(seconds=300)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            failed = reconcile_pending_payments(now=exact_now)
            self.assertEqual(failed["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(attempt.post_approval_checked_at, exact_now)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertEqual(attempt.post_approval_alerted_at, exact_now)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            incident = PaymentIncident.objects.get(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            )
            self.assertEqual(incident.detail_code, "provider_http_503")
            self.assertEqual(
                incident.evidence.get("failure_code"), "provider_http_503"
            )
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            self.assertNotIn("secret", json.dumps(incident.evidence))

            repeated = reconcile_pending_payments(
                now=exact_now + timedelta(seconds=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(attempt.post_approval_alerted_at, exact_now)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )

            later = reconcile_pending_payments(
                now=exact_now + timedelta(hours=1)
            )
            self.assertEqual(later["post_approval_checked"], 0)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_legacy_zero_check_approval_past_window_is_not_alerted(self):
        order_id = f"ORD01POSTLEGACY{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, _ = self._paid_attempt_fixture(
            order_id
        )
        now = timezone.now()
        PaymentAttempt.objects.filter(pk=attempt.pk).update(
            approved_at=now - timedelta(days=2),
            post_approval_checks=0,
            post_approval_failures=0,
            post_approval_checked_at=None,
            post_approval_next_check_at=None,
            post_approval_alerted_at=None,
            post_approval_last_error="",
        )
        attempt.refresh_from_db()
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=now)
            self.assertEqual(result["post_approval_checked"], 0)
            self.assertFalse(
                any(call[0] == "get" for call in self.gateway.calls)
            )
            legacy_attempt = PaymentAttempt.objects.get(pk=attempt.pk)
            self.assertIsNone(legacy_attempt.post_approval_alerted_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_post_approval_failure_within_grace_schedules_retry_and_recovers(self):
        order_id = f"ORD01POSTGRFAIL{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = ProviderResponse(
            503, {"message": "do-not-leak-secret"}
        )
        failed_at = window_end + timedelta(seconds=30)
        retry_at = window_end + timedelta(seconds=90)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            failed = reconcile_pending_payments(now=failed_at)
            self.assertEqual(failed["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(attempt.post_approval_checked_at, failed_at)
            self.assertEqual(attempt.post_approval_next_check_at, retry_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )

            not_due = reconcile_pending_payments(
                now=window_end + timedelta(seconds=60)
            )
            self.assertEqual(not_due["post_approval_checked"], 0)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(attempt.post_approval_checked_at, failed_at)
            self.assertEqual(attempt.post_approval_next_check_at, retry_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                0,
            )

            self.gateway.get_handler = lambda key: provider_order(
                payload, order_id=order_id
            )
            recovered = reconcile_pending_payments(now=retry_at)
            self.assertEqual(recovered["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_last_error, "")
            self.assertEqual(attempt.post_approval_checked_at, retry_at)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 2
            )
            self.assertEqual(self.gateway.create_count, 1)
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                0,
            )

            repeated = reconcile_pending_payments(
                now=window_end + timedelta(seconds=301)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 2
            )
            self.assertEqual(self.gateway.create_count, 1)
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                0,
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )

    def test_post_approval_failure_retries_at_deadline_and_recovers(self):
        order_id = f"ORD01POSTDEADL{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = ProviderResponse(
            503, {"message": "do-not-leak-secret"}
        )
        first_failure = window_end + timedelta(seconds=30)
        second_failure = window_end + timedelta(seconds=90)
        third_failure = window_end + timedelta(seconds=210)
        deadline = window_end + timedelta(seconds=300)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            for index, at, expected_failures, expected_next in (
                (1, first_failure, 1, second_failure),
                (2, second_failure, 2, third_failure),
                (3, third_failure, 3, deadline),
            ):
                result = reconcile_pending_payments(now=at)
                self.assertEqual(
                    result["post_approval_checked"], 1, index
                )
                attempt.refresh_from_db()
                self.assertEqual(
                    attempt.post_approval_failures, expected_failures
                )
                self.assertEqual(
                    attempt.post_approval_checks, 60
                )
                self.assertEqual(
                    attempt.post_approval_last_error,
                    "provider_http_503",
                )
                self.assertEqual(attempt.post_approval_checked_at, at)
                self.assertEqual(
                    attempt.post_approval_next_check_at, expected_next
                )
                self.assertIsNone(attempt.post_approval_alerted_at)
                self.assertEqual(
                    len([c for c in self.gateway.calls if c[0] == "get"]),
                    index,
                )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                0,
            )

            self.gateway.get_handler = lambda key: provider_order(
                payload, order_id=order_id
            )
            recovered = reconcile_pending_payments(now=deadline)
            self.assertEqual(recovered["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_last_error, "")
            self.assertEqual(attempt.post_approval_checked_at, deadline)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 4
            )
            self.assertEqual(self.gateway.create_count, 1)
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                0,
            )

            repeated = reconcile_pending_payments(
                now=deadline + timedelta(seconds=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 4
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )

    def test_post_approval_completed_final_observation_ignores_late_failure(self):
        from payments import services as payment_services

        order_id = f"ORD01POSTLATEF{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = lambda key: provider_order(
            payload, order_id=order_id
        )
        deadline = window_end + timedelta(seconds=300)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=deadline)
            self.assertEqual(result["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_checked_at, deadline)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)

            self.assertFalse(
                payment_services._record_post_approval_failure(
                    attempt.pk,
                    "provider_http_503",
                    now=deadline,
                    max_checks=73,
                    window_days=1,
                )
            )
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_last_error, "")
            self.assertEqual(attempt.post_approval_checked_at, deadline)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)
            self.assertFalse(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).exists()
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_post_approval_completed_final_observation_ignores_duplicate_success(self):
        from payments import services as payment_services

        order_id = f"ORD01POSTLATES{uuid.uuid4().hex[:6].upper()}"
        _order, _variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = lambda key: provider_order(
            payload, order_id=order_id
        )
        deadline = window_end + timedelta(seconds=300)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            result = reconcile_pending_payments(now=deadline)
            self.assertEqual(result["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertFalse(
                payment_services._record_post_approval_success(
                    attempt.pk,
                    now=deadline,
                    interval=1200,
                    window_days=1,
                    max_checks=73,
                    required_checks=73,
                )
            )
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 61)
            self.assertEqual(attempt.post_approval_failures, 0)
            self.assertEqual(attempt.post_approval_checked_at, deadline)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertIsNone(attempt.post_approval_alerted_at)

    def test_post_approval_failure_without_ticks_until_after_grace_alerts_once(self):
        order_id = f"ORD01POSTSILENT{uuid.uuid4().hex[:6].upper()}"
        order, variant, attempt, payload, window_end = (
            self._prepare_post_approval_boundary(order_id)
        )
        self.gateway.get_handler = ProviderResponse(
            503, {"message": "do-not-leak-secret"}
        )
        failed_at = window_end + timedelta(seconds=30)
        late_now = window_end + timedelta(seconds=301)
        with self.settings(
            PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS=1,
            PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS=1200,
            PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS=73,
            PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS=300,
            PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS=60,
            PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS=300,
        ):
            failed = reconcile_pending_payments(now=failed_at)
            self.assertEqual(failed["post_approval_checked"], 1)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(
                attempt.post_approval_next_check_at,
                failed_at + timedelta(seconds=60),
            )
            self.assertIsNone(attempt.post_approval_alerted_at)

            alerted = reconcile_pending_payments(now=late_now)
            self.assertEqual(alerted["post_approval_checked"], 0)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_checks, 60)
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(attempt.post_approval_checked_at, failed_at)
            self.assertIsNone(attempt.post_approval_next_check_at)
            self.assertEqual(attempt.post_approval_alerted_at, late_now)
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            incident = PaymentIncident.objects.get(
                order=order,
                kind="post_approval_reconciliation_exhausted",
            )
            self.assertEqual(incident.detail_code, "provider_http_503")
            self.assertEqual(
                incident.evidence.get("failure_code"), "provider_http_503"
            )
            self.assertEqual(incident.evidence.get("source"), "post_approval")
            self.assertNotIn("secret", json.dumps(incident.evidence))

            repeated = reconcile_pending_payments(
                now=late_now + timedelta(hours=1)
            )
            self.assertEqual(repeated["post_approval_checked"], 0)
            attempt.refresh_from_db()
            self.assertEqual(attempt.post_approval_failures, 1)
            self.assertEqual(
                attempt.post_approval_last_error, "provider_http_503"
            )
            self.assertEqual(
                len([c for c in self.gateway.calls if c[0] == "get"]), 1
            )
            self.assertEqual(
                PaymentIncident.objects.filter(
                    order=order,
                    kind="post_approval_reconciliation_exhausted",
                ).count(),
                1,
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant.pk).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )

    @unittest.skipUnless(
        connection.vendor == "postgresql",
        "requires PostgreSQL integer column capacity",
    )
    def test_post_approval_counters_support_full_window_beyond_smallint_in_postgresql(self):
        from payments import services as payment_services

        self.assertEqual(
            payment_services._post_approval_required_checks(60, 30),
            43201,
        )
        self.assertGreaterEqual(
            payment_services._post_approval_counter_capacity(),
            43201,
        )
        order_id = f"ORD01POSTBIG{uuid.uuid4().hex[:6].upper()}"
        _order, _variant, attempt, _payload, _ = (
            self._paid_attempt_fixture(order_id)
        )
        now = attempt.approved_at + timedelta(seconds=30)
        PaymentAttempt.objects.filter(pk=attempt.pk).update(
            post_approval_checks=32767,
            post_approval_failures=32767,
            post_approval_checked_at=now - timedelta(seconds=60),
            post_approval_next_check_at=now,
        )
        self.assertTrue(
            payment_services._record_post_approval_success(
                attempt.pk,
                now=now,
                interval=60,
                window_days=30,
                max_checks=43201,
                required_checks=43201,
            )
        )
        attempt.refresh_from_db()
        self.assertEqual(attempt.post_approval_checks, 32768)
        self.assertEqual(attempt.post_approval_failures, 0)
        self.assertIsNone(attempt.post_approval_alerted_at)

        PaymentAttempt.objects.filter(pk=attempt.pk).update(
            post_approval_failures=32767,
            post_approval_checked_at=now,
            post_approval_next_check_at=now,
        )
        self.assertTrue(
            payment_services._record_post_approval_failure(
                attempt.pk,
                "provider_http_503",
                now=now + timedelta(seconds=1),
                max_checks=43201,
                window_days=30,
            )
        )
        attempt.refresh_from_db()
        self.assertEqual(attempt.post_approval_failures, 32768)
        self.assertIsNone(attempt.post_approval_alerted_at)
