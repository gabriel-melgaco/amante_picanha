from django.contrib.auth import get_user_model

from clients.models import Address
from clients.services import create_address

from .api_utils import PF, ClientsAPITestCase, address_payload

User = get_user_model()

ADDRESS_KEYS = {
    "id",
    "label",
    "postal_code",
    "street",
    "number",
    "no_number",
    "complement",
    "district",
    "city",
    "state",
    "created_at",
    "updated_at",
}


class AddressAPITests(ClientsAPITestCase):
    def setUp(self):
        super().setUp()
        self.owner = self.create_user("address-owner@example.com", verified=True)
        self.owner_profile = self.create_profile(self.owner)
        self.other = self.create_user("address-other@example.com", verified=True)
        self.other_profile = self.create_profile(
            self.other, dict(PF, document="111.444.777-35")
        )
        self.client.force_login(self.owner)

    def make_address(self, user=None, **overrides):
        return create_address(
            user or self.owner, **address_payload(**overrides)
        )

    def test_list_returns_only_own_addresses_in_stable_id_order_with_pages(self):
        first = self.make_address(label="Primeiro")
        second = self.make_address(label="Segundo", number="2000")
        third = self.make_address(label="Terceiro", number="3000")
        self.make_address(self.other, label="Alheio 1")
        self.make_address(self.other, label="Alheio 2", number="2000")

        page_one = self.client.get(
            self.addresses_url, {"page": 1, "page_size": 2}
        )
        page_two = self.client.get(
            self.addresses_url, {"page": 2, "page_size": 2}
        )
        page_three = self.client.get(
            self.addresses_url, {"page": 3, "page_size": 2}
        )

        self.assertEqual(page_one.status_code, 200)
        self.assertEqual(page_one.json()["page"], 1)
        self.assertEqual(page_one.json()["page_size"], 2)
        self.assertIs(page_one.json()["has_more"], True)
        self.assertEqual(
            [item["id"] for item in page_one.json()["results"]],
            [first.pk, second.pk],
        )
        self.assertEqual(
            set(page_one.json()["results"][0]), ADDRESS_KEYS
        )
        self.assertNotIn("profile_id", page_one.json()["results"][0])
        self.assertNotIn("user_id", page_one.json()["results"][0])

        self.assertEqual(
            [item["id"] for item in page_two.json()["results"]],
            [third.pk],
        )
        self.assertIs(page_two.json()["has_more"], False)
        self.assertEqual(page_three.json()["results"], [])
        self.assertIs(page_three.json()["has_more"], False)
        self.assert_private(page_one)

    def test_list_defaults_to_twenty_and_accepts_the_maximum(self):
        for index in range(3):
            self.make_address(label=f"Casa {index}", number=str(1000 + index))

        default = self.client.get(self.addresses_url)
        maximum = self.client.get(self.addresses_url, {"page_size": 100})

        self.assertEqual(default.status_code, 200)
        self.assertEqual(default.json()["page"], 1)
        self.assertEqual(default.json()["page_size"], 20)
        self.assertEqual(len(default.json()["results"]), 3)
        self.assertEqual(maximum.status_code, 200)
        self.assertEqual(maximum.json()["page_size"], 100)

    def test_list_without_profile_is_empty_and_paginated(self):
        user = self.create_user("address-list-no-profile@example.com", verified=True)
        self.client.force_login(user)

        response = self.client.get(self.addresses_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "results": [],
                "page": 1,
                "page_size": 20,
                "has_more": False,
            },
        )
        self.assert_private(response)

    def test_page_beyond_postgresql_offset_range_is_empty_not_500(self):
        self.make_address()

        response = self.client.get(self.addresses_url, {"page": 10**30})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])
        self.assertIs(response.json()["has_more"], False)

    def test_invalid_pagination_is_400(self):
        cases = (
            {"page": 0},
            {"page": -1},
            {"page": "abc"},
            {"page_size": 0},
            {"page_size": 101},
            {"page_size": "abc"},
        )
        for params in cases:
            with self.subTest(params=params):
                response = self.client.get(self.addresses_url, params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertTrue(response.json()["fields"])

    def test_create_returns_201_with_canonical_values_and_only_public_fields(self):
        payload = address_payload(
            postal_code="01310-100",
            state="sp",
            number="1000",
            no_number=False,
            label="Casa",
        )

        response = self.post_json(self.addresses_url, payload)

        self.assertEqual(response.status_code, 201)
        body = response.json()["address"]
        self.assertEqual(set(body), ADDRESS_KEYS)
        self.assertEqual(body["postal_code"], "01310100")
        self.assertEqual(body["state"], "SP")
        self.assertEqual(body["number"], "1000")
        self.assertIs(body["no_number"], False)
        self.assertNotIn("profile_id", body)
        self.assertNotIn("user_id", body)
        address = Address.objects.get(pk=body["id"])
        self.assertEqual(address.profile, self.owner_profile)
        self.assertEqual(Address.objects.count(), 1)
        self.assert_private(response)

    def test_create_supports_no_number_and_cep_with_leading_zero(self):
        response = self.post_json(
            self.addresses_url,
            address_payload(
                postal_code="01001-000",
                number="",
                no_number=True,
            ),
        )

        self.assertEqual(response.status_code, 201)
        address = Address.objects.get(pk=response.json()["address"]["id"])
        self.assertEqual(address.postal_code, "01001000")
        self.assertEqual(address.number, "")
        self.assertIs(address.no_number, True)

    def test_create_without_profile_is_409_profile_required(self):
        user = self.create_user("address-create-no-profile@example.com", verified=True)
        self.client.force_login(user)

        response = self.post_json(self.addresses_url, address_payload())

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "profile_required")
        self.assertEqual(Address.objects.count(), 0)

    def test_create_requires_all_mandatory_address_fields(self):
        for field in ("postal_code", "street", "district", "city", "state"):
            with self.subTest(field=field):
                payload = address_payload()
                payload.pop(field)
                response = self.post_json(self.addresses_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertIn(field, response.json()["fields"])
                self.assertEqual(Address.objects.count(), 0)

        response = self.post_json(
            self.addresses_url,
            address_payload(number="", no_number=False),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("number", response.json()["fields"])
        self.assertEqual(Address.objects.count(), 0)

        for field, value in (
            ("postal_code", "0131010"),
            ("state", "XX"),
        ):
            with self.subTest(field=field):
                response = self.post_json(
                    self.addresses_url, address_payload(**{field: value})
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["fields"])
                self.assertEqual(Address.objects.count(), 0)

    def test_create_rejects_owner_injection_unknown_fields_and_bad_types(self):
        cases = (
            {"profile_id": self.other_profile.pk},
            {"user_id": self.other.pk},
            {"owner_id": self.other.pk},
            {"profile": self.other_profile.pk},
            {"user": self.other.pk},
            {"unknown": "value"},
            {"no_number": "true"},
            {"number": 1000},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                response = self.post_json(
                    self.addresses_url, address_payload(**overrides)
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertEqual(Address.objects.count(), 0)

    def test_get_own_address_returns_only_public_fields(self):
        address = self.make_address()

        response = self.client.get(self.address_url(address.pk))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()["address"]), ADDRESS_KEYS)
        self.assertEqual(response.json()["address"]["id"], address.pk)
        self.assertNotIn("profile_id", response.content.decode())
        self.assert_private(response)

    def test_foreign_missing_and_profileless_addresses_share_the_same_404(self):
        address = self.make_address()

        self.client.force_login(self.other)
        foreign = self.client.get(self.address_url(address.pk))
        missing = self.client.get(self.address_url(999999))

        self.assertEqual(foreign.status_code, 404)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(foreign.json(), missing.json())
        self.assertEqual(foreign.json()["code"], "not_found")
        self.assertNotIn("Avenida Paulista", foreign.content.decode())

        user = self.create_user("address-detail-no-profile@example.com", verified=True)
        self.client.force_login(user)
        profileless = self.client.get(self.address_url(address.pk))

        self.assertEqual(profileless.status_code, 404)
        self.assertEqual(profileless.json(), foreign.json())

    def test_patch_own_address_updates_and_normalizes(self):
        address = self.make_address()

        response = self.patch_json(
            self.address_url(address.pk),
            {
                "postal_code": "20040-020",
                "street": "Rua da Assembleia",
                "number": "10",
                "no_number": False,
                "complement": "",
                "district": "Centro",
                "city": "Rio de Janeiro",
                "state": "rj",
                "label": "Escritório",
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()["address"]
        self.assertEqual(set(body), ADDRESS_KEYS)
        self.assertEqual(body["postal_code"], "20040020")
        self.assertEqual(body["state"], "RJ")
        self.assertEqual(body["city"], "Rio de Janeiro")
        address.refresh_from_db()
        self.assertEqual(address.postal_code, "20040020")
        self.assertEqual(address.state, "RJ")
        self.assertEqual(address.number, "10")
        self.assertEqual(address.label, "Escritório")

    def test_patch_supports_number_and_no_number_toggle(self):
        address = self.make_address(number="1000", no_number=False)

        removed = self.patch_json(
            self.address_url(address.pk),
            {"number": "", "no_number": True},
        )
        restored = self.patch_json(
            self.address_url(address.pk),
            {"number": "10", "no_number": False},
        )

        self.assertEqual(removed.status_code, 200)
        self.assertIs(removed.json()["address"]["no_number"], True)
        self.assertEqual(removed.json()["address"]["number"], "")
        self.assertEqual(restored.status_code, 200)
        self.assertIs(restored.json()["address"]["no_number"], False)
        self.assertEqual(restored.json()["address"]["number"], "10")

    def test_patch_foreign_missing_and_profileless_share_the_same_404(self):
        address = self.make_address(city="São Paulo")

        self.client.force_login(self.other)
        foreign = self.patch_json(
            self.address_url(address.pk), {"city": "Rio de Janeiro"}
        )
        missing = self.patch_json(
            self.address_url(999999), {"city": "Rio de Janeiro"}
        )

        self.assertEqual(foreign.status_code, 404)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(foreign.json(), missing.json())
        address.refresh_from_db()
        self.assertEqual(address.city, "São Paulo")

        user = self.create_user("address-patch-no-profile@example.com", verified=True)
        self.client.force_login(user)
        profileless = self.patch_json(
            self.address_url(address.pk), {"city": "Rio de Janeiro"}
        )

        self.assertEqual(profileless.status_code, 404)
        self.assertEqual(profileless.json(), foreign.json())
        address.refresh_from_db()
        self.assertEqual(address.city, "São Paulo")

    def test_patch_rejects_owner_injection_unknown_fields_and_bad_types(self):
        address = self.make_address()
        cases = (
            {"profile_id": self.other_profile.pk},
            {"user_id": self.other.pk},
            {"owner_id": self.other.pk},
            {"profile": self.other_profile.pk},
            {"user": self.other.pk},
            {"unknown": "value"},
            {"no_number": "true"},
            {"number": 10},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                response = self.patch_json(
                    self.address_url(address.pk), overrides
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                address.refresh_from_db()
                self.assertEqual(address.profile, self.owner_profile)
                self.assertEqual(address.number, "1000")

    def test_patch_invalid_data_leaves_the_stored_row_untouched(self):
        address = self.make_address(city="São Paulo", number="1000")

        response = self.patch_json(
            self.address_url(address.pk),
            {"city": "Rio de Janeiro", "number": ""},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("number", response.json()["fields"])
        address.refresh_from_db()
        self.assertEqual(address.city, "São Paulo")
        self.assertEqual(address.number, "1000")

    def test_address_methods_not_allowed_are_405(self):
        address = self.make_address()

        delete_list = self.client.delete(
            self.addresses_url, HTTP_X_CSRFTOKEN=self.csrf_token()
        )
        put_detail = self.put_json(
            self.address_url(address.pk), {"city": "Rio de Janeiro"}
        )

        self.assertEqual(delete_list.status_code, 405)
        self.assertEqual(delete_list.json()["code"], "method_not_allowed")
        self.assertEqual(put_detail.status_code, 405)
        self.assertEqual(put_detail.json()["code"], "method_not_allowed")
