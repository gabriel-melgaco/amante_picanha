from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase

from allauth.account.models import EmailAddress

from accounts.constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME
from clients.models import (
    ClientDocumentAudit,
    ClientProfile,
    IdentityChangeNotAllowed,
)
from clients.services import (
    InactiveAccount,
    ProfileNotFound,
    confirm_client_profile,
    correct_client_profile_document,
    update_client_profile,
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
    actor = make_user("profile-update-admin@example.com")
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


class ProfileUpdateServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("profile-update@example.com")
        self.profile = confirm_client_profile(self.user, **PF)

    def test_updates_phone_and_pf_name_with_canonical_values(self):
        updated = update_client_profile(
            self.user,
            phone="(11) 3234-5678",
            full_name="  Ana Souza  ",
        )

        self.assertEqual(updated.phone, "1132345678")
        self.assertEqual(updated.full_name, "Ana Souza")
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.phone, "1132345678")
        self.assertEqual(self.profile.full_name, "Ana Souza")
        self.assertEqual(self.profile.document, "52998224725")
        self.assertEqual(self.profile.person_type, "PF")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_updates_pj_names_and_keeps_optional_trade_name_empty(self):
        user = make_user("profile-update-pj@example.com")
        confirm_client_profile(user, **PJ)

        updated = update_client_profile(
            user,
            legal_name="  Picanha Beta Ltda ",
            trade_name="",
            responsible_name="Carla Lima",
            phone="(11) 91234-5678",
        )

        self.assertEqual(updated.legal_name, "Picanha Beta Ltda")
        self.assertEqual(updated.trade_name, "")
        self.assertEqual(updated.responsible_name, "Carla Lima")
        self.assertEqual(updated.phone, "11912345678")
        self.assertEqual(updated.document, "12ABC34501DE35")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_identity_and_owner_fields_are_refused_even_with_equal_values(self):
        forbidden = {
            "person_type": self.profile.person_type,
            "document": self.profile.document,
            "user": self.user,
            "user_id": self.user.pk,
            "profile": self.profile,
            "profile_id": self.profile.pk,
            "client_profile": self.profile,
            "client_profile_id": self.profile.pk,
        }

        for field, value in forbidden.items():
            with self.subTest(field=field):
                with self.assertRaises(IdentityChangeNotAllowed):
                    update_client_profile(self.user, **{field: value})

                self.profile.refresh_from_db()
                self.assertEqual(self.profile.document, "52998224725")
                self.assertEqual(self.profile.person_type, "PF")
                self.assertEqual(self.profile.phone, "11912345678")

    def test_unknown_field_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            update_client_profile(self.user, confirmed=True)

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "52998224725")

    def test_name_not_allowed_for_the_profile_type_is_refused(self):
        cases = (
            (self.user, {"legal_name": "Picanha Ltda"}),
            (self.user, {"trade_name": "Picanha"}),
            (self.user, {"responsible_name": "Bruno"}),
        )
        for user, changes in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(ValidationError):
                    update_client_profile(user, **changes)
                self.assertFalse(
                    ClientProfile.objects.filter(
                        pk=self.profile.pk, **{key: value for key, value in changes.items()}
                    ).exists()
                )

        pj_user = make_user("profile-update-pj-mixed@example.com")
        pj_profile = confirm_client_profile(pj_user, **PJ)
        with self.assertRaises(ValidationError):
            update_client_profile(pj_user, full_name="Ana Silva")
        pj_profile.refresh_from_db()
        self.assertEqual(pj_profile.full_name, "")

    def test_non_string_values_are_refused_without_partial_state(self):
        for field, value in (
            ("phone", 11912345678),
            ("full_name", None),
            ("full_name", ["Ana"]),
        ):
            with self.subTest(field=field, value=value):
                changes = {"phone": "(11) 3234-5678"}
                changes[field] = value
                with self.assertRaises(ValidationError):
                    update_client_profile(self.user, **changes)
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.phone, "11912345678")
                self.assertEqual(self.profile.full_name, "Ana Silva")

    def test_required_phone_and_names_cannot_be_cleared(self):
        cases = (
            {"phone": ""},
            {"phone": "   "},
            {"full_name": ""},
            {"full_name": "   "},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(ValidationError):
                    update_client_profile(self.user, **changes)
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.phone, "11912345678")
                self.assertEqual(self.profile.full_name, "Ana Silva")

    def test_invalid_update_leaves_the_stored_row_untouched(self):
        with self.assertRaises(ValidationError):
            update_client_profile(
                self.user,
                phone="(11) 3234-5678",
                full_name="",
            )

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.phone, "11912345678")
        self.assertEqual(self.profile.full_name, "Ana Silva")

    def test_profile_is_required(self):
        user = make_user("profile-update-missing@example.com")

        with self.assertRaises(ProfileNotFound):
            update_client_profile(user, phone="(11) 3234-5678")

        self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_inactive_account_cannot_update(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        with self.assertRaises(InactiveAccount):
            update_client_profile(self.user, phone="(11) 3234-5678")

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.phone, "11912345678")


class ProfileUpdateConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.actor = make_admin()
        self.user = make_user("profile-update-race@example.com")
        self.profile = confirm_client_profile(self.user, **PF)

    def test_admin_identity_correction_and_client_phone_update_both_survive(self):
        barrier = Barrier(2)

        def run_admin():
            close_old_connections()
            try:
                actor = User.objects.get(pk=self.actor.pk)
                profile = ClientProfile.objects.get(pk=self.profile.pk)
                barrier.wait(timeout=10)
                corrected = correct_client_profile_document(
                    actor,
                    profile,
                    person_type="PF",
                    document="111.444.777-35",
                    reason_code="document_typo",
                )
                return "admin", corrected.document
            finally:
                close_old_connections()

        def run_client():
            close_old_connections()
            try:
                user = User.objects.get(pk=self.user.pk)
                barrier.wait(timeout=10)
                updated = update_client_profile(
                    user, phone="(11) 3234-5678"
                )
                return "client", updated.phone
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(run_admin), executor.submit(run_client)]
            results = [future.result(timeout=20) for future in futures]

        self.assertEqual(
            sorted(result[0] for result in results), ["admin", "client"]
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.document, "11144477735")
        self.assertEqual(self.profile.person_type, "PF")
        self.assertEqual(self.profile.full_name, "Ana Silva")
        self.assertEqual(self.profile.phone, "1132345678")
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)
