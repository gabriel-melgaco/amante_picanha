from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from config.celery import app, require_broker_url


class CeleryConfigTests(SimpleTestCase):
    def test_app_loads_celery_settings_from_django_namespace(self):
        self.assertEqual(app.main, "config")
        self.assertEqual(app.conf.broker_url, settings.CELERY_BROKER_URL)
        self.assertEqual(app.conf.timezone, settings.TIME_ZONE)
        self.assertEqual(app.conf.timezone, "America/Sao_Paulo")
        self.assertTrue(app.conf.task_ignore_result)
        self.assertIn(app.conf.result_backend, (None, "", "disabled"))
        self.assertEqual(settings.CACHES["default"]["BACKEND"], (
            "django.core.cache.backends.locmem.LocMemCache"
        ))
        self.assertIn("django_celery_beat", settings.INSTALLED_APPS)
        self.assertEqual(
            settings.CELERY_BEAT_SCHEDULER,
            "django_celery_beat.schedulers:DatabaseScheduler",
        )
        self.assertEqual(app.conf.beat_scheduler, settings.CELERY_BEAT_SCHEDULER)
        self.assertEqual(
            settings.CELERY_BROKER_TRANSPORT_OPTIONS["global_keyprefix"],
            "amante_picanha:celery:",
        )

    def test_explicit_test_mode_uses_memory_broker_and_requires_url_otherwise(self):
        self.assertTrue(settings.CELERY_TESTING)
        self.assertTrue(settings.CELERY_BROKER_URL)
        with override_settings(CELERY_BROKER_URL="", CELERY_TESTING=True):
            self.assertEqual(require_broker_url(), "memory://")
        with override_settings(CELERY_BROKER_URL="", CELERY_TESTING=False):
            with self.assertRaises(ImproperlyConfigured):
                require_broker_url()
        with override_settings(
            CELERY_BROKER_URL="redis://redis:6379/0", CELERY_TESTING=False
        ):
            self.assertEqual(require_broker_url(), "redis://redis:6379/0")

    def test_beat_schedule_contains_only_approved_maintenance_tasks(self):
        expected = {
            "melhor_envio_refresh_token": (
                "shipping.tasks.refresh_melhor_envio_token",
                "melhor_envio_refresh_token",
            ),
            "melhor_envio_sync_catalog": (
                "shipping.tasks.sync_melhor_envio_catalog",
                "melhor_envio_sync_catalog",
            ),
            "melhor_envio_cleanup_webhooks": (
                "shipping.tasks.cleanup_melhor_envio_webhook_events",
                "cleanup_melhor_envio_webhook_events",
            ),
            "orders_expire_pending": (
                "orders.tasks.expire_pending_orders",
                "expire_pending_orders",
            ),
            "orders_dispatch_pending_emails": (
                "orders.tasks.dispatch_pending_order_emails",
                "dispatch_pending_order_emails",
            ),
            "payments_reconcile_pending": (
                "payments.tasks.reconcile_pending_payments",
                "reconcile_pending_payments",
            ),
            "payments_cleanup_webhooks": (
                "payments.tasks.cleanup_payment_webhook_events",
                "cleanup_payment_webhook_events",
            ),
        }
        schedule = settings.CELERY_BEAT_SCHEDULE
        self.assertEqual(set(schedule), set(expected))
        self.assertEqual(set(app.conf.beat_schedule), set(expected))
        for name, (task_name, task_func_name) in expected.items():
            entry = schedule[name]
            self.assertEqual(entry["task"], task_name)
            self.assertNotIn("args", entry)
            self.assertNotIn("kwargs", entry)
            self.assertIn(task_name, app.tasks)
            self.assertEqual(app.tasks[task_name].name, task_name)
            self.assertEqual(app.tasks[task_name].__name__, task_name.split(".")[-1])
        self.assertIsNotNone(settings.CELERY_BEAT_SCHEDULE[
            "melhor_envio_refresh_token"
        ]["schedule"])
        self.assertIsNotNone(settings.CELERY_BEAT_SCHEDULE[
            "melhor_envio_sync_catalog"
        ]["schedule"])

        registered = [name.lower() for name in app.tasks]
        scheduled_names = {entry["task"] for entry in schedule.values()}
        self.assertEqual(scheduled_names, {
            "shipping.tasks.refresh_melhor_envio_token",
            "shipping.tasks.sync_melhor_envio_catalog",
            "shipping.tasks.cleanup_melhor_envio_webhook_events",
            "orders.tasks.expire_pending_orders",
            "orders.tasks.dispatch_pending_order_emails",
            "payments.tasks.reconcile_pending_payments",
            "payments.tasks.cleanup_payment_webhook_events",
        })
        for marker in (
            "quote",
            "calculate",
            "label",
            "tracking",
            "checkout",
            "purchase",
        ):
            self.assertFalse(
                [name for name in registered if marker in name],
                f"unexpected out-of-scope task registered: {marker}",
            )
        self.assertEqual(
            schedule["orders_expire_pending"]["schedule"], 60.0
        )
        self.assertEqual(
            schedule["orders_dispatch_pending_emails"]["schedule"], 60.0
        )
        # Refresh must happen every 6 hours; sync once a day.
        refresh_schedule = schedule["melhor_envio_refresh_token"]["schedule"]
        sync_schedule = schedule["melhor_envio_sync_catalog"]["schedule"]
        self.assertEqual(set(refresh_schedule.minute), {0})
        self.assertEqual(set(refresh_schedule.hour), {0, 6, 12, 18})
        self.assertEqual(set(sync_schedule.minute), {15})
        self.assertEqual(set(sync_schedule.hour), {3})
