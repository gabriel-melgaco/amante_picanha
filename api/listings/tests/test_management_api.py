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

        response = self.client.get(
            f"{self.list_url}operations/77777777-7777-4777-8777-777777777777/"
        )
        self.assertEqual(response.status_code, 403)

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
            self.listing_url(listing["id"]),
            {"featured": True, "expected_version": 0},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["listing"]["featured"])
        self.assertEqual(response.json()["listing"]["version"], 1)

        response = self.patch_json(
            self.listing_url(listing["id"]),
            {
                "variants": [{"variant": self.second.pk}],
                "expected_version": 1,
            },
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
            self.listing_url(listing["id"]),
            {"featured": False, "expected_version": 0},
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

        divergent = self.post_json(
            self.list_url,
            self.draft_payload(
                self.product,
                [self.variant, self.second],
                operation_id=operation,
                featured=True,
            ),
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")
        self.assertEqual(Listing.objects.count(), 1)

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

    def test_patch_requires_a_valid_expected_version(self):
        listing = self.create_draft()
        for payload in (
            {"featured": True},
            {"featured": True, "expected_version": None},
            {"featured": True, "expected_version": "0"},
            {"featured": True, "expected_version": True},
            {"featured": True, "expected_version": -1},
        ):
            response = self.patch_json(self.listing_url(listing["id"]), payload)
            self.assertEqual(response.status_code, 400, payload)
            self.assertIn("expected_version", response.json()["fields"])
        detail = self.client.get(self.listing_url(listing["id"])).json()["listing"]
        self.assertFalse(detail["featured"])
        self.assertEqual(detail["version"], 0)

    def test_operation_receipt_endpoint_is_private_and_exact(self):
        operation = "33333333-3333-4333-8333-333333333333"
        listing = self.create_draft(operation_id=operation)
        url = f"{self.list_url}operations/{operation}/"

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)
        self.make_admin("other-listings-admin@example.com")
        self.client.force_login(self.admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        stored = ListingOperation.objects.get(operation_id=operation)
        self.assertEqual(response.json()["operation"], {
            "operation_id": operation,
            "kind": "create",
            "action": "create",
            "listing_id": listing["id"],
            "listing_kind": "single",
            "resulting_version": None,
            "intent_signature": stored.intent_signature,
            "current_version": 0,
        })
        self.assertEqual(len(stored.intent_signature), 64)

        action_operation = "44444444-4444-4444-8444-444444444444"
        response = self.post_json(
            self.action_url(listing["id"], "publish"),
            {"operation_id": action_operation},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(
            f"{self.list_url}operations/{action_operation}/"
        )
        self.assertEqual(response.status_code, 200)
        operation_data = response.json()["operation"]
        self.assertEqual(operation_data["kind"], "action")
        self.assertEqual(operation_data["action"], "publish")
        self.assertEqual(operation_data["listing_id"], listing["id"])
        self.assertEqual(operation_data["listing_kind"], "single")
        self.assertEqual(operation_data["resulting_version"], 1)
        self.assertEqual(operation_data["current_version"], 1)
        self.assertEqual(
            operation_data["intent_signature"],
            ListingOperation.objects.get(
                operation_id=action_operation
            ).intent_signature,
        )

        response = self.client.get(
            f"{self.list_url}operations/55555555-5555-4555-8555-555555555555/"
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "operation_not_found")

    def test_update_operation_is_idempotent_over_http(self):
        listing = self.create_draft()
        operation = "66666666-6666-4666-8666-666666666666"
        invalid_replay = self.patch_json(
            self.listing_url(listing["id"]),
            {
                "featured": True,
                "expected_version": None,
                "operation_id": operation,
            },
        )
        self.assertEqual(invalid_replay.status_code, 400)
        self.assertIn("expected_version", invalid_replay.json()["fields"])

        first = self.patch_json(
            self.listing_url(listing["id"]),
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": operation,
            },
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["listing"]["version"], 1)

        replay = self.patch_json(
            self.listing_url(listing["id"]),
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": operation,
            },
        )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["listing"]["featured"])
        self.assertEqual(replay.json()["listing"]["version"], 1)

        divergent = self.patch_json(
            self.listing_url(listing["id"]),
            {
                "featured": False,
                "expected_version": 0,
                "operation_id": operation,
            },
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")
        detail = self.client.get(self.listing_url(listing["id"])).json()["listing"]
        self.assertTrue(detail["featured"])
        self.assertEqual(detail["version"], 1)
        receipt = self.client.get(
            f"{self.list_url}operations/{operation}/"
        ).json()["operation"]
        self.assertEqual(receipt["action"], "update")
        self.assertEqual(receipt["resulting_version"], 1)
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(), 1
        )

    def test_unknown_method_is_refused(self):
        listing = self.create_draft()
        response = self.put_json(self.listing_url(listing["id"]), {})
        self.assertEqual(response.status_code, 405)

    def test_republish_ended_listing_with_receipt_replay(self):
        listing = self.create_draft()
        self.post_json(self.action_url(listing["id"], "publish"), {})
        self.post_json(self.action_url(listing["id"], "end"), {})
        operation = "77777777-7777-4777-8777-777777777777"
        response = self.post_json(
            self.action_url(listing["id"], "republish"),
            {"operation_id": operation},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["listing"]["state"], "published")

        replay = self.post_json(
            self.action_url(listing["id"], "republish"),
            {"operation_id": operation},
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["listing"]["state"], "published")
        receipt = self.client.get(
            f"{self.list_url}operations/{operation}/"
        ).json()["operation"]
        self.assertEqual(receipt["action"], "republish")
        self.assertEqual(
            ListingOperation.objects.filter(operation_id=operation).count(), 1
        )

        draft = self.create_draft(
            product=self.make_product(category=self.category, name="Rascunho"),
            variants=[],
        )
        response = self.post_json(
            self.action_url(draft["id"], "republish"), {}
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "listing_state_conflict")

    def test_delete_only_ended_listing_and_require_csrf(self):
        listing = self.create_draft()
        response = self.delete(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "listing_state_conflict")
        self.assertTrue(Listing.objects.filter(pk=listing["id"]).exists())

        self.post_json(self.action_url(listing["id"], "publish"), {})
        response = self.delete(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Listing.objects.filter(pk=listing["id"]).exists())

        self.post_json(self.action_url(listing["id"], "end"), {})
        response = self.client.delete(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Listing.objects.filter(pk=listing["id"]).exists())

        response = self.delete(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "deleted": True,
            "id": listing["id"],
        })
        self.assertFalse(Listing.objects.filter(pk=listing["id"]).exists())
        response = self.delete(self.listing_url(listing["id"]))
        self.assertEqual(response.status_code, 404)

    def test_list_group_filters(self):
        draft = self.create_draft(variants=[{"variant": self.variant.pk}])
        other_product = self.make_product(
            category=self.category, name="Publicado"
        )
        other_variant = self.make_variant(
            other_product, sku="PUB-1", base_price="50.00"
        )
        published = self.create_draft(
            product=other_product,
            variants=[{"variant": other_variant.pk}],
        )
        self.post_json(self.action_url(published["id"], "publish"), {})
        ended_product = self.make_product(
            category=self.category, name="Encerrado"
        )
        ended_variant = self.make_variant(
            ended_product, sku="END-1", base_price="60.00"
        )
        ended = self.create_draft(
            product=ended_product,
            variants=[{"variant": ended_variant.pk}],
        )
        self.post_json(self.action_url(ended["id"], "publish"), {})
        self.post_json(self.action_url(ended["id"], "end"), {})

        for group, expected_id in (
            ("published", published["id"]),
            ("drafts", draft["id"]),
            ("ended", ended["id"]),
        ):
            response = self.client.get(f"{self.list_url}?group={group}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                [item["id"] for item in response.json()["results"]],
                [expected_id],
            )

        response = self.client.get(f"{self.list_url}?group=bogus")
        self.assertEqual(response.status_code, 400)
