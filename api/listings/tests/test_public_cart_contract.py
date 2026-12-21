from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from categories.services import create_category
from listings.models import Listing, ListingOption
from listings.services import create_listing, pause_listing, publish_listing
from products.services import create_product, create_variant


class PublicListingCartContractTests(TestCase):
    def setUp(self):
        self.category = create_category(
            name="Facas Cart", slug="facas-cart-contract"
        )
        self.product = create_product(
            name="Faca Cart", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="CART-1",
            label="9 polegadas",
            base_price="199.90",
            shipping_weight_kg="1.250",
            shipping_length_cm="25.00",
            shipping_width_cm="10.00",
            shipping_height_cm="5.00",
        )
        self.listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
            options=[
                {
                    "name": "Tamanho",
                    "kind": "single_choice",
                    "required": True,
                    "choices": [{"label": "Grande"}, {"label": "Média"}],
                },
                {
                    "name": "Observação",
                    "kind": "free_text",
                    "required": False,
                    "max_length": 120,
                },
            ],
        )
        publish_listing(self.listing.pk)

    def test_public_detail_exposes_stable_listing_option_and_choice_ids(self):
        response = self.client.get(f"/api/listings/{self.listing.slug}/")
        self.assertEqual(response.status_code, 200)
        listing = response.json()["listing"]
        self.assertEqual(listing["id"], self.listing.pk)
        options = list(
            ListingOption.objects.filter(listing=self.listing)
            .prefetch_related("choices")
            .order_by("sort_order", "pk")
        )
        self.assertEqual(
            [item["id"] for item in listing["options"]],
            [option.pk for option in options],
        )
        self.assertEqual(
            [item["name"] for item in listing["options"]],
            ["Tamanho", "Observação"],
        )
        self.assertEqual(
            [choice["id"] for choice in listing["options"][0]["choices"]],
            [choice.pk for choice in options[0].choices.all()],
        )
        self.assertEqual(
            [choice["label"] for choice in listing["options"][0]["choices"]],
            ["Grande", "Média"],
        )

    def test_public_detail_by_id_matches_slug_contract_and_hides_drafts(self):
        response = self.client.get(f"/api/listings/by-id/{self.listing.pk}/")
        self.assertEqual(response.status_code, 200)
        by_slug = self.client.get(f"/api/listings/{self.listing.slug}/")
        self.assertEqual(response.json(), by_slug.json())

        draft = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        response = self.client.get(f"/api/listings/by-id/{draft.pk}/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "listing_not_found")

        response = self.client.get("/api/listings/by-id/999999/")
        self.assertEqual(response.status_code, 404)

    def test_public_by_id_keeps_paused_and_historical_notice(self):
        pause_listing(self.listing.pk)
        response = self.client.get(f"/api/listings/by-id/{self.listing.pk}/")
        self.assertEqual(response.status_code, 200)
        listing = response.json()["listing"]
        self.assertEqual(listing["notice"], "paused")
        self.assertIn("options", listing)
        self.assertEqual(listing["id"], self.listing.pk)

        Listing.objects.filter(pk=self.listing.pk).update(
            state=Listing.State.ENDED
        )
        response = self.client.get(f"/api/listings/by-id/{self.listing.pk}/")
        self.assertEqual(response.status_code, 200)
        listing = response.json()["listing"]
        self.assertEqual(listing["notice"], "ended")
        self.assertEqual(listing["variants"], [])
        self.assertEqual(listing["options"], [])
