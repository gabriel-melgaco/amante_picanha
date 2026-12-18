import io
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from listings.kit_services import create_kit_draft, publish_kit
from listings.models import Listing
from listings.services import create_listing, publish_listing
from listings.tests.utils import ListingsAPITestCase
from products.models import ImageAsset

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def image_bytes(color=(20, 120, 200)):
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10), color).save(buffer, format="PNG")
    return buffer.getvalue()


@override_settings(STORAGES=STORAGES)
class GalleryListingTests(ListingsAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.variant = self.make_variant(
            self.product, sku="GAL-1", label="9", base_price="100.00"
        )
        self.other_product = self.make_product(
            category=self.category, name="Tábua"
        )
        self.other_variant = self.make_variant(
            self.other_product, sku="GAL-2", label="10", base_price="80.00"
        )
        self.kit = create_kit_draft(
            title="Kit Galeria",
            description="Com fotos",
            category_id=self.category.pk,
            price="199.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        )
        self.single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )

    def kit_url(self, suffix=""):
        return f"{self.list_url}kits/{self.kit.pk}/{suffix}"

    def gallery_url(self, asset_id=None):
        base = self.kit_url("images/")
        return base if asset_id is None else f"{base}{asset_id}/"

    def product_gallery_url(self, asset_id=None):
        base = f"{self.products_url}{self.product.pk}/images/"
        return base if asset_id is None else f"{base}{asset_id}/"

    def upload(self, url, *, data=None, operation=None, token=None):
        operation = operation or str(uuid.uuid4())
        uploaded = SimpleUploadedFile(
            "photo.png",
            data if data is not None else image_bytes(),
            content_type="image/png",
        )
        if token is None:
            token = self.csrf_token()
        return self.client.post(
            url,
            data={"image": uploaded, "operation_id": operation},
            HTTP_X_CSRFTOKEN=token,
        )

    def test_kit_cover_upload_keeps_previous_and_gallery_serializes_images(self):
        first = self.upload(self.kit_url("image/")).json()["image"]
        second = self.upload(
            self.kit_url("image/"), data=image_bytes((0, 0, 255))
        ).json()["image"]

        detail = self.client.get(self.kit_url()).json()["listing"]
        self.assertEqual(detail["image"]["id"], second["id"])
        self.assertEqual(
            [item["id"] for item in detail["images"]],
            [second["id"], first["id"]],
        )
        listed = self.client.get(f"{self.list_url}kits/").json()["results"]
        self.assertEqual(
            [item["id"] for item in listed[0]["images"]],
            [second["id"], first["id"]],
        )

    def test_kit_gallery_full_flow_and_photo_edit_after_publish(self):
        cover = self.upload(self.kit_url("image/")).json()["image"]
        extra = self.upload(
            self.gallery_url(), data=image_bytes((0, 255, 0))
        )
        self.assertEqual(extra.status_code, 200)
        extra_id = extra.json()["image"]["id"]

        publish_kit(self.kit.pk)
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.state, Listing.State.PUBLISHED)

        added = self.upload(
            self.gallery_url(), data=image_bytes((255, 255, 0))
        )
        self.assertEqual(added.status_code, 200)
        added_id = added.json()["image"]["id"]

        detail = self.client.get(f"{self.public_url}{self.kit.slug}/").json()
        listing = detail["listing"]
        self.assertEqual(
            [item["url"] for item in listing["images"]],
            [
                f"/api/listings/{self.kit.slug}/image/?v={cover['id']}",
                f"/api/listings/{self.kit.slug}/image/?v={extra_id}",
                f"/api/listings/{self.kit.slug}/image/?v={added_id}",
            ],
        )
        self.assertEqual(listing["image"], listing["images"][0])

        served = self.client.get(listing["images"][1]["url"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")

        cover_response = self.patch_json(
            self.gallery_url(added_id), {"cover": True}
        )
        self.assertEqual(cover_response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in cover_response.json()["images"]],
            [added_id, cover["id"], extra_id],
        )
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.image_id, added_id)

        removed = self.delete(self.gallery_url(cover["id"]))
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(
            [item["id"] for item in removed.json()["images"]],
            [added_id, extra_id],
        )

        removed_public = self.client.get(
            f"/api/listings/{self.kit.slug}/image/?v={cover['id']}"
        )
        self.assertEqual(removed_public.status_code, 404)

    def test_kit_gallery_limit_and_idempotency(self):
        operation = str(uuid.uuid4())
        data = image_bytes((10, 20, 30))
        first = self.upload(self.gallery_url(), data=data, operation=operation)
        replay = self.upload(self.gallery_url(), data=data, operation=operation)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(ImageAsset.objects.count(), 1)

        divergent = self.upload(
            self.gallery_url(),
            data=image_bytes((0, 0, 255)),
            operation=operation,
        )
        self.assertEqual(divergent.status_code, 409)

        for index in range(1, 8):
            response = self.upload(
                self.gallery_url(),
                data=image_bytes((index * 20, 20, 30)),
            )
            self.assertEqual(response.status_code, 200)
        ninth = self.upload(self.gallery_url(), data=image_bytes((1, 1, 1)))
        self.assertEqual(ninth.status_code, 400)
        self.assertIn("image", ninth.json()["fields"])

    def test_removing_all_kit_photos_blocks_publish(self):
        image = self.upload(self.kit_url("image/")).json()["image"]
        removed = self.delete(self.gallery_url(image["id"]))
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.json()["images"], [])
        self.kit.refresh_from_db()
        self.assertIsNone(self.kit.image_id)
        with self.assertRaises(Exception):
            publish_kit(self.kit.pk)

    def test_product_gallery_public_detail_and_urls(self):
        cover = self.upload(
            f"{self.products_url}{self.product.pk}/image/"
        ).json()["image"]
        extra = self.upload(
            self.product_gallery_url(), data=image_bytes((0, 0, 255))
        ).json()["image"]
        publish_listing(self.single.pk)

        detail = self.client.get(
            f"{self.public_url}{self.single.slug}/"
        ).json()["listing"]
        self.assertEqual(
            [item["url"] for item in detail["images"]],
            [
                f"/api/listings/{self.single.slug}/image/?v={cover['id']}",
                f"/api/listings/{self.single.slug}/image/?v={extra['id']}",
            ],
        )
        served = self.client.get(detail["images"][1]["url"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(b"".join(served.streaming_content), image_bytes((0, 0, 255)))

        self.assertEqual(
            self.delete(self.product_gallery_url(extra["id"])).status_code, 200
        )
        removed = self.client.get(detail["images"][1]["url"])
        self.assertEqual(removed.status_code, 404)
