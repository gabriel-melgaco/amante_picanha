import uuid

from django.test import TestCase

from categories.services import create_category
from decimal import Decimal

from products.models import StockMovement
from products.services import (
    InsufficientStock,
    OperationConflict,
    ProductValidationError,
    SkuConflict,
    create_product,
    create_variant,
    normalize_sku,
    record_movement,
    update_product,
    update_variant,
)
from products.tests.utils import ProductsAPITestCase


class ProductServiceTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.category = self.make_category()
        self.user = self.make_admin()

    def test_create_product_trims_text_and_defaults_to_active(self):
        product = create_product(
            name="  Faca Heineken  ",
            description="  Cabo de madeira  ",
            category=self.category.pk,
        )
        self.assertEqual(product.name, "Faca Heineken")
        self.assertEqual(product.description, "Cabo de madeira")
        self.assertTrue(product.is_active)
        self.assertEqual(product.category_id, self.category.pk)

    def test_new_product_requires_an_available_category(self):
        root = create_category(name="Bloqueada", slug="bloqueada")
        create_category(
            name="Filha",
            slug="filha",
            parent=root.pk,
            is_active=True,
        )
        root.is_active = False
        root.save(update_fields=["is_active"])

        with self.assertRaises(ProductValidationError):
            create_product(name="Faca", category=root.pk)

    def test_historical_product_keeps_a_blocked_category(self):
        root = create_category(name="Raiz", slug="raiz")
        child = create_category(name="Filha", slug="filha", parent=root.pk)
        product = create_product(name="Faca", category=child.pk)
        root.is_active = False
        root.save(update_fields=["is_active"])

        updated = update_product(product.pk, {"name": "Faca nova"})
        self.assertEqual(updated.category_id, child.pk)

    def test_changing_to_a_blocked_category_is_refused(self):
        available = self.category
        root = create_category(name="Outra raiz", slug="outra-raiz")
        blocked = create_category(
            name="Outra filha", slug="outra-filha", parent=root.pk
        )
        product = create_product(name="Faca", category=available.pk)
        root.is_active = False
        root.save(update_fields=["is_active"])

        with self.assertRaises(ProductValidationError):
            update_product(product.pk, {"category": blocked.pk})

    def test_unknown_product_fields_are_refused(self):
        product = create_product(name="Faca", category=self.category.pk)
        with self.assertRaises(ProductValidationError):
            update_product(product.pk, {"stock_quantity": 4})

    def test_variant_normalizes_sku_and_starts_at_zero(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(
            product.pk,
            sku="  ab 12 / c  ",
            label="9 polegadas",
            attributes={"aco": "carbono", "cabo": "madeira"},
        )
        self.assertEqual(variant.sku, "AB12/C")
        self.assertEqual(variant.stock_quantity, 0)
        self.assertEqual(
            variant.attributes, {"aco": "carbono", "cabo": "madeira"}
        )

    def test_sku_rejects_accents_and_symbols(self):
        with self.assertRaises(ProductValidationError):
            normalize_sku("faca-ç")

    def test_variant_base_price_create_omit_edit_and_clear(self):
        product = create_product(name="Faca", category=self.category.pk)
        draft = create_variant(product.pk, sku="DRAFT-1", label="Rascunho")
        self.assertIsNone(draft.base_price)

        priced = create_variant(
            product.pk,
            sku="PRICE-1",
            label="Com preço",
            base_price="189.90",
        )
        self.assertEqual(priced.base_price, Decimal("189.90"))

        updated = update_variant(
            product.pk, priced.pk, {"base_price": "199.99"}
        )
        self.assertEqual(updated.base_price, Decimal("199.99"))
        self.assertEqual(
            update_variant(product.pk, priced.pk, {"label": "Novo rótulo"})
            .base_price,
            Decimal("199.99"),
        )
        cleared = update_variant(product.pk, priced.pk, {"base_price": None})
        self.assertIsNone(cleared.base_price)
        cleared.refresh_from_db()
        self.assertIsNone(cleared.base_price)

    def test_variant_base_price_invalid_values_are_refused_by_service(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        for invalid in (
            "0.00",
            "-1.00",
            "10.123",
            "10000000000.00",
            "1,90",
            189.9,
            True,
            "NaN",
        ):
            with self.assertRaises(ProductValidationError) as caught:
                update_variant(product.pk, variant.pk, {"base_price": invalid})
            self.assertIn("base_price", caught.exception.fields)
        variant.refresh_from_db()
        self.assertIsNone(variant.base_price)

    def test_variant_shipping_profile_create_update_clear_and_preserve(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(
            product.pk,
            sku="SHIP-1",
            label="9 polegadas",
            base_price="189.90",
            shipping_weight_kg="1.250",
            shipping_length_cm="32.50",
            shipping_width_cm="12.40",
            shipping_height_cm="5.30",
        )
        self.assertEqual(variant.shipping_weight_kg, Decimal("1.250"))
        self.assertEqual(variant.shipping_length_cm, Decimal("32.50"))
        self.assertEqual(variant.shipping_width_cm, Decimal("12.40"))
        self.assertEqual(variant.shipping_height_cm, Decimal("5.30"))
        self.assertIsNotNone(variant.shipping_profile_updated_at)
        record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=4,
            reason="Carga",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        variant.refresh_from_db()
        first_updated = variant.shipping_profile_updated_at

        updated = update_variant(
            product.pk,
            variant.pk,
            {
                "shipping_width_cm": "13.00",
                "shipping_height_cm": None,
            },
        )
        self.assertEqual(updated.base_price, Decimal("189.90"))
        self.assertEqual(updated.stock_quantity, 4)
        self.assertEqual(updated.shipping_weight_kg, Decimal("1.250"))
        self.assertEqual(updated.shipping_width_cm, Decimal("13.00"))
        self.assertIsNone(updated.shipping_height_cm)
        self.assertIsNotNone(updated.shipping_profile_updated_at)
        self.assertGreaterEqual(
            updated.shipping_profile_updated_at,
            first_updated,
        )

        incomplete = create_variant(
            product.pk,
            sku="SHIP-2",
            label="10 polegadas",
            shipping_weight_kg="0.900",
        )
        self.assertEqual(incomplete.shipping_weight_kg, Decimal("0.900"))
        self.assertIsNone(incomplete.shipping_length_cm)
        self.assertIsNone(incomplete.shipping_width_cm)
        self.assertIsNone(incomplete.shipping_height_cm)

        for invalid in ("1,250", "1.2", True, 1.25, "0.000", "100000.000"):
            with self.assertRaises(ProductValidationError) as caught:
                update_variant(
                    product.pk,
                    variant.pk,
                    {"shipping_weight_kg": invalid},
                )
            self.assertIn("shipping_weight_kg", caught.exception.fields)
        variant.refresh_from_db()
        self.assertEqual(variant.shipping_weight_kg, Decimal("1.250"))
        self.assertEqual(variant.base_price, Decimal("189.90"))
        self.assertEqual(variant.stock_quantity, 4)

    def test_price_edit_does_not_change_stock_or_create_movement(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        entry, _ = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        update_variant(product.pk, variant.pk, {"base_price": "189.90"})
        variant.refresh_from_db()
        self.assertEqual(variant.stock_quantity, 5)
        self.assertEqual(variant.base_price, Decimal("189.90"))
        self.assertEqual(
            list(StockMovement.objects.filter(variant=variant)), [entry]
        )

    def test_inactive_variant_keeps_its_sku_unavailable(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        update_variant(product.pk, variant.pk, {"is_active": False})

        with self.assertRaises(SkuConflict):
            create_variant(product.pk, sku=" sku-1 ", label="10")

    def test_two_variants_have_independent_balances(self):
        product = create_product(name="Faca", category=self.category.pk)
        first = create_variant(product.pk, sku="SKU-9", label="9")
        second = create_variant(product.pk, sku="SKU-10", label="10")

        record_movement(
            product_id=product.pk,
            variant_id=first.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.stock_quantity, 5)
        self.assertEqual(second.stock_quantity, 0)

    def test_stock_flow_keeps_previous_and_resulting_balances(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")

        entry, created = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=10,
            reason="Compra",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        self.assertTrue(created)
        self.assertEqual((entry.previous_balance, entry.delta, entry.resulting_balance), (0, 10, 10))

        exit_movement, _ = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="out",
            quantity=3,
            reason="Venda",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        self.assertEqual((exit_movement.previous_balance, exit_movement.delta, exit_movement.resulting_balance), (10, -3, 7))

        adjustment, _ = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="adjust",
            target_balance=4,
            reason="Contagem",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        self.assertEqual((adjustment.previous_balance, adjustment.delta, adjustment.resulting_balance), (7, -3, 4))
        variant.refresh_from_db()
        self.assertEqual(variant.stock_quantity, 4)

        ledger = list(StockMovement.objects.filter(variant=variant))
        self.assertEqual(sum(item.delta for item in ledger), variant.stock_quantity)

    def test_out_above_balance_is_refused_and_writes_nothing(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=2,
            reason="Carga",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )

        with self.assertRaises(InsufficientStock):
            record_movement(
                product_id=product.pk,
                variant_id=variant.pk,
                movement_type="out",
                quantity=3,
                reason="Venda",
                operator=self.user,
                operation_id=str(uuid.uuid4()),
            )
        variant.refresh_from_db()
        self.assertEqual(variant.stock_quantity, 2)
        self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 1)

    def test_invalid_quantity_and_reason_are_refused(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        with self.assertRaises(ProductValidationError):
            record_movement(
                product_id=product.pk,
                variant_id=variant.pk,
                movement_type="in",
                quantity=0,
                reason="Carga",
                operator=self.user,
                operation_id=str(uuid.uuid4()),
            )
        with self.assertRaises(ProductValidationError):
            record_movement(
                product_id=product.pk,
                variant_id=variant.pk,
                movement_type="in",
                quantity=1,
                reason="   ",
                operator=self.user,
                operation_id=str(uuid.uuid4()),
            )

    def test_same_operation_is_replayed_without_a_second_movement(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        operation_id = str(uuid.uuid4())
        first, created = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=operation_id,
        )
        self.assertTrue(created)

        second, created = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=operation_id,
        )
        self.assertFalse(created)
        self.assertEqual(first.pk, second.pk)
        variant.refresh_from_db()
        self.assertEqual(variant.stock_quantity, 5)
        self.assertEqual(StockMovement.objects.filter(variant=variant).count(), 1)

    def test_same_operation_with_different_data_is_a_conflict(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        operation_id = str(uuid.uuid4())
        record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=operation_id,
        )
        with self.assertRaises(OperationConflict):
            record_movement(
                product_id=product.pk,
                variant_id=variant.pk,
                movement_type="in",
                quantity=6,
                reason="Carga",
                operator=self.user,
                operation_id=operation_id,
            )

    def test_adjustment_to_the_same_balance_is_refused(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        with self.assertRaises(ProductValidationError):
            record_movement(
                product_id=product.pk,
                variant_id=variant.pk,
                movement_type="adjust",
                target_balance=5,
                reason="Contagem",
                operator=self.user,
                operation_id=str(uuid.uuid4()),
            )

    def test_non_string_movement_type_is_refused(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        for invalid_type in ([], {}):
            with self.assertRaises(ProductValidationError):
                record_movement(
                    product_id=product.pk,
                    variant_id=variant.pk,
                    movement_type=invalid_type,
                    quantity=1,
                    reason="Carga",
                    operator=self.user,
                    operation_id=str(uuid.uuid4()),
                )
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_reversal_is_a_new_audited_movement(self):
        product = create_product(name="Faca", category=self.category.pk)
        variant = create_variant(product.pk, sku="SKU-1", label="9")
        record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=5,
            reason="Carga",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="out",
            quantity=2,
            reason="Venda",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        reversal, _ = record_movement(
            product_id=product.pk,
            variant_id=variant.pk,
            movement_type="in",
            quantity=2,
            reason="Estorno da venda",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )
        variant.refresh_from_db()
        self.assertEqual(variant.stock_quantity, 5)
        self.assertEqual(reversal.previous_balance, 3)
        self.assertEqual(reversal.resulting_balance, 5)
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 3
        )
        self.assertTrue(
            StockMovement.objects.filter(
                variant=variant, movement_type="out"
            ).exists()
        )
