"""Deterministic cart packing.

The algorithm checks item orientation against box dimensions, total used
volume, box tare and maximum gross weight. It does not place items at
coordinates and therefore does not prove a collision-free 3D packing.

Exact search is bounded by ``search_limit``. When the cart exceeds the limit
(or ``MAX_EXACT_UNITS``), a deterministic best-fit-decreasing fallback runs:
units go into the existing feasible box with the least remaining volume,
otherwise into the smallest feasible box, with box order and ID as tie-breaks.
"""

from dataclasses import dataclass
from decimal import Decimal

ALGORITHM_VERSION = "v1"
DEFAULT_SEARCH_LIMIT = 10000
MAX_EXACT_UNITS = 256


class PackingError(Exception):
    """Base class for packing refusals."""


class MissingPhysicalProfile(PackingError):
    pass


class NoActiveBoxes(PackingError):
    pass


class ItemDoesNotFit(PackingError):
    pass


class _SearchLimitExceeded(Exception):
    pass


@dataclass(frozen=True)
class PackableUnit:
    key: str
    weight_kg: Decimal
    length_cm: Decimal
    width_cm: Decimal
    height_cm: Decimal


@dataclass(frozen=True)
class BoxSpec:
    id: int
    name: str
    inner_length_cm: Decimal
    inner_width_cm: Decimal
    inner_height_cm: Decimal
    tare_weight_kg: Decimal
    max_gross_weight_kg: Decimal
    sort_order: int


@dataclass(frozen=True)
class PackedBox:
    box: BoxSpec
    units: tuple
    gross_weight_kg: Decimal
    used_volume_cm3: Decimal


@dataclass(frozen=True)
class PackingPlan:
    boxes: tuple
    algorithm_version: str = ALGORITHM_VERSION


@dataclass
class _UnitData:
    unit: PackableUnit
    volume: Decimal
    sorted_dims: tuple


class _Bin:
    __slots__ = ("box", "units", "volume", "weight")

    def __init__(self, box):
        self.box = box
        self.units = []
        self.volume = Decimal("0")
        self.weight = Decimal("0")


def _is_positive_decimal(value):
    return (
        isinstance(value, Decimal)
        and value.is_finite()
        and value > 0
    )


def _is_nonnegative_decimal(value):
    return (
        isinstance(value, Decimal)
        and value.is_finite()
        and value >= 0
    )


def _unit_sort_key(unit):
    return (
        unit.key,
        unit.weight_kg,
        unit.length_cm,
        unit.width_cm,
        unit.height_cm,
    )


def _volume(item):
    return item.length_cm * item.width_cm * item.height_cm


def _sorted_dims(item):
    return tuple(sorted((item.length_cm, item.width_cm, item.height_cm)))


def _box_volume(box):
    return box.inner_length_cm * box.inner_width_cm * box.inner_height_cm


def _box_dims(box):
    return tuple(
        sorted(
            (
                box.inner_length_cm,
                box.inner_width_cm,
                box.inner_height_cm,
            )
        )
    )


def _validate_unit(unit):
    values = (
        unit.weight_kg,
        unit.length_cm,
        unit.width_cm,
        unit.height_cm,
    )
    if not all(_is_positive_decimal(value) for value in values):
        raise MissingPhysicalProfile(
            f"Unidade {unit.key} sem perfil físico completo e positivo."
        )


def _validate_box(box):
    dimensions_ok = all(
        _is_positive_decimal(value)
        for value in (
            box.inner_length_cm,
            box.inner_width_cm,
            box.inner_height_cm,
        )
    )
    weights_ok = (
        _is_nonnegative_decimal(box.tare_weight_kg)
        and _is_positive_decimal(box.max_gross_weight_kg)
        and box.tare_weight_kg < box.max_gross_weight_kg
    )
    if not dimensions_ok or not weights_ok:
        raise ValueError(f"Caixa {box.id} com dimensões ou pesos inválidos.")


def _can_add(unit_data, bin_state):
    if not all(
        unit_dim <= box_dim
        for unit_dim, box_dim in zip(
            unit_data.sorted_dims, _box_dims(bin_state.box)
        )
    ):
        return False
    if bin_state.volume + unit_data.volume > _box_volume(bin_state.box):
        return False
    gross = (
        bin_state.box.tare_weight_kg
        + bin_state.weight
        + unit_data.unit.weight_kg
    )
    return gross <= bin_state.box.max_gross_weight_kg


def _unit_fits_empty_box(unit_data, box):
    return all(
        unit_dim <= box_dim
        for unit_dim, box_dim in zip(unit_data.sorted_dims, _box_dims(box))
    ) and (
        unit_data.volume <= _box_volume(box)
    ) and (
        box.tare_weight_kg + unit_data.unit.weight_kg
        <= box.max_gross_weight_kg
    )


def _add_to_bin(bin_state, unit_data):
    bin_state.units.append(unit_data.unit)
    bin_state.volume += unit_data.volume
    bin_state.weight += unit_data.unit.weight_kg


def _remove_from_bin(bin_state, unit_data):
    bin_state.units.pop()
    bin_state.volume -= unit_data.volume
    bin_state.weight -= unit_data.unit.weight_kg


def _build_plan(bins):
    packed_boxes = []
    for bin_state in bins:
        units = tuple(sorted(bin_state.units, key=_unit_sort_key))
        gross = bin_state.box.tare_weight_kg + bin_state.weight
        packed_boxes.append(
            PackedBox(
                box=bin_state.box,
                units=units,
                gross_weight_kg=gross,
                used_volume_cm3=bin_state.volume,
            )
        )
    packed_boxes.sort(
        key=lambda item: (
            item.box.sort_order,
            item.box.id,
            tuple(unit.key for unit in item.units),
        )
    )
    return PackingPlan(boxes=tuple(packed_boxes))


def _greedy_plan(unit_data, boxes):
    ordered = sorted(
        unit_data,
        key=lambda data: (
            -data.volume,
            _unit_sort_key(data.unit),
        ),
    )
    bins = []
    for data in ordered:
        feasible = [
            bin_state
            for bin_state in bins
            if _can_add(data, bin_state)
        ]
        if feasible:
            target = min(
                feasible,
                key=lambda bin_state: (
                    _box_volume(bin_state.box)
                    - (bin_state.volume + data.volume),
                    bin_state.box.sort_order,
                    bin_state.box.id,
                ),
            )
            _add_to_bin(target, data)
            continue
        fitting_boxes = [
            box for box in boxes if _unit_fits_empty_box(data, box)
        ]
        if not fitting_boxes:
            raise ItemDoesNotFit(
                f"Unidade {data.unit.key} não cabe em nenhuma caixa ativa."
            )
        chosen = min(
            fitting_boxes,
            key=lambda box: (
                _box_volume(box),
                box.max_gross_weight_kg - box.tare_weight_kg,
                box.sort_order,
                box.id,
            ),
        )
        new_bin = _Bin(chosen)
        _add_to_bin(new_bin, data)
        bins.append(new_bin)
    return _build_plan(bins)


def _objective(plan):
    total_inner_volume = sum(
        (_box_volume(packed.box) for packed in plan.boxes),
        Decimal("0"),
    )
    total_used_volume = sum(
        (packed.used_volume_cm3 for packed in plan.boxes),
        Decimal("0"),
    )
    idle_weight = sum(
        (
            packed.box.max_gross_weight_kg - packed.gross_weight_kg
            for packed in plan.boxes
        ),
        Decimal("0"),
    )
    return (
        len(plan.boxes),
        total_inner_volume - total_used_volume,
        idle_weight,
        tuple(
            (packed.box.sort_order, packed.box.id)
            for packed in plan.boxes
        ),
    )


def pack_units(units, boxes, *, search_limit=DEFAULT_SEARCH_LIMIT):
    units = list(units)
    for item in units:
        _validate_unit(item)
    boxes = list(boxes)
    if not boxes:
        raise NoActiveBoxes(
            "Nenhuma caixa ativa disponível para empacotamento."
        )
    for box in boxes:
        _validate_box(box)
    if (
        not isinstance(search_limit, int)
        or isinstance(search_limit, bool)
        or search_limit < 1
    ):
        raise ValueError("search_limit must be a positive integer.")
    if not units:
        return PackingPlan(boxes=())

    sorted_boxes = sorted(boxes, key=lambda box: (box.sort_order, box.id))
    unit_data = [
        _UnitData(
            unit=item,
            volume=_volume(item),
            sorted_dims=_sorted_dims(item),
        )
        for item in sorted(units, key=_unit_sort_key)
    ]
    fallback = _greedy_plan(unit_data, sorted_boxes)
    if len(unit_data) > MAX_EXACT_UNITS:
        return fallback

    best_plan = fallback
    best_key = _objective(fallback)
    bins = []
    nodes = 0

    def search(index):
        nonlocal nodes, best_plan, best_key
        nodes += 1
        if nodes > search_limit:
            raise _SearchLimitExceeded
        if len(bins) > best_key[0]:
            return
        if index == len(unit_data):
            plan = _build_plan(bins)
            key = _objective(plan)
            if key < best_key:
                best_plan = plan
                best_key = key
            return

        data = unit_data[index]
        seen_bins = set()
        for bin_state in bins:
            if not _can_add(data, bin_state):
                continue
            state = (
                bin_state.box.id,
                bin_state.volume,
                bin_state.weight,
                len(bin_state.units),
            )
            if state in seen_bins:
                continue
            seen_bins.add(state)
            _add_to_bin(bin_state, data)
            search(index + 1)
            _remove_from_bin(bin_state, data)

        if len(bins) + 1 > best_key[0]:
            return
        for box in sorted_boxes:
            if not _unit_fits_empty_box(data, box):
                continue
            new_bin = _Bin(box)
            _add_to_bin(new_bin, data)
            bins.append(new_bin)
            search(index + 1)
            bins.pop()

    try:
        search(0)
    except _SearchLimitExceeded:
        return fallback
    return best_plan
