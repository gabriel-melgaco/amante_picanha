from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from allauth.account.models import EmailAddress

from accounts.constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME
from clients.models import Address, ClientDocumentAudit, ClientProfile
from clients.services import (
    AddressNotFound,
    ClientServiceError,
    CorrectionReasonRequired,
    InactiveAccount,
    confirm_client_profile,
    correct_client_profile_document,
    create_address,
    get_owned_address,
    list_addresses,
    update_address,
)

User = get_user_model()

PF = {
    "person_type": "PF",
    "document": "529.982.247-25",
    "full_name": "Ana Silva",
    "phone": "(11) 91234-5678",
}
PJ = {
    "person_type": "PJ",
    "document": "12.ABC.345/01DE-35",
    "legal_name": "Picanha Alfa Ltda",
    "responsible_name": "Bruno Souza",
    "phone": "(11) 3234-5678",
}


def make_user(email, **extra):
    return User.objects.create_user(email, "password-123", **extra)


def make_admin():
    actor = make_user("hardening-admin@example.com")
    EmailAddress.objects.create(
        user=actor, email=actor.email, primary=True, verified=True
    )
    permission = Permission.objects.get(
        content_type__app_label="accounts",
        content_type__model="user",
        codename=ADMIN_PERMISSION_CODENAME,
    )
    group, _created = Group.objects.get_or_create(name=ADMIN_GROUP_NAME)
    group.permissions.add(permission)
    actor.groups.add(group)
    return actor


def address_payload(**overrides):
    payload = {
        "postal_code": "01310-100",
        "street": "Avenida Paulista",
        "number": "1000",
        "complement": "10o andar",
        "district": "Bela Vista",
        "city": "São Paulo",
        "state": "SP",
        "label": "Casa",
    }
    payload.update(overrides)
    return payload


class ConfirmedIdentityImmutabilityTests(TestCase):
    def setUp(self):
        self.user = make_user("immutable-owner@example.com")
        self.profile = confirm_client_profile(self.user, **PF)

    def assert_identity_unchanged(self):
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.person_type, "PF")
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(self.profile.full_name, "Ana Silva")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_direct_save_cannot_change_the_document(self):
        self.profile.document = "11144477735"

        with self.assertRaises(ValidationError):
            self.profile.save()

        self.assert_identity_unchanged()

    def test_direct_save_cannot_change_person_type_and_document(self):
        self.profile.person_type = "PJ"
        self.profile.document = "12ABC34501DE35"
        self.profile.full_name = ""
        self.profile.legal_name = "Picanha Beta Ltda"
        self.profile.responsible_name = "Carla Lima"

        with self.assertRaises(ValidationError):
            self.profile.save()

        self.assert_identity_unchanged()

    def test_save_update_fields_cannot_change_the_document(self):
        self.profile.document = "11144477735"

        with self.assertRaises(ValidationError):
            self.profile.save(update_fields=["document"])

        self.assert_identity_unchanged()

    def test_save_update_fields_cannot_change_person_type(self):
        self.profile.person_type = "PJ"
        self.profile.document = "12ABC34501DE35"
        self.profile.full_name = ""
        self.profile.legal_name = "Picanha Beta Ltda"
        self.profile.responsible_name = "Carla Lima"

        with self.assertRaises(ValidationError):
            self.profile.save(
                update_fields=[
                    "person_type",
                    "document",
                    "full_name",
                    "legal_name",
                    "responsible_name",
                ]
            )

        self.assert_identity_unchanged()

    def test_queryset_update_cannot_change_the_document(self):
        with self.assertRaises(ValidationError):
            ClientProfile.objects.filter(pk=self.profile.pk).update(
                document="11144477735"
            )

        self.assert_identity_unchanged()

    def test_queryset_bulk_update_cannot_change_person_type(self):
        self.profile.person_type = "PJ"
        self.profile.document = "12ABC34501DE35"
        self.profile.full_name = ""
        self.profile.legal_name = "Picanha Beta Ltda"
        self.profile.responsible_name = "Carla Lima"

        with self.assertRaises(ValidationError):
            ClientProfile.objects.bulk_update(
                [self.profile],
                ["person_type", "document", "full_name", "legal_name",
                 "responsible_name"],
            )

        self.assert_identity_unchanged()

    def test_bulk_create_with_conflict_cannot_change_the_document(self):
        conflicting = ClientProfile(
            user=self.user,
            person_type="PF",
            document="11144477735",
            full_name="Ana Silva",
            phone="11912345678",
        )

        with self.assertRaises(ValidationError):
            ClientProfile.objects.bulk_create(
                [conflicting],
                update_conflicts=True,
                update_fields=["document"],
                unique_fields=["user"],
            )

        self.assert_identity_unchanged()

    def test_phone_and_names_can_still_change_directly(self):
        self.profile.phone = "(11) 3234-5678"
        self.profile.full_name = "Ana Souza"
        self.profile.save()

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.phone, "1132345678")
        self.assertEqual(self.profile.full_name, "Ana Souza")
        self.assertEqual(self.profile.document, "52998224725")

    def test_saving_only_non_identity_fields_ignores_stale_identity_values(self):
        self.profile.document = "11144477735"
        self.profile.phone = "(11) 3234-5678"

        self.profile.save(update_fields=["phone"])

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(self.profile.phone, "1132345678")


class StructuredCorrectionReasonTests(TestCase):
    def setUp(self):
        self.actor = make_admin()
        self.profile = confirm_client_profile(
            make_user("structured-reason-target@example.com"), **PF
        )

    def test_valid_code_is_stored_without_free_text(self):
        corrected = correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
        )

        self.assertEqual(corrected.document, "11144477735")
        audit = ClientDocumentAudit.objects.get(profile=self.profile)
        self.assertEqual(audit.reason_code, "document_typo")
        self.assertEqual(audit.reason, "")
        self.assertEqual(
            audit.get_reason_code_display(),
            "Erro de digitação no documento",
        )
        self.assertEqual(audit.actor, self.actor)

    def test_document_with_nonstandard_separators_is_not_persisted_as_reason(self):
        payloads = (
            f"Corrigido de {self.profile.document[:3]}:{self.profile.document[3:6]}:"
            f"{self.profile.document[6:9]}:{self.profile.document[9:]}",
            "111:444:777:35",
            "Novo documento 111.444.777-35",
        )

        for reason_code in payloads:
            with self.subTest(reason_code=reason_code):
                with self.assertRaises(ClientServiceError) as caught:
                    correct_client_profile_document(
                        self.actor,
                        self.profile,
                        person_type="PF",
                        document="111.444.777-35",
                        reason_code=reason_code,
                    )

                self.assertNotIn("529", str(caught.exception))
                self.assertNotIn("111", str(caught.exception))
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.document, "52998224725")
                self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_unknown_code_is_refused_without_echoing_the_payload(self):
        with self.assertRaises(ClientServiceError) as caught:
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-35",
                reason_code="cpf-52998224725",
            )

        self.assertNotIn("52998224725", str(caught.exception))
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_missing_or_non_string_code_is_refused(self):
        for reason_code in ("", "   ", None, 1, ["document_typo"]):
            with self.subTest(reason_code=reason_code):
                with self.assertRaises((ClientServiceError, ValidationError)):
                    correct_client_profile_document(
                        self.actor,
                        self.profile,
                        person_type="PF",
                        document="111.444.777-35",
                        reason_code=reason_code,
                    )

                self.profile.refresh_from_db()
                self.assertEqual(self.profile.document, "52998224725")
                self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_blank_code_raises_the_specific_required_error(self):
        with self.assertRaises(CorrectionReasonRequired):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-35",
                reason_code="   ",
            )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_reason_alias_accepts_only_a_catalog_code(self):
        corrected = correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="111.444.777-35",
            reason="document_typo",
        )

        self.assertEqual(corrected.document, "11144477735")
        audit = ClientDocumentAudit.objects.get(profile=self.profile)
        self.assertEqual(audit.reason_code, "document_typo")
        self.assertEqual(audit.reason, "")

    def test_reason_alias_rejects_free_text(self):
        with self.assertRaises(ClientServiceError) as caught:
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-35",
                reason="Corrigido de 529:982:247:25",
            )

        self.assertNotIn("529", str(caught.exception))
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_both_reason_fields_are_refused_together(self):
        with self.assertRaises(ClientServiceError):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-35",
                reason_code="document_typo",
                reason="document_typo",
            )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_legacy_audit_insert_is_refused_before_new_corrections(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ClientDocumentAudit.objects.create(
                    actor=self.actor,
                    profile=self.profile,
                    previous_person_type="PF",
                    new_person_type="PF",
                    previous_document_fingerprint="a" * 64,
                    new_document_fingerprint="b" * 64,
                    reason="Legacy free text with CPF 529:982:247:25",
                )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

        correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
        )

        audit = ClientDocumentAudit.objects.get(profile=self.profile)
        self.assertEqual(audit.reason, "")
        self.assertEqual(audit.reason_code, "document_typo")


class AddressActorTests(TestCase):
    def setUp(self):
        self.user_a = make_user("address-actor-a@example.com")
        self.user_b = make_user("address-actor-b@example.com")
        self.profile_a = confirm_client_profile(self.user_a, **PF)
        self.profile_b = confirm_client_profile(
            self.user_b, **dict(PF, document="111.444.777-35")
        )
        self.address_b = create_address(self.user_b, **address_payload())

    def test_owner_creates_and_lists_only_own_addresses(self):
        address_a = create_address(self.user_a, **address_payload(city="Campinas"))

        self.assertEqual([address.pk for address in list_addresses(self.user_a)],
                         [address_a.pk])
        self.assertEqual([address.pk for address in list_addresses(self.user_b)],
                         [self.address_b.pk])

    def test_foreign_address_id_is_not_visible_or_mutable(self):
        with self.assertRaises(AddressNotFound):
            get_owned_address(self.user_a, self.address_b.pk)

        with self.assertRaises(AddressNotFound):
            update_address(
                self.user_a,
                self.address_b.pk,
                city="Rio de Janeiro",
            )

        self.address_b.refresh_from_db()
        self.assertEqual(self.address_b.city, "São Paulo")

    def test_foreign_and_missing_ids_are_indistinguishable(self):
        with self.assertRaises(AddressNotFound) as foreign:
            get_owned_address(self.user_a, self.address_b.pk)
        with self.assertRaises(AddressNotFound) as missing:
            get_owned_address(self.user_a, 999999)

        self.assertEqual(type(foreign.exception), type(missing.exception))
        self.assertEqual(str(foreign.exception), str(missing.exception))

    def test_profile_object_cannot_be_used_as_the_authenticated_actor(self):
        with self.assertRaises(InactiveAccount):
            create_address(self.profile_b, **address_payload())
        with self.assertRaises(InactiveAccount):
            list_addresses(self.profile_b)

        self.assertEqual(
            Address.objects.filter(profile=self.profile_b).count(),
            1,
        )

    def test_anonymous_user_cannot_operate_addresses(self):
        anonymous = AnonymousUser()

        operations = (
            lambda: create_address(anonymous, **address_payload()),
            lambda: list_addresses(anonymous),
            lambda: get_owned_address(anonymous, self.address_b.pk),
            lambda: update_address(anonymous, self.address_b.pk, city="Rio"),
        )
        for operation in operations:
            with self.subTest(operation=operation):
                with self.assertRaises(InactiveAccount):
                    operation()

    def test_inactive_owner_cannot_operate_addresses(self):
        self.user_b.is_active = False
        self.user_b.save(update_fields=["is_active"])

        operations = (
            lambda: create_address(self.user_b, **address_payload()),
            lambda: list_addresses(self.user_b),
            lambda: get_owned_address(self.user_b, self.address_b.pk),
            lambda: update_address(self.user_b, self.address_b.pk, city="Rio"),
        )
        for operation in operations:
            with self.subTest(operation=operation):
                with self.assertRaises(InactiveAccount):
                    operation()

        self.assertTrue(Address.objects.filter(pk=self.address_b.pk).exists())
