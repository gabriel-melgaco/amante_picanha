"""Test-only settings for applying accounts.0001 before the auth user switch.

The accounts app stays installed while auth.User remains the active user
model, so the transition migration can be applied without faking history.
Never use this module in production.
"""
import os

from django.core.exceptions import ImproperlyConfigured

if os.environ.get("ACCOUNTS_LEGACY_TRANSITION") != "1":
    raise ImproperlyConfigured(
        "accounts.tests.legacy_transition_settings is transition-only; "
        "set ACCOUNTS_LEGACY_TRANSITION=1."
    )

from config.settings import *  # noqa: E402,F401,F403

AUTH_USER_MODEL = "auth.User"
