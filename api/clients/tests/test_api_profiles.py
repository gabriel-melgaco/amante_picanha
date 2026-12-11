from django.contrib.auth import get_user_model

from clients.models import ClientDocumentAudit, ClientProfile

from .api_utils import PF, PJ, ClientsAPITestCase

User = get_user_model()


class ProfileReadTests(ClientsAPITestCase):
    def test_anonymous_me_is_401_and_private(self):
        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")
        self.assert_private(response)

    def test_me_without_profile_returns_null(self):
        user = self.create_user("me-null@example.com", verified=True)
        self.client.force_login(user)

        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"profile": None})
        self.assert_private(response)

    def test_me_pf_masks_the_document_and_returns_only_pertinent_fields(self):
        user = self.create_user("me-pf@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            set(body["profile"]),
            {
                "id",
                "person_type",
                "document_masked",
                "identity_locked",
                "full_name",
                "phone",
                "created_at",
                "updated_at",
            },
        )
        self.assertEqual(body["profile"]["id"], profile.pk)
        self.assertEqual(body["profile"]["person_type"], "PF")
        self.assertEqual(body["profile"]["full_name"], "Ana Silva")
        self.assertEqual(body["profile"]["phone"], "11912345678")
        self.assertEqual(body["profile"]["document_masked"], "***.***.***-25")
        self.assertIs(body["profile"]["identity_locked"], True)
        self.assertNotIn(profile.document, response.content.decode())
        self.assert_private(response)

    def test_me_pj_masks_alphanumeric_document_and_exposes_company_fields(self):
        user = self.create_user("me-pj@example.com", verified=True)
        profile = self.create_profile(
            user, dict(PJ, trade_name="Alfa Grill")
        )
        self.client.force_login(user)

        response = self.client.get(self.me_url)

        self.assertEqual(response.status_code, 200)
        body = response.json()["profile"]
        self.assertEqual(
            set(body),
            {
                "id",
                "person_type",
                "document_masked",
                "identity_locked",
                "legal_name",
                "trade_name",
                "responsible_name",
                "phone",
                "created_at",
                "updated_at",
            },
        )
        self.assertEqual(body["person_type"], "PJ")
        self.assertEqual(body["legal_name"], "Picanha Alfa Ltda")
        self.assertEqual(body["trade_name"], "Alfa Grill")
        self.assertEqual(body["responsible_name"], "Bruno Souza")
        self.assertEqual(body["document_masked"], "**.***.***/****-35")
        self.assertNotIn(profile.document, response.content.decode())
        self.assertNotIn("full_name", body)

    def test_accounts_me_does_not_leak_the_commercial_document(self):
        user = self.create_user("me-no-document@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.client.get("/api/accounts/me/")

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertNotIn(profile.document, body)
        self.assertNotIn("document", response.json()["user"])


class ProfileConfirmTests(ClientsAPITestCase):
    def test_confirm_pf_returns_200_and_persists_canonical_data(self):
        user = self.create_user("confirm-pf@example.com", verified=True)
        self.client.force_login(user)

        response = self.post_json(self.confirm_url, PF)

        self.assertEqual(response.status_code, 200)
        body = response.json()["profile"]
        self.assertEqual(body["person_type"], "PF")
        self.assertEqual(body["document_masked"], "***.***.***-25")
        self.assertEqual(body["phone"], "11912345678")
        self.assertNotIn(PF["document"], response.content.decode())
        profile = ClientProfile.objects.get(user=user)
        self.assertEqual(profile.document, "52998224725")
        self.assertEqual(profile.full_name, "Ana Silva")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)
        self.assert_private(response)

    def test_confirm_pj_normalizes_masked_and_lowercase_alphanumeric_document(self):
        user = self.create_user("confirm-pj@example.com", verified=True)
        self.client.force_login(user)
        payload = dict(
            PJ,
            document="12.abc.345/01de-35",
            trade_name="Alfa Grill",
            phone="(11) 3234-5678",
        )

        response = self.post_json(self.confirm_url, payload)

        self.assertEqual(response.status_code, 200)
        profile = ClientProfile.objects.get(user=user)
        self.assertEqual(profile.person_type, "PJ")
        self.assertEqual(profile.document, "12ABC34501DE35")
        self.assertEqual(profile.legal_name, "Picanha Alfa Ltda")
        self.assertEqual(profile.trade_name, "Alfa Grill")
        self.assertEqual(profile.responsible_name, "Bruno Souza")
        self.assertEqual(profile.phone, "1132345678")
        self.assertNotIn(profile.document, response.content.decode())

    def test_confirm_numeric_legacy_pj_document(self):
        user = self.create_user("confirm-pj-numeric@example.com", verified=True)
        self.client.force_login(user)
        payload = dict(PJ, document="11.222.333/0001-81")

        response = self.post_json(self.confirm_url, payload)

        self.assertEqual(response.status_code, 200)
        profile = ClientProfile.objects.get(user=user)
        self.assertEqual(profile.person_type, "PJ")
        self.assertEqual(profile.document, "11222333000181")
        self.assertEqual(
            response.json()["profile"]["document_masked"],
            "**.***.***/****-81",
        )
        self.assertNotIn(profile.document, response.content.decode())

    def test_confirm_is_idempotent_with_equivalent_canonical_data(self):
        user = self.create_user("confirm-idempotent@example.com", verified=True)
        self.client.force_login(user)

        first = self.post_json(self.confirm_url, PF)
        second = self.post_json(
            self.confirm_url,
            dict(PF, document="52998224725", phone="11912345678"),
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            first.json()["profile"]["id"], second.json()["profile"]["id"]
        )
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_divergent_confirmation_is_409_identity_locked_without_overwrite(self):
        user = self.create_user("confirm-divergent@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.post_json(
            self.confirm_url, dict(PF, phone="(11) 3234-5678")
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "identity_locked")
        profile.refresh_from_db()
        self.assertEqual(profile.phone, "11912345678")
        self.assertEqual(profile.full_name, "Ana Silva")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_document_of_another_account_is_unavailable_without_the_owner(self):
        owner = self.create_user("document-owner@example.com", verified=True)
        owner_profile = self.create_profile(owner)
        other = self.create_user("document-other@example.com", verified=True)
        self.client.force_login(other)

        response = self.post_json(self.confirm_url, PF)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "document_unavailable")
        body = response.content.decode()
        self.assertNotIn(owner.email, body)
        self.assertNotIn(owner_profile.full_name, body)
        self.assertNotIn(PF["document"], body)
        self.assertFalse(ClientProfile.objects.filter(user=other).exists())

    def test_invalid_document_is_400_and_persists_nothing(self):
        user = self.create_user("confirm-invalid@example.com", verified=True)
        self.client.force_login(user)
        payload = dict(PF, document="529.982.247-24")

        response = self.post_json(self.confirm_url, payload)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("document", response.json()["fields"])
        self.assertNotIn(payload["document"], response.content.decode())
        self.assertNotIn(payload["full_name"], response.content.decode())
        self.assertFalse(ClientProfile.objects.filter(user=user).exists())
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_confirmed_true_does_not_unlock_an_existing_identity(self):
        user = self.create_user("confirm-locked-flag@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.patch_json(
            self.me_url,
            {
                "confirmed": True,
                "person_type": "PJ",
                "document": "12.ABC.345/01DE-35",
            },
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "identity_locked")
        profile.refresh_from_db()
        self.assertEqual(profile.person_type, "PF")
        self.assertEqual(profile.document, "52998224725")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)


class ProfilePatchTests(ClientsAPITestCase):
    def test_patch_pf_updates_only_allowed_fields(self):
        user = self.create_user("patch-pf@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.patch_json(
            self.me_url,
            {"phone": "(11) 3234-5678", "full_name": "  Ana Souza  "},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()["profile"]
        self.assertEqual(body["phone"], "1132345678")
        self.assertEqual(body["full_name"], "Ana Souza")
        self.assertEqual(body["document_masked"], "***.***.***-25")
        profile.refresh_from_db()
        self.assertEqual(profile.phone, "1132345678")
        self.assertEqual(profile.full_name, "Ana Souza")
        self.assertEqual(profile.document, "52998224725")
        self.assertEqual(profile.person_type, "PF")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_patch_pj_updates_company_names_and_phone(self):
        user = self.create_user("patch-pj@example.com", verified=True)
        profile = self.create_profile(user, dict(PJ, trade_name="Alfa Grill"))
        self.client.force_login(user)

        response = self.patch_json(
            self.me_url,
            {
                "legal_name": "Picanha Beta Ltda",
                "trade_name": "",
                "responsible_name": "Carla Lima",
                "phone": "(11) 91234-5678",
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()["profile"]
        self.assertEqual(body["legal_name"], "Picanha Beta Ltda")
        self.assertEqual(body["trade_name"], "")
        self.assertEqual(body["responsible_name"], "Carla Lima")
        self.assertEqual(body["phone"], "11912345678")
        profile.refresh_from_db()
        self.assertEqual(profile.document, "12ABC34501DE35")
        self.assertEqual(profile.person_type, "PJ")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_patch_rejects_identity_and_owner_fields_even_with_same_value(self):
        user = self.create_user("patch-locked@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)
        cases = {
            "person_type": profile.person_type,
            "document": profile.document,
            "user": user.pk,
            "user_id": user.pk,
            "profile": profile.pk,
            "profile_id": profile.pk,
            "client_profile": profile.pk,
            "client_profile_id": profile.pk,
        }

        for field, value in cases.items():
            with self.subTest(field=field):
                response = self.patch_json(self.me_url, {field: value})
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["code"], "identity_locked")
                self.assertIn(field, response.json()["fields"])
                self.assertNotIn(str(value), response.content.decode())

                profile.refresh_from_db()
                self.assertEqual(profile.person_type, "PF")
                self.assertEqual(profile.document, "52998224725")
                self.assertEqual(profile.phone, "11912345678")

    def test_patch_rejects_unknown_fields_without_any_change(self):
        user = self.create_user("patch-unknown@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.patch_json(
            self.me_url, {"phone": "(11) 3234-5678", "confirmed": True}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("non_field_errors", response.json()["fields"])
        self.assertNotIn("confirmed", response.content.decode())
        profile.refresh_from_db()
        self.assertEqual(profile.phone, "11912345678")

    def test_patch_without_profile_is_404(self):
        user = self.create_user("patch-no-profile@example.com", verified=True)
        self.client.force_login(user)

        response = self.patch_json(self.me_url, {"phone": "(11) 3234-5678"})

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "not_found")
        self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_patch_invalid_data_leaves_no_partial_state(self):
        user = self.create_user("patch-partial@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.patch_json(
            self.me_url,
            {"phone": "(11) 3234-5678", "full_name": ""},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("full_name", response.json()["fields"])
        profile.refresh_from_db()
        self.assertEqual(profile.phone, "11912345678")
        self.assertEqual(profile.full_name, "Ana Silva")

    def test_patch_rejects_names_not_allowed_for_the_person_type(self):
        pf_user = self.create_user("patch-pf-mixed@example.com", verified=True)
        pf_profile = self.create_profile(pf_user)
        self.client.force_login(pf_user)

        pf_response = self.patch_json(
            self.me_url, {"legal_name": "Picanha Ltda"}
        )

        self.assertEqual(pf_response.status_code, 400)
        self.assertIn("legal_name", pf_response.json()["fields"])
        pf_profile.refresh_from_db()
        self.assertEqual(pf_profile.legal_name, "")

        pj_user = self.create_user("patch-pj-mixed@example.com", verified=True)
        pj_profile = self.create_profile(pj_user, dict(PJ))
        self.client.force_login(pj_user)

        pj_response = self.patch_json(self.me_url, {"full_name": "Ana Silva"})

        self.assertEqual(pj_response.status_code, 400)
        self.assertIn("full_name", pj_response.json()["fields"])
        pj_profile.refresh_from_db()
        self.assertEqual(pj_profile.full_name, "")
