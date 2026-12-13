import json

from accounts.tests.utils import APITestCase


class CategoriesAPITestCase(APITestCase):
    public_url = "/api/categories/"
    management_url = "/api/management/categories/"

    def category_url(self, category_id):
        return f"{self.management_url}{category_id}/"

    def patch_json(self, path, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.patch(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def assert_private(self, response):
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])

    def make_admin(
        self,
        email="admin-categories@example.com",
        *,
        verified=True,
        grant=True,
        is_active=True,
        is_staff=False,
        is_superuser=False,
    ):
        user = self.create_user(
            email,
            verified=verified,
            is_active=is_active,
            is_staff=is_staff,
            is_superuser=is_superuser,
        )
        if grant:
            self.grant_admin(user)
        self.client.force_login(user)
        return user
