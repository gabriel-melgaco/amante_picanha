import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from categories.services import create_category
from listings.kit_services import (
    create_kit_draft,
    ensure_kit_publishable,
    update_kit_draft,
)
from listings.models import (
    Listing,
    ListingKitItem,
    ListingOperation,
    ListingVariant,
)
from listings.services import (
    ListingConflict,
    ListingNotFound,
    ListingValidationError,
    create_listing,
    delete_listing,
    end_listing,
    pause_listing,
    publish_listing,
    republish_listing,
    resume_listing,
    update_listing,
)
from products.services import (
    create_product,
    create_variant,
    update_variant,
)


class KitServiceTests(TestCase):
    def setUp(self):
        self.category = create_category(
            name="Facas", slug="facas-kits-servico"
        )
        self.product = create_product(
            name="Faca Kit", category=self.category.pk
        )
        self.other_product = create_product(
            name="Tábua Kit", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="KIT-S-FACA",
            label="9 polegadas",
            base_price="100.00",
        )
        self.second_variant = create_variant(
            self.product.pk,
            sku="KIT-S-FACA-2",
            label="10 polegadas",
            base_price="120.00",
        )
        self.other_variant = create_variant(
            self.other_product.pk,
            sku="KIT-S-TABUA",
            label="Grande",
            base_price="80.00",
        )

    def draft(self, **overrides):
        values = {
            "title": "Kit Churrasco",
            "description": "Faca e tábua",
            "category_id": self.category.pk,
            "price": "199.90",
            "items": [
                {"variant": self.variant.pk, "quantity": 2},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        }
        values.update(overrides)
        return create_kit_draft(**values)

    def patch(self, listing, changes, **extra):
        return update_kit_draft(
            listing.pk,
            changes,
            expected_version=extra.pop(
                "expected_version", listing.version
            ),
            **extra,
        )

    def test_create_draft_with_two_products_fixed_quantities_and_manual_price(self):
        kit = self.draft()
        kit.refresh_from_db()
        self.assertEqual(kit.kind, Listing.Kind.KIT)
        self.assertIsNone(kit.product_id)
        self.assertEqual(kit.state, Listing.State.DRAFT)
        self.assertEqual(kit.kit_title, "Kit Churrasco")
        self.assertEqual(kit.kit_description, "Faca e tábua")
        self.assertEqual(kit.kit_category_id, self.category.pk)
        self.assertEqual(kit.kit_price, Decimal("199.90"))
        self.assertEqual(kit.slug, "kit-churrasco")
        self.assertEqual(kit.version, 0)
        items = list(kit.kit_items.select_related("variant"))
        self.assertEqual(
            [(item.variant_id, item.quantity) for item in items],
            [(self.variant.pk, 2), (self.other_variant.pk, 1)],
        )

    def test_incomplete_composition_is_allowed_in_drafts(self):
        empty = self.draft(items=[])
        single = self.draft(
            title="Kit uma peça",
            items=[{"variant": self.variant.pk, "quantity": 1}],
        )
        self.assertEqual(empty.kit_items.count(), 0)
        self.assertEqual(single.kit_items.count(), 1)

    def test_changing_component_base_price_does_not_change_kit_price(self):
        kit = self.draft()
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "250.00"}
        )
        kit.refresh_from_db()
        self.assertEqual(kit.kit_price, Decimal("199.90"))

    def test_duplicate_sku_and_invalid_items_are_rejected_atomically(self):
        invalid_items = [
            (
                "duplicate",
                [
                    {"variant": self.variant.pk, "quantity": 1},
                    {"variant": self.variant.pk, "quantity": 2},
                ],
            ),
            (
                "zero",
                [{"variant": self.variant.pk, "quantity": 0}],
            ),
            (
                "negative",
                [{"variant": self.variant.pk, "quantity": -1}],
            ),
            (
                "bool",
                [{"variant": self.variant.pk, "quantity": True}],
            ),
            (
                "fraction",
                [{"variant": self.variant.pk, "quantity": 1.5}],
            ),
            (
                "text",
                [{"variant": self.variant.pk, "quantity": "1"}],
            ),
            (
                "missing_quantity",
                [{"variant": self.variant.pk}],
            ),
            (
                "missing_variant",
                [{"quantity": 1}],
            ),
            (
                "bad_variant",
                [{"variant": "1", "quantity": 1}],
            ),
            (
                "bool_variant",
                [{"variant": True, "quantity": 1}],
            ),
            (
                "zero_variant",
                [{"variant": 0, "quantity": 1}],
            ),
            (
                "unknown_variant",
                [{"variant": 999999, "quantity": 1}],
            ),
            (
                "unknown_field",
                [
                    {
                        "variant": self.variant.pk,
                        "quantity": 1,
                        "sku": "HACK",
                    }
                ],
            ),
            (
                "not_object",
                ["item"],
            ),
            (
                "excessive",
                [
                    {"variant": self.variant.pk, "quantity": 1}
                    for _ in range(201)
                ],
            ),
        ]
        for label, items in invalid_items:
            with self.subTest(label=label):
                with self.assertRaises(ListingValidationError) as caught:
                    self.draft(items=items)
                self.assertIn("items", caught.exception.fields)
        self.assertEqual(Listing.objects.count(), 0)
        self.assertEqual(ListingKitItem.objects.count(), 0)
        self.assertEqual(ListingOperation.objects.count(), 0)

    def test_invalid_price_identity_and_category_are_rejected(self):
        for price in (
            None,
            "0.00",
            "-10.00",
            "+10.00",
            "10",
            "10.0",
            "10.000",
            "10000000000.00",
            10,
            10.5,
            True,
            "abc",
        ):
            with self.subTest(price=price):
                with self.assertRaises(ListingValidationError) as caught:
                    self.draft(price=price)
                self.assertIn("price", caught.exception.fields)

        for title in (None, "", "   ", "x" * 121):
            with self.subTest(title=title):
                with self.assertRaises(ListingValidationError) as caught:
                    self.draft(title=title)
                self.assertIn("title", caught.exception.fields)

        with self.assertRaises(ListingValidationError) as caught:
            self.draft(category_id=999999)
        self.assertIn("category", caught.exception.fields)

        inactive = create_category(
            name="Inativa",
            slug="facas-kits-inativa",
            is_active=False,
        )
        with self.assertRaises(ListingValidationError) as caught:
            self.draft(category_id=inactive.pk)
        self.assertIn("category", caught.exception.fields)

        with self.assertRaises(ListingValidationError) as caught:
            self.draft(description=None)
        self.assertIn("description", caught.exception.fields)

        self.assertEqual(Listing.objects.count(), 0)
        self.assertEqual(ListingKitItem.objects.count(), 0)

    def test_slug_is_stable_and_avoids_single_listing_collisions(self):
        same_name = create_product(
            name="Kit Churrasco", category=self.category.pk
        )
        same_variant = create_variant(
            same_name.pk,
            sku="KIT-S-SLUG",
            label="Única",
            base_price="10.00",
        )
        single = create_listing(
            product_id=same_name.pk,
            variants=[{"variant": same_variant.pk}],
        )
        self.assertEqual(single.slug, "kit-churrasco")

        kit = self.draft()
        self.assertEqual(kit.slug, "kit-churrasco-2")
        updated = self.patch(kit, {"title": "Outro título"})
        self.assertEqual(updated.slug, "kit-churrasco-2")
        second_kit = self.draft(title="Outro título")
        self.assertEqual(second_kit.slug, "outro-titulo")

    def test_update_revises_version_fields_and_composition(self):
        kit = self.draft()
        start = timezone.now() + timedelta(days=1)
        end = start + timedelta(days=5)
        updated = self.patch(
            kit,
            {
                "title": "Kit Atualizado",
                "description": "Nova descrição",
                "price": "249.90",
                "items": [
                    {"variant": self.second_variant.pk, "quantity": 3}
                ],
                "featured": True,
                "sort_order": 4,
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
            },
        )
        self.assertEqual(updated.version, 1)
        self.assertEqual(updated.kit_title, "Kit Atualizado")
        self.assertEqual(updated.kit_description, "Nova descrição")
        self.assertEqual(updated.kit_price, Decimal("249.90"))
        self.assertTrue(updated.featured)
        self.assertEqual(updated.sort_order, 4)
        items = list(updated.kit_items.all())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].variant_id, self.second_variant.pk)
        self.assertEqual(items[0].quantity, 3)
        self.assertEqual(updated.slug, "kit-churrasco")

        second = create_category(name="Outra", slug="outra-kit")
        updated = self.patch(
            updated, {"category": second.pk, "items": []}
        )
        self.assertEqual(updated.kit_category_id, second.pk)
        self.assertEqual(updated.kit_items.count(), 0)
        self.assertEqual(updated.version, 2)

    def test_update_rejects_stale_version_and_non_draft_kits(self):
        kit = self.draft()
        self.patch(kit, {"featured": True})
        with self.assertRaises(ListingConflict) as caught:
            self.patch(
                kit,
                {"featured": False},
                expected_version=0,
            )
        self.assertEqual(caught.exception.code, "listing_version_conflict")
        kit.refresh_from_db()
        self.assertTrue(kit.featured)
        self.assertEqual(kit.version, 1)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=kit.pk).update(
                    state=Listing.State.PUBLISHED
                )
        kit.refresh_from_db()
        self.assertEqual(kit.state, Listing.State.DRAFT)
        self.assertEqual(kit.version, 1)

    def test_update_rejects_identity_changes_unknown_fields_and_bad_items(self):
        kit = self.draft()
        valid_items = [
            {"variant": self.variant.pk, "quantity": 2},
            {"variant": self.other_variant.pk, "quantity": 1},
        ]
        bad_changes = [
            {"kind": "single"},
            {"product": self.product.pk},
            {"variants": [{"variant": self.variant.pk}]},
            {"unknown": 1},
            {},
            {"price": "10.000"},
            {"items": [{"variant": 999999, "quantity": 1}]},
            {"items": [{"variant": self.variant.pk, "quantity": 0}]},
            {"items": [{"variant": self.variant.pk, "quantity": True}]},
            {
                "items": [
                    {"variant": self.variant.pk, "quantity": 1},
                    {"variant": self.variant.pk, "quantity": 2},
                ]
            },
        ]
        for changes in bad_changes:
            with self.subTest(changes=changes):
                with self.assertRaises(ListingValidationError):
                    self.patch(kit, changes)
        kit.refresh_from_db()
        self.assertEqual(kit.version, 0)
        self.assertEqual(kit.kit_price, Decimal("199.90"))
        self.assertEqual(
            sorted(kit.kit_items.values_list("variant_id", "quantity")),
            sorted(
                [
                    (self.variant.pk, 2),
                    (self.other_variant.pk, 1),
                ]
            ),
        )
        self.assertEqual(ListingOperation.objects.count(), 0)

    def test_update_invalid_item_rolls_back_header_items_and_receipt(self):
        kit = self.draft()
        operation = str(uuid.uuid4())
        with self.assertRaises(ListingValidationError):
            self.patch(
                kit,
                {
                    "title": "Não deve persistir",
                    "price": "300.00",
                    "items": [{"variant": 999999, "quantity": 1}],
                },
                operation_id=operation,
            )
        kit.refresh_from_db()
        self.assertEqual(kit.kit_title, "Kit Churrasco")
        self.assertEqual(kit.kit_price, Decimal("199.90"))
        self.assertEqual(kit.version, 0)
        self.assertEqual(
            sorted(kit.kit_items.values_list("variant_id", "quantity")),
            sorted(
                [
                    (self.variant.pk, 2),
                    (self.other_variant.pk, 1),
                ]
            ),
        )
        self.assertFalse(
            ListingOperation.objects.filter(operation_id=operation).exists()
        )

    def test_create_and_update_replay_by_operation_id(self):
        create_operation = str(uuid.uuid4())
        first = self.draft(operation_id=create_operation)
        replay = self.draft(
            title="  Kit Churrasco  ",
            operation_id=create_operation,
        )
        self.assertEqual(replay.pk, first.pk)
        self.assertEqual(Listing.objects.count(), 1)
        self.assertEqual(ListingKitItem.objects.count(), 2)
        self.assertEqual(
            ListingOperation.objects.filter(
                operation_id=create_operation
            ).count(),
            1,
        )
        with self.assertRaises(ListingConflict) as caught:
            self.draft(
                price="299.90",
                operation_id=create_operation,
            )
        self.assertEqual(caught.exception.code, "operation_conflict")
        self.assertEqual(Listing.objects.count(), 1)

        update_operation = str(uuid.uuid4())
        updated = self.patch(
            first,
            {"featured": True, "price": "249.90"},
            operation_id=update_operation,
        )
        self.assertEqual(updated.version, 1)
        replay_update = self.patch(
            first,
            {"price": "249.90", "featured": True},
            expected_version=0,
            operation_id=update_operation,
        )
        self.assertEqual(replay_update.pk, first.pk)
        self.assertEqual(replay_update.version, 1)
        self.assertEqual(
            ListingOperation.objects.filter(
                operation_id=update_operation
            ).count(),
            1,
        )
        for changes, version in (
            ({"featured": False, "price": "249.90"}, 0),
            ({"featured": True, "price": "249.90"}, 1),
        ):
            with self.assertRaises(ListingConflict) as caught:
                self.patch(
                    first,
                    changes,
                    expected_version=version,
                    operation_id=update_operation,
                )
            self.assertEqual(caught.exception.code, "operation_conflict")
        first.refresh_from_db()
        self.assertTrue(first.featured)
        self.assertEqual(first.kit_price, Decimal("249.90"))
        self.assertEqual(first.version, 1)

    def test_update_replay_after_later_edit_does_not_reapply_or_mask_newer_version(self):
        kit = self.draft()
        operation_a = str(uuid.uuid4())
        first = self.patch(
            kit,
            {"price": "249.90", "featured": True},
            operation_id=operation_a,
        )
        self.assertEqual(first.version, 1)
        operation_b = str(uuid.uuid4())
        second = self.patch(
            first,
            {"price": "299.90", "featured": False},
            operation_id=operation_b,
        )
        self.assertEqual(second.version, 2)

        replay = self.patch(
            kit,
            {"featured": True, "price": "249.90"},
            expected_version=0,
            operation_id=operation_a,
        )
        self.assertEqual(replay.pk, kit.pk)
        self.assertEqual(replay.version, 2)
        self.assertEqual(replay.kit_price, Decimal("299.90"))
        self.assertFalse(replay.featured)
        receipt_a = ListingOperation.objects.get(
            operation_id=operation_a
        )
        receipt_b = ListingOperation.objects.get(
            operation_id=operation_b
        )
        self.assertEqual(receipt_a.resulting_version, 1)
        self.assertEqual(receipt_b.resulting_version, 2)
        self.assertNotEqual(
            receipt_a.intent_signature, receipt_b.intent_signature
        )
        self.assertEqual(
            ListingOperation.objects.filter(listing=kit).count(), 2
        )

        with self.assertRaises(ListingConflict) as caught:
            self.patch(
                kit,
                {"featured": True, "price": "259.90"},
                expected_version=0,
                operation_id=operation_a,
            )
        self.assertEqual(caught.exception.code, "operation_conflict")
        kit.refresh_from_db()
        self.assertEqual(kit.version, 2)
        self.assertEqual(kit.kit_price, Decimal("299.90"))
        self.assertFalse(kit.featured)

    def test_unsigned_legacy_kit_receipt_is_not_treated_as_equivalent(self):
        kit = self.draft()
        operation = str(uuid.uuid4())
        ListingOperation.objects.create(
            listing=kit,
            action="update",
            operation_id=operation,
            intent_signature=None,
            resulting_version=None,
        )
        with self.assertRaises(ListingConflict) as caught:
            self.patch(
                kit,
                {"featured": True},
                operation_id=operation,
            )
        self.assertEqual(caught.exception.code, "operation_conflict")
        kit.refresh_from_db()
        self.assertFalse(kit.featured)
        self.assertEqual(kit.version, 0)

    def test_operation_id_is_isolated_from_single_listings(self):
        operation = str(uuid.uuid4())
        single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
            operation_id=operation,
        )
        with self.assertRaises(ListingConflict) as caught:
            self.draft(operation_id=operation)
        self.assertEqual(caught.exception.code, "operation_conflict")
        self.assertEqual(Listing.objects.filter(kind="kit").count(), 0)
        self.assertTrue(Listing.objects.filter(pk=single.pk).exists())

        kit = self.draft()
        kit_operation = str(uuid.uuid4())
        self.patch(
            kit,
            {"featured": True},
            operation_id=kit_operation,
        )
        with self.assertRaises(ListingConflict):
            update_listing(
                kit.pk,
                {"featured": False},
                expected_version=0,
                operation_id=kit_operation,
            )

    def test_services_protect_cross_type_and_legacy_paths(self):
        kit = self.draft()
        with self.assertRaises(ListingConflict) as caught:
            update_listing(
                kit.pk,
                {"featured": True},
                expected_version=0,
            )
        self.assertEqual(caught.exception.code, "listing_kind_conflict")

        single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        with self.assertRaises(ListingNotFound):
            update_kit_draft(
                single.pk,
                {"featured": True},
                expected_version=0,
            )
        with self.assertRaises(ListingConflict) as caught:
            delete_listing(kit.pk)
        self.assertEqual(caught.exception.code, "listing_kind_conflict")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.create(
                    listing=kit, variant=self.variant
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingKitItem.objects.create(
                    listing=single, variant=self.variant, quantity=1
                )

    def test_kit_transitions_are_explicitly_refused_without_side_effects(self):
        kit = self.draft()
        operation = str(uuid.uuid4())
        for action, call in (
            ("publish", lambda: publish_listing(kit.pk, operation_id=operation)),
            ("pause", lambda: pause_listing(kit.pk, operation_id=operation)),
            ("resume", lambda: resume_listing(kit.pk, operation_id=operation)),
            ("republish", lambda: republish_listing(kit.pk, operation_id=operation)),
            ("end", lambda: end_listing(kit.pk, operation_id=operation)),
        ):
            with self.subTest(action=action):
                with self.assertRaises(ListingConflict) as caught:
                    call()
                self.assertIn("kit", caught.exception.code)
        kit.refresh_from_db()
        self.assertEqual(kit.state, Listing.State.DRAFT)
        self.assertEqual(kit.version, 0)
        self.assertIsNone(kit.published_at)
        self.assertIsNone(kit.exposed_at)
        self.assertEqual(ListingOperation.objects.count(), 0)

    def test_draft_kit_does_not_block_single_listing_publication(self):
        self.draft()
        single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        published = publish_listing(single.pk)
        self.assertEqual(published.state, Listing.State.PUBLISHED)

    def test_kit_publish_validation_helper_is_prepared_for_phase_two(self):
        incomplete = self.draft(
            items=[{"variant": self.variant.pk, "quantity": 1}]
        )
        with self.assertRaises(ListingValidationError) as caught:
            ensure_kit_publishable(incomplete)
        self.assertIn("items", caught.exception.fields)

        complete = self.draft(title="Kit completo")
        ensure_kit_publishable(complete)

        self.variant.is_active = False
        self.variant.save(update_fields=["is_active"])
        complete.refresh_from_db()
        with self.assertRaises(ListingValidationError) as caught:
            ensure_kit_publishable(complete)
        self.assertIn("items", caught.exception.fields)
