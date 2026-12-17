import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import psycopg
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import (
    DatabaseError,
    IntegrityError,
    close_old_connections,
    connection,
    transaction,
)
from django.test import TransactionTestCase, override_settings

from categories.services import create_category
from listings.kit_services import (
    create_kit_draft,
    publish_kit,
    update_kit_draft,
)
from listings.models import (
    Listing,
    ListingKitItem,
    ListingOperation,
    ListingVariant,
)
from listings.services import ListingConflict, ListingValidationError
from products.models import ImageAsset, Variant
from products.services import create_product, create_variant, update_variant

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


class KitConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.category = create_category(
            name="Facas", slug="facas-kits-corrida"
        )
        self.product = create_product(
            name="Faca Corrida", category=self.category.pk
        )
        self.other_product = create_product(
            name="Tábua Corrida", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="KIT-C-FACA",
            label="9 polegadas",
            base_price="100.00",
        )
        self.second_variant = create_variant(
            self.product.pk,
            sku="KIT-C-FACA-2",
            label="10 polegadas",
            base_price="120.00",
        )
        self.other_variant = create_variant(
            self.other_product.pk,
            sku="KIT-C-TABUA",
            label="Grande",
            base_price="80.00",
        )

    def make_kit(self, **overrides):
        values = {
            "title": "Kit Corrida",
            "description": "Base",
            "category_id": self.category.pk,
            "price": "199.90",
            "items": [
                {"variant": self.variant.pk, "quantity": 2},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        }
        values.update(overrides)
        return create_kit_draft(**values)

    def run_threads(self, first, second):
        barrier = threading.Barrier(2)

        def wrap(fn):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return fn()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(wrap, first),
                executor.submit(wrap, second),
            ]
            return [future.result(timeout=30) for future in futures]

    @staticmethod
    def _claim_connection_pid(meta):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                meta["pid"] = cursor.fetchone()[0]
        finally:
            meta["ready"].set()

    @classmethod
    def _update_contender(
        cls,
        kit_id,
        changes,
        expected_version,
        operation_id,
        outcome,
        meta,
    ):
        close_old_connections()
        try:
            cls._claim_connection_pid(meta)
            try:
                updated = update_kit_draft(
                    kit_id,
                    changes,
                    expected_version=expected_version,
                    operation_id=operation_id,
                )
                outcome["value"] = ("ok", updated.version)
            except ListingConflict as exc:
                outcome["value"] = ("conflict", exc.code)
        except BaseException as exc:  # pragma: no cover - surfaced by assertion
            outcome["error"] = exc
        finally:
            close_old_connections()

    @classmethod
    def _transaction_contender(cls, action, outcome, meta):
        close_old_connections()
        try:
            cls._claim_connection_pid(meta)
            try:
                with transaction.atomic():
                    action()
                outcome["value"] = "ok"
            except IntegrityError:
                outcome["value"] = "integrity_error"
            except DatabaseError as exc:
                outcome["value"] = "database_error"
                outcome["error"] = str(exc)
        except BaseException as exc:  # pragma: no cover - surfaced by assertion
            outcome["error"] = exc
        finally:
            close_old_connections()

    @staticmethod
    def _observer_connection():
        settings = connection.settings_dict
        return psycopg.connect(
            dbname=settings["NAME"],
            user=settings["USER"],
            password=settings["PASSWORD"],
            host=settings["HOST"],
            port=settings["PORT"],
            autocommit=True,
        )

    @staticmethod
    def _connection_pid():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            return cursor.fetchone()[0]

    @staticmethod
    def _lock_wait_snapshot(observer, pids):
        with observer.cursor() as cursor:
            cursor.execute(
                """
                SELECT wait_event, count(*)
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND wait_event_type = 'Lock'
                  AND pid = ANY(%s::integer[])
                GROUP BY wait_event
                """,
                [list(pids)],
            )
            return dict(cursor.fetchall())

    def _wait_for_lock_contention(
        self, observer, outcome, pids, timeout=5
    ):
        deadline = time.monotonic() + timeout
        observed = {}
        while time.monotonic() < deadline and not outcome:
            observed = self._lock_wait_snapshot(observer, pids)
            if observed:
                return observed
            time.sleep(0.01)
        return observed

    @staticmethod
    def _receipt_count_in_new_connection(operation):
        result = {}

        def query():
            close_old_connections()
            try:
                result["count"] = ListingOperation.objects.filter(
                    operation_id=operation
                ).count()
            except BaseException as exc:  # pragma: no cover - surfaced below
                result["error"] = exc
            finally:
                close_old_connections()

        worker = threading.Thread(target=query)
        worker.start()
        worker.join(timeout=5)
        if worker.is_alive():
            raise AssertionError("receipt visibility query timed out")
        if "error" in result:
            raise result["error"]
        return result["count"]

    def _run_parent_child_race(self, *, winner_action, contender_action):
        outcome = {}
        meta = {"ready": threading.Event()}
        observer = self._observer_connection()
        thread = None
        main_pid = self._connection_pid()
        try:
            with transaction.atomic():
                winner_action()
                thread = threading.Thread(
                    target=self._transaction_contender,
                    args=(contender_action, outcome, meta),
                )
                thread.start()
                self.assertTrue(
                    meta["ready"].wait(timeout=5),
                    "contender did not establish its connection",
                )
                self.assertIsNotNone(meta.get("pid"))
                observed = self._wait_for_lock_contention(
                    observer, outcome, [main_pid, meta["pid"]]
                )
                self.assertTrue(
                    observed,
                    "the second connection did not wait on the parent row lock; "
                    f"outcome={outcome!r}",
                )
                self.assertFalse(outcome)
                self.assertTrue(thread.is_alive())
        finally:
            if thread is not None:
                thread.join(timeout=10)
            observer.close()
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", outcome)
        self.assertEqual(outcome.get("value"), "integrity_error")

    def _assert_no_incompatible_children(self, listing):
        listing.refresh_from_db()
        if listing.kind == Listing.Kind.SINGLE:
            self.assertFalse(
                ListingKitItem.objects.filter(listing_id=listing.pk).exists()
            )
        else:
            self.assertEqual(listing.kind, Listing.Kind.KIT)
            self.assertFalse(
                ListingVariant.objects.filter(listing_id=listing.pk).exists()
            )

    def _insert_variant(self, listing_id):
        def action():
            ListingVariant.objects.bulk_create(
                [
                    ListingVariant(
                        listing_id=listing_id,
                        variant_id=self.variant.pk,
                    )
                ]
            )

        return action

    def _insert_kit_item(self, listing_id):
        def action():
            ListingKitItem.objects.bulk_create(
                [
                    ListingKitItem(
                        listing_id=listing_id,
                        variant_id=self.other_variant.pk,
                        quantity=1,
                    )
                ]
            )

        return action

    def _single_to_kit(self, listing_id):
        def action():
            Listing.objects.filter(pk=listing_id).update(
                kind=Listing.Kind.KIT,
                product=None,
                kit_title="Kit Convertido",
                kit_description="Base",
                kit_category_id=self.category.pk,
                kit_price=Decimal("199.90"),
            )

        return action

    def _kit_to_single(self, listing_id):
        def action():
            Listing.objects.filter(pk=listing_id).update(
                kind=Listing.Kind.SINGLE,
                product_id=self.product.pk,
                kit_title=None,
                kit_description=None,
                kit_category_id=None,
                kit_price=None,
            )

        return action

    def _make_empty_kit(self, slug):
        return Listing.objects.create(
            kind=Listing.Kind.KIT,
            product=None,
            slug=slug,
            kit_title="Kit Corrida",
            kit_description="Base",
            kit_category=self.category,
            kit_price=Decimal("199.90"),
        )

    def _attach_kit_photo(self, kit):
        asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            kit=kit,
            storage_key=default_storage.save(
                f"kits/{uuid.uuid4().hex}.png",
                ContentFile(b"concurrency-photo"),
            ),
            content_type="image/png",
            byte_size=17,
            width=1,
            height=1,
            sha256="e" * 64,
        )
        Listing.objects.filter(pk=kit.pk).update(image=asset)
        kit.refresh_from_db()
        return asset

    @classmethod
    def _publish_contender(cls, kit_id, operation_id, outcome, meta):
        close_old_connections()
        try:
            cls._claim_connection_pid(meta)
            try:
                updated = publish_kit(
                    kit_id, operation_id=operation_id
                )
                outcome["value"] = ("ok", updated.version)
            except ListingConflict as exc:
                outcome["value"] = ("conflict", exc.code)
        except BaseException as exc:  # pragma: no cover
            outcome["error"] = exc
        finally:
            close_old_connections()

    @unittest.skipUnless(
        connection.vendor == "postgresql", "requires PostgreSQL locks"
    )
    def test_update_operation_lock_blocks_contender_until_winner_commits(self):
        kit = self.make_kit()
        operation = str(uuid.uuid4())
        winner_changes = {"featured": True, "price": "249.90"}
        contender_changes = {"featured": False, "price": "299.90"}
        outcome = {}
        meta = {"ready": threading.Event()}
        observed = {}
        thread = None
        main_pid = self._connection_pid()
        observer = self._observer_connection()
        try:
            with transaction.atomic():
                winner = update_kit_draft(
                    kit.pk,
                    winner_changes,
                    expected_version=0,
                    operation_id=operation,
                )
                self.assertEqual(winner.version, 1)
                thread = threading.Thread(
                    target=self._update_contender,
                    args=(
                        kit.pk,
                        contender_changes,
                        0,
                        operation,
                        outcome,
                        meta,
                    ),
                )
                thread.start()
                self.assertTrue(meta["ready"].wait(timeout=5))
                self.assertIsNotNone(meta.get("pid"))
                observed = self._wait_for_lock_contention(
                    observer, outcome, [main_pid, meta["pid"]]
                )
                self.assertTrue(
                    observed,
                    "the second database connection never waited on a lock; "
                    f"outcome={outcome!r}",
                )
                self.assertIn("advisory", observed)
                self.assertFalse(outcome)
                self.assertTrue(thread.is_alive())
                self.assertEqual(
                    self._receipt_count_in_new_connection(operation), 0
                )
        finally:
            if thread is not None:
                thread.join(timeout=10)
            observer.close()
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", outcome)
        self.assertEqual(
            outcome.get("value"), ("conflict", "operation_conflict")
        )
        kit.refresh_from_db()
        self.assertEqual(kit.version, 1)
        self.assertTrue(kit.featured)
        self.assertEqual(kit.kit_price, Decimal("249.90"))
        self.assertEqual(
            ListingOperation.objects.filter(
                operation_id=operation
            ).count(),
            1,
        )
        self.assertEqual(
            sorted(kit.kit_items.values_list("variant_id", "quantity")),
            sorted(
                [
                    (self.variant.pk, 2),
                    (self.other_variant.pk, 1),
                ]
            ),
        )

    @override_settings(STORAGES=STORAGES)
    @unittest.skipUnless(
        connection.vendor == "postgresql", "requires PostgreSQL locks"
    )
    def test_concurrent_publish_actions_have_one_winner(self):
        kit = self.make_kit(title="Kit Concorrente Publicacao")
        self._attach_kit_photo(kit)
        first_operation = str(uuid.uuid4())
        second_operation = str(uuid.uuid4())
        outcome = {}
        meta = {"ready": threading.Event()}
        observer = self._observer_connection()
        thread = None
        main_pid = self._connection_pid()
        try:
            with transaction.atomic():
                published = publish_kit(
                    kit.pk, operation_id=first_operation
                )
                self.assertEqual(published.version, 1)
                self.assertEqual(published.state, Listing.State.PUBLISHED)
                thread = threading.Thread(
                    target=self._publish_contender,
                    args=(kit.pk, second_operation, outcome, meta),
                )
                thread.start()
                self.assertTrue(meta["ready"].wait(timeout=5))
                observed = self._wait_for_lock_contention(
                    observer, outcome, [main_pid, meta["pid"]]
                )
                self.assertTrue(
                    observed,
                    "the second publish action never waited on the row lock",
                )
                self.assertFalse(outcome)
                self.assertTrue(thread.is_alive())
        finally:
            if thread is not None:
                thread.join(timeout=10)
            observer.close()
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", outcome)
        self.assertEqual(
            outcome.get("value"),
            ("conflict", "listing_state_conflict"),
        )
        kit.refresh_from_db()
        self.assertEqual(kit.version, 1)
        self.assertEqual(kit.state, Listing.State.PUBLISHED)
        self.assertEqual(
            ListingOperation.objects.filter(
                listing_id=kit.pk, action="publish"
            ).count(),
            1,
        )
        self.assertFalse(
            ListingOperation.objects.filter(
                operation_id=second_operation
            ).exists()
        )

    @unittest.skipUnless(
        connection.vendor == "postgresql", "requires PostgreSQL locks"
    )
    def test_update_version_row_lock_blocks_stale_contender_until_commit(self):
        kit = self.make_kit()
        winner_operation = str(uuid.uuid4())
        contender_operation = str(uuid.uuid4())
        winner_changes = {"featured": True, "price": "249.90"}
        contender_changes = {"featured": False, "price": "299.90"}
        outcome = {}
        meta = {"ready": threading.Event()}
        observed = {}
        thread = None
        main_pid = self._connection_pid()
        observer = self._observer_connection()
        try:
            with transaction.atomic():
                winner = update_kit_draft(
                    kit.pk,
                    winner_changes,
                    expected_version=0,
                    operation_id=winner_operation,
                )
                self.assertEqual(winner.version, 1)
                thread = threading.Thread(
                    target=self._update_contender,
                    args=(
                        kit.pk,
                        contender_changes,
                        0,
                        contender_operation,
                        outcome,
                        meta,
                    ),
                )
                thread.start()
                self.assertTrue(meta["ready"].wait(timeout=5))
                self.assertIsNotNone(meta.get("pid"))
                observed = self._wait_for_lock_contention(
                    observer, outcome, [main_pid, meta["pid"]]
                )
                self.assertTrue(
                    observed,
                    "the stale editor never waited on the kit row lock; "
                    f"outcome={outcome!r}",
                )
                self.assertTrue(
                    any(
                        name in observed
                        for name in ("transactionid", "tuple", "advisory")
                    ),
                    observed,
                )
                self.assertFalse(outcome)
                self.assertTrue(thread.is_alive())
                self.assertEqual(
                    self._receipt_count_in_new_connection(
                        winner_operation
                    ),
                    0,
                )
        finally:
            if thread is not None:
                thread.join(timeout=10)
            observer.close()
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", outcome)
        self.assertEqual(
            outcome.get("value"),
            ("conflict", "listing_version_conflict"),
        )
        kit.refresh_from_db()
        self.assertEqual(kit.version, 1)
        self.assertTrue(kit.featured)
        self.assertEqual(kit.kit_price, Decimal("249.90"))
        self.assertEqual(
            ListingOperation.objects.filter(
                operation_id=winner_operation
            ).count(),
            1,
        )
        self.assertFalse(
            ListingOperation.objects.filter(
                operation_id=contender_operation
            ).exists()
        )
        self.assertEqual(
            sorted(kit.kit_items.values_list("variant_id", "quantity")),
            sorted(
                [
                    (self.variant.pk, 2),
                    (self.other_variant.pk, 1),
                ]
            ),
        )

    @unittest.skipUnless(
        connection.vendor == "postgresql", "requires PostgreSQL locks"
    )
    def test_single_to_kit_and_variant_race_both_commit_orders(self):
        parent_first = Listing.objects.create(
            product=self.product, slug="race-single-parent-first"
        )
        self._run_parent_child_race(
            winner_action=self._single_to_kit(parent_first.pk),
            contender_action=self._insert_variant(parent_first.pk),
        )
        parent_first.refresh_from_db()
        self.assertEqual(parent_first.kind, Listing.Kind.KIT)
        self.assertFalse(
            ListingVariant.objects.filter(
                listing_id=parent_first.pk
            ).exists()
        )
        self._assert_no_incompatible_children(parent_first)

        child_first = Listing.objects.create(
            product=self.product, slug="race-single-child-first"
        )
        self._run_parent_child_race(
            winner_action=self._insert_variant(child_first.pk),
            contender_action=self._single_to_kit(child_first.pk),
        )
        child_first.refresh_from_db()
        self.assertEqual(child_first.kind, Listing.Kind.SINGLE)
        self.assertEqual(
            ListingVariant.objects.filter(listing_id=child_first.pk).count(),
            1,
        )
        self._assert_no_incompatible_children(child_first)

    @unittest.skipUnless(
        connection.vendor == "postgresql", "requires PostgreSQL locks"
    )
    def test_kit_to_single_and_kit_item_race_both_commit_orders(self):
        parent_first = self._make_empty_kit("race-kit-parent-first")
        self._run_parent_child_race(
            winner_action=self._kit_to_single(parent_first.pk),
            contender_action=self._insert_kit_item(parent_first.pk),
        )
        parent_first.refresh_from_db()
        self.assertEqual(parent_first.kind, Listing.Kind.SINGLE)
        self.assertFalse(
            ListingKitItem.objects.filter(listing_id=parent_first.pk).exists()
        )
        self._assert_no_incompatible_children(parent_first)

        child_first = self._make_empty_kit("race-kit-child-first")
        self._run_parent_child_race(
            winner_action=self._insert_kit_item(child_first.pk),
            contender_action=self._kit_to_single(child_first.pk),
        )
        child_first.refresh_from_db()
        self.assertEqual(child_first.kind, Listing.Kind.KIT)
        self.assertEqual(
            ListingKitItem.objects.filter(listing_id=child_first.pk).count(),
            1,
        )
        self._assert_no_incompatible_children(child_first)

    def test_same_create_operation_yields_one_kit_and_receipt(self):
        operation = str(uuid.uuid4())

        def create():
            listing = create_kit_draft(
                title="Kit Idempotente",
                description="Base",
                category_id=self.category.pk,
                price="199.90",
                items=[
                    {"variant": self.variant.pk, "quantity": 2},
                    {"variant": self.other_variant.pk, "quantity": 1},
                ],
                operation_id=operation,
            )
            return listing.pk

        results = self.run_threads(create, create)
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(Listing.objects.filter(kind="kit").count(), 1)
        self.assertEqual(ListingKitItem.objects.count(), 2)
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(),
            1,
        )

    def test_same_create_operation_with_divergent_prices_has_one_winner(self):
        operation = str(uuid.uuid4())

        def create(price):
            try:
                listing = create_kit_draft(
                    title="Kit Divergente",
                    description="Base",
                    category_id=self.category.pk,
                    price=price,
                    items=[
                        {"variant": self.variant.pk, "quantity": 2},
                        {"variant": self.other_variant.pk, "quantity": 1},
                    ],
                    operation_id=operation,
                )
                return ("ok", listing.pk)
            except ListingConflict:
                return ("conflict", None)

        results = self.run_threads(
            lambda: create("199.90"), lambda: create("299.90")
        )
        self.assertEqual(
            sorted(result[0] for result in results),
            ["conflict", "ok"],
        )
        winner_id = next(
            result[1] for result in results if result[0] == "ok"
        )
        self.assertEqual(Listing.objects.count(), 1)
        kit = Listing.objects.get()
        self.assertEqual(kit.pk, winner_id)
        self.assertIn(kit.kit_price, (Decimal("199.90"), Decimal("299.90")))
        self.assertEqual(kit.kit_items.count(), 2)
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(),
            1,
        )

    def test_stale_kit_editors_keep_header_and_items_consistent(self):
        kit = self.make_kit()

        def edit(title, price, items):
            try:
                updated = update_kit_draft(
                    kit.pk,
                    {"title": title, "price": price, "items": items},
                    expected_version=0,
                )
                return ("ok", updated.kit_title)
            except ListingConflict as exc:
                return ("conflict", exc.code)

        first_items = [
            {"variant": self.second_variant.pk, "quantity": 3}
        ]
        second_items = [
            {"variant": self.other_variant.pk, "quantity": 4},
            {"variant": self.variant.pk, "quantity": 1},
        ]
        results = self.run_threads(
            lambda: edit("Kit A", "210.00", first_items),
            lambda: edit("Kit B", "220.00", second_items),
        )
        self.assertEqual(
            sorted(result[0] for result in results),
            ["conflict", "ok"],
        )
        kit.refresh_from_db()
        self.assertEqual(kit.version, 1)
        items = sorted(
            kit.kit_items.values_list("variant_id", "quantity")
        )
        if kit.kit_title == "Kit A":
            self.assertEqual(kit.kit_price, Decimal("210.00"))
            self.assertEqual(
                items, [(self.second_variant.pk, 3)]
            )
        else:
            self.assertEqual(kit.kit_title, "Kit B")
            self.assertEqual(kit.kit_price, Decimal("220.00"))
            self.assertEqual(
                items,
                sorted(
                    [
                        (self.other_variant.pk, 4),
                        (self.variant.pk, 1),
                    ]
                ),
            )
        self.assertEqual(
            ListingOperation.objects.filter(
                action="update"
            ).count(),
            0,
        )

    def test_same_update_operation_is_replayed_once_under_concurrency(self):
        kit = self.make_kit()
        operation = str(uuid.uuid4())

        def edit():
            listing = update_kit_draft(
                kit.pk,
                {"featured": True, "price": "249.90"},
                expected_version=0,
                operation_id=operation,
            )
            return listing.pk, listing.version

        results = self.run_threads(edit, edit)
        self.assertEqual(
            results, [(kit.pk, 1), (kit.pk, 1)]
        )
        kit.refresh_from_db()
        self.assertEqual(kit.version, 1)
        self.assertTrue(kit.featured)
        self.assertEqual(kit.kit_price, Decimal("249.90"))
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(),
            1,
        )

    def test_invalid_item_error_and_valid_edit_leave_no_partial_kit(self):
        kit = self.make_kit()
        invalid_operation = str(uuid.uuid4())

        def invalid():
            try:
                update_kit_draft(
                    kit.pk,
                    {
                        "title": "Inválido",
                        "price": "999.90",
                        "items": [
                            {"variant": 999999, "quantity": 1}
                        ],
                    },
                    expected_version=0,
                    operation_id=invalid_operation,
                )
                return "unexpected"
            except ListingValidationError:
                return "rejected"

        def valid():
            update_kit_draft(
                kit.pk,
                {
                    "title": "Válido",
                    "price": "249.90",
                    "items": [
                        {"variant": self.second_variant.pk, "quantity": 2}
                    ],
                },
                expected_version=0,
                operation_id=str(uuid.uuid4()),
            )
            return "ok"

        results = self.run_threads(invalid, valid)
        self.assertEqual(sorted(results), ["ok", "rejected"])
        kit.refresh_from_db()
        self.assertEqual(kit.kit_title, "Válido")
        self.assertEqual(kit.kit_price, Decimal("249.90"))
        self.assertEqual(kit.version, 1)
        self.assertEqual(
            list(kit.kit_items.values_list("variant_id", "quantity")),
            [(self.second_variant.pk, 2)],
        )
        self.assertFalse(
            ListingOperation.objects.filter(
                operation_id=invalid_operation
            ).exists()
        )

    def test_kit_edit_and_component_price_update_do_not_deadlock(self):
        kit = self.make_kit()

        def edit_kit():
            updated = update_kit_draft(
                kit.pk,
                {
                    "price": "250.00",
                    "featured": True,
                    "items": [
                        {"variant": self.variant.pk, "quantity": 3},
                        {"variant": self.other_variant.pk, "quantity": 1},
                    ],
                },
                expected_version=0,
            )
            return ("kit", updated.kit_price)

        def edit_component():
            update_variant(
                self.product.pk,
                self.variant.pk,
                {"base_price": "150.00"},
            )
            return ("variant", None)

        results = self.run_threads(edit_kit, edit_component)
        self.assertEqual(
            sorted(result[0] for result in results),
            ["kit", "variant"],
        )
        kit.refresh_from_db()
        variant = Variant.objects.get(pk=self.variant.pk)
        self.assertEqual(kit.kit_price, Decimal("250.00"))
        self.assertEqual(variant.base_price, Decimal("150.00"))
        self.assertEqual(
            kit.kit_items.get(variant=self.variant).quantity, 3
        )
