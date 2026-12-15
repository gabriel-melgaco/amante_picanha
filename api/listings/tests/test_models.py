from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from categories.services import create_category
from listings.models import (
    Listing,
    ListingOption,
    ListingOptionChoice,
    ListingVariant,
)
from products.services import create_product, create_variant


class ListingModelTests(TestCase):
    def setUp(self):
        self.category = create_category(name="Facas", slug="facas-anuncios")
        self.product = create_product(
            name="Faca Heineken", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="HEI-9",
            label="9 polegadas",
            base_price="329.90",
        )
        self.other = create_variant(
            self.product.pk,
            sku="HEI-10",
            label="10 polegadas",
            base_price="399.90",
        )

    def make_listing(self, **kwargs):
        values = {
            "product": self.product,
            "slug": "faca-heineken",
            "starts_at": timezone.now(),
            "ends_at": timezone.now() + timedelta(days=7),
        }
        values.update(kwargs)
        return Listing.objects.create(**values)

    def test_draft_is_the_default_state(self):
        listing = self.make_listing(starts_at=None, ends_at=None)
        self.assertEqual(listing.state, Listing.State.DRAFT)
        self.assertIsNone(listing.published_at)
        self.assertFalse(listing.featured)
        self.assertEqual(listing.sort_order, 0)

    def test_slug_is_unique(self):
        self.make_listing()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_listing()

    def test_window_must_be_ordered(self):
        now = timezone.now()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_listing(starts_at=now, ends_at=now)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_listing(
                    slug="outro",
                    starts_at=now,
                    ends_at=now - timedelta(minutes=1),
                )

    def test_window_is_optional_while_draft(self):
        listing = self.make_listing(starts_at=None, ends_at=None)
        self.assertIsNone(listing.starts_at)
        self.assertIsNone(listing.ends_at)

    def test_variant_belongs_to_one_listing_only_once(self):
        listing = self.make_listing()
        ListingVariant.objects.create(listing=listing, variant=self.variant)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.create(
                    listing=listing, variant=self.variant
                )

    def test_offer_price_must_be_positive(self):
        listing = self.make_listing()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.create(
                    listing=listing,
                    variant=self.variant,
                    offer_price=Decimal("0.00"),
                )

    def test_commercial_limit_must_be_positive(self):
        listing = self.make_listing()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingVariant.objects.create(
                    listing=listing,
                    variant=self.variant,
                    commercial_limit=0,
                )

    def test_commercial_limit_and_offer_accept_null(self):
        listing = self.make_listing()
        entry = ListingVariant.objects.create(
            listing=listing, variant=self.variant
        )
        entry.refresh_from_db()
        self.assertIsNone(entry.offer_price)
        self.assertIsNone(entry.commercial_limit)

    def test_product_with_listing_is_protected(self):
        self.make_listing()
        with self.assertRaises(ProtectedError):
            self.product.delete()

    def test_variant_with_listing_entry_is_protected(self):
        listing = self.make_listing()
        ListingVariant.objects.create(listing=listing, variant=self.variant)
        with self.assertRaises(ProtectedError):
            self.variant.delete()

    def test_options_and_choices_keep_their_order(self):
        listing = self.make_listing()
        second = ListingOption.objects.create(
            listing=listing, name="Observação", kind="free_text", sort_order=2
        )
        first = ListingOption.objects.create(
            listing=listing, name="Tamanho", kind="single_choice", sort_order=1
        )
        ListingOptionChoice.objects.create(
            option=first, label="9 polegadas", sort_order=2
        )
        ListingOptionChoice.objects.create(
            option=first, label="8 polegadas", sort_order=1
        )
        self.assertEqual(
            list(listing.options.all()), [first, second]
        )
        self.assertEqual(
            [choice.label for choice in first.choices.all()],
            ["8 polegadas", "9 polegadas"],
        )
