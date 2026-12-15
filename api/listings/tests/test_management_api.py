from datetime import timedelta

from django.utils import timezone

from listings.models import Listing, ListingOperation
from listings.services import create_listing, publish_listing
from products.models import Variant

from .utils import ListingsAPITestCase


class ManagementListingAPITests(ListingsAPITestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.variant = self.make_variant(
            self.product, sku="HEI-9", base_price="329.90"
        )
        self.second = self.make_variant(
            self.product, sku="HEI-10", label="10 polegadas", base_price="399.90"
        )

    def create_draft(self, **extra):
        product = extra.pop("product", self.product)
        variants = extra.pop(
            "variants", [self.variant, self.second]
        )
        response = self.post_json(
            self.list_url,
            self.draft_payload(product, variants, **extra),
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["listing"]

    def test_anonymous_and_unauthorized_are_refused(self):
        self.client.logout()
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 401)

        user = self.create_user("plain-listings@example.com", verified=True)
        self.client.force_login(user)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_write_requires_csrf(self):
        response = self.client.post(
            self.list_url,
            data='{"product": 1}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

    def test_create_draft_with_variants_options_and_window(self):
        start = timezone.now() + timedelta(days=1)
        listing = self.create_draft(
            starts_at=start.isoformat(),
            ends_at=(start + timedelta(days=7)).isoformat(),
            featured=True,
            sort_order=3,
            options=[
                {
                    "name": "Tamanho",
                    "kind": "single_choice",
                    "required": True,
                    "choices": [{"label": "9"}, {"label": "10"}],
                },
                {"name": "Observação", "kind": "free_text"},
            ],
        )
        self.assertEqual(listing["state"], "draft")
        self.assertTrue(listing["featured"])
        self.assertEqual(listing["sort_order"], 3)
        self.assertEqual(listing["product"]["id"], self.product.pk)
        self.assertEqual(len(listing["variants"]), 2)
        self.assertEqual(
            [item["sku"] for item in listing["variants"]],
            ["HEI-9", "HEI-10"],
        )
        self.assertEqual(len(listing["options"]), 2)
        self.assertEqual(
            [choice["label"] for choice in listing["options"][0]["choices"]],
            ["9", "10"],
        )
        self.assertIsNotNone(listing["starts_at"])
        self.assertEqual(listing["slug"], "faca")

    def test_create_rejects_foreign_variant_and_bad_product(self):
        other = self.make_product(category=self.category, name="Tábua")
        foreign = self.make_variant(other, sku="TAB-1", base_price="10.00")
        response = self.post_json(
            self.list_url,
            {"product": self.product.pk, "variants": [{"variant": foreign.pk}]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("variants", response.json()["fields"])

        response = self.post_json(self.list_url, {"product": 999999})
        self.assertEqual(response.status_code, 400)
        self.assertIn("product", response.json()["fields"])

    def test_offer_and_limit_are_validated(self):
        response = self.post_json(
            self.list_url,
            self.draft_payload(
                self.product,
                variants=[
                    {"variant": self.variant.pk, "offer_price": "329.90"}
                ],
            ),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("offer_price", response.json()["fields"])

        response = self.post_json(
            self.list_url,
            self.draft_payload(
                self.product,
                variants=[
                    {"variant": self.variant.pk, "commercial_limit": 0}
                ],
            ),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("commercial_limit", response.json()["fields"])

        response = self.post_json(
            self.list_url,
            self.draft_payload(
                self.product,
                variants=[
                    {
                        "variant": self.variant.pk,
                        "offer_price": "299.90",
                        "commercial_limit": 2,
                    }
                ],
            ),
        )
        self.assertEqual(response.status_code, 201)
        entry = response.json()["listing"]["variants"][0]
        self.assertEqual(entry["offer_price"], "299.90")
        self.assertEqual(entry["commercial_limit"], 2)

    def test_bad_window_is_rejected(self):
        now = timezone.now()
        response = self.post_json(
            self.list_url,
            self.draft_payload(
                self.product,
                [self.variant],
                starts_at=now.isoformat(),
                ends_at=now.isoformat(),
            ),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("ends_at", response.json()["fields"])

    def test_detail_and_patch(self):
        listing = self.create_draft()
        response = self.client.get(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["listing"]["id"], listing["id"])

        response = self.patch_json(
            self.listing_url(listing["id"]), {"featured": True}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["listing"]["featured"])

        response = self.patch_json(
            self.listing_url(listing["id"]),
            {"variants": [{"variant": self.second.pk}]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["variant_id"] for item in response.json()["listing"]["variants"]],
            [self.second.pk],
        )

    def test_publish_pause_resume_end(self):
        listing = self.create_draft()
        response = self.post_json(self.action_url(listing["id"], "publish"), {})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["listing"]["state"], "published")

        response = self.post_json(self.action_url(listing["id"], "pause"), {})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["listing"]["state"], "paused")

        response = self.post_json(self.action_url(listing["id"], "resume"), {})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["listing"]["state"], "published")

        response = self.post_json(self.action_url(listing["id"], "end"), {})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["listing"]["state"], "ended")

        response = self.post_json(self.action_url(listing["id"], "resume"), {})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "listing_state_conflict")

    def test_publish_refuses_overlap_and_invalid_campaign(self):
        first = self.create_draft()
        self.post_json(self.action_url(first["id"], "publish"), {})

        second = self.create_draft(
            variants=[{"variant": self.variant.pk}]
        )
        response = self.post_json(
            self.action_url(second["id"], "publish"), {}
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "listing_overlap")

        empty = self.create_draft(variants=[])
        response = self.post_json(
            self.action_url(empty["id"], "publish"), {}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("variants", response.json()["fields"])

    def test_published_listing_is_not_editable(self):
        listing = self.create_draft()
        self.post_json(self.action_url(listing["id"], "publish"), {})
        response = self.patch_json(
            self.listing_url(listing["id"]), {"featured": False}
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "listing_not_editable")

    def test_list_filters_and_pagination(self):
        first = self.create_draft(featured=True)
        second = self.create_draft(variants=[{"variant": self.second.pk}])
        other_product = self.make_product(
            category=self.category, name="Tábua"
        )
        other_variant = self.make_variant(
            other_product, sku="TAB-2", base_price="50.00"
        )
        third = self.create_draft(
            product=other_product,
            variants=[{"variant": other_variant.pk}],
        )

        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 3)

        response = self.client.get(f"{self.list_url}?q={self.product.name}")
        self.assertEqual(response.json()["count"], 2)

        response = self.client.get(f"{self.list_url}?featured=true")
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [first["id"]],
        )

        response = self.client.get(f"{self.list_url}?state=draft&page_size=2&page=2")
        data = response.json()
        self.assertEqual(data["count"], 3)
        self.assertEqual(data["pages"], 2)
        self.assertEqual(len(data["results"]), 1)
        self.assertIn(data["results"][0]["id"], {first["id"], second["id"], third["id"]})

        response = self.client.get(f"{self.list_url}?state=bogus")
        self.assertEqual(response.status_code, 400)

    def test_create_replays_by_operation_id(self):
        operation = "11111111-1111-4111-8111-111111111111"
        first = self.create_draft(operation_id=operation)
        second = self.create_draft(operation_id=operation)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(Listing.objects.count(), 1)
        self.assertEqual(second["operation_id"], operation)

        response = self.client.get(f"{self.list_url}?operation_id={operation}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [first["id"]],
        )

    def test_patch_uses_the_version_precondition(self):
        listing = self.create_draft()
        self.assertEqual(listing["version"], 0)

        response = self.patch_json(
            self.listing_url(listing["id"]),
            {"featured": True, "expected_version": 0},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["listing"]["version"], 1)
        self.assertTrue(response.json()["listing"]["featured"])

        response = self.patch_json(
            self.listing_url(listing["id"]),
            {"featured": False, "expected_version": 0},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "listing_version_conflict")
        detail = self.client.get(self.listing_url(listing["id"])).json()["listing"]
        self.assertTrue(detail["featured"])
        self.assertEqual(detail["version"], 1)

    def test_transition_replays_by_operation_id(self):
        listing = self.create_draft()
        operation = "22222222-2222-4222-8222-222222222222"
        first = self.post_json(
            self.action_url(listing["id"], "publish"),
            {"operation_id": operation},
        )
        second = self.post_json(
            self.action_url(listing["id"], "publish"),
            {"operation_id": operation},
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["listing"]["state"], "published")
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(), 1
        )

        response = self.post_json(
            self.action_url(listing["id"], "pause"),
            {"operation_id": operation},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "operation_conflict")

    def test_unknown_method_is_refused(self):
        listing = self.create_draft()
        response = self.delete(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 405)
