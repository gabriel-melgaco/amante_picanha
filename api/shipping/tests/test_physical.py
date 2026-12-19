from decimal import Decimal

from django.test import SimpleTestCase

from shipping.physical import (
    PhysicalProfileValidation,
    normalize_physical_profile,
)


def payload(**overrides):
    values = {
        "shipping_weight_kg": "1.250",
        "shipping_length_cm": "32.50",
        "shipping_width_cm": "12.40",
        "shipping_height_cm": "5.30",
    }
    values.update(overrides)
    return values


class NormalizePhysicalProfileTests(SimpleTestCase):
    def test_accepts_complete_canonical_decimal_strings(self):
        result = normalize_physical_profile(payload(), partial=False)

        self.assertEqual(result.weight_kg, Decimal("1.250"))
        self.assertEqual(result.length_cm, Decimal("32.50"))
        self.assertEqual(result.width_cm, Decimal("12.40"))
        self.assertEqual(result.height_cm, Decimal("5.30"))

    def test_accepts_partial_profile_and_nulls(self):
        result = normalize_physical_profile(
            {
                "shipping_weight_kg": "0.750",
                "shipping_length_cm": "20.00",
            },
            partial=True,
        )
        self.assertEqual(result.weight_kg, Decimal("0.750"))
        self.assertEqual(result.length_cm, Decimal("20.00"))
        self.assertIsNone(result.width_cm)
        self.assertIsNone(result.height_cm)

        cleared = normalize_physical_profile(
            {
                "shipping_weight_kg": None,
                "shipping_length_cm": "20.00",
            },
            partial=True,
        )
        self.assertIsNone(cleared.weight_kg)
        self.assertEqual(cleared.length_cm, Decimal("20.00"))

    def test_rejects_missing_fields_in_complete_profile(self):
        data = payload()
        del data["shipping_height_cm"]
        with self.assertRaises(PhysicalProfileValidation) as caught:
            normalize_physical_profile(data, partial=False)
        self.assertIn("shipping_height_cm", caught.exception.fields)

    def test_rejects_comma_float_boolean_and_negative_values(self):
        invalid_values = [
            "1,250",
            "1.2",
            1.25,
            True,
            False,
            -1,
            "-1.000",
            "0",
            "0.000",
        ]
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(PhysicalProfileValidation):
                    normalize_physical_profile(
                        {"shipping_weight_kg": value},
                        partial=True,
                    )

    def test_rejects_negative_and_zero_values_for_dimensions(self):
        for value in ("-1.00", "0.00", "0"):
            with self.subTest(value=value):
                with self.assertRaises(PhysicalProfileValidation):
                    normalize_physical_profile(
                        {"shipping_length_cm": value},
                        partial=True,
                    )

    def test_rejects_excess_decimal_places_and_overflow(self):
        with self.assertRaises(PhysicalProfileValidation):
            normalize_physical_profile(
                {"shipping_weight_kg": "1.2345"},
                partial=True,
            )
        with self.assertRaises(PhysicalProfileValidation):
            normalize_physical_profile(
                {"shipping_length_cm": "10.123"},
                partial=True,
            )
        with self.assertRaises(PhysicalProfileValidation):
            normalize_physical_profile(
                {"shipping_weight_kg": "100000.000"},
                partial=True,
            )
        with self.assertRaises(PhysicalProfileValidation):
            normalize_physical_profile(
                {"shipping_length_cm": "1000000.00"},
                partial=True,
            )

    def test_rejects_unknown_fields_and_non_object_payload(self):
        with self.assertRaises(PhysicalProfileValidation):
            normalize_physical_profile({"unknown": "1.000"}, partial=True)
        with self.assertRaises(PhysicalProfileValidation):
            normalize_physical_profile(["shipping_weight_kg"], partial=True)
