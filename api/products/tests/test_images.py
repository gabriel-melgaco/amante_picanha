import io
import uuid
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from products.models import ImageAsset
from products.tests.utils import ProductsAPITestCase


def image_bytes(size=(10, 10), image_format="PNG", color=(200, 30, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=image_format)
    return buffer.getvalue()


@override_settings(
    STORAGES={
        "default": {
            "BACKEND": "django.core.files.storage.InMemoryStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    }
)
class ImageApiTests(ProductsAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.variant = self.make_variant(
            self.product, sku="IMG-1", label="9"
        )

    def upload(self, url, data=None, filename="photo.png", operation=None,
               content_type="image/png"):
        operation = operation or str(uuid.uuid4())
        uploaded = SimpleUploadedFile(
            filename,
            data if data is not None else image_bytes(),
            content_type=content_type,
        )
        return self.client.post(
            url,
            data={"image": uploaded, "operation_id": operation},
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )

    def test_valid_upload_and_private_serving(self):
        operation = str(uuid.uuid4())
        response = self.upload(
            self.image_url(self.product.pk), operation=operation
        )
        self.assertEqual(response.status_code, 200)
        self.assert_private(response)
        image = response.json()["image"]
        self.assertEqual(image["operation_id"], operation)
        self.assertEqual(image["content_type"], "image/png")
        self.assertEqual((image["width"], image["height"]), (10, 10))

        self.product.refresh_from_db()
        self.assertIsNotNone(self.product.image_id)
        self.assertEqual(ImageAsset.objects.count(), 1)

        served = self.client.get(self.image_url(self.product.pk))
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertIn("private", served["Cache-Control"])
        self.assertIn("no-store", served["Cache-Control"])
        self.assertEqual(served["X-Content-Type-Options"], "nosniff")
        self.assertIn("Cookie", served["Vary"])

    def test_serving_requires_admin_access(self):
        self.upload(self.image_url(self.product.pk))
        self.client.logout()
        self.assertEqual(
            self.client.get(self.image_url(self.product.pk)).status_code, 401
        )

        self.make_admin("common-image@example.com", grant=False)
        response = self.client.get(self.image_url(self.product.pk))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_svg_and_fake_extension_are_rejected(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'
        response = self.upload(
            self.image_url(self.product.pk),
            data=svg,
            filename="evil.png",
            content_type="image/png",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("image", response.json()["fields"])
        self.assertEqual(ImageAsset.objects.count(), 0)

        html = b"<html><script>alert(1)</script></html>"
        response = self.upload(
            self.image_url(self.product.pk),
            data=html,
            filename="evil.png",
            content_type="image/png",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(ImageAsset.objects.count(), 0)

    def test_dimensions_and_pixel_budget_are_enforced(self):
        response = self.upload(
            self.image_url(self.product.pk),
            data=image_bytes(size=(6001, 1)),
            filename="wide.png",
        )
        self.assertEqual(response.status_code, 200)

        response = self.upload(
            self.image_url(self.product.pk),
            data=image_bytes(size=(8001, 1)),
            filename="too-wide.png",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["fields"]["image"],
            ["Cada lado da imagem deve ter no máximo 8000 pixels."],
        )

        with override_settings(PRODUCTS_IMAGE_MAX_PIXELS=100):
            response = self.upload(
                self.image_url(self.product.pk),
                data=image_bytes(size=(20, 20)),
                filename="many.png",
            )
        self.assertEqual(response.status_code, 400)

    def test_replacement_keeps_the_previous_asset_and_file(self):
        first = self.upload(self.image_url(self.product.pk))
        self.assertEqual(first.status_code, 200)
        old_asset = ImageAsset.objects.get()
        old_key = old_asset.storage_key

        second = self.upload(
            self.image_url(self.product.pk),
            data=image_bytes(color=(0, 0, 200)),
            filename="second.png",
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(ImageAsset.objects.count(), 2)
        self.assertTrue(ImageAsset.objects.filter(pk=old_asset.pk).exists())
        self.assertEqual(old_asset.storage_key, old_key)
        from django.core.files.storage import default_storage

        self.assertTrue(default_storage.exists(old_key))

        self.product.refresh_from_db()
        self.assertNotEqual(self.product.image_id, old_asset.pk)

    def test_operation_replay_does_not_create_another_asset(self):
        operation = str(uuid.uuid4())
        first = self.upload(
            self.image_url(self.product.pk), operation=operation
        )
        second = self.upload(
            self.image_url(self.product.pk), operation=operation
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(ImageAsset.objects.count(), 1)
        self.assertEqual(
            first.json()["image"]["id"], second.json()["image"]["id"]
        )

    def test_operation_id_cannot_be_reused_by_another_product(self):
        operation = str(uuid.uuid4())
        self.assertEqual(
            self.upload(
                self.image_url(self.product.pk), operation=operation
            ).status_code,
            200,
        )
        other = self.make_product(category=self.category, name="Outro")
        response = self.upload(
            self.image_url(other.pk), operation=operation
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "operation_conflict")

    def test_success_url_serves_the_identified_asset(self):
        data = image_bytes(color=(10, 20, 30))
        response = self.upload(self.image_url(self.product.pk), data=data)
        self.assertEqual(response.status_code, 200)
        image = response.json()["image"]
        self.assertIn(f"v={image['id']}", image["url"])
        served = self.client.get(image["url"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(b"".join(served.streaming_content), data)

    def test_operation_replay_with_different_bytes_is_conflict(self):
        operation = str(uuid.uuid4())
        first_data = image_bytes(color=(255, 0, 0))
        first = self.upload(
            self.image_url(self.product.pk),
            data=first_data,
            operation=operation,
        )
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]

        second = self.upload(
            self.image_url(self.product.pk),
            data=image_bytes(color=(0, 0, 255)),
            operation=operation,
        )
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["code"], "operation_conflict")
        self.assertNotIn("image", second.json())
        self.assertEqual(
            second.json()["current_image"]["id"], first_image["id"]
        )
        self.assertEqual(ImageAsset.objects.count(), 1)

        self.product.refresh_from_db()
        self.assertEqual(self.product.image_id, first_image["id"])
        served = self.client.get(first_image["url"])
        self.assertEqual(b"".join(served.streaming_content), first_data)

    def test_replay_of_a_replaced_operation_is_conflict(self):
        operation = str(uuid.uuid4())
        first_data = image_bytes(color=(255, 0, 0))
        first = self.upload(
            self.image_url(self.product.pk),
            data=first_data,
            operation=operation,
        )
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]

        replacement = self.upload(
            self.image_url(self.product.pk),
            data=image_bytes(color=(0, 0, 255)),
        )
        self.assertEqual(replacement.status_code, 200)
        replacement_image = replacement.json()["image"]

        replay = self.upload(
            self.image_url(self.product.pk),
            data=first_data,
            operation=operation,
        )
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(replay.json()["code"], "image_operation_replaced")
        self.assertNotIn("image", replay.json())
        self.assertEqual(
            replay.json()["current_image"]["id"],
            replacement_image["id"],
        )
        self.assertEqual(ImageAsset.objects.count(), 2)

        self.product.refresh_from_db()
        self.assertEqual(self.product.image_id, replacement_image["id"])
        self.assertNotEqual(self.product.image_id, first_image["id"])
        served = self.client.get(self.image_url(self.product.pk))
        self.assertEqual(
            b"".join(served.streaming_content),
            image_bytes(color=(0, 0, 255)),
        )
        old_served = self.client.get(first_image["url"])
        self.assertEqual(old_served.status_code, 200)
        self.assertEqual(
            b"".join(old_served.streaming_content),
            first_data,
        )

    def test_variant_operation_replay_with_different_bytes_is_conflict(self):
        operation = str(uuid.uuid4())
        first = self.upload(
            self.variant_image_url(self.product.pk, self.variant.pk),
            data=image_bytes(color=(255, 0, 0)),
            operation=operation,
        )
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]

        second = self.upload(
            self.variant_image_url(self.product.pk, self.variant.pk),
            data=image_bytes(color=(0, 0, 255)),
            operation=operation,
        )
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["code"], "operation_conflict")
        self.assertEqual(ImageAsset.objects.count(), 1)

        self.variant.refresh_from_db()
        self.assertEqual(self.variant.image_id, first_image["id"])

    def test_replay_of_a_replaced_variant_operation_is_conflict(self):
        operation = str(uuid.uuid4())
        first_data = image_bytes(color=(255, 0, 0))
        first = self.upload(
            self.variant_image_url(self.product.pk, self.variant.pk),
            data=first_data,
            operation=operation,
        )
        self.assertEqual(first.status_code, 200)
        first_image = first.json()["image"]

        replacement = self.upload(
            self.variant_image_url(self.product.pk, self.variant.pk),
            data=image_bytes(color=(0, 0, 255)),
        )
        self.assertEqual(replacement.status_code, 200)
        replacement_image = replacement.json()["image"]

        replay = self.upload(
            self.variant_image_url(self.product.pk, self.variant.pk),
            data=first_data,
            operation=operation,
        )
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(replay.json()["code"], "image_operation_replaced")
        self.assertEqual(ImageAsset.objects.count(), 2)

        self.variant.refresh_from_db()
        self.assertEqual(self.variant.image_id, replacement_image["id"])
        old_served = self.client.get(first_image["url"])
        self.assertEqual(old_served.status_code, 200)
        self.assertEqual(b"".join(old_served.streaming_content), first_data)

    def test_storage_write_failure_is_predictable(self):
        with mock.patch(
            "products.images.default_storage.save",
            side_effect=OSError("offline"),
        ):
            response = self.upload(self.image_url(self.product.pk))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "storage_unavailable")
        self.assertEqual(ImageAsset.objects.count(), 0)

    def test_storage_read_failure_is_predictable(self):
        self.upload(self.image_url(self.product.pk))
        with mock.patch(
            "products.images.default_storage.open",
            side_effect=OSError("offline"),
        ):
            response = self.client.get(self.image_url(self.product.pk))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "storage_unavailable")

    def test_missing_image_is_404(self):
        response = self.client.get(self.image_url(self.product.pk))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "image_not_found")

    def test_variant_image_upload_and_cross_product_isolation(self):
        response = self.upload(
            self.variant_image_url(self.product.pk, self.variant.pk),
            filename="variant.png",
        )
        self.assertEqual(response.status_code, 200)
        self.variant.refresh_from_db()
        self.assertIsNotNone(self.variant.image_id)

        other = self.make_product(category=self.category, name="Outro")
        cross = self.client.get(
            self.variant_image_url(other.pk, self.variant.pk)
        )
        self.assertEqual(cross.status_code, 404)

    def test_upload_requires_csrf(self):
        uploaded = SimpleUploadedFile(
            "photo.png", image_bytes(), content_type="image/png"
        )
        response = self.client.post(
            self.image_url(self.product.pk),
            data={"image": uploaded, "operation_id": str(uuid.uuid4())},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
        self.assertEqual(ImageAsset.objects.count(), 0)

    def test_upload_requires_an_operation_id(self):
        uploaded = SimpleUploadedFile(
            "photo.png", image_bytes(), content_type="image/png"
        )
        response = self.client.post(
            self.image_url(self.product.pk),
            data={"image": uploaded},
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("operation_id", response.json()["fields"])
        self.assertEqual(ImageAsset.objects.count(), 0)
