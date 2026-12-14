from django.test import override_settings

from products.models import Product
from products.tests.utils import ProductsAPITestCase


class ProductAuthorizationTests(ProductsAPITestCase):
    def test_anonymous_is_rejected(self):
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 401)
        self.assert_private(response)

    def test_common_client_is_rejected(self):
        self.make_admin(grant=False)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_staff_and_superuser_need_the_explicit_grant(self):
        self.make_admin("staff-products@example.com", grant=False, is_staff=True)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)

        self.make_admin(
            "root-products@example.com", grant=False, is_superuser=True
        )
        self.assertEqual(self.client.get(self.list_url).status_code, 403)

    def test_inactive_and_unverified_admins_are_rejected(self):
        self.make_admin("inactive-products@example.com", is_active=False)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 401)

        self.make_admin("unverified-products@example.com", verified=False)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )

    def test_revoked_grant_is_rejected_on_the_next_request(self):
        user = self.make_admin()
        self.assertEqual(self.client.get(self.list_url).status_code, 200)

        user.groups.clear()
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_writes_require_csrf(self):
        self.make_admin()
        response = self.client.post(
            self.list_url,
            data='{"name": "Sem CSRF", "category": 1}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

    def test_delete_and_put_are_method_not_allowed(self):
        self.make_admin()
        token = self.csrf_token()
        response = self.client.delete(self.list_url, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["code"], "method_not_allowed")

        response = self.put_json(
            self.list_url,
            {"name": "Nope", "category": 1},
            token=token,
        )
        self.assertEqual(response.status_code, 405)

    @override_settings(ACCOUNTS_API_ENABLED=False)
    def test_there_is_no_public_product_route(self):
        response = self.client.get("/api/produtos/")
        self.assertEqual(response.status_code, 404)


class ProductCrudTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.category = self.make_category()

    def payload(self, **overrides):
        data = {
            "name": "Faca Heineken",
            "description": "Cabo de madeira",
            "category": self.category.pk,
            "is_active": True,
        }
        data.update(overrides)
        return data

    def test_create_list_detail_and_patch(self):
        response = self.post_json(self.list_url, self.payload())
        self.assertEqual(response.status_code, 201)
        self.assert_private(response)
        product = response.json()["product"]
        self.assertEqual(product["name"], "Faca Heineken")
        self.assertEqual(product["category"]["id"], self.category.pk)
        self.assertEqual(product["variants"], [])
        self.assertTrue(product["category"]["effective_active"])

        listed = self.client.get(self.list_url)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["count"], 1)
        self.assertEqual(listed.json()["results"][0]["variant_count"], 0)

        detail = self.client.get(self.product_url(product["id"]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["product"]["name"], "Faca Heineken")

        patched = self.patch_json(
            self.product_url(product["id"]), {"name": "Faca 10"}
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["product"]["name"], "Faca 10")
        self.assertEqual(Product.objects.count(), 1)

    def test_search_filters_and_pagination(self):
        first = self.post_json(
            self.list_url, self.payload(name="Faca Alfa")
        ).json()["product"]
        second = self.post_json(
            self.list_url, self.payload(name="Faca Beta", is_active=False)
        ).json()["product"]
        self.make_variant(
            Product.objects.get(pk=second["id"]), sku="BETA-10", label="10"
        )
        self.make_variant(
            Product.objects.get(pk=second["id"]), sku="BETA-12", label="12"
        )

        search = self.client.get(f"{self.list_url}?q=beta-10")
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.json()["count"], 1)
        self.assertEqual(search.json()["results"][0]["id"], second["id"])
        self.assertEqual(search.json()["results"][0]["variant_count"], 2)

        active = self.client.get(f"{self.list_url}?is_active=true")
        self.assertEqual(active.json()["count"], 1)
        self.assertEqual(active.json()["results"][0]["id"], first["id"])

        page = self.client.get(f"{self.list_url}?page=2&page_size=1")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["count"], 2)
        self.assertEqual(page.json()["pages"], 2)
        self.assertEqual(len(page.json()["results"]), 1)

        category = self.client.get(
            f"{self.list_url}?category={self.category.pk}"
        )
        self.assertEqual(category.json()["count"], 2)

    def test_ordering_by_name_is_server_side_across_pages(self):
        for name in ("Faca A", "Faca B", "Faca C"):
            self.assertEqual(
                self.post_json(self.list_url, self.payload(name=name)).status_code,
                201,
            )

        def names(query):
            response = self.client.get(f"{self.list_url}?{query}")
            self.assertEqual(response.status_code, 200)
            return [item["name"] for item in response.json()["results"]]

        self.assertEqual(names("page_size=2"), ["Faca A", "Faca B"])
        self.assertEqual(names("page_size=2&page=2"), ["Faca C"])
        self.assertEqual(names("page_size=2&ordering=name"), ["Faca A", "Faca B"])
        self.assertEqual(names("page_size=2&ordering=-name"), ["Faca C", "Faca B"])
        self.assertEqual(names("page_size=2&ordering=-name&page=2"), ["Faca A"])

    def test_invalid_ordering_is_a_field_error(self):
        response = self.client.get(f"{self.list_url}?ordering=created")
        self.assertEqual(response.status_code, 400)
        self.assertIn("ordering", response.json()["fields"])

    def test_invalid_pagination_and_filters(self):
        self.assertEqual(
            self.client.get(f"{self.list_url}?page=0").status_code, 400
        )
        self.assertEqual(
            self.client.get(f"{self.list_url}?page_size=101").status_code, 400
        )
        self.assertEqual(
            self.client.get(f"{self.list_url}?is_active=maybe").status_code, 400
        )
        self.assertEqual(
            self.client.get(f"{self.list_url}?category=x").status_code, 400
        )
        self.assertEqual(
            self.client.get(f"{self.list_url}?q={'x' * 121}").status_code, 400
        )

    def test_validation_and_unknown_fields(self):
        response = self.post_json(
            self.list_url, {"name": "  ", "category": self.category.pk}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("name", response.json()["fields"])

        response = self.post_json(
            self.list_url, self.payload(stock_quantity=4)
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["fields"]["non_field_errors"],
            ["Campo desconhecido."],
        )

        response = self.post_json(self.list_url, self.payload(category=99999))
        self.assertEqual(response.status_code, 400)
        self.assertIn("category", response.json()["fields"])

    def test_json_body_limit_and_content_type(self):
        token = self.csrf_token()
        response = self.client.post(
            self.list_url,
            data="{}",
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 415)
        self.assertEqual(
            response.json()["code"], "unsupported_media_type"
        )

        with override_settings(PRODUCTS_API_MAX_BODY_BYTES=10):
            response = self.post_json(self.list_url, self.payload())
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["code"], "payload_too_large")

    def test_blocked_category_is_refused_for_new_products(self):
        root = self.make_category(name="Raiz", slug="raiz")
        child = self.make_category(
            name="Filha", slug="filha", parent=root.pk
        )
        root.is_active = False
        root.save(update_fields=["is_active"])

        response = self.post_json(
            self.list_url, self.payload(category=child.pk)
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("category", response.json()["fields"])

    def test_historical_product_can_be_edited_without_changing_category(self):
        product = self.post_json(self.list_url, self.payload()).json()["product"]
        self.category.is_active = False
        self.category.save(update_fields=["is_active"])

        response = self.patch_json(
            self.product_url(product["id"]), {"name": "Faca histórica"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            response.json()["product"]["category"]["effective_active"]
        )

    def test_not_found_and_methods(self):
        self.assertEqual(
            self.client.get(self.product_url(99999)).status_code, 404
        )
        self.assertEqual(
            self.patch_json(self.product_url(99999), {"name": "X"}).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                self.product_url(1),
                data="{}",
                content_type="application/json",
                HTTP_X_CSRFTOKEN=self.csrf_token(),
            ).status_code,
            405,
        )
