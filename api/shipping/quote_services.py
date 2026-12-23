import hashlib
import json
import logging
import re
import unicodedata
import uuid
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN, localcontext

from django.core.cache import cache
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone

from categories.selectors import load_category_nodes
from clients.services import review_checkout_selection
from orders.availability import (
    reserved_commercial_by_listing_variant,
    reserved_stock_by_variant,
)
from listings.models import (
    Listing,
    ListingKitItem,
    ListingOption,
    ListingOptionChoice,
    ListingVariant,
)
from listings.selectors import is_publicly_eligible
from listings.services import effective_pricing
from products.models import Variant

from .errors import (
    MelhorEnvioDomainError,
    ShippingConflict,
    ShippingQuoteRateLimited,
    ShippingValidationError,
)
from .melhor_envio import (
    MelhorEnvioInvalidResponse,
    parse_shipping_quote_response,
    sanitize_provider_text,
)
from .melhor_envio_services import (
    calculate_melhor_envio_shipping,
    ensure_melhor_envio_quote_scope,
)
from .models import (
    DispatchBox,
    MelhorEnvioService,
    ShippingQuote,
    ShippingQuoteOption,
)
from .packing import (
    BoxSpec,
    ItemDoesNotFit,
    MissingPhysicalProfile,
    NoActiveBoxes,
    PackableUnit,
    PackingError,
    pack_units,
)
from .physical import has_complete_physical_profile
from .selectors import current_shipping_origin
from .services import get_shipping_settings

logger = logging.getLogger("shipping.quotes")

MAX_QUOTE_ITEMS = 50
MAX_LINE_QUANTITY = 999
MAX_TOTAL_UNITS = 1000
MAX_OPTION_RESPONSES = 50
MAX_OPTION_TEXT_LENGTH = 500
MAX_MONEY = Decimal("9999999999.99")
POSTAL_PATTERN = re.compile(r"^[0-9]{8}$")
RATE_USER_PREFIX = "shipping:quote-rate:v1:user:"
RATE_IP_PREFIX = "shipping:quote-rate:v1:ip:"
RATE_ESTIMATE_IP_PREFIX = "shipping:estimate-rate:v1:ip:"
RATE_ATTEMPTS = 3
ITEM_FIELDS = frozenset(
    {"listing_id", "kind", "variant_id", "quantity", "options"}
)
ITEM_ERRORS = {"items": ["Dados inválidos nos itens do carrinho."]}


ADDRESS_SNAPSHOT_FIELDS = (
    "label",
    "postal_code",
    "street",
    "number",
    "no_number",
    "complement",
    "district",
    "city",
    "state",
)
ORIGIN_SNAPSHOT_FIELDS = (
    "sender_name",
    "postal_code",
    "street",
    "number",
    "complement",
    "district",
    "city",
    "state",
    "phone",
    "email",
)


def _now():
    return timezone.now()


def snapshot_address(address):
    return {
        field: getattr(address, field)
        for field in ADDRESS_SNAPSHOT_FIELDS
    }


def snapshot_origin(origin):
    return {
        field: getattr(origin, field)
        for field in ORIGIN_SNAPSHOT_FIELDS
    }


def snapshot_enabled_services(services):
    return [
        {
            "service_id": service.external_id,
            "company_id": service.company.external_id,
            "service_name": sanitize_provider_text(service.name, 255)
            or "Serviço",
            "company_name": sanitize_provider_text(
                service.company.name, 255
            )
            or "Transportadora",
            "service_version": service.version,
        }
        for service in services
    ]


def _is_positive_int(value, *, maximum=2**31 - 1):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= maximum
    )


def _normalize_option_text(value):
    if not isinstance(value, str):
        return None
    try:
        value = unicodedata.normalize("NFC", value)
        value = re.sub(r"\s+", " ", value).strip()
    except (TypeError, ValueError):
        return None
    if len(value) > MAX_OPTION_TEXT_LENGTH:
        return None
    for char in value:
        category = unicodedata.category(char)
        if char == "\x00" or category in ("Cc", "Cf", "Cs"):
            return None
    return value


def _options_identity(answers):
    if not answers:
        return "[]"
    canonical = []
    for option_id in sorted(answers):
        answer = answers[option_id]
        if answer["kind"] == "choice":
            canonical.append([option_id, "c", answer["choice_id"]])
        else:
            canonical.append([option_id, "t", answer["text"]])
    return json.dumps(canonical, separators=(",", ":"), ensure_ascii=False)


def _parse_line(item):
    if not isinstance(item, dict):
        return None, "Cada item do carrinho deve ser um objeto."
    if set(item) - ITEM_FIELDS:
        return None, "Campo desconhecido no item do carrinho."
    listing_id = item.get("listing_id")
    if not _is_positive_int(listing_id, maximum=2**63 - 1):
        return None, "Anúncio inválido no carrinho."
    kind = item.get("kind")
    if kind not in ("single", "kit"):
        return None, "Tipo de anúncio inválido no carrinho."
    variant_id = None
    if kind == "single":
        variant_id = item.get("variant_id")
        if not _is_positive_int(variant_id, maximum=2**63 - 1):
            return None, "Variante inválida no carrinho."
    elif "variant_id" in item:
        return None, "Kit não aceita variante."
    quantity = item.get("quantity")
    if not _is_positive_int(quantity, maximum=MAX_LINE_QUANTITY):
        return None, "Quantidade inválida no carrinho."
    raw_options = item.get("options", [])
    if not isinstance(raw_options, list) or len(raw_options) > MAX_OPTION_RESPONSES:
        return None, "Opções inválidas no carrinho."
    if kind == "kit" and raw_options:
        return None, "Kits não possuem opções."
    answers = {}
    seen_options = set()
    for answer in raw_options:
        if not isinstance(answer, dict):
            return None, "Resposta de opção inválida."
        option_id = answer.get("option_id")
        if not _is_positive_int(option_id, maximum=2**63 - 1):
            return None, "Resposta de opção inválida."
        if option_id in seen_options:
            return None, "Opção respondida mais de uma vez."
        seen_options.add(option_id)
        keys = set(answer)
        if keys == {"option_id", "choice_id"}:
            choice_id = answer.get("choice_id")
            if not _is_positive_int(choice_id, maximum=2**63 - 1):
                return None, "Resposta de opção inválida."
            answers[option_id] = {
                "kind": "choice",
                "choice_id": choice_id,
            }
        elif keys == {"option_id", "text"}:
            text = _normalize_option_text(answer.get("text"))
            if text is None:
                return None, "Resposta de opção inválida."
            if text:
                answers[option_id] = {"kind": "text", "text": text}
        else:
            return None, "Resposta de opção inválida."
    return {
        "listing_id": listing_id,
        "kind": kind,
        "variant_id": variant_id,
        "quantity": quantity,
        "answers": answers,
    }, None


def _parse_item_lines(raw_items):
    parsed = []
    messages = []
    for item in raw_items:
        line, message = _parse_line(item)
        if message is not None:
            messages.append(message)
        else:
            parsed.append(line)
    if messages:
        raise ShippingValidationError({"items": messages[:1]})
    merged = {}
    for line in parsed:
        key = (
            line["listing_id"],
            line["kind"],
            line["variant_id"] or 0,
            _options_identity(line["answers"]),
        )
        existing = merged.get(key)
        if existing is None:
            merged[key] = {
                **line,
                "identity": key,
                "answers": dict(line["answers"]),
            }
        else:
            quantity = existing["quantity"] + line["quantity"]
            if quantity > MAX_LINE_QUANTITY:
                raise ShippingValidationError(
                    {"items": ["Quantidade acima do limite por item."]}
                )
            existing["quantity"] = quantity
    total_units = sum(line["quantity"] for line in merged.values())
    if total_units > MAX_TOTAL_UNITS:
        raise ShippingValidationError(
            {"items": ["Quantidade total acima do limite do carrinho."]}
        )
    return [merged[key] for key in sorted(merged)]


def parse_quote_payload(data):
    if not isinstance(data, dict):
        raise ShippingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(data) - {"address_id", "items"}:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    errors = {}
    address_id = data.get("address_id")
    if not _is_positive_int(address_id, maximum=2**63 - 1):
        errors["address_id"] = ["Informe um endereço válido."]
    raw_items = data.get("items")
    if (
        not isinstance(raw_items, list)
        or not 1 <= len(raw_items) <= MAX_QUOTE_ITEMS
    ):
        errors["items"] = [
            f"Informe entre 1 e {MAX_QUOTE_ITEMS} itens no carrinho."
        ]
    if errors:
        raise ShippingValidationError(errors)
    return address_id, _parse_item_lines(raw_items)


def parse_estimate_payload(data):
    if not isinstance(data, dict):
        raise ShippingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(data) - {"postal_code", "items"}:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    errors = {}
    postal_code = data.get("postal_code")
    if not isinstance(postal_code, str) or not POSTAL_PATTERN.fullmatch(
        postal_code.strip()
    ):
        errors["postal_code"] = ["Informe um CEP com 8 dígitos."]
    raw_items = data.get("items")
    if (
        not isinstance(raw_items, list)
        or not 1 <= len(raw_items) <= MAX_QUOTE_ITEMS
    ):
        errors["items"] = [
            f"Informe entre 1 e {MAX_QUOTE_ITEMS} itens no carrinho."
        ]
    if errors:
        raise ShippingValidationError(errors)
    return postal_code.strip(), _parse_item_lines(raw_items)


def _listings_queryset(listing_ids):
    return Listing.objects.filter(pk__in=listing_ids).select_related(
        "product",
        "product__category",
        "kit_category",
    ).prefetch_related(
        Prefetch(
            "variants",
            queryset=ListingVariant.objects.select_related(
                "variant", "variant__product", "variant__product__category"
            ).order_by("sort_order", "pk"),
        ),
        Prefetch(
            "kit_items",
            queryset=ListingKitItem.objects.select_related(
                "variant", "variant__product", "variant__product__category"
            ).order_by("sort_order", "pk"),
        ),
        Prefetch(
            "options",
            queryset=ListingOption.objects.prefetch_related(
                Prefetch(
                    "choices",
                    queryset=ListingOptionChoice.objects.order_by(
                        "sort_order", "pk"
                    ),
                )
            ).order_by("sort_order", "pk"),
        ),
    )


def _item_unavailable():
    return ShippingConflict(
        "shipping_quote_item_unavailable",
        "Um ou mais itens do carrinho estão indisponíveis para cotação.",
    )


def _validate_options(listing, answers):
    options = list(listing.options.all())
    by_id = {option.pk: option for option in options}
    if any(option_id not in by_id for option_id in answers):
        raise ShippingValidationError(
            {"items": ["Opção inválida para este anúncio."]}
        )
    canonical = []
    for option in options:
        answer = answers.get(option.pk)
        if option.kind == ListingOption.Kind.SINGLE_CHOICE:
            if answer is None:
                if option.required:
                    raise ShippingValidationError(
                        {"items": ["Preencha as opções obrigatórias do anúncio."]}
                    )
                continue
            if answer["kind"] != "choice":
                raise ShippingValidationError(
                    {"items": ["Resposta de opção inválida."]}
                )
            choice = next(
                (
                    item
                    for item in option.choices.all()
                    if item.pk == answer["choice_id"]
                ),
                None,
            )
            if choice is None:
                raise ShippingValidationError(
                    {"items": ["Resposta de opção inválida."]}
                )
            canonical.append(
                {
                    "option_id": option.pk,
                    "name": sanitize_provider_text(option.name, 80) or "",
                    "kind": "single_choice",
                    "required": bool(option.required),
                    "choice_id": choice.pk,
                    "choice_label": sanitize_provider_text(
                        choice.label, 80
                    ) or "",
                }
            )
        elif option.kind == ListingOption.Kind.FREE_TEXT:
            limit = option.max_length or MAX_OPTION_TEXT_LENGTH
            limit = min(limit, MAX_OPTION_TEXT_LENGTH)
            if answer is None:
                if option.required:
                    raise ShippingValidationError(
                        {"items": ["Preencha as opções obrigatórias do anúncio."]}
                    )
                continue
            if answer["kind"] != "text":
                raise ShippingValidationError(
                    {"items": ["Resposta de opção inválida."]}
                )
            text = answer["text"]
            if not text or len(text) > limit:
                raise ShippingValidationError(
                    {"items": ["Resposta de opção inválida."]}
                )
            canonical.append(
                {
                    "option_id": option.pk,
                    "name": sanitize_provider_text(option.name, 80) or "",
                    "kind": "free_text",
                    "required": bool(option.required),
                    "text": text,
                }
            )
        else:
            raise ShippingValidationError(
                {"items": ["Opção inválida para este anúncio."]}
            )
    return canonical


def _resolve_listing_line(line, listing, now, category_nodes):
    kind = line["kind"]
    if listing is None or listing.kind != kind:
        raise _item_unavailable()
    if not (
        listing.state in (Listing.State.SCHEDULED, Listing.State.PUBLISHED)
        and listing.starts_at is not None
        and listing.starts_at <= now
        and (listing.ends_at is None or now < listing.ends_at)
        and is_publicly_eligible(listing, category_nodes=category_nodes)
    ):
        raise _item_unavailable()
    if kind == "single":
        entry = None
        for candidate in listing.variants.all():
            if (
                candidate.variant_id == line["variant_id"]
                and candidate.variant.product_id == listing.product_id
            ):
                entry = candidate
                break
        if entry is None:
            raise _item_unavailable()
        variant = entry.variant
        if (
            not variant.is_active
            or not variant.product.is_active
            or variant.base_price is None
        ):
            raise _item_unavailable()
        base, offer, effective, _percent = effective_pricing(
            variant.base_price, entry.offer_price
        )
        if base is None or effective is None or effective <= 0:
            raise _item_unavailable()
        if effective > MAX_MONEY:
            raise _item_unavailable()
        options = _validate_options(listing, line["answers"])
        physical_obj = variant
        name = sanitize_provider_text(listing.product.name, 120) or ""
        return {
            **line,
            "listing": listing,
            "variant": variant,
            "entry": entry,
            "listing_variant": entry,
            "unit_price": effective.quantize(Decimal("0.01")),
            "base_price": base.quantize(Decimal("0.01")),
            "offer_price": (
                offer.quantize(Decimal("0.01"))
                if offer is not None
                else None
            ),
            "options": options,
            "physical_obj": physical_obj,
            "name": name,
            "variant_label": sanitize_provider_text(variant.label, 80) or "",
            "sku": variant.sku,
        }
    if listing.kit_price is None or listing.kit_price <= 0:
        raise _item_unavailable()
    if listing.kit_price > MAX_MONEY:
        raise _item_unavailable()
    items = list(listing.kit_items.all())
    if not items:
        raise _item_unavailable()
    options = _validate_options(listing, {})
    return {
        **line,
        "listing": listing,
        "variant": None,
        "entry": None,
        "listing_variant": None,
        "unit_price": listing.kit_price.quantize(Decimal("0.01")),
        "options": options,
        "physical_obj": listing,
        "name": sanitize_provider_text(listing.kit_title, 120) or "",
        "variant_label": "",
        "sku": None,
        "kit_items": items,
    }


def _decimal_attr(obj, field):
    value = getattr(obj, field, None)
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, int) and not isinstance(value, bool):
        parsed = Decimal(value)
    elif isinstance(value, str):
        try:
            parsed = Decimal(value)
        except Exception:
            raise MissingPhysicalProfile("Perfil físico inválido.") from None
    else:
        raise MissingPhysicalProfile("Perfil físico ausente.")
    if not parsed.is_finite() or parsed <= 0:
        raise MissingPhysicalProfile("Perfil físico inválido.")
    return parsed


def _packable_units(resolved_lines):
    units = []
    unit_to_line = {}
    for line_index, line in enumerate(resolved_lines):
        profile = line["physical_obj"]
        if not has_complete_physical_profile(profile):
            raise MissingPhysicalProfile("Perfil físico ausente.")
        weight = _decimal_attr(profile, "shipping_weight_kg")
        length = _decimal_attr(profile, "shipping_length_cm")
        width = _decimal_attr(profile, "shipping_width_cm")
        height = _decimal_attr(profile, "shipping_height_cm")
        for unit_index in range(line["quantity"]):
            key = f"line-{line_index:03d}-unit-{unit_index:04d}"
            units.append(
                PackableUnit(
                    key=key,
                    weight_kg=weight,
                    length_cm=length,
                    width_cm=width,
                    height_cm=height,
                )
            )
            unit_to_line[key] = line_index
    return units, unit_to_line


def _box_specs():
    boxes = list(
        DispatchBox.objects.filter(is_active=True).order_by("sort_order", "pk")
    )
    return [
        BoxSpec(
            id=box.pk,
            name=box.name,
            inner_length_cm=box.inner_length_cm,
            inner_width_cm=box.inner_width_cm,
            inner_height_cm=box.inner_height_cm,
            tare_weight_kg=box.tare_weight_kg,
            max_gross_weight_kg=box.max_gross_weight_kg,
            sort_order=box.sort_order,
        )
        for box in boxes
    ]


def _allocate_insurance(box_values, subtotal):
    if not box_values:
        return []
    total_value = sum(box_values, Decimal("0.00"))
    if total_value <= 0:
        return [Decimal("0.00") for _ in box_values]
    with localcontext() as context:
        context.prec = 50
        raw_shares = [
            (subtotal * value / total_value) for value in box_values
        ]
    floors = [
        share.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        for share in raw_shares
    ]
    remaining = subtotal - sum(floors, Decimal("0.00"))
    remaining_cents = int((remaining * 100).to_integral_value())
    if remaining_cents > 0:
        ranked = sorted(
            range(len(box_values)),
            key=lambda index: (
                -(raw_shares[index] - floors[index]),
                index,
            ),
        )
        for position in range(remaining_cents):
            index = ranked[position % len(ranked)]
            floors[index] += Decimal("0.01")
    elif remaining_cents < 0:
        ranked = sorted(
            range(len(box_values)),
            key=lambda index: (
                (raw_shares[index] - floors[index]),
                index,
            ),
        )
        for position in range(-remaining_cents):
            index = ranked[position % len(ranked)]
            if floors[index] > 0:
                floors[index] -= Decimal("0.01")
    return floors


def _build_local_boxes(plan, resolved_lines, unit_to_line, subtotal):
    boxes_with_values = []
    for packed in plan.boxes:
        box = packed.box
        units_meta = []
        raw_value = Decimal("0.00")
        for unit in packed.units:
            line_index = unit_to_line[unit.key]
            raw_value += resolved_lines[line_index]["unit_price"]
            units_meta.append(
                {
                    "key": unit.key,
                    "line_index": line_index,
                    "weight_kg": format(unit.weight_kg, ".3f"),
                    "length_cm": format(unit.length_cm, ".2f"),
                    "width_cm": format(unit.width_cm, ".2f"),
                    "height_cm": format(unit.height_cm, ".2f"),
                }
            )
        boxes_with_values.append((packed.box, units_meta, raw_value))
    insurances = _allocate_insurance(
        [item[2] for item in boxes_with_values], subtotal
    )
    if sum(insurances, Decimal("0.00")) != subtotal:
        raise ShippingConflict(
            "shipping_quote_packing_unavailable",
            "Não foi possível montar os volumes do carrinho para envio.",
        )
    local_boxes = []
    payload_volumes = []
    for index, ((box, units_meta, _raw), insurance) in enumerate(
        zip(boxes_with_values, insurances)
    ):
        box_entry = {
            "index": index,
            "box_id": box.id,
            "name": box.name,
            "inner_length_cm": format(box.inner_length_cm, ".2f"),
            "inner_width_cm": format(box.inner_width_cm, ".2f"),
            "inner_height_cm": format(box.inner_height_cm, ".2f"),
            "tare_weight_kg": format(box.tare_weight_kg, ".3f"),
            "max_gross_weight_kg": format(box.max_gross_weight_kg, ".3f"),
            "gross_weight_kg": format(
                box.tare_weight_kg
                + sum(
                    (Decimal(item["weight_kg"]) for item in units_meta),
                    Decimal("0.000"),
                ),
                ".3f",
            ),
            "used_volume_cm3": format(
                sum(
                    (
                        Decimal(item["length_cm"])
                        * Decimal(item["width_cm"])
                        * Decimal(item["height_cm"])
                        for item in units_meta
                    ),
                    Decimal("0"),
                ),
                ".2f",
            ),
            "units": units_meta,
            "insurance": format(insurance, ".2f"),
        }
        local_boxes.append(box_entry)
        payload_volumes.append(
            {
                "width": Decimal(box_entry["inner_width_cm"]),
                "height": Decimal(box_entry["inner_height_cm"]),
                "length": Decimal(box_entry["inner_length_cm"]),
                "weight": Decimal(box_entry["gross_weight_kg"]),
                "insurance": Decimal(box_entry["insurance"]),
            }
        )
    return local_boxes, payload_volumes


def _composition_line(line):
    listing = line["listing"]
    physical = line["physical_obj"]
    payload = {
        "listing_id": listing.pk,
        "kind": line["kind"],
        "variant_id": line["variant"].pk if line["variant"] else None,
        "quantity": line["quantity"],
        "unit_price": format(line["unit_price"], ".2f"),
        "options": line["options"],
        "name": line["name"],
        "variant_label": line["variant_label"],
        "sku": line["sku"],
        "physical": {
            "weight_kg": format(physical.shipping_weight_kg, ".3f"),
            "length_cm": format(physical.shipping_length_cm, ".2f"),
            "width_cm": format(physical.shipping_width_cm, ".2f"),
            "height_cm": format(physical.shipping_height_cm, ".2f"),
        },
    }
    if line["kind"] == "kit":
        payload["components"] = [
            {"variant_id": item.variant_id, "quantity": item.quantity}
            for item in line["kit_items"]
        ]
    else:
        entry = line["listing_variant"]
        payload.update(
            {
                "listing_variant_id": entry.pk,
                "commercial_limit": entry.commercial_limit,
                "base_price": format(line["base_price"], ".2f"),
                "offer_price": (
                    format(line["offer_price"], ".2f")
                    if line["offer_price"] is not None
                    else None
                ),
            }
        )
    return payload


def _fingerprint(
    *,
    address_id,
    destination_postal_code,
    origin_postal_code,
    address_snapshot,
    origin_snapshot,
    composition,
    subtotal,
    local_boxes,
    packing_algorithm_version,
    packing_settings_version,
    quote_ttl_minutes,
    enabled_services,
):
    payload = {
        "version": 2,
        "address_id": address_id,
        "destination_postal_code": destination_postal_code,
        "origin_postal_code": origin_postal_code,
        "address_snapshot": address_snapshot,
        "origin_snapshot": origin_snapshot,
        "composition": composition,
        "subtotal": format(subtotal, ".2f"),
        "local_boxes": local_boxes,
        "packing_algorithm_version": packing_algorithm_version,
        "packing_settings_version": packing_settings_version,
        "quote_ttl_minutes": quote_ttl_minutes,
        "enabled_services": enabled_services,
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()

def _resolve_items(lines, now):
    listings = {
        listing.pk: listing
        for listing in _listings_queryset(
            sorted({line["listing_id"] for line in lines})
        )
    }
    category_nodes = {
        node.category.pk: node for node in load_category_nodes()
    }
    resolved = []
    for line in lines:
        resolved.append(
            _resolve_listing_line(
                line,
                listings.get(line["listing_id"]),
                now,
                category_nodes,
            )
        )
    listing_variant_demand = {}
    listing_variant_by_id = {}
    variant_demand = {}
    for line in resolved:
        if line["kind"] == "single":
            entry = line["listing_variant"]
            listing_variant_by_id[entry.pk] = entry
            listing_variant_demand[entry.pk] = (
                listing_variant_demand.get(entry.pk, 0) + line["quantity"]
            )
            variant_demand[line["variant"].pk] = (
                variant_demand.get(line["variant"].pk, 0) + line["quantity"]
            )
        else:
            for item in line["kit_items"]:
                variant_demand[item.variant_id] = (
                    variant_demand.get(item.variant_id, 0)
                    + line["quantity"] * item.quantity
                )
    reserved_commercial = reserved_commercial_by_listing_variant(
        listing_variant_demand.keys(), now=now
    )
    for entry_id, demand in listing_variant_demand.items():
        entry = listing_variant_by_id[entry_id]
        if entry.commercial_limit is None:
            continue
        free_limit = entry.commercial_limit - reserved_commercial.get(
            entry_id, 0
        )
        if free_limit < demand:
            raise _item_unavailable()
    stocks = {
        row[0]: (row[1], row[2])
        for row in Variant.objects.filter(pk__in=variant_demand).values_list(
            "pk", "stock_quantity", "is_active"
        )
    }
    reserved_stock = reserved_stock_by_variant(
        variant_demand.keys(), now=now
    )
    for variant_id, demand in variant_demand.items():
        stock = stocks.get(variant_id)
        if stock is None or not stock[1]:
            raise _item_unavailable()
        free_stock = stock[0] - reserved_stock.get(variant_id, 0)
        if free_stock < demand:
            raise _item_unavailable()
    return resolved


def _positive_setting(name, default):
    from django.conf import settings as django_settings

    try:
        value = int(getattr(django_settings, name, default))
    except (TypeError, ValueError):
        return default
    return max(1, value)


def _consume_rate_key(key, limit, window):
    for _attempt in range(RATE_ATTEMPTS):
        if cache.add(key, 1, timeout=window):
            return
        try:
            count = cache.incr(key)
        except ValueError:
            continue
        if count > limit:
            raise ShippingQuoteRateLimited(window)
        return
    raise ShippingQuoteRateLimited(window)


def consume_quote_rate_limit(user_id, ip_address):
    window = _positive_setting("SHIPPING_QUOTE_RATE_WINDOW_SECONDS", 60)
    user_limit = _positive_setting("SHIPPING_QUOTE_RATE_LIMIT_USER", 10)
    ip_limit = _positive_setting("SHIPPING_QUOTE_RATE_LIMIT_IP", 30)
    _consume_rate_key(f"{RATE_USER_PREFIX}{user_id}", user_limit, window)
    ip_text = (
        ip_address
        if isinstance(ip_address, str) and 0 < len(ip_address) <= 64
        else "unknown"
    )
    _consume_rate_key(f"{RATE_IP_PREFIX}{ip_text}", ip_limit, window)


def consume_estimate_rate_limit(ip_address):
    window = _positive_setting("SHIPPING_QUOTE_RATE_WINDOW_SECONDS", 60)
    ip_limit = _positive_setting("SHIPPING_QUOTE_RATE_LIMIT_IP", 30)
    ip_text = (
        ip_address
        if isinstance(ip_address, str) and 0 < len(ip_address) <= 64
        else "unknown"
    )
    _consume_rate_key(f"{RATE_ESTIMATE_IP_PREFIX}{ip_text}", ip_limit, window)


def build_packages_link(local_boxes, packages, subtotal):
    provider_insured_total = sum(
        (Decimal(item["insurance_value"]) for item in packages),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    return {
        "local_box_ids": [box["box_id"] for box in local_boxes],
        "local_box_count": len(local_boxes),
        "provider_package_count": len(packages),
        "insured_total": format(subtotal, ".2f"),
        "provider_insured_total": format(provider_insured_total, ".2f"),
        "relation": "total_insurance_matches_quoted_volumes",
    }


def _prepare_quote_pricing(lines, destination_postal_code, *, now=None):
    now = now or _now()
    origin = current_shipping_origin()
    if (
        origin is None
        or not isinstance(origin.postal_code, str)
        or not POSTAL_PATTERN.fullmatch(origin.postal_code)
    ):
        raise ShippingConflict(
            "shipping_quote_origin_unavailable",
            "A origem de envio ainda não está configurada.",
        )
    if not isinstance(destination_postal_code, str) or not POSTAL_PATTERN.fullmatch(
        destination_postal_code
    ):
        raise _item_unavailable()

    shipping_settings = get_shipping_settings()
    quote_ttl_minutes = max(1, int(shipping_settings.quote_ttl_minutes))
    resolved = _resolve_items(lines, now)

    try:
        units, unit_to_line = _packable_units(resolved)
        boxes = _box_specs()
        plan = pack_units(units, boxes)
    except MissingPhysicalProfile:
        diagnostic = "missing_physical_profile"
    except NoActiveBoxes:
        diagnostic = "no_active_boxes"
    except ItemDoesNotFit:
        diagnostic = "item_does_not_fit"
    except PackingError:
        diagnostic = "packing_error"
    except ValueError:
        diagnostic = "invalid_box"
    else:
        diagnostic = None
    if diagnostic is not None:
        logger.info(
            "shipping_quote_packing_failed diagnostic=%s", diagnostic
        )
        raise ShippingConflict(
            "shipping_quote_packing_unavailable",
            "Não foi possível montar os volumes do carrinho para envio.",
        )

    subtotal = sum(
        (line["unit_price"] * line["quantity"] for line in resolved),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    if subtotal <= 0 or subtotal > MAX_MONEY:
        raise _item_unavailable()
    composition = [_composition_line(line) for line in resolved]
    local_boxes, payload_volumes = _build_local_boxes(
        plan, resolved, unit_to_line, subtotal
    )

    enabled_services = list(
        MelhorEnvioService.objects.select_related("company")
        .filter(
            is_enabled=True,
            is_available=True,
            company__is_available=True,
        )
        .order_by("external_id", "pk")
    )
    if not enabled_services:
        raise ShippingConflict(
            "shipping_quote_no_options",
            "Nenhuma opção de frete está disponível para este endereço.",
        )
    return {
        "origin": origin,
        "destination_postal_code": destination_postal_code,
        "shipping_settings": shipping_settings,
        "quote_ttl_minutes": quote_ttl_minutes,
        "now": now,
        "resolved": resolved,
        "plan": plan,
        "subtotal": subtotal,
        "composition": composition,
        "local_boxes": local_boxes,
        "payload_volumes": payload_volumes,
        "enabled_services": enabled_services,
        "enabled_service_snapshot": snapshot_enabled_services(
            enabled_services
        ),
        "origin_snapshot": snapshot_origin(origin),
        "packing_algorithm_version": plan.algorithm_version,
        "packing_settings_version": shipping_settings.version,
    }


def build_quote_state(user, address_id, lines, *, now=None):
    """Resolve authoritative cart, packing and quote identity without HTTP."""
    now = now or _now()
    review = review_checkout_selection(user, address_id)
    address = review.address
    state = _prepare_quote_pricing(lines, address.postal_code, now=now)
    address_snapshot = snapshot_address(address)
    fingerprint = _fingerprint(
        address_id=address.pk,
        destination_postal_code=address.postal_code,
        origin_postal_code=state["origin"].postal_code,
        address_snapshot=address_snapshot,
        origin_snapshot=state["origin_snapshot"],
        composition=state["composition"],
        subtotal=state["subtotal"],
        local_boxes=state["local_boxes"],
        packing_algorithm_version=state["packing_algorithm_version"],
        packing_settings_version=state["packing_settings_version"],
        quote_ttl_minutes=state["quote_ttl_minutes"],
        enabled_services=state["enabled_service_snapshot"],
    )
    return {
        **state,
        "user": user,
        "address": address,
        "address_snapshot": address_snapshot,
        "fingerprint": fingerprint,
    }


def _fetch_quote_options(state):
    payload = {
        "from": {"postal_code": state["origin"].postal_code},
        "to": {"postal_code": state["destination_postal_code"]},
        "volumes": state["payload_volumes"],
        "options": {"receipt": False, "own_hand": False},
        "services": ",".join(
            str(service.external_id)
            for service in state["enabled_services"]
        ),
    }
    raw_services = calculate_melhor_envio_shipping(payload)
    try:
        parsed_services = parse_shipping_quote_response(
            raw_services, expected_insurance=state["subtotal"]
        )
    except MelhorEnvioInvalidResponse:
        raise MelhorEnvioDomainError(
            "melhor_envio_invalid_response",
            "O Melhor Envio retornou uma resposta inválida.",
            status=502,
        ) from None
    enabled_by_id = {
        service.external_id: service
        for service in state["enabled_services"]
    }
    allowed = []
    for parsed in parsed_services:
        local = enabled_by_id.get(parsed.service_id)
        if local is None:
            continue
        if (
            parsed.company_id is not None
            and parsed.company_id != local.company.external_id
        ):
            continue
        allowed.append((parsed, local))
    if not allowed:
        raise ShippingConflict(
            "shipping_quote_no_options",
            "Nenhuma opção de frete está disponível para este endereço.",
        )
    allowed.sort(
        key=lambda pair: (
            pair[0].custom_price,
            pair[0].custom_delivery_time,
            pair[0].service_id,
        )
    )
    return allowed


def build_quote_candidate(user, address_id, lines, *, now=None):
    """Build and re-quote current state; provider call stays transaction-free."""
    ensure_melhor_envio_quote_scope()
    state = build_quote_state(user, address_id, lines, now=now)
    state["allowed"] = _fetch_quote_options(state)
    return state


def _snapshot_from_candidate_option(candidate, parsed, local):
    packages = [dict(item) for item in parsed.packages]
    return {
        "service": local,
        "service_id": local.pk,
        "service_external_id": parsed.service_id,
        "company_external_id": local.company.external_id,
        "service_name": sanitize_provider_text(local.name, 255)
        or "Serviço",
        "company_name": sanitize_provider_text(
            local.company.name, 255
        )
        or "Transportadora",
        "custom_price": parsed.custom_price,
        "original_price": parsed.original_price,
        "custom_delivery_time": parsed.custom_delivery_time,
        "original_delivery_time": parsed.original_delivery_time,
        "provider_packages": packages,
        "packages_link": build_packages_link(
            candidate["local_boxes"], packages, candidate["subtotal"]
        ),
    }


def candidate_option_snapshot(candidate, service_external_id):
    for parsed, local in candidate.get("allowed", ()):
        if parsed.service_id == service_external_id:
            return _snapshot_from_candidate_option(
                candidate, parsed, local
            )
    return None


def candidate_has_same_contract(candidate, quote, service_external_id):
    """Return (same, candidate_option_or_none) for an existing quote."""
    if (
        quote.fingerprint != candidate["fingerprint"]
        or quote.subtotal != candidate["subtotal"]
        or quote.composition != candidate["composition"]
        or quote.local_boxes != candidate["local_boxes"]
        or quote.packing_algorithm_version
        != candidate["packing_algorithm_version"]
        or quote.packing_settings_version
        != candidate["packing_settings_version"]
        or quote.destination_postal_code
        != candidate["address"].postal_code
        or quote.origin_postal_code != candidate["origin"].postal_code
    ):
        return False, candidate_option_snapshot(
            candidate, service_external_id
        )
    option = candidate_option_snapshot(candidate, service_external_id)
    if option is None:
        return False, None
    stored = quote.options.filter(
        service_external_id=service_external_id
    ).first()
    if stored is None:
        return False, option
    matches = (
        stored.service_id == option["service_id"]
        and stored.company_external_id == option["company_external_id"]
        and stored.service_name == option["service_name"]
        and stored.company_name == option["company_name"]
        and stored.custom_price == option["custom_price"]
        and stored.original_price == option["original_price"]
        and stored.custom_delivery_time == option["custom_delivery_time"]
        and stored.original_delivery_time
        == option["original_delivery_time"]
        and stored.provider_packages == option["provider_packages"]
        and stored.packages_link == option["packages_link"]
    )
    return matches, option


def persist_quote_candidate(candidate, *, now=None):
    created_at = now or _now()
    expires_at = created_at + timedelta(
        minutes=candidate["quote_ttl_minutes"]
    )
    with transaction.atomic():
        quote = ShippingQuote.objects.create(
            user=candidate["user"],
            address=candidate["address"],
            destination_postal_code=candidate["address"].postal_code,
            origin_postal_code=candidate["origin"].postal_code,
            composition=candidate["composition"],
            fingerprint=candidate["fingerprint"],
            subtotal=candidate["subtotal"],
            packing_algorithm_version=candidate["packing_algorithm_version"],
            packing_settings_version=candidate["packing_settings_version"],
            local_boxes=candidate["local_boxes"],
            created_at=created_at,
            expires_at=expires_at,
        )
        option_rows = []
        for parsed, local in candidate["allowed"]:
            option = _snapshot_from_candidate_option(
                candidate, parsed, local
            )
            option_rows.append(
                ShippingQuoteOption(
                    quote=quote,
                    service=local,
                    service_external_id=option["service_external_id"],
                    company_external_id=option["company_external_id"],
                    service_name=option["service_name"],
                    company_name=option["company_name"],
                    custom_price=option["custom_price"],
                    original_price=option["original_price"],
                    custom_delivery_time=option["custom_delivery_time"],
                    original_delivery_time=option["original_delivery_time"],
                    provider_packages=option["provider_packages"],
                    packages_link=option["packages_link"],
                    created_at=created_at,
                )
            )
        ShippingQuoteOption.objects.bulk_create(option_rows)
    return quote


def create_shipping_quote(user, data):
    address_id, lines = parse_quote_payload(data)
    candidate = build_quote_candidate(
        user, address_id, lines, now=_now()
    )
    return persist_quote_candidate(candidate)


def create_shipping_estimate(data):
    postal_code, lines = parse_estimate_payload(data)
    ensure_melhor_envio_quote_scope()
    state = _prepare_quote_pricing(lines, postal_code, now=_now())
    allowed = _fetch_quote_options(state)
    options = []
    for parsed, local in allowed:
        total = (state["subtotal"] + parsed.custom_price).quantize(
            Decimal("0.01")
        )
        options.append(
            {
                "service_id": parsed.service_id,
                "company_name": sanitize_provider_text(
                    local.company.name, 255
                ) or "Transportadora",
                "service_name": sanitize_provider_text(
                    local.name, 255
                ) or "Serviço",
                "custom_price": parsed.custom_price,
                "custom_delivery_time": parsed.custom_delivery_time,
                "total_estimated": total,
            }
        )
    return {
        "postal_code": postal_code,
        "subtotal": state["subtotal"],
        "options": options,
    }


def quote_items_payload(quote):
    """Reconstruct the canonical client items stored in a quote composition."""
    if not isinstance(quote.composition, list) or not quote.composition:
        raise ValueError("Invalid quote composition.")
    items = []
    for line in quote.composition:
        if not isinstance(line, dict):
            raise ValueError("Invalid quote line.")
        kind = line.get("kind")
        item = {
            "listing_id": line.get("listing_id"),
            "kind": kind,
            "quantity": line.get("quantity"),
            "options": [],
        }
        if kind == "single":
            item["variant_id"] = line.get("variant_id")
        elif kind != "kit":
            raise ValueError("Invalid quote kind.")
        for option in line.get("options", []):
            if not isinstance(option, dict):
                raise ValueError("Invalid quote option.")
            if option.get("kind") == "single_choice":
                item["options"].append(
                    {
                        "option_id": option.get("option_id"),
                        "choice_id": option.get("choice_id"),
                    }
                )
            elif option.get("kind") == "free_text":
                item["options"].append(
                    {
                        "option_id": option.get("option_id"),
                        "text": option.get("text"),
                    }
                )
            else:
                raise ValueError("Invalid quote option kind.")
        items.append(item)
    return items

def get_owned_quote(user, quote_id):
    if isinstance(quote_id, str):
        try:
            quote_id = uuid.UUID(quote_id)
        except (ValueError, TypeError, AttributeError):
            return None
    return ShippingQuote.objects.filter(pk=quote_id, user_id=user.pk).first()


def quote_is_expired(quote, now=None):
    return quote.expires_at <= (now or _now())


def serialize_quote_public(quote):
    options = []
    for option in quote.options.all():
        total = (quote.subtotal + option.custom_price).quantize(
            Decimal("0.01")
        )
        options.append(
            {
                "service_id": option.service_external_id,
                "company_name": sanitize_provider_text(
                    option.company_name, 255
                ) or "",
                "service_name": sanitize_provider_text(
                    option.service_name, 255
                ) or "",
                "custom_price": format(option.custom_price, ".2f"),
                "custom_delivery_time": option.custom_delivery_time,
                "total_estimated": format(total, ".2f"),
            }
        )
    return {
        "quote_id": str(quote.pk),
        "expires_at": quote.expires_at.isoformat(),
        "subtotal": format(quote.subtotal, ".2f"),
        "options": options,
    }


def serialize_estimate_public(estimate):
    return {
        "postal_code": estimate["postal_code"],
        "subtotal": format(estimate["subtotal"], ".2f"),
        "options": [
            {
                "service_id": option["service_id"],
                "company_name": sanitize_provider_text(
                    option["company_name"], 255
                ) or "",
                "service_name": sanitize_provider_text(
                    option["service_name"], 255
                ) or "",
                "custom_price": format(option["custom_price"], ".2f"),
                "custom_delivery_time": option["custom_delivery_time"],
                "total_estimated": format(
                    option["total_estimated"], ".2f"
                ),
            }
            for option in estimate["options"]
        ],
    }
