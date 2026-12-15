import io
import uuid
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from listings.services import create_listing, publish_listing
from products.images import StorageUnavailable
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
class PublicListingImageTests(ListingsAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.category = self.make_category()
        self.product = self.make_product(category=self.category)
        self.variant = self.make_variant(
            self.product, sku="IMG-9", label="9", base_price="329.90"
        )

    def upload(self, url):
        response = self.client.post(
            url,
            data={
                "image": SimpleUploadedFile(
                    "photo.png", image_bytes(), content_type="image/png"
                ),
                "operation_id": str(uuid.uuid4()),
            },
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["image"]

    def publish(self):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        return publish_listing(listing.pk)

    def test_product_image_and_variant_fallback(self):
        uploaded = self.upload(self.image_url(self.product.pk))
        listing = self.publish()

        response = self.client.get(self.public_detail_url(listing.slug))
        self.assertEqual(response.status_code, 200)
        payload = response.json()["listing"]
        product_image = payload["product"]["image"]
        variant_image = payload["variants"][0]["image"]
        self.assertEqual(product_image["url"], variant_image["url"])
        self.assertIn(listing.slug, product_image["url"])
        self.assertEqual((product_image["width"], product_image["height"]), (10, 10))
        self.assertNotIn(
            ImageAsset.objects.get(pk=uploaded["id"]).storage_key,
            response.content.decode(),
        )

        served = self.client.get(product_image["url"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertIn("public", served["Cache-Control"])
        self.assertNotIn("private", served["Cache-Control"])
        self.assertNotIn("no-store", served["Cache-Control"])
        self.assertEqual(served["X-Content-Type-Options"], "nosniff")
        self.assertEqual(b"".join(served.streaming_content), image_bytes())

    def test_variant_image_overrides_the_product_fallback(self):
        self.upload(self.image_url(self.product.pk))
        self.upload(self.variant_image_url(self.product.pk, self.variant.pk))
        listing = self.publish()

        payload = self.client.get(
            self.public_detail_url(listing.slug)
        ).json()["listing"]
        variant_url = payload["variants"][0]["image"]["url"]
        self.assertIn(f"/variants/{self.variant.pk}/image/", variant_url)
        self.assertNotEqual(variant_url, payload["product"]["image"]["url"])

        served = self.client.get(variant_url)
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")

    def test_absent_image_is_null_and_404(self):
        listing = self.publish()
        payload = self.client.get(
            self.public_detail_url(listing.slug)
        ).json()["listing"]
        self.assertIsNone(payload["product"]["image"])
        self.assertIsNone(payload["variants"][0]["image"])
        self.assertEqual(
            self.client.get(
                f"/api/listings/{listing.slug}/image/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{listing.slug}/variants/{self.variant.pk}/image/"
            ).status_code,
            404,
        )

    def test_unpublished_listing_cannot_serve_images(self):
        self.upload(self.image_url(self.product.pk))
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        self.assertEqual(
            self.client.get(
                f"/api/listings/{listing.slug}/image/"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(self.public_detail_url(listing.slug)).status_code,
            404,
        )

    def test_variant_outside_the_listing_is_not_served(self):
        self.upload(self.image_url(self.product.pk))
        other = self.make_variant(
            self.product, sku="IMG-10", label="10", base_price="399.90"
        )
        listing = self.publish()
        response = self.client.get(
            f"/api/listings/{listing.slug}/variants/{other.pk}/image/"
        )
        self.assertEqual(response.status_code, 404)

    def test_storage_unavailable_is_reported(self):
        self.upload(self.image_url(self.product.pk))
        listing = self.publish()
        with mock.patch(
            "listings.views.open_image", side_effect=StorageUnavailable
        ):
            response = self.client.get(
                f"/api/listings/{listing.slug}/image/"
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "storage_unavailable")
