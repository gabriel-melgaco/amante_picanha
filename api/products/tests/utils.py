import json

from accounts.tests.utils import APITestCase
from categories.services import create_category
from products.services import create_product, create_variant


class ProductsAPITestCase(APITestCase):
    list_url = "/api/management/products/"

    def product_url(self, product_id):
        return f"{self.list_url}{product_id}/"

    def variants_url(self, product_id):
        return f"{self.product_url(product_id)}variants/"

    def variant_url(self, product_id, variant_id):
        return f"{self.variants_url(product_id)}{variant_id}/"

    def movements_url(self, product_id, variant_id):
        return f"{self.variant_url(product_id, variant_id)}movements/"

    def image_url(self, product_id):
        return f"{self.product_url(product_id)}image/"

    def variant_image_url(self, product_id, variant_id):
        return f"{self.variant_url(product_id, variant_id)}image/"

    def make_admin(
        self,
        email="admin-products@example.com",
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

    def make_category(self, name="Categoria de produtos", slug="categoria-produtos", **kwargs):
        return create_category(name=name, slug=slug, **kwargs)

    def make_product(self, category=None, name="Faca", **kwargs):
        category = category or self.make_category()
        return create_product(name=name, category=category.pk, **kwargs)

    def make_variant(self, product, sku="SKU-1", label="9 polegadas", **kwargs):
        return create_variant(
            product.pk, sku=sku, label=label, **kwargs
        )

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
