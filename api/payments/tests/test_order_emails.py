from datetime import timedelta
from decimal import Decimal
from unittest.mock import call, patch

from django.core import mail
from django.test import override_settings

from orders.models import Order, OrderEmailNotification
from orders.notifications import deliver_order_email
from orders.services import expire_overdue_orders
from payments.tests.utils import (
    PaymentAPITestBase,
    pix_pending_order,
    provider_order,
)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ACCOUNTS_FRONTEND_BASE_URL="https://app.example.test",
)
class PaymentOrderEmailTests(PaymentAPITestBase):
    def setUp(self):
        super().setUp()
        mail.outbox.clear()

    def test_paid_transition_sends_one_paid_email(self):
        self.payment_settings.pix_discount_percent = Decimal("10.0000")
        self.payment_settings.save(update_fields=["pix_discount_percent"])
        order, _listing, _variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload, order_id="ORD01MAILPAID")

        self.gateway.create_handler = create
        with patch(
            "orders.tasks.send_order_email.delay",
            side_effect=deliver_order_email,
        ) as delay:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post_attempt(
                    order.pk, self.attempt_payload("pix")
                )

            self.assertEqual(
                response.status_code, 201, response.content.decode()
            )
            attempt_id = response.json()["attempt"]["attempt_id"]
            order.refresh_from_db()
            self.assertEqual(order.status, Order.Status.PAID)
            paid = OrderEmailNotification.objects.get(
                order=order,
                kind=OrderEmailNotification.Kind.PAID,
            )
            self.assertEqual(
                paid.status, OrderEmailNotification.Status.SENT
            )
            self.assertEqual(len(mail.outbox), 1)
            message = mail.outbox[0]
            order_url = (
                f"https://app.example.test/account/orders/{order.pk}"
            )
            self.assertIn("Pagamento confirmado", message.subject)
            self.assertIn(order_url, message.body)
            self.assertIn("Subtotal: R$ 100,00", message.body)
            self.assertIn("Desconto Pix: R$ 12,00", message.body)
            self.assertIn("Total: R$ 108,00", message.body)
            self.assertEqual(
                [
                    item
                    for item in delay.call_args_list
                    if item == call(paid.pk)
                ],
                [call(paid.pk)],
            )

            self.gateway.get_handler = lambda order_id: provider_order(
                captured["payload"], order_id="ORD01MAILPAID"
            )
            with self.captureOnCommitCallbacks(execute=True):
                repeated = self.get_attempt(order.pk, attempt_id)
            self.assertEqual(
                repeated.status_code, 200, repeated.content.decode()
            )
            self.assertEqual(
                OrderEmailNotification.objects.filter(
                    order=order,
                    kind=OrderEmailNotification.Kind.PAID,
                ).count(),
                1,
            )
            self.assertEqual(len(mail.outbox), 1)
            self.assertEqual(
                [
                    item
                    for item in delay.call_args_list
                    if item == call(paid.pk)
                ],
                [call(paid.pk)],
            )

    def test_approved_after_expiry_review_does_not_send_paid_email(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return pix_pending_order(
                payload, order_id="ORD01MAILLATE"
            )

        self.gateway.create_handler = create
        self.create_pix_attempt(order)
        order.refresh_from_db()
        hold = order.payment_hold_until
        self.assertIsNotNone(hold)
        self.gateway.get_handler = lambda order_id: provider_order(
            captured["payload"], order_id="ORD01MAILLATE"
        )

        with patch("orders.tasks.send_order_email.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                expire_overdue_orders(
                    limit=10, now=hold + timedelta(seconds=1)
                )

        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.PAID)
        self.assertTrue(order.payment_review_required)
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=order,
                kind=OrderEmailNotification.Kind.PAID,
            ).exists()
        )
        self.assertEqual(mail.outbox, [])
        delay.assert_not_called()

    def test_paid_email_failure_does_not_affect_payment(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        self.gateway.create_handler = lambda payload, key: provider_order(
            payload, order_id="ORD01MAILFAIL"
        )

        with patch(
            "orders.notifications.EmailMultiAlternatives.send",
            side_effect=RuntimeError("smtp down"),
        ), patch(
            "orders.tasks.send_order_email.delay",
            side_effect=deliver_order_email,
        ) as delay, self.assertLogs(
            "orders.notifications", level="WARNING"
        ):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post_attempt(
                    order.pk, self.attempt_payload("pix")
                )

        self.assertEqual(
            response.status_code, 201, response.content.decode()
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        paid = OrderEmailNotification.objects.get(
            order=order, kind=OrderEmailNotification.Kind.PAID
        )
        self.assertEqual(
            paid.status, OrderEmailNotification.Status.PENDING
        )
        self.assertEqual(paid.attempts, 1)
        self.assertEqual(paid.last_error_code, "delivery_failed")
        self.assertEqual(mail.outbox, [])
        delay.assert_called_once_with(paid.pk)
