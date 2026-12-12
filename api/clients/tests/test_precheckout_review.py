import json
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError

from clients.models import Address, ClientDocumentAudit, ClientProfile
from clients.services import AddressNotFound, create_address, review_checkout_selection

from .api_utils import ClientsAPITestCase, PJ, PF, address_payload


class PreCheckoutReviewAPITests(ClientsAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_user(
            "precheckout-review@example.com", verified=True
        )
        self.profile = self.create_profile(self.user)
        self.address = create_address(self.user, **address_payload())
        self.client.force_login(self.user)

    def test_valid_pf_selection_returns_masked_profile_and_address(self):
        response = self.post_json(
            self.review_url, {"address_id": self.address.pk}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "ready": True,
                "profile": {
                    "id": self.profile.pk,
                    "person_type": "PF",
                    "document_masked": "***.***.***-25",
                    "identity_locked": True,
                    "full_name": "Ana Silva",
                    "phone": "11912345678",
                    "created_at": self.profile.created_at.isoformat(),
                    "updated_at": self.profile.updated_at.isoformat(),
                },
                "address": {
                    "id": self.address.pk,
                    "label": "Casa",
                    "postal_code": "01310100",
                    "street": "Avenida Paulista",
                    "number": "1000",
                    "no_number": False,
                    "complement": "10o andar",
                    "district": "Bela Vista",
                    "city": "São Paulo",
                    "state": "SP",
                    "created_at": self.address.created_at.isoformat(),
                    "updated_at": self.address.updated_at.isoformat(),
                },
            },
        )
        self.assert_private(response)

    def test_valid_pj_selection_returns_masked_profile_and_address(self):
        user = self.create_user("precheckout-pj@example.com", verified=True)
        profile = self.create_profile(user, PJ)
        address = create_address(user, **address_payload(label="Matriz"))
        self.client.force_login(user)

        response = self.post_json(self.review_url, {"address_id": address.pk})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["profile"]["person_type"], "PJ")
        self.assertEqual(
            response.json()["profile"]["document_masked"],
            "**.***.***/****-35",
        )
        self.assertEqual(response.json()["profile"]["legal_name"], profile.legal_name)
        self.assert_private(response)

    def test_profile_missing_is_409_profile_required(self):
        user = self.create_user(
            "precheckout-no-profile@example.com", verified=True
        )
        self.client.force_login(user)

        response = self.post_json(self.review_url, {"address_id": 1})

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "profile_required")
        self.assert_private(response)

    def test_incomplete_profile_or_phone_is_409_without_values(self):
        user = self.create_user(
            "precheckout-invalid-profile@example.com", verified=True
        )
        profile = ClientProfile.objects.bulk_create(
            [
                ClientProfile(
                    user=user,
                    person_type="PF",
                    document="12345678900",
                    full_name="Legacy Name",
                    phone="11912345678",
                )
            ]
        )[0]
        self.client.force_login(user)

        response = self.post_json(self.review_url, {"address_id": 1})

        self.assertEqual(response.status_code, 409)
        data = response.json()
        self.assertEqual(data["code"], "profile_incomplete")
        self.assertIn("document", data["fields"])
        body = response.content.decode()
        self.assertNotIn("12345678900", body)
        self.assertNotIn("Legacy Name", body)
        self.assertNotIn("11912345678", body)
        self.assert_private(response)

        ClientProfile.objects.filter(pk=profile.pk).update(phone="")
        response = self.post_json(self.review_url, {"address_id": 1})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "profile_incomplete")
        self.assertIn("phone", response.json()["fields"])

    def test_incomplete_owned_address_is_409_address_incomplete(self):
        with patch.object(
            Address,
            "full_clean",
            side_effect=ValidationError({"number": ["legacy"]}),
        ):
            response = self.post_json(
                self.review_url, {"address_id": self.address.pk}
            )

        self.assertEqual(response.status_code, 409)
        data = response.json()
        self.assertEqual(data["code"], "address_incomplete")
        self.assertIn("number", data["fields"])
        body = response.content.decode()
        self.assertNotIn(self.address.street, body)
        self.assertNotIn(self.address.postal_code, body)
        self.assert_private(response)

    def test_foreign_missing_and_other_account_address_are_indistinguishable(self):
        other = self.create_user(
            "precheckout-other@example.com", verified=True
        )
        self.create_profile(other, PJ)
        other_address = create_address(
            other, **address_payload(label="Outra conta")
        )

        foreign = self.post_json(
            self.review_url, {"address_id": other_address.pk}
        )
        missing = self.post_json(self.review_url, {"address_id": 999999})

        self.assertEqual(foreign.status_code, 404)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(foreign.json(), missing.json())
        self.assertEqual(foreign.content, missing.content)
        self.assertNotIn(other_address.street, foreign.content.decode())
        self.assertNotIn(other_address.label, foreign.content.decode())
        self.assert_private(foreign)

    def test_service_rejects_an_actor_who_does_not_own_the_address(self):
        other = self.create_user(
            "precheckout-service-other@example.com", verified=True
        )
        self.create_profile(other, PJ)

        with self.assertRaises(AddressNotFound):
            review_checkout_selection(other, self.address.pk)

    def test_payload_types_missing_unknown_and_oversized_id_are_400(self):
        payloads = (
            {"address_id": True},
            {"address_id": False},
            {"address_id": None},
            {"address_id": str(self.address.pk)},
            {"address_id": [self.address.pk]},
            {"address_id": {"id": self.address.pk}},
            {},
            {"address_id": 0},
            {"address_id": -1},
            {"address_id": 1.5},
            {"address_id": 2**63},
            {"address_id": self.address.pk, "extra": "ignored"},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                response = self.post_json(self.review_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assert_private(response)

    def test_sensitive_unknown_field_is_not_reflected(self):
        response = self.post_json(
            self.review_url,
            {
                "address_id": self.address.pk,
                "document": self.profile.document,
                "phone": self.profile.phone,
                "full_name": self.profile.full_name,
                "user": "actor-injection",
            },
        )

        self.assertEqual(response.status_code, 400)
        body = response.content.decode()
        for value in (
            self.profile.document,
            self.profile.phone,
            self.profile.full_name,
            "actor-injection",
        ):
            self.assertNotIn(value, body)
        for field in ("document", "phone", "full_name", "user"):
            self.assertNotIn(f'"{field}"', body)
        self.assertIn("non_field_errors", response.json()["fields"])

    def test_api_disabled_is_503_before_auth(self):
        with self.settings(ACCOUNTS_API_ENABLED=False):
            response = self.client.post(
                self.review_url,
                data=json.dumps({"address_id": self.address.pk}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "authentication_api_disabled")
        self.assert_private(response)

    def test_anonymous_is_401(self):
        self.client.logout()

        response = self.post_json(
            self.review_url, {"address_id": self.address.pk}
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")
        self.assert_private(response)

    def test_unverified_email_is_403(self):
        user = self.create_user(
            "precheckout-unverified@example.com", verified=False
        )
        self.client.force_login(user)

        response = self.post_json(self.review_url, {"address_id": 1})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )
        self.assert_private(response)

    def test_inactive_account_is_refused(self):
        user = self.create_user(
            "precheckout-inactive@example.com", verified=True
        )
        self.create_profile(user, PJ)
        self.client.force_login(user)
        user.is_active = False
        user.save(update_fields=["is_active"])

        response = self.post_json(self.review_url, {"address_id": 1})

        self.assertIn(response.status_code, (401, 403))
        self.assertIn(
            response.json()["code"],
            ("authentication_required", "account_inactive"),
        )
        self.assert_private(response)
        self.assertEqual(ClientProfile.objects.count(), 2)

    def test_csrf_is_required(self):
        response = self.client.post(
            self.review_url,
            data=json.dumps({"address_id": self.address.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

        response = self.client.post(
            self.review_url,
            data=json.dumps({"address_id": self.address.pk}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN="invalid",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")
        self.assert_private(response)

    def test_get_is_405_when_authenticated(self):
        response = self.client.get(self.review_url)

        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["code"], "method_not_allowed")
        self.assert_private(response)

    def test_database_error_is_wrapped_without_internal_message(self):
        with patch(
            "clients.views.review_checkout_selection",
            side_effect=DatabaseError("sensitive database detail"),
        ):
            response = self.post_json(
                self.review_url, {"address_id": self.address.pk}
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "request_conflict")
        self.assertNotIn("sensitive database detail", response.content.decode())
        self.assert_private(response)

    def test_review_does_not_write(self):
        before = (
            ClientProfile.objects.count(),
            Address.objects.count(),
            ClientDocumentAudit.objects.count(),
            self.profile.updated_at,
            self.address.updated_at,
        )

        response = self.post_json(
            self.review_url, {"address_id": self.address.pk}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            (
                ClientProfile.objects.count(),
                Address.objects.count(),
                ClientDocumentAudit.objects.count(),
                ClientProfile.objects.get(pk=self.profile.pk).updated_at,
                Address.objects.get(pk=self.address.pk).updated_at,
            ),
            before,
        )

    def test_success_does_not_expose_full_document_or_internal_fields(self):
        response = self.post_json(
            self.review_url, {"address_id": self.address.pk}
        )

        body = response.content.decode()
        self.assertNotIn(self.profile.document, body)
        self.assertNotIn("user_id", body)
        self.assertNotIn("profile_id", body)
        self.assertIn("document_masked", body)
        self.assert_private(response)
