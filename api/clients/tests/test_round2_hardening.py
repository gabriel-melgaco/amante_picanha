from threading import Event, Thread
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import Model, QuerySet
from django.test import TestCase, TransactionTestCase

from allauth.account.models import EmailAddress

from accounts.constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME
from clients.models import Address, ClientDocumentAudit, ClientProfile
from clients.services import (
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
    actor = make_user("round2-admin@example.com")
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
        "district": "Bela Vista",
        "city": "São Paulo",
        "state": "SP",
    }
    payload.update(overrides)
    return payload


def audit_values(profile, actor, **overrides):
    values = {
        "actor": actor,
        "profile": profile,
        "previous_person_type": "PF",
        "new_person_type": "PF",
        "previous_document_fingerprint": "a" * 64,
        "new_document_fingerprint": "b" * 64,
        "reason_code": "document_typo",
        "reason": "",
    }
    values.update(overrides)
    return values


class ForgedExistingInstanceTests(TestCase):
    def setUp(self):
        self.profile = confirm_client_profile(
            make_user("forged-instance@example.com"), **PF
        )

    def assert_identity_untouched(self):
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.person_type, "PF")
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_new_instance_with_existing_pk_cannot_change_document(self):
        forged = ClientProfile(
            pk=self.profile.pk,
            user=self.profile.user,
            person_type="PF",
            document="11144477735",
            full_name=self.profile.full_name,
            phone=self.profile.phone,
            created_at=self.profile.created_at,
            updated_at=self.profile.updated_at,
        )

        with self.assertRaises(ValidationError):
            forged.save()

        self.assert_identity_untouched()

    def test_new_instance_with_existing_pk_cannot_change_person_type(self):
        forged = ClientProfile(
            pk=self.profile.pk,
            user=self.profile.user,
            person_type="PJ",
            document="12ABC34501DE35",
            full_name="",
            legal_name="Picanha Beta Ltda",
            responsible_name="Carla Lima",
            phone=self.profile.phone,
            created_at=self.profile.created_at,
            updated_at=self.profile.updated_at,
        )

        with self.assertRaises(ValidationError):
            forged.save()

        self.assert_identity_untouched()

    def test_new_instance_with_existing_pk_and_update_fields_is_blocked(self):
        forged = ClientProfile(
            pk=self.profile.pk,
            user=self.profile.user,
            person_type="PF",
            document="11144477735",
            full_name=self.profile.full_name,
            phone=self.profile.phone,
            created_at=self.profile.created_at,
            updated_at=self.profile.updated_at,
        )

        with self.assertRaises(ValidationError):
            forged.save(update_fields=["document", "updated_at"])

        self.assert_identity_untouched()

    def test_base_queryset_update_cannot_change_the_document(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                QuerySet.update(
                    ClientProfile.objects.filter(pk=self.profile.pk),
                    document="11144477735",
                )

        self.assert_identity_untouched()

    def test_base_bulk_update_cannot_change_the_document(self):
        forged = ClientProfile.objects.get(pk=self.profile.pk)
        forged.document = "11144477735"

        with self.assertRaises(ValidationError):
            with transaction.atomic():
                QuerySet.bulk_update(
                    ClientProfile.objects.filter(pk=self.profile.pk),
                    [forged],
                    ["document"],
                )

        self.assert_identity_untouched()


class StaleSaveRaceTests(TransactionTestCase):
    def test_stale_save_committed_before_correction_does_not_prevent_it(self):
        actor = make_admin()
        profile = confirm_client_profile(
            make_user("stale-before-correction@example.com"), **PF
        )
        stale = ClientProfile.objects.get(pk=profile.pk)

        stale.save()

        correct_client_profile_document(
            actor,
            profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
        )

        profile.refresh_from_db()
        self.assertEqual(profile.document, "11144477735")
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)

    def test_stale_save_cannot_undo_an_audited_correction(self):
        actor = make_admin()
        profile = confirm_client_profile(
            make_user("stale-save-race@example.com"), **PF
        )
        stale = ClientProfile.objects.get(pk=profile.pk)
        reached_write = Event()
        release_write = Event()
        original_save = Model.save
        errors = []

        def delayed_save(instance, *args, **kwargs):
            if isinstance(instance, ClientProfile):
                reached_write.set()
                if not release_write.wait(10):
                    raise RuntimeError("stale save timed out")
            return original_save(instance, *args, **kwargs)

        def run_stale_save():
            close_old_connections()
            try:
                with patch.object(Model, "save", delayed_save):
                    stale.save()
                errors.append(None)
            except Exception as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)
            finally:
                close_old_connections()

        thread = Thread(target=run_stale_save)
        thread.start()
        self.assertTrue(reached_write.wait(10))

        correct_client_profile_document(
            actor,
            profile,
            person_type="PF",
            document="111.444.777-35",
            reason_code="document_typo",
        )

        release_write.set()
        thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertIsNotNone(errors[0])

        profile.refresh_from_db()
        self.assertEqual(profile.document, "11144477735")
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)


class AuditInsertGuardTests(TestCase):
    def setUp(self):
        self.actor = make_admin()
        self.profile = confirm_client_profile(
            make_user("audit-guard@example.com"), **PF
        )

    def test_direct_legacy_audit_insert_is_rejected(self):
        with self.assertRaises(IntegrityError) as caught:
            with transaction.atomic():
                ClientDocumentAudit.objects.create(
                    **audit_values(
                        self.profile,
                        self.actor,
                        reason_code="",
                        reason="CPF antigo 529:982:247:25",
                    )
                )

        self.assertNotIn("529", str(caught.exception))
        self.assertNotIn("982", str(caught.exception))
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_direct_audit_insert_without_a_reason_code_is_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ClientDocumentAudit.objects.create(
                    **audit_values(
                        self.profile,
                        self.actor,
                        reason_code="",
                        reason="",
                    )
                )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_direct_audit_insert_with_an_invalid_code_is_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ClientDocumentAudit.objects.create(
                    **audit_values(
                        self.profile,
                        self.actor,
                        reason_code="cpf-52998224725",
                    )
                )

        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_direct_audit_insert_with_a_valid_code_is_allowed(self):
        audit = ClientDocumentAudit.objects.create(
            **audit_values(self.profile, self.actor)
        )

        self.assertEqual(audit.reason_code, "document_typo")
        self.assertEqual(audit.reason, "")

    def test_audit_rows_cannot_be_updated_or_deleted(self):
        audit = ClientDocumentAudit.objects.create(
            **audit_values(self.profile, self.actor)
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ClientDocumentAudit.objects.filter(pk=audit.pk).update(
                    reason_code="other"
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                audit.delete()

        audit.refresh_from_db()
        self.assertEqual(audit.reason_code, "document_typo")
        self.assertEqual(audit.reason, "")


class DeactivationWriteRaceTests(TransactionTestCase):
    def test_address_create_holds_the_user_lock_until_commit(self):
        user = make_user("deactivation-write-race@example.com")
        profile = confirm_client_profile(user, **PF)
        reached_save = Event()
        release_save = Event()
        deactivation_done = Event()
        original_address_save = Address.save
        errors = []

        def delayed_address_save(instance, *args, **kwargs):
            reached_save.set()
            if not release_save.wait(10):
                raise RuntimeError("address save timed out")
            return original_address_save(instance, *args, **kwargs)

        def create():
            close_old_connections()
            try:
                with patch.object(Address, "save", delayed_address_save):
                    create_address(user, **address_payload())
            except Exception as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)
            finally:
                close_old_connections()

        def deactivate():
            close_old_connections()
            try:
                User.objects.filter(pk=user.pk).update(is_active=False)
            finally:
                deactivation_done.set()
                close_old_connections()

        create_thread = Thread(target=create)
        create_thread.start()
        self.assertTrue(reached_save.wait(10))

        deactivate_thread = Thread(target=deactivate)
        deactivate_thread.start()
        try:
            self.assertFalse(deactivation_done.wait(0.5))
        finally:
            release_save.set()

        create_thread.join(20)
        deactivate_thread.join(20)
        self.assertFalse(create_thread.is_alive())
        self.assertFalse(deactivate_thread.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(Address.objects.filter(profile=profile).exists())
        user.refresh_from_db()
        self.assertFalse(user.is_active)


class PersistedInactiveAccountTests(TestCase):
    def setUp(self):
        self.user = make_user("persisted-inactive@example.com")
        self.profile = confirm_client_profile(self.user, **PF)
        self.address = create_address(self.user, **address_payload())

    def test_stale_active_instance_cannot_operate_after_persisted_deactivation(self):
        stale_user = User.objects.get(pk=self.user.pk)
        User.objects.filter(pk=self.user.pk).update(is_active=False)

        operations = (
            lambda: list_addresses(stale_user),
            lambda: get_owned_address(stale_user, self.address.pk),
            lambda: create_address(stale_user, **address_payload(city="Campinas")),
            lambda: update_address(stale_user, self.address.pk, city="Rio"),
        )
        for operation in operations:
            with self.subTest(operation=operation):
                with self.assertRaises(InactiveAccount):
                    operation()

        self.address.refresh_from_db()
        self.assertEqual(self.address.city, "São Paulo")
        self.assertEqual(Address.objects.filter(profile=self.profile).count(), 1)
