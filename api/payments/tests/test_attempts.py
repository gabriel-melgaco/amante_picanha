import hashlib
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.utils import timezone

from orders.models import (
    CommercialLimitReservation,
    Order,
    OrderEmailNotification,
    StockReservation,
)
from orders.services import OrderConflict, cancel_owned_order, expire_overdue_orders
from payments.config import get_mercado_pago_runtime
from payments.gateway import PaymentProviderError, ProviderResponse
from payments.models import (
    PaymentAttempt,
    PaymentIncident,
    PaymentInstallmentRate,
    PaymentOperationRecovery,
)
from payments.services import (
    _apply_remote_snapshot,
    reconcile_and_cancel_order,
    reconcile_attempt,
)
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
        summary_response = self.client.get("/api/orders/")
        self.assertEqual(summary_response.status_code, 200)
        summary = summary_response.json()["results"][0]
        self.assertEqual(summary["payment"]["attempt_id"], attempt["attempt_id"])
        self.assertEqual(summary["payment"]["method"], "pix")
        self.assertEqual(summary["payment"]["installments"], 1)
        self.assertEqual(summary["payment"]["status_label"], "Pendente")
        self.assertEqual(summary["payment"]["total_amount"], "120.00")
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
            self.attempt_payload("card", installments=1),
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

        # A valid empty search does not prove absence while the POST or remote
        # indexing can still be unresolved: no new charge is allowed.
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
        self.assertEqual(second.status_code, 409, second.content.decode())
        self.assertEqual(second.json()["code"], "payment_review_required")
        order2.refresh_from_db()
        self.assertEqual(order2.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order2.payment_review_required)
        self.assertEqual(
            PaymentAttempt.objects.filter(order=order2).count(), 1
        )
        self.assertEqual(
            PaymentAttempt.objects.get(order=order2).status, "uncertain"
        )
        self.assertEqual(
            PaymentAttempt.objects.get(order=order2).failure_code,
            "remote_order_absence_unproven",
        )
        self.assertEqual(self.gateway.create_count, 2)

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
        attempt, payload = self.create_card_attempt(order, installments=1)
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
            1,
        )
        self.assertEqual(captured["payload"]["total_amount"], "122.40")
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

    def test_remote_currency_reference_or_account_divergence_never_approves(self):
        cases = [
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
        ]
        for name, factory, expected_kind in cases:
            with self.subTest(name=name):
                PaymentIncident.objects.all().delete()
                PaymentAttempt.objects.all().delete()
                order, _listing, _variant, _quote = self.make_payment_order()
                self.gateway.create_handler = lambda payload, key, factory=factory: factory(payload)
                response = self.post_attempt(
                    order.pk,
                    self.attempt_payload("card", installments=1),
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

    def test_blockers_keep_blocking_even_with_accredited_amount_mismatch(self):
        def with_total_and_paid_mismatch(remote):
            remote["total_amount"] = "1.00"
            remote["transactions"]["payments"][0]["paid_amount"] = "1.00"
            return remote

        cases = [
            (
                "failed_status",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(
                        payload,
                        status="failed",
                        status_detail="cc_rejected_other_reason",
                        payment_status="failed",
                        payment_status_detail="cc_rejected_other_reason",
                    )
                ),
                "amount_mismatch",
                "total_amount_mismatch",
            ),
            (
                "reference",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(payload, external_reference="OTHERREF")
                ),
                "reference_mismatch",
                "external_reference_mismatch",
            ),
            (
                "account",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(payload, user_id="99999")
                ),
                "account_mismatch",
                "seller_account_mismatch",
            ),
            (
                "currency",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(payload, currency="USD")
                ),
                "currency_mismatch",
                "currency_not_brl",
            ),
            (
                "method",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(
                        payload,
                        payment_type="bank_transfer",
                        payment_method_id="pix",
                    )
                ),
                "method_mismatch",
                "payment_method_type_mismatch",
            ),
            (
                "installments",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(payload, installments=2)
                ),
                "installment_mismatch",
                "installments_mismatch",
            ),
            (
                "buyer_financing",
                lambda payload: with_total_and_paid_mismatch(
                    provider_order(
                        payload,
                        config={
                            "payment_method": {
                                "installments_cost": "buyer"
                            }
                        },
                    )
                ),
                "installment_policy_mismatch",
                "provider_would_charge_buyer_interest",
            ),
        ]
        for name, factory, expected_kind, expected_code in cases:
            with self.subTest(name=name):
                order, _listing, variant, _quote = self.make_payment_order()
                installments = 3 if name == "buyer_financing" else 1
                self.gateway.create_handler = (
                    lambda payload, key, factory=factory: factory(payload)
                )
                response = self.post_attempt(
                    order.pk,
                    self.attempt_payload("card", installments=installments),
                )
                self.assertEqual(response.status_code, 201, response.content.decode())
                attempt = response.json()["attempt"]
                self.assertEqual(attempt["status"], "uncertain")
                self.assertEqual(attempt["failure_code"], expected_code)
                incident = PaymentIncident.objects.get(order=order)
                self.assertEqual(incident.kind, expected_kind)
                self.assertEqual(incident.detail_code, expected_code)
                order.refresh_from_db()
                self.assertNotEqual(order.status, Order.Status.PAID)
                self.assertTrue(order.payment_review_required)
                self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 0)
                self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)

    def test_processed_order_requires_accredited_transaction_to_confirm(self):
        cases = [
            (
                "transaction_pending",
                lambda payload: provider_order(
                    payload,
                    status="processed",
                    status_detail="accredited",
                    payment_status="pending",
                    payment_status_detail="pending",
                ),
                "approval_transaction_not_accredited",
            ),
            (
                "order_not_accredited",
                lambda payload: provider_order(
                    payload,
                    status="processed",
                    status_detail="pending",
                    payment_status="processed",
                    payment_status_detail="accredited",
                ),
                "unexpected_order_detail",
            ),
        ]
        for name, factory, expected_code in cases:
            with self.subTest(name=name):
                order, _listing, variant, _quote = self.make_payment_order()
                self.gateway.create_handler = (
                    lambda payload, key, factory=factory: factory(payload)
                )
                response = self.post_attempt(
                    order.pk,
                    self.attempt_payload("card", installments=1),
                )
                self.assertEqual(response.status_code, 201, response.content.decode())
                attempt = response.json()["attempt"]
                self.assertEqual(attempt["status"], "uncertain")
                self.assertEqual(attempt["failure_code"], expected_code)
                incident = PaymentIncident.objects.get(order=order)
                self.assertEqual(incident.kind, "provider_contract")
                self.assertEqual(incident.detail_code, expected_code)
                order.refresh_from_db()
                self.assertNotEqual(order.status, Order.Status.PAID)
                self.assertTrue(order.payment_review_required)
                self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 0)
                self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)

    def test_missing_or_malformed_money_never_confirms(self):
        def pop_field(field):
            def mutate(remote):
                remote.pop(field, None)
            return mutate

        def set_field(field, value):
            def mutate(remote):
                remote[field] = value
            return mutate

        def pop_payment_field(field):
            def mutate(remote):
                remote["transactions"]["payments"][0].pop(field, None)
            return mutate

        def set_payment_field(field, value):
            def mutate(remote):
                remote["transactions"]["payments"][0][field] = value
            return mutate

        cases = [
            ("total_amount_missing", pop_field("total_amount"), "total_amount_mismatch"),
            ("total_amount_malformed", set_field("total_amount", "not-money"), "total_amount_mismatch"),
            ("total_paid_missing", pop_field("total_paid_amount"), "total_paid_amount_mismatch"),
            ("total_paid_malformed", set_field("total_paid_amount", "not-money"), "total_paid_amount_mismatch"),
            ("payment_amount_missing", pop_payment_field("amount"), "payment_amount_mismatch"),
            ("payment_amount_malformed", set_payment_field("amount", "not-money"), "payment_amount_mismatch"),
            ("payment_paid_missing", pop_payment_field("paid_amount"), "payment_paid_amount_mismatch"),
            ("payment_paid_malformed", set_payment_field("paid_amount", "not-money"), "payment_paid_amount_mismatch"),
        ]
        for name, mutate, expected_code in cases:
            with self.subTest(name=name):
                order, _listing, variant, _quote = self.make_payment_order()
                def create(payload, key, mutate=mutate):
                    remote = provider_order(payload, order_id="ORD01BADMONEY001")
                    mutate(remote)
                    return remote
                self.gateway.create_handler = create
                response = self.post_attempt(
                    order.pk,
                    self.attempt_payload("card", installments=1),
                )
                self.assertEqual(response.status_code, 201, response.content.decode())
                attempt = response.json()["attempt"]
                self.assertEqual(attempt["status"], "uncertain")
                self.assertEqual(attempt["failure_code"], expected_code)
                incident = PaymentIncident.objects.get(order=order)
                self.assertEqual(incident.kind, "amount_mismatch")
                self.assertEqual(incident.detail_code, expected_code)
                order.refresh_from_db()
                self.assertNotEqual(order.status, Order.Status.PAID)
                self.assertTrue(order.payment_review_required)
                self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 0)
                self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)

    def test_total_paid_amount_mismatch_confirms_order_and_persists_identity(self):
        order, _listing, variant, _quote = self.make_payment_order()
        remote_holder = {}

        def create(payload, key):
            remote = provider_order(
                payload,
                order_id="ORD01PAIDDIFF01",
                extra={"total_paid_amount": "119.00"},
                config={
                    "payment_method": {"installments_cost": "seller"}
                },
            )
            remote["transactions"]["payments"][0]["paid_amount"] = "119.00"
            remote_holder["data"] = remote
            return remote

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=1)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["failure_code"], "")
        self.assertEqual(attempt["provider_order_id"], "ORD01PAIDDIFF01")
        stored = PaymentAttempt.objects.get(pk=attempt["attempt_id"])
        self.assertEqual(stored.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(stored.provider_order_id, "ORD01PAIDDIFF01")
        self.assertEqual(stored.evidence["provider_order_id"], "ORD01PAIDDIFF01")
        self.assertEqual(
            stored.evidence["provider_transaction_id"],
            "PAY01TESTTRANSACTION01",
        )
        self.assertEqual(stored.evidence["provider_total_amount"], "122.40")
        self.assertEqual(stored.evidence["provider_total_paid_amount"], "119.00")
        self.assertEqual(stored.evidence["payment_paid_amount"], "119.00")
        self.assertEqual(stored.evidence["attempt_total_amount"], "122.40")
        self.assertEqual(stored.evidence["payment_amount"], "122.40")
        self.assertEqual(stored.evidence["installments"], 1)
        self.assertEqual(stored.evidence["installments_cost"], "seller")
        self.assertEqual(stored.evidence["provider_status"], "processed")
        self.assertEqual(stored.evidence["provider_status_detail"], "accredited")
        incidents = {
            incident.detail_code: incident
            for incident in PaymentIncident.objects.filter(
                order=order, kind="amount_mismatch"
            )
        }
        self.assertEqual(
            set(incidents),
            {
                "total_paid_amount_mismatch",
                "payment_paid_amount_mismatch",
            },
        )
        for incident in incidents.values():
            self.assertEqual(
                incident.evidence.get("provider_order_id"),
                "ORD01PAIDDIFF01",
            )
            self.assertEqual(incident.evidence.get("attempt_total_amount"), "122.40")
            self.assertEqual(incident.evidence.get("provider_total_amount"), "122.40")
            self.assertEqual(incident.evidence.get("provider_total_paid_amount"), "119.00")
            self.assertEqual(incident.evidence.get("payment_amount"), "122.40")
            self.assertEqual(incident.evidence.get("payment_paid_amount"), "119.00")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "")
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).count(),
            1,
        )

        self.gateway.get_handler = lambda order_id: remote_holder["data"]
        reconciled = reconcile_attempt(
            stored.pk,
            now=timezone.now() + timedelta(seconds=1),
            include_terminal=True,
        )
        self.assertEqual(reconciled.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(reconciled.failure_code, "")
        self.assertEqual(PaymentIncident.objects.filter(order=order).count(), 2)
        blocked = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=1)
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["code"], "order_already_paid")
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(PaymentAttempt.objects.filter(order=order).count(), 1)
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 1
        )

    def test_sandbox_three_x_paid_mismatch_with_seller_cost_confirms_order(self):
        order, _listing, variant, _quote = self.make_payment_order()
        remote_holder = {}

        def create(payload, key):
            remote = provider_order(
                payload,
                order_id="ORD01SANDBOXDIFF1",
                extra={"total_paid_amount": "140.00"},
                config={"payment_method": {"installments_cost": "seller"}},
            )
            remote["transactions"]["payments"][0]["paid_amount"] = "139.99"
            remote_holder["data"] = remote
            return remote

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["failure_code"], "")
        self.assertEqual(attempt["provider_order_id"], "ORD01SANDBOXDIFF1")
        stored = PaymentAttempt.objects.get(pk=attempt["attempt_id"])
        self.assertEqual(stored.installments, 3)
        self.assertEqual(str(stored.total_amount), "132.00")
        self.assertEqual(stored.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(stored.evidence["attempt_total_amount"], "132.00")
        self.assertEqual(stored.evidence["provider_total_amount"], "132.00")
        self.assertEqual(stored.evidence["payment_amount"], "132.00")
        self.assertEqual(stored.evidence["provider_total_paid_amount"], "140.00")
        self.assertEqual(stored.evidence["payment_paid_amount"], "139.99")
        self.assertEqual(stored.evidence["installments"], 3)
        self.assertEqual(stored.evidence["installments_cost"], "seller")
        incidents = {
            incident.detail_code: incident
            for incident in PaymentIncident.objects.filter(
                order=order, kind="amount_mismatch"
            )
        }
        self.assertEqual(
            set(incidents),
            {
                "total_paid_amount_mismatch",
                "payment_paid_amount_mismatch",
            },
        )
        for incident in incidents.values():
            self.assertEqual(
                incident.evidence.get("provider_order_id"),
                "ORD01SANDBOXDIFF1",
            )
            self.assertEqual(
                incident.evidence.get("attempt_total_amount"), "132.00"
            )
            self.assertEqual(
                incident.evidence.get("provider_total_amount"), "132.00"
            )
            self.assertEqual(
                incident.evidence.get("provider_total_paid_amount"), "140.00"
            )
            self.assertEqual(
                incident.evidence.get("payment_amount"), "132.00"
            )
            self.assertEqual(
                incident.evidence.get("payment_paid_amount"), "139.99"
            )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "")
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 1
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).count(),
            1,
        )

        self.gateway.get_handler = lambda order_id: remote_holder["data"]
        reconciled = reconcile_attempt(
            stored.pk,
            now=timezone.now() + timedelta(seconds=1),
            include_terminal=True,
        )
        self.assertEqual(reconciled.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(reconciled.failure_code, "")
        self.assertEqual(PaymentIncident.objects.filter(order=order).count(), 2)
        blocked = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["code"], "order_already_paid")
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(PaymentAttempt.objects.filter(order=order).count(), 1)
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 1
        )

    def test_three_x_buyer_interest_from_provider_never_approves_in_sandbox(self):
        order, _listing, variant, _quote = self.make_payment_order()
        self.gateway.create_handler = lambda payload, key: provider_order(
            payload,
            order_id="ORD01BUYERCOST3X",
            config={"payment_method": {"installments_cost": "buyer"}},
        )
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "uncertain")
        self.assertEqual(
            attempt["failure_code"], "provider_would_charge_buyer_interest"
        )
        self.assertEqual(attempt["installments"], 3)
        self.assertEqual(attempt["provider_order_id"], "ORD01BUYERCOST3X")
        incident = PaymentIncident.objects.get(
            order=order,
            kind="installment_policy_mismatch",
            detail_code="provider_would_charge_buyer_interest",
        )
        self.assertEqual(incident.evidence.get("installments_cost"), "buyer")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertEqual(self.gateway.create_count, 1)

    def test_processed_card_without_policy_proof_stays_uncertain(self):
        order, _listing, variant, _quote = self.make_payment_order()
        legacy = self.historical_card_attempt(order)
        remote = self.historical_card_provider_order(legacy, order_id="ORD01POLICYUNK1")
        remote.pop("total_paid_amount", None)
        remote["config"] = {"payment_method": {}}
        attempt, _ = _apply_remote_snapshot(legacy.pk, remote, source="create")
        self.assertEqual(attempt.status, PaymentAttempt.Status.UNCERTAIN)
        self.assertEqual(attempt.failure_code, "installments_cost_unverified")
        self.assertEqual(attempt.provider_order_id, "ORD01POLICYUNK1")
        incident = PaymentIncident.objects.get(
            order=order,
            kind="installment_policy_mismatch",
            detail_code="installments_cost_unverified",
        )
        self.assertEqual(
            incident.evidence.get("provider_order_id"), "ORD01POLICYUNK1"
        )
        self.assertNotIn(
            "provider_total_paid_amount", incident.evidence
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "installment_policy_mismatch")
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertEqual(self.gateway.create_count, 0)

    def test_historical_three_x_with_seller_cost_and_matching_paid_total_can_approve(self):
        order, _listing, variant, _quote = self.make_payment_order()
        legacy = self.historical_card_attempt(order)
        remote = self.historical_card_provider_order(
            legacy,
            config={"payment_method": {"installments_cost": "seller"}},
        )
        attempt, _ = _apply_remote_snapshot(legacy.pk, remote, source="reconcile")
        self.assertEqual(attempt.status, PaymentAttempt.Status.APPROVED)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

    def test_historical_three_x_with_buyer_cost_stays_in_review(self):
        order, _listing, variant, _quote = self.make_payment_order()
        legacy = self.historical_card_attempt(order)
        remote = self.historical_card_provider_order(
            legacy,
            config={"payment_method": {"installments_cost": "buyer"}},
        )
        attempt, _ = _apply_remote_snapshot(legacy.pk, remote, source="reconcile")
        self.assertEqual(attempt.status, PaymentAttempt.Status.UNCERTAIN)
        self.assertEqual(attempt.failure_code, "provider_would_charge_buyer_interest")
        self.assertEqual(PaymentIncident.objects.get(order=order).kind, "installment_policy_mismatch")
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)

    def test_one_cent_between_order_paid_and_transaction_paid_is_confirmed_and_audited(self):
        order, _listing, variant, _quote = self.make_payment_order()
        legacy = self.historical_card_attempt(order)
        remote = self.historical_card_provider_order(legacy)
        remote["transactions"]["payments"][0]["paid_amount"] = "129.59"
        attempt, _ = _apply_remote_snapshot(legacy.pk, remote, source="reconcile")
        self.assertEqual(attempt.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(attempt.failure_code, "")
        self.assertEqual(attempt.evidence["attempt_total_amount"], "129.60")
        self.assertEqual(attempt.evidence["provider_total_amount"], "129.60")
        self.assertEqual(attempt.evidence["provider_total_paid_amount"], "129.60")
        self.assertEqual(attempt.evidence["payment_amount"], "129.60")
        self.assertEqual(attempt.evidence["payment_paid_amount"], "129.59")
        incident = PaymentIncident.objects.get(order=order, kind="amount_mismatch")
        self.assertEqual(incident.detail_code, "payment_paid_amount_mismatch")
        self.assertEqual(incident.evidence["attempt_total_amount"], "129.60")
        self.assertEqual(incident.evidence["provider_total_amount"], "129.60")
        self.assertEqual(incident.evidence["provider_total_paid_amount"], "129.60")
        self.assertEqual(incident.evidence["payment_amount"], "129.60")
        self.assertEqual(incident.evidence["payment_paid_amount"], "129.59")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 1)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).count(),
            1,
        )

    def test_regression_three_x_536_68_one_cent_paid_mismatch_confirms_and_audits(self):
        order, _listing, variant, _quote = self.make_payment_order(
            price="516.68", shipping="20.00"
        )
        PaymentInstallmentRate.objects.filter(
            settings=self.payment_settings, installments=3
        ).update(rate_percent="0.0000")

        def create(payload, key):
            self.assertEqual(payload["total_amount"], "536.68")
            self.assertEqual(
                payload["transactions"]["payments"][0]["payment_method"][
                    "installments"
                ],
                3,
            )
            remote = provider_order(
                payload,
                order_id="ORD01SYNTH3X001",
                config={"payment_method": {"installments_cost": "seller"}},
            )
            self.assertEqual(remote["total_amount"], "536.68")
            self.assertEqual(remote["total_paid_amount"], "536.68")
            self.assertEqual(
                remote["transactions"]["payments"][0]["amount"], "536.68"
            )
            remote["transactions"]["payments"][0]["paid_amount"] = "536.67"
            return remote

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["failure_code"], "")
        self.assertEqual(attempt["provider_order_id"], "ORD01SYNTH3X001")
        stored = PaymentAttempt.objects.get(pk=attempt["attempt_id"])
        self.assertEqual(stored.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(str(stored.total_amount), "536.68")
        self.assertEqual(str(stored.installment_amount), "178.89")
        self.assertEqual(stored.installments, 3)
        self.assertEqual(stored.provider_order_id, "ORD01SYNTH3X001")
        self.assertEqual(
            stored.provider_transaction_id, "PAY01TESTTRANSACTION01"
        )
        expected_evidence = {
            "attempt_total_amount": "536.68",
            "provider_total_amount": "536.68",
            "provider_total_paid_amount": "536.68",
            "payment_amount": "536.68",
            "payment_paid_amount": "536.67",
        }
        for key, value in expected_evidence.items():
            self.assertEqual(stored.evidence[key], value)
        incident = PaymentIncident.objects.get(order=order, kind="amount_mismatch")
        self.assertEqual(incident.detail_code, "payment_paid_amount_mismatch")
        self.assertEqual(
            incident.evidence["provider_order_id"], "ORD01SYNTH3X001"
        )
        self.assertEqual(
            incident.evidence["provider_transaction_id"],
            "PAY01TESTTRANSACTION01",
        )
        for key, value in expected_evidence.items():
            self.assertEqual(incident.evidence[key], value)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "consumed"
        )
        self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).count(),
            1,
        )

    def test_material_money_mismatches_less_and_more_in_each_field_still_confirm(self):
        expected = Decimal("122.40")
        delta = Decimal("25.00")
        fields = {
            "total_amount_mismatch": (
                "provider_total_amount",
                lambda remote, value: remote.__setitem__(
                    "total_amount", value
                ),
            ),
            "total_paid_amount_mismatch": (
                "provider_total_paid_amount",
                lambda remote, value: remote.__setitem__(
                    "total_paid_amount", value
                ),
            ),
            "payment_amount_mismatch": (
                "payment_amount",
                lambda remote, value: remote["transactions"]["payments"][0].__setitem__(
                    "amount", value
                ),
            ),
            "payment_paid_amount_mismatch": (
                "payment_paid_amount",
                lambda remote, value: remote["transactions"]["payments"][0].__setitem__(
                    "paid_amount", value
                ),
            ),
        }
        for detail, (evidence_key, mutate) in fields.items():
            for direction, amount in (
                ("less", expected - delta),
                ("more", expected + delta),
            ):
                value = format(amount, ".2f")
                with self.subTest(detail=detail, direction=direction):
                    order, _listing, variant, _quote = self.make_payment_order()
                    holder = {}

                    def create(
                        payload,
                        key,
                        mutate=mutate,
                        value=value,
                        holder=holder,
                    ):
                        remote = provider_order(
                            payload,
                            order_id="ORD01MATFIELDS01",
                            config={
                                "payment_method": {
                                    "installments_cost": "seller"
                                }
                            },
                        )
                        self.assertEqual(remote["total_amount"], "122.40")
                        mutate(remote, value)
                        holder["remote"] = remote
                        return remote

                    self.gateway.create_handler = create
                    response = self.post_attempt(
                        order.pk,
                        self.attempt_payload("card", installments=1),
                    )
                    self.assertEqual(
                        response.status_code, 201, response.content.decode()
                    )
                    attempt = response.json()["attempt"]
                    self.assertEqual(attempt["status"], "approved")
                    self.assertEqual(attempt["failure_code"], "")
                    stored = PaymentAttempt.objects.get(
                        pk=attempt["attempt_id"]
                    )
                    expected_evidence = {
                        "attempt_total_amount": "122.40",
                        "provider_total_amount": "122.40",
                        "provider_total_paid_amount": "122.40",
                        "payment_amount": "122.40",
                        "payment_paid_amount": "122.40",
                    }
                    expected_evidence[evidence_key] = value
                    for field, expected_value in expected_evidence.items():
                        self.assertEqual(
                            stored.evidence[field], expected_value
                        )
                    incident = PaymentIncident.objects.get(
                        order=order, kind="amount_mismatch"
                    )
                    self.assertEqual(incident.detail_code, detail)
                    for field, expected_value in expected_evidence.items():
                        self.assertEqual(
                            incident.evidence[field], expected_value
                        )
                    order.refresh_from_db()
                    self.assertEqual(order.status, Order.Status.PAID)
                    self.assertFalse(order.payment_review_required)
                    self.assertEqual(
                        StockMovement.objects.filter(variant=variant).count(),
                        1,
                    )
                    self.assertEqual(
                        Variant.objects.get(pk=variant.pk).stock_quantity, 2
                    )
                    attempt_again, classification = _apply_remote_snapshot(
                        stored.pk, holder["remote"], source="reconcile"
                    )
                    self.assertEqual(
                        attempt_again.status, PaymentAttempt.Status.APPROVED
                    )
                    self.assertEqual(classification.incident_kind, "")
                    self.assertEqual(
                        PaymentIncident.objects.filter(order=order).count(), 1
                    )
                    self.assertEqual(
                        StockMovement.objects.filter(variant=variant).count(),
                        1,
                    )

    def test_late_approval_with_money_mismatch_stays_late_without_fulfillment(self):
        order, _listing, variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(
                payload, order_id="ORD01LATEMISMAT1"
            )

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        order.refresh_from_db()
        hold = order.payment_hold_until
        self.assertIsNotNone(hold)
        remote = provider_order(
            captured["payload"], order_id="ORD01LATEMISMAT1"
        )
        remote["transactions"]["payments"][0]["paid_amount"] = "119.99"
        self.gateway.get_handler = lambda order_id: remote
        reconcile_attempt(
            attempt["attempt_id"], now=hold + timedelta(seconds=1)
        )
        stored = PaymentAttempt.objects.get(pk=attempt["attempt_id"])
        self.assertEqual(stored.status, PaymentAttempt.Status.APPROVED)
        self.assertEqual(stored.failure_code, "approved_after_expiry")
        self.assertEqual(stored.evidence["payment_paid_amount"], "119.99")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "late_approval")
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order,
                kind="late_approval",
                detail_code="order_expired",
            ).exists()
        )
        incident = PaymentIncident.objects.get(
            order=order,
            kind="amount_mismatch",
            detail_code="payment_paid_amount_mismatch",
        )
        self.assertEqual(
            incident.evidence["attempt_total_amount"], "120.00"
        )
        self.assertEqual(incident.evidence["provider_total_amount"], "120.00")
        self.assertEqual(
            incident.evidence["provider_total_paid_amount"], "120.00"
        )
        self.assertEqual(incident.evidence["payment_amount"], "120.00")
        self.assertEqual(incident.evidence["payment_paid_amount"], "119.99")
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 0
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).exists()
        )

    def test_money_mismatch_with_compromised_stock_stays_in_review_without_stock(self):
        order, _listing, variant, _quote = self.make_payment_order(stock=1)
        Variant.objects.filter(pk=variant.pk).update(stock_quantity=0)

        def create(payload, key):
            remote = provider_order(
                payload, order_id="ORD01NOSTOCKMIS1"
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
        self.assertEqual(attempt["failure_code"], "paid_stock_unavailable")
        stored = PaymentAttempt.objects.get(pk=attempt["attempt_id"])
        self.assertEqual(stored.evidence["payment_paid_amount"], "119.99")
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order, kind="stock_unavailable"
            ).exists()
        )
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order,
                kind="amount_mismatch",
                detail_code="payment_paid_amount_mismatch",
            ).exists()
        )
        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.PAID)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "paid_stock_unavailable")
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 0
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 0)
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=order, kind=OrderEmailNotification.Kind.PAID
            ).exists()
        )

    def test_search_http_malformed_and_transport_failures_keep_charge_blocked(self):
        order, _listing, variant, _quote = self.make_payment_order()
        self.gateway.create_handler = lambda payload, key: (
            (_ for _ in ()).throw(
                PaymentProviderError("payment_provider_timeout", retryable=True)
            )
        )
        created = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(created.status_code, 201, created.content.decode())
        attempt_id = created.json()["attempt"]["attempt_id"]
        self.assertEqual(created.json()["attempt"]["status"], "uncertain")

        cases = [
            (
                "http429",
                ProviderResponse(429, {"message": "do-not-leak-secret"}),
                "search_http_429",
            ),
            (
                "http500",
                ProviderResponse(500, {"message": "do-not-leak-secret"}),
                "search_http_500",
            ),
            (
                "malformed",
                ProviderResponse(200, {"data": "not-a-list"}),
                "search_invalid_response",
            ),
            (
                "malformed-item",
                ProviderResponse(200, {"data": ["not-a-dict"]}),
                "search_invalid_response",
            ),
            (
                "transport",
                PaymentProviderError("payment_provider_timeout", retryable=True),
                "payment_provider_timeout",
            ),
        ]
        for name, response, expected_code in cases:
            with self.subTest(name=name):
                self.gateway.search_handler = response
                second = self.post_attempt(
                    order.pk, self.attempt_payload("card", installments=1)
                )
                self.assertEqual(second.status_code, 409, second.content.decode())
                self.assertEqual(second.json()["code"], "payment_review_required")
                stored = PaymentAttempt.objects.get(pk=attempt_id)
                self.assertEqual(stored.status, "uncertain")
                self.assertEqual(stored.failure_code, expected_code)
                order.refresh_from_db()
                self.assertTrue(order.payment_review_required)
                self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
                self.assertEqual(self.gateway.create_count, 1)
                self.assertEqual(
                    StockReservation.objects.get(order=order).status, "active"
                )
                self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
                incident = PaymentIncident.objects.get(
                    order=order,
                    kind="provider_uncertain",
                    detail_code=expected_code,
                )
                self.assertNotIn(
                    "do-not-leak-secret", json.dumps(incident.evidence)
                )

    def test_empty_search_exhaustion_keeps_stock_held_for_review(self):
        order, _listing, variant, _quote = self.make_payment_order()
        now = timezone.now()
        self.gateway.create_handler = lambda payload, key: (
            (_ for _ in ()).throw(
                PaymentProviderError("payment_provider_timeout", retryable=True)
            )
        )
        created = self.post_attempt(order.pk, self.attempt_payload("pix"))
        attempt_id = created.json()["attempt"]["attempt_id"]
        self.gateway.search_handler = lambda ref, begin, end: ProviderResponse(
            200, {"data": [], "paging": {"total": "0", "total_pages": "0"}}
        )
        with self.settings(
            PAYMENTS_RECONCILE_MAX_ATTEMPTS=2,
            PAYMENTS_RECONCILE_INTERVAL_SECONDS=0,
        ):
            first = reconcile_attempt(attempt_id, now=now + timedelta(seconds=1))
            self.assertEqual(first.status, "uncertain")
            self.assertEqual(first.failure_code, "remote_order_absence_unproven")
            second = reconcile_attempt(attempt_id, now=now + timedelta(seconds=2))
            self.assertEqual(second.status, "uncertain")
            self.assertEqual(second.failure_code, "reconciliation_exhausted")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "reconciliation_exhausted")
        self.assertTrue(
            PaymentIncident.objects.filter(
                order=order,
                kind="reconciliation_exhausted",
                detail_code="remote_order_absence_unproven",
            ).exists()
        )
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "active"
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        blocked = self.post_attempt(order.pk, self.attempt_payload("card"))
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(self.gateway.create_count, 1)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_search_pagination_fetches_all_pages_and_partial_page_fails_closed(self):
        order, _listing, variant, _quote = self.make_payment_order()
        now = timezone.now()
        captured = {}

        def timeout(payload, key):
            captured["payload"] = payload
            raise PaymentProviderError("payment_provider_timeout", retryable=True)

        self.gateway.create_handler = timeout
        created = self.post_attempt(order.pk, self.attempt_payload("pix"))
        attempt_id = created.json()["attempt"]["attempt_id"]
        search_pages = []

        def paged_search(ref, begin, end, *rest):
            page = rest[0] if rest else 1
            search_pages.append(page)
            if page == 1:
                return ProviderResponse(
                    200,
                    {
                        "data": [
                            {
                                "id": "ORD01OTHERPAGE1",
                                "external_reference": "OTHER",
                            }
                        ],
                        "paging": {
                            "total": "2",
                            "total_pages": "2",
                            "limit": "1",
                            "offset": "0",
                        },
                    },
                )
            return ProviderResponse(
                200,
                {
                    "data": [
                        provider_order(
                            captured["payload"], order_id="ORD01PAGED02"
                        )
                    ],
                    "paging": {
                        "total": "2",
                        "total_pages": "2",
                        "limit": "1",
                        "offset": "1",
                    },
                },
            )

        self.gateway.search_handler = paged_search
        paid = reconcile_attempt(attempt_id, now=now + timedelta(seconds=1))
        self.assertEqual(paid.status, "approved")
        self.assertEqual(search_pages, [1, 2])
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(StockMovement.objects.count(), 1)
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 2)

        order2, _l2, variant2, _q2 = self.make_payment_order()
        self.gateway.create_handler = timeout
        created2 = self.post_attempt(order2.pk, self.attempt_payload("pix"))
        attempt2_id = created2.json()["attempt"]["attempt_id"]

        def partial_search(ref, begin, end, *rest):
            page = rest[0] if rest else 1
            if page == 1:
                return ProviderResponse(
                    200,
                    {
                        "data": [
                            {"id": "ORD01OTHER", "external_reference": "OTHER"}
                        ],
                        "paging": {
                            "total": "2",
                            "total_pages": "2",
                            "limit": "1",
                            "offset": "0",
                        },
                    },
                )
            return ProviderResponse(500, {"message": "partial failure"})

        self.gateway.search_handler = partial_search
        partial = reconcile_attempt(
            attempt2_id, now=now + timedelta(seconds=2)
        )
        self.assertEqual(partial.status, "uncertain")
        self.assertEqual(partial.failure_code, "search_http_500")
        order2.refresh_from_db()
        self.assertEqual(order2.status, Order.Status.AWAITING_PAYMENT)
        self.assertTrue(order2.payment_review_required)
        self.assertEqual(Variant.objects.get(pk=variant2.pk).stock_quantity, 3)
        self.assertEqual(StockMovement.objects.count(), 1)
        # create count: one timed-out attempt per order, no duplicate card POST.
        self.assertEqual(self.gateway.create_count, 2)

    def test_terminal_reconcile_clears_transient_review_hold_and_expires(self):
        order, _listing, variant, _quote = self.make_payment_order()
        now = timezone.now()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01REVIEWCLR")

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        Order.objects.filter(pk=order.pk).update(
            reservation_expires_at=now - timedelta(minutes=1),
            payment_review_required=True,
            payment_review_reason="payment_uncertain",
        )
        self.gateway.get_handler = lambda order_id: provider_order(
            captured["payload"],
            order_id=order_id,
            status="failed",
            status_detail="cc_rejected_other_reason",
            payment_status="failed",
            payment_status_detail="cc_rejected_other_reason",
        )
        result = reconcile_attempt(
            attempt["attempt_id"], now=now + timedelta(seconds=1)
        )
        self.assertEqual(result.status, "declined")
        order.refresh_from_db()
        self.assertFalse(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "")
        self.assertIsNone(order.payment_hold_until)
        expired = expire_overdue_orders(limit=10, now=now + timedelta(seconds=2))
        self.assertEqual(expired["expired"], 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.EXPIRED)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "released"
        )
        self.assertEqual(
            CommercialLimitReservation.objects.get(order=order).status,
            "released",
        )
        self.assertEqual(Variant.objects.get(pk=variant.pk).stock_quantity, 3)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_permanent_review_reason_is_not_cleared_by_terminal_result(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        now = timezone.now()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(payload, order_id="ORD01PERMREVIEW")

        self.gateway.create_handler = create
        attempt, _payload = self.create_pix_attempt(order)
        Order.objects.filter(pk=order.pk).update(
            payment_review_required=True,
            payment_review_reason="reference_mismatch",
        )
        self.gateway.get_handler = lambda order_id: provider_order(
            captured["payload"],
            order_id=order_id,
            status="failed",
            status_detail="cc_rejected_other_reason",
            payment_status="failed",
            payment_status_detail="cc_rejected_other_reason",
        )
        result = reconcile_attempt(
            attempt["attempt_id"], now=now + timedelta(seconds=1)
        )
        self.assertEqual(result.status, "declined")
        order.refresh_from_db()
        self.assertTrue(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "reference_mismatch")
        self.assertIsNotNone(order.payment_hold_until)
        self.assertEqual(
            StockReservation.objects.get(order=order).status, "active"
        )

    def test_reconciliation_required_clears_only_without_blocking_attempts(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        now = timezone.now()
        Order.objects.filter(pk=order.pk).update(
            payment_review_required=True,
            payment_review_reason="reconciliation_required",
            payment_hold_until=now + timedelta(minutes=5),
        )
        outcome = reconcile_and_cancel_order(
            order.pk, reason="expiry_reconcile", now=now
        )
        self.assertEqual(outcome.status, "clear")
        order.refresh_from_db()
        self.assertFalse(order.payment_review_required)
        self.assertEqual(order.payment_review_reason, "")
        self.assertIsNone(order.payment_hold_until)

    def test_empty_search_does_not_close_an_in_flight_preparing_post(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        now = timezone.now()
        attempt_id = uuid.uuid4()
        PaymentAttempt.objects.create(
            id=attempt_id,
            order=order,
            user=self.user,
            method="pix",
            operation_id=uuid.uuid4(),
            intent_signature="c" * 64,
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
            credential_fingerprint=hashlib.sha256(
                b"TEST-access-secret"
            ).hexdigest(),
            preparing_until=now + timedelta(minutes=2),
        )
        self.gateway.search_handler = lambda ref, begin, end: ProviderResponse(
            200, {"data": [], "paging": {"total": "0", "total_pages": "0"}}
        )
        result = reconcile_attempt(attempt_id, now=now + timedelta(seconds=1))
        self.assertEqual(result.status, "preparing")
        self.assertEqual(result.reconcile_attempts, 0)
        self.assertIsNone(result.failure_code or None)
        self.assertEqual(self.gateway.create_count, 0)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertFalse(order.payment_review_required)
        self.assertEqual(StockMovement.objects.count(), 0)

    def _recovery_url(self, order_id, operation_id):
        return (
            f"/api/orders/{order_id}/payments/operations/"
            f"{operation_id}/"
        )

    def test_operation_recovery_requires_auth_verified_email_owner_and_rate_limit(self):
        cache.clear()
        order, _listing, _variant, _quote = self.make_payment_order()
        operation_id = uuid.uuid4()
        url = self._recovery_url(order.pk, operation_id)

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)

        unverified = self.create_user(
            "unverified-recovery@example.com", verified=False
        )
        self.client.force_login(unverified)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )

        other = self.create_user(
            "other-recovery@example.com", verified=True
        )
        self.client.force_login(other)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "payment_not_found")

        self.client.force_login(self.user)
        self.assertEqual(
            self.client.get(
                self._recovery_url(order.pk, "not-a-uuid")
            ).status_code,
            404,
        )
        cache.clear()
        with self.settings(
            PAYMENTS_OPERATION_RECOVERY_RATE_LIMIT_USER=1,
            PAYMENTS_OPERATION_RECOVERY_RATE_WINDOW_SECONDS=60,
        ):
            first = self.client.get(url)
            self.assertEqual(first.status_code, 200, first.content.decode())
            second = self.client.get(url)
            self.assertEqual(second.status_code, 429)
            self.assertEqual(second.json()["code"], "payment_rate_limited")
            self.assertEqual(second["Retry-After"], "60")
        self.assertEqual(PaymentAttempt.objects.count(), 0)
        self.assertEqual(self.gateway.create_count, 0)

    def test_operation_recovery_waits_safe_window_and_closes_late_operation(self):
        cache.clear()
        order, _listing, _variant, _quote = self.make_payment_order()
        operation_id = str(uuid.uuid4())
        url = self._recovery_url(order.pk, operation_id)

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content.decode())
        recovery = response.json()["recovery"]
        self.assertEqual(
            set(recovery),
            {
                "order_id",
                "operation_id",
                "state",
                "attempt",
                "retry_after_seconds",
            },
        )
        self.assertEqual(recovery["order_id"], str(order.pk))
        self.assertEqual(recovery["operation_id"], operation_id)
        self.assertEqual(recovery["state"], "pending_observation")
        self.assertIsNone(recovery["attempt"])
        self.assertGreater(recovery["retry_after_seconds"], 0)
        self.assertLessEqual(recovery["retry_after_seconds"], 120)
        guard = PaymentOperationRecovery.objects.get(
            order=order, operation_id=operation_id
        )
        self.assertEqual(
            guard.state, PaymentOperationRecovery.State.OBSERVING
        )
        self.assertEqual(
            self.client.get(url).json()["recovery"]["state"],
            "pending_observation",
        )
        self.assertEqual(self.gateway.create_count, 0)

        PaymentOperationRecovery.objects.filter(pk=guard.pk).update(
            first_observed_at=timezone.now() - timedelta(seconds=121)
        )
        response = self.client.get(url)
        recovery = response.json()["recovery"]
        self.assertEqual(recovery["state"], "absence_confirmed")
        self.assertIsNone(recovery["attempt"])
        self.assertEqual(recovery["retry_after_seconds"], 0)
        guard.refresh_from_db()
        self.assertEqual(
            guard.state, PaymentOperationRecovery.State.CLOSED
        )
        self.assertIsNotNone(guard.closed_at)

        late = self.post_attempt(
            order.pk,
            self.attempt_payload("pix", operation_id=operation_id),
        )
        self.assertEqual(late.status_code, 409, late.content.decode())
        self.assertEqual(late.json()["code"], "payment_operation_closed")
        self.assertEqual(self.gateway.create_count, 0)
        self.assertEqual(PaymentAttempt.objects.count(), 0)
        self.assertEqual(
            self.client.get(url).json()["recovery"]["state"],
            "absence_confirmed",
        )

        self.gateway.create_handler = lambda payload, key: pix_pending_order(
            payload, order_id="ORD01NEWOPRECOV1"
        )
        created = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(created.status_code, 201, created.content.decode())
        self.assertEqual(self.gateway.create_count, 1)

    def test_operation_recovery_reports_in_flight_inconclusive_and_existing_attempt_safely(self):
        cache.clear()
        order, _listing, _variant, _quote = self.make_payment_order()
        captured = {}

        def timeout_create(payload, key):
            captured["payload"] = payload
            raise PaymentProviderError("payment_provider_timeout", retryable=True)

        self.gateway.create_handler = timeout_create
        timeout_op = uuid.uuid4()
        response = self.post_attempt(
            order.pk,
            self.attempt_payload("pix", operation_id=str(timeout_op)),
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        uncertain_id = response.json()["attempt"]["attempt_id"]
        recovery = self.client.get(
            self._recovery_url(order.pk, timeout_op)
        ).json()["recovery"]
        self.assertEqual(recovery["state"], "inconclusive")
        self.assertEqual(recovery["attempt"]["attempt_id"], uncertain_id)
        self.assertEqual(recovery["attempt"]["status"], "uncertain")
        serialized = json.dumps(recovery)
        self.assertNotIn("qr_code", serialized)
        self.assertNotIn("TEST-access-secret", serialized)
        self.assertNotIn("card_token", serialized)
        self.assertEqual(self.gateway.create_count, 1)

        order2, _l2, _v2, _q2 = self.make_payment_order()
        now = timezone.now()
        inflight_id = uuid.uuid4()
        inflight_op = uuid.uuid4()
        PaymentAttempt.objects.create(
            id=inflight_id,
            order=order2,
            user=self.user,
            method="pix",
            operation_id=inflight_op,
            intent_signature="d" * 64,
            reference=f"AP{inflight_id.hex}",
            provider_idempotency_key=str(inflight_id),
            status="preparing",
            base_amount=order2.total,
            rate_percent="0.0000",
            surcharge_amount="0.00",
            total_amount=order2.total,
            installment_amount=order2.total,
            installments=1,
            settings_version=0,
            environment="sandbox",
            credential_fingerprint=hashlib.sha256(
                b"TEST-access-secret"
            ).hexdigest(),
            preparing_until=now + timedelta(minutes=2),
        )
        recovery = self.client.get(
            self._recovery_url(order2.pk, inflight_op)
        ).json()["recovery"]
        self.assertEqual(recovery["state"], "in_flight")
        self.assertEqual(recovery["attempt"]["attempt_id"], str(inflight_id))
        self.assertEqual(recovery["attempt"]["status"], "preparing")
        self.assertGreater(recovery["retry_after_seconds"], 0)
        self.assertEqual(self.gateway.create_count, 1)

        order3, _l3, _v3, _q3 = self.make_payment_order()
        self.gateway.create_handler = lambda payload, key: pix_pending_order(
            payload, order_id="ORD01RECOVPEND01"
        )
        pending_op = uuid.uuid4()
        created = self.post_attempt(
            order3.pk,
            self.attempt_payload("pix", operation_id=str(pending_op)),
        )
        self.assertEqual(created.status_code, 201, created.content.decode())
        pending_id = created.json()["attempt"]["attempt_id"]
        recovery = self.client.get(
            self._recovery_url(order3.pk, pending_op)
        ).json()["recovery"]
        self.assertEqual(recovery["state"], "attempt_found")
        self.assertEqual(recovery["attempt"]["attempt_id"], pending_id)
        self.assertEqual(recovery["attempt"]["status"], "pending")
        self.assertNotIn("qr_code", json.dumps(recovery))

    def test_card_attempt_recovery_does_not_expose_or_persist_sensitive_payment_data(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        token = "s" * 32
        self.gateway.create_handler = lambda payload, key: challenge_order(
            payload, order_id="ORD01RECOVERYSAFE1"
        )
        payload = self.attempt_payload(
            "card",
            installments=1,
            token=token,
            operation_id=str(uuid.uuid4()),
        )
        created = self.post_attempt(order.pk, payload)
        self.assertEqual(created.status_code, 201, created.content.decode())
        created_text = created.content.decode()
        for secret in (token, "card_token", "device_id", "cvv", "pan"):
            self.assertNotIn(secret, created_text)
        attempt_rows = json.dumps(
            list(PaymentAttempt.objects.values()), default=str
        )
        for secret in (token, "device_id", "cvv", "pan"):
            self.assertNotIn(secret, attempt_rows)
        recovery_response = self.client.get(
            self._recovery_url(order.pk, payload["operation_id"])
        )
        self.assertEqual(
            recovery_response.status_code, 200,
            recovery_response.content.decode(),
        )
        recovery = recovery_response.json()["recovery"]
        self.assertEqual(
            set(recovery),
            {
                "order_id",
                "operation_id",
                "state",
                "attempt",
                "retry_after_seconds",
            },
        )
        serialized = json.dumps(recovery)
        for forbidden in (
            token,
            "card_token",
            "device_id",
            "cvv",
            "pan",
            "qr_code",
            "challenge_url",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual(self.gateway.create_count, 1)
