from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from categories.services import create_category
from listings.kit_services import create_kit_draft
from listings.models import Listing
from listings.selectors import is_publicly_eligible
from listings.services import create_listing, publish_listing
from listings.views import public_access
from products.services import create_product, create_variant


class KitPublicExposureTests(TestCase):
    def setUp(self):
        self.category = create_category(
            name="Facas", slug="facas-kits-publico"
        )
        self.product = create_product(
            name="Faca Pública", category=self.category.pk
        )
        self.other_product = create_product(
            name="Tábua Pública", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="KIT-P-FACA",
            label="9 polegadas",
            base_price="100.00",
        )
        self.other_variant = create_variant(
            self.other_product.pk,
            sku="KIT-P-TABUA",
            label="Grande",
            base_price="80.00",
        )
        self.single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        self.single = publish_listing(self.single.pk)
        self.kit = create_kit_draft(
            title="Kit Secreto",
            description="Não deve aparecer",
            category_id=self.category.pk,
            price="199.90",
            items=[
                {"variant": self.variant.pk, "quantity": 2},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        )

    def test_public_list_search_detail_and_images_never_expose_drafts(self):
        response = self.client.get("/api/listings/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(
            [item["slug"] for item in data["results"]],
            [self.single.slug],
        )

        response = self.client.get("/api/listings/?q=Kit+Secreto")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)

        response = self.client.get(
            f"/api/listings/?category={self.category.slug}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

        self.assertEqual(
            self.client.get(f"/api/listings/{self.kit.slug}/").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/image/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/variants/{self.variant.pk}/image/"
            ).status_code,
            404,
        )

    def test_forced_published_kit_is_rejected_and_public_guards_remain(self):
        now = timezone.now()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=self.kit.pk).update(
                    state=Listing.State.PUBLISHED,
                    starts_at=now - timedelta(hours=1),
                    ends_at=now + timedelta(hours=1),
                    published_at=now,
                    exposed_at=now,
                )
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.state, Listing.State.DRAFT)
        self.assertIsNone(self.kit.exposed_at)

        forced = Listing.objects.get(pk=self.kit.pk)
        forced.state = Listing.State.PUBLISHED
        forced.starts_at = now - timedelta(hours=1)
        forced.ends_at = now + timedelta(hours=1)
        forced.published_at = now
        forced.exposed_at = now
        self.assertFalse(is_publicly_eligible(forced))
        self.assertIsNone(public_access(forced))

        response = self.client.get("/api/listings/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(
            [item["slug"] for item in response.json()["results"]],
            [self.single.slug],
        )

        response = self.client.get("/api/listings/?q=Kit")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)

        self.assertEqual(
            self.client.get(f"/api/listings/{self.kit.slug}/").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/image/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/variants/{self.variant.pk}/image/"
            ).status_code,
            404,
        )

    def test_single_listing_payload_is_unchanged_when_kit_exists(self):
        response = self.client.get(f"/api/listings/{self.single.slug}/")
        self.assertEqual(response.status_code, 200)
        listing = response.json()["listing"]
        self.assertEqual(listing["slug"], self.single.slug)
        self.assertEqual(listing["product"]["name"], self.product.name)
        self.assertEqual(
            listing["variants"][0]["base_price"], "100.00"
        )
        self.assertEqual(
            listing["variants"][0]["effective_price"],
            "100.00",
        )
        self.assertNotIn("kit_title", listing)
