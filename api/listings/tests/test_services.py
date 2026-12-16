from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from categories.services import create_category
from listings.models import (
    Listing,
    ListingOperation,
    ListingOption,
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
from products.services import create_product, create_variant, update_product


class ListingServiceTests(TestCase):
    def setUp(self):
        self.category = create_category(name="Facas", slug="facas-servico")
        self.product = create_product(
            name="Faca Heineken", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="HEI-9",
            label="9 polegadas",
            base_price="329.90",
        )
        self.second = create_variant(
            self.product.pk,
            sku="HEI-10",
            label="10 polegadas",
            base_price="399.90",
        )

    def draft(self, **kwargs):
        values = {
            "product_id": self.product.pk,
            "variants": [{"variant": self.variant.pk}],
        }
        values.update(kwargs)
        return create_listing(**values)

    def window(self, start_days=0, end_days=7):
        start = timezone.now() + timedelta(days=start_days)
        end = (
            None if end_days is None else start + timedelta(days=end_days)
        )
        return start, end

    def test_create_draft_tolerates_variant_without_price(self):
        no_price = create_variant(
            self.product.pk, sku="SEM-PRECO", label="Sem preço"
        )
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": no_price.pk}],
        )
        self.assertEqual(listing.state, Listing.State.DRAFT)
        self.assertEqual(listing.variants.count(), 1)
        self.assertEqual(listing.slug, "faca-heineken")

    def test_create_rejects_variant_from_another_product(self):
        other = create_product(name="Tábua", category=self.category.pk)
        foreign = create_variant(
            other.pk, sku="TAB-1", label="Tábua", base_price="10.00"
        )
        with self.assertRaises(ListingValidationError) as caught:
            create_listing(
                product_id=self.product.pk,
                variants=[{"variant": foreign.pk}],
            )
        self.assertIn("variants", caught.exception.fields)

    def test_create_rejects_duplicate_variants(self):
        with self.assertRaises(ListingValidationError):
            create_listing(
                product_id=self.product.pk,
                variants=[
                    {"variant": self.variant.pk},
                    {"variant": self.variant.pk},
                ],
            )

    def test_offer_requires_base_price_and_must_be_lower(self):
        no_price = create_variant(
            self.product.pk, sku="SEM-PRECO-2", label="Sem preço"
        )
        with self.assertRaises(ListingValidationError) as caught:
            create_listing(
                product_id=self.product.pk,
                variants=[
                    {"variant": no_price.pk, "offer_price": "10.00"}
                ],
            )
        self.assertIn("offer_price", caught.exception.fields)

        with self.assertRaises(ListingValidationError) as caught:
            create_listing(
                product_id=self.product.pk,
                variants=[
                    {"variant": self.variant.pk, "offer_price": "329.90"}
                ],
            )
        self.assertIn("offer_price", caught.exception.fields)

        listing = create_listing(
            product_id=self.product.pk,
            variants=[
                {
                    "variant": self.variant.pk,
                    "offer_price": "299.90",
                    "commercial_limit": 3,
                }
            ],
        )
        entry = listing.variants.get()
        self.assertEqual(entry.offer_price, Decimal("299.90"))
        self.assertEqual(entry.commercial_limit, 3)

    def test_rejects_invalid_window(self):
        now = timezone.now()
        with self.assertRaises(ListingValidationError):
            create_listing(
                product_id=self.product.pk,
                starts_at=now,
                ends_at=now,
            )

    def test_slug_is_stable_and_unique(self):
        first = self.draft()
        second = self.draft()
        self.assertEqual(first.slug, "faca-heineken")
        self.assertEqual(second.slug, "faca-heineken-2")
        update_product(self.product.pk, {"name": "Outro nome"})
        first.refresh_from_db()
        self.assertEqual(first.slug, "faca-heineken")

    def test_publish_requires_a_variant(self):
        listing = create_listing(product_id=self.product.pk)
        with self.assertRaises(ListingValidationError) as caught:
            publish_listing(listing.pk)
        self.assertIn("variants", caught.exception.fields)

    def test_publish_requires_active_variant_with_price(self):
        no_price = create_variant(
            self.product.pk, sku="SEM-PRECO-3", label="Sem preço"
        )
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": no_price.pk}],
        )
        with self.assertRaises(ListingValidationError) as caught:
            publish_listing(listing.pk)
        self.assertIn("variants", caught.exception.fields)

        no_price.base_price = Decimal("50.00")
        no_price.save(update_fields=["base_price"])
        no_price.is_active = False
        no_price.save(update_fields=["is_active"])
        with self.assertRaises(ListingValidationError):
            publish_listing(listing.pk)

    def test_publish_rejects_offer_no_longer_lower_than_base(self):
        listing = self.draft(
            variants=[
                {"variant": self.variant.pk, "offer_price": "300.00"}
            ]
        )
        self.variant.base_price = Decimal("299.90")
        self.variant.save(update_fields=["base_price"])
        with self.assertRaises(ListingValidationError) as caught:
            publish_listing(listing.pk)
        self.assertIn("offer_price", caught.exception.fields)
        entry = listing.variants.get()
        self.assertEqual(entry.offer_price, Decimal("300.00"))

    def test_publish_rejects_inactive_product_or_category(self):
        listing = self.draft()
        self.product.is_active = False
        self.product.save(update_fields=["is_active"])
        with self.assertRaises(ListingValidationError):
            publish_listing(listing.pk)
        self.product.is_active = True
        self.product.save(update_fields=["is_active"])
        self.category.is_active = False
        self.category.save(update_fields=["is_active"])
        with self.assertRaises(ListingValidationError):
            publish_listing(listing.pk)
        self.category.is_active = True
        self.category.save(update_fields=["is_active"])
        publish_listing(listing.pk)

    def test_publish_now_without_window_and_without_stock(self):
        listing = self.draft()
        published = publish_listing(listing.pk)
        self.assertEqual(published.state, Listing.State.PUBLISHED)
        self.assertIsNotNone(published.starts_at)
        self.assertIsNotNone(published.published_at)
        self.assertIsNone(published.ends_at)
        self.assertEqual(self.variant.stock_quantity, 0)

    def test_publish_with_future_start_is_scheduled(self):
        start, end = self.window(start_days=2)
        listing = self.draft(starts_at=start, ends_at=end)
        scheduled = publish_listing(listing.pk)
        self.assertEqual(scheduled.state, Listing.State.SCHEDULED)

    def test_publish_rejects_window_already_ended(self):
        start, _ = self.window(start_days=-3)
        listing = self.draft(
            starts_at=start, ends_at=start + timedelta(days=1)
        )
        with self.assertRaises(ListingConflict) as caught:
            publish_listing(listing.pk)
        self.assertEqual(caught.exception.code, "listing_window_ended")

    def test_overlapping_campaigns_are_refused(self):
        start, end = self.window()
        first = self.draft(starts_at=start, ends_at=end)
        publish_listing(first.pk)

        overlapping = self.draft(
            starts_at=start + timedelta(days=1),
            ends_at=end + timedelta(days=1),
        )
        with self.assertRaises(ListingConflict) as caught:
            publish_listing(overlapping.pk)
        self.assertEqual(caught.exception.code, "listing_overlap")

        later = self.draft(
            starts_at=end,
            ends_at=end + timedelta(days=1),
        )
        publish_listing(later.pk)

    def test_scheduled_and_unlimited_campaigns_also_block(self):
        start, _ = self.window(start_days=2)
        first = self.draft(starts_at=start, ends_at=None)
        publish_listing(first.pk)

        second = self.draft(
            starts_at=start + timedelta(days=10), ends_at=None
        )
        with self.assertRaises(ListingConflict):
            publish_listing(second.pk)

    def test_paused_campaign_still_blocks_but_ended_does_not(self):
        start, end = self.window()
        first = self.draft(starts_at=start, ends_at=end)
        publish_listing(first.pk)
        pause_listing(first.pk)

        overlapping = self.draft(
            starts_at=start + timedelta(hours=1),
            ends_at=end,
        )
        with self.assertRaises(ListingConflict):
            publish_listing(overlapping.pk)

        end_listing(first.pk)
        publish_listing(overlapping.pk)

    def test_pause_and_resume_lifecycle(self):
        listing = self.draft()
        published = publish_listing(listing.pk)
        published_at = published.published_at

        paused = pause_listing(listing.pk)
        self.assertEqual(paused.state, Listing.State.PAUSED)

        with self.assertRaises(ListingConflict):
            publish_listing(listing.pk)

        resumed = resume_listing(listing.pk)
        self.assertEqual(resumed.state, Listing.State.PUBLISHED)
        self.assertEqual(resumed.published_at, published_at)

    def test_resume_revalidates_and_refuses_after_end(self):
        start, end = self.window()
        listing = self.draft(starts_at=start, ends_at=end)
        publish_listing(listing.pk)
        pause_listing(listing.pk)

        self.product.is_active = False
        self.product.save(update_fields=["is_active"])
        with self.assertRaises(ListingValidationError):
            resume_listing(listing.pk)
        self.product.is_active = True
        self.product.save(update_fields=["is_active"])

        Listing.objects.filter(pk=listing.pk).update(
            ends_at=timezone.now() - timedelta(minutes=1),
            starts_at=timezone.now() - timedelta(days=2),
        )
        with self.assertRaises(ListingConflict) as caught:
            resume_listing(listing.pk)
        self.assertEqual(caught.exception.code, "listing_window_ended")

    def test_pause_after_window_is_refused(self):
        listing = self.draft()
        publish_listing(listing.pk)
        Listing.objects.filter(pk=listing.pk).update(
            starts_at=timezone.now() - timedelta(days=2),
            ends_at=timezone.now() - timedelta(minutes=1),
        )
        with self.assertRaises(ListingConflict):
            pause_listing(listing.pk)

    def test_draft_cannot_be_ended(self):
        listing = self.draft()
        with self.assertRaises(ListingConflict):
            end_listing(listing.pk)
        listing.refresh_from_db()
        self.assertEqual(listing.state, Listing.State.DRAFT)

    def test_end_is_final(self):
        listing = self.draft()
        publish_listing(listing.pk)
        ended = end_listing(listing.pk)
        self.assertEqual(ended.state, Listing.State.ENDED)
        with self.assertRaises(ListingConflict):
            resume_listing(listing.pk)
        with self.assertRaises(ListingConflict):
            end_listing(listing.pk)

    def test_only_drafts_are_editable(self):
        listing = self.draft()
        update_listing(
            listing.pk,
            {
                "featured": True,
                "sort_order": 4,
                "options": [
                    {
                        "name": "Tamanho",
                        "kind": "single_choice",
                        "choices": [{"label": "9"}, {"label": "10"}],
                    }
                ],
            },
            expected_version=listing.version,
        )
        listing.refresh_from_db()
        self.assertTrue(listing.featured)
        self.assertEqual(listing.sort_order, 4)
        self.assertEqual(
            list(
                ListingOption.objects.filter(listing=listing).values_list(
                    "name", flat=True
                )
            ),
            ["Tamanho"],
        )
        publish_listing(listing.pk)
        with self.assertRaises(ListingConflict) as caught:
            update_listing(
                listing.pk,
                {"featured": False},
                expected_version=listing.version,
            )
        self.assertEqual(caught.exception.code, "listing_not_editable")

    def test_republish_ended_listing_restarts_expired_window(self):
        listing = self.draft()
        publish_listing(listing.pk)
        end_listing(listing.pk)
        Listing.objects.filter(pk=listing.pk).update(
            starts_at=timezone.now() - timedelta(days=3),
            ends_at=timezone.now() - timedelta(days=1),
        )
        republished = republish_listing(listing.pk)
        self.assertEqual(republished.state, Listing.State.PUBLISHED)
        self.assertIsNone(republished.ends_at)
        self.assertGreaterEqual(republished.starts_at, timezone.now() - timedelta(seconds=5))
        self.assertIsNotNone(republished.published_at)

    def test_republish_requires_ended_state_and_checks_overlap(self):
        draft = self.draft()
        with self.assertRaises(ListingConflict) as caught:
            republish_listing(draft.pk)
        self.assertEqual(caught.exception.code, "listing_state_conflict")

        listing = self.draft()
        publish_listing(listing.pk)
        end_listing(listing.pk)
        active = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        publish_listing(active.pk)
        with self.assertRaises(ListingConflict) as caught:
            republish_listing(listing.pk)
        self.assertEqual(caught.exception.code, "listing_overlap")

    def test_delete_only_ended_listing_and_removes_it(self):
        draft = self.draft()
        with self.assertRaises(ListingConflict) as caught:
            delete_listing(draft.pk)
        self.assertEqual(caught.exception.code, "listing_state_conflict")
        self.assertTrue(Listing.objects.filter(pk=draft.pk).exists())

        publish_listing(draft.pk)
        with self.assertRaises(ListingConflict):
            delete_listing(draft.pk)
        end_listing(draft.pk)
        deleted_id = delete_listing(draft.pk)
        self.assertEqual(deleted_id, draft.pk)
        self.assertFalse(Listing.objects.filter(pk=draft.pk).exists())

    def test_update_replaces_variants_and_keeps_limits_independent(self):
        listing = self.draft()
        update_listing(
            listing.pk,
            {
                "variants": [
                    {
                        "variant": self.second.pk,
                        "offer_price": "350.00",
                        "commercial_limit": 2,
                    },
                    {"variant": self.variant.pk},
                ]
            },
            expected_version=listing.version,
        )
        entries = list(
            ListingVariant.objects.filter(listing=listing).order_by("sort_order")
        )
        self.assertEqual(
            [entry.variant_id for entry in entries],
            [self.second.pk, self.variant.pk],
        )
        self.assertEqual(entries[0].offer_price, Decimal("350.00"))
        self.assertEqual(entries[0].commercial_limit, 2)
        self.assertIsNone(entries[1].commercial_limit)

    def test_option_limits_are_validated(self):
        listing = self.draft()
        with self.assertRaises(ListingValidationError) as caught:
            update_listing(
                listing.pk,
                {
                    "options": [
                        {
                            "name": "Tamanho",
                            "kind": "single_choice",
                            "required": True,
                        }
                    ]
                },
                expected_version=listing.version,
            )
        self.assertIn("choices", caught.exception.fields)

        update_listing(
            listing.pk,
            {"options": [{"name": "Observação", "kind": "free_text"}]},
            expected_version=listing.version,
        )
        option = ListingOption.objects.get(listing=listing)
        self.assertEqual(option.max_length, 120)
        listing.refresh_from_db()

        with self.assertRaises(ListingValidationError):
            update_listing(
                listing.pk,
                {
                    "options": [
                        {
                            "name": "Observação",
                            "kind": "free_text",
                            "max_length": 0,
                        }
                    ]
                },
                expected_version=listing.version,
            )
        with self.assertRaises(ListingValidationError):
            update_listing(
                listing.pk,
                {
                    "options": [
                        {
                            "name": "Tamanho",
                            "kind": "single_choice",
                            "max_length": 50,
                        }
                    ]
                },
                expected_version=listing.version,
            )

    def test_publish_revalidates_option_rules_for_old_data(self):
        listing = self.draft()
        option = ListingOption.objects.create(
            listing=listing, name="Obs", kind="free_text", max_length=None
        )
        with self.assertRaises(ListingValidationError) as caught:
            publish_listing(listing.pk)
        self.assertIn("options", caught.exception.fields)

        option.max_length = 100
        option.save(update_fields=["max_length"])
        publish_listing(listing.pk)

    def test_unknown_fields_and_missing_listing_are_reported(self):
        listing = self.draft()
        with self.assertRaises(ListingValidationError):
            update_listing(
                listing.pk,
                {"desconhecido": 1},
                expected_version=listing.version,
            )
        with self.assertRaises(ListingNotFound):
            update_listing(
                999999, {"featured": True}, expected_version=0
            )
