from django.test import override_settings

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount

from .google_utils import (
    CONFIG_URL,
    GOOGLE_LINK_URL,
    GOOGLE_OVERRIDES,
    GOOGLE_PROVIDERS,
    GoogleAPITestCase,
)

PASSWORD = "StrongPass-123"


class GoogleEndpointTests(GoogleAPITestCase):
    def test_config_never_leaks_credentials(self):
        body = self.client.get(CONFIG_URL).content.decode()
        self.assertNotIn("client", body)
        self.assertNotIn("secret", body)
        self.assertNotIn("example.test", body)

    @override_settings(
        **{
            **GOOGLE_OVERRIDES,
            "SOCIALACCOUNT_PROVIDERS": {
                "google": {
                    **GOOGLE_PROVIDERS["google"],
                    "APP": {"client_id": "only-id", "secret": ""},
                }
            },
        }
    )
    def test_incomplete_google_configuration_is_reported_disabled(self):
        response = self.client.get(CONFIG_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"google_oauth_enabled": False})

        link = self.client.get(GOOGLE_LINK_URL)
        self.assertEqual(link.status_code, 503)
        self.assertEqual(link.json()["code"], "google_oauth_disabled")

    def test_link_endpoint_requires_verified_active_user_and_returns_state(self):
        self.assertEqual(self.client.get(GOOGLE_LINK_URL).status_code, 401)

        pending = self.create_user("pending@example.com", PASSWORD, verified=False)
        self.client.force_login(pending)
        self.assertEqual(self.client.get(GOOGLE_LINK_URL).status_code, 403)

        user = self.make_verified_user()
        self.client.force_login(user)
        body = self.client.get(GOOGLE_LINK_URL).json()
        self.assertEqual(
            body,
            {"linked": False, "can_connect": True, "reauthenticated": False},
        )

        EmailAddress.objects.filter(user=user, primary=True).update(verified=False)
        self.assertEqual(self.client.get(GOOGLE_LINK_URL).status_code, 403)

    def test_linked_user_cannot_reconnect_or_disconnect(self):
        user = self.make_verified_user()
        SocialAccount.objects.create(
            user=user,
            provider="google",
            uid="google-sub-1",
            extra_data={"email": "google@example.com"},
        )
        self.client.force_login(user)

        body = self.client.get(GOOGLE_LINK_URL).json()
        self.assertEqual(
            body,
            {"linked": True, "can_connect": False, "reauthenticated": False},
        )
        response = self.client.delete("/api/auth/browser/v1/account/providers")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(SocialAccount.objects.filter(user=user).exists())

    def test_google_link_endpoint_is_get_only(self):
        user = self.make_verified_user()
        self.client.force_login(user)
        token = self.csrf_token()
        response = self.client.post(
            GOOGLE_LINK_URL,
            data="{}",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 405)

    def test_config_and_link_are_no_store(self):
        config = self.client.get(CONFIG_URL)
        self.assert_no_store(config)
        user = self.make_verified_user()
        self.client.force_login(user)
        link = self.client.get(GOOGLE_LINK_URL)
        self.assert_no_store(link)
