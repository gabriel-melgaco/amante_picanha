from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django.utils.text import slugify

from categories.selectors import category_node
from products.images import (
    ImageNotFound,
    StorageUnavailable,
    open_image,
)
from products.models import Product, Variant
from products.services import ProductValidationError, normalize_base_price
from shipping.physical import (
    PHYSICAL_FIELDS,
    PhysicalProfileValidation,
    normalize_physical_profile,
    serialize_physical_profile,
)

from .models import Listing, ListingKitItem, ListingOperation
from .services import (
    MAX_SORT_ORDER,
    ListingConflict,
    ListingNotFound,
    ListingValidationError,
    _boolean,
    _canonical_moment,
    _expected_version,
    _finish_operation,
    _hash_intent,
    _moment,
    _nonnegative_int,
    _operation_id,
    _positive_id,
    _record_operation,
    _text,
    _window,
)

KIT_CREATE_FIELDS = frozenset(
    {
        "kind",
        "title",
        "description",
        "category",
        "price",
        "items",
        "starts_at",
        "ends_at",
        "featured",
        "sort_order",
        "operation_id",
        *PHYSICAL_FIELDS,
    }
)
KIT_UPDATE_FIELDS = KIT_CREATE_FIELDS - {"kind", "operation_id"}
KIT_ITEM_FIELDS = frozenset({"variant", "quantity", "sort_order"})
MAX_KIT_ITEMS = 200
MAX_TITLE = 120
MAX_DESCRIPTION = 2000
_PHYSICAL_ATTRS = {
    "shipping_weight_kg": "weight_kg",
    "shipping_length_cm": "length_cm",
    "shipping_width_cm": "width_cm",
    "shipping_height_cm": "height_cm",
}


def _normalize_kit_physical(payload):
    try:
        return normalize_physical_profile(payload, partial=True)
    except PhysicalProfileValidation as exc:
        raise ListingValidationError(exc.fields) from exc


def _physical_create_payload(values):
    return {field: values.get(field) for field in PHYSICAL_FIELDS}


def _lock_advisory_operation(operation):
    if operation is None:
        return
    if connection.vendor == "postgresql":
        # Serialize receipts for the same operation id across kit writers.
        key = int.from_bytes(operation.bytes[:8], "big", signed=True)
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])
        return
    # shortcut: advisory receipt lock only on PostgreSQL; prod/CI use it.
    list(
        ListingOperation.objects.select_for_update()
        .filter(operation_id=operation)
        .values_list("pk", flat=True)
    )


def _kit_price(value):
    if value is None:
        raise ListingValidationError(
            {"price": ["Este campo é obrigatório."]}
        )
    try:
        return normalize_base_price(value)
    except ProductValidationError as exc:
        messages = [
            message.replace("preço-base", "preço").replace(
                "Preço-base", "Preço"
            )
            for message in exc.fields.get("base_price", ["Preço inválido."])
        ]
        raise ListingValidationError({"price": messages}) from exc


def _kit_quantity(value):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= 2**31 - 1
    ):
        raise ListingValidationError(
            {"items": ["Informe uma quantidade inteira positiva."]}
        )
    return value


def _canonical_kit_items(payload):
    if payload is None:
        payload = []
    if not isinstance(payload, list):
        raise ListingValidationError(
            {"items": ["Envie os itens como lista."]}
        )
    if len(payload) > MAX_KIT_ITEMS:
        raise ListingValidationError(
            {"items": [f"Informe no máximo {MAX_KIT_ITEMS} itens."]}
        )
    entries = []
    seen_variants = set()
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ListingValidationError(
                {"items": ["Cada item deve ser um objeto."]}
            )
        if set(item) - KIT_ITEM_FIELDS:
            raise ListingValidationError(
                {"items": ["Campo desconhecido no item."]}
            )
        variant_id = item.get("variant")
        if (
            not isinstance(variant_id, int)
            or isinstance(variant_id, bool)
            or not 1 <= variant_id <= 2**63 - 1
        ):
            raise ListingValidationError(
                {"items": ["ID de variante inválido."]}
            )
        if variant_id in seen_variants:
            raise ListingValidationError(
                {"items": ["SKU repetido na composição do kit."]}
            )
        seen_variants.add(variant_id)
        quantity = _kit_quantity(item.get("quantity"))
        sort_order = item.get("sort_order", index)
        if (
            not isinstance(sort_order, int)
            or isinstance(sort_order, bool)
            or not 0 <= sort_order <= MAX_SORT_ORDER
        ):
            raise ListingValidationError(
                {"items": ["Ordem de item inválida."]}
            )
        entries.append(
            {
                "variant_id": variant_id,
                "quantity": quantity,
                "sort_order": sort_order,
            }
        )
    return entries


def _validate_kit_category(category_id):
    node = category_node(category_id)
    if node is None:
        raise ListingValidationError(
            {"category": ["Categoria não encontrada."]}
        )
    if not node.effective_active:
        raise ListingValidationError(
            {"category": ["Escolha uma categoria disponível."]}
        )
    return node.category


def _lock_kit_components(entries):
    """Lock referenced products then variants in deterministic order.

    products.services.update_variant() takes Product then Variant, so this
    order keeps future kit/component operations from deadlocking with it.
    """
    variant_ids = sorted({entry["variant_id"] for entry in entries})
    if not variant_ids:
        return {}
    rows = list(
        Variant.objects.filter(pk__in=variant_ids).values_list(
            "pk", "product_id"
        )
    )
    product_by_variant = dict(rows)
    if len(product_by_variant) != len(variant_ids):
        raise ListingValidationError(
            {"items": ["Variante não encontrada."]}
        )
    product_ids = sorted(set(product_by_variant.values()))
    locked_products = set(
        Product.objects.select_for_update()
        .filter(pk__in=product_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if locked_products != set(product_ids):
        raise ListingValidationError(
            {"items": ["Variante não encontrada."]}
        )
    variants = list(
        Variant.objects.select_for_update()
        .filter(pk__in=variant_ids)
        .order_by("pk")
    )
    if len(variants) != len(variant_ids):
        raise ListingValidationError(
            {"items": ["Variante não encontrada."]}
        )
    return {variant.pk: variant for variant in variants}


def _operation_conflict():
    return ListingConflict(
        "operation_conflict",
        "Esta operação já foi usada com outra intenção.",
    )


def _ensure_kit_receipt_matches(
    receipt, *, action, signature, listing_id=None
):
    if (
        receipt.action != action
        or receipt.listing.kind != Listing.Kind.KIT
        or (
            listing_id is not None
            and receipt.listing_id != listing_id
        )
        or receipt.intent_signature is None
        or receipt.intent_signature != signature
    ):
        raise _operation_conflict()


def _create_kit_with_slug(title, operation_id, **values):
    base = slugify(title)[:140] or "kit"
    suffix = 1
    while True:
        candidate = base if suffix == 1 else f"{base}-{suffix}"[:160]
        try:
            with transaction.atomic():
                return Listing.objects.create(
                    kind=Listing.Kind.KIT,
                    product=None,
                    slug=candidate,
                    operation_id=operation_id,
                    **values,
                )
        except IntegrityError:
            if not Listing.objects.filter(slug=candidate).exists():
                raise
            suffix += 1
            if suffix > 1000:
                raise


def normalize_kit_create_intent(
    *,
    title,
    description="",
    category_id,
    price,
    items=None,
    starts_at=None,
    ends_at=None,
    featured=False,
    sort_order=0,
    shipping_weight_kg=None,
    shipping_length_cm=None,
    shipping_width_cm=None,
    shipping_height_cm=None,
):
    title = _text(title, "title", maximum=MAX_TITLE, required=True)
    description = _text(
        description,
        "description",
        maximum=MAX_DESCRIPTION,
        required=False,
    )
    category_id = _positive_id(category_id, "category")
    price = _kit_price(price)
    starts = _moment(starts_at, "starts_at")
    ends = _moment(ends_at, "ends_at")
    _window(starts, ends)
    featured = _boolean(featured, "featured")
    sort_order = _nonnegative_int(sort_order, "sort_order")
    cleaned_items = _canonical_kit_items(items)
    physical = _normalize_kit_physical(
        _physical_create_payload(
            {
                "shipping_weight_kg": shipping_weight_kg,
                "shipping_length_cm": shipping_length_cm,
                "shipping_width_cm": shipping_width_cm,
                "shipping_height_cm": shipping_height_cm,
            }
        )
    )
    physical_canonical = serialize_physical_profile(physical)
    signature = _hash_intent(
        {
            "action": "create",
            "kind": Listing.Kind.KIT,
            "target": {"kind": Listing.Kind.KIT},
            "payload": {
                "title": title,
                "description": description,
                "category_id": category_id,
                "price": format(price, ".2f"),
                "items": cleaned_items,
                "starts_at": _canonical_moment(starts),
                "ends_at": _canonical_moment(ends),
                "featured": featured,
                "sort_order": sort_order,
                **physical_canonical,
            },
        }
    )
    return {
        "title": title,
        "description": description,
        "category_id": category_id,
        "price": price,
        "starts": starts,
        "ends": ends,
        "featured": featured,
        "sort_order": sort_order,
        "cleaned_items": cleaned_items,
        "physical": physical,
        "signature": signature,
    }


def create_kit_draft(
    *,
    title,
    description="",
    category_id,
    price,
    items=None,
    starts_at=None,
    ends_at=None,
    featured=False,
    sort_order=0,
    operation_id=None,
    shipping_weight_kg=None,
    shipping_length_cm=None,
    shipping_width_cm=None,
    shipping_height_cm=None,
):
    normalized = normalize_kit_create_intent(
        title=title,
        description=description,
        category_id=category_id,
        price=price,
        items=items,
        starts_at=starts_at,
        ends_at=ends_at,
        featured=featured,
        sort_order=sort_order,
        shipping_weight_kg=shipping_weight_kg,
        shipping_length_cm=shipping_length_cm,
        shipping_width_cm=shipping_width_cm,
        shipping_height_cm=shipping_height_cm,
    )
    operation = _operation_id(operation_id)
    title = normalized["title"]
    description = normalized["description"]
    category_id = normalized["category_id"]
    price = normalized["price"]
    starts = normalized["starts"]
    ends = normalized["ends"]
    featured = normalized["featured"]
    sort_order = normalized["sort_order"]
    cleaned_items = normalized["cleaned_items"]
    physical = normalized["physical"]
    signature = normalized["signature"]

    with transaction.atomic():
        if operation is not None:
            _lock_advisory_operation(operation)
            receipt = (
                ListingOperation.objects.filter(operation_id=operation)
                .select_related("listing")
                .first()
            )
            if receipt is not None:
                _ensure_kit_receipt_matches(
                    receipt, action="create", signature=signature
                )
                return receipt.listing
        _validate_kit_category(category_id)
        _lock_kit_components(cleaned_items)
        physical_values = {
            field: getattr(physical, attribute)
            for field, attribute in _PHYSICAL_ATTRS.items()
        }
        listing = _create_kit_with_slug(
            title,
            operation,
            kit_title=title,
            kit_description=description,
            kit_category_id=category_id,
            kit_price=price,
            starts_at=starts,
            ends_at=ends,
            featured=featured,
            sort_order=sort_order,
            shipping_weight_kg=physical_values["shipping_weight_kg"],
            shipping_length_cm=physical_values["shipping_length_cm"],
            shipping_width_cm=physical_values["shipping_width_cm"],
            shipping_height_cm=physical_values["shipping_height_cm"],
            shipping_profile_updated_at=(
                timezone.now()
                if any(value is not None for value in physical_values.values())
                else None
            ),
        )
        ListingKitItem.objects.bulk_create(
            [
                ListingKitItem(
                    listing=listing,
                    variant_id=entry["variant_id"],
                    quantity=entry["quantity"],
                    sort_order=entry["sort_order"],
                )
                for entry in cleaned_items
            ]
        )
        _record_operation(
            listing,
            "create",
            operation,
            resulting_version=None,
            intent_signature=signature,
        )
        return listing


def normalize_kit_update_intent(listing_id, changes, expected_version):
    if not isinstance(changes, dict):
        raise ListingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(changes) - KIT_UPDATE_FIELDS:
        raise ListingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise ListingValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )
    expected = _expected_version(expected_version)
    listing_target = _positive_id(listing_id, "listing_id")

    canonical = {}
    cleaned_items = None
    parsed_starts = None
    parsed_ends = None
    physical = None
    physical_fields = [field for field in PHYSICAL_FIELDS if field in changes]
    if physical_fields:
        physical = _normalize_kit_physical(
            {field: changes[field] for field in physical_fields}
        )
        serialized_physical = serialize_physical_profile(physical)
        for field in physical_fields:
            canonical[field] = serialized_physical[field]
    if "title" in changes:
        canonical["title"] = _text(
            changes["title"],
            "title",
            maximum=MAX_TITLE,
            required=True,
        )
    if "description" in changes:
        canonical["description"] = _text(
            changes["description"],
            "description",
            maximum=MAX_DESCRIPTION,
            required=False,
        )
    if "category" in changes:
        category_id = _positive_id(changes["category"], "category")
        canonical["category_id"] = category_id
    if "price" in changes:
        parsed_price = _kit_price(changes["price"])
        canonical["price"] = format(parsed_price, ".2f")
    if "items" in changes:
        cleaned_items = _canonical_kit_items(changes["items"])
        canonical["items"] = cleaned_items
    if "starts_at" in changes:
        parsed_starts = _moment(changes["starts_at"], "starts_at")
        canonical["starts_at"] = _canonical_moment(parsed_starts)
    if "ends_at" in changes:
        parsed_ends = _moment(changes["ends_at"], "ends_at")
        canonical["ends_at"] = _canonical_moment(parsed_ends)
    if "featured" in changes:
        canonical["featured"] = _boolean(
            changes["featured"], "featured"
        )
    if "sort_order" in changes:
        canonical["sort_order"] = _nonnegative_int(
            changes["sort_order"], "sort_order"
        )
    if "starts_at" in changes and "ends_at" in changes:
        _window(parsed_starts, parsed_ends)

    signature = _hash_intent(
        {
            "action": "update",
            "kind": Listing.Kind.KIT,
            "target": {"listing_id": listing_target},
            "base_version": expected,
            "payload": canonical,
        }
    )
    return {
        "listing_target": listing_target,
        "expected": expected,
        "canonical": canonical,
        "cleaned_items": cleaned_items,
        "parsed_starts": parsed_starts,
        "parsed_ends": parsed_ends,
        "physical": physical,
        "physical_fields": physical_fields,
        "signature": signature,
    }


def update_kit_draft(
    listing_id,
    changes,
    expected_version,
    *,
    operation_id=None,
):
    normalized = normalize_kit_update_intent(
        listing_id, changes, expected_version
    )
    operation = _operation_id(operation_id)
    listing_target = normalized["listing_target"]
    expected = normalized["expected"]
    canonical = normalized["canonical"]
    cleaned_items = normalized["cleaned_items"]
    parsed_starts = normalized["parsed_starts"]
    parsed_ends = normalized["parsed_ends"]
    physical = normalized["physical"]
    physical_fields = normalized["physical_fields"]
    signature = normalized["signature"]

    with transaction.atomic():
        if operation is not None:
            _lock_advisory_operation(operation)
            receipt = (
                ListingOperation.objects.filter(operation_id=operation)
                .select_related("listing")
                .first()
            )
            if receipt is not None:
                _ensure_kit_receipt_matches(
                    receipt,
                    action="update",
                    signature=signature,
                    listing_id=listing_target,
                )
                return receipt.listing
        if "category" in changes:
            _validate_kit_category(canonical["category_id"])
        if cleaned_items is not None:
            _lock_kit_components(cleaned_items)
        listing = (
            Listing.objects.select_for_update()
            .filter(pk=listing_id, kind=Listing.Kind.KIT)
            .first()
        )
        if listing is None:
            raise ListingNotFound("listing not found")
        if listing.state != Listing.State.DRAFT:
            raise ListingConflict(
                "listing_not_editable",
                "Somente rascunhos podem ser editados.",
            )
        if expected != listing.version:
            raise ListingConflict(
                "listing_version_conflict",
                "O anúncio mudou em outra sessão. Recarregue antes de salvar.",
            )

        starts = (
            parsed_starts
            if "starts_at" in changes
            else listing.starts_at
        )
        ends = (
            parsed_ends if "ends_at" in changes else listing.ends_at
        )
        _window(starts, ends)

        if cleaned_items is not None:
            ListingKitItem.objects.filter(listing=listing).delete()
            ListingKitItem.objects.bulk_create(
                [
                    ListingKitItem(
                        listing=listing,
                        variant_id=entry["variant_id"],
                        quantity=entry["quantity"],
                        sort_order=entry["sort_order"],
                    )
                    for entry in cleaned_items
                ]
            )
        if "title" in changes:
            listing.kit_title = canonical["title"]
        if "description" in changes:
            listing.kit_description = canonical["description"]
        if "category" in changes:
            listing.kit_category_id = canonical["category_id"]
        if "price" in changes:
            listing.kit_price = _kit_price(canonical["price"])
        listing.starts_at = starts
        listing.ends_at = ends
        if "featured" in changes:
            listing.featured = canonical["featured"]
        if "sort_order" in changes:
            listing.sort_order = canonical["sort_order"]
        if physical_fields:
            for field in physical_fields:
                setattr(
                    listing,
                    field,
                    getattr(physical, _PHYSICAL_ATTRS[field]),
                )
            listing.shipping_profile_updated_at = timezone.now()
        listing.version += 1
        listing.save()
        _record_operation(
            listing,
            "update",
            operation,
            resulting_version=listing.version,
            intent_signature=signature,
        )
        return listing


def _required_kit_operation(operation_id):
    if operation_id is None:
        raise ListingValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    operation = _operation_id(
        operation_id if isinstance(operation_id, str) else str(operation_id)
    )
    if operation is None:
        raise ListingValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    return operation


def _confirmed_kit_receipt(
    operation_id, *, action, signature, listing_id=None
):
    operation = _required_kit_operation(operation_id)
    receipt = (
        ListingOperation.objects.select_related("listing")
        .filter(operation_id=operation)
        .first()
    )
    if receipt is None:
        return None
    if (
        receipt.listing.kind != Listing.Kind.KIT
        or receipt.action != action
        or (listing_id is not None and receipt.listing_id != listing_id)
        or receipt.intent_signature is None
        or receipt.intent_signature != signature
    ):
        raise _operation_conflict()
    return receipt


def confirm_kit_create_operation(
    operation_id,
    *,
    title,
    description="",
    category_id,
    price,
    items=None,
    starts_at=None,
    ends_at=None,
    featured=False,
    sort_order=0,
    shipping_weight_kg=None,
    shipping_length_cm=None,
    shipping_width_cm=None,
    shipping_height_cm=None,
):
    normalized = normalize_kit_create_intent(
        title=title,
        description=description,
        category_id=category_id,
        price=price,
        items=items,
        starts_at=starts_at,
        ends_at=ends_at,
        featured=featured,
        sort_order=sort_order,
        shipping_weight_kg=shipping_weight_kg,
        shipping_length_cm=shipping_length_cm,
        shipping_width_cm=shipping_width_cm,
        shipping_height_cm=shipping_height_cm,
    )
    return _confirmed_kit_receipt(
        operation_id,
        action="create",
        signature=normalized["signature"],
    )


def confirm_kit_update_operation(
    listing_id, operation_id, changes, expected_version
):
    normalized = normalize_kit_update_intent(
        listing_id, changes, expected_version
    )
    return _confirmed_kit_receipt(
        operation_id,
        action="update",
        signature=normalized["signature"],
        listing_id=normalized["listing_target"],
    )


KIT_ACTIONS = frozenset({"publish", "pause", "resume", "republish", "end"})


def _kit_action_signature(action, listing_id):
    return _hash_intent(
        {
            "action": action,
            "kind": Listing.Kind.KIT,
            "target": {"listing_id": listing_id},
        }
    )


def confirm_kit_action_operation(listing_id, action, operation_id):
    if action not in KIT_ACTIONS:
        raise ListingValidationError(
            {"action": ["Ação inválida para kit."]}
        )
    listing_target = _positive_id(listing_id, "listing_id")
    return _confirmed_kit_receipt(
        operation_id,
        action=action,
        signature=_kit_action_signature(action, listing_target),
        listing_id=listing_target,
    )


def _lock_kit(listing_id):
    listing = (
        Listing.objects.select_for_update()
        .filter(pk=listing_id, kind=Listing.Kind.KIT)
        .first()
    )
    if listing is None:
        raise ListingNotFound("listing not found")
    return listing


def _kit_action_receipt(listing, action, operation_id, signature):
    operation = _operation_id(operation_id)
    if operation is None:
        return None, None
    existing = (
        ListingOperation.objects.filter(operation_id=operation)
        .select_related("listing")
        .first()
    )
    if existing is not None:
        _ensure_kit_receipt_matches(
            existing,
            action=action,
            signature=signature,
            listing_id=listing.pk,
        )
        return existing.listing, None
    return None, operation


def _kit_public_eligible(listing):
    from .selectors import is_publicly_eligible

    return is_publicly_eligible(listing)


def _kit_exposure_due(listing, now):
    if listing.state not in (
        Listing.State.SCHEDULED,
        Listing.State.PUBLISHED,
    ):
        return False
    if listing.starts_at is None or listing.starts_at > now:
        return False
    if listing.ends_at is not None and listing.ends_at <= now:
        return False
    return _kit_public_eligible(listing)


def _mark_kit_exposed(listing, now):
    if listing.exposed_at is None:
        listing.exposed_at = now


def publish_kit(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    listing_target = _positive_id(listing_id, "listing_id")
    signature = _kit_action_signature("publish", listing_target)
    with transaction.atomic():
        listing = _lock_kit(listing_target)
        replay, operation = _kit_action_receipt(
            listing, "publish", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state != Listing.State.DRAFT:
            raise ListingConflict(
                "listing_state_conflict",
                "Somente rascunhos podem ser publicados.",
            )
        if listing.starts_at is None:
            listing.starts_at = now
        if listing.ends_at is not None and listing.ends_at <= now:
            raise ListingConflict(
                "listing_window_ended",
                "A janela deste kit já terminou.",
            )
        _window(listing.starts_at, listing.ends_at)
        ensure_kit_publishable(listing)
        listing.state = (
            Listing.State.SCHEDULED
            if listing.starts_at > now
            else Listing.State.PUBLISHED
        )
        if listing.published_at is None:
            listing.published_at = now
        if listing.state == Listing.State.PUBLISHED:
            _mark_kit_exposed(listing, now)
        return _finish_operation(
            listing,
            "publish",
            operation,
            fields=[
                "state",
                "starts_at",
                "published_at",
                "exposed_at",
            ],
            intent_signature=signature,
        )


def pause_kit(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    listing_target = _positive_id(listing_id, "listing_id")
    signature = _kit_action_signature("pause", listing_target)
    with transaction.atomic():
        listing = _lock_kit(listing_target)
        replay, operation = _kit_action_receipt(
            listing, "pause", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state not in (
            Listing.State.SCHEDULED,
            Listing.State.PUBLISHED,
        ):
            raise ListingConflict(
                "listing_state_conflict",
                "Somente kits ativos podem ser pausados.",
            )
        if listing.ends_at is not None and listing.ends_at <= now:
            raise ListingConflict(
                "listing_window_ended",
                "A janela deste kit já terminou.",
            )
        if _kit_exposure_due(listing, now):
            _mark_kit_exposed(listing, now)
        listing.state = Listing.State.PAUSED
        return _finish_operation(
            listing,
            "pause",
            operation,
            fields=["state", "exposed_at"],
            intent_signature=signature,
        )


def resume_kit(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    listing_target = _positive_id(listing_id, "listing_id")
    signature = _kit_action_signature("resume", listing_target)
    with transaction.atomic():
        listing = _lock_kit(listing_target)
        replay, operation = _kit_action_receipt(
            listing, "resume", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state != Listing.State.PAUSED:
            raise ListingConflict(
                "listing_state_conflict",
                "Somente kits pausados podem ser retomados.",
            )
        if listing.starts_at is None:
            raise ListingValidationError(
                {"starts_at": ["Defina o início antes de retomar."]}
            )
        if listing.ends_at is not None and listing.ends_at <= now:
            raise ListingConflict(
                "listing_window_ended",
                "A janela deste kit já terminou.",
            )
        ensure_kit_publishable(listing)
        listing.state = (
            Listing.State.SCHEDULED
            if listing.starts_at > now
            else Listing.State.PUBLISHED
        )
        if listing.state == Listing.State.PUBLISHED:
            _mark_kit_exposed(listing, now)
        return _finish_operation(
            listing,
            "resume",
            operation,
            fields=["state", "exposed_at"],
            intent_signature=signature,
        )


def republish_kit(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    listing_target = _positive_id(listing_id, "listing_id")
    signature = _kit_action_signature("republish", listing_target)
    with transaction.atomic():
        listing = _lock_kit(listing_target)
        replay, operation = _kit_action_receipt(
            listing, "republish", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state != Listing.State.ENDED:
            raise ListingConflict(
                "listing_state_conflict",
                "Somente kits encerrados podem ser publicados novamente.",
            )
        starts = listing.starts_at
        ends = listing.ends_at
        if ends is not None and ends <= now:
            starts = now
            ends = None
        if starts is None:
            starts = now
        _window(starts, ends)
        ensure_kit_publishable(listing)
        listing.starts_at = starts
        listing.ends_at = ends
        listing.state = (
            Listing.State.SCHEDULED
            if starts > now
            else Listing.State.PUBLISHED
        )
        if listing.published_at is None:
            listing.published_at = now
        if listing.state == Listing.State.PUBLISHED:
            _mark_kit_exposed(listing, now)
        return _finish_operation(
            listing,
            "republish",
            operation,
            fields=[
                "state",
                "starts_at",
                "ends_at",
                "published_at",
                "exposed_at",
            ],
            intent_signature=signature,
        )


def end_kit(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    listing_target = _positive_id(listing_id, "listing_id")
    signature = _kit_action_signature("end", listing_target)
    with transaction.atomic():
        listing = _lock_kit(listing_target)
        replay, operation = _kit_action_receipt(
            listing, "end", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state == Listing.State.ENDED:
            raise ListingConflict(
                "listing_state_conflict", "O kit já está encerrado."
            )
        if listing.state == Listing.State.DRAFT:
            raise ListingConflict(
                "listing_state_conflict",
                "Rascunho não pode ser encerrado: ele nunca foi público.",
            )
        if _kit_exposure_due(listing, now):
            _mark_kit_exposed(listing, now)
        listing.state = Listing.State.ENDED
        return _finish_operation(
            listing,
            "end",
            operation,
            fields=["state", "exposed_at"],
            intent_signature=signature,
        )


def ensure_kit_publishable(listing):
    """Validate a kit's composition, photo and window for publication."""
    if listing.kind != Listing.Kind.KIT:
        raise ListingValidationError(
            {"kind": ["O anúncio não é um kit."]}
        )
    items = list(
        listing.kit_items.select_related(
            "variant", "variant__product"
        ).order_by("sort_order", "pk")
    )
    distinct = {item.variant_id for item in items}
    if len(items) < 2 or len(distinct) < 2:
        raise ListingValidationError(
            {"items": ["Selecione ao menos duas variantes distintas."]}
        )
    if listing.kit_price is None or listing.kit_price <= 0:
        raise ListingValidationError(
            {"price": ["O preço do kit deve ser maior que zero."]}
        )
    node = (
        category_node(listing.kit_category_id)
        if listing.kit_category_id is not None
        else None
    )
    if node is None or not node.effective_active:
        raise ListingValidationError(
            {"category": ["Categoria indisponível."]}
        )
    _window(listing.starts_at, listing.ends_at)
    if listing.image_id is None or listing.image.kit_id != listing.pk:
        raise ListingValidationError(
            {"image": ["Envie uma foto do kit antes de publicar."]}
        )
    try:
        handle = open_image(listing.image.storage_key)
    except (ImageNotFound, StorageUnavailable):
        raise ListingValidationError(
            {"image": ["A foto do kit precisa estar disponível e legível."]}
        )
    try:
        handle.close()
    except Exception:
        pass
    for item in items:
        variant = item.variant
        product = variant.product
        product_node = category_node(product.category_id)
        if (
            not variant.is_active
            or variant.base_price is None
            or variant.base_price <= 0
            or not product.is_active
            or product_node is None
            or not product_node.effective_active
        ):
            raise ListingValidationError(
                {
                    "items": [
                        "Todos os componentes precisam estar ativos e com preço-base."
                    ]
                }
            )
    return None
