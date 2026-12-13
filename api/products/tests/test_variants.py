from products.models import Variant
from products.tests.utils import ProductsAPITestCase


class VariantApiTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.other = self.make_product(category=self.category, name="Outro")

    def create(self, product=None, **overrides):
        payload = {
            "sku": "HEI-9",
            "label": "9 polegadas",
            "attributes": {"aco": "carbono"},
            "is_active": True,
        }
        payload.update(overrides)
        product = product or self.product
        return self.post_json(self.variants_url(product.pk), payload)

    def test_create_normalizes_sku_and_starts_at_zero(self):
        response = self.create(sku="  hei 9 / c  ")
        self.assertEqual(response.status_code, 201)
        self.assert_private(response)
        variant = response.json()["variant"]
        self.assertEqual(variant["sku"], "HEI9/C")
        self.assertEqual(variant["stock_quantity"], 0)
        self.assertEqual(variant["attributes"], {"aco": "carbono"})
        self.assertEqual(variant["product_id"], self.product.pk)

    def test_duplicate_sku_is_a_conflict(self):
        self.assertEqual(self.create().status_code, 201)
        response = self.create(sku="hei-9", label="10")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "sku_conflict")
        self.assertIn("sku", response.json()["fields"])

    def test_inactive_variant_keeps_the_sku_taken(self):
        created = self.create().json()["variant"]
        response = self.patch_json(
            self.variant_url(self.product.pk, created["id"]),
            {"is_active": False},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.create(sku="HEI-9").status_code, 409)

    def test_two_variants_are_listed_independently(self):
        first = self.create(sku="HEI-9", label="9").json()["variant"]
        second = self.create(sku="HEI-10", label="10").json()["variant"]
        self.assertNotEqual(first["id"], second["id"])

        detail = self.client.get(self.product_url(self.product.pk))
        variants = detail.json()["product"]["variants"]
        self.assertEqual([item["sku"] for item in variants], ["HEI-10", "HEI-9"])
        self.assertEqual(
            [item["stock_quantity"] for item in variants], [0, 0]
        )

    def test_patch_label_attributes_and_sku(self):
        variant = self.create().json()["variant"]
        response = self.patch_json(
            self.variant_url(self.product.pk, variant["id"]),
            {
                "sku": "novo-sku",
                "label": "10 polegadas",
                "attributes": {"aco": "inox"},
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()["variant"]
        self.assertEqual(data["sku"], "NOVO-SKU")
        self.assertEqual(data["label"], "10 polegadas")
        self.assertEqual(data["attributes"], {"aco": "inox"})

    def test_cross_product_variant_is_not_found(self):
        variant = self.create().json()["variant"]
        response = self.client.get(
            self.variant_url(self.other.pk, variant["id"])
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "variant_not_found")

        response = self.patch_json(
            self.variant_url(self.other.pk, variant["id"]),
            {"label": "X"},
        )
        self.assertEqual(response.status_code, 404)

    def test_stock_cannot_be_written_through_the_variant_crud(self):
        variant = self.create().json()["variant"]
        response = self.patch_json(
            self.variant_url(self.product.pk, variant["id"]),
            {"stock_quantity": 9},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["fields"]["non_field_errors"],
            ["Campo desconhecido."],
        )

    def test_invalid_attributes_and_empty_patch(self):
        response = self.create(attributes={"aco": 1})
        self.assertEqual(response.status_code, 400)
        self.assertIn("attributes", response.json()["fields"])

        variant = self.create(sku="OK-1").json()["variant"]
        response = self.patch_json(
            self.variant_url(self.product.pk, variant["id"]), {}
        )
        self.assertEqual(response.status_code, 400)

    def test_product_not_found(self):
        response = self.post_json(
            self.variants_url(99999),
            {"sku": "X", "label": "X"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "product_not_found")

    def test_writes_require_csrf(self):
        response = self.client.post(
            self.variants_url(self.product.pk),
            data='{"sku": "X", "label": "X"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
        self.assertEqual(Variant.objects.count(), 0)
