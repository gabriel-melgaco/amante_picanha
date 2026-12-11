import re

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from clients.validators import (
    UF_CHOICES,
    normalize_cnpj,
    normalize_phone,
    normalize_postal_code,
    validate_cnpj,
    validate_cpf,
    validate_document,
    validate_phone,
)


class CpfTests(SimpleTestCase):
    def test_accepts_valid_cpfs_and_returns_canonical_digits(self):
        cases = {
            "529.982.247-25": "52998224725",
            "111.444.777-35": "11144477735",
            "012.345.678-90": "01234567890",
            "12345678909": "12345678909",
            "  529.982.247-25  ": "52998224725",
        }

        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(validate_cpf(value), expected)

    def test_rejects_invalid_cpfs_without_leaking_the_value(self):
        invalid = (
            "529.982.247-24",
            "111.111.111-11",
            "00000000000",
            "123.456.789-0",
            "123456789090",
            "123.456.789-0a",
            "529 982 247 25",
            "529/982/247-25",
            "",
            None,
            52998224725,
        )

        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError) as caught:
                    validate_cpf(value)
                token = re.sub(r"[^0-9A-Za-z]", "", str(value))
                if len(token) >= 6:
                    self.assertNotIn(token, str(caught.exception))


class CnpjTests(SimpleTestCase):
    def test_accepts_numeric_legacy_cnpjs(self):
        cases = {
            "11.222.333/0001-81": "11222333000181",
            "04.252.011/0001-10": "04252011000110",
        }

        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(validate_cnpj(value), expected)

    def test_accepts_official_alphanumeric_vectors(self):
        # Receita Federal: Manual do DV do CNPJ alfanumérico (12.ABC.345/01DE-35)
        # and the official Q&A examples with alphanumeric order/root.
        cases = {
            "12.ABC.345/01DE-35": "12ABC34501DE35",
            "AA345678/000A-29": "AA345678000A29",
            "12.345.678/000A-08": "12345678000A08",
            "12.abc.345/01de-35": "12ABC34501DE35",
        }

        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(validate_cnpj(value), expected)

    def test_rejects_invalid_cnpjs_without_leaking_the_value(self):
        invalid = (
            "11.222.333/0001-80",
            "00000000000000",
            "11111111111111",
            "AAAAAAAAAAAA00",
            "11.222.333/0001-8",
            "11.222.333/0001-8A",
            "12.ABC.345/01DE-34",
            "12.ABC.345/01DE-36",
            "AA345678/000A-28",
            "12.345.678/000A-09",
            "12.ABC.345/01DE-3A",
            "12.ABC.345/01D!-35",
            "12ABC34501DE35X",
            "12ABC34501DE",
            "",
            None,
            11222333000181,
        )

        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError) as caught:
                    validate_cnpj(value)
                token = re.sub(r"[^0-9A-Za-z]", "", str(value))
                if len(token) >= 6:
                    self.assertNotIn(token, str(caught.exception))

    def test_normalization_does_not_drop_letters_or_leading_zeros(self):
        self.assertEqual(normalize_cnpj(" 12.ABC.345/01DE-35 "), "12ABC34501DE35")
        self.assertEqual(normalize_cnpj("04.252.011/0001-10"), "04252011000110")


class DocumentDispatchTests(SimpleTestCase):
    def test_uses_the_person_type_to_pick_the_algorithm(self):
        self.assertEqual(
            validate_document("529.982.247-25", "PF"), "52998224725"
        )
        self.assertEqual(
            validate_document("12.ABC.345/01DE-35", "PJ"), "12ABC34501DE35"
        )

    def test_rejects_unknown_person_type(self):
        with self.assertRaises(ValidationError):
            validate_document("52998224725", "XX")

    def test_cpf_and_cnpj_are_not_interchangeable(self):
        with self.assertRaises(ValidationError):
            validate_document("52998224725", "PJ")
        with self.assertRaises(ValidationError):
            validate_document("11222333000181", "PF")


class PhoneTests(SimpleTestCase):
    def test_accepts_brazilian_phone_with_ddd_in_canonical_digits(self):
        cases = {
            "(11) 91234-5678": "11912345678",
            "11 91234-5678": "11912345678",
            "1132345678": "1132345678",
            "(21) 3234-5678": "2132345678",
            " 11.91234.5678 ": "11912345678",
        }

        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(validate_phone(value), expected)

    def test_rejects_invalid_phone_shapes(self):
        invalid = (
            "",
            None,
            11912345678,
            "1032345678",
            "10912345678",
            "1191234567",
            "119123456789",
            "1165554444",
            "115555444",
            "1191234567a",
            "+5511912345678",
        )

        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    validate_phone(value)

    def test_rejects_non_ascii_digits_with_a_validation_error(self):
        for value in (
            "119١٢٣٤٥٦٧٨",
            "²²912345678",
            "１１９１２３４５６７８",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    validate_phone(value)

    def test_normalize_phone_is_the_same_canonical_form(self):
        self.assertEqual(normalize_phone("(11) 91234-5678"), "11912345678")


class PostalCodeTests(SimpleTestCase):
    def test_accepts_eight_digits_and_preserves_leading_zeros(self):
        self.assertEqual(normalize_postal_code("01310-100"), "01310100")
        self.assertEqual(normalize_postal_code(" 01310100 "), "01310100")
        self.assertEqual(normalize_postal_code("99999-999"), "99999999")

    def test_rejects_invalid_cep(self):
        for value in ("0131010", "013101000", "01310-10A", "01310.100", "", None, 1310100):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    normalize_postal_code(value)


class StateTests(SimpleTestCase):
    def test_uf_choices_cover_the_27_federative_units(self):
        values = [value for value, _label in UF_CHOICES]

        self.assertEqual(len(values), 27)
        self.assertEqual(len(set(values)), 27)
        self.assertIn("SP", values)
        self.assertIn("DF", values)
        self.assertIn("AC", values)
