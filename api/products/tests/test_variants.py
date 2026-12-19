import json
import uuid
from decimal import Decimal

from products.models import ImageAsset, StockMovement, Variant
from products.services import record_movement
from products.tests.utils import ProductsAPITestCase


class VariantApiTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.make_admin()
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

    def test_create_without_base_price_keeps_a_null_draft(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        variant = response.json()["variant"]
        self.assertIsNone(variant["base_price"])
        self.assertIsNone(Variant.objects.get(pk=variant["id"]).base_price)

    def test_create_edit_clear_and_serialize_base_price(self):
        created = self.create(sku="HEI-9", base_price="189.90")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["variant"]["base_price"], "189.90")
        variant_id = created.json()["variant"]["id"]
        variant = Variant.objects.get(pk=variant_id)
        self.assertEqual(variant.base_price, Decimal("189.90"))

        detail = self.client.get(
            self.variant_url(self.product.pk, variant_id)
        )
        self.assertEqual(detail.json()["variant"]["base_price"], "189.90")
        product_detail = self.client.get(self.product_url(self.product.pk))
        self.assertEqual(
            product_detail.json()["product"]["variants"][0]["base_price"],
            "189.90",
        )

        updated = self.patch_json(
            self.variant_url(self.product.pk, variant_id),
            {"base_price": "199.99"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["variant"]["base_price"], "199.99")

        preserved = self.patch_json(
            self.variant_url(self.product.pk, variant_id),
            {"label": "Novo rótulo"},
        )
        self.assertEqual(preserved.status_code, 200)
        self.assertEqual(preserved.json()["variant"]["base_price"], "199.99")

        cleared = self.patch_json(
            self.variant_url(self.product.pk, variant_id),
            {"base_price": None},
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertIsNone(cleared.json()["variant"]["base_price"])
        variant.refresh_from_db()
        self.assertIsNone(variant.base_price)

        maximum = self.patch_json(
            self.variant_url(self.product.pk, variant_id),
            {"base_price": "9999999999.99"},
        )
        self.assertEqual(maximum.status_code, 200)
        self.assertEqual(
            maximum.json()["variant"]["base_price"], "9999999999.99"
        )

    def test_multiple_variants_keep_independent_base_prices(self):
        first = self.create(
            sku="HEI-9", base_price="189.90"
        ).json()["variant"]
        second = self.create(
            sku="HEI-10", base_price="219.50"
        ).json()["variant"]
        draft = self.create(sku="HEI-12").json()["variant"]

        self.patch_json(
            self.variant_url(self.product.pk, first["id"]),
            {"base_price": "179.90"},
        )
        detail = self.client.get(self.product_url(self.product.pk))
        by_sku = {
            item["sku"]: item["base_price"]
            for item in detail.json()["product"]["variants"]
        }
        self.assertEqual(
            by_sku,
            {"HEI-9": "179.90", "HEI-10": "219.50", "HEI-12": None},
        )
        self.assertEqual(second["base_price"], "219.50")
        self.assertIsNone(draft["base_price"])

    def test_invalid_base_price_is_a_field_error(self):
        cases = (
            ("0", "maior que zero"),
            ("0.00", "maior que zero"),
            ("-0.01", "maior que zero"),
            ("-189.90", "maior que zero"),
            (0, "texto"),
            (189.9, "texto"),
            (True, "texto"),
            (False, "texto"),
            ([], "texto"),
            ({}, "texto"),
            (float("nan"), "texto"),
            (float("inf"), "texto"),
            ("NaN", "decimal"),
            ("Infinity", "decimal"),
            ("-Infinity", "decimal"),
            ("abc", "decimal"),
            ("", "decimal"),
            ("1,90", "decimal"),
            (" 189.90", "decimal"),
            ("189.90 ", "decimal"),
            ("+189.90", "decimal"),
            ("1e2", "decimal"),
            ("189.9", "decimal"),
            ("189.900", "casas"),
            ("10.123", "casas"),
            ("10000000000.00", "limite"),
            ("99999999999.99", "limite"),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                response = self.create(sku="INVALID", base_price=value)
                self.assertEqual(response.status_code, 400)
                messages = response.json()["fields"]["base_price"]
                self.assertTrue(
                    any(expected in message.lower() for message in messages),
                    messages,
                )
        self.assertEqual(Variant.objects.count(), 0)

        variant = self.create(sku="VALID", base_price="189.90").json()["variant"]
        for value, expected in cases:
            with self.subTest(patch=value):
                response = self.patch_json(
                    self.variant_url(self.product.pk, variant["id"]),
                    {"base_price": value},
                )
                self.assertEqual(response.status_code, 400)
                messages = response.json()["fields"]["base_price"]
                self.assertTrue(
                    any(expected in message.lower() for message in messages),
                    messages,
                )
        self.assertEqual(
            Variant.objects.get(pk=variant["id"]).base_price,
            Decimal("189.90"),
        )

    def test_base_price_edit_keeps_stock_and_image_untouched(self):
        variant = self.create(sku="HEI-9").json()["variant"]
        record_movement(
            product_id=self.product.pk,
            variant_id=variant["id"],
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.admin,
            operation_id=str(uuid.uuid4()),
        )
        asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            variant_id=variant["id"],
            storage_key="products/price-test.png",
            content_type="image/png",
            byte_size=10,
            width=1,
            height=1,
            sha256="3" * 64,
        )
        Variant.objects.filter(pk=variant["id"]).update(image=asset)

        response = self.patch_json(
            self.variant_url(self.product.pk, variant["id"]),
            {"base_price": "189.90"},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()["variant"]
        self.assertEqual(data["base_price"], "189.90")
        self.assertEqual(data["stock_quantity"], 5)
        self.assertEqual(data["image"]["id"], asset.pk)
        stored = Variant.objects.get(pk=variant["id"])
        self.assertEqual(stored.stock_quantity, 5)
        self.assertEqual(stored.image_id, asset.pk)
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant["id"]).count(), 1
        )

    def test_create_patch_clear_and_serialize_shipping_profile(self):
        response = self.create(
            sku="SHIP-9",
            shipping_weight_kg="1.250",
            shipping_length_cm="32.50",
            shipping_width_cm="12.40",
            shipping_height_cm="5.30",
        )
        self.assertEqual(response.status_code, 201)
        self.assert_private(response)
        variant = response.json()["variant"]
        self.assertEqual(variant["shipping_weight_kg"], "1.250")
        self.assertEqual(variant["shipping_length_cm"], "32.50")
        self.assertEqual(variant["shipping_width_cm"], "12.40")
        self.assertEqual(variant["shipping_height_cm"], "5.30")

        draft = self.create(sku="SHIP-DRAFT").json()["variant"]
        self.assertIsNone(draft["shipping_weight_kg"])
        self.assertIsNone(draft["shipping_length_cm"])
        self.assertIsNone(draft["shipping_width_cm"])
        self.assertIsNone(draft["shipping_height_cm"])

        url = self.variant_url(self.product.pk, variant["id"])
        updated = self.patch_json(
            url,
            {"shipping_width_cm": "13.00", "shipping_height_cm": None},
        )
        self.assertEqual(updated.status_code, 200)
        data = updated.json()["variant"]
        self.assertEqual(data["shipping_weight_kg"], "1.250")
        self.assertEqual(data["shipping_width_cm"], "13.00")
        self.assertIsNone(data["shipping_height_cm"])

        invalid = self.patch_json(url, {"shipping_weight_kg": "1,250"})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("shipping_weight_kg", invalid.json()["fields"])

        unknown = self.patch_json(url, {"shipping_volume_cm3": "10.00"})
        self.assertEqual(unknown.status_code, 400)
        self.assertIn("non_field_errors", unknown.json()["fields"])

        product_detail = self.client.get(self.product_url(self.product.pk))
        serialized = {
            item["sku"]: item
            for item in product_detail.json()["product"]["variants"]
        }["SHIP-9"]
        self.assertEqual(serialized["shipping_weight_kg"], "1.250")
        self.assertIsNone(serialized["shipping_height_cm"])

    def test_shipping_profile_edit_preserves_stock_image_and_base_price(self):
        variant = self.create(
            sku="HEI-9",
            base_price="189.90",
        ).json()["variant"]
        record_movement(
            product_id=self.product.pk,
            variant_id=variant["id"],
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.admin,
            operation_id=str(uuid.uuid4()),
        )
        asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            variant_id=variant["id"],
            storage_key="products/shipping-test.png",
            content_type="image/png",
            byte_size=10,
            width=1,
            height=1,
            sha256="4" * 64,
        )
        Variant.objects.filter(pk=variant["id"]).update(image=asset)

        response = self.patch_json(
            self.variant_url(self.product.pk, variant["id"]),
            {
                "shipping_weight_kg": "1.250",
                "shipping_length_cm": "32.50",
                "shipping_width_cm": "12.40",
                "shipping_height_cm": "5.30",
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()["variant"]
        self.assertEqual(data["base_price"], "189.90")
        self.assertEqual(data["stock_quantity"], 5)
        self.assertEqual(data["image"]["id"], asset.pk)
        self.assertEqual(data["shipping_weight_kg"], "1.250")
        self.assertEqual(
            StockMovement.objects.filter(variant_id=variant["id"]).count(),
            1,
        )

    def test_base_price_preserves_admin_authorization_csrf_and_scope(self):
        variant = self.create(sku="HEI-9", base_price="189.90").json()["variant"]
        url = self.variant_url(self.product.pk, variant["id"])

        response = self.client.patch(
            url,
            data=json.dumps({"base_price": "199.90"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

        self.client.logout()
        response = self.patch_json(url, {"base_price": "199.90"})
        self.assertEqual(response.status_code, 401)
        self.make_admin("common-price@example.com", grant=False)
        response = self.patch_json(url, {"base_price": "199.90"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

        self.make_admin("restored-price@example.com")
        response = self.patch_json(
            self.variant_url(self.other.pk, variant["id"]),
            {"base_price": "199.90"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "variant_not_found")
        self.assertEqual(
            Variant.objects.get(pk=variant["id"]).base_price,
            Decimal("189.90"),
        )
