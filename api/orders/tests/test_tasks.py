from unittest.mock import patch

from django.db import DatabaseError
from django.test import SimpleTestCase

from config.celery import app
from orders.notifications import OrderEmailDeliveryError
from orders.tasks import (
    dispatch_pending_order_emails,
    expire_pending_orders,
    send_order_email,
)


class OrderTaskTests(SimpleTestCase):
    def test_expiry_task_is_registered_periodically_without_arguments(self):
        self.assertIn("orders.tasks.expire_pending_orders", app.tasks)
        entry = app.conf.beat_schedule["orders_expire_pending"]
        self.assertEqual(entry["task"], "orders.tasks.expire_pending_orders")
        self.assertEqual(entry["schedule"], 60.0)
        self.assertNotIn("args", entry)
        self.assertNotIn("kwargs", entry)

    def test_order_email_tasks_are_registered_and_periodic(self):
        self.assertIn("orders.tasks.send_order_email", app.tasks)
        self.assertIn("orders.tasks.dispatch_pending_order_emails", app.tasks)
        entry = app.conf.beat_schedule["orders_dispatch_pending_emails"]
        self.assertEqual(
            entry["task"], "orders.tasks.dispatch_pending_order_emails"
        )
        self.assertEqual(entry["schedule"], 60.0)
        self.assertNotIn("args", entry)
        self.assertNotIn("kwargs", entry)

    def test_expiry_task_returns_counts_and_has_no_provider_arguments(self):
        with patch(
            "orders.tasks.expire_overdue_orders",
            return_value={"expired": 2, "processed": 3},
        ) as service:
            result = expire_pending_orders.run()
        service.assert_called_once_with()
        self.assertEqual(result, {"expired": 2, "processed": 3})

    def test_expiry_task_retries_database_errors_idempotently(self):
        sentinel = RuntimeError("retry-called")
        with patch(
            "orders.tasks.expire_overdue_orders",
            side_effect=DatabaseError("sanitized"),
        ), patch.object(
            expire_pending_orders, "retry", side_effect=sentinel
        ) as retry:
            with self.assertRaises(RuntimeError) as caught:
                expire_pending_orders.run()
        self.assertIs(caught.exception, sentinel)
        retry.assert_called_once()
        self.assertEqual(retry.call_args.kwargs["countdown"], 60)
        self.assertEqual(retry.call_args.kwargs["max_retries"], 3)

    def test_send_order_email_delivers_and_returns_result(self):
        with patch(
            "orders.tasks.deliver_order_email", return_value=True
        ) as deliver:
            self.assertTrue(send_order_email.run(7))
        deliver.assert_called_once_with(7)

    def test_send_order_email_retries_delivery_and_database_errors(self):
        sentinel = RuntimeError("retry-called")
        for error in (
            OrderEmailDeliveryError("sanitized"),
            DatabaseError("sanitized"),
        ):
            with self.subTest(error=type(error).__name__), patch(
                "orders.tasks.deliver_order_email", side_effect=error
            ), patch.object(
                send_order_email, "retry", side_effect=sentinel
            ) as retry:
                with self.assertRaises(RuntimeError) as caught:
                    send_order_email.run(7)
                self.assertIs(caught.exception, sentinel)
                retry.assert_called_once()
                self.assertEqual(retry.call_args.kwargs["countdown"], 60)
                self.assertEqual(retry.call_args.kwargs["max_retries"], 3)
                self.assertIs(retry.call_args.kwargs["exc"], error)

    def test_dispatch_pending_emails_returns_service_result(self):
        expected = {"pending": 2, "queued": 1}
        with patch(
            "orders.tasks.dispatch_pending_emails", return_value=expected
        ) as dispatch:
            self.assertEqual(dispatch_pending_order_emails.run(), expected)
        dispatch.assert_called_once_with()

    def test_dispatch_pending_emails_retries_database_errors(self):
        sentinel = RuntimeError("retry-called")
        error = DatabaseError("sanitized")
        with patch(
            "orders.tasks.dispatch_pending_emails", side_effect=error
        ), patch.object(
            dispatch_pending_order_emails, "retry", side_effect=sentinel
        ) as retry:
            with self.assertRaises(RuntimeError) as caught:
                dispatch_pending_order_emails.run()
        self.assertIs(caught.exception, sentinel)
        retry.assert_called_once()
        self.assertEqual(retry.call_args.kwargs["countdown"], 60)
        self.assertEqual(retry.call_args.kwargs["max_retries"], 3)
        self.assertIs(retry.call_args.kwargs["exc"], error)
