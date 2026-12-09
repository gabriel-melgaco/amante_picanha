from urllib.parse import urlparse

from django.conf import settings

from allauth.account.adapter import DefaultAccountAdapter

from .google import GOOGLE_RETURN_PATHS
from .managers import normalize_email


class UserAccountAdapter(DefaultAccountAdapter):
    """Keep allauth writes on the same normalized email contract as Phase 1."""

    def clean_email(self, email):
        return normalize_email(super().clean_email(email))

    def is_safe_url(self, url):
        """Allow only the fixed frontend account destinations for redirects."""
        parsed = urlparse(url)
        if parsed.query or parsed.fragment or parsed.path not in GOOGLE_RETURN_PATHS:
            return False

        frontend = urlparse(settings.ACCOUNTS_FRONTEND_BASE_URL)
        if parsed.netloc:
            return (parsed.scheme, parsed.netloc) == (
                frontend.scheme,
                frontend.netloc,
            )
        if not url.startswith("/"):
            return False
        return super().is_safe_url(url)
