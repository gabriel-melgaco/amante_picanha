import threading
from concurrent.futures import ThreadPoolExecutor

from django.db import close_old_connections
from django.test import TransactionTestCase

from categories.models import Category
from categories.services import (
    CategoryValidationError,
    SlugConflict,
    create_category,
    update_category,
)


class CategoryHierarchyConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.a = create_category(name="A", slug="race-a")
        self.b = create_category(name="B", slug="race-b")

    def _move(self, category_id, parent_id, barrier):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            update_category(category_id, {"parent": parent_id})
            return "ok"
        except CategoryValidationError:
            return "invalid"
        finally:
            close_old_connections()

    def test_opposite_moves_are_serialized_and_never_persist_a_cycle(self):
        barrier = threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._move, self.a.pk, self.b.pk, barrier),
                executor.submit(self._move, self.b.pk, self.a.pk, barrier),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), ["invalid", "ok"])

        a = Category.objects.get(pk=self.a.pk)
        b = Category.objects.get(pk=self.b.pk)
        self.assertFalse(
            a.parent_id == b.pk and b.parent_id == a.pk,
            "a reciprocal parent relation was persisted",
        )

        seen = set()
        current = a
        while current is not None:
            self.assertNotIn(current.pk, seen)
            seen.add(current.pk)
            current = (
                Category.objects.get(pk=current.parent_id)
                if current.parent_id is not None
                else None
            )

    def test_concurrent_duplicate_slug_has_one_winner(self):
        barrier = threading.Barrier(2)

        def create():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                create_category(name="Concorrente", slug="race-duplicate")
                return "ok"
            except SlugConflict:
                return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(create), executor.submit(create)]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(results), ["conflict", "ok"])
        self.assertEqual(
            Category.objects.filter(slug="race-duplicate").count(), 1
        )
