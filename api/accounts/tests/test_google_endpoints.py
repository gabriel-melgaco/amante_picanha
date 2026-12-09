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
            {"linked": False, "can_connect": True, "prompt_required": True, "reauthenticated": False},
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
            {"linked": True, "can_connect": False, "prompt_required": False, "reauthenticated": False},
        )
        response = self.client.delete("/api/auth/browser/v1/account/providers")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(SocialAccount.objects.filter(user=user).exists())

    def test_prompt_is_marked_seen_with_csrf_and_persists(self):
        user = self.make_verified_user()
        self.client.force_login(user)
        self.assertTrue(self.client.get(GOOGLE_LINK_URL).json()["prompt_required"])

        token = self.csrf_token()
        response = self.client.post(GOOGLE_LINK_URL, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["prompt_required"])
        user.refresh_from_db()
        self.assertTrue(user.google_link_prompt_seen)
        self.assertFalse(self.client.get(GOOGLE_LINK_URL).json()["prompt_required"])

    def test_prompt_post_without_csrf_does_not_mark_seen(self):
        user = self.make_verified_user()
        self.client.force_login(user)
        response = self.client.post(GOOGLE_LINK_URL)
        self.assertEqual(response.status_code, 403)
        user.refresh_from_db()
        self.assertFalse(user.google_link_prompt_seen)

    def test_non_gmail_local_account_is_not_eligible(self):
        user = self.create_user("person@example.com", PASSWORD, verified=True)
        self.client.force_login(user)
        self.assertEqual(
            self.client.get(GOOGLE_LINK_URL).json(),
            {
                "linked": False,
                "can_connect": False,
                "prompt_required": False,
                "reauthenticated": False,
            },
        )

    def test_config_and_link_are_no_store(self):
        config = self.client.get(CONFIG_URL)
        self.assert_no_store(config)
        user = self.make_verified_user()
        self.client.force_login(user)
        link = self.client.get(GOOGLE_LINK_URL)
        self.assert_no_store(link)
