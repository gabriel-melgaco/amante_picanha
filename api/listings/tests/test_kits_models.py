from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from categories.services import create_category
from listings.models import Listing, ListingKitItem, ListingVariant
from products.services import create_product, create_variant


class ListingKitModelTests(TestCase):
    def setUp(self):
        self.category = create_category(name="Facas", slug="facas-kits-model")
        self.product = create_product(
            name="Faca Kit", category=self.category.pk
        )
        self.other_product = create_product(
            name="Tábua Kit", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="KIT-FACA-1",
            label="9 polegadas",
            base_price="100.00",
        )
        self.other_variant = create_variant(
            self.other_product.pk,
            sku="KIT-TABUA-1",
            label="Grande",
            base_price="80.00",
        )

    def kit_values(self, **overrides):
        values = {
            "kind": Listing.Kind.KIT,
            "product": None,
            "slug": "kit-churrasco",
            "kit_title": "Kit Churrasco",
            "kit_description": "",
            "kit_category": self.category,
            "kit_price": Decimal("199.90"),
        }
        values.update(overrides)
        return values

    def make_kit(self, **overrides):
        return Listing.objects.create(**self.kit_values(**overrides))

    def test_single_is_default_kind_and_existing_shape_stays_valid(self):
        listing = Listing.objects.create(
            product=self.product, slug="faca-single"
        )
        listing.refresh_from_db()
        self.assertEqual(listing.kind, Listing.Kind.SINGLE)
        self.assertIsNone(listing.kit_title)
        self.assertIsNone(listing.kit_description)
        self.assertIsNone(listing.kit_category)
        self.assertIsNone(listing.kit_price)

    def test_kit_can_have_no_product_and_keeps_exact_manual_price(self):
        kit = self.make_kit()
        kit.refresh_from_db()
        self.assertEqual(kit.kind, Listing.Kind.KIT)
        self.assertIsNone(kit.product_id)
        self.assertEqual(kit.kit_price, Decimal("199.90"))
        self.assertEqual(kit.state, Listing.State.DRAFT)

    def test_single_requires_product_and_forbids_kit_fields(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.create(
                    kind=Listing.Kind.SINGLE,
                    product=None,
                    slug="sem-produto",
                )
        for field, value in (
            ("kit_title", "Kit"),
            ("kit_description", ""),
            ("kit_category", self.category),
            ("kit_price", Decimal("10.00")),
        ):
            with self.subTest(field=field):
                values = {
                    "kind": Listing.Kind.SINGLE,
                    "product": self.product,
                    "slug": f"single-{field}",
                    field: value,
                }
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        Listing.objects.create(**values)

    def test_kit_requires_no_product_and_complete_identity_and_price(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_kit(slug="kit-com-produto", product=self.product)

        for field in (
            "kit_title",
            "kit_description",
            "kit_category",
            "kit_price",
        ):
            with self.subTest(field=field):
                values = self.kit_values(
                    slug=f"kit-sem-{field}", **{field: None}
                )
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        Listing.objects.create(**values)

        for price in (Decimal("0.00"), Decimal("-1.00")):
            with self.subTest(price=price):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        self.make_kit(
                            slug=f"kit-preco-{price}", kit_price=price
                        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_kit(slug="kit-titulo-vazio", kit_title="")

    def test_unknown_kind_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.create(
                    kind="other",
                    slug="kind-invalido",
                )

    def test_kit_item_links_distinct_products_with_positive_integer_quantity(self):
        kit = self.make_kit()
        first = ListingKitItem.objects.create(
            listing=kit,
            variant=self.variant,
            quantity=2,
            sort_order=2,
        )
        second = ListingKitItem.objects.create(
            listing=kit,
            variant=self.other_variant,
            quantity=1,
            sort_order=1,
        )
        self.assertEqual(list(kit.kit_items.all()), [second, first])
        self.assertEqual(first.quantity, 2)

    def test_kit_item_quantity_must_be_positive(self):
        kit = self.make_kit()
        for quantity in (0, -1, True):
            with self.subTest(quantity=quantity):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        ListingKitItem.objects.create(
                            listing=kit,
                            variant=self.variant,
                            quantity=quantity,
                        )

    def test_kit_item_is_unique_per_variant(self):
        kit = self.make_kit()
        ListingKitItem.objects.create(
            listing=kit, variant=self.variant, quantity=1
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingKitItem.objects.create(
                    listing=kit, variant=self.variant, quantity=3
                )

    def test_single_cannot_hold_kit_items_and_kit_cannot_hold_product_variants(self):
        single = Listing.objects.create(
            product=self.product, slug="single-cross"
        )
        kit = self.make_kit(slug="kit-cross")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingKitItem.objects.create(
                    listing=single, variant=self.variant, quantity=1
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.create(listing=kit, variant=self.variant)

    def test_items_cascade_with_kit_but_protect_variant(self):
        kit = self.make_kit()
        ListingKitItem.objects.create(
            listing=kit, variant=self.variant, quantity=1
        )
        with self.assertRaises(ProtectedError):
            self.variant.delete()
        kit.delete()
        self.assertEqual(ListingKitItem.objects.count(), 0)
