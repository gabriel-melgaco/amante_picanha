from allauth.account.adapter import DefaultAccountAdapter

from .managers import normalize_email


class UserAccountAdapter(DefaultAccountAdapter):
    """Keep allauth writes on the same normalized email contract as Phase 1."""

    def clean_email(self, email):
        return normalize_email(super().clean_email(email))
