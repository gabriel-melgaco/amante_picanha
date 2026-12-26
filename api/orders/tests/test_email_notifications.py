import re
import uuid
from datetime import timedelta
from io import BytesIO
from unittest.mock import call, patch

from PIL import Image
from django.core import mail
from django.db import IntegrityError, transaction
from django.template import Context
from django.template.loader import get_template, render_to_string
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from orders.models import Order, OrderEmailNotification, OrderItem
from orders.notifications import (
    MAX_DELIVERY_ATTEMPTS,
    OrderEmailDeliveryError,
    deliver_order_email,
    dispatch_pending_order_emails,
    enqueue_order_email,
    queue_order_email,
)
from orders.services import create_order
from orders.tests.utils import OrderAPITestBase
from shipping.models import MelhorEnvioShipment

ORDER_ID = "11111111-1111-4111-8111-111111111111"
ORDER_URL = f"https://app.example.test/account/orders/{ORDER_ID}"


class OrderEmailTemplateTests(SimpleTestCase):
    def render(self, template_name, **overrides):
        context = {
            "order_id": ORDER_ID,
            "buyer_name": "Ana <script>alert(1)</script>",
            "items": [
                {
                    "name": "Faca <Teste>",
                    "variant_label": "9 polegadas",
                    "quantity": 2,
                    "total_price": "R$ 200,00",
                }
            ],
            "subtotal": "R$ 200,00",
            "shipping_amount": "R$ 20,00",
            "total": "R$ 220,00",
            "order_url": ORDER_URL,
            "payment_deadline": "25/12/2026 às 14:30",
            "paid_at": "25/12/2026 às 14:35",
            "tracking_code": "",
            "tracking_url": "",
            "posted_at": "",
            "delivered_at": "",
            "logo_cid": "logo@inline",
        }
        context.update(overrides)
        if template_name.endswith(".txt"):
            return get_template(template_name).template.render(
                Context(context, autoescape=False)
            )
        return render_to_string(template_name, context)

    def test_created_email_text_html_and_subject(self):
        subject = self.render(
            "orders/email/order_created_subject.txt"
        ).strip()
        text = self.render("orders/email/order_created_message.txt")
        html = self.render("orders/email/order_created_message.html")

        self.assertEqual(
            subject, f"Seu pedido {ORDER_ID} foi criado — Amante Picanha"
        )
        for content in (text, html):
            self.assertIn("aguardando pagamento", content)
            self.assertIn("Faca", content)
            self.assertIn("R$ 200,00", content)
            self.assertIn("R$ 220,00", content)
            self.assertIn("25/12/2026 às 14:30", content)
            self.assertIn(ORDER_URL, content)
            self.assertIn("Amante Picanha", content)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("Faca &lt;Teste&gt;", html)
        self.assertNotIn("Faca <Teste>", html)
        self.assertIn("<script>alert(1)</script>", text)
        self.assertIn("Faca <Teste>", text)
        self.assertNotIn("&lt;", text)
        self.assertNotIn("cid:", text)
        self.assertIn("Ver meu pedido", html)
        self.assertIn(
            '<img src="cid:logo@inline" alt="Amante da Picanha" '
            'width="180" height="66"',
            html,
        )

    def test_paid_email_text_html_and_subject(self):
        subject = self.render(
            "orders/email/order_paid_subject.txt"
        ).strip()
        text = self.render("orders/email/order_paid_message.txt")
        html = self.render("orders/email/order_paid_message.html")

        self.assertEqual(
            subject,
            f"Pagamento confirmado — pedido {ORDER_ID} — Amante Picanha",
        )
        for content in (text, html):
            self.assertIn("Confirmamos o pagamento", content)
            self.assertIn("25/12/2026 às 14:35", content)
            self.assertIn("R$ 200,00", content)
            self.assertIn("R$ 220,00", content)
            self.assertIn(ORDER_URL, content)
            self.assertIn("Amante Picanha", content)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("Faca &lt;Teste&gt;", html)
        self.assertNotIn("Faca <Teste>", html)
        self.assertIn("<script>alert(1)</script>", text)
        self.assertIn("Faca <Teste>", text)
        self.assertNotIn("&lt;", text)
        self.assertNotIn("cid:", text)
        self.assertIn("Ver meu pedido", html)
        self.assertIn(
            '<img src="cid:logo@inline" alt="Amante da Picanha" '
            'width="180" height="66"',
            html,
        )

    def test_posted_email_text_html_and_subject(self):
        overrides = {
            "tracking_code": "BR123456789",
            "tracking_url": "https://tracking.example.test/BR123456789",
            "posted_at": "26/12/2026 às 10:00",
        }
        subject = self.render(
            "orders/email/order_posted_subject.txt", **overrides
        ).strip()
        text = self.render(
            "orders/email/order_posted_message.txt", **overrides
        )
        html = self.render(
            "orders/email/order_posted_message.html", **overrides
        )

        self.assertEqual(
            subject, f"Seu pedido {ORDER_ID} foi enviado — Amante Picanha"
        )
        for content in (text, html):
            self.assertIn("postado", content)
            self.assertIn("enviado", content)
            self.assertIn("BR123456789", content)
            self.assertIn(
                "https://tracking.example.test/BR123456789", content
            )
            self.assertIn("26/12/2026 às 10:00", content)
            self.assertIn(ORDER_ID, content)
            self.assertIn(ORDER_URL, content)
            self.assertIn("Amante Picanha", content)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("Faca &lt;Teste&gt;", html)
        self.assertNotIn("Faca <Teste>", html)
        self.assertIn("<script>alert(1)</script>", text)
        self.assertIn("Faca <Teste>", text)
        self.assertNotIn("&lt;", text)
        self.assertNotIn("cid:", text)
        self.assertIn("Ver meu pedido", html)
        self.assertIn(
            '<img src="cid:logo@inline" alt="Amante da Picanha" '
            'width="180" height="66"',
            html,
        )

    def test_delivered_email_text_html_and_subject(self):
        overrides = {
            "tracking_code": "BR987654321",
            "tracking_url": "https://tracking.example.test/BR987654321",
            "delivered_at": "27/12/2026 às 16:45",
        }
        subject = self.render(
            "orders/email/order_delivered_subject.txt", **overrides
        ).strip()
        text = self.render(
            "orders/email/order_delivered_message.txt", **overrides
        )
        html = self.render(
            "orders/email/order_delivered_message.html", **overrides
        )

        self.assertEqual(
            subject, f"Seu pedido {ORDER_ID} foi entregue — Amante Picanha"
        )
        for content in (text, html):
            self.assertIn("entregue", content)
            self.assertIn("BR987654321", content)
            self.assertIn(
                "https://tracking.example.test/BR987654321", content
            )
            self.assertIn("27/12/2026 às 16:45", content)
            self.assertIn(ORDER_ID, content)
            self.assertIn(ORDER_URL, content)
            self.assertIn("Amante Picanha", content)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("<script>alert(1)</script>", text)
        self.assertNotIn("&lt;", text)

        text_without_tracking = self.render(
            "orders/email/order_delivered_message.txt",
            delivered_at="27/12/2026 às 16:45",
        )
        html_without_tracking = self.render(
            "orders/email/order_delivered_message.html",
            delivered_at="27/12/2026 às 16:45",
        )
        for content in (text_without_tracking, html_without_tracking):
            self.assertIn("entregue", content)
            self.assertNotIn("Código de rastreio", content)
            self.assertNotIn("Acompanhe o rastreio", content)
            self.assertIn(ORDER_ID, content)
            self.assertIn(ORDER_URL, content)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ACCOUNTS_FRONTEND_BASE_URL="https://app.example.test",
)
class OrderEmailDeliveryTests(OrderAPITestBase):
    def make_stored_order(self, **single_overrides):
        listing, variant = self.make_single(**single_overrides)
        self.use_priced_provider(custom_price="20.00")
        quote = self.create_quote([self.single_item(listing, variant)])
        response = self.post_order(self.order_payload(quote))
        self.assertEqual(
            response.status_code, 201, response.content.decode()
        )
        order = Order.objects.get(pk=response.json()["order"]["order_id"])
        order.email_notifications.all().delete()
        return order

    def make_shipment(self, order, **overrides):
        values = {
            "order": order,
            "environment": "sandbox",
            "attempt": 1,
            "volume_index": 0,
            "status": "posted",
            "remote_order_id": "ME-1",
        }
        values.update(overrides)
        return MelhorEnvioShipment.objects.create(**values)

    def test_queue_creates_one_notification_and_schedules_once(self):
        order = self.make_stored_order()
        with patch("orders.tasks.send_order_email.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                first = queue_order_email(
                    order, OrderEmailNotification.Kind.CREATED
                )
                second = queue_order_email(
                    order, OrderEmailNotification.Kind.CREATED
                )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(OrderEmailNotification.objects.count(), 1)
        notification = OrderEmailNotification.objects.get()
        self.assertEqual(
            notification.status, OrderEmailNotification.Status.PENDING
        )
        delay.assert_called_once_with(notification.pk)

    def test_enqueue_failure_is_swallowed(self):
        order = self.make_stored_order()
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.CREATED
        )
        with patch(
            "orders.tasks.send_order_email.delay",
            side_effect=RuntimeError("broker down"),
        ), self.assertLogs(
            "orders.notifications", level="WARNING"
        ) as logs:
            self.assertFalse(enqueue_order_email(notification.pk))
        self.assertEqual(len(logs.records), 1)

    def test_dispatch_only_queues_pending_notifications(self):
        first_order = self.make_stored_order()
        pending_created = OrderEmailNotification.objects.create(
            order=first_order, kind=OrderEmailNotification.Kind.CREATED
        )
        pending_paid = OrderEmailNotification.objects.create(
            order=first_order, kind=OrderEmailNotification.Kind.PAID
        )
        second_order = self.make_stored_order(name="Faca 2", sku="FACA-2")
        sent = OrderEmailNotification.objects.create(
            order=second_order, kind=OrderEmailNotification.Kind.CREATED
        )
        OrderEmailNotification.objects.filter(pk=sent.pk).update(
            status=OrderEmailNotification.Status.SENT,
            sent_at=timezone.now(),
        )

        with patch("orders.tasks.send_order_email.delay") as delay:
            result = dispatch_pending_order_emails(limit=10)

        self.assertEqual(result, {"pending": 2, "queued": 2})
        self.assertEqual(
            delay.call_args_list,
            [call(pending_created.pk), call(pending_paid.pk)],
        )

    def test_deliver_created_email_marks_sent_and_does_not_duplicate(self):
        order = self.make_stored_order()
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.CREATED
        )
        mail.outbox.clear()

        self.assertTrue(deliver_order_email(notification.pk))
        notification.refresh_from_db()
        self.assertEqual(
            notification.status, OrderEmailNotification.Status.SENT
        )
        self.assertIsNotNone(notification.sent_at)
        self.assertEqual(notification.attempts, 0)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        order_url = f"https://app.example.test/account/orders/{order.pk}"
        self.assertEqual(message.to, [order.user.email])
        self.assertIn(str(order.pk), message.subject)
        self.assertIn("aguardando pagamento", message.body)
        self.assertIn(order_url, message.body)
        self.assertIn("R$ 100,00", message.body)
        self.assertIn("R$ 120,00", message.body)
        self.assertEqual(len(message.alternatives), 1)
        html, mimetype = message.alternatives[0]
        self.assertEqual(mimetype, "text/html")
        self.assertIn(order_url, html)
        self.assertIn("aguardando pagamento", html)

        self.assertFalse(deliver_order_email(notification.pk))
        self.assertEqual(len(mail.outbox), 1)

    def test_delivery_keeps_plain_text_literal_and_html_escaped(self):
        order = self.make_stored_order()
        Order.objects.filter(pk=order.pk).update(
            buyer_snapshot={
                **order.buyer_snapshot,
                "full_name": "<script>alert(1)</script>",
            }
        )
        OrderItem.objects.filter(order_id=order.pk).update(
            name="Faca <Teste>"
        )
        order.refresh_from_db()
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.CREATED
        )
        mail.outbox.clear()

        self.assertTrue(deliver_order_email(notification.pk))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertIn("<script>alert(1)</script>", message.body)
        self.assertIn("Faca <Teste>", message.body)
        self.assertNotIn("&lt;", message.body)
        html = message.alternatives[0][0]
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("Faca &lt;Teste&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("Faca <Teste>", html)

    def test_delivery_embeds_red_logo_inline_in_html(self):
        order = self.make_stored_order()
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.CREATED
        )
        mail.outbox.clear()

        self.assertTrue(deliver_order_email(notification.pk))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        html, mimetype = message.alternatives[0]
        self.assertEqual(mimetype, "text/html")
        match = re.search(r'<img src="cid:([^"]+)"', html)
        self.assertIsNotNone(match)
        cid = match.group(1)
        self.assertEqual(len(message.attachments), 1)
        logo = message.attachments[0]
        self.assertEqual(logo.get_content_type(), "image/png")
        self.assertEqual(logo.get_content_disposition(), "inline")
        self.assertEqual(logo["Content-ID"], f"<{cid}>")
        image = Image.open(BytesIO(logo.get_payload(decode=True)))
        pixels = list(image.convert("RGBA").getdata())
        self.assertIn((237, 48, 56, 255), pixels)
        self.assertFalse(
            any(pixel == (255, 255, 255, 255) for pixel in pixels)
        )

    def test_deliver_paid_email_uses_paid_subject_and_date(self):
        order = self.make_stored_order()
        paid_at = timezone.now().replace(microsecond=0)
        Order.objects.filter(pk=order.pk).update(
            status=Order.Status.PAID, paid_at=paid_at
        )
        order.refresh_from_db()
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.PAID
        )
        mail.outbox.clear()

        self.assertTrue(deliver_order_email(notification.pk))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        order_url = f"https://app.example.test/account/orders/{order.pk}"
        self.assertIn("Pagamento confirmado", message.subject)
        self.assertIn("Confirmamos o pagamento", message.body)
        self.assertIn(order_url, message.body)
        self.assertIn(
            timezone.localtime(paid_at).strftime("%d/%m/%Y às %H:%M"),
            message.body,
        )

    def test_deliver_posted_and_delivered_emails_use_new_kinds_and_context(
        self,
    ):
        order = self.make_stored_order()
        posted_at = timezone.now().replace(microsecond=0)
        delivered_at = posted_at + timedelta(hours=2)
        tracking_code = "BR123456789"
        tracking_url = "https://tracking.example.test/BR123456789"
        self.make_shipment(
            order,
            status="delivered",
            tracking_code=tracking_code,
            tracking_url=tracking_url,
            posted_at=posted_at,
            delivered_at=delivered_at,
        )
        cases = [
            (
                OrderEmailNotification.Kind.POSTED,
                f"Seu pedido {order.pk} foi enviado — Amante Picanha",
                "postado",
                posted_at,
            ),
            (
                OrderEmailNotification.Kind.DELIVERED,
                f"Seu pedido {order.pk} foi entregue — Amante Picanha",
                "entregue",
                delivered_at,
            ),
        ]
        order_url = f"https://app.example.test/account/orders/{order.pk}"
        for kind, subject, mention, event_at in cases:
            with self.subTest(kind=kind):
                notification = OrderEmailNotification.objects.create(
                    order=order, kind=kind
                )
                mail.outbox.clear()

                self.assertTrue(deliver_order_email(notification.pk))
                notification.refresh_from_db()
                self.assertEqual(
                    notification.status, OrderEmailNotification.Status.SENT
                )
                self.assertEqual(len(mail.outbox), 1)
                message = mail.outbox[0]
                self.assertEqual(message.to, [order.user.email])
                self.assertEqual(message.subject, subject)
                formatted_event = timezone.localtime(event_at).strftime(
                    "%d/%m/%Y às %H:%M"
                )
                for content in (message.body, message.alternatives[0][0]):
                    self.assertIn(mention, content)
                    self.assertIn(tracking_code, content)
                    self.assertIn(tracking_url, content)
                    self.assertIn(formatted_event, content)
                    self.assertIn(order_url, content)

                self.assertFalse(deliver_order_email(notification.pk))
                self.assertEqual(len(mail.outbox), 1)

    def test_delivery_context_rejects_unsafe_tracking_url(self):
        order = self.make_stored_order()
        unsafe_urls = ["javascript:alert(1)", "not a valid url"]
        for index, tracking_url in enumerate(unsafe_urls):
            self.make_shipment(
                order,
                volume_index=index,
                remote_order_id=f"ME-{index}",
                tracking_url=tracking_url,
            )
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.POSTED
        )
        mail.outbox.clear()

        self.assertTrue(deliver_order_email(notification.pk))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        html = message.alternatives[0][0]
        for content in (message.body, html):
            for tracking_url in unsafe_urls:
                self.assertNotIn(tracking_url, content)
            self.assertNotIn("Código de rastreio", content)
        self.assertNotIn('href="javascript:', html)

    def test_duplicate_notification_kind_is_rejected(self):
        order = self.make_stored_order()
        OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.CREATED
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrderEmailNotification.objects.create(
                    order=order, kind=OrderEmailNotification.Kind.CREATED
                )

    def test_posted_and_delivered_kinds_accepted_and_invalid_rejected(self):
        order = self.make_stored_order()
        posted = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.POSTED
        )
        delivered = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.DELIVERED
        )
        self.assertEqual(posted.kind, "order_posted")
        self.assertEqual(delivered.kind, "order_delivered")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrderEmailNotification.objects.create(
                    order=order, kind="order_invalid"
                )

    def test_delivery_failure_is_recorded_and_bounded(self):
        order = self.make_stored_order()
        notification = OrderEmailNotification.objects.create(
            order=order, kind=OrderEmailNotification.Kind.CREATED
        )
        mail.outbox.clear()

        with patch(
            "orders.notifications.EmailMultiAlternatives.send",
            side_effect=RuntimeError("smtp down"),
        ) as send, self.assertLogs(
            "orders.notifications", level="WARNING"
        ) as logs:
            for attempt in range(1, MAX_DELIVERY_ATTEMPTS + 1):
                with self.assertRaises(OrderEmailDeliveryError):
                    deliver_order_email(notification.pk)
                notification.refresh_from_db()
                self.assertEqual(notification.attempts, attempt)
                self.assertEqual(
                    notification.last_error_code, "delivery_failed"
                )
                expected_status = (
                    OrderEmailNotification.Status.FAILED
                    if attempt == MAX_DELIVERY_ATTEMPTS
                    else OrderEmailNotification.Status.PENDING
                )
                self.assertEqual(notification.status, expected_status)

            self.assertFalse(deliver_order_email(notification.pk))

        self.assertEqual(send.call_count, MAX_DELIVERY_ATTEMPTS)
        self.assertEqual(
            len(logs.records), MAX_DELIVERY_ATTEMPTS
        )
        self.assertEqual(len(mail.outbox), 0)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ACCOUNTS_FRONTEND_BASE_URL="https://app.example.test",
)
class OrderEmailCreationTriggerTests(OrderAPITestBase):
    def setUp(self):
        super().setUp()
        mail.outbox.clear()

    def make_quote_for_order(self):
        listing, variant = self.make_single()
        self.use_priced_provider(custom_price="20.00")
        return self.create_quote([self.single_item(listing, variant)])

    def test_new_order_queues_and_sends_created_email_after_commit(self):
        quote = self.make_quote_for_order()
        payload = self.order_payload(quote)
        with patch(
            "orders.tasks.send_order_email.delay",
            side_effect=deliver_order_email,
        ) as delay:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post_order(payload)

        self.assertEqual(
            response.status_code, 201, response.content.decode()
        )
        order_id = response.json()["order"]["order_id"]
        notification = OrderEmailNotification.objects.get(
            order_id=order_id,
            kind=OrderEmailNotification.Kind.CREATED,
        )
        self.assertEqual(
            notification.status, OrderEmailNotification.Status.SENT
        )
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.user.email])
        self.assertIn(order_id, message.subject)
        self.assertIn(
            f"https://app.example.test/account/orders/{order_id}",
            message.body,
        )
        delay.assert_called_once_with(notification.pk)

    def test_replay_does_not_create_or_send_second_email(self):
        quote = self.make_quote_for_order()
        payload = self.order_payload(quote)
        with patch(
            "orders.tasks.send_order_email.delay",
            side_effect=deliver_order_email,
        ) as delay:
            with self.captureOnCommitCallbacks(execute=True):
                first = self.post_order(payload)
            with self.captureOnCommitCallbacks(execute=True):
                second = self.post_order(payload)

        self.assertEqual(first.status_code, 201, first.content.decode())
        self.assertEqual(second.status_code, 200, second.content.decode())
        self.assertTrue(second.json()["replayed"])
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                kind=OrderEmailNotification.Kind.CREATED
            ).count(),
            1,
        )
        self.assertEqual(delay.call_count, 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_creation_survives_email_enqueue_failure(self):
        quote = self.make_quote_for_order()
        payload = self.order_payload(quote)
        with patch(
            "orders.tasks.send_order_email.delay",
            side_effect=RuntimeError("broker down"),
        ) as delay, self.assertLogs(
            "orders.notifications", level="WARNING"
        ):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post_order(payload)

        self.assertEqual(
            response.status_code, 201, response.content.decode()
        )
        order_id = response.json()["order"]["order_id"]
        self.assertTrue(Order.objects.filter(pk=order_id).exists())
        notification = OrderEmailNotification.objects.get(
            order_id=order_id,
            kind=OrderEmailNotification.Kind.CREATED,
        )
        self.assertEqual(
            notification.status, OrderEmailNotification.Status.PENDING
        )
        self.assertEqual(mail.outbox, [])
        delay.assert_called_once_with(notification.pk)

    def test_rolled_back_order_leaves_no_notification(self):
        quote = self.make_quote_for_order()
        payload = {
            "quote_id": quote["quote_id"],
            "service_id": 10,
            "operation_id": str(uuid.uuid4()),
        }
        with patch("orders.tasks.send_order_email.delay") as delay:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    create_order(self.user, payload)
                    raise RuntimeError("rollback")

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderEmailNotification.objects.count(), 0)
        self.assertEqual(mail.outbox, [])
        delay.assert_not_called()
