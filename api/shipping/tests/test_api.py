import json

from django.test import override_settings

from accounts.tests.utils import APITestCase
from shipping.models import DispatchBox, ShippingOrigin, ShippingSettings


def origin_payload(**overrides):
    values = {
        "sender_name": "Amante da Picanha",
        "postal_code": "01310-100",
        "street": "Avenida Paulista",
        "number": "1000",
        "complement": "Loja 1",
        "district": "Bela Vista",
        "city": "São Paulo",
        "state": "SP",
        "phone": "(11) 99999-9999",
        "email": "expedicao@example.com",
    }
    values.update(overrides)
    return values


def box_payload(**overrides):
    values = {
        "name": "Caixa pequena",
        "inner_length_cm": "30.00",
        "inner_width_cm": "20.00",
        "inner_height_cm": "10.00",
        "tare_weight_kg": "0.200",
        "max_gross_weight_kg": "5.000",
        "sort_order": 1,
    }
    values.update(overrides)
    return values


@override_settings(SHIPPING_API_MAX_BODY_BYTES=16384)
class ShippingManagementAPITests(APITestCase):
    settings_url = "/api/management/shipping/settings/"
    origin_url = "/api/management/shipping/origin/"
    boxes_url = "/api/management/shipping/boxes/"

    def make_admin(self):
        user = self.create_user("admin-shipping@example.com", verified=True)
        self.grant_admin(user)
        self.client.force_login(user)
        return user

    def assert_private(self, response):
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])

    def patch_json(self, path, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.patch(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def test_admin_gate_and_csrf_are_required(self):
        self.assertEqual(self.client.get(self.settings_url).status_code, 401)
        self.assertEqual(self.client.get(self.boxes_url).status_code, 401)

        plain = self.create_user("plain-shipping@example.com", verified=True)
        self.client.force_login(plain)
        response = self.client.get(self.settings_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

        self.make_admin()
        response = self.client.get(self.settings_url)
        self.assertEqual(response.status_code, 200)
        self.assert_private(response)

        response = self.client.patch(
            self.settings_url,
            data=json.dumps({
                "expected_version": 0,
                "reservation_minutes": 45,
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
        self.assertEqual(
            ShippingSettings.objects.get(pk=1).reservation_minutes, 30
        )

    def test_settings_get_patch_and_version_conflict(self):
        self.make_admin()
        response = self.client.get(self.settings_url)
        self.assertEqual(response.status_code, 200)
        settings = response.json()["settings"]
        self.assertEqual(settings["reservation_minutes"], 30)
        self.assertEqual(settings["quote_ttl_minutes"], 15)
        self.assertEqual(settings["packing_algorithm_version"], "v1")
        self.assertEqual(settings["version"], 0)

        patched = self.patch_json(
            self.settings_url,
            {
                "expected_version": 0,
                "reservation_minutes": 45,
                "quote_ttl_minutes": 20,
            },
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["settings"]["reservation_minutes"], 45)
        self.assertEqual(patched.json()["settings"]["version"], 1)

        stale = self.patch_json(
            self.settings_url,
            {"expected_version": 0, "reservation_minutes": 60},
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "shipping_version_conflict")

        for payload, field in (
            ({"reservation_minutes": 40}, "expected_version"),
            ({"expected_version": 1, "reservation_minutes": 0}, "reservation_minutes"),
            ({"expected_version": 1, "unknown": 1}, "non_field_errors"),
        ):
            with self.subTest(field=field):
                response = self.patch_json(self.settings_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["fields"])

    def test_origin_get_null_put_create_update_and_validation(self):
        self.make_admin()
        response = self.client.get(self.origin_url)
        self.assertEqual(response.status_code, 200)
        self.assert_private(response)
        self.assertIsNone(response.json()["origin"])

        created = self.put_json(
            self.origin_url,
            {"expected_version": 0, **origin_payload()},
        )
        self.assertEqual(created.status_code, 200)
        origin = created.json()["origin"]
        self.assertEqual(origin["postal_code"], "01310100")
        self.assertEqual(origin["state"], "SP")
        self.assertEqual(origin["version"], 0)
        self.assertEqual(ShippingOrigin.objects.count(), 1)

        updated = self.put_json(
            self.origin_url,
            {
                "expected_version": 0,
                **origin_payload(city="Campinas"),
            },
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["origin"]["city"], "Campinas")
        self.assertEqual(updated.json()["origin"]["version"], 1)

        stale = self.put_json(
            self.origin_url,
            {"expected_version": 0, **origin_payload()},
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "shipping_version_conflict")

        for payload, field in (
            (origin_payload(), "expected_version"),
            ({"expected_version": 1, "sender_name": "X"}, "postal_code"),
            ({"expected_version": 1, **origin_payload(), "unknown": 1}, "non_field_errors"),
        ):
            with self.subTest(field=field):
                response = self.put_json(self.origin_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["fields"])

    def test_origin_api_returns_and_saves_document_fields(self):
        self.make_admin()
        expected_keys = {
            "id",
            "sender_name",
            "postal_code",
            "street",
            "number",
            "complement",
            "district",
            "city",
            "state",
            "phone",
            "email",
            "document",
            "state_register",
            "economic_activity_code",
            "version",
            "created_at",
            "updated_at",
        }
        created = self.put_json(
            self.origin_url,
            {
                "expected_version": 0,
                **origin_payload(
                    document="52998224725",
                    state_register="ISENTO",
                    economic_activity_code="4687701",
                ),
            },
        )
        self.assertEqual(created.status_code, 200)
        self.assert_private(created)
        origin = created.json()["origin"]
        self.assertEqual(set(origin), expected_keys)
        self.assertEqual(origin["postal_code"], "01310100")
        self.assertEqual(origin["state"], "SP")
        self.assertEqual(origin["document"], "52998224725")
        self.assertEqual(origin["state_register"], "ISENTO")
        self.assertEqual(origin["economic_activity_code"], "4687701")
        self.assertEqual(origin["version"], 0)

        legacy = self.put_json(
            self.origin_url,
            {"expected_version": 0, **origin_payload()},
        )
        self.assertEqual(legacy.status_code, 200)
        self.assert_private(legacy)
        legacy_origin = legacy.json()["origin"]
        self.assertEqual(legacy_origin["version"], 1)
        self.assertEqual(legacy_origin["document"], "")
        self.assertEqual(legacy_origin["state_register"], "")
        self.assertEqual(legacy_origin["economic_activity_code"], "")

        invalid = self.put_json(
            self.origin_url,
            {
                "expected_version": 1,
                **origin_payload(document="123"),
            },
        )
        self.assertEqual(invalid.status_code, 400)
        self.assert_private(invalid)
        self.assertIn("document", invalid.json()["fields"])

        fetched = self.client.get(self.origin_url)
        self.assertEqual(fetched.status_code, 200)
        self.assert_private(fetched)
        self.assertEqual(set(fetched.json()["origin"]), expected_keys)

    def test_boxes_create_list_detail_patch_deactivate_and_validation(self):
        self.make_admin()
        listed = self.client.get(self.boxes_url)
        self.assertEqual(listed.status_code, 200)
        self.assert_private(listed)
        self.assertEqual(listed.json()["boxes"], [])

        created = self.post_json(self.boxes_url, box_payload())
        self.assertEqual(created.status_code, 201)
        box = created.json()["box"]
        self.assertEqual(box["inner_length_cm"], "30.00")
        self.assertEqual(box["tare_weight_kg"], "0.200")
        self.assertTrue(box["is_active"])
        self.assertEqual(box["version"], 0)

        detail_url = f"{self.boxes_url}{box['id']}/"
        detail = self.client.get(detail_url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["box"]["name"], "Caixa pequena")

        patched = self.patch_json(
            detail_url,
            {
                "expected_version": 0,
                "inner_width_cm": "22.50",
                "is_active": False,
            },
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["box"]["inner_width_cm"], "22.50")
        self.assertFalse(patched.json()["box"]["is_active"])
        self.assertEqual(patched.json()["box"]["version"], 1)
        self.assertEqual(DispatchBox.objects.count(), 1)

        stale = self.patch_json(
            detail_url,
            {"expected_version": 0, "name": "Outra"},
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "shipping_version_conflict")

        for payload, field in (
            (box_payload(inner_length_cm="0.00"), "inner_length_cm"),
            (box_payload(tare_weight_kg="5.000"), "tare_weight_kg"),
            (box_payload(unknown=1), "non_field_errors"),
        ):
            with self.subTest(field=field):
                response = self.post_json(self.boxes_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["fields"])

        self.assertEqual(
            self.client.get(f"{self.boxes_url}99999/").status_code, 404
        )
        self.assertEqual(
            self.delete(detail_url).status_code, 405
        )
