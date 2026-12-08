import json

from django.test import Client

from accounts.models import User

from .utils import APITestCase

SESSION_URL = "/api/auth/browser/v1/auth/session"
SIGNUP_URL = "/api/auth/browser/v1/auth/signup"
LOGIN_URL = "/api/auth/browser/v1/auth/login"


class CsrfTests(APITestCase):
    def test_csrf_endpoint_sets_cookie_and_returns_usable_token(self):
        response = self.client.get("/api/accounts/csrf/")

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json()["csrfToken"], str)
        self.assertIn("csrftoken", response.cookies)
        self.assertNotIn("sessionid", response.cookies)
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])

        token = response.json()["csrfToken"]
        login = self.post_json(
            LOGIN_URL,
            {"email": "nobody@example.com", "password": "wrong"},
            token=token,
        )
        self.assertEqual(login.status_code, 400)
        self.assertNotEqual(login.status_code, 403)

    def test_missing_invalid_and_untrusted_origin_are_rejected(self):
        client = Client(enforce_csrf_checks=True)
        payload = json.dumps(
            {"email": "csrf@example.com", "password": "StrongPass-123"}
        )

        missing = client.post(
            SIGNUP_URL,
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(missing.status_code, 403)
        self.assertFalse(User.objects.filter(email="csrf@example.com").exists())

        invalid = client.post(
            SIGNUP_URL,
            data=payload,
            content_type="application/json",
            HTTP_X_CSRFTOKEN="invalid",
        )
        self.assertEqual(invalid.status_code, 403)
        self.assertFalse(User.objects.filter(email="csrf@example.com").exists())

        token = client.get("/api/accounts/csrf/").json()["csrfToken"]
        evil = client.post(
            SIGNUP_URL,
            data=payload,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="https://evil.example",
        )
        self.assertEqual(evil.status_code, 403)
        self.assertFalse(User.objects.filter(email="csrf@example.com").exists())

        token = client.get("/api/accounts/csrf/").json()["csrfToken"]
        same_origin = client.post(
            SIGNUP_URL,
            data=json.dumps(
                {"email": "same-origin@example.com", "password": "StrongPass-123"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(same_origin.status_code, 401)
        self.assertTrue(User.objects.filter(email="same-origin@example.com").exists())


class NativeSessionTests(APITestCase):
    def test_pending_signup_and_unverified_login_are_not_authenticated(self):
        signup = self.signup("Pending@Example.COM")
        self.assertEqual(signup.status_code, 401)
        signup_body = signup.json()
        self.assertFalse(signup_body["meta"]["is_authenticated"])
        self.assertIn(
            {"id": "verify_email", "is_pending": True},
            signup_body["data"]["flows"],
        )
        self.assertNotIn("session_token", signup_body.get("meta", {}))

        user = User.objects.get(email="pending@example.com")
        self.assertTrue(user.is_active)
        pending_key = self.client.session.session_key
        self.assertIsNotNone(pending_key)
        self.assertIsNone(self.client.session.get("_auth_user_id"))

        login = self.login("pending@example.com")
        self.assertEqual(login.status_code, 401)
        self.assertFalse(login.json()["meta"]["is_authenticated"])
        self.assertIsNone(self.client.session.get("_auth_user_id"))
        self.assertNotIn("session_token", login.json().get("meta", {}))

    def test_verified_login_rotates_session_and_returns_no_token(self):
        self.signup("Rotating@Example.COM")
        pending_key = self.client.session.session_key
        user = User.objects.get(email="rotating@example.com")
        self.mark_email_verified(user)

        login = self.login("ROTATING@example.com")
        self.assertEqual(login.status_code, 200)
        body = login.json()
        self.assertTrue(body["meta"]["is_authenticated"])
        self.assertNotIn("session_token", body["meta"])
        self.assertEqual(body["data"]["user"]["email"], "rotating@example.com")
        self.assertNotIn("password", body["data"]["user"])
        self.assertNotEqual(self.client.session.session_key, pending_key)
        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(user.pk),
        )
        self.assertIn("sessionid", login.cookies)
        self.assertTrue(login.cookies["sessionid"]["httponly"])

        session = self.client.get(SESSION_URL)
        self.assertEqual(session.status_code, 200)
        self.assertEqual(session.json()["status"], 200)
        self.assertTrue(session.json()["meta"]["is_authenticated"])
        self.assertNotIn("session_token", session.json()["meta"])

    def test_wrong_and_unknown_login_are_indistinguishable(self):
        self.create_user("known@example.com", verified=True)

        wrong = self.login("known@example.com", password="wrong")
        unknown = self.login("unknown@example.com", password="wrong")

        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(wrong.json(), unknown.json())
        self.assertEqual(wrong.json()["errors"][0]["code"], "email_password_mismatch")
        self.assertIsNone(self.client.session.get("_auth_user_id"))

    def test_inactive_login_is_rejected_without_session(self):
        self.create_user("inactive-login@example.com", verified=True, is_active=False)

        response = self.login("inactive-login@example.com")

        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()["meta"]["is_authenticated"])
        self.assertIsNone(self.client.session.get("_auth_user_id"))

    def test_login_rotates_csrf_token(self):
        self.signup("csrf-rotation@example.com")
        user = User.objects.get(email="csrf-rotation@example.com")
        self.mark_email_verified(user)
        old_token = self.csrf_token()
        login = self.login("csrf-rotation@example.com", token=old_token)
        self.assertEqual(login.status_code, 200)

        stale_logout = self.client.delete(
            SESSION_URL,
            HTTP_X_CSRFTOKEN=old_token,
        )
        self.assertEqual(stale_logout.status_code, 403)
        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(user.pk),
        )

        fresh_token = self.csrf_token()
        fresh_logout = self.client.delete(
            SESSION_URL,
            HTTP_X_CSRFTOKEN=fresh_token,
        )
        self.assertEqual(fresh_logout.status_code, 401)

    def test_logout_requires_csrf_and_clears_session(self):
        user = self.create_user("logout@example.com", verified=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(SESSION_URL).status_code, 200)

        missing_csrf = self.client.delete(SESSION_URL)
        self.assertEqual(missing_csrf.status_code, 403)
        self.assertEqual(self.client.get(SESSION_URL).status_code, 200)

        token = self.csrf_token()
        logout = self.client.delete(SESSION_URL, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(logout.status_code, 401)
        self.assertFalse(logout.json()["meta"]["is_authenticated"])
        self.assertIsNone(self.client.session.get("_auth_user_id"))
        self.assertEqual(self.client.get(SESSION_URL).status_code, 401)

    def test_get_session_is_idempotent_and_does_not_logout(self):
        user = self.create_user("stay@example.com", verified=True)
        self.client.force_login(user)

        first = self.client.get(SESSION_URL)
        second = self.client.get(SESSION_URL)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            self.client.session.get("_auth_user_id"),
            str(user.pk),
        )

    def test_unverified_force_login_never_reaches_protected_endpoints(self):
        user = self.create_user("forced@example.com", verified=False)
        self.client.force_login(user)

        me = self.client.get("/api/accounts/me/")
        admin = self.client.get("/api/accounts/admin/access/")

        self.assertEqual(me.status_code, 403)
        self.assertEqual(me.json()["code"], "email_verification_required")
        self.assertEqual(admin.status_code, 403)
        self.assertEqual(admin.json()["code"], "email_verification_required")
