from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.test import override_settings

from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from .utils import APITestCase

PROVIDER_REDIRECT = "/api/auth/browser/v1/auth/provider/redirect"
GOOGLE_CALLBACK = "/api/auth/google/callback/"
CONFIG_URL = "/api/accounts/config/"
GOOGLE_LINK_URL = "/api/accounts/google/"
REAUTH_URL = "/api/auth/browser/v1/auth/reauthenticate"
ME_URL = "/api/accounts/me/"

GOOGLE_CLIENT_ID = "test-google-client-id"
GOOGLE_CLIENT_SECRET = "test-google-client-secret"
GOOGLE_CALLBACK_URL = "https://api.example.test/api/auth/google/callback/"
FRONTEND_BASE_URL = "https://app.example.test"

GOOGLE_PROVIDERS = {
    "google": {
        "APP": {
            "client_id": GOOGLE_CLIENT_ID,
            "secret": GOOGLE_CLIENT_SECRET,
        },
        "SCOPE": ["openid", "profile", "email"],
        "AUTH_PARAMS": {"access_type": "online", "prompt": "select_account"},
        "OAUTH_PKCE_ENABLED": True,
        "VERIFIED_EMAIL": False,
        "EMAIL_AUTHENTICATION": False,
        "provider_class": "accounts.social.GoogleProvider",
    }
}

GOOGLE_OVERRIDES = dict(
    ACCOUNTS_API_ENABLED=True,
    GOOGLE_OAUTH_ENABLED=True,
    GOOGLE_OAUTH_CLIENT_ID=GOOGLE_CLIENT_ID,
    GOOGLE_OAUTH_CLIENT_SECRET=GOOGLE_CLIENT_SECRET,
    GOOGLE_OAUTH_CALLBACK_URL=GOOGLE_CALLBACK_URL,
    ACCOUNTS_FRONTEND_BASE_URL=FRONTEND_BASE_URL,
    ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1", "api.example.test", "app.example.test"],
    SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS,
    SOCIALACCOUNT_EMAIL_AUTHENTICATION=False,
    SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT=False,
    SOCIALACCOUNT_LOGIN_ON_GET=False,
    SOCIALACCOUNT_STORE_TOKENS=False,
)

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUBLIC_KEY = _PRIVATE_KEY.public_key()
_NAME = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "allauth-google-test")])
_CERTIFICATE = (
    x509.CertificateBuilder()
    .subject_name(_NAME)
    .issuer_name(_NAME)
    .public_key(_PUBLIC_KEY)
    .serial_number(x509.random_serial_number())
    .not_valid_before(datetime.now(dt_timezone.utc) - timedelta(minutes=5))
    .not_valid_after(datetime.now(dt_timezone.utc) + timedelta(days=1))
    .sign(_PRIVATE_KEY, hashes.SHA256())
)
KEY_ID = base64.urlsafe_b64encode(_CERTIFICATE.fingerprint(hashes.SHA256())).decode()[:12]
CERT_PEM = _CERTIFICATE.public_bytes(serialization.Encoding.PEM).decode()
PRIVATE_PEM = _PRIVATE_KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()
ALT_PRIVATE_PEM = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    .decode()
)


class FakeResponse:
    def __init__(self, body, status_code=200, content_type="application/json"):
        self._body = body
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        self.text = json.dumps(body) if content_type == "application/json" else str(body)
        self.content = self.text.encode()

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(f"unexpected Google status {self.status_code}")


class FakeGoogleBoundary:
    """Mock only Google's HTTP endpoints; JWT validation stays real."""

    def __init__(self):
        self.token_status = 200
        self.token_body = None
        self.token_exception = None
        self.include_id_token = True
        self.claims = {}
        self.userinfo = None
        self.algorithm = "RS256"
        self.signing_key = PRIVATE_PEM
        self.token_requests = []
        self.cert_requests = []

    def id_token(self, claims):
        now = int(time.time())
        payload = {
            "iss": "https://accounts.google.com",
            "aud": GOOGLE_CLIENT_ID,
            "sub": "google-sub-1",
            "email": "google@example.com",
            "email_verified": True,
            "given_name": "Google",
            "family_name": "User",
            "iat": now,
            "exp": now + 300,
        }
        payload.update(claims)
        return jwt.encode(
            payload,
            self.signing_key,
            algorithm=self.algorithm,
            headers={"kid": KEY_ID},
        )

    def response_for_token(self):
        if self.token_body is not None:
            return FakeResponse(self.token_body, status_code=self.token_status)
        body = {
            "access_token": "google-access-token",
            "expires_in": 3600,
            "token_type": "Bearer",
        }
        if self.include_id_token:
            body["id_token"] = self.id_token(self.claims)
        return FakeResponse(body, status_code=self.token_status)

    def request(self, method, url, params=None, data=None, headers=None, auth=None):
        self.token_requests.append(
            {"method": method, "url": url, "params": params, "data": data}
        )
        if self.token_exception:
            raise self.token_exception
        return self.response_for_token()

    def get(self, url):
        self.cert_requests.append(url)
        if url == "https://www.googleapis.com/oauth2/v1/certs":
            return FakeResponse({KEY_ID: CERT_PEM})
        if url == "https://www.googleapis.com/oauth2/v2/userinfo":
            return FakeResponse(
                self.userinfo
                or {
                    "id": "google-sub-1",
                    "email": "google@example.com",
                    "verified_email": True,
                    "given_name": "Google",
                    "family_name": "User",
                }
            )
        raise AssertionError(f"unexpected Google URL: {url}")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@override_settings(**GOOGLE_OVERRIDES)
class GoogleAPITestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.google = FakeGoogleBoundary()
        self.session_patch = patch.object(
            DefaultSocialAccountAdapter,
            "get_requests_session",
            return_value=self.google,
        )
        self.session_patch.start()
        self.addCleanup(self.session_patch.stop)

    def start_google(self, process="login", callback_url=None, client=None):
        client = client or self.client
        token = client.get(self.csrf_url).json()["csrfToken"]
        response = client.post(
            PROVIDER_REDIRECT,
            data={
                "provider": "google",
                "process": process,
                "callback_url": callback_url
                or f"/account/google/return/{process}",
                "csrfmiddlewaretoken": token,
            },
        )
        self.assertEqual(response.status_code, 302, response.content)
        location = response["Location"]
        query = parse_qs(urlparse(location).query)
        self.assertIn("state", query)
        return location, query

    def google_callback(self, state, code="test-code", client=None):
        client = client or self.client
        return client.get(
            GOOGLE_CALLBACK,
            {"code": code, "state": state},
        )

    def login_with_google(self, *, email="google@example.com", sub="google-sub-1", **claims):
        claims = {"email": email, "sub": sub, **claims}
        self.google.claims = claims
        _, query = self.start_google("login")
        return self.google_callback(query["state"][0])

    def make_verified_user(self, email="gmail.user@gmail.com", password="StrongPass-123"):
        return self.create_user(email, password, verified=True)
