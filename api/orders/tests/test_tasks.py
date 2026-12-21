from unittest.mock import patch

from django.db import DatabaseError
from django.test import SimpleTestCase

from config.celery import app
from orders.tasks import expire_pending_orders


class OrderTaskTests(SimpleTestCase):
    def test_expiry_task_is_registered_periodically_without_arguments(self):
        self.assertIn("orders.tasks.expire_pending_orders", app.tasks)
        entry = app.conf.beat_schedule["orders_expire_pending"]
        self.assertEqual(entry["task"], "orders.tasks.expire_pending_orders")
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
