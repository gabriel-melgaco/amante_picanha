from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase

from products.models import ImageAsset, Variant
from products.services import create_variant, record_movement
from products.tests.utils import ProductsAPITestCase


class ProductModelTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)

    def test_variant_starts_with_zero_stock(self):
        variant = self.make_variant(self.product)
        self.assertEqual(variant.stock_quantity, 0)
        self.assertIsNone(variant.base_price)

    def test_variant_base_price_is_nullable_positive_and_decimal(self):
        field = Variant._meta.get_field("base_price")
        self.assertTrue(field.null)
        self.assertEqual((field.max_digits, field.decimal_places), (12, 2))

        variant = Variant.objects.create(
            product=self.product,
            sku="PRICE-1",
            label="Com preço",
            base_price=Decimal("189.90"),
        )
        variant.refresh_from_db()
        self.assertEqual(variant.base_price, Decimal("189.90"))

        for invalid in (Decimal("0.00"), Decimal("-0.01")):
            with self.assertRaises(IntegrityError):
                with transaction.atomic():
                    Variant.objects.create(
                        product=self.product,
                        sku=f"BAD-{invalid}",
                        label="Inválida",
                        base_price=invalid,
                    )

    def test_negative_stock_is_rejected_by_the_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Variant.objects.create(
                    product=self.product,
                    sku="NEGATIVE",
                    label="Inválida",
                    stock_quantity=-1,
                )

    def test_sku_is_unique(self):
        self.make_variant(self.product, sku="SAME")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Variant.objects.create(
                    product=self.product,
                    sku="SAME",
                    label="Outra",
                )

    def test_movement_is_immutable(self):
        variant = self.make_variant(self.product)
        user = self.make_admin()
        movement, _ = record_movement(
            product_id=self.product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=3,
            reason="Carga inicial",
            operator=user,
            operation_id="11111111-1111-4111-8111-111111111111",
        )
        movement.reason = "alterado"
        with self.assertRaises(ValueError):
            movement.save()
        with self.assertRaises(ValueError):
            movement.delete()

    def test_image_asset_cannot_have_two_owners(self):
        variant = self.make_variant(self.product)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ImageAsset.objects.create(
                    operation_id="22222222-2222-4222-8222-222222222222",
                    product=self.product,
                    variant=variant,
                    storage_key="products/both.png",
                    content_type="image/png",
                    byte_size=10,
                    width=1,
                    height=1,
                    sha256="0" * 64,
                )
