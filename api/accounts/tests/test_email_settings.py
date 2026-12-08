from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from accounts.checks import email_delivery_check
from accounts.email import (
    DUMMY_EMAIL_BACKEND,
    RESEND_EMAIL_BACKEND,
    mailbox_address,
    validate_frontend_base_url,
    validate_mailbox,
)


class EmailSettingsTests(SimpleTestCase):
    def test_safe_defaults(self):
        self.assertEqual(
            DUMMY_EMAIL_BACKEND,
            "django.core.mail.backends.dummy.EmailBackend",
        )
        self.assertEqual(settings.ANYMAIL["REQUESTS_TIMEOUT"], 10)
        self.assertFalse(settings.ACCOUNTS_API_ENABLED)
        self.assertEqual(settings.ACCOUNT_EMAIL_SUBJECT_PREFIX, "[Amante Picanha] ")
        self.assertEqual(settings.ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS, 3)
        self.assertFalse(settings.ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION)
        self.assertTrue(settings.ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS)
        self.assertFalse(settings.ACCOUNT_EMAIL_NOTIFICATIONS)
        self.assertFalse(settings.ACCOUNT_LOGIN_ON_PASSWORD_RESET)
        self.assertEqual(settings.PASSWORD_RESET_TIMEOUT, 3600)

    def test_default_email_backend_in_fresh_process(self):
        import os
        import subprocess
        import sys

        api_dir = settings.BASE_DIR
        env = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.settings",
            "DJANGO_SECRET_KEY": "local-test-only",
            "PYTHONPATH": str(api_dir),
        }
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import django; django.setup(); "
                    "from django.conf import settings; "
                    "print(settings.EMAIL_BACKEND)"
                ),
            ],
            cwd=api_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), DUMMY_EMAIL_BACKEND)

    def test_reply_to_is_wired_into_anymail_in_fresh_process(self):
        import os
        import subprocess
        import sys

        api_dir = settings.BASE_DIR
        reply_to = "Respostas <reply@amantepicanha.test>"
        env = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.settings",
            "DJANGO_SECRET_KEY": "local-test-only",
            "PYTHONPATH": str(api_dir),
            "RESEND_REPLY_TO": reply_to,
        }
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import django; django.setup(); "
                    "from django.conf import settings; "
                    "print(settings.ANYMAIL['SEND_DEFAULTS']['reply_to'][0])"
                ),
            ],
            cwd=api_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), reply_to)

    def test_frontend_url_validation(self):
        self.assertEqual(
            validate_frontend_base_url("https://app.example.test/"),
            "https://app.example.test",
        )
        for value in (
            "/relative",
            "javascript:alert(1)",
            "https://user:pass@app.example.test",
            "https://app.example.test?x=1",
            "https://app.example.test#fragment",
            "https://app.example.test:bad",
            "https://:8080",
            "https://app.example.test#",
            "https://app.example.test?",
            "https://app.example.test:0",
            "https://app.example.test\\evil",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ImproperlyConfigured) as ctx:
                    validate_frontend_base_url(value)
                self.assertNotIn(value, str(ctx.exception))

    def test_mailbox_validation_accepts_bare_and_display_name(self):
        self.assertEqual(
            validate_mailbox("no-reply@example.test", field="FROM"),
            "no-reply@example.test",
        )
        self.assertEqual(
            validate_mailbox(
                "Amante Picanha <no-reply@example.test>",
                field="FROM",
            ),
            "Amante Picanha <no-reply@example.test>",
        )
        self.assertEqual(
            mailbox_address("Amante Picanha <no-reply@example.test>"),
            "no-reply@example.test",
        )
        for value in (
            "",
            "a@example.test\nBcc: x@example.test",
            "a@example.test, b@example.test",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ImproperlyConfigured):
                    validate_mailbox(value, field="FROM")

    def test_readiness_is_silent_when_api_is_closed(self):
        with override_settings(ACCOUNTS_API_ENABLED=False):
            self.assertEqual(email_delivery_check(None), [])

    def test_readiness_check_is_registered(self):
        from django.core.management import call_command
        from django.core.management.base import SystemCheckError

        with override_settings(
            ACCOUNTS_API_ENABLED=True,
            EMAIL_BACKEND=DUMMY_EMAIL_BACKEND,
            DEBUG=True,
            DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@amantepicanha.test>",
            ACCOUNTS_FRONTEND_BASE_URL="https://app.amantepicanha.test",
        ):
            with self.assertRaises(SystemCheckError):
                call_command("check", verbosity=0)

    @override_settings(
        ACCOUNTS_API_ENABLED=True,
        EMAIL_BACKEND=DUMMY_EMAIL_BACKEND,
        RESEND_API_KEY="re_test_secret_value",
        DEBUG=True,
        DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@amantepicanha.test>",
        ACCOUNTS_FRONTEND_BASE_URL="https://app.amantepicanha.test",
    )
    def test_readiness_requires_resend_backend(self):
        errors = email_delivery_check(None)
        self.assertIn("accounts.E001", [error.id for error in errors])

    @override_settings(
        ACCOUNTS_API_ENABLED=True,
        EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
        RESEND_API_KEY="",
        DEBUG=True,
        DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@amantepicanha.test>",
        ACCOUNTS_FRONTEND_BASE_URL="https://app.amantepicanha.test",
    )
    def test_readiness_requires_api_key(self):
        errors = email_delivery_check(None)
        self.assertIn("accounts.E002", [error.id for error in errors])
        self.assertNotIn("re_", " ".join(str(error) for error in errors))

    @override_settings(
        ACCOUNTS_API_ENABLED=True,
        EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
        RESEND_API_KEY="re_test_secret_value",
        DEBUG=True,
        DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@amantepicanha.test>",
        ACCOUNTS_FRONTEND_BASE_URL="https://app.amantepicanha.test",
    )
    def test_readiness_requires_debug_false(self):
        errors = email_delivery_check(None)
        self.assertIn("accounts.E005", [error.id for error in errors])

    @override_settings(
        ACCOUNTS_API_ENABLED=True,
        EMAIL_BACKEND=RESEND_EMAIL_BACKEND,
        RESEND_API_KEY="re_test_secret_value",
        DEBUG=False,
        DEFAULT_FROM_EMAIL="Amante Picanha <no-reply@localhost>",
        ACCOUNTS_FRONTEND_BASE_URL="http://app.amantepicanha.test",
    )
    def test_readiness_rejects_placeholder_sender_and_http(self):
        errors = email_delivery_check(None)
        ids = [error.id for error in errors]
        self.assertIn("accounts.E003", ids)
        self.assertIn("accounts.E004", ids)
        joined = " ".join(str(error) for error in errors)
        self.assertNotIn("re_test_secret_value", joined)
        self.assertNotIn("no-reply@localhost", joined)
