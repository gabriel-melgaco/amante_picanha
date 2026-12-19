from decimal import Decimal
from itertools import combinations_with_replacement

from django.test import SimpleTestCase

from shipping.packing import (
    BoxSpec,
    ItemDoesNotFit,
    MissingPhysicalProfile,
    NoActiveBoxes,
    PackableUnit,
    PackingPlan,
    pack_units,
)


def d(value):
    return Decimal(value)


def unit(key="item-1", weight="1.250", dims=("25.00", "10.00", "5.00")):
    length, width, height = dims
    return PackableUnit(
        key=key,
        weight_kg=d(weight),
        length_cm=d(length),
        width_cm=d(width),
        height_cm=d(height),
    )


def box(
    box_id,
    *,
    dims=("30.00", "20.00", "10.00"),
    tare="0.200",
    max_gross="5.000",
    sort_order=1,
    name=None,
):
    length, width, height = dims
    return BoxSpec(
        id=box_id,
        name=name or f"Box {box_id}",
        inner_length_cm=d(length),
        inner_width_cm=d(width),
        inner_height_cm=d(height),
        tare_weight_kg=d(tare),
        max_gross_weight_kg=d(max_gross),
        sort_order=sort_order,
    )


# Synthetic regression fixture for packing behavior only; these are not
# measured operational values. Replace them with approved physical
# configuration when the operation supplies one.
SYNTHETIC_KNIFE = unit("synthetic-knife", "1.250", ("25.00", "10.00", "5.00"))
SYNTHETIC_BOARD = unit("synthetic-board", "1.800", ("35.00", "20.00", "3.00"))
SYNTHETIC_KIT = unit("synthetic-kit", "3.200", ("45.00", "25.00", "12.00"))
SYNTHETIC_BOXES = (
    box(1, name="Sintética pequena", dims=("30.00", "20.00", "10.00")),
    box(
        2,
        name="Sintética média",
        dims=("40.00", "30.00", "15.00"),
        tare="0.400",
        max_gross="10.000",
        sort_order=2,
    ),
    box(
        3,
        name="Sintética grande",
        dims=("50.00", "35.00", "20.00"),
        tare="0.600",
        max_gross="15.000",
        sort_order=3,
    ),
)


def sorted_dims(length, width, height):
    return tuple(sorted((length, width, height)))


def assert_valid_plan(test, plan, units, boxes_by_id):
    test.assertIsInstance(plan, PackingPlan)
    test.assertEqual(plan.algorithm_version, "v1")
    packed_units = [packed for item in plan.boxes for packed in item.units]
    test.assertCountEqual(
        [item.key for item in packed_units],
        [item.key for item in units],
    )
    for packed_box in plan.boxes:
        spec = boxes_by_id[packed_box.box.id]
        test.assertEqual(packed_box.box, spec)
        used_volume = sum(
            (
                item.length_cm * item.width_cm * item.height_cm
                for item in packed_box.units
            ),
            d("0"),
        )
        test.assertEqual(packed_box.used_volume_cm3, used_volume)
        test.assertLessEqual(
            packed_box.used_volume_cm3,
            spec.inner_length_cm * spec.inner_width_cm * spec.inner_height_cm,
        )
        gross = spec.tare_weight_kg + sum(
            (item.weight_kg for item in packed_box.units), d("0")
        )
        test.assertEqual(packed_box.gross_weight_kg, gross)
        test.assertLessEqual(gross, spec.max_gross_weight_kg)
        box_dims = sorted_dims(
            spec.inner_length_cm,
            spec.inner_width_cm,
            spec.inner_height_cm,
        )
        for item in packed_box.units:
            test.assertLessEqual(
                sorted_dims(
                    item.length_cm,
                    item.width_cm,
                    item.height_cm,
                ),
                box_dims,
            )


class BasicPackingTests(SimpleTestCase):
    def test_single_unit_fits_and_includes_box_tare(self):
        units = [SYNTHETIC_KNIFE]
        plan = pack_units(units, SYNTHETIC_BOXES)

        self.assertEqual(len(plan.boxes), 1)
        packed = plan.boxes[0]
        self.assertEqual(packed.box.id, 1)
        self.assertEqual(packed.units, (SYNTHETIC_KNIFE,))
        self.assertEqual(packed.used_volume_cm3, d("1250.00"))
        self.assertEqual(packed.gross_weight_kg, d("1.450"))

    def test_rotation_allows_item_whose_axes_are_permuted(self):
        rotated = unit("rotated", "1.000", ("10.00", "30.00", "20.00"))
        plan = pack_units(
            [rotated],
            [box(1, dims=("30.00", "20.00", "10.00"))],
        )
        self.assertEqual(len(plan.boxes), 1)
        self.assertEqual(plan.boxes[0].units, (rotated,))

    def test_volume_alone_does_not_override_dimension_check(self):
        too_long = unit("too-long", "1.000", ("40.00", "10.00", "10.00"))
        with self.assertRaises(ItemDoesNotFit) as caught:
            pack_units([too_long], [box(1)])
        self.assertIn("too-long", str(caught.exception))

    def test_missing_or_invalid_physical_profile_is_rejected(self):
        invalid_units = (
            PackableUnit("none", None, d("1.00"), d("1.00"), d("1.00")),
            PackableUnit("zero", d("1.000"), d("0.00"), d("1.00"), d("1.00")),
            PackableUnit("negative", d("-1.000"), d("1.00"), d("1.00"), d("1.00")),
            PackableUnit("float", 1.0, d("1.00"), d("1.00"), d("1.00")),
        )
        for item in invalid_units:
            with self.subTest(key=item.key):
                with self.assertRaises(MissingPhysicalProfile) as caught:
                    pack_units([item], [box(1)])
                self.assertIn(item.key, str(caught.exception))

    def test_no_active_boxes_is_rejected(self):
        with self.assertRaises(NoActiveBoxes):
            pack_units([SYNTHETIC_KNIFE], [])
        self.assertEqual(
            pack_units([], [box(1)]),
            PackingPlan(boxes=()),
        )

    def test_weight_limit_with_tare_splits_units_across_boxes(self):
        boxes = [box(1, tare="0.500", max_gross="5.000")]
        units = [
            unit(f"heavy-{index}", "2.000", ("5.00", "5.00", "5.00"))
            for index in range(4)
        ]
        plan = pack_units(units, boxes)

        self.assertEqual(len(plan.boxes), 2)
        self.assertEqual([len(item.units) for item in plan.boxes], [2, 2])
        self.assertEqual(
            [item.gross_weight_kg for item in plan.boxes],
            [d("4.500"), d("4.500")],
        )

    def test_unit_heavier_than_gross_capacity_does_not_fit(self):
        with self.assertRaises(ItemDoesNotFit):
            pack_units(
                [unit("too-heavy", "5.000")],
                [box(1, tare="0.200", max_gross="5.000")],
            )


class OptimizationPackingTests(SimpleTestCase):
    def test_minimizes_box_count_over_more_small_boxes(self):
        units = [
            unit("knife-a", "1.000"),
            unit("knife-b", "1.000"),
        ]
        small = box(1, dims=("28.00", "12.00", "6.00"))
        medium = box(
            2,
            dims=("40.00", "30.00", "20.00"),
            tare="0.300",
            max_gross="10.000",
        )
        plan = pack_units(units, [small, medium])

        self.assertEqual(len(plan.boxes), 1)
        self.assertEqual(plan.boxes[0].box.id, 2)
        self.assertEqual(len(plan.boxes[0].units), 2)

    def test_same_count_prefers_smaller_wasted_volume(self):
        units = [SYNTHETIC_KNIFE]
        small = box(1, dims=("30.00", "20.00", "10.00"))
        medium = box(2, dims=("40.00", "30.00", "20.00"))
        plan_small_first = pack_units(units, [small, medium])
        plan_medium_first = pack_units(units, [medium, small])

        self.assertEqual(plan_small_first, plan_medium_first)
        self.assertEqual(plan_small_first.boxes[0].box.id, 1)

    def test_same_volume_prefers_smaller_idle_weight_capacity(self):
        units = [unit("knife", "1.000")]
        light_limit = box(
            1,
            dims=("30.00", "20.00", "10.00"),
            tare="0.100",
            max_gross="5.000",
        )
        heavy_limit = box(
            2,
            dims=("30.00", "10.00", "20.00"),
            tare="0.100",
            max_gross="10.000",
        )
        plan = pack_units(units, [heavy_limit, light_limit])
        self.assertEqual(plan.boxes[0].box.id, 1)

    def test_tie_breaks_by_sort_order_then_box_id(self):
        units = [unit("knife", "1.000")]
        candidates = [
            box(10, sort_order=2),
            box(20, sort_order=1),
            box(5, sort_order=1),
        ]
        plan = pack_units(units, candidates)
        self.assertEqual(plan.boxes[0].box.id, 5)

    def test_mixed_cart_and_kit_use_own_units_and_one_box_when_possible(self):
        units = [SYNTHETIC_KNIFE, SYNTHETIC_BOARD, SYNTHETIC_KIT]
        plan = pack_units(units, SYNTHETIC_BOXES)

        self.assertEqual(len(plan.boxes), 1)
        packed = plan.boxes[0]
        self.assertEqual(packed.box.id, 3)
        self.assertEqual(
            {item.key for item in packed.units},
            {"synthetic-knife", "synthetic-board", "synthetic-kit"},
        )
        self.assertEqual(
            packed.gross_weight_kg,
            d("0.600") + d("1.250") + d("1.800") + d("3.200"),
        )

    def test_synthetic_regression_fixture(self):
        units = [SYNTHETIC_KNIFE, SYNTHETIC_KNIFE, SYNTHETIC_KNIFE, SYNTHETIC_KIT]
        plan = pack_units(units, SYNTHETIC_BOXES)

        assert_valid_plan(
            self,
            plan,
            units,
            {spec.id: spec for spec in SYNTHETIC_BOXES},
        )
        self.assertEqual(len(plan.boxes), 1)
        self.assertEqual(plan.boxes[0].box.id, 3)
        self.assertEqual(plan.boxes[0].gross_weight_kg, d("7.550"))
        self.assertEqual(plan.boxes[0].used_volume_cm3, d("17250.00"))

    def test_result_is_deterministic_for_reordered_input(self):
        units = [
            SYNTHETIC_KIT,
            SYNTHETIC_BOARD,
            SYNTHETIC_KNIFE,
            SYNTHETIC_KNIFE,
        ]
        first = pack_units(units, SYNTHETIC_BOXES)
        second = pack_units(list(reversed(units)), list(reversed(SYNTHETIC_BOXES)))
        self.assertEqual(first, second)


class BoundedSearchPackingTests(SimpleTestCase):
    def test_fallback_is_used_after_search_limit_and_is_deterministic(self):
        capacity_box = box(
            1,
            dims=("10.00", "10.00", "10.00"),
            tare="0.000",
            max_gross="1000.000",
        )
        units = [
            unit("u600", "0.100", ("10.00", "10.00", "6.00")),
            unit("u500", "0.100", ("10.00", "10.00", "5.00")),
            unit("u300", "0.100", ("10.00", "10.00", "3.00")),
            unit("u200a", "0.100", ("10.00", "10.00", "2.00")),
            unit("u200b", "0.100", ("10.00", "10.00", "2.00")),
            unit("u200c", "0.100", ("10.00", "10.00", "2.00")),
        ]

        optimal = pack_units(units, [capacity_box])
        self.assertEqual(len(optimal.boxes), 2)

        fallback = pack_units(units, [capacity_box], search_limit=1)
        repeated = pack_units(units, [capacity_box], search_limit=1)
        self.assertEqual(fallback, repeated)
        self.assertEqual(len(fallback.boxes), 3)
        assert_valid_plan(self, fallback, units, {1: capacity_box})

    def test_invalid_search_limit_is_rejected(self):
        for value in (0, -1, True, "10"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    pack_units(
                        [SYNTHETIC_KNIFE],
                        SYNTHETIC_BOXES,
                        search_limit=value,
                    )


class InvariantPropertyTests(SimpleTestCase):
    def test_all_small_cart_combinations_preserve_invariants_and_order(self):
        pool = [SYNTHETIC_KNIFE, SYNTHETIC_BOARD, SYNTHETIC_KIT]
        boxes_by_id = {spec.id: spec for spec in SYNTHETIC_BOXES}
        for size in range(1, 5):
            for combination in combinations_with_replacement(pool, size):
                units = [
                    unit(
                        f"{item.key}-{index}",
                        str(item.weight_kg),
                        (
                            str(item.length_cm),
                            str(item.width_cm),
                            str(item.height_cm),
                        ),
                    )
                    for index, item in enumerate(combination)
                ]
                with self.subTest(keys=[item.key for item in units]):
                    plan = pack_units(units, SYNTHETIC_BOXES)
                    assert_valid_plan(self, plan, units, boxes_by_id)
                    self.assertEqual(
                        plan,
                        pack_units(list(reversed(units)), list(reversed(SYNTHETIC_BOXES))),
                    )
