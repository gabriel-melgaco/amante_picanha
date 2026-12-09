from __future__ import annotations

from urllib.parse import urlparse

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction

from allauth.account.internal.flows.reauthentication import (
    did_recently_reauthenticate,
)
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers.google.provider import (
    GoogleProvider as AllauthGoogleProvider,
)
from allauth.socialaccount.providers.google.views import (
    GoogleOAuth2Adapter as AllauthGoogleOAuth2Adapter,
    _verify_and_decode,
)
from allauth.socialaccount.providers.oauth2.client import OAuth2Error
from allauth.socialaccount.providers.oauth2.views import OAuth2CallbackView

from .google import (
    GOOGLE_ERROR_ACCOUNT_EXISTS,
    GOOGLE_ERROR_ACCOUNT_INACTIVE,
    GOOGLE_ERROR_AUTHENTICATION_REQUIRED,
    GOOGLE_ERROR_EMAIL_UNVERIFIED,
    GOOGLE_ERROR_EMAIL_VERIFICATION_REQUIRED,
    GOOGLE_ERROR_LINK_CONFLICT,
    GOOGLE_ERROR_NOT_ELIGIBLE,
    GOOGLE_ERROR_REAUTHENTICATION_REQUIRED,
    GOOGLE_ERROR_REAUTHENTICATION_UNAVAILABLE,
    GOOGLE_PROVIDER_ID,
    google_error_redirect,
    is_gmail_address,
)
from .permissions import has_verified_primary_email


class FixedCallbackGoogleOAuth2Adapter(AllauthGoogleOAuth2Adapter):
    """Use the server-configured callback instead of the request Host header."""

    def get_callback_url(self, request, app):
        callback_url = getattr(settings, "GOOGLE_OAUTH_CALLBACK_URL", "")
        parsed = urlparse(callback_url)
        if not parsed.scheme or not parsed.netloc:
            raise ImproperlyConfigured("GOOGLE_OAUTH_CALLBACK_URL is not configured")
        return callback_url

    def _decode_id_token(self, app, id_token):
        # The token exchange is mocked/proxied in some deployments; always
        # validate the Google signature rather than relying on transport.
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError as exc:
            raise OAuth2Error("Invalid id_token") from exc
        if header.get("alg") != "RS256":
            raise OAuth2Error("Invalid id_token")
        try:
            return _verify_and_decode(app, id_token, verify_signature=True)
        except TypeError as exc:
            raise OAuth2Error("Invalid id_token") from exc


class GoogleProvider(AllauthGoogleProvider):
    oauth2_adapter_class = FixedCallbackGoogleOAuth2Adapter
    supports_token_authentication = False


google_callback_view = OAuth2CallbackView.adapter_view(FixedCallbackGoogleOAuth2Adapter)


def google_callback(request):
    return google_callback_view(request)


class UserSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Enforce the project's explicit-link and no-merge identity policy."""

    @transaction.atomic
    def save_user(self, request, sociallogin, form=None):
        return super().save_user(request, sociallogin, form=form)

    def pre_social_login(self, request, sociallogin):
        if sociallogin.account.provider != GOOGLE_PROVIDER_ID:
            return

        process = sociallogin.state.get("process") or "login"
        email = self._verified_email(sociallogin)
        if not email:
            self._reject(process, GOOGLE_ERROR_EMAIL_UNVERIFIED)

        user = sociallogin.user
        if sociallogin.is_existing:
            if user is None or not user.is_active:
                self._reject(process, GOOGLE_ERROR_ACCOUNT_INACTIVE)
            if process == "connect":
                if not request.user.is_authenticated:
                    self._reject(process, GOOGLE_ERROR_AUTHENTICATION_REQUIRED)
                if user.pk != request.user.pk:
                    self._reject(process, GOOGLE_ERROR_LINK_CONFLICT)
                self._validate_connect(request, process)
                if self._local_email_conflict(email, exclude_user=request.user):
                    self._reject(process, GOOGLE_ERROR_ACCOUNT_EXISTS)
            return

        if process == "connect":
            if not request.user.is_authenticated:
                self._reject(process, GOOGLE_ERROR_AUTHENTICATION_REQUIRED)
            if not is_gmail_address(request.user.email):
                self._reject(process, GOOGLE_ERROR_NOT_ELIGIBLE)
            self._validate_connect(request, process)
            if SocialAccount.objects.filter(
                user=request.user,
                provider=GOOGLE_PROVIDER_ID,
            ).exists():
                self._reject(process, GOOGLE_ERROR_LINK_CONFLICT)
            if self._local_email_conflict(email, exclude_user=request.user):
                self._reject(process, GOOGLE_ERROR_ACCOUNT_EXISTS)
            return

        if self._local_email_conflict(email):
            self._reject(process, GOOGLE_ERROR_ACCOUNT_EXISTS)

    @staticmethod
    def _verified_email(sociallogin):
        verified = [
            address.email
            for address in sociallogin.email_addresses
            if address.verified and address.email
        ]
        return verified[0] if verified else None

    def _validate_connect(self, request, process):
        if not request.user.is_authenticated:
            self._reject(process, GOOGLE_ERROR_AUTHENTICATION_REQUIRED)
        if not request.user.is_active:
            self._reject(process, GOOGLE_ERROR_ACCOUNT_INACTIVE)
        if not has_verified_primary_email(request.user):
            self._reject(process, GOOGLE_ERROR_EMAIL_VERIFICATION_REQUIRED)
        if not request.user.has_usable_password():
            self._reject(process, GOOGLE_ERROR_REAUTHENTICATION_UNAVAILABLE)
        if not did_recently_reauthenticate(request):
            self._reject(process, GOOGLE_ERROR_REAUTHENTICATION_REQUIRED)

    @staticmethod
    def _local_email_conflict(email, exclude_user=None):
        User = get_user_model()
        users = User.objects.filter(email__iexact=email)
        addresses = EmailAddress.objects.filter(email__iexact=email)
        if exclude_user is not None:
            users = users.exclude(pk=exclude_user.pk)
            addresses = addresses.exclude(user_id=exclude_user.pk)
        return users.exists() or addresses.exists()

    @staticmethod
    def _reject(process, error):
        raise ImmediateHttpResponse(google_error_redirect(process, error))
