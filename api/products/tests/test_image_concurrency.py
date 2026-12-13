import hashlib
import io
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections
from django.test import Client, TransactionTestCase, override_settings
from PIL import Image

from categories.services import create_category
from products.models import ImageAsset
from products.services import create_product

User = get_user_model()


def image_bytes(color):
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10), color).save(buffer, format="PNG")
    return buffer.getvalue()


@override_settings(
    ACCOUNTS_API_ENABLED=True,
    ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"],
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    STORAGES={
        "default": {
            "BACKEND": "django.core.files.storage.InMemoryStorage",
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        },
    },
)
class ImageConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "race-image@example.com", "StrongPass-123"
        )
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            primary=True,
            verified=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="accounts",
            content_type__model="user",
            codename="access_admin_panel",
        )
        group, _ = Group.objects.get_or_create(
            name="Administradores da aplicação"
        )
        group.permissions.add(permission)
        self.user.groups.add(group)
        self.category = create_category(
            name="Corrida imagem", slug="corrida-imagem"
        )
        self.product = create_product(
            name="Faca", category=self.category.pk
        )
        self.url = f"/api/management/products/{self.product.pk}/image/"

    def _upload(self, barrier, data, operation):
        close_old_connections()
        try:
            client = Client(enforce_csrf_checks=True)
            client.force_login(self.user)
            token = client.get("/api/accounts/csrf/").json()["csrfToken"]
            uploaded = SimpleUploadedFile(
                "race.png", data, content_type="image/png"
            )
            barrier.wait(timeout=10)
            response = client.post(
                self.url,
                data={"image": uploaded, "operation_id": operation},
                HTTP_X_CSRFTOKEN=token,
            )
            return {
                "status": response.status_code,
                "code": response.json().get("code"),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        finally:
            close_old_connections()

    def test_concurrent_same_operation_with_different_bytes_has_one_winner(self):
        operation = str(uuid.uuid4())
        first = image_bytes((255, 0, 0))
        second = image_bytes((0, 0, 255))
        barrier = threading.Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._upload, barrier, first, operation),
                executor.submit(self._upload, barrier, second, operation),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(sorted(item["status"] for item in results), [200, 409])
        conflict = next(item for item in results if item["status"] == 409)
        self.assertEqual(conflict["code"], "operation_conflict")
        self.assertEqual(ImageAsset.objects.count(), 1)

        asset = ImageAsset.objects.get()
        winner = next(item for item in results if item["status"] == 200)
        self.assertEqual(asset.sha256, winner["sha256"])
        self.product.refresh_from_db()
        self.assertEqual(self.product.image_id, asset.pk)
