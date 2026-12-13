import uuid

from products.models import StockMovement
from products.tests.utils import ProductsAPITestCase


class StockApiTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.variant = self.make_variant(
            self.product, sku="HEI-9", label="9"
        )
        self.other_product = self.make_product(
            category=self.category, name="Outro"
        )
        self.other_variant = self.make_variant(
            self.other_product, sku="OUT-1", label="Outro"
        )

    def move(self, payload):
        return self.post_json(
            self.movements_url(self.product.pk, self.variant.pk), payload
        )

    def test_initial_balance_is_zero(self):
        response = self.client.get(
            self.variant_url(self.product.pk, self.variant.pk)
        )
        self.assertEqual(response.json()["variant"]["stock_quantity"], 0)

    def test_entry_exit_and_adjustment(self):
        entry = self.move(
            {
                "type": "in",
                "quantity": 10,
                "reason": "Compra",
                "operation_id": str(uuid.uuid4()),
            }
        )
        self.assertEqual(entry.status_code, 201)
        movement = entry.json()["movement"]
        self.assertEqual(movement["previous_balance"], 0)
        self.assertEqual(movement["delta"], 10)
        self.assertEqual(movement["resulting_balance"], 10)
        self.assertEqual(movement["operator"]["email"], self.user.email)
        self.assertFalse(entry.json()["replayed"])

        exit_response = self.move(
            {
                "type": "out",
                "quantity": 3,
                "reason": "Venda",
                "operation_id": str(uuid.uuid4()),
            }
        )
        self.assertEqual(exit_response.status_code, 201)
        self.assertEqual(exit_response.json()["movement"]["delta"], -3)

        adjustment = self.move(
            {
                "type": "adjust",
                "target_balance": 4,
                "reason": "Contagem",
                "operation_id": str(uuid.uuid4()),
            }
        )
        self.assertEqual(adjustment.status_code, 201)
        data = adjustment.json()["movement"]
        self.assertEqual(data["previous_balance"], 7)
        self.assertEqual(data["delta"], -3)
        self.assertEqual(data["resulting_balance"], 4)

        variant = self.client.get(
            self.variant_url(self.product.pk, self.variant.pk)
        ).json()["variant"]
        self.assertEqual(variant["stock_quantity"], 4)

    def test_insufficient_stock_is_a_conflict(self):
        self.move(
            {
                "type": "in",
                "quantity": 2,
                "reason": "Compra",
                "operation_id": str(uuid.uuid4()),
            }
        )
        response = self.move(
            {
                "type": "out",
                "quantity": 3,
                "reason": "Venda",
                "operation_id": str(uuid.uuid4()),
            }
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "insufficient_stock")
        self.assertEqual(response.json()["available_balance"], 2)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_non_string_type_is_a_validation_error(self):
        self.client.raise_request_exception = False
        for invalid_type in ([], {}):
            response = self.move(
                {
                    "type": invalid_type,
                    "quantity": 1,
                    "reason": "X",
                    "operation_id": str(uuid.uuid4()),
                }
            )
            self.assertEqual(response.status_code, 400, invalid_type)
            self.assertIn("type", response.json()["fields"])
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_validation(self):
        for payload in (
            {"type": "out", "quantity": 0, "reason": "X",
             "operation_id": str(uuid.uuid4())},
            {"type": "out", "quantity": 1, "reason": "   ",
             "operation_id": str(uuid.uuid4())},
            {"type": "unknown", "quantity": 1, "reason": "X",
             "operation_id": str(uuid.uuid4())},
            {"type": "in", "quantity": 1, "reason": "X",
             "operation_id": "not-a-uuid"},
            {"type": "in", "quantity": 1, "reason": "X"},
        ):
            response = self.move(payload)
            self.assertEqual(response.status_code, 400, payload)

    def test_ledger_is_paginated_and_read_only(self):
        for quantity in (1, 2, 3):
            self.move(
                {
                    "type": "in",
                    "quantity": quantity,
                    "reason": f"Carga {quantity}",
                    "operation_id": str(uuid.uuid4()),
                }
            )
        response = self.client.get(
            f"{self.movements_url(self.product.pk, self.variant.pk)}?page=1&page_size=2"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 3)
        self.assertEqual(response.json()["pages"], 2)
        self.assertEqual(len(response.json()["results"]), 2)

        token = self.csrf_token()
        self.assertEqual(
            self.client.delete(
                self.movements_url(self.product.pk, self.variant.pk),
                HTTP_X_CSRFTOKEN=token,
            ).status_code,
            405,
        )

    def test_operation_is_replayed(self):
        operation_id = str(uuid.uuid4())
        payload = {
            "type": "in",
            "quantity": 5,
            "reason": "Compra",
            "operation_id": operation_id,
        }
        first = self.move(payload)
        second = self.move(payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["replayed"])
        self.assertEqual(
            first.json()["movement"]["id"],
            second.json()["movement"]["id"],
        )
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_operation_reuse_with_other_data_is_a_conflict(self):
        operation_id = str(uuid.uuid4())
        self.move(
            {
                "type": "in",
                "quantity": 5,
                "reason": "Compra",
                "operation_id": operation_id,
            }
        )
        response = self.move(
            {
                "type": "in",
                "quantity": 6,
                "reason": "Compra",
                "operation_id": operation_id,
            }
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "operation_conflict")
        self.assertEqual(StockMovement.objects.count(), 1)
        variant = self.client.get(
            self.variant_url(self.product.pk, self.variant.pk)
        ).json()["variant"]
        self.assertEqual(variant["stock_quantity"], 5)

    def test_timeout_retry_does_not_duplicate_an_exit(self):
        self.move(
            {
                "type": "in",
                "quantity": 10,
                "reason": "Compra",
                "operation_id": str(uuid.uuid4()),
            }
        )
        operation_id = str(uuid.uuid4())
        payload = {
            "type": "out",
            "quantity": 3,
            "reason": "Venda",
            "operation_id": operation_id,
        }
        first = self.move(payload)
        retry = self.move(payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(retry.status_code, 200)
        self.assertTrue(retry.json()["replayed"])
        self.assertEqual(
            first.json()["movement"]["id"],
            retry.json()["movement"]["id"],
        )
        self.assertEqual(StockMovement.objects.count(), 2)
        variant = self.client.get(
            self.variant_url(self.product.pk, self.variant.pk)
        ).json()["variant"]
        self.assertEqual(variant["stock_quantity"], 7)

    def test_conflict_after_timeout_does_not_duplicate_or_apply_new_data(self):
        self.move(
            {
                "type": "in",
                "quantity": 10,
                "reason": "Compra",
                "operation_id": str(uuid.uuid4()),
            }
        )
        operation_id = str(uuid.uuid4())
        self.move(
            {
                "type": "out",
                "quantity": 3,
                "reason": "Venda",
                "operation_id": operation_id,
            }
        )
        response = self.move(
            {
                "type": "out",
                "quantity": 4,
                "reason": "Venda",
                "operation_id": operation_id,
            }
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "operation_conflict")
        self.assertEqual(StockMovement.objects.count(), 2)
        variant = self.client.get(
            self.variant_url(self.product.pk, self.variant.pk)
        ).json()["variant"]
        self.assertEqual(variant["stock_quantity"], 7)

    def test_variant_from_another_product_is_not_found(self):
        response = self.post_json(
            self.movements_url(self.other_product.pk, self.variant.pk),
            {
                "type": "in",
                "quantity": 1,
                "reason": "X",
                "operation_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(response.status_code, 404)

    def test_writes_require_csrf(self):
        response = self.client.post(
            self.movements_url(self.product.pk, self.variant.pk),
            data='{"type":"in","quantity":1,"reason":"X"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
