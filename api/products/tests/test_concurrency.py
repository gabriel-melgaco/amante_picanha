import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TransactionTestCase

from categories.services import create_category
from products.models import StockMovement, Variant
from products.services import (
    InsufficientStock,
    create_product,
    create_variant,
    record_movement,
)

User = get_user_model()


class StockConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "race-products@example.com", "StrongPass-123"
        )
        self.category = create_category(
            name="Corrida", slug="corrida-produtos"
        )
        self.product = create_product(
            name="Faca", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk, sku="RACE-1", label="9"
        )
        record_movement(
            product_id=self.product.pk,
            variant_id=self.variant.pk,
            movement_type="in",
            quantity=6,
            reason="Carga inicial",
            operator=self.user,
            operation_id=str(uuid.uuid4()),
        )

    def _withdraw(self, barrier, operation_id):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            record_movement(
                product_id=self.product.pk,
                variant_id=self.variant.pk,
                movement_type="out",
                quantity=4,
                reason="Retirada concorrente",
                operator=self.user,
                operation_id=operation_id,
            )
            return "ok"
        except InsufficientStock:
            return "insufficient"
        finally:
            close_old_connections()

    def test_two_withdrawals_cannot_consume_the_same_balance(self):
        barrier = threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._withdraw, barrier, str(uuid.uuid4())),
                executor.submit(self._withdraw, barrier, str(uuid.uuid4())),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), ["insufficient", "ok"])
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock_quantity, 2)
        self.assertEqual(
            StockMovement.objects.filter(variant=self.variant).count(), 2
        )

    def test_same_operation_id_creates_only_one_movement(self):
        operation_id = str(uuid.uuid4())
        barrier = threading.Barrier(2)

        def enter():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                _, created = record_movement(
                    product_id=self.product.pk,
                    variant_id=self.variant.pk,
                    movement_type="in",
                    quantity=3,
                    reason="Carga idempotente",
                    operator=self.user,
                    operation_id=operation_id,
                )
                return created
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(enter), executor.submit(enter)]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), [False, True])
        variant = Variant.objects.get(pk=self.variant.pk)
        self.assertEqual(variant.stock_quantity, 9)
        self.assertEqual(
            StockMovement.objects.filter(variant=self.variant).count(), 2
        )
        self.assertEqual(
            StockMovement.objects.filter(operation_id=operation_id).count(),
            1,
        )
