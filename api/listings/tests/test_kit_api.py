import uuid
from decimal import Decimal

from django.utils import timezone

from listings.models import (
    Listing,
    ListingKitItem,
    ListingOperation,
)
from products.services import update_variant

from .utils import ListingsAPITestCase


class ManagementKitAPITests(ListingsAPITestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.other_product = self.make_product(
            category=self.category, name="Tábua"
        )
        self.variant = self.make_variant(
            self.product, sku="KIT-A-1", label="9 polegadas", base_price="100.00"
        )
        self.second_variant = self.make_variant(
            self.product,
            sku="KIT-A-2",
            label="10 polegadas",
            base_price="120.00",
        )
        self.other_variant = self.make_variant(
            self.other_product, sku="KIT-B-1", label="Grande", base_price="80.00"
        )
        self.kit_url = f"{self.list_url}kits/"
        self.kit_detail = f"{self.kit_url}{{}}/"

    def kit_payload(self, **overrides):
        payload = {
            "kind": "kit",
            "title": "Kit Churrasco",
            "description": "Faca e tábua",
            "category": self.category.pk,
            "price": "199.90",
            "items": [
                {"variant": self.variant.pk, "quantity": 2},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        }
        payload.update(overrides)
        return payload

    def create_single(self, **extra):
        response = self.post_json(
            self.list_url,
            self.draft_payload(
                self.product,
                [{"variant": self.variant.pk}],
                **extra,
            ),
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["listing"]

    def create_kit(self, **extra):
        response = self.post_json(
            self.kit_url, self.kit_payload(**extra)
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["listing"]

    def patch_kit(self, listing_id, payload):
        return self.patch_json(
            self.kit_detail.format(listing_id), payload
        )

    def test_admin_access_and_csrf_are_required(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.kit_url).status_code, 401)
        request = self.post_json(self.kit_url, self.kit_payload())
        self.assertEqual(request.status_code, 401)

        plain = self.create_user("plain-kit@example.com", verified=True)
        self.client.force_login(plain)
        response = self.client.get(self.kit_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")
        response = self.post_json(self.kit_url, self.kit_payload())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

        self.client.force_login(self.admin)
        response = self.client.post(
            self.kit_url,
            data='{"kind":"kit"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        listing = self.create_kit()
        response = self.client.patch(
            self.kit_detail.format(listing["id"]),
            data='{"expected_version":0,"price":"299.90"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        detail = self.client.get(self.kit_detail.format(listing["id"]))
        self.assertEqual(detail.json()["listing"]["price"], "199.90")

    def test_post_creates_kit_draft_with_manual_price_and_composition(self):
        response = self.post_json(
            self.kit_url,
            self.kit_payload(
                starts_at=timezone.now().isoformat(),
                featured=True,
                sort_order=5,
            ),
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assert_private(response)
        listing = response.json()["listing"]
        self.assertEqual(listing["kind"], "kit")
        self.assertEqual(listing["state"], "draft")
        self.assertEqual(listing["version"], 0)
        self.assertEqual(listing["slug"], "kit-churrasco")
        self.assertEqual(listing["price"], "199.90")
        self.assertIsNone(listing["product"])
        self.assertTrue(listing["editable"])
        self.assertTrue(listing["featured"])
        self.assertEqual(listing["sort_order"], 5)
        self.assertEqual(listing["category"]["id"], self.category.pk)
        self.assertEqual(
            [
                (item["sku"], item["product_name"], item["quantity"])
                for item in listing["items"]
            ],
            [
                ("KIT-A-1", self.product.name, 2),
                ("KIT-B-1", self.other_product.name, 1),
            ],
        )
        kit = Listing.objects.get(pk=listing["id"])
        self.assertEqual(kit.kind, Listing.Kind.KIT)
        self.assertIsNone(kit.product_id)

    def test_post_validation_errors_and_atomicity(self):
        invalid_payloads = [
            ({"kind": "single"}, "kind"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [], "unknown": 1}, "non_field_errors"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.000", "items": []}, "price"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "0.00", "items": []}, "price"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": 10, "items": []}, "price"),
            ({"kind": "kit", "title": "Kit", "category": 999999, "price": "10.00", "items": []}, "category"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [{"variant": self.variant.pk, "quantity": 0}]}, "items"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [{"variant": self.variant.pk, "quantity": True}]}, "items"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [{"variant": self.variant.pk, "quantity": 1}, {"variant": self.variant.pk, "quantity": 2}]}, "items"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [{"variant": 999999, "quantity": 1}]}, "items"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [{"variant": self.variant.pk, "quantity": 1, "extra": 1}]}, "items"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": [{"variant": self.variant.pk, "quantity": 1} for _ in range(201)]}, "items"),
            ({"kind": "kit", "title": "Kit", "category": self.category.pk, "price": "10.00", "items": "nope"}, "items"),
        ]
        for payload, field in invalid_payloads:
            with self.subTest(field=field, payload=payload):
                response = self.post_json(self.kit_url, payload)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, response.json()["fields"])
        self.assertEqual(Listing.objects.count(), 0)
        self.assertEqual(ListingKitItem.objects.count(), 0)
        self.assertEqual(ListingOperation.objects.count(), 0)

    def test_post_requires_kind(self):
        payload = self.kit_payload()
        payload.pop("kind")
        response = self.post_json(self.kit_url, payload)
        self.assertEqual(response.status_code, 400)
        self.assertIn("kind", response.json()["fields"])

    def test_kit_list_and_legacy_management_are_isolated(self):
        single = self.create_single()
        kit = self.create_kit()
        kit_detail = self.client.get(self.kit_detail.format(kit["id"]))
        self.assertEqual(kit_detail.status_code, 200)
        self.assertEqual(kit_detail.json()["listing"]["id"], kit["id"])

        list_response = self.client.get(self.kit_url)
        self.assertEqual(list_response.status_code, 200)
        data = list_response.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual([item["id"] for item in data["results"]], [kit["id"]])
        self.assertEqual(data["results"][0]["kind"], "kit")

        legacy_list = self.client.get(self.list_url)
        self.assertEqual(legacy_list.status_code, 200)
        legacy_data = legacy_list.json()
        self.assertEqual(legacy_data["count"], 1)
        self.assertEqual(
            [item["id"] for item in legacy_data["results"]],
            [single["id"]],
        )
        self.assertEqual(
            self.client.get(self.listing_url(kit["id"])).status_code, 404
        )
        self.assertEqual(
            self.patch_kit(single["id"], {"price": "299.90", "expected_version": 0}).status_code,
            404,
        )
        response = self.patch_json(
            self.listing_url(kit["id"]),
            {"featured": True, "expected_version": 0},
        )
        self.assertEqual(response.status_code, 404)
        response = self.delete(self.listing_url(kit["id"]))
        self.assertEqual(response.status_code, 404)
        kit_row = Listing.objects.get(pk=kit["id"])
        self.assertEqual(kit_row.kit_price, Decimal("199.90"))
        self.assertFalse(kit_row.featured)
        self.assertTrue(Listing.objects.filter(pk=kit["id"]).exists())

    def test_get_detail_rejects_unknown_and_single_ids(self):
        single = self.create_single()
        self.assertEqual(
            self.client.get(self.kit_detail.format(999999)).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(self.kit_detail.format(single["id"])).status_code,
            404,
        )

    def test_patch_updates_version_composition_and_manual_price(self):
        kit = self.create_kit()
        response = self.patch_kit(
            kit["id"],
            {
                "title": "Kit Novo",
                "description": "Outra",
                "price": "249.90",
                "items": [
                    {"variant": self.second_variant.pk, "quantity": 4}
                ],
                "expected_version": 0,
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        updated = response.json()["listing"]
        self.assertEqual(updated["version"], 1)
        self.assertEqual(updated["title"], "Kit Novo")
        self.assertEqual(updated["description"], "Outra")
        self.assertEqual(updated["price"], "249.90")
        self.assertEqual(updated["slug"], kit["slug"])
        self.assertEqual(
            [
                (item["variant_id"], item["sku"], item["quantity"])
                for item in updated["items"]
            ],
            [(self.second_variant.pk, "KIT-A-2", 4)],
        )

        stale = self.patch_kit(
            kit["id"], {"price": "299.90", "expected_version": 0}
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "listing_version_conflict")
        detail = self.client.get(self.kit_detail.format(kit["id"])).json()[
            "listing"
        ]
        self.assertEqual(detail["price"], "249.90")
        self.assertEqual(detail["version"], 1)

    def test_patch_rejects_kind_swap_unknown_fields_and_bad_version(self):
        kit = self.create_kit()
        for payload, field in (
            ({"kind": "single", "expected_version": 0}, "non_field_errors"),
            ({"product": self.product.pk, "expected_version": 0}, "non_field_errors"),
            ({"variants": [], "expected_version": 0}, "non_field_errors"),
            ({"unknown": 1, "expected_version": 0}, "non_field_errors"),
            ({"expected_version": 0}, "non_field_errors"),
            ({"expected_version": None, "price": "250.00"}, "expected_version"),
            ({"expected_version": "0", "price": "250.00"}, "expected_version"),
            ({"expected_version": True, "price": "250.00"}, "expected_version"),
            ({"expected_version": -1, "price": "250.00"}, "expected_version"),
        ):
            with self.subTest(payload=payload):
                response = self.patch_kit(kit["id"], payload)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, response.json()["fields"])
        response = self.patch_kit(kit["id"], {"price": "250.00"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("expected_version", response.json()["fields"])
        detail = self.client.get(self.kit_detail.format(kit["id"])).json()[
            "listing"
        ]
        self.assertEqual(detail["version"], 0)
        self.assertEqual(detail["price"], "199.90")

    def test_operation_replay_conflict_and_receipt_lookup(self):
        operation = str(uuid.uuid4())
        first = self.create_kit(operation_id=operation)
        replay = self.create_kit(operation_id=operation)
        self.assertEqual(replay["id"], first["id"])
        self.assertEqual(Listing.objects.count(), 1)
        self.assertEqual(ListingKitItem.objects.count(), 2)
        receipt = self.client.get(
            f"{self.list_url}operations/{operation}/"
        )
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(
            receipt.json()["operation"],
            {
                "operation_id": operation,
                "kind": "create",
                "action": "create",
                "listing_id": first["id"],
                "resulting_version": None,
            },
        )
        divergent = self.post_json(
            self.kit_url,
            self.kit_payload(operation_id=operation, price="299.90"),
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")
        self.assertEqual(Listing.objects.count(), 1)

        update_operation = str(uuid.uuid4())
        response = self.patch_kit(
            first["id"],
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": update_operation,
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        response = self.patch_kit(
            first["id"],
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": update_operation,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["listing"]["version"], 1)
        self.assertEqual(
            ListingOperation.objects.filter(
                operation_id=update_operation
            ).count(),
            1,
        )
        receipt = self.client.get(
            f"{self.list_url}operations/{update_operation}/"
        ).json()["operation"]
        self.assertEqual(receipt["action"], "update")
        self.assertEqual(receipt["resulting_version"], 1)

        divergent = self.patch_kit(
            first["id"],
            {
                "featured": False,
                "expected_version": 0,
                "operation_id": update_operation,
            },
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")

    def test_component_base_price_edit_does_not_change_kit_price(self):
        kit = self.create_kit()
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "500.00"}
        )
        detail = self.client.get(self.kit_detail.format(kit["id"])).json()[
            "listing"
        ]
        self.assertEqual(detail["price"], "199.90")

    def test_legacy_publication_actions_reject_kits_without_state_change(self):
        kit = self.create_kit()
        for action in ("publish", "pause", "resume", "republish", "end"):
            with self.subTest(action=action):
                response = self.post_json(
                    self.action_url(kit["id"], action),
                    {"operation_id": str(uuid.uuid4())},
                )
                self.assertEqual(response.status_code, 409, response.content)
                self.assertIn("kit", response.json()["code"])
        row = Listing.objects.get(pk=kit["id"])
        self.assertEqual(row.state, Listing.State.DRAFT)
        self.assertEqual(row.version, 0)
        self.assertIsNone(row.published_at)
        self.assertEqual(ListingOperation.objects.count(), 0)
