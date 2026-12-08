"""Test-only settings for reproducing the historical auth.User schema.

The accounts app is intentionally omitted: the legacy database predates it.
Never use this module in production.
"""
import os

from django.core.exceptions import ImproperlyConfigured

if os.environ.get("ACCOUNTS_MIGRATION_REHEARSAL") != "1":
    raise ImproperlyConfigured(
        "accounts.tests.legacy_settings is test-only; "
        "set ACCOUNTS_MIGRATION_REHEARSAL=1."
    )

from config.settings import *  # noqa: E402,F401,F403

AUTH_USER_MODEL = "auth.User"
INSTALLED_APPS = [app for app in INSTALLED_APPS if app != "accounts"]
