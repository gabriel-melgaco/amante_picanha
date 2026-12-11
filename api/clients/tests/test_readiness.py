from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from clients.models import Address, ClientDocumentAudit, ClientProfile
from clients.services import (
    CheckoutReadiness,
    checkout_readiness,
    confirm_client_profile,
    create_address,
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


def make_address(profile):
    return create_address(
        profile,
        postal_code="01310-100",
        street="Avenida Paulista",
        number="1000",
        complement="",
        district="Bela Vista",
        city="São Paulo",
        state="SP",
        label="Casa",
    )


class CheckoutReadinessTests(TestCase):
    def test_anonymous_account_is_not_ready(self):
        result = checkout_readiness(AnonymousUser())

        self.assertFalse(result.ready)
        self.assertEqual(result.missing, ("account",))

    def test_inactive_account_is_not_ready(self):
        user = make_user("inactive-readiness@example.com", is_active=False)

        result = checkout_readiness(user)

        self.assertFalse(result.ready)
        self.assertEqual(result.missing, ("account",))

    def test_account_without_profile_is_not_ready(self):
        user = make_user("no-profile@example.com")

        result = checkout_readiness(user)

        self.assertFalse(result.ready)
        self.assertEqual(result.missing, ("profile",))

    def test_profile_without_phone_is_not_ready(self):
        user = make_user("no-phone@example.com")
        profile = ClientProfile.objects.create(
            user=user,
            person_type="PF",
            document="52998224725",
            full_name="Ana Silva",
            phone="",
        )
        make_address(profile)

        result = checkout_readiness(user)

        self.assertFalse(result.ready)
        self.assertEqual(result.missing, ("phone",))

    def test_profile_without_address_is_not_ready(self):
        user = make_user("no-address@example.com")
        confirm_client_profile(user, **PF)

        result = checkout_readiness(user)

        self.assertFalse(result.ready)
        self.assertEqual(result.missing, ("address",))

    def test_complete_pf_profile_is_ready(self):
        user = make_user("ready-pf@example.com")
        profile = confirm_client_profile(user, **PF)
        make_address(profile)

        result = checkout_readiness(user)

        self.assertTrue(result.ready)
        self.assertEqual(result.missing, ())
        self.assertIsInstance(result, CheckoutReadiness)

    def test_complete_pj_profile_is_ready(self):
        user = make_user("ready-pj@example.com")
        profile = confirm_client_profile(user, **PJ)
        make_address(profile)

        result = checkout_readiness(user)

        self.assertTrue(result.ready)
        self.assertEqual(result.missing, ())

    def test_defensively_invalid_document_is_detected(self):
        user = make_user("invalid-readiness@example.com")
        profile = ClientProfile.objects.bulk_create(
            [
                ClientProfile(
                    user=user,
                    person_type="PF",
                    document="12345678900",
                    full_name="Ana Silva",
                    phone="11912345678",
                )
            ]
        )[0]
        Address.objects.create(
            profile=profile,
            postal_code="01310100",
            street="Avenida Paulista",
            number="1000",
            district="Bela Vista",
            city="São Paulo",
            state="SP",
        )

        result = checkout_readiness(user)

        self.assertFalse(result.ready)
        self.assertIn("profile", result.missing)

    def test_readiness_does_not_write(self):
        user = make_user("readiness-readonly@example.com")
        profile = confirm_client_profile(user, **PF)
        make_address(profile)
        before = (
            ClientProfile.objects.count(),
            Address.objects.count(),
            ClientDocumentAudit.objects.count(),
        )

        result = checkout_readiness(user)

        self.assertTrue(result.ready)
        self.assertEqual(
            (
                ClientProfile.objects.count(),
                Address.objects.count(),
                ClientDocumentAudit.objects.count(),
            ),
            before,
        )

    def test_readiness_has_no_pii_in_its_representation(self):
        user = make_user("readiness-private@example.com")
        profile = confirm_client_profile(user, **PF)
        make_address(profile)

        result = checkout_readiness(user)
        text = repr(result)

        self.assertNotIn(profile.document, text)
        self.assertNotIn(profile.phone, text)
        self.assertNotIn(profile.full_name, text)
