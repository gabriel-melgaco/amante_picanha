import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from django.utils import timezone

from categories.services import create_category
from listings.kit_services import (
    create_kit_draft,
    end_kit,
    pause_kit,
    publish_kit,
)
from listings.models import Listing
from listings.services import create_listing, publish_listing
from listings.views import public_access
from products.models import ImageAsset, Variant
from products.services import create_product, create_variant

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


@override_settings(STORAGES=STORAGES)
class KitPublicExposureTests(TestCase):
    def setUp(self):
        self.category = create_category(
            name="Facas", slug="facas-kits-publico"
        )
        self.kit_category = create_category(
            name="Kits", slug="kits-publico"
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
            attributes={"aço": "carbono"},
        )
        self.other_variant = create_variant(
            self.other_product.pk,
            sku="KIT-P-TABUA",
            label="Grande",
            base_price="80.00",
        )
        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=2)
        Variant.objects.filter(pk=self.other_variant.pk).update(
            stock_quantity=1
        )
        self.single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        self.single = publish_listing(self.single.pk)
        self.kit = create_kit_draft(
            title="Kit Secreto",
            description="Não deve aparecer",
            category_id=self.kit_category.pk,
            price="199.90",
            items=[
                {"variant": self.variant.pk, "quantity": 2},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        )

    def attach_photo(self, kit):
        asset = ImageAsset.objects.create(
            operation_id=uuid.uuid4(),
            kit=kit,
            storage_key=default_storage.save(
                f"kits/{uuid.uuid4().hex}.png",
                ContentFile(b"public-kit-image"),
            ),
            content_type="image/png",
            byte_size=17,
            width=1,
            height=1,
            sha256="d" * 64,
        )
        kit.image = asset
        kit.save(update_fields=["image"])
        kit.refresh_from_db()
        return asset

    def publish_kit_with_photo(self, kit, **kwargs):
        self.attach_photo(kit)
        return publish_kit(kit.pk, **kwargs)

    def test_public_list_search_detail_and_images_never_expose_drafts(self):
        self.attach_photo(self.kit)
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

    def test_published_kit_appears_with_own_identity_items_and_no_false_discount(self):
        self.publish_kit_with_photo(self.kit)

        response = self.client.get("/api/listings/")
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual(len(results), 2)
        item = next(row for row in results if row["slug"] == self.kit.slug)
        self.assertEqual(item["kind"], "kit")
        self.assertEqual(item["title"], "Kit Secreto")
        self.assertEqual(item["description"], "Não deve aparecer")
        self.assertEqual(item["category"]["slug"], self.kit_category.slug)
        self.assertIsNone(item["product"])
        self.assertIn(
            f"/api/listings/{self.kit.slug}/image/", item["image"]["url"]
        )
        self.assertEqual(item["price_from"], "199.90")
        self.assertEqual(item["base_price_from"], "280.00")
        self.assertEqual(item["discount_percent"], "28.61")
        self.assertFalse(item["sold_out"])
        self.assertEqual(
            item["items"],
            [
                {
                    "product": {
                        "id": self.product.pk,
                        "name": self.product.name,
                    },
                    "variant": {
                        "id": self.variant.pk,
                        "label": "9 polegadas",
                        "attributes": {"aço": "carbono"},
                    },
                    "quantity": 2,
                },
                {
                    "product": {
                        "id": self.other_product.pk,
                        "name": self.other_product.name,
                    },
                    "variant": {
                        "id": self.other_variant.pk,
                        "label": "Grande",
                        "attributes": {},
                    },
                    "quantity": 1,
                },
            ],
        )

        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertEqual(detail["kind"], "kit")
        self.assertIsNone(detail["notice"])
        self.assertEqual(detail["price_from"], "199.90")
        self.assertEqual(detail["base_price_from"], "280.00")
        self.assertEqual(detail["discount_percent"], "28.61")
        self.assertEqual(detail["items"], item["items"])
        for forbidden in (
            "stock_quantity",
            "is_active",
            "sku",
            "offer_price",
            "effective_price",
            "commercial_limit",
        ):
            self.assertNotIn(forbidden, str(detail))
        self.assertNotIn("base_price", str(detail["items"]))

        served = self.client.get(
            f"/api/listings/{self.kit.slug}/image/"
        )
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertEqual(
            b"".join(served.streaming_content), b"public-kit-image"
        )

    def test_kit_without_savings_does_not_show_false_discount(self):
        kit = create_kit_draft(
            title="Kit Sem Desconto",
            description="Custo igual",
            category_id=self.kit_category.pk,
            price="300.00",
            items=[
                {"variant": self.variant.pk, "quantity": 2},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        )
        self.publish_kit_with_photo(kit)
        payload = self.client.get(
            f"/api/listings/{kit.slug}/"
        ).json()["listing"]
        self.assertEqual(payload["price_from"], "300.00")
        self.assertIsNone(payload["base_price_from"])
        self.assertIsNone(payload["discount_percent"])

    def test_category_search_featured_and_kind_discrimination(self):
        self.publish_kit_with_photo(self.kit)
        self.kit.featured = True
        self.kit.save(update_fields=["featured"])

        by_kit_category = self.client.get(
            f"/api/listings/?category={self.kit_category.slug}"
        ).json()
        self.assertEqual(
            [row["slug"] for row in by_kit_category["results"]],
            [self.kit.slug],
        )
        by_product_category = self.client.get(
            f"/api/listings/?category={self.category.slug}"
        ).json()
        self.assertEqual(
            [row["slug"] for row in by_product_category["results"]],
            [self.single.slug],
        )
        self.assertEqual(
            by_product_category["results"][0]["kind"], "single"
        )

        searched = self.client.get("/api/listings/?q=Secreto").json()
        self.assertEqual(
            [row["slug"] for row in searched["results"]],
            [self.kit.slug],
        )
        by_component = self.client.get(
            "/api/listings/?q=Tábua"
        ).json()
        self.assertIn(self.kit.slug, [row["slug"] for row in by_component["results"]])

        featured = self.client.get(
            "/api/listings/?featured=true"
        ).json()
        self.assertEqual(
            [row["slug"] for row in featured["results"]],
            [self.kit.slug],
        )
        self.kit.featured = False
        self.kit.save(update_fields=["featured"])
        self.single.featured = True
        self.single.save(update_fields=["featured"])
        featured = self.client.get(
            "/api/listings/?featured=true"
        ).json()
        self.assertEqual(
            [row["slug"] for row in featured["results"]],
            [self.single.slug],
        )

    def test_insufficient_component_stock_keeps_kit_visible_sold_out(self):
        self.publish_kit_with_photo(self.kit)
        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=1)
        response = self.client.get("/api/listings/")
        item = next(
            row for row in response.json()["results"]
            if row["slug"] == self.kit.slug
        )
        self.assertTrue(item["sold_out"])
        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertTrue(detail["sold_out"])
        self.assertEqual(len(detail["items"]), 2)

        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=0)
        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertTrue(detail["sold_out"])
        self.assertEqual(
            self.client.get("/api/listings/").json()["count"], 2
        )

    def test_category_or_component_deactivation_follows_eligibility_and_history(self):
        self.publish_kit_with_photo(self.kit)
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/"
            ).status_code,
            200,
        )
        self.kit.refresh_from_db()
        self.assertIsNotNone(self.kit.exposed_at)

        self.kit_category.is_active = False
        self.kit_category.save(update_fields=["is_active"])
        listed = self.client.get("/api/listings/").json()
        self.assertEqual(
            [row["slug"] for row in listed["results"]],
            [self.single.slug],
        )
        detail_response = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        )
        self.assertEqual(detail_response.status_code, 200)
        detail = detail_response.json()["listing"]
        self.assertEqual(detail["notice"], "unavailable")
        self.assertIsNone(detail["price_from"])
        self.assertIsNone(detail["image"])
        self.assertEqual(detail["items"], [])
        self.assertNotIn("Tábua Pública", str(detail))
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/image/"
            ).status_code,
            404,
        )

        self.kit_category.is_active = True
        self.kit_category.save(update_fields=["is_active"])
        Variant.objects.filter(pk=self.variant.pk).update(is_active=False)
        listed = self.client.get("/api/listings/").json()
        self.assertEqual(
            [row["slug"] for row in listed["results"]],
            [self.single.slug],
        )
        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertEqual(detail["notice"], "unavailable")
        self.assertEqual(detail["items"], [])
        self.assertIsNone(detail["image"])

    def test_ended_kit_history_is_minimal_and_image_is_private(self):
        self.publish_kit_with_photo(self.kit)
        end_kit(self.kit.pk)
        response = self.client.get(f"/api/listings/{self.kit.slug}/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()["listing"]
        self.assertEqual(payload["notice"], "ended")
        self.assertEqual(payload["kind"], "kit")
        self.assertEqual(payload["description"], "")
        self.assertIsNone(payload["price_from"])
        self.assertIsNone(payload["base_price_from"])
        self.assertIsNone(payload["discount_percent"])
        self.assertIsNone(payload["image"])
        self.assertEqual(payload["items"], [])
        self.assertTrue(payload["sold_out"])
        self.assertNotIn("Não deve aparecer", response.content.decode())
        self.assertNotIn("Tábua Pública", response.content.decode())
        self.assertEqual(
            self.client.get(
                f"/api/listings/{self.kit.slug}/image/"
            ).status_code,
            404,
        )

    def test_scheduled_or_paused_before_exposure_never_gets_history(self):
        future = timezone.now() + timedelta(days=2)
        scheduled = create_kit_draft(
            title="Kit Agendado",
            description="Agenda",
            category_id=self.kit_category.pk,
            price="249.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
            starts_at=future.isoformat(),
        )
        self.attach_photo(scheduled)
        publish_kit(scheduled.pk)
        self.assertEqual(
            self.client.get(
                f"/api/listings/{scheduled.slug}/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{scheduled.slug}/image/"
            ).status_code,
            404,
        )
        pause_kit(scheduled.pk)
        scheduled.refresh_from_db()
        self.assertIsNone(scheduled.exposed_at)
        self.assertEqual(
            self.client.get(
                f"/api/listings/{scheduled.slug}/"
            ).status_code,
            404,
        )
        self.assertFalse(
            Listing.objects.get(pk=scheduled.pk).exposed_at is not None
        )
        self.assertIsNone(public_access(scheduled))
        self.assertEqual(
            self.client.get(
                f"/api/listings/{scheduled.slug}/image/"
            ).status_code,
            404,
        )

    def test_public_list_marks_only_rows_returned_by_the_filtered_page(self):
        base = timezone.now()
        start = base + timedelta(hours=1)
        kit_a = create_kit_draft(
            title="Kit Agenda A",
            description="Agenda",
            category_id=self.kit_category.pk,
            price="249.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
            starts_at=start.isoformat(),
        )
        kit_b = create_kit_draft(
            title="Kit Agenda B",
            description="Agenda",
            category_id=self.kit_category.pk,
            price="249.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
            starts_at=start.isoformat(),
        )
        self.attach_photo(kit_a)
        self.attach_photo(kit_b)
        publish_kit(kit_a.pk, now=base)
        publish_kit(kit_b.pk, now=base)
        Listing.objects.update(exposed_at=None)
        moment = start + timedelta(minutes=5)

        with patch("django.utils.timezone.now", return_value=moment):
            first = self.client.get("/api/listings/?page=1&page_size=1").json()
            self.assertEqual(first["count"], 3)
            self.assertEqual(first["pages"], 3)
            self.assertEqual(
                [row["slug"] for row in first["results"]], [kit_b.slug]
            )
            self.assertIsNotNone(
                Listing.objects.get(pk=kit_b.pk).exposed_at
            )
            self.assertIsNone(Listing.objects.get(pk=kit_a.pk).exposed_at)
            self.assertIsNone(Listing.objects.get(pk=self.single.pk).exposed_at)

            second = self.client.get("/api/listings/?page=2&page_size=1").json()
            self.assertEqual(second["count"], 3)
            self.assertEqual(
                [row["slug"] for row in second["results"]], [kit_a.slug]
            )
            self.assertIsNotNone(
                Listing.objects.get(pk=kit_a.pk).exposed_at
            )
            self.assertIsNone(Listing.objects.get(pk=self.single.pk).exposed_at)

            third = self.client.get("/api/listings/?page=3&page_size=1").json()
            self.assertEqual(
                [row["slug"] for row in third["results"]], [self.single.slug]
            )
            self.assertIsNotNone(
                Listing.objects.get(pk=self.single.pk).exposed_at
            )

            beyond = self.client.get("/api/listings/?page=4&page_size=1").json()
            self.assertEqual(beyond["count"], 3)
            self.assertEqual(beyond["pages"], 3)
            self.assertEqual(beyond["results"], [])

            exposed_at = Listing.objects.get(pk=kit_b.pk).exposed_at
            repeat = self.client.get("/api/listings/?page=1&page_size=1").json()
            self.assertEqual(
                [row["slug"] for row in repeat["results"]], [kit_b.slug]
            )
            self.assertEqual(
                Listing.objects.get(pk=kit_b.pk).exposed_at, exposed_at
            )

    def test_filters_are_applied_before_marking_exposure(self):
        base = timezone.now()
        start = base + timedelta(hours=1)
        featured = create_kit_draft(
            title="Kit Destaque",
            description="Agenda",
            category_id=self.kit_category.pk,
            price="249.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
            starts_at=start.isoformat(),
            featured=True,
        )
        regular = create_kit_draft(
            title="Kit Comum",
            description="Agenda",
            category_id=self.kit_category.pk,
            price="249.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
            starts_at=start.isoformat(),
        )
        self.attach_photo(featured)
        self.attach_photo(regular)
        publish_kit(featured.pk, now=base)
        publish_kit(regular.pk, now=base)
        Listing.objects.update(exposed_at=None)
        moment = start + timedelta(minutes=5)

        with patch("django.utils.timezone.now", return_value=moment):
            searched = self.client.get(
                "/api/listings/?q=Kit+Comum"
            ).json()
            self.assertEqual(
                [row["slug"] for row in searched["results"]],
                [regular.slug],
            )
            self.assertIsNotNone(
                Listing.objects.get(pk=regular.pk).exposed_at
            )
            self.assertIsNone(
                Listing.objects.get(pk=featured.pk).exposed_at
            )
            self.assertIsNone(
                Listing.objects.get(pk=self.single.pk).exposed_at
            )

            Listing.objects.update(exposed_at=None)
            filtered = self.client.get(
                "/api/listings/?featured=true&page_size=1"
            ).json()
            self.assertEqual(
                [row["slug"] for row in filtered["results"]],
                [featured.slug],
            )
            self.assertIsNotNone(
                Listing.objects.get(pk=featured.pk).exposed_at
            )
            self.assertIsNone(Listing.objects.get(pk=regular.pk).exposed_at)
            self.assertIsNone(Listing.objects.get(pk=self.single.pk).exposed_at)

            Listing.objects.update(exposed_at=None)
            empty = self.client.get("/api/listings/?q=nao-existe").json()
            self.assertEqual(empty["count"], 0)
            self.assertIsNone(
                Listing.objects.filter(exposed_at__isnull=False).first()
            )

    def test_paused_kit_keeps_stock_truth_and_editorial_notice(self):
        self.publish_kit_with_photo(self.kit)
        pause_kit(self.kit.pk)

        response = self.client.get(f"/api/listings/{self.kit.slug}/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()["listing"]
        self.assertEqual(payload["notice"], "paused")
        self.assertFalse(payload["sold_out"])
        self.assertEqual(payload["price_from"], "199.90")
        self.assertIsNotNone(payload["image"])
        self.assertEqual(len(payload["items"]), 2)
        listed = self.client.get("/api/listings/").json()
        self.assertEqual(
            [row["slug"] for row in listed["results"]],
            [self.single.slug],
        )

        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=0)
        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertEqual(detail["notice"], "paused")
        self.assertTrue(detail["sold_out"])

    def test_paused_kit_with_ineligible_component_is_minimal_unavailable(self):
        self.publish_kit_with_photo(self.kit)
        pause_kit(self.kit.pk)
        self.other_product.is_active = False
        self.other_product.save(update_fields=["is_active"])

        response = self.client.get(f"/api/listings/{self.kit.slug}/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()["listing"]
        self.assertEqual(payload["notice"], "unavailable")
        self.assertTrue(payload["sold_out"])
        self.assertIsNone(payload["price_from"])
        self.assertEqual(payload["items"], [])
        self.assertIsNone(payload["image"])

    def test_category_deactivated_scheduled_kit_never_gets_history(self):
        now = timezone.now()
        start = now + timedelta(days=1)
        end = start + timedelta(days=1)
        kit = create_kit_draft(
            title="Kit Agenda Categoria",
            description="Agenda",
            category_id=self.kit_category.pk,
            price="299.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
            starts_at=start.isoformat(),
            ends_at=end.isoformat(),
        )
        self.attach_photo(kit)
        publish_kit(kit.pk, now=now)
        self.kit_category.is_active = False
        self.kit_category.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=1),
        ):
            response = self.client.get(
                f"/api/listings/{kit.slug}/"
            )
            self.assertEqual(response.status_code, 404)
            listed = self.client.get("/api/listings/").json()
            self.assertNotIn(
                kit.slug, [row["slug"] for row in listed["results"]]
            )
            kit.refresh_from_db()
            self.assertIsNone(kit.exposed_at)
        self.kit_category.is_active = True
        self.kit_category.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=end + timedelta(hours=1),
        ):
            response = self.client.get(
                f"/api/listings/{kit.slug}/"
            )
            self.assertEqual(response.status_code, 404)
            kit.refresh_from_db()
            self.assertIsNone(kit.exposed_at)

    def test_kit_without_own_shipping_profile_is_visible_but_unavailable(self):
        self.publish_kit_with_photo(self.kit)

        response = self.client.get("/api/listings/")
        item = next(
            row for row in response.json()["results"]
            if row["slug"] == self.kit.slug
        )
        self.assertFalse(item["sold_out"])
        self.assertFalse(item["available"])
        self.assertEqual(
            item["unavailable_reason"],
            "shipping_profile_missing",
        )

        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertFalse(detail["sold_out"])
        self.assertFalse(detail["available"])
        self.assertEqual(
            detail["unavailable_reason"],
            "shipping_profile_missing",
        )

        Listing.objects.filter(pk=self.kit.pk).update(
            shipping_weight_kg="3.000",
            shipping_length_cm="45.00",
            shipping_width_cm="25.00",
            shipping_height_cm="12.00",
        )
        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertTrue(detail["available"])
        self.assertFalse(detail["sold_out"])
        self.assertIsNone(detail["unavailable_reason"])

        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=1)
        detail = self.client.get(
            f"/api/listings/{self.kit.slug}/"
        ).json()["listing"]
        self.assertTrue(detail["sold_out"])
        self.assertFalse(detail["available"])
        self.assertEqual(detail["unavailable_reason"], "out_of_stock")

    def test_single_listing_payload_is_unchanged_when_kit_exists(self):
        self.publish_kit_with_photo(self.kit)
        response = self.client.get(f"/api/listings/{self.single.slug}/")
        self.assertEqual(response.status_code, 200)
        listing = response.json()["listing"]
        self.assertEqual(listing["kind"], "single")
        self.assertEqual(listing["slug"], self.single.slug)
        self.assertEqual(listing["product"]["name"], self.product.name)
        self.assertEqual(
            listing["variants"][0]["base_price"], "100.00"
        )
        self.assertEqual(
            listing["variants"][0]["effective_price"], "100.00"
        )
        self.assertNotIn("kit_title", listing)
