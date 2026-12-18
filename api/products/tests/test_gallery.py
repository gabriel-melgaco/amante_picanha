import io
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from products.models import ImageAsset
from products.tests.utils import ProductsAPITestCase

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def image_bytes(color=(200, 30, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10), color).save(buffer, format="PNG")
    return buffer.getvalue()


@override_settings(STORAGES=STORAGES)
class ProductGalleryAPITests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)

    def gallery_url(self, asset_id=None):
        base = f"{self.product_url(self.product.pk)}images/"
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

    def upload_cover(self, **kwargs):
        return self.upload(self.image_url(self.product.pk), **kwargs)

    def upload_gallery(self, **kwargs):
        return self.upload(self.gallery_url(), **kwargs)

    def test_new_upload_becomes_cover_and_keeps_previous_in_gallery(self):
        first = self.upload_cover()
        self.assertEqual(first.status_code, 200)
        first_id = first.json()["image"]["id"]

        second = self.upload_cover(data=image_bytes((0, 0, 255)))
        self.assertEqual(second.status_code, 200)
        second_id = second.json()["image"]["id"]

        detail = self.client.get(self.product_url(self.product.pk)).json()
        product = detail["product"]
        self.assertEqual(product["image"]["id"], second_id)
        self.assertEqual(
            [item["id"] for item in product["images"]],
            [second_id, first_id],
        )
        first_asset = ImageAsset.objects.get(pk=first_id)
        self.assertEqual(first_asset.position, 1)
        self.assertEqual(ImageAsset.objects.get(pk=second_id).position, 0)

    def test_gallery_upload_appends_without_changing_cover(self):
        cover = self.upload_cover().json()["image"]
        extra = self.upload_gallery(data=image_bytes((0, 255, 0)))
        self.assertEqual(extra.status_code, 200)
        extra_id = extra.json()["image"]["id"]

        detail = self.client.get(self.product_url(self.product.pk)).json()
        product = detail["product"]
        self.assertEqual(product["image"]["id"], cover["id"])
        self.assertEqual(
            [item["id"] for item in product["images"]],
            [cover["id"], extra_id],
        )
        self.assertEqual(extra.json()["image"]["id"], extra_id)
        self.assertEqual(extra.json()["cover"]["id"], cover["id"])

    def test_gallery_upload_without_cover_sets_first_as_cover(self):
        response = self.upload_gallery()
        self.assertEqual(response.status_code, 200)
        image = response.json()["image"]
        product = self.client.get(
            self.product_url(self.product.pk)
        ).json()["product"]
        self.assertEqual(product["image"]["id"], image["id"])
        self.assertEqual(
            [item["id"] for item in product["images"]], [image["id"]]
        )

    def test_gallery_upload_is_idempotent_and_rejects_divergent_replay(self):
        operation = str(uuid.uuid4())
        data = image_bytes((10, 20, 30))
        first = self.upload_gallery(data=data, operation=operation)
        second = self.upload_gallery(data=data, operation=operation)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(ImageAsset.objects.count(), 1)
        self.assertEqual(
            first.json()["image"]["id"], second.json()["image"]["id"]
        )

        divergent = self.upload_gallery(
            data=image_bytes((0, 0, 255)), operation=operation
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")
        self.assertEqual(ImageAsset.objects.count(), 1)

    def test_gallery_limit_is_eight_photos(self):
        for index in range(8):
            response = self.upload_gallery(
                data=image_bytes((index * 20 % 255, 20, 30))
            )
            self.assertEqual(response.status_code, 200, response.content)

        ninth = self.upload_gallery(data=image_bytes((1, 2, 3)))
        self.assertEqual(ninth.status_code, 400)
        self.assertIn("image", ninth.json()["fields"])
        self.assertEqual(ImageAsset.objects.count(), 8)
        self.assertEqual(
            ImageAsset.objects.filter(
                product=self.product, position__isnull=False
            ).count(),
            8,
        )

    def test_set_cover_reorders_and_delete_promotes_next_and_preserves_asset(self):
        first = self.upload_cover().json()["image"]
        second = self.upload_gallery(
            data=image_bytes((0, 0, 255))
        ).json()["image"]
        third = self.upload_gallery(
            data=image_bytes((0, 255, 0))
        ).json()["image"]

        cover = self.patch_json(
            self.gallery_url(third["id"]), {"cover": True}
        )
        self.assertEqual(cover.status_code, 200)
        self.assertEqual(
            [item["id"] for item in cover.json()["images"]],
            [third["id"], first["id"], second["id"]],
        )
        self.assertEqual(cover.json()["cover"]["id"], third["id"])

        removed = self.delete(self.gallery_url(third["id"]))
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(
            [item["id"] for item in removed.json()["images"]],
            [first["id"], second["id"]],
        )
        self.assertEqual(removed.json()["cover"]["id"], first["id"])
        removed_asset = ImageAsset.objects.get(pk=third["id"])
        self.assertIsNone(removed_asset.position)
        self.assertEqual(removed_asset.product_id, self.product.pk)

        detail = self.client.get(self.product_url(self.product.pk)).json()
        self.assertEqual(detail["product"]["image"]["id"], first["id"])
        self.assertEqual(
            [item["id"] for item in detail["product"]["images"]],
            [first["id"], second["id"]],
        )

        missing = self.delete(self.gallery_url(third["id"]))
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "image_not_found")

    def test_remove_last_photo_clears_cover(self):
        image = self.upload_gallery().json()["image"]
        removed = self.delete(self.gallery_url(image["id"]))
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.json()["images"], [])
        self.assertIsNone(removed.json()["cover"])
        self.product.refresh_from_db()
        self.assertIsNone(self.product.image_id)

    def test_gallery_requires_admin_and_csrf(self):
        uploaded = SimpleUploadedFile(
            "photo.png", image_bytes(), content_type="image/png"
        )
        response = self.client.post(
            self.gallery_url(),
            data={"image": uploaded, "operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

        self.client.logout()
        response = self.client.post(
            self.gallery_url(),
            data={"image": uploaded, "operation_id": str(uuid.uuid4())},
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 401)

    def test_other_product_asset_cannot_be_changed(self):
        other = self.make_product(category=self.category, name="Outro")
        uploaded = self.upload(
            f"{self.product_url(other.pk)}images/"
        ).json()["image"]
        response = self.patch_json(
            self.gallery_url(uploaded["id"]), {"cover": True}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "image_not_found")
        response = self.delete(self.gallery_url(uploaded["id"]))
        self.assertEqual(response.status_code, 404)
