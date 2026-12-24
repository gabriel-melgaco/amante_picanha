import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from orders.models import (
    CommercialLimitReservation,
    Order,
    StockReservation,
)
from orders.services import OrderConflict, cancel_owned_order, expire_overdue_orders
from payments.config import get_mercado_pago_runtime
from payments.gateway import PaymentProviderError, ProviderResponse
from payments.models import PaymentAttempt, PaymentIncident
from payments.services import _apply_remote_snapshot
from payments.tests.utils import (
    PaymentAPITestBase,
    challenge_order,
    pix_pending_order,
    provider_order,
)
from products.models import StockMovement, Variant


class PaymentAttemptAPITests(PaymentAPITestBase):
    def test_requires_auth_verified_csrf_ownership_and_strict_body(self):
        order, listing, variant, quote = self.make_payment_order()
        payload = self.attempt_payload("pix")

        self.client.logout()
        response = self.post_attempt(order.pk, payload)
        self.assertEqual(response.status_code, 401)

        unverified = self.create_user("unverified-pay@example.com", verified=False)
        self.client.force_login(unverified)
        response = self.post_attempt(order.pk, payload)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "email_verification_required")

        other = self.create_user("other-pay@example.com", verified=True)
        from clients.services import confirm_client_profile
        from clients.tests.api_utils import PJ

        confirm_client_profile(other, **PJ)
        self.client.force_login(other)
        response = self.post_attempt(order.pk, payload)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "payment_not_found")
        self.assertEqual(
            self.client.get(
                f"/api/orders/{order.pk}/payment-options/"
            ).status_code,
            404,
        )

        self.client.force_login(self.user)
        response = self.client.post(
            f"/api/orders/{order.pk}/payments/",
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

        for bad in (
            {**payload, "amount": "1.00"},
            {**payload, "user_id": 2},
            {**payload, "webhook_url": "https://evil.example/"},
            {**payload, "method": "debit"},
            {**payload, "operation_id": "not-a-uuid"},
            {**payload, "settings_version": True},
            {
                **self.attempt_payload("card"),
                "card_token": "short",
            },
            {
                **self.attempt_payload("card"),
                "payment_method_id": "VISA!",
            },
            {
                **self.attempt_payload("card", installments=0),
            },
            {
                **self.attempt_payload("card"),
                "payer": {"email": "evil@example.com"},
            },
        ):
            response = self.post_attempt(order.pk, bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertEqual(response.json()["code"], "validation_error")
        self.assertEqual(self.gateway.create_count, 0)
        self.assertEqual(PaymentAttempt.objects.count(), 0)

    def test_pix_created_late_renews_reservations_for_30_minutes_and_qr_only_after_persist(self):
        order, listing, variant, quote = self.make_payment_order()
        now = timezone.now()
        original = now + timedelta(minutes=2)
        Order.objects.filter(pk=order.pk).update(
            reservation_expires_at=original
        )
        StockReservation.objects.filter(order=order).update(expires_at=original)
        CommercialLimitReservation.objects.filter(order=order).update(
            expires_at=original
        )
        order.refresh_from_db()
        captured = {}

        def create(payload, idempotency_key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01PIXLATE00001")

        self.gateway.create_handler = create
        attempt, payload = self.create_pix_attempt(order)
        self.assertEqual(attempt["status"], "pending")
        self.assertNotIn("pix", attempt)
        self.assertNotIn("qr_code", json.dumps(attempt))
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["expiration_time"],
            "PT30M",
        )
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["payment_method"],
            {"id": "pix", "type": "bank_transfer"},
        )
        self.assertEqual(captured["payload"]["total_amount"], "120.00")
        self.assertTrue(
            captured["payload"]["external_reference"].startswith("AP")
        )
        self.assertEqual(captured["payload"]["payer"]["email"], self.user.email)

        order.refresh_from_db()
        self.assertIsNotNone(order.payment_hold_until)
        self.assertGreater(
            order.payment_hold_until, now + timedelta(minutes=29)
        )
        self.assertGreater(order.payment_hold_until, original)
        self.assertEqual(order.reservation_expires_at, original)
        reservation = StockReservation.objects.get(order=order)
        self.assertGreater(reservation.expires_at, now + timedelta(minutes=29))
        commercial = CommercialLimitReservation.objects.get(order=order)
        self.assertGreater(commercial.expires_at, now + timedelta(minutes=29))
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertEqual(StockMovement.objects.count(), 0)

        # GET detail fetches the same remote order and returns its QR to the owner.
        self.gateway.get_handler = lambda order_id: pix_pending_order(
            captured["payload"], order_id=order_id
        )
        response = self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(response.status_code, 200, response.content.decode())
        detail = response.json()["attempt"]
        self.assertEqual(detail["status"], "pending")
        self.assertIsNotNone(detail["pix"])
        self.assertEqual(
            detail["pix"]["qr_code"], "00020126580014br.gov.bcb.pix-test-code"
        )
        self.assertTrue(detail["pix"]["qr_code_base64"])
        self.assertEqual(self.gateway.create_count, 1)

        # Refresh again recovers the same charge instead of creating another.
        detail_again = self.get_attempt(
            order.pk, attempt["attempt_id"]
        ).json()["attempt"]
        self.assertEqual(detail_again["pix"], detail["pix"])
        self.assertEqual(self.gateway.create_count, 1)

        # Another user cannot read the attempt or the QR.
        other = self.create_user("other-qr@example.com", verified=True)
        self.client.force_login(other)
        response = self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(response.status_code, 404)
        self.client.force_login(self.user)

        # If reading the QR fails, no second charge is created.
        self.gateway.get_handler = PaymentProviderError(
            "payment_provider_unavailable", retryable=True
        )
        response = self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(response.status_code, 200)
        failed_detail = response.json()["attempt"]
        self.assertIsNone(failed_detail["pix"])
        self.assertTrue(failed_detail["sync_error"])
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(
            PaymentAttempt.objects.filter(order=order).count(), 1
        )

    def test_pix_after_original_expiry_fails_before_remote_post(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        expired = timezone.now() - timedelta(seconds=1)
        Order.objects.filter(pk=order.pk).update(
            reservation_expires_at=expired
        )
        StockReservation.objects.filter(order=order).update(expires_at=expired)
        CommercialLimitReservation.objects.filter(order=order).update(
            expires_at=expired
        )
        order.refresh_from_db()
        response = self.post_attempt(
            order.pk, self.attempt_payload("pix")
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "order_expired")
        self.assertEqual(self.gateway.create_count, 0)
        self.assertEqual(PaymentAttempt.objects.count(), 0)

    def test_idempotency_same_operation_and_conflicting_intent(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        operation_id = str(uuid.uuid4())
        payload = self.attempt_payload(
            "pix", operation_id=operation_id
        )
        first_payload = {}

        def create(payload, idempotency_key):
            first_payload.update(payload)
            return pix_pending_order(payload)

        self.gateway.create_handler = create
        first = self.post_attempt(order.pk, payload)
        self.assertEqual(first.status_code, 201)
        attempt_id = first.json()["attempt"]["attempt_id"]
        self.assertFalse(first.json()["replayed"])
        self.gateway.get_handler = lambda order_id: pix_pending_order(
            first_payload, order_id=order_id
        )

        replay = self.post_attempt(order.pk, payload)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])
        self.assertEqual(
            replay.json()["attempt"]["attempt_id"], attempt_id
        )
        self.assertEqual(self.gateway.create_count, 1)

        conflict = self.post_attempt(
            order.pk,
            {**payload, "settings_version": payload["settings_version"] + 1},
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            conflict.json()["code"], "payment_operation_conflict"
        )
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_second_attempt_blocked_until_pending_pix_is_remotely_cancelled(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, idempotency_key):
            if "pix" == payload["transactions"]["payments"][0]["payment_method"]["id"]:
                captured["pix"] = payload
                return pix_pending_order(payload, order_id="ORD01PIXSWITCH01")
            return provider_order(
                payload, order_id="ORD01CARDSWITCH1"
            )

        self.gateway.create_handler = create
        pix_attempt, _ = self.create_pix_attempt(order)
        self.assertEqual(pix_attempt["status"], "pending")

        # Other operation/key, same method: no second remote charge.
        response = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "payment_in_progress")
        self.assertEqual(self.gateway.create_count, 1)

        # Switching to card requires verified remote cancellation first.
        self.gateway.get_handler = lambda order_id: pix_pending_order(
            captured["pix"], order_id=order_id
        )
        self.gateway.cancel_handler = lambda order_id: provider_order(
            captured["pix"],
            order_id=order_id,
            status="canceled",
            status_detail="canceled_transaction",
            payment_status="canceled",
            payment_status_detail="canceled_transaction",
        )
        response = self.post_attempt(
            order.pk,
            self.attempt_payload("card", installments=2),
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assertEqual(response.json()["attempt"]["method"], "card")
        self.assertEqual(response.json()["attempt"]["status"], "approved")
        self.assertEqual(self.gateway.create_count, 2)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        methods = [call[0] for call in self.gateway.calls]
        self.assertIn("cancel", methods)
        self.assertLess(methods.index("cancel"), len(methods) - 1)

    def test_timeout_marks_uncertain_and_queries_reference_before_new_post(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        payload = self.attempt_payload("pix")
        captured = {}

        def timeout_create(payload, idempotency_key):
            captured["payload"] = payload
            raise PaymentProviderError("payment_provider_timeout", retryable=True)

        self.gateway.create_handler = timeout_create
        response = self.post_attempt(order.pk, payload)
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "uncertain")
        order.refresh_from_db()
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "payment_uncertain")
        self.assertEqual(PaymentAttempt.objects.count(), 1)
        self.assertTrue(PaymentIncident.objects.filter(kind="provider_uncertain").exists())

        # Reference found and approved remotely: confirm paid, no new POST.
        self.gateway.search_handler = lambda ref, begin, end: ProviderResponse(
            200,
            {
                "data": [
                    provider_order(
                        captured["payload"], order_id="ORD01LOSTFOUND01"
                    )
                ]
            },
        )
        response = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "order_already_paid")
        self.assertEqual(self.gateway.create_count, 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(StockMovement.objects.count(), 1)

        # Not found on a second order allows a new attempt with a new key/token.
        order2, _l2, _v2, _q2 = self.make_payment_order()
        self.gateway.create_handler = timeout_create
        first = self.post_attempt(order2.pk, self.attempt_payload("pix"))
        self.assertEqual(first.json()["attempt"]["status"], "uncertain")
        self.gateway.search_handler = lambda ref, begin, end: ProviderResponse(
            200, {"data": []}
        )
        self.gateway.create_handler = lambda payload, key: provider_order(
            payload, order_id="ORD01RETRYAFTER1"
        )
        second = self.post_attempt(order2.pk, self.attempt_payload("card"))
        self.assertEqual(second.status_code, 201, second.content.decode())
        self.assertEqual(second.json()["attempt"]["status"], "approved")
        self.assertTrue(
            PaymentAttempt.objects.filter(
                order=order2, failure_code="provider_order_not_found"
            ).exists()
        )
        self.assertEqual(
            PaymentAttempt.objects.filter(order=order2).count(), 2
        )

    def test_3ds_challenge_holds_reservation_for_45_minutes_and_never_approves_from_browser(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        now = timezone.now()
        original = now + timedelta(minutes=5)
        Order.objects.filter(pk=order.pk).update(
            reservation_expires_at=original
        )
        StockReservation.objects.filter(order=order).update(expires_at=original)
        CommercialLimitReservation.objects.filter(order=order).update(
            expires_at=original
        )
        order.refresh_from_db()
        captured = {}

        def create(payload, idempotency_key):
            captured["payload"] = payload
            return challenge_order(payload, order_id="ORD01CHALLENGE01")

        self.gateway.create_handler = create
        attempt, payload = self.create_card_attempt(order, installments=2)
        self.assertEqual(attempt["status"], "action_required")
        self.assertNotIn("three_ds", attempt)
        self.assertEqual(
            captured["payload"]["config"]["online"]["transaction_security"],
            {"validation": "on_fraud_risk", "liability_shift": "required"},
        )
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["payment_method"]["type"],
            "credit_card",
        )
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["payment_method"]["installments"],
            2,
        )
        self.assertEqual(captured["payload"]["total_amount"], "126.00")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertGreater(
            order.payment_hold_until, now + timedelta(minutes=44)
        )
        self.assertGreater(
            order.payment_hold_until, original + timedelta(minutes=39)
        )
        self.assertEqual(order.reservation_expires_at, original)
        reservation = StockReservation.objects.get(order=order)
        self.assertGreater(reservation.expires_at, now + timedelta(minutes=44))
        self.assertEqual(StockMovement.objects.count(), 0)

        self.gateway.get_handler = lambda order_id: challenge_order(
            captured["payload"], order_id=order_id
        )
        detail = self.get_attempt(order.pk, attempt["attempt_id"])
        self.assertEqual(detail.status_code, 200)
        data = detail.json()["attempt"]
        self.assertEqual(data["status"], "action_required")
        self.assertTrue(
            data["three_ds"]["challenge_url"].startswith(
                "https://www.mercadopago.com.br/"
            )
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)

        # Challenge declined remotely: never approve.
        self.gateway.get_handler = lambda order_id: provider_order(
            captured["payload"],
            order_id=order_id,
            status="failed",
            status_detail="cc_rejected_3ds_challenge",
            payment_status="failed",
            payment_status_detail="cc_rejected_3ds_challenge",
        )
        changed = self.get_attempt(order.pk, attempt["attempt_id"]).json()["attempt"]
        self.assertEqual(changed["status"], "declined")
        self.assertIn("cc_rejected_3ds_challenge", changed["failure_code"])
        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.PAID)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_in_flight_preparing_attempt_protects_holds_until_response_extends_it(self):
        order, _listing, variant, _quote = self.make_payment_order()
        now = timezone.now()
        deadline = now + timedelta(seconds=1)
        Order.objects.filter(pk=order.pk).update(
            reservation_expires_at=deadline,
            payment_hold_until=None,
        )
        StockReservation.objects.filter(order=order).update(expires_at=deadline)
        CommercialLimitReservation.objects.filter(order=order).update(
            expires_at=deadline
        )
        order.refresh_from_db()
        attempt_id = uuid.uuid4()
        PaymentAttempt.objects.create(
            id=attempt_id,
            order=order,
            user=self.user,
            method="card",
            operation_id=uuid.uuid4(),
            intent_signature="a" * 64,
            reference=f"AP{attempt_id.hex}",
            provider_idempotency_key=str(attempt_id),
            status="preparing",
            base_amount=order.total,
            rate_percent="0.0000",
            surcharge_amount="0.00",
            total_amount=order.total,
            installment_amount=order.total,
            installments=1,
            settings_version=0,
            environment="sandbox",
            credential_fingerprint="b" * 64,
            card_brand="visa",
            preparing_until=now + timedelta(minutes=2),
        )
        after_deadline = deadline + timedelta(seconds=1)
        result = expire_overdue_orders(limit=10, now=after_deadline)
        self.assertEqual(result["expired"], 0)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "active"
        )
        with self.assertRaises(OrderConflict) as caught:
            cancel_owned_order(self.user, order.pk, now=after_deadline)
        self.assertEqual(caught.exception.code, "payment_in_progress")
        self.assertEqual(StockMovement.objects.count(), 0)

        challenge_data = {
            "id": "ORD01INFLIGHT001",
            "type": "online",
            "external_reference": f"AP{attempt_id.hex}",
            "total_amount": "120.00",
            "currency": "BRL",
            "user_id": "12345",
            "status": "action_required",
            "status_detail": "pending_challenge",
            "transactions": {
                "payments": [
                    {
                        "id": "PAY01INFLIGHT01",
                        "amount": "120.00",
                        "status": "action_required",
                        "status_detail": "pending_challenge",
                        "payment_method": {
                            "id": "visa",
                            "type": "credit_card",
                            "installments": 1,
                            "transaction_security": {
                                "url": (
                                    "https://www.mercadopago.com.br/auth/challenge"
                                )
                            },
                        },
                    }
                ]
            },
        }
        attempt, classification = _apply_remote_snapshot(
            attempt_id,
            challenge_data,
            source="create",
            now=after_deadline,
            runtime=get_mercado_pago_runtime(),
        )
        self.assertFalse(classification.incident_kind)
        self.assertEqual(attempt.status, "action_required")
        order.refresh_from_db()
        self.assertEqual(order.reservation_expires_at, deadline)
        self.assertGreater(
            order.payment_hold_until,
            after_deadline + timedelta(minutes=44),
        )
        self.assertGreater(
            StockReservation.objects.get(order=order).expires_at,
            after_deadline + timedelta(minutes=44),
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_unsafe_challenge_url_is_not_exposed(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        self.gateway.create_handler = lambda payload, key: challenge_order(
            payload,
            order_id="ORD01BADCHALLENGE",
            method_extra={
                "transaction_security": {
                    "url": "https://evil.example/challenge"
                }
            },
        )
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=1)
        )
        self.assertEqual(response.status_code, 201)
        attempt = response.json()["attempt"]
        self.assertNotEqual(attempt["status"], "action_required")
        self.assertEqual(attempt["status"], "uncertain")
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order, kind="provider_contract"
            ).exists()
        )

    def test_remote_amount_interest_or_currency_divergence_never_approves(self):
        cases = [
            (
                "amount",
                lambda payload: provider_order(payload, amount="119.99"),
                "amount_mismatch",
            ),
            (
                "currency",
                lambda payload: provider_order(payload, currency="USD"),
                "currency_mismatch",
            ),
            (
                "reference",
                lambda payload: provider_order(
                    payload, external_reference="OTHERREF"
                ),
                "reference_mismatch",
            ),
            (
                "account",
                lambda payload: provider_order(payload, user_id="99999"),
                "account_mismatch",
            ),
            (
                "interest",
                lambda payload: provider_order(
                    payload,
                    config={
                        "payment_method": {
                            "installments_cost": "buyer"
                        }
                    },
                ),
                "installment_policy_mismatch",
            ),
        ]
        for name, factory, expected_kind in cases:
            with self.subTest(name=name):
                PaymentIncident.objects.all().delete()
                PaymentAttempt.objects.all().delete()
                order, _listing, _variant, _quote = self.make_payment_order()
                self.gateway.create_handler = lambda payload, key, factory=factory: factory(payload)
                response = self.post_attempt(
                    order.pk,
                    self.attempt_payload("card", installments=2),
                )
                self.assertEqual(response.status_code, 201, response.content.decode())
                attempt = response.json()["attempt"]
                self.assertEqual(attempt["status"], "uncertain")
                self.assertTrue(
                    PaymentIncident.objects.filter(
                        order=order, kind=expected_kind
                    ).exists(),
                    (name, list(PaymentIncident.objects.values_list("kind", flat=True))),
                )
                order.refresh_from_db()
                self.assertNotEqual(order.status, Order.Status.PAID)
                self.assertTrue(order.payment_review_required)
                self.assertEqual(StockMovement.objects.count(), 0)
                self.assertEqual(Variant.objects.get(pk=_variant.pk).stock_quantity, 3)
