from decimal import Decimal

from django.test import TestCase

from shipping.services import (
    ShippingConflict,
    ShippingNotFound,
    ShippingValidationError,
    create_dispatch_box,
    get_shipping_origin,
    get_shipping_settings,
    list_dispatch_boxes,
    save_shipping_origin,
    update_dispatch_box,
    update_shipping_settings,
)


def origin_payload(**overrides):
    values = {
        "sender_name": "Amante da Picanha",
        "postal_code": "01310-100",
        "street": "Avenida Paulista",
        "number": "1000",
        "complement": "Loja 1",
        "district": "Bela Vista",
        "city": "São Paulo",
        "state": "sp",
        "phone": "(11) 99999-9999",
        "email": "expedicao@example.com",
    }
    values.update(overrides)
    return values


def box_payload(**overrides):
    values = {
        "name": "Caixa pequena",
        "inner_length_cm": "30.00",
        "inner_width_cm": "20.00",
        "inner_height_cm": "10.00",
        "tare_weight_kg": "0.200",
        "max_gross_weight_kg": "5.000",
        "sort_order": 1,
    }
    values.update(overrides)
    return values


class ShippingSettingsServiceTests(TestCase):
    def test_get_defaults_update_and_version_conflict(self):
        settings = get_shipping_settings()
        self.assertEqual(settings.reservation_minutes, 30)
        self.assertEqual(settings.quote_ttl_minutes, 15)
        self.assertEqual(settings.packing_algorithm_version, "v1")
        self.assertEqual(settings.version, 0)

        updated = update_shipping_settings(
            {
                "reservation_minutes": 45,
                "quote_ttl_minutes": 20,
                "packing_algorithm_version": "v1",
            },
            expected_version=0,
        )
        self.assertEqual(updated.reservation_minutes, 45)
        self.assertEqual(updated.quote_ttl_minutes, 20)
        self.assertEqual(updated.version, 1)

        with self.assertRaises(ShippingConflict) as caught:
            update_shipping_settings(
                {"reservation_minutes": 60},
                expected_version=0,
            )
        self.assertEqual(caught.exception.code, "shipping_version_conflict")

        for changes in (
            {"reservation_minutes": 0},
            {"reservation_minutes": True},
            {"reservation_minutes": "30"},
            {"quote_ttl_minutes": -1},
            {"packing_algorithm_version": ""},
            {"unknown": 1},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ShippingValidationError):
                    update_shipping_settings(changes, expected_version=1)

    def test_update_rejects_invalid_expected_version(self):
        get_shipping_settings()
        for value in (None, "0", True, -1):
            with self.subTest(value=value):
                with self.assertRaises(ShippingValidationError):
                    update_shipping_settings(
                        {"reservation_minutes": 40},
                        expected_version=value,
                    )


class ShippingOriginServiceTests(TestCase):
    def test_origin_absent_create_update_and_conflict(self):
        self.assertIsNone(get_shipping_origin())
        origin = save_shipping_origin(origin_payload(), expected_version=0)
        self.assertEqual(origin.postal_code, "01310100")
        self.assertEqual(origin.state, "SP")
        self.assertEqual(origin.version, 0)
        self.assertEqual(get_shipping_origin().pk, origin.pk)

        updated = save_shipping_origin(
            origin_payload(city="Campinas", state="sp"),
            expected_version=0,
        )
        self.assertEqual(updated.city, "Campinas")
        self.assertEqual(updated.version, 1)

        with self.assertRaises(ShippingConflict) as caught:
            save_shipping_origin(
                origin_payload(city="Santos"),
                expected_version=0,
            )
        self.assertEqual(caught.exception.code, "shipping_version_conflict")

    def test_origin_validates_required_fields_and_formats(self):
        for changes, field in (
            ({"sender_name": " "}, "sender_name"),
            ({"postal_code": "123"}, "postal_code"),
            ({"state": "São"}, "state"),
            ({"email": "invalido"}, "email"),
            ({"phone": ""}, "phone"),
            ({"unknown": "x"}, "non_field_errors"),
        ):
            with self.subTest(field=field, changes=changes):
                with self.assertRaises(ShippingValidationError) as caught:
                    save_shipping_origin(
                        origin_payload(**changes),
                        expected_version=0,
                    )
                self.assertIn(field, caught.exception.fields)

    def test_origin_document_fields_validate_and_persist(self):
        origin = save_shipping_origin(
            origin_payload(
                document="52998224725",
                state_register="ISENTO",
                economic_activity_code="4687701",
            ),
            expected_version=0,
        )
        self.assertEqual(origin.document, "52998224725")
        self.assertEqual(origin.state_register, "ISENTO")
        self.assertEqual(origin.economic_activity_code, "4687701")
        self.assertEqual(origin.version, 0)

        updated = save_shipping_origin(
            origin_payload(
                document="12345678901234",
                state_register="123456789-0",
                economic_activity_code="4687701",
            ),
            expected_version=0,
        )
        self.assertEqual(updated.document, "12345678901234")
        self.assertEqual(updated.state_register, "123456789-0")
        self.assertEqual(updated.economic_activity_code, "4687701")
        self.assertEqual(updated.version, 1)

        for changes, field in (
            ({"document": "123"}, "document"),
            ({"document": "5299822472a"}, "document"),
            ({"state_register": "ISEN TO"}, "state_register"),
            ({"economic_activity_code": "46877a1"}, "economic_activity_code"),
        ):
            with self.subTest(field=field, changes=changes):
                with self.assertRaises(ShippingValidationError) as caught:
                    save_shipping_origin(
                        origin_payload(**changes),
                        expected_version=1,
                    )
                self.assertIn(field, caught.exception.fields)

        cleared = save_shipping_origin(
            origin_payload(
                document="",
                state_register="",
                economic_activity_code="",
            ),
            expected_version=1,
        )
        self.assertEqual(cleared.document, "")
        self.assertEqual(cleared.state_register, "")
        self.assertEqual(cleared.economic_activity_code, "")
        self.assertEqual(cleared.version, 2)
        stored = get_shipping_origin()
        self.assertEqual(stored.document, "")
        self.assertEqual(stored.state_register, "")
        self.assertEqual(stored.economic_activity_code, "")

    def test_origin_less_than_full_contract_still_validates_optional_fields(self):
        origin = save_shipping_origin(origin_payload(), expected_version=0)
        self.assertEqual(origin.document, "")
        self.assertEqual(origin.state_register, "")
        self.assertEqual(origin.economic_activity_code, "")
        stored = get_shipping_origin()
        self.assertEqual(stored.document, "")
        self.assertEqual(stored.state_register, "")
        self.assertEqual(stored.economic_activity_code, "")


class DispatchBoxServiceTests(TestCase):
    def test_box_create_list_update_deactivate_and_conflict(self):
        first = create_dispatch_box(box_payload())
        second = create_dispatch_box(
            box_payload(name="Caixa média", sort_order=2)
        )
        self.assertEqual(first.inner_length_cm, Decimal("30.00"))
        self.assertEqual(first.tare_weight_kg, Decimal("0.200"))
        self.assertEqual(first.version, 0)
        self.assertEqual(
            [box.pk for box in list_dispatch_boxes()],
            [first.pk, second.pk],
        )

        updated = update_dispatch_box(
            first.pk,
            {"inner_width_cm": "22.50", "is_active": False},
            expected_version=0,
        )
        self.assertEqual(updated.inner_width_cm, Decimal("22.50"))
        self.assertFalse(updated.is_active)
        self.assertEqual(updated.version, 1)
        self.assertEqual(
            [box.pk for box in list_dispatch_boxes(include_inactive=False)],
            [second.pk],
        )

        with self.assertRaises(ShippingConflict) as caught:
            update_dispatch_box(
                first.pk,
                {"name": "Outra"},
                expected_version=0,
            )
        self.assertEqual(caught.exception.code, "shipping_version_conflict")

    def test_box_validation_and_not_found(self):
        for changes in (
            {"name": " "},
            {"inner_length_cm": "0.00"},
            {"inner_length_cm": "30.0"},
            {"tare_weight_kg": "0.000", "max_gross_weight_kg": "0.000"},
            {"tare_weight_kg": "5.000", "max_gross_weight_kg": "5.000"},
            {"is_active": "true"},
            {"unknown": "x"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ShippingValidationError):
                    create_dispatch_box(box_payload(**changes))

        box = create_dispatch_box(box_payload())
        with self.assertRaises(ShippingValidationError) as caught:
            update_dispatch_box(
                box.pk,
                {"tare_weight_kg": "5.000"},
                expected_version=0,
            )
        self.assertIn("tare_weight_kg", caught.exception.fields)
        for value in (None, "0", True, -1):
            with self.assertRaises(ShippingValidationError):
                update_dispatch_box(
                    box.pk,
                    {"name": "Nova"},
                    expected_version=value,
                )
        with self.assertRaises(ShippingNotFound):
            update_dispatch_box(
                99999,
                {"name": "Nova"},
                expected_version=0,
            )
