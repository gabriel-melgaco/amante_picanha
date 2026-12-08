import json

from .utils import APITestCase

LOGIN_URL = "/api/auth/browser/v1/auth/login"
SIGNUP_URL = "/api/auth/browser/v1/auth/signup"
RESET_URL = "/api/auth/browser/v1/auth/password/request"
EMAIL_URL = "/api/auth/browser/v1/account/email"


class RateLimitTests(APITestCase):
    def test_login_failed_limit_blocks_sixth_attempt(self):
        statuses = []
        last_code = None
        for _ in range(6):
            response = self.login("rate-login@example.com", password="wrong")
            statuses.append(response.status_code)
            if response.status_code == 400:
                errors = response.json().get("errors", [])
                if errors:
                    last_code = errors[0].get("code")

        self.assertEqual(statuses[:5], [400, 400, 400, 400, 400])
        self.assertEqual(statuses[5], 400)
        self.assertEqual(last_code, "too_many_login_attempts")
        self.assertIsNone(self.client.session.get("_auth_user_id"))

    def test_forwarded_for_header_does_not_bypass_ip_limit(self):
        statuses = []
        for index in range(11):
            token = self.csrf_token()
            response = self.client.post(
                LOGIN_URL,
                data=json.dumps(
                    {"email": f"xff-{index}@example.com", "password": "wrong"}
                ),
                content_type="application/json",
                HTTP_X_CSRFTOKEN=token,
                HTTP_X_FORWARDED_FOR=f"203.0.113.{index + 1}",
            )
            statuses.append(response.status_code)

        self.assertEqual(statuses[-1], 400)
        self.assertEqual(
            response.json()["errors"][0]["code"],
            "too_many_login_attempts",
        )

    def test_signup_limit_blocks_eleventh_attempt(self):
        statuses = []
        for index in range(11):
            response = self.signup(f"rate-signup-{index}@example.com")
            statuses.append(response.status_code)

        self.assertEqual(statuses[:10], [401] * 10)
        self.assertEqual(statuses[10], 429)

    def test_password_reset_limit_blocks_fourth_request(self):
        statuses = []
        for _ in range(4):
            response = self.post_json(
                RESET_URL,
                {"email": "rate-reset@example.com"},
            )
            statuses.append(response.status_code)

        self.assertEqual(statuses[:3], [200, 200, 200])
        self.assertEqual(statuses[3], 429)

    def test_resend_email_limit_returns_403_on_second_request(self):
        user = self.create_user("rate-resend@example.com", verified=True)
        self.client.force_login(user)

        first = self.put_json(EMAIL_URL, {"email": user.email})
        second = self.put_json(EMAIL_URL, {"email": user.email})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 403)
