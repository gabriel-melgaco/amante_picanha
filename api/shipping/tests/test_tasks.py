from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from config.celery import app
from shipping.errors import MelhorEnvioDomainError
from shipping.tasks import (
    MelhorEnvioTaskError,
    refresh_melhor_envio_token,
    sync_melhor_envio_catalog,
)


class TaskRegistrationTests(SimpleTestCase):
    def test_approved_shipping_and_expiry_tasks_are_registered(self):
        self.assertIn("shipping.tasks.refresh_melhor_envio_token", app.tasks)
        self.assertIn("shipping.tasks.sync_melhor_envio_catalog", app.tasks)
        self.assertIn(
            "shipping.tasks.process_melhor_envio_webhook_event", app.tasks
        )
        self.assertIn(
            "shipping.tasks.cleanup_melhor_envio_webhook_events", app.tasks
        )
        self.assertIn("orders.tasks.expire_pending_orders", app.tasks)
        self.assertIn("payments.tasks.reconcile_pending_payments", app.tasks)
        self.assertIn("payments.tasks.cleanup_payment_webhook_events", app.tasks)
        schedule = app.conf.beat_schedule
        self.assertEqual(
            {entry["task"] for entry in schedule.values()},
            {
                "shipping.tasks.refresh_melhor_envio_token",
                "shipping.tasks.sync_melhor_envio_catalog",
                "shipping.tasks.cleanup_melhor_envio_webhook_events",
                "orders.tasks.expire_pending_orders",
                "orders.tasks.dispatch_pending_order_emails",
                "payments.tasks.reconcile_pending_payments",
                "payments.tasks.cleanup_payment_webhook_events",
            },
        )
        for entry in schedule.values():
            self.assertNotIn("args", entry)
            self.assertNotIn("kwargs", entry)
        self.assertTrue(app.conf.task_ignore_result)


class RefreshTaskTests(SimpleTestCase):
    def test_refresh_task_calls_service_without_arguments_and_hides_token(self):
        with patch(
            "shipping.tasks.get_valid_access_token",
            return_value="fixture-secret-token-must-not-appear",
        ) as service:
            result = refresh_melhor_envio_token.run()
        service.assert_called_once_with()
        self.assertEqual(result, {"status": "ok"})
        self.assertNotIn("fixture-secret-token", str(result))

    def test_refresh_task_does_not_retry_non_transient_failures(self):
        for code, status in (
            ("melhor_envio_reauthorization_required", "skipped"),
            ("melhor_envio_disabled", "skipped"),
            ("melhor_envio_not_configured", "skipped"),
            ("melhor_envio_invalid_response", "failed"),
        ):
            with self.subTest(code=code):
                error = MelhorEnvioDomainError(code, "safe")
                with patch(
                    "shipping.tasks.get_valid_access_token", side_effect=error
                ), patch.object(refresh_melhor_envio_token, "retry") as retry:
                    result = refresh_melhor_envio_token.run()
                retry.assert_not_called()
                self.assertEqual(result, {"status": status, "code": code})

    def test_refresh_task_retries_transient_failure_with_bounded_backoff(self):
        for code, retry_after, minimum in (
            ("melhor_envio_provider_timeout", None, 60),
            ("melhor_envio_provider_unavailable", None, 60),
            ("melhor_envio_provider_server_error", None, 60),
            ("melhor_envio_rate_limited", 500, 500),
        ):
            with self.subTest(code=code):
                error = MelhorEnvioDomainError(
                    code,
                    "safe",
                    retry_after_seconds=retry_after,
                )
                sentinel = RuntimeError("retry-called")
                with patch(
                    "shipping.tasks.get_valid_access_token", side_effect=error
                ), patch.object(
                    refresh_melhor_envio_token, "retry", side_effect=sentinel
                ) as retry:
                    with self.assertRaises(RuntimeError) as caught:
                        refresh_melhor_envio_token.run()
                self.assertIs(caught.exception, sentinel)
                retry.assert_called_once()
                kwargs = retry.call_args.kwargs
                self.assertGreaterEqual(kwargs["countdown"], minimum)
                self.assertLessEqual(kwargs["countdown"], 3600 * 1.25 + 500)
                self.assertIsInstance(kwargs["exc"], MelhorEnvioTaskError)
                self.assertEqual(kwargs["exc"].code, code)
                self.assertEqual(kwargs["max_retries"], 3)

    def test_refresh_task_stops_after_bounded_retries(self):
        error = MelhorEnvioDomainError("melhor_envio_provider_timeout", "safe")
        with patch("shipping.tasks.get_valid_access_token", side_effect=error), \
                patch.object(refresh_melhor_envio_token, "retry") as retry:
            refresh_melhor_envio_token.push_request(retries=3)
            try:
                result = refresh_melhor_envio_token.run()
            finally:
                refresh_melhor_envio_token.pop_request()
        retry.assert_not_called()
        self.assertEqual(
            result,
            {"status": "failed", "code": "melhor_envio_provider_timeout"},
        )


class SyncTaskTests(SimpleTestCase):
    def test_sync_task_returns_summary_and_never_retries_invalid_schema(self):
        with patch(
            "shipping.tasks.sync_catalog",
            return_value={"companies": 2, "services": 3},
        ) as service:
            result = sync_melhor_envio_catalog.run()
        service.assert_called_once_with()
        self.assertEqual(
            result, {"status": "ok", "companies": 2, "services": 3}
        )

        error = MelhorEnvioDomainError("melhor_envio_invalid_response", "safe")
        with patch("shipping.tasks.sync_catalog", side_effect=error), \
                patch.object(sync_melhor_envio_catalog, "retry") as retry:
            result = sync_melhor_envio_catalog.run()
        retry.assert_not_called()
        self.assertEqual(
            result, {"status": "failed", "code": "melhor_envio_invalid_response"}
        )

    def test_sync_task_retries_transient_provider_failure(self):
        error = MelhorEnvioDomainError("melhor_envio_provider_unavailable", "safe")
        sentinel = RuntimeError("retry-called")
        with patch("shipping.tasks.sync_catalog", side_effect=error), \
                patch.object(
                    sync_melhor_envio_catalog, "retry", side_effect=sentinel
                ) as retry:
            with self.assertRaises(RuntimeError):
                sync_melhor_envio_catalog.run()
        retry.assert_called_once()
        self.assertNotIn("token", str(retry.call_args.kwargs["exc"]).lower())
