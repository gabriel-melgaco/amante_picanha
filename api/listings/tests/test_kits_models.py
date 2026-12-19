import uuid
from decimal import Decimal

from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from categories.services import create_category
from listings.models import Listing, ListingKitItem, ListingVariant
from products.models import ImageAsset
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

    def test_kit_shipping_profile_is_own_optional_and_forbidden_on_single(self):
        expected = {
            "shipping_weight_kg": (8, 3),
            "shipping_length_cm": (8, 2),
            "shipping_width_cm": (8, 2),
            "shipping_height_cm": (8, 2),
        }
        for field_name, dimensions in expected.items():
            field = Listing._meta.get_field(field_name)
            self.assertTrue(field.null)
            self.assertTrue(field.blank)
            self.assertEqual(
                (field.max_digits, field.decimal_places),
                dimensions,
            )

        kit = self.make_kit(
            slug="kit-com-perfil",
            shipping_weight_kg=Decimal("2.500"),
            shipping_length_cm=Decimal("40.00"),
            shipping_width_cm=Decimal("20.00"),
            shipping_height_cm=Decimal("10.00"),
        )
        kit.refresh_from_db()
        self.assertEqual(kit.shipping_weight_kg, Decimal("2.500"))
        self.assertEqual(kit.shipping_height_cm, Decimal("10.00"))

        draft = self.make_kit(slug="kit-sem-perfil")
        self.assertIsNone(draft.shipping_weight_kg)

        for field_name, _dimensions in expected.items():
            for invalid in (Decimal("0"), Decimal("-0.01")):
                with self.subTest(field=field_name, invalid=invalid):
                    with self.assertRaises(IntegrityError):
                        with transaction.atomic():
                            self.make_kit(
                                slug=f"kit-bad-{field_name}-{invalid}",
                                **{field_name: invalid},
                            )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.create(
                    product=self.product,
                    slug="single-com-perfil",
                    shipping_weight_kg=Decimal("1.000"),
                )

    def test_unknown_kind_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.create(
                    kind="other",
                    slug="kind-invalido",
                )

    def test_kit_states_and_kit_owned_image_are_allowed_in_phase_two(self):
        kit = self.make_kit(
            slug="kit-publicado-modelo", state=Listing.State.PUBLISHED
        )
        kit.refresh_from_db()
        self.assertEqual(kit.state, Listing.State.PUBLISHED)
        asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            kit=kit,
            storage_key="kits/test-model.png",
            content_type="image/png",
            byte_size=10,
            width=1,
            height=1,
            sha256="a" * 64,
        )
        Listing.objects.filter(pk=kit.pk).update(image=asset)
        kit.refresh_from_db()
        self.assertEqual(kit.image_id, asset.pk)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.create(
                    product=self.product,
                    slug="single-com-foto-de-kit",
                    image=asset,
                )
        single = Listing.objects.create(
            product=self.product,
            slug="single-publicado",
            state=Listing.State.PUBLISHED,
        )
        self.assertEqual(single.state, Listing.State.PUBLISHED)

    def test_image_asset_owner_is_unique_across_product_variant_and_kit(self):
        kit = self.make_kit(slug="kit-dono-asset")
        for owners in (
            {"product": self.product, "kit": kit},
            {"variant": self.variant, "kit": kit},
            {"product": self.product, "variant": self.variant},
        ):
            with self.subTest(owners=tuple(owners)):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        ImageAsset.objects.create(
                            operation_id=uuid.uuid4(),
                            storage_key=f"kits/owner-{uuid.uuid4().hex}.png",
                            content_type="image/png",
                            byte_size=10,
                            width=1,
                            height=1,
                            sha256="b" * 64,
                            **owners,
                        )
        kit_asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            kit=kit,
            storage_key="kits/owner-only-kit.png",
            content_type="image/png",
            byte_size=10,
            width=1,
            height=1,
            sha256="c" * 64,
        )
        self.assertEqual(kit_asset.kit_id, kit.pk)

    def test_orm_bypasses_cannot_mix_listing_kinds(self):
        kit = self.make_kit(slug="kit-bypass-orm")
        single = Listing.objects.create(
            product=self.product, slug="single-bypass-orm"
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.bulk_create(
                    [ListingVariant(listing=kit, variant=self.variant)]
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingKitItem.objects.bulk_create(
                    [
                        ListingKitItem(
                            listing=single,
                            variant=self.variant,
                            quantity=1,
                        )
                    ]
                )
        self.assertFalse(
            ListingVariant.objects.filter(listing=kit).exists()
        )
        self.assertFalse(
            ListingKitItem.objects.filter(listing=single).exists()
        )

        variant_entry = ListingVariant.objects.create(
            listing=single, variant=self.variant
        )
        kit_item = ListingKitItem.objects.create(
            listing=kit, variant=self.other_variant, quantity=1
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.filter(pk=variant_entry.pk).update(
                    listing=kit
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingKitItem.objects.filter(pk=kit_item.pk).update(
                    listing=single
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.bulk_update(
                    [ListingVariant(pk=variant_entry.pk, listing=kit)],
                    ["listing"],
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingKitItem.objects.bulk_update(
                    [ListingKitItem(pk=kit_item.pk, listing=single)],
                    ["listing"],
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=single.pk).update(
                    kind=Listing.Kind.KIT,
                    product=None,
                    kit_title="Kit Convertido",
                    kit_description="",
                    kit_category=self.category,
                    kit_price=Decimal("10.00"),
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=kit.pk).update(
                    kind=Listing.Kind.SINGLE,
                    product=self.product,
                    kit_title=None,
                    kit_description=None,
                    kit_category=None,
                    kit_price=None,
                )
        variant_entry.refresh_from_db()
        kit_item.refresh_from_db()
        single.refresh_from_db()
        kit.refresh_from_db()
        self.assertEqual(variant_entry.listing_id, single.pk)
        self.assertEqual(kit_item.listing_id, kit.pk)
        self.assertEqual(single.kind, Listing.Kind.SINGLE)
        self.assertEqual(kit.kind, Listing.Kind.KIT)

        ListingVariant.objects.bulk_create(
            [ListingVariant(listing=single, variant=self.other_variant)]
        )
        ListingKitItem.objects.bulk_create(
            [
                ListingKitItem(
                    listing=kit, variant=self.variant, quantity=2
                )
            ]
        )
        self.assertEqual(ListingVariant.objects.filter(listing=single).count(), 2)
        self.assertEqual(ListingKitItem.objects.filter(listing=kit).count(), 2)

    def test_direct_sql_writes_cannot_mix_listing_kinds(self):
        kit = self.make_kit(slug="kit-bypass-sql")
        single = Listing.objects.create(
            product=self.product, slug="single-bypass-sql"
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO listings_listingkititem
                            (listing_id, variant_id, quantity, sort_order,
                             created_at, updated_at)
                        VALUES (%s, %s, 1, 0, NOW(), NOW())
                        """,
                        [single.pk, self.variant.pk],
                    )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO listings_listingvariant
                            (listing_id, variant_id, sort_order,
                             created_at, updated_at)
                        VALUES (%s, %s, 0, NOW(), NOW())
                        """,
                        [kit.pk, self.variant.pk],
                    )
        entry = ListingVariant.objects.create(
            listing=single, variant=self.variant
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE listings_listingvariant
                        SET listing_id = %s
                        WHERE id = %s
                        """,
                        [kit.pk, entry.pk],
                    )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE listings_listing
                        SET kind = 'kit', product_id = NULL,
                            kit_title = 'Kit SQL',
                            kit_description = '',
                            kit_category_id = %s,
                            kit_price = 10.00
                        WHERE id = %s
                        """,
                        [self.category.pk, single.pk],
                    )
        entry.refresh_from_db()
        single.refresh_from_db()
        kit.refresh_from_db()
        self.assertEqual(entry.listing_id, single.pk)
        self.assertEqual(single.kind, Listing.Kind.SINGLE)
        self.assertEqual(kit.kind, Listing.Kind.KIT)
        self.assertFalse(
            ListingKitItem.objects.filter(listing_id=single.pk).exists()
        )
        self.assertFalse(
            ListingVariant.objects.filter(listing_id=kit.pk).exists()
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
