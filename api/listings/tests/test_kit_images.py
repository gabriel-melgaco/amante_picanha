import io
import uuid
from unittest import mock

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from listings.kit_services import create_kit_draft
from listings.models import Listing
from products.models import ImageAsset

from .utils import ListingsAPITestCase

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def image_bytes(size=(10, 10), color=(20, 120, 200)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@override_settings(STORAGES=STORAGES)
class ManagementKitImageAPITests(ListingsAPITestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.other_product = self.make_product(
            category=self.category, name="Tábua"
        )
        self.variant = self.make_variant(
            self.product, sku="KIT-IMG-1", base_price="100.00"
        )
        self.other_variant = self.make_variant(
            self.other_product, sku="KIT-IMG-2", base_price="80.00"
        )
        self.kit = create_kit_draft(
            title="Kit Foto",
            description="Com foto",
            category_id=self.category.pk,
            price="199.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        )
        self.other_kit = create_kit_draft(
            title="Outro Kit",
            description="Outro",
            category_id=self.category.pk,
            price="299.90",
            items=[
                {"variant": self.variant.pk, "quantity": 1},
                {"variant": self.other_variant.pk, "quantity": 1},
            ],
        )

    def kit_image_url(self, listing_id):
        return f"{self.list_url}kits/{listing_id}/image/"

    def upload(
        self,
        listing_id,
        *,
        data=None,
        filename="kit.png",
        content_type="image/png",
        operation=None,
        token=None,
    ):
        operation = operation or str(uuid.uuid4())
        uploaded = SimpleUploadedFile(
            filename,
            data if data is not None else image_bytes(),
            content_type=content_type,
        )
        if token is None:
            token = self.csrf_token()
        return self.client.post(
            self.kit_image_url(listing_id),
            data={"image": uploaded, "operation_id": operation},
            HTTP_X_CSRFTOKEN=token,
        )

    def test_valid_upload_links_kit_and_serves_private_image(self):
        operation = str(uuid.uuid4())
        data = image_bytes(color=(10, 20, 30))
        response = self.upload(
            self.kit.pk, data=data, operation=operation
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assert_private(response)
        image = response.json()["image"]
        self.assertEqual(image["operation_id"], operation)
        self.assertEqual(image["content_type"], "image/png")
        self.assertEqual((image["width"], image["height"]), (10, 10))

        self.kit.refresh_from_db()
        self.assertIsNotNone(self.kit.image_id)
        asset = ImageAsset.objects.get(pk=self.kit.image_id)
        self.assertEqual(asset.kit_id, self.kit.pk)
        self.assertIsNone(asset.product_id)
        self.assertIsNone(asset.variant_id)
        self.assertEqual(ImageAsset.objects.count(), 1)

        served = self.client.get(self.kit_image_url(self.kit.pk))
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertIn("private", served["Cache-Control"])
        self.assertIn("no-store", served["Cache-Control"])
        self.assertIn("Cookie", served["Vary"])
        self.assertEqual(b"".join(served.streaming_content), data)

        old = self.client.get(
            f"{self.kit_image_url(self.kit.pk)}?v={asset.pk}"
        )
        self.assertEqual(old.status_code, 200)

    def test_upload_requires_admin_and_csrf_and_rejects_single_listing(self):
        uploaded = SimpleUploadedFile(
            "kit.png", image_bytes(), content_type="image/png"
        )
        response = self.client.post(
            self.kit_image_url(self.kit.pk),
            data={"image": uploaded, "operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

        from listings.services import create_listing

        single = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        response = self.upload(single.pk)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "listing_not_found")

        self.client.logout()
        self.assertEqual(
            self.upload(self.kit.pk).status_code,
            401,
        )
        plain = self.create_user("plain-kit-img@example.com", verified=True)
        self.client.force_login(plain)
        self.assertEqual(
            self.upload(self.kit.pk).status_code,
            403,
        )
        self.assertEqual(ImageAsset.objects.count(), 0)

    def test_invalid_upload_does_not_change_existing_photo(self):
        first = self.upload(self.kit.pk)
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]

        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'
        response = self.upload(
            self.kit.pk, data=svg, filename="evil.png"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.json()["fields"])
        self.assertEqual(ImageAsset.objects.count(), 1)

        with override_settings(PRODUCTS_IMAGE_MAX_BYTES=12):
            response = self.upload(self.kit.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.json()["fields"])

        self.kit.refresh_from_db()
        self.assertEqual(self.kit.image_id, first_image["id"])
        self.assertEqual(ImageAsset.objects.count(), 1)

    def test_missing_image_or_operation_id_is_rejected(self):
        response = self.client.post(
            self.kit_image_url(self.kit.pk),
            data={"operation_id": str(uuid.uuid4())},
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.json()["fields"])

        uploaded = SimpleUploadedFile(
            "kit.png", image_bytes(), content_type="image/png"
        )
        response = self.client.post(
            self.kit_image_url(self.kit.pk),
            data={"image": uploaded},
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("operation_id", response.json()["fields"])
        self.assertEqual(ImageAsset.objects.count(), 0)

    def test_operation_replay_same_bytes_returns_same_asset(self):
        operation = str(uuid.uuid4())
        data = image_bytes(color=(200, 20, 20))
        first = self.upload(
            self.kit.pk, data=data, operation=operation
        )
        second = self.upload(
            self.kit.pk, data=data, operation=operation
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(ImageAsset.objects.count(), 1)
        self.assertEqual(
            first.json()["image"]["id"], second.json()["image"]["id"]
        )

    def test_operation_replay_different_bytes_or_other_owner_conflicts(self):
        operation = str(uuid.uuid4())
        first = self.upload(
            self.kit.pk,
            data=image_bytes(color=(255, 0, 0)),
            operation=operation,
        )
        self.assertEqual(first.status_code, 200)
        image = first.json()["image"]

        divergent = self.upload(
            self.kit.pk,
            data=image_bytes(color=(0, 0, 255)),
            operation=operation,
        )
        self.assertEqual(divergent.status_code, 409)
        self.assertEqual(divergent.json()["code"], "operation_conflict")
        self.assertNotIn("image", divergent.json())
        self.assertEqual(ImageAsset.objects.count(), 1)
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.image_id, image["id"])

        other_kit = self.upload(
            self.other_kit.pk,
            data=image_bytes(color=(255, 0, 0)),
            operation=operation,
        )
        self.assertEqual(other_kit.status_code, 409)
        self.assertEqual(other_kit.json()["code"], "operation_conflict")
        self.other_kit.refresh_from_db()
        self.assertIsNone(self.other_kit.image_id)
        self.assertEqual(ImageAsset.objects.count(), 1)

        product_operation = str(uuid.uuid4())
        product_upload = self.client.post(
            self.image_url(self.product.pk),
            data={
                "image": SimpleUploadedFile(
                    "product.png", image_bytes(), content_type="image/png"
                ),
                "operation_id": product_operation,
            },
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(product_upload.status_code, 200)
        cross = self.upload(
            self.kit.pk, operation=product_operation
        )
        self.assertEqual(cross.status_code, 409)
        self.assertEqual(cross.json()["code"], "operation_conflict")
        self.product.refresh_from_db()
        self.assertIsNotNone(self.product.image_id)
        self.assertEqual(ImageAsset.objects.count(), 2)

    def test_replacement_preserves_old_asset_and_replay_of_replaced_op_conflicts(
        self,
    ):
        first_data = image_bytes(color=(255, 0, 0))
        first_op = str(uuid.uuid4())
        first = self.upload(
            self.kit.pk, data=first_data, operation=first_op
        )
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]
        first_asset = ImageAsset.objects.get(pk=first_image["id"])
        first_key = first_asset.storage_key

        second_data = image_bytes(color=(0, 0, 255))
        second = self.upload(self.kit.pk, data=second_data)
        self.assertEqual(second.status_code, 200)
        second_image = second.json()["image"]
        self.assertEqual(ImageAsset.objects.count(), 2)
        self.assertTrue(ImageAsset.objects.filter(pk=first_asset.pk).exists())
        self.assertTrue(default_storage.exists(first_key))

        replay = self.upload(
            self.kit.pk, data=first_data, operation=first_op
        )
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(replay.json()["code"], "image_operation_replaced")
        self.assertNotIn("image", replay.json())
        self.assertEqual(
            replay.json()["current_image"]["id"], second_image["id"]
        )
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.image_id, second_image["id"])
        old_served = self.client.get(
            f"{self.kit_image_url(self.kit.pk)}?v={first_asset.pk}"
        )
        self.assertEqual(old_served.status_code, 200)
        self.assertEqual(
            b"".join(old_served.streaming_content), first_data
        )

    def test_storage_write_failure_does_not_replace_photo(self):
        first = self.upload(self.kit.pk)
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]
        old_key = ImageAsset.objects.get(pk=first_image["id"]).storage_key

        with mock.patch(
            "products.images.default_storage.save",
            side_effect=OSError("offline"),
        ):
            response = self.upload(self.kit.pk)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "storage_unavailable")
        self.assertEqual(ImageAsset.objects.count(), 1)
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.image_id, first_image["id"])
        self.assertTrue(default_storage.exists(old_key))

    def test_admin_get_rejects_foreign_asset_and_requires_auth(self):
        image = self.upload(self.kit.pk).json()["image"]
        self.assertEqual(
            self.client.get(
                f"{self.kit_image_url(self.other_kit.pk)}?v={image['id']}"
            ).status_code,
            404,
        )
        self.assertTrue(
            Listing.objects.filter(pk=self.kit.pk, image_id=image["id"]).exists()
        )
        self.client.logout()
        self.assertEqual(
            self.client.get(self.kit_image_url(self.kit.pk)).status_code, 401
        )
