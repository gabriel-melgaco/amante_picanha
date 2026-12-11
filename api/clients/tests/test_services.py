from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, close_old_connections, connection
from django.test import TestCase, TransactionTestCase

from allauth.account.models import EmailAddress

from accounts.constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME
from clients.models import Address, ClientDocumentAudit, ClientProfile
from clients.services import (
    AddressNotFound,
    AdminAuthorizationRequired,
    ClientServiceError,
    CorrectionReasonInvalid,
    CorrectionReasonRequired,
    DocumentAlreadyInUse,
    DocumentUnchanged,
    InactiveAccount,
    ProfileAlreadyConfirmed,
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


def verified_primary_email(user):
    return EmailAddress.objects.create(
        user=user, email=user.email, primary=True, verified=True
    )


def grant_admin(user):
    permission = Permission.objects.get(
        content_type__app_label="accounts",
        content_type__model="user",
        codename=ADMIN_PERMISSION_CODENAME,
    )
    group, _created = Group.objects.get_or_create(name=ADMIN_GROUP_NAME)
    group.permissions.add(permission)
    user.groups.add(group)


class ConfirmationServiceTests(TestCase):
    def test_confirms_a_pf_profile_with_canonical_data(self):
        user = make_user("confirm-pf@example.com")

        profile = confirm_client_profile(user, **PF)

        self.assertEqual(profile.document, "52998224725")
        self.assertEqual(profile.phone, "11912345678")
        self.assertEqual(profile.full_name, "Ana Silva")
        self.assertEqual(profile.person_type, "PF")
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_confirms_a_pj_profile_with_optional_trade_name(self):
        user = make_user("confirm-pj@example.com")
        payload = dict(PJ, trade_name="Alfa Grill")

        profile = confirm_client_profile(user, **payload)

        self.assertEqual(profile.document, "12ABC34501DE35")
        self.assertEqual(profile.legal_name, "Picanha Alfa Ltda")
        self.assertEqual(profile.responsible_name, "Bruno Souza")
        self.assertEqual(profile.trade_name, "Alfa Grill")

    def test_phone_is_required_by_the_confirmation_service(self):
        user = make_user("confirm-no-phone@example.com")

        with self.assertRaises(ValidationError):
            confirm_client_profile(user, **dict(PF, phone=""))

        self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_type_specific_required_and_forbidden_fields(self):
        user = make_user("confirm-mixed@example.com")
        cases = (
            dict(PF, full_name=""),
            dict(PF, legal_name="Picanha Ltda"),
            dict(PF, trade_name="Picanha"),
            dict(PF, responsible_name="Bruno"),
            dict(PJ, legal_name=""),
            dict(PJ, responsible_name=""),
            dict(PJ, full_name="Ana Silva"),
        )

        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    confirm_client_profile(user, **payload)
                self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_invalid_document_and_unknown_type_are_refused(self):
        user = make_user("confirm-bad-doc@example.com")
        for overrides in (
            {"document": "529.982.247-24"},
            {"document": "12.ABC.345/01DE-35"},
            {"person_type": "XX"},
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValidationError):
                    confirm_client_profile(user, **dict(PF, **overrides))
                self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_repeating_the_same_confirmation_is_idempotent(self):
        user = make_user("confirm-idempotent@example.com")

        first = confirm_client_profile(user, **PF)
        second = confirm_client_profile(
            user,
            **dict(PF, document="52998224725", phone="11912345678"),
        )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_divergent_confirmation_is_refused_without_overwriting(self):
        user = make_user("confirm-divergent@example.com")
        original = confirm_client_profile(user, **PF)

        with self.assertRaises(ProfileAlreadyConfirmed):
            confirm_client_profile(user, **dict(PF, phone="(11) 3234-5678"))

        original.refresh_from_db()
        self.assertEqual(original.phone, "11912345678")
        self.assertEqual(original.full_name, "Ana Silva")

    def test_divergent_document_for_the_same_account_is_refused(self):
        user = make_user("confirm-second-doc@example.com")
        original = confirm_client_profile(user, **PF)

        with self.assertRaises(ProfileAlreadyConfirmed):
            confirm_client_profile(user, **dict(PF, document="111.444.777-35"))

        original.refresh_from_db()
        self.assertEqual(original.document, "52998224725")
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_divergent_name_confirmation_is_refused_without_overwriting(self):
        user = make_user("confirm-name-divergence@example.com")
        original = confirm_client_profile(user, **PF)

        with self.assertRaises(ProfileAlreadyConfirmed):
            confirm_client_profile(user, **dict(PF, full_name="Ana Souza"))

        original.refresh_from_db()
        self.assertEqual(original.full_name, "Ana Silva")

    def test_unicode_digit_phone_is_refused_before_the_database(self):
        user = make_user("unicode-phone@example.com")

        with self.assertRaises(ValidationError) as caught:
            confirm_client_profile(user, **dict(PF, phone="119١٢٣٤٥٦٧٨"))

        self.assertNotIn("52998224725", str(caught.exception))
        self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_unexpected_database_error_is_wrapped_without_row_data(self):
        user = make_user("unexpected-db-error@example.com")
        error = IntegrityError("DETAIL: (52998224725, Ana Silva)")

        with patch(
            "clients.services.ClientProfile.objects.create",
            side_effect=error,
        ):
            with self.assertRaises(ClientServiceError) as caught:
                confirm_client_profile(user, **PF)

        self.assertEqual(type(caught.exception), ClientServiceError)
        self.assertNotIn("52998224725", str(caught.exception))
        self.assertNotIn("Ana Silva", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_a_document_belongs_to_only_one_account(self):
        first_user = make_user("document-first@example.com")
        second_user = make_user("document-second@example.com")
        confirm_client_profile(first_user, **PF)

        with self.assertRaises(DocumentAlreadyInUse) as caught:
            confirm_client_profile(second_user, **PF)

        self.assertNotIn("52998224725", str(caught.exception))
        self.assertFalse(ClientProfile.objects.filter(user=second_user).exists())
        self.assertEqual(ClientProfile.objects.count(), 1)

    def test_masked_and_lowercase_documents_collide(self):
        first_user = make_user("case-first@example.com")
        second_user = make_user("case-second@example.com")
        confirm_client_profile(first_user, **PJ)

        with self.assertRaises(DocumentAlreadyInUse):
            confirm_client_profile(
                second_user,
                **dict(PJ, document="12.abc.345/01de-35"),
            )

        self.assertEqual(ClientProfile.objects.count(), 1)

    def test_inactive_account_cannot_confirm(self):
        user = make_user("inactive-confirm@example.com", is_active=False)

        with self.assertRaises(InactiveAccount):
            confirm_client_profile(user, **PF)

        self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_stale_active_object_cannot_confirm_for_inactive_persisted_account(self):
        user = make_user("stale-inactive-confirm@example.com")
        stale = User.objects.get(pk=user.pk)
        user.is_active = False
        user.save(update_fields=["is_active"])

        with self.assertRaises(InactiveAccount):
            confirm_client_profile(stale, **PF)

        self.assertFalse(ClientProfile.objects.filter(user_id=user.pk).exists())

    def test_pf_and_pj_payloads_are_never_merged(self):
        user = make_user("never-merged@example.com")

        confirm_client_profile(user, **PF)

        with self.assertRaises(ProfileAlreadyConfirmed):
            confirm_client_profile(
                user,
                **dict(PJ, document="AA345678000A29"),
            )

        profile = ClientProfile.objects.get(user=user)
        self.assertEqual(profile.person_type, "PF")
        self.assertEqual(profile.document, "52998224725")
        self.assertEqual(profile.legal_name, "")


class ConfirmationConcurrencyTests(TransactionTestCase):
    def _run(self, user_id, payload, barrier):
        close_old_connections()
        try:
            user = User.objects.get(pk=user_id)
            barrier.wait(timeout=10)
            profile = confirm_client_profile(user, **payload)
            return "ok", profile.pk
        except (DocumentAlreadyInUse, ProfileAlreadyConfirmed) as exc:
            return "refused", type(exc).__name__
        finally:
            close_old_connections()

    def _run_pair(self, first, second):
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._run, user_id, payload, barrier)
                for user_id, payload in (first, second)
            ]
            return [future.result(timeout=20) for future in futures]

    def test_concurrent_confirmation_with_the_same_document_creates_one_profile(self):
        first_user = make_user("race-doc-first@example.com")
        second_user = make_user("race-doc-second@example.com")

        results = self._run_pair(
            (first_user.pk, PF),
            (second_user.pk, PF),
        )

        self.assertEqual(sorted(result[0] for result in results), ["ok", "refused"])
        self.assertIn("DocumentAlreadyInUse", [result[1] for result in results])
        self.assertEqual(
            ClientProfile.objects.filter(document="52998224725").count(),
            1,
        )

    def test_concurrent_same_account_same_data_is_idempotent(self):
        user = make_user("race-same@example.com")

        results = self._run_pair(
            (user.pk, dict(PF)),
            (user.pk, dict(PF)),
        )

        self.assertEqual([result[0] for result in results], ["ok", "ok"])
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_concurrent_same_account_divergent_data_creates_one_profile(self):
        user = make_user("race-divergent@example.com")

        results = self._run_pair(
            (user.pk, dict(PF)),
            (
                user.pk,
                dict(PF, document="111.444.777-35", phone="(11) 3234-5678"),
            ),
        )

        self.assertEqual(sorted(result[0] for result in results), ["ok", "refused"])
        self.assertIn("ProfileAlreadyConfirmed", [result[1] for result in results])
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)


class AdminCorrectionConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.actor = make_user("race-correction-admin@example.com")
        verified_primary_email(self.actor)
        grant_admin(self.actor)

        self.first = confirm_client_profile(
            make_user("race-correction-first@example.com"), **PF
        )
        self.second = confirm_client_profile(
            make_user("race-correction-second@example.com"),
            **dict(PF, document="111.444.777-35"),
        )

    def _run(self, profile_id, barrier):
        close_old_connections()
        try:
            actor = User.objects.get(pk=self.actor.pk)
            profile = ClientProfile.objects.get(pk=profile_id)
            barrier.wait(timeout=10)
            corrected = correct_client_profile_document(
                actor,
                profile,
                person_type="PF",
                document="12345678909",
                reason_code="document_typo",
            )
            return "ok", corrected.pk
        except DocumentAlreadyInUse as exc:
            return "refused", type(exc).__name__
        finally:
            close_old_connections()

    def test_two_admins_racing_for_the_same_document_create_one_audit(self):
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self._run, profile_id, barrier)
                for profile_id in (self.first.pk, self.second.pk)
            ]
            results = [future.result(timeout=20) for future in futures]

        self.assertEqual(sorted(result[0] for result in results), ["ok", "refused"])
        self.assertIn("DocumentAlreadyInUse", [result[1] for result in results])
        self.assertEqual(
            ClientProfile.objects.filter(document="12345678909").count(),
            1,
        )
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)
        self.assertEqual(
            ClientProfile.objects.exclude(document="12345678909").count(),
            1,
        )


class AddressServiceTests(TestCase):
    def setUp(self):
        self.profile = confirm_client_profile(
            make_user("address-service@example.com"), **PF
        )

    def address_payload(self, **overrides):
        payload = {
            "postal_code": "01310-100",
            "street": "Avenida Paulista",
            "number": "1000",
            "complement": "10o andar",
            "district": "Bela Vista",
            "city": "São Paulo",
            "state": "sp",
            "label": "Casa",
        }
        payload.update(overrides)
        return payload

    def test_creates_multiple_canonical_addresses_for_the_owner(self):
        first = create_address(self.profile.user, **self.address_payload())
        second = create_address(
            self.profile.user,
            **self.address_payload(label="Trabalho", number="2000"),
        )

        self.assertEqual(first.postal_code, "01310100")
        self.assertEqual(first.state, "SP")
        self.assertEqual(
            {address.pk for address in list_addresses(self.profile.user)},
            {first.pk, second.pk},
        )

    def test_no_number_address_is_supported(self):
        address = create_address(
            self.profile.user,
            **self.address_payload(number="", no_number=True),
        )

        self.assertTrue(address.no_number)
        self.assertEqual(address.number, "")

    def test_invalid_or_partial_address_is_not_persisted(self):
        cases = (
            {"postal_code": "0131010"},
            {"street": "   "},
            {"district": ""},
            {"city": ""},
            {"state": "XX"},
            {"number": "", "no_number": False},
            {"number": "1000", "no_number": True},
        )

        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValidationError):
                    create_address(self.profile.user, **self.address_payload(**overrides))
                self.assertEqual(Address.objects.count(), 0)

    def test_addresses_are_isolated_between_owners(self):
        other_profile = confirm_client_profile(
            make_user("other-address-owner@example.com"),
            **dict(PF, document="111.444.777-35"),
        )
        address = create_address(self.profile.user, **self.address_payload())

        with self.assertRaises(AddressNotFound):
            get_owned_address(other_profile.user, address.pk)
        with self.assertRaises(AddressNotFound):
            update_address(other_profile.user, address.pk, city="Rio de Janeiro")

        self.assertEqual(list(list_addresses(other_profile.user)), [])
        address.refresh_from_db()
        self.assertEqual(address.city, "São Paulo")

    def test_manual_correction_updates_the_owned_address(self):
        address = create_address(self.profile.user, **self.address_payload())

        updated = update_address(
            self.profile.user,
            address.pk,
            postal_code="20040-020",
            street="Rua da Assembleia",
            number="10",
            complement="",
            district="Centro",
            city="Rio de Janeiro",
            state="rj",
            label="Escritório",
        )

        self.assertEqual(updated.postal_code, "20040020")
        self.assertEqual(updated.state, "RJ")
        self.assertEqual(updated.street, "Rua da Assembleia")
        self.assertEqual(updated.number, "10")

    def test_invalid_update_leaves_the_stored_row_untouched(self):
        address = create_address(self.profile.user, **self.address_payload())

        with self.assertRaises(ValidationError):
            update_address(self.profile.user, address.pk, number="")

        address.refresh_from_db()
        self.assertEqual(address.number, "1000")

    def test_unknown_update_field_is_a_programming_error(self):
        address = create_address(self.profile.user, **self.address_payload())

        with self.assertRaises(ValueError):
            update_address(self.profile.user, address.pk, owner_id=1)


class AdminCorrectionServiceTests(TestCase):
    def setUp(self):
        self.actor = make_user("correct-admin@example.com")
        verified_primary_email(self.actor)
        grant_admin(self.actor)

        self.target = make_user("correct-target@example.com")
        self.profile = confirm_client_profile(self.target, **PF)

    def test_authorized_correction_updates_the_document_and_audits_without_pii(self):
        old_document = self.profile.document
        new_document = "11144477735"

        corrected = correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
        )

        self.assertEqual(corrected.document, new_document)
        audit = ClientDocumentAudit.objects.get(profile=self.profile)
        self.assertEqual(audit.actor, self.actor)
        self.assertEqual(audit.previous_person_type, "PF")
        self.assertEqual(audit.new_person_type, "PF")
        self.assertEqual(audit.reason_code, "document_typo")
        self.assertEqual(audit.reason, "")
        self.assertEqual(
            audit.get_reason_code_display(),
            "Erro de digitação no documento",
        )
        self.assertEqual(len(audit.previous_document_fingerprint), 64)
        self.assertEqual(len(audit.new_document_fingerprint), 64)
        self.assertNotEqual(audit.previous_document_fingerprint, old_document)
        self.assertNotEqual(audit.new_document_fingerprint, new_document)
        self.assertNotIn(old_document, audit.previous_document_fingerprint)
        self.assertNotIn(new_document, audit.new_document_fingerprint)
        self.assertNotIn(old_document, str(audit))
        self.assertNotIn(new_document, str(audit))

    def test_authorized_type_change_requires_and_stores_new_type_fields(self):
        corrected = correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PJ",
            document="AA345678/000A-29",
            reason_code="person_type_change",
            legal_name="Picanha Beta Ltda",
            trade_name="Beta Grill",
            responsible_name="Carla Lima",
        )

        self.assertEqual(corrected.person_type, "PJ")
        self.assertEqual(corrected.document, "AA345678000A29")
        self.assertEqual(corrected.full_name, "")
        self.assertEqual(corrected.legal_name, "Picanha Beta Ltda")
        self.assertEqual(corrected.trade_name, "Beta Grill")
        self.assertEqual(corrected.responsible_name, "Carla Lima")
        audit = ClientDocumentAudit.objects.get(profile=self.profile)
        self.assertEqual(audit.previous_person_type, "PF")
        self.assertEqual(audit.new_person_type, "PJ")

    def test_type_unchanged_rejects_name_changes_without_audit(self):
        with self.assertRaises(ValidationError):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-35",
                reason_code="document_typo",
                full_name="Ana Souza",
            )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(self.profile.full_name, "Ana Silva")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_type_unchanged_allows_repeating_the_current_name(self):
        corrected = correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
            full_name="Ana Silva",
        )

        self.assertEqual(corrected.document, "11144477735")
        self.assertEqual(corrected.full_name, "Ana Silva")
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)

    def test_pj_document_correction_preserves_company_names(self):
        pj_profile = confirm_client_profile(
            make_user("pj-doc-correction@example.com"),
            **dict(PJ, trade_name="Alfa Grill"),
        )

        corrected = correct_client_profile_document(
            self.actor,
            pj_profile,
            person_type="PJ",
            document="AA345678/000A-29",
            reason_code="document_typo",
        )

        self.assertEqual(corrected.document, "AA345678000A29")
        self.assertEqual(corrected.legal_name, "Picanha Alfa Ltda")
        self.assertEqual(corrected.trade_name, "Alfa Grill")
        self.assertEqual(corrected.responsible_name, "Bruno Souza")
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)

    def test_pj_to_pf_change_clears_company_fields_and_audits_types(self):
        pj_profile = confirm_client_profile(
            make_user("pj-to-pf@example.com"),
            **PJ,
        )

        corrected = correct_client_profile_document(
            self.actor,
            pj_profile,
            person_type="PF",
            document="123.456.789-09",
            reason_code="person_type_change",
            full_name="Ana Silva",
        )

        self.assertEqual(corrected.person_type, "PF")
        self.assertEqual(corrected.document, "12345678909")
        self.assertEqual(corrected.full_name, "Ana Silva")
        self.assertEqual(corrected.legal_name, "")
        self.assertEqual(corrected.trade_name, "")
        self.assertEqual(corrected.responsible_name, "")
        audit = ClientDocumentAudit.objects.get(profile=pj_profile)
        self.assertEqual(audit.previous_person_type, "PJ")
        self.assertEqual(audit.new_person_type, "PF")

    def test_reason_code_outside_catalog_is_refused_without_pii(self):
        payloads = (
            f"Corrigido de {self.profile.document[:3]}:{self.profile.document[3:6]}:"
            f"{self.profile.document[6:9]}:{self.profile.document[9:]}",
            "Novo documento: 111.444.777-35",
            "Novo documento: 11144477735",
        )

        for reason_code in payloads:
            with self.subTest(reason_code=reason_code):
                with self.assertRaises(CorrectionReasonInvalid) as caught:
                    correct_client_profile_document(
                        self.actor,
                        self.profile,
                        person_type="PF",
                        document="111.444.777-35",
                        reason_code=reason_code,
                    )

                self.assertNotIn(self.profile.document, str(caught.exception))
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.document, "52998224725")
                self.assertEqual(ClientDocumentAudit.objects.count(), 0)

        with self.assertRaises(CorrectionReasonInvalid):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PJ",
                document="AA345678/000A-29",
                reason_code="AA.345.678/000A-29",
                legal_name="Picanha Beta Ltda",
                responsible_name="Carla Lima",
            )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_reason_code_catalog_is_closed(self):
        with self.assertRaises(CorrectionReasonInvalid):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-35",
                reason_code="x" * 1000,
            )
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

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

    def test_unexpected_database_error_is_wrapped_without_row_data(self):
        error = IntegrityError("DETAIL: (52998224725, Ana Silva)")

        with patch(
            "clients.services._apply_identity_correction",
            side_effect=error,
        ):
            with self.assertRaises(ClientServiceError) as caught:
                correct_client_profile_document(
                    self.actor,
                    self.profile,
                    person_type="PF",
                    document="111.444.777-35",
                    reason_code="document_typo",
                )

        self.assertEqual(type(caught.exception), ClientServiceError)
        self.assertNotIn("52998224725", str(caught.exception))
        self.assertNotIn("Ana Silva", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_fingerprints_are_deterministic_for_the_same_document(self):
        other = confirm_client_profile(
            make_user("fingerprint-other@example.com"),
            **dict(PF, document="123.456.789-09"),
        )

        correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
        )
        correct_client_profile_document(
            self.actor,
            other,
            person_type="PF",
            document="529.982.247-25",
            reason_code="document_typo",
        )

        first_audit = ClientDocumentAudit.objects.get(profile=self.profile)
        second_audit = ClientDocumentAudit.objects.get(profile=other)
        self.assertEqual(
            first_audit.previous_document_fingerprint,
            second_audit.new_document_fingerprint,
        )

    def test_type_change_without_required_new_fields_is_refused(self):
        with self.assertRaises(ValidationError):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PJ",
                document="AA345678/000A-29",
                reason_code="document_typo",
            )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.person_type, "PF")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_unauthorized_actor_is_refused_without_effect(self):
        actor = make_user("not-admin@example.com")
        verified_primary_email(actor)
        original = self.profile.document

        with self.assertRaises(AdminAuthorizationRequired):
            correct_client_profile_document(
                actor,
                self.profile,
                person_type="PF",
                document="11144477735",
                reason_code="document_typo",
            )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, original)
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_staff_or_superuser_flags_do_not_authorize(self):
        actor = make_user(
            "flags-only@example.com",
            is_staff=True,
            is_superuser=True,
        )
        verified_primary_email(actor)

        with self.assertRaises(AdminAuthorizationRequired):
            correct_client_profile_document(
                actor,
                self.profile,
                person_type="PF",
                document="11144477735",
                reason_code="document_typo",
            )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_unverified_or_inactive_admin_is_refused(self):
        unverified = make_user("unverified-admin@example.com")
        EmailAddress.objects.create(
            user=unverified, email=unverified.email, primary=True, verified=False
        )
        grant_admin(unverified)

        inactive = make_user("inactive-admin@example.com", is_active=False)
        verified_primary_email(inactive)
        grant_admin(inactive)

        for actor in (unverified, inactive):
            with self.subTest(actor=actor.email):
                with self.assertRaises(AdminAuthorizationRequired):
                    correct_client_profile_document(
                        actor,
                        self.profile,
                        person_type="PF",
                        document="11144477735",
                        reason_code="document_typo",
                    )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_missing_or_blank_reason_code_is_refused(self):
        for reason_code in ("", "   ", None):
            with self.subTest(reason_code=reason_code):
                with self.assertRaises(CorrectionReasonRequired):
                    correct_client_profile_document(
                        self.actor,
                        self.profile,
                        person_type="PF",
                        document="11144477735",
                        reason_code=reason_code,
                    )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_unchanged_document_is_refused(self):
        with self.assertRaises(DocumentUnchanged):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document=self.profile.document,
                reason_code="document_typo",
            )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_document_conflict_is_refused_without_partial_effect(self):
        other = confirm_client_profile(
            make_user("other-corrected@example.com"),
            **dict(PF, document="111.444.777-35"),
        )

        with self.assertRaises(DocumentAlreadyInUse):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document=other.document,
                reason_code="document_typo",
            )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_invalid_document_is_refused_without_partial_effect(self):
        with self.assertRaises(ValidationError):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PF",
                document="111.444.777-34",
                reason_code="document_typo",
            )

        with self.assertRaises(ValidationError):
            correct_client_profile_document(
                self.actor,
                self.profile,
                person_type="PJ",
                document="AA345678/000A-28",
                reason_code="document_typo",
                legal_name="Picanha Ltda",
                responsible_name="Bruno",
            )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(self.profile.person_type, "PF")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_audit_write_failure_rolls_back_the_correction(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE OR REPLACE FUNCTION test_clients_fail_audit_insert()
                RETURNS trigger
                LANGUAGE plpgsql
                AS $$
                BEGIN
                    RAISE EXCEPTION 'forced audit failure'
                        USING ERRCODE = 'integrity_constraint_violation';
                END;
                $$
                """
            )
            cursor.execute(
                """
                CREATE TRIGGER test_clients_fail_audit_insert
                BEFORE INSERT ON clients_clientdocumentaudit
                FOR EACH ROW
                EXECUTE FUNCTION test_clients_fail_audit_insert()
                """
            )
        try:
            with self.assertRaises(ClientServiceError):
                correct_client_profile_document(
                    self.actor,
                    self.profile,
                    person_type="PF",
                    document="111.444.777-35",
                    reason_code="document_typo",
                )
        finally:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    DROP TRIGGER IF EXISTS test_clients_fail_audit_insert
                    ON clients_clientdocumentaudit
                    """
                )
                cursor.execute(
                    "DROP FUNCTION IF EXISTS test_clients_fail_audit_insert()"
                )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_correction_does_not_touch_other_identities(self):
        other = confirm_client_profile(
            make_user("untouched@example.com"),
            **dict(PF, document="111.444.777-35"),
        )

        correct_client_profile_document(
            self.actor,
            self.profile,
            person_type="PF",
            document="12345678909",
            reason_code="document_typo",
        )

        other.refresh_from_db()
        self.assertEqual(other.document, "11144477735")
        self.assertEqual(ClientProfile.objects.count(), 2)
