import io
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from listings.models import (
    Listing,
    ListingKitItem,
    ListingOperation,
)
from products.services import update_variant

from .utils import ListingsAPITestCase

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def kit_image_bytes(size=(10, 10), color=(20, 120, 200)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@override_settings(STORAGES=STORAGES)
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

    def kit_image_url(self, listing_id):
        return f"{self.kit_url}{listing_id}/image/"

    def kit_action_url(self, listing_id, action):
        return f"{self.kit_url}{listing_id}/{action}/"

    def upload_kit_photo(self, listing_id, *, operation=None, data=None):
        operation = operation or str(uuid.uuid4())
        response = self.client.post(
            self.kit_image_url(listing_id),
            data={
                "image": SimpleUploadedFile(
                    "kit.png",
                    data if data is not None else kit_image_bytes(),
                    content_type="image/png",
                ),
                "operation_id": operation,
            },
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["image"]

    def test_admin_access_and_csrf_are_required(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.kit_url).status_code, 401)
        request = self.post_json(self.kit_url, self.kit_payload())
        self.assertEqual(request.status_code, 401)
        confirm_url = f"{self.kit_url}operations/{uuid.uuid4()}/confirm/"
        self.assertEqual(
            self.post_json(confirm_url, self.kit_payload()).status_code, 401
        )

        plain = self.create_user("plain-kit@example.com", verified=True)
        self.client.force_login(plain)
        response = self.client.get(self.kit_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")
        response = self.post_json(self.kit_url, self.kit_payload())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")
        self.assertEqual(
            self.post_json(confirm_url, self.kit_payload()).status_code, 403
        )

        self.client.force_login(self.admin)
        response = self.client.post(
            self.kit_url,
            data='{"kind":"kit"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            confirm_url,
            data=json.dumps(self.kit_payload()),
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
        stored = ListingOperation.objects.get(operation_id=operation)
        self.assertEqual(
            receipt.json()["operation"],
            {
                "operation_id": operation,
                "kind": "create",
                "action": "create",
                "listing_id": first["id"],
                "listing_kind": "kit",
                "resulting_version": None,
                "intent_signature": stored.intent_signature,
                "current_version": 0,
            },
        )
        self.assertEqual(len(stored.intent_signature), 64)
        self.assertNotIn("Kit Churrasco", receipt.content.decode())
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

    def test_kit_receipt_lookup_binds_kind_identity_and_intent(self):
        single_operation = str(uuid.uuid4())
        self.create_single(operation_id=single_operation)
        create_operation = str(uuid.uuid4())
        response = self.post_json(
            self.kit_url,
            self.kit_payload(operation_id=create_operation),
        )
        self.assertEqual(response.status_code, 201, response.content)
        kit = response.json()["listing"]
        stored_create = ListingOperation.objects.get(
            operation_id=create_operation
        )
        expected_create = {
            "operation_id": create_operation,
            "kind": "create",
            "action": "create",
            "listing_id": kit["id"],
            "listing_kind": "kit",
            "resulting_version": None,
            "intent_signature": stored_create.intent_signature,
            "current_version": 0,
        }
        self.assertEqual(response.json()["operation"], expected_create)

        kit_operation_url = f"{self.kit_url}operations/{create_operation}/"
        old_route = self.client.get(
            f"{self.list_url}operations/{create_operation}/"
        )
        self.assertEqual(old_route.status_code, 200)
        self.assertEqual(old_route.json()["operation"], expected_create)
        self.assertEqual(
            self.client.get(
                f"{self.kit_url}operations/{single_operation}/"
            ).status_code,
            404,
        )
        single_confirmation = self.post_json(
            f"{self.kit_url}operations/{single_operation}/confirm/",
            self.kit_payload(),
        )
        self.assertEqual(single_confirmation.status_code, 409)
        self.assertEqual(
            single_confirmation.json()["code"], "operation_conflict"
        )
        missing_confirmation = self.post_json(
            f"{self.kit_url}operations/{uuid.uuid4()}/confirm/",
            self.kit_payload(),
        )
        self.assertEqual(missing_confirmation.status_code, 404)
        self.assertEqual(
            missing_confirmation.json()["code"], "operation_not_found"
        )
        found = self.client.get(kit_operation_url)
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.json()["operation"], expected_create)
        self.assertIs(found.json()["verified"], False)
        valid_info = self.client.get(
            f"{kit_operation_url}?listing_id={kit['id']}"
        )
        self.assertEqual(valid_info.status_code, 200)
        self.assertEqual(valid_info.json()["operation"], expected_create)
        self.assertIs(valid_info.json()["verified"], False)
        for query, field in (
            ("listing_id=abc", "listing_id"),
            ("listing_id=0", "listing_id"),
            ("intent_signature=not-a-signature", "intent_signature"),
        ):
            with self.subTest(query=query):
                invalid = self.client.get(
                    f"{kit_operation_url}?{query}"
                )
                self.assertEqual(invalid.status_code, 400)
                self.assertIn(field, invalid.json()["fields"])
        self.assertEqual(
            self.client.get(
                f"{kit_operation_url}?listing_id={kit['id'] + 1}"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"{kit_operation_url}?intent_signature={'0' * 64}"
            ).status_code,
            404,
        )
        info_with_signature = self.client.get(
            f"{kit_operation_url}?intent_signature="
            f"{stored_create.intent_signature}"
        )
        self.assertEqual(info_with_signature.status_code, 200)
        self.assertIs(info_with_signature.json()["verified"], False)

        create_confirm_url = (
            f"{self.kit_url}operations/{create_operation}/confirm/"
        )
        confirmed_create = self.post_json(
            create_confirm_url,
            self.kit_payload(operation_id=create_operation),
        )
        self.assertEqual(
            confirmed_create.status_code, 200, confirmed_create.content
        )
        self.assertEqual(
            confirmed_create.json(),
            {"operation": expected_create, "verified": True},
        )
        divergent_create = self.post_json(
            create_confirm_url,
            self.kit_payload(
                operation_id=create_operation, price="299.90"
            ),
        )
        self.assertEqual(divergent_create.status_code, 409)
        self.assertEqual(
            divergent_create.json()["code"], "operation_conflict"
        )
        mismatched_body_operation = self.post_json(
            create_confirm_url,
            self.kit_payload(operation_id=str(uuid.uuid4())),
        )
        self.assertEqual(mismatched_body_operation.status_code, 400)
        self.assertIn(
            "operation_id", mismatched_body_operation.json()["fields"]
        )

        update_operation = str(uuid.uuid4())
        response = self.patch_kit(
            kit["id"],
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": update_operation,
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        stored_update = ListingOperation.objects.get(
            operation_id=update_operation
        )
        expected_update = {
            "operation_id": update_operation,
            "kind": "action",
            "action": "update",
            "listing_id": kit["id"],
            "listing_kind": "kit",
            "resulting_version": 1,
            "intent_signature": stored_update.intent_signature,
            "current_version": 1,
        }
        self.assertEqual(response.json()["operation"], expected_update)

        update_url = f"{self.kit_url}operations/{update_operation}/"
        missing = self.client.get(update_url)
        self.assertEqual(missing.status_code, 400)
        self.assertIn("listing_id", missing.json()["fields"])
        self.assertEqual(
            self.client.get(
                f"{update_url}?listing_id={kit['id'] + 1}"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"{update_url}?listing_id={kit['id']}"
                f"&intent_signature={'0' * 64}"
            ).status_code,
            404,
        )
        confirmed = self.client.get(
            f"{update_url}?listing_id={kit['id']}"
            f"&intent_signature={stored_update.intent_signature}"
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["operation"], expected_update)
        self.assertIs(confirmed.json()["verified"], False)
        update_confirm_url = (
            f"{self.kit_url}{kit['id']}/operations/"
            f"{update_operation}/confirm/"
        )
        confirmed_update = self.post_json(
            update_confirm_url,
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": update_operation,
            },
        )
        self.assertEqual(
            confirmed_update.status_code, 200, confirmed_update.content
        )
        self.assertEqual(
            confirmed_update.json(),
            {"operation": expected_update, "verified": True},
        )
        divergent_update = self.post_json(
            update_confirm_url,
            {"featured": False, "expected_version": 0},
        )
        self.assertEqual(divergent_update.status_code, 409)
        self.assertEqual(
            divergent_update.json()["code"], "operation_conflict"
        )
        wrong_listing = self.post_json(
            f"{self.kit_url}{kit['id'] + 1}/operations/"
            f"{update_operation}/confirm/",
            {"featured": True, "expected_version": 0},
        )
        self.assertEqual(wrong_listing.status_code, 409)
        missing_expected = self.post_json(
            update_confirm_url, {"featured": True}
        )
        self.assertEqual(missing_expected.status_code, 400)
        self.assertIn(
            "expected_version", missing_expected.json()["fields"]
        )

    def test_unsigned_legacy_kit_receipt_is_not_confirmed(self):
        kit = self.create_kit()
        operation = str(uuid.uuid4())
        ListingOperation.objects.create(
            listing=Listing.objects.get(pk=kit["id"]),
            action="update",
            operation_id=operation,
            intent_signature=None,
            resulting_version=None,
        )
        legacy = self.client.get(f"{self.list_url}operations/{operation}/")
        self.assertEqual(legacy.status_code, 200)
        self.assertEqual(legacy.json()["operation"]["listing_kind"], "kit")
        self.assertIsNone(legacy.json()["operation"]["intent_signature"])
        self.assertEqual(
            self.client.get(
                f"{self.kit_url}operations/{operation}/"
                f"?listing_id={kit['id']}"
            ).status_code,
            404,
        )
        rejected_confirm = self.post_json(
            f"{self.kit_url}{kit['id']}/operations/{operation}/confirm/",
            {"featured": True, "expected_version": 0},
        )
        self.assertEqual(rejected_confirm.status_code, 409)
        self.assertEqual(
            rejected_confirm.json()["code"], "operation_conflict"
        )
        rejected = self.patch_kit(
            kit["id"],
            {
                "featured": True,
                "expected_version": 0,
                "operation_id": operation,
            },
        )
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()["code"], "operation_conflict")

    def test_replay_after_later_edit_identifies_original_receipt_and_current_state(self):
        kit = self.create_kit()
        operation_a = str(uuid.uuid4())
        changes_a = {
            "title": "Versão A",
            "description": "A",
            "price": "249.90",
            "featured": True,
            "items": [
                {"variant": self.second_variant.pk, "quantity": 4}
            ],
            "expected_version": 0,
            "operation_id": operation_a,
        }
        first = self.patch_kit(kit["id"], changes_a)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.json()["listing"]["version"], 1)
        self.assertEqual(
            first.json()["operation"]["resulting_version"], 1
        )
        self.assertEqual(first.json()["operation"]["current_version"], 1)

        operation_b = str(uuid.uuid4())
        changes_b = {
            "title": "Versão B",
            "description": "B",
            "price": "299.90",
            "featured": False,
            "items": [
                {"variant": self.other_variant.pk, "quantity": 3}
            ],
            "expected_version": 1,
            "operation_id": operation_b,
        }
        second = self.patch_kit(kit["id"], changes_b)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(second.json()["listing"]["version"], 2)
        self.assertEqual(
            second.json()["operation"]["resulting_version"], 2
        )
        self.assertEqual(
            second.json()["operation"]["current_version"], 2
        )

        replay = self.patch_kit(kit["id"], changes_a)
        self.assertEqual(replay.status_code, 200, replay.content)
        data = replay.json()
        current = data["listing"]
        self.assertEqual(current["version"], 2)
        self.assertEqual(current["title"], "Versão B")
        self.assertEqual(current["description"], "B")
        self.assertEqual(current["price"], "299.90")
        self.assertFalse(current["featured"])
        self.assertEqual(
            [
                (item["variant_id"], item["quantity"])
                for item in current["items"]
            ],
            [(self.other_variant.pk, 3)],
        )
        stored_a = ListingOperation.objects.get(
            operation_id=operation_a
        )
        stored_b = ListingOperation.objects.get(
            operation_id=operation_b
        )
        self.assertNotEqual(
            stored_a.intent_signature, stored_b.intent_signature
        )
        expected_receipt = {
            "operation_id": operation_a,
            "kind": "action",
            "action": "update",
            "listing_id": kit["id"],
            "listing_kind": "kit",
            "resulting_version": 1,
            "intent_signature": stored_a.intent_signature,
            "current_version": 2,
        }
        self.assertEqual(data["operation"], expected_receipt)
        self.assertEqual(
            ListingOperation.objects.filter(listing_id=kit["id"]).count(),
            2,
        )
        legacy = self.client.get(
            f"{self.list_url}operations/{operation_a}/"
        )
        self.assertEqual(legacy.status_code, 200)
        self.assertEqual(legacy.json()["operation"], expected_receipt)
        informational = self.client.get(
            f"{self.kit_url}operations/{operation_a}/"
            f"?listing_id={kit['id']}"
        )
        self.assertEqual(informational.status_code, 200)
        self.assertEqual(
            informational.json()["operation"], expected_receipt
        )
        self.assertIs(informational.json()["verified"], False)
        confirm_url = (
            f"{self.kit_url}{kit['id']}/operations/"
            f"{operation_a}/confirm/"
        )
        confirmed = self.post_json(confirm_url, changes_a)
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.assertEqual(
            confirmed.json(),
            {"operation": expected_receipt, "verified": True},
        )
        divergent_confirm = self.post_json(
            confirm_url, {**changes_a, "price": "259.90"}
        )
        self.assertEqual(divergent_confirm.status_code, 409)
        self.assertEqual(
            divergent_confirm.json()["code"], "operation_conflict"
        )
        row = Listing.objects.get(pk=kit["id"])
        self.assertEqual(row.version, 2)
        self.assertEqual(row.kit_title, "Versão B")
        self.assertEqual(
            ListingOperation.objects.filter(listing_id=kit["id"]).count(),
            2,
        )

        divergent = self.patch_kit(
            kit["id"], {**changes_a, "price": "259.90"}
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")
        row = Listing.objects.get(pk=kit["id"])
        self.assertEqual(row.version, 2)
        self.assertEqual(row.kit_title, "Versão B")
        self.assertEqual(row.kit_price, Decimal("299.90"))

    def test_kit_publish_requires_photo_and_lifecycle_actions_are_idempotent(self):
        kit = self.create_kit()
        publish_url = self.kit_action_url(kit["id"], "publish")
        missing_photo = self.post_json(
            publish_url, {"operation_id": str(uuid.uuid4())}
        )
        self.assertEqual(missing_photo.status_code, 400)
        self.assertIn("image", missing_photo.json()["fields"])
        row = Listing.objects.get(pk=kit["id"])
        self.assertEqual(row.state, Listing.State.DRAFT)
        self.assertEqual(row.version, 0)

        image = self.upload_kit_photo(kit["id"])
        publish_operation = str(uuid.uuid4())
        published = self.post_json(
            publish_url, {"operation_id": publish_operation}
        )
        self.assertEqual(published.status_code, 200, published.content)
        self.assertEqual(published.json()["listing"]["state"], "published")
        self.assertEqual(published.json()["listing"]["version"], 1)
        self.assertEqual(published.json()["listing"]["image"]["id"], image["id"])
        self.assertEqual(
            published.json()["operation"]["action"], "publish"
        )
        replay = self.post_json(
            publish_url, {"operation_id": publish_operation}
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["listing"]["version"], 1)
        self.assertEqual(
            ListingOperation.objects.filter(
                operation_id=publish_operation
            ).count(),
            1,
        )

        confirm_url = (
            f"{self.kit_url}{kit['id']}/actions/publish/operations/"
            f"{publish_operation}/confirm/"
        )
        confirmed = self.post_json(
            confirm_url, {"operation_id": publish_operation}
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.assertIs(confirmed.json()["verified"], True)
        self.assertEqual(
            confirmed.json()["operation"]["listing_kind"], "kit"
        )
        wrong_action = self.post_json(
            f"{self.kit_url}{kit['id']}/actions/pause/operations/"
            f"{publish_operation}/confirm/",
            {},
        )
        self.assertEqual(wrong_action.status_code, 409)

        paused = self.post_json(
            self.kit_action_url(kit["id"], "pause"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(paused.status_code, 200, paused.content)
        self.assertEqual(paused.json()["listing"]["state"], "paused")
        self.assertEqual(paused.json()["listing"]["version"], 2)
        resumed = self.post_json(
            self.kit_action_url(kit["id"], "resume"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(resumed.status_code, 200, resumed.content)
        self.assertEqual(resumed.json()["listing"]["state"], "published")
        self.assertEqual(resumed.json()["listing"]["version"], 3)
        ended = self.post_json(
            self.kit_action_url(kit["id"], "end"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(ended.status_code, 200, ended.content)
        self.assertEqual(ended.json()["listing"]["state"], "ended")
        self.assertEqual(ended.json()["listing"]["version"], 4)

        no_csrf = self.client.post(
            publish_url,
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(no_csrf.status_code, 403)
        self.assertEqual(no_csrf.json()["code"], "csrf_failed")

    def test_republish_ended_kit_action_and_confirmation(self):
        kit = self.create_kit()
        self.upload_kit_photo(kit["id"])
        published = self.post_json(
            self.kit_action_url(kit["id"], "publish"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(published.status_code, 200, published.content)
        ended = self.post_json(
            self.kit_action_url(kit["id"], "end"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(ended.status_code, 200, ended.content)
        self.assertEqual(ended.json()["listing"]["state"], "ended")

        operation = str(uuid.uuid4())
        republished = self.post_json(
            self.kit_action_url(kit["id"], "republish"),
            {"operation_id": operation},
        )
        self.assertEqual(republished.status_code, 200, republished.content)
        self.assertEqual(republished.json()["listing"]["state"], "published")
        self.assertEqual(republished.json()["listing"]["version"], 3)
        self.assertEqual(
            republished.json()["operation"]["action"], "republish"
        )
        replay = self.post_json(
            self.kit_action_url(kit["id"], "republish"),
            {"operation_id": operation},
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["listing"]["version"], 3)
        confirmed = self.post_json(
            f"{self.kit_url}{kit['id']}/actions/republish/operations/"
            f"{operation}/confirm/",
            {"operation_id": operation},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.assertIs(confirmed.json()["verified"], True)

        draft = self.create_kit(title="Kit Rascunho")
        invalid = self.post_json(
            self.kit_action_url(draft["id"], "republish"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(invalid.status_code, 409)
        self.assertEqual(invalid.json()["code"], "listing_state_conflict")

    def test_kit_scheduled_action_and_old_single_routes_remain_blocked(self):
        kit = self.create_kit(
            starts_at=(timezone.now() + timedelta(days=2)).isoformat()
        )
        self.upload_kit_photo(kit["id"])
        response = self.post_json(
            self.kit_action_url(kit["id"], "publish"),
            {"operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["listing"]["state"], "scheduled")
        row = Listing.objects.get(pk=kit["id"])
        self.assertIsNotNone(row.published_at)
        self.assertIsNone(row.exposed_at)

        for action in ("publish", "pause", "resume", "republish", "end"):
            with self.subTest(action=action):
                legacy = self.post_json(
                    self.action_url(kit["id"], action),
                    {"operation_id": str(uuid.uuid4())},
                )
                self.assertEqual(legacy.status_code, 409)
                self.assertIn("kit", legacy.json()["code"])
        patch = self.patch_json(
            self.listing_url(kit["id"]),
            {"featured": True, "expected_version": 0},
        )
        self.assertEqual(patch.status_code, 404)
        self.assertEqual(
            self.delete(self.listing_url(kit["id"])).status_code, 404
        )
        row.refresh_from_db()
        self.assertEqual(row.state, Listing.State.SCHEDULED)

    def test_kit_list_filters_search_and_image_serialization(self):
        draft = self.create_kit()
        published = self.create_kit(title="Kit Publicado")
        self.upload_kit_photo(published["id"])
        self.post_json(
            self.kit_action_url(published["id"], "publish"),
            {"operation_id": str(uuid.uuid4())},
        )
        response = self.client.get(f"{self.kit_url}?group=drafts")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [draft["id"]],
        )
        response = self.client.get(f"{self.kit_url}?q=Publicado")
        self.assertEqual(response.status_code, 200)
        data = response.json()["results"][0]
        self.assertEqual(data["id"], published["id"])
        self.assertIsNotNone(data["image"])
        self.assertIn(
            f"/api/management/listings/kits/{published['id']}/image/",
            data["image"]["url"],
        )

    def test_kit_operation_listing_id_validation_never_500s(self):
        operation = str(uuid.uuid4())
        kit = self.create_kit(operation_id=operation)
        url = f"{self.kit_url}operations/{operation}/"
        invalid_values = [
            "",
            "-1",
            "0",
            "abc",
            quote("²"),
            "9223372036854775808",
            "9" * 5000,
            "0" * 5000,
        ]
        for raw in invalid_values:
            with self.subTest(raw=raw[:24], length=len(raw)):
                response = self.client.get(f"{url}?listing_id={raw}")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()["code"], "validation_error"
                )
                self.assertIn("listing_id", response.json()["fields"])
        valid = self.client.get(f"{url}?listing_id={kit['id']}")
        self.assertEqual(valid.status_code, 200)
        self.assertIs(valid.json()["verified"], False)

        update_operation = str(uuid.uuid4())
        for raw in (quote("²"), "9" * 5000):
            with self.subTest(confirm_path=raw[:24], length=len(raw)):
                response = self.post_json(
                    f"{self.kit_url}{raw}/operations/"
                    f"{update_operation}/confirm/",
                    {"featured": True, "expected_version": 0},
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()["code"], "validation_error"
                )
                self.assertIn("listing_id", response.json()["fields"])

    def test_component_base_price_edit_does_not_change_kit_price(self):
        kit = self.create_kit()
        update_variant(
            self.product.pk, self.variant.pk, {"base_price": "500.00"}
        )
        detail = self.client.get(self.kit_detail.format(kit["id"])).json()[
            "listing"
        ]
        self.assertEqual(detail["price"], "199.90")

    def test_kit_shipping_profile_create_patch_clear_and_serialize(self):
        kit = self.create_kit(
            shipping_weight_kg="2.500",
            shipping_length_cm="40.00",
            shipping_width_cm="20.00",
            shipping_height_cm="10.00",
        )
        self.assertEqual(kit["shipping_weight_kg"], "2.500")
        self.assertEqual(kit["shipping_length_cm"], "40.00")
        self.assertEqual(kit["shipping_width_cm"], "20.00")
        self.assertEqual(kit["shipping_height_cm"], "10.00")

        updated = self.patch_kit(
            kit["id"],
            {
                "expected_version": 0,
                "shipping_width_cm": "21.00",
                "shipping_height_cm": None,
            },
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        data = updated.json()["listing"]
        self.assertEqual(data["shipping_weight_kg"], "2.500")
        self.assertEqual(data["shipping_width_cm"], "21.00")
        self.assertIsNone(data["shipping_height_cm"])
        self.assertEqual(data["price"], "199.90")
        self.assertEqual(data["state"], "draft")
        self.assertEqual(len(data["items"]), 2)

        draft = self.create_kit(
            title="Kit sem perfil",
            shipping_weight_kg=None,
        )
        self.assertIsNone(draft["shipping_weight_kg"])
        self.assertIsNone(draft["shipping_length_cm"])
        self.assertIsNone(draft["shipping_width_cm"])
        self.assertIsNone(draft["shipping_height_cm"])

        invalid = self.patch_kit(
            kit["id"],
            {"expected_version": 1, "shipping_weight_kg": "2,500"},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("shipping_weight_kg", invalid.json()["fields"])

        unknown = self.patch_kit(
            kit["id"],
            {"expected_version": 1, "shipping_volume_cm3": "10.00"},
        )
        self.assertEqual(unknown.status_code, 400)
        self.assertIn("non_field_errors", unknown.json()["fields"])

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
