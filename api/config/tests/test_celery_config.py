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

    def test_no_business_or_oauth_schedules_exist_in_this_phase(self):
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE, {})
        self.assertEqual(dict(app.conf.beat_schedule), {})
        forbidden = ("oauth", "order", "token", "reservation", "label")
        registered = [name.lower() for name in app.tasks]
        for marker in forbidden:
            self.assertFalse(
                [name for name in registered if marker in name],
                f"unexpected phase-2/3 task registered: {marker}",
            )
