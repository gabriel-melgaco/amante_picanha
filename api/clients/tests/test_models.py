from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from clients.models import Address, ClientProfile

User = get_user_model()

PF_DATA = {
    "person_type": "PF",
    "document": "52998224725",
    "full_name": "Ana Silva",
    "phone": "11912345678",
}
PJ_DATA = {
    "person_type": "PJ",
    "document": "12ABC34501DE35",
    "legal_name": "Picanha Alfa Ltda",
    "responsible_name": "Bruno Souza",
    "phone": "1132345678",
}


def make_user(email):
    return User.objects.create_user(email, "password-123")


def make_profile(user, data=None, **overrides):
    values = dict(data or PF_DATA)
    values.update(overrides)
    return ClientProfile.objects.create(user=user, **values)


class ClientProfileModelTests(TestCase):
    def test_user_has_at_most_one_profile(self):
        user = make_user("one@example.com")
        profile = make_profile(user)

        self.assertEqual(user.client_profile, profile)
        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_second_profile_for_the_same_user_is_blocked_by_the_database(self):
        user = make_user("duplicate-user@example.com")
        make_profile(user)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_profile(user)

        self.assertEqual(ClientProfile.objects.filter(user=user).count(), 1)

    def test_document_is_unique_across_accounts(self):
        first = make_profile(make_user("first@example.com"))

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_profile(
                    make_user("second@example.com"),
                    document=first.document,
                )

        self.assertEqual(ClientProfile.objects.count(), 1)

    def test_masks_and_case_cannot_create_a_duplicate_document(self):
        make_profile(make_user("masked-first@example.com"))

        cases = (
            ("529.982.247-25", make_user("masked-second@example.com")),
            (" 52998224725 ", make_user("spaced-second@example.com")),
        )
        for document, user in cases:
            with self.subTest(document=document):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        make_profile(user, document=document)

        self.assertEqual(ClientProfile.objects.count(), 1)

    def test_cnpj_case_cannot_create_a_duplicate_document(self):
        make_profile(make_user("cnpj-first@example.com"), PJ_DATA)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_profile(
                    make_user("cnpj-second@example.com"),
                    PJ_DATA,
                    document="12.abc.345/01de-35",
                )

        self.assertEqual(ClientProfile.objects.count(), 1)

    def test_pf_profile_stores_canonical_values(self):
        user = make_user("canonical-pf@example.com")
        profile = make_profile(
            user,
            document=" 529.982.247-25 ",
            full_name="  Ana Silva  ",
            phone="(11) 91234-5678",
        )

        profile.refresh_from_db()
        self.assertEqual(profile.document, "52998224725")
        self.assertEqual(profile.full_name, "Ana Silva")
        self.assertEqual(profile.phone, "11912345678")

    def test_pj_profile_stores_canonical_values_and_optional_trade_name(self):
        profile = make_profile(
            make_user("canonical-pj@example.com"),
            PJ_DATA,
            legal_name="  Picanha Alfa Ltda  ",
            trade_name="",
        )
        profile.refresh_from_db()

        self.assertEqual(profile.document, "12ABC34501DE35")
        self.assertEqual(profile.legal_name, "Picanha Alfa Ltda")
        self.assertEqual(profile.trade_name, "")
        self.assertTrue(profile.legal_name)
        self.assertTrue(profile.responsible_name)

    def test_pf_rejects_pj_fields(self):
        user = make_user("pf-mixed@example.com")
        for field, value in (
            ("legal_name", "Picanha Ltda"),
            ("trade_name", "Picanha"),
            ("responsible_name", "Bruno"),
        ):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    make_profile(user, **{field: value})
                self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_pf_requires_full_name(self):
        with self.assertRaises(ValidationError):
            make_profile(make_user("pf-no-name@example.com"), full_name="   ")

    def test_pj_requires_legal_and_responsible_names_and_rejects_full_name(self):
        user = make_user("pj-invalid@example.com")
        values = dict(PJ_DATA)
        for field in ("legal_name", "responsible_name"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    make_profile(user, values, **{field: "  "})
                self.assertFalse(ClientProfile.objects.filter(user=user).exists())

        with self.assertRaises(ValidationError):
            make_profile(user, values, full_name="Ana Silva")

    def test_unknown_person_type_is_rejected(self):
        user = make_user("unknown-type@example.com")
        with self.assertRaises(ValidationError):
            make_profile(user, person_type="XX")

    def test_invalid_document_or_integer_document_is_rejected(self):
        user = make_user("bad-doc@example.com")
        for document in ("111.111.111-11", "529.982.247-24", 52998224725):
            with self.subTest(document=document):
                with self.assertRaises(ValidationError):
                    make_profile(user, document=document)
                self.assertFalse(ClientProfile.objects.filter(user=user).exists())

    def test_invalid_phone_is_rejected_but_blank_phone_is_a_defensive_state(self):
        user = make_user("bad-phone@example.com")
        with self.assertRaises(ValidationError):
            make_profile(user, phone="11 1234-5678")

        profile = make_profile(user, phone="")
        self.assertEqual(profile.phone, "")

    def test_string_representation_does_not_expose_pii(self):
        profile = make_profile(make_user("private@example.com"))

        text = str(profile)

        self.assertNotIn(profile.document, text)
        self.assertNotIn(profile.phone, text)
        self.assertNotIn(profile.full_name, text)

    def test_database_check_constraints_reject_invalid_profiles(self):
        user = make_user("db-check@example.com")
        cases = (
            ("pf missing full name", PF_DATA, {"full_name": ""}),
            ("pf with legal name", PF_DATA, {"legal_name": "Picanha"}),
            ("pj missing legal name", PJ_DATA, {"legal_name": ""}),
            ("pj missing responsible", PJ_DATA, {"responsible_name": ""}),
            ("pj with full name", PJ_DATA, {"full_name": "Ana"}),
            ("unknown type", PF_DATA, {"person_type": "XX"}),
            ("lowercase cnpj", PJ_DATA, {"document": "12abc34501de35"}),
            ("bad phone", PF_DATA, {"phone": "abc"}),
            ("10-digit mobile prefix", PF_DATA, {"phone": "1191234567"}),
            ("11-digit landline prefix", PF_DATA, {"phone": "11323456789"}),
        )

        for label, data, overrides in cases:
            with self.subTest(label=label):
                values = dict(data)
                values.update(overrides)
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        ClientProfile.objects.bulk_create(
                            [ClientProfile(user=user, **values)]
                        )

        self.assertEqual(ClientProfile.objects.count(), 0)

    def test_unique_document_constraint_exists_in_postgresql(self):
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, ClientProfile._meta.db_table
            )

        unique = [
            details
            for details in constraints.values()
            if details.get("unique") and details.get("columns") == ["document"]
        ]
        self.assertEqual(len(unique), 1)

    def test_user_model_still_has_no_commercial_columns(self):
        field_names = {field.name for field in User._meta.fields}

        self.assertNotIn("document", field_names)
        self.assertNotIn("phone", field_names)
        self.assertNotIn("person_type", field_names)

    def test_user_without_profile_keeps_normal_account_access(self):
        user = make_user("legacy@example.com")

        self.assertFalse(ClientProfile.objects.filter(user=user).exists())
        self.assertTrue(user.is_active)
        self.assertTrue(self.client.login(email=user.email, password="password-123"))


class AddressModelTests(TestCase):
    def setUp(self):
        self.profile = make_profile(make_user("address-owner@example.com"))

    def address_values(self, **overrides):
        values = {
            "profile": self.profile,
            "postal_code": "01310100",
            "street": "Avenida Paulista",
            "number": "1000",
            "complement": "10o andar",
            "district": "Bela Vista",
            "city": "São Paulo",
            "state": "SP",
            "label": "Casa",
        }
        values.update(overrides)
        return values

    def test_profile_can_have_several_addresses(self):
        first = Address.objects.create(**self.address_values())
        second = Address.objects.create(
            **self.address_values(label="Trabalho", number="2000")
        )

        self.assertEqual(self.profile.addresses.count(), 2)
        self.assertEqual(first.postal_code, "01310100")
        self.assertEqual(second.postal_code, "01310100")

    def test_leading_zero_cep_is_preserved(self):
        address = Address.objects.create(**self.address_values(postal_code="01310-100"))

        address.refresh_from_db()
        self.assertEqual(address.postal_code, "01310100")
        self.assertEqual(len(address.postal_code), 8)

    def test_number_and_no_number_are_mutually_exclusive(self):
        for values in (
            {"number": "1000", "no_number": True},
            {"number": "", "no_number": False},
            {"number": "   ", "no_number": False},
        ):
            with self.subTest(values=values):
                with self.assertRaises(ValidationError):
                    Address.objects.create(**self.address_values(**values))
                self.assertEqual(Address.objects.count(), 0)

    def test_no_number_address_is_valid(self):
        address = Address.objects.create(
            **self.address_values(number="", no_number=True)
        )

        self.assertTrue(address.no_number)
        self.assertEqual(address.number, "")

    def test_required_text_fields_and_valid_state_are_enforced(self):
        for field in ("street", "district", "city"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    Address.objects.create(**self.address_values(**{field: "  "}))
        with self.assertRaises(ValidationError):
            Address.objects.create(**self.address_values(state="XX"))
        with self.assertRaises(ValidationError):
            Address.objects.create(**self.address_values(postal_code="0131010"))

    def test_database_check_constraints_reject_partial_addresses(self):
        cases = (
            ("missing street", {"street": ""}),
            ("missing district", {"district": ""}),
            ("missing city", {"city": ""}),
            ("bad cep", {"postal_code": "0131010"}),
            ("bad uf", {"state": "XX"}),
            ("number and no number", {"number": "1000", "no_number": True}),
            ("no number flag without number", {"number": "", "no_number": False}),
        )

        for label, overrides in cases:
            with self.subTest(label=label):
                values = self.address_values(**overrides)
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        Address.objects.bulk_create([Address(**values)])

        self.assertEqual(Address.objects.count(), 0)
