from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase

from shipping.models import DispatchBox, ShippingOrigin, ShippingSettings


class ShippingSettingsModelTests(TestCase):
    def test_singleton_defaults_and_positive_constraints(self):
        settings = ShippingSettings.objects.create()
        settings.refresh_from_db()
        self.assertEqual(settings.pk, 1)
        self.assertEqual(settings.reservation_minutes, 30)
        self.assertEqual(settings.quote_ttl_minutes, 15)
        self.assertEqual(settings.packing_algorithm_version, "v1")
        self.assertEqual(settings.version, 0)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ShippingSettings.objects.create()
        for field in ("reservation_minutes", "quote_ttl_minutes"):
            with self.subTest(field=field):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        ShippingSettings.objects.filter(pk=1).update(
                            **{field: 0}
                        )


class ShippingOriginModelTests(TestCase):
    def test_singleton_origin_keeps_address_and_contacts(self):
        origin = ShippingOrigin.objects.create(
            sender_name="Amante da Picanha",
            postal_code="01310100",
            street="Avenida Paulista",
            number="1000",
            complement="Loja 1",
            district="Bela Vista",
            city="São Paulo",
            state="SP",
            phone="11999999999",
            email="expedicao@example.com",
        )
        origin.refresh_from_db()
        self.assertEqual(origin.pk, 1)
        self.assertEqual(origin.version, 0)
        self.assertEqual(origin.state, "SP")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ShippingOrigin.objects.create(
                    sender_name="Outra",
                    postal_code="01310100",
                    street="Rua",
                    number="1",
                    complement="",
                    district="Centro",
                    city="São Paulo",
                    state="SP",
                    phone="11999999999",
                    email="outra@example.com",
                )


class DispatchBoxModelTests(TestCase):
    def box_values(self, **overrides):
        values = {
            "name": "Caixa pequena",
            "inner_length_cm": Decimal("30.00"),
            "inner_width_cm": Decimal("20.00"),
            "inner_height_cm": Decimal("10.00"),
            "tare_weight_kg": Decimal("0.200"),
            "max_gross_weight_kg": Decimal("5.000"),
            "sort_order": 1,
        }
        values.update(overrides)
        return values

    def test_box_accepts_positive_internal_dimensions_tare_and_max_weight(self):
        box = DispatchBox.objects.create(**self.box_values())
        box.refresh_from_db()
        self.assertEqual(box.inner_length_cm, Decimal("30.00"))
        self.assertEqual(box.tare_weight_kg, Decimal("0.200"))
        self.assertTrue(box.is_active)
        self.assertEqual(box.version, 0)

        box.is_active = False
        box.save()
        box.refresh_from_db()
        self.assertFalse(box.is_active)

    def test_box_rejects_invalid_dimensions_weights_and_order(self):
        invalid_cases = [
            {"inner_length_cm": Decimal("0.00")},
            {"inner_width_cm": Decimal("-1.00")},
            {"inner_height_cm": Decimal("0.00")},
            {"tare_weight_kg": Decimal("-0.001")},
            {"max_gross_weight_kg": Decimal("0.000")},
            {"tare_weight_kg": Decimal("5.000"), "max_gross_weight_kg": Decimal("5.000")},
            {"sort_order": -1},
        ]
        for changes in invalid_cases:
            with self.subTest(changes=changes):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        DispatchBox.objects.create(
                            **self.box_values(
                                name=f"Inválida {changes}",
                                **changes,
                            )
                        )
