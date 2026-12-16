import hashlib
import json
import uuid
from datetime import datetime, timezone as dt_timezone
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify

from categories.selectors import category_node
from products.models import Product, Variant
from products.services import ProductValidationError, normalize_base_price

from .models import (
    Listing,
    ListingOperation,
    ListingOption,
    ListingOptionChoice,
    ListingVariant,
)

MAX_VARIANTS = 200
MAX_OPTIONS = 20
MAX_CHOICES = 50
MAX_SORT_ORDER = 2**31 - 1
MAX_INT = 2**31 - 1
PERCENT = Decimal("100")

LISTING_CREATE_FIELDS = frozenset(
    {
        "product",
        "variants",
        "options",
        "starts_at",
        "ends_at",
        "featured",
        "sort_order",
    }
)
LISTING_UPDATE_FIELDS = LISTING_CREATE_FIELDS - {"product"}
VARIANT_FIELDS = frozenset(
    {"variant", "offer_price", "commercial_limit", "sort_order"}
)
OPTION_FIELDS = frozenset(
    {"name", "kind", "required", "max_length", "sort_order", "choices"}
)
FREE_TEXT_MAX = 500
FREE_TEXT_DEFAULT = 120
CHOICE_FIELDS = frozenset({"label", "sort_order"})

# A paused campaign still owns its window: it may resume inside it.
OCCUPYING_STATES = (
    Listing.State.SCHEDULED,
    Listing.State.PUBLISHED,
    Listing.State.PAUSED,
)


class ListingError(Exception):
    """Base class for listing domain refusals."""


class ListingValidationError(ListingError):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid listing data.")


class ListingNotFound(ListingError):
    pass


class ListingConflict(ListingError):
    def __init__(self, code, detail):
        self.code = code
        self.detail = detail
        super().__init__(detail)


def _positive_id(value, field):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= 2**63 - 1
    ):
        raise ListingValidationError({field: ["ID inválido."]})
    return value


def _boolean(value, field):
    if not isinstance(value, bool):
        raise ListingValidationError(
            {field: ["Deve ser verdadeiro ou falso."]}
        )
    return value


def _nonnegative_int(value, field):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= MAX_SORT_ORDER
    ):
        raise ListingValidationError(
            {field: ["Deve ser um inteiro não negativo."]}
        )
    return value


def _commercial_limit(value):
    if value is None:
        return None
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= MAX_INT
    ):
        raise ListingValidationError(
            {"commercial_limit": ["Informe um inteiro positivo ou nulo."]}
        )
    return value


def _operation_id(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ListingValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise ListingValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    if parsed.version not in (1, 3, 4, 5, 6, 7):
        raise ListingValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    return parsed


def _expected_version(value):
    if (
        value is None
        or isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
    ):
        raise ListingValidationError(
            {"expected_version": ["Informe uma versão válida do anúncio."]}
        )
    return value


def _text(value, field, *, maximum, required=True):
    if not isinstance(value, str):
        raise ListingValidationError({field: ["Deve ser um texto."]})
    if "\x00" in value:
        raise ListingValidationError({field: ["Texto inválido."]})
    value = value.strip()
    if required and not value:
        raise ListingValidationError({field: ["Este campo é obrigatório."]})
    if len(value) > maximum:
        raise ListingValidationError({field: ["Texto muito longo."]})
    return value


def _moment(value, field):
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        if "\x00" in value:
            raise ListingValidationError({field: ["Data inválida."]})
        parsed = parse_datetime(value.strip())
        if parsed is None:
            raise ListingValidationError(
                {field: ["Use uma data e hora ISO 8601."]}
            )
    else:
        raise ListingValidationError(
            {field: ["Use uma data e hora ISO 8601."]}
        )
    if timezone.is_naive(parsed):
        raise ListingValidationError(
            {field: ["Informe a data e hora com fuso horário."]}
        )
    return parsed


def _window(starts_at, ends_at):
    if starts_at is not None and ends_at is not None and ends_at <= starts_at:
        raise ListingValidationError(
            {"ends_at": ["O encerramento deve ser depois do início."]}
        )


def _parse_offer(value):
    if value is None:
        return None
    try:
        return normalize_base_price(value)
    except ProductValidationError as exc:
        raise ListingValidationError(
            {"offer_price": exc.fields.get("base_price", ["Oferta inválida."])}
        ) from exc


def _offer_price(value, base_price):
    parsed = _parse_offer(value)
    if parsed is None:
        return None
    if base_price is None:
        raise ListingValidationError(
            {
                "offer_price": [
                    "A variante precisa de preço-base para receber uma oferta."
                ]
            }
        )
    if parsed >= base_price:
        raise ListingValidationError(
            {"offer_price": ["A oferta deve ser menor que o preço-base."]}
        )
    return parsed


def _canonical_moment(value):
    parsed = value if isinstance(value, datetime) else _moment(value, "starts_at")
    if parsed is None:
        return None
    if timezone.is_aware(parsed):
        parsed = parsed.astimezone(dt_timezone.utc)
    return parsed.isoformat()


def _hash_intent(payload):
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _action_intent_signature(action, listing_id):
    return _hash_intent(
        {"action": action, "target": {"listing_id": listing_id}}
    )


def effective_pricing(base_price, offer_price):
    """Return (base, usable_offer, effective, discount_percent).

    An offer that is no longer below the base (possible only in historical
    data, since active listings are guarded) is not presented as a discount.
    """
    offer = offer_price
    if base_price is not None and offer is not None and offer >= base_price:
        offer = None
    if base_price is None:
        return base_price, offer, offer, None
    effective = offer if offer is not None else base_price
    percent = None
    if offer is not None:
        percent = (
            (base_price - offer) * PERCENT / base_price
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return base_price, offer, effective, percent


def _product_for_update(product_id):
    return Product.objects.select_for_update().filter(pk=product_id).first()


def _listing_for_update(listing_id):
    return (
        Listing.objects.select_for_update(of=("self",))
        .select_related("product", "product__category")
        .filter(pk=listing_id, kind=Listing.Kind.SINGLE)
        .first()
    )


def _lock_listing(listing_id):
    target = (
        Listing.objects.filter(pk=listing_id)
        .values_list("kind", "product_id")
        .first()
    )
    if target is None:
        raise ListingNotFound("listing not found")
    kind, product_id = target
    if kind == Listing.Kind.KIT:
        listing = (
            Listing.objects.select_for_update()
            .filter(pk=listing_id, kind=Listing.Kind.KIT)
            .first()
        )
        if listing is None:
            raise ListingNotFound("listing not found")
        return listing
    if product_id is None:
        raise ListingNotFound("listing not found")
    # Product first, always: update_variant() takes the same lock before it
    # reads offers, so publication and price edits cannot interleave.
    if _product_for_update(product_id) is None:
        raise ListingNotFound("listing not found")
    listing = _listing_for_update(listing_id)
    if listing is None:
        raise ListingNotFound("listing not found")
    return listing


def _slug_base(product):
    return slugify(product.name)[:140] or "anuncio"


def _create_with_slug(product, operation_id=None, **values):
    base = _slug_base(product)
    suffix = 1
    while True:
        candidate = base if suffix == 1 else f"{base}-{suffix}"[:160]
        try:
            with transaction.atomic():
                return Listing.objects.create(
                    kind=Listing.Kind.SINGLE,
                    product=product,
                    slug=candidate,
                    operation_id=operation_id,
                    **values,
                )
        except IntegrityError:
            suffix += 1
            if suffix > 1000:
                raise


def _canonical_variants(payload):
    if payload is None:
        payload = []
    if not isinstance(payload, list):
        raise ListingValidationError(
            {"variants": ["Envie as variantes como lista."]}
        )
    if len(payload) > MAX_VARIANTS:
        raise ListingValidationError(
            {"variants": [f"Selecione no máximo {MAX_VARIANTS} variantes."]}
        )
    entries = []
    seen = set()
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ListingValidationError(
                {"variants": ["Cada variante deve ser um objeto."]}
            )
        if set(item) - VARIANT_FIELDS:
            raise ListingValidationError(
                {"variants": ["Campo desconhecido."]}
            )
        variant_id = _positive_id(item.get("variant"), "variant")
        if variant_id in seen:
            raise ListingValidationError(
                {"variants": ["Variante repetida."]}
            )
        seen.add(variant_id)
        offer = _parse_offer(item.get("offer_price"))
        entries.append(
            {
                "variant_id": variant_id,
                "offer_price": format(offer, ".2f") if offer is not None else None,
                "commercial_limit": _commercial_limit(
                    item.get("commercial_limit")
                ),
                "sort_order": _nonnegative_int(
                    item.get("sort_order", index), "sort_order"
                ),
            }
        )
    return entries


def _replace_variants(listing, product, payload, *, cleaned=None):
    if listing.kind != Listing.Kind.SINGLE:
        raise ListingValidationError(
            {"variants": ["Anúncios de kit não aceitam variantes."]}
        )
    entries = cleaned if cleaned is not None else _canonical_variants(payload)
    resolved = []
    for entry in entries:
        variant = (
            Variant.objects.filter(
                pk=entry["variant_id"], product_id=product.pk
            )
            .only("pk", "base_price")
            .first()
        )
        if variant is None:
            raise ListingValidationError(
                {"variants": ["A variante não pertence a este produto."]}
            )
        if entry["offer_price"] is not None:
            offer = Decimal(entry["offer_price"])
            if variant.base_price is None:
                raise ListingValidationError(
                    {
                        "offer_price": [
                            "A variante precisa de preço-base para receber "
                            "uma oferta."
                        ]
                    }
                )
            if offer >= variant.base_price:
                raise ListingValidationError(
                    {
                        "offer_price": [
                            "A oferta deve ser menor que o preço-base."
                        ]
                    }
                )
        resolved.append(
            {
                "variant_id": variant.pk,
                "offer_price": (
                    Decimal(entry["offer_price"])
                    if entry["offer_price"] is not None
                    else None
                ),
                "commercial_limit": entry["commercial_limit"],
                "sort_order": entry["sort_order"],
            }
        )
    ListingVariant.objects.filter(listing=listing).delete()
    ListingVariant.objects.bulk_create(
        [
            ListingVariant(
                listing=listing,
                variant_id=entry["variant_id"],
                offer_price=entry["offer_price"],
                commercial_limit=entry["commercial_limit"],
                sort_order=entry["sort_order"],
            )
            for entry in resolved
        ]
    )


def _canonical_options(payload):
    if payload is None:
        payload = []
    if not isinstance(payload, list):
        raise ListingValidationError(
            {"options": ["Envie as opções como lista."]}
        )
    if len(payload) > MAX_OPTIONS:
        raise ListingValidationError(
            {"options": [f"Informe no máximo {MAX_OPTIONS} opções."]}
        )

    cleaned = []
    names = set()
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ListingValidationError(
                {"options": ["Cada opção deve ser um objeto."]}
            )
        if set(item) - OPTION_FIELDS:
            raise ListingValidationError(
                {"options": ["Campo desconhecido."]}
            )
        name = _text(
            item.get("name"), "name", maximum=80, required=True
        )
        folded = name.casefold()
        if folded in names:
            raise ListingValidationError(
                {"options": ["Nome de opção repetido."]}
            )
        names.add(folded)
        kind = item.get("kind")
        allowed = {choice for choice, _ in ListingOption.Kind.choices}
        if kind not in allowed:
            raise ListingValidationError(
                {"kind": ["Escolha texto livre ou escolha única."]}
            )
        required = _boolean(item.get("required", False), "required")
        sort_order = _nonnegative_int(
            item.get("sort_order", index), "sort_order"
        )
        if kind == ListingOption.Kind.FREE_TEXT:
            max_length = item.get("max_length", FREE_TEXT_DEFAULT)
            if (
                not isinstance(max_length, int)
                or isinstance(max_length, bool)
                or not 1 <= max_length <= FREE_TEXT_MAX
            ):
                raise ListingValidationError(
                    {
                        "max_length": [
                            f"Use um limite entre 1 e {FREE_TEXT_MAX}."
                        ]
                    }
                )
        elif item.get("max_length") is not None:
            raise ListingValidationError(
                {"max_length": ["Escolha única não usa limite de texto."]}
            )
        else:
            max_length = None

        raw_choices = item.get("choices", [])
        if not isinstance(raw_choices, list):
            raise ListingValidationError(
                {"choices": ["Envie as alternativas como lista."]}
            )
        if len(raw_choices) > MAX_CHOICES:
            raise ListingValidationError(
                {"choices": [f"Informe no máximo {MAX_CHOICES} alternativas."]}
            )
        if kind == ListingOption.Kind.FREE_TEXT and raw_choices:
            raise ListingValidationError(
                {"choices": ["Texto livre não tem alternativas."]}
            )
        choices = []
        labels = set()
        for choice_index, choice in enumerate(raw_choices):
            if not isinstance(choice, dict) or set(choice) - CHOICE_FIELDS:
                raise ListingValidationError(
                    {"choices": ["Alternativa inválida."]}
                )
            label = _text(
                choice.get("label"), "label", maximum=80, required=True
            )
            if label.casefold() in labels:
                raise ListingValidationError(
                    {"choices": ["Alternativa repetida."]}
                )
            labels.add(label.casefold())
            choices.append(
                {
                    "label": label,
                    "sort_order": _nonnegative_int(
                        choice.get("sort_order", choice_index), "sort_order"
                    ),
                }
            )
        if kind == ListingOption.Kind.SINGLE_CHOICE and required and not choices:
            raise ListingValidationError(
                {
                    "choices": [
                        f"A opção obrigatória {name} precisa de ao menos "
                        "uma alternativa."
                    ]
                }
            )
        cleaned.append(
            {
                "name": name,
                "kind": kind,
                "required": required,
                "max_length": max_length,
                "sort_order": sort_order,
                "choices": choices,
            }
        )
    return cleaned


def _replace_options(listing, payload, *, cleaned=None):
    entries = cleaned if cleaned is not None else _canonical_options(payload)
    ListingOption.objects.filter(listing=listing).delete()
    for entry in entries:
        option = ListingOption.objects.create(
            listing=listing,
            name=entry["name"],
            kind=entry["kind"],
            required=entry["required"],
            max_length=entry["max_length"],
            sort_order=entry["sort_order"],
        )
        ListingOptionChoice.objects.bulk_create(
            [
                ListingOptionChoice(option=option, **choice)
                for choice in entry["choices"]
            ]
        )


def create_listing(
    *,
    product_id,
    variants=None,
    options=None,
    starts_at=None,
    ends_at=None,
    featured=False,
    sort_order=0,
    operation_id=None,
):
    product_id = _positive_id(product_id, "product")
    operation = _operation_id(operation_id)
    starts = _moment(starts_at, "starts_at")
    ends = _moment(ends_at, "ends_at")
    _window(starts, ends)
    featured = _boolean(featured, "featured")
    sort_order = _nonnegative_int(sort_order, "sort_order")
    cleaned_variants = _canonical_variants(variants)
    cleaned_options = _canonical_options(options)
    signature = _hash_intent(
        {
            "action": "create",
            "target": {"product_id": product_id},
            "payload": {
                "variants": cleaned_variants,
                "options": cleaned_options,
                "starts_at": _canonical_moment(starts),
                "ends_at": _canonical_moment(ends),
                "featured": featured,
                "sort_order": sort_order,
            },
        }
    )

    with transaction.atomic():
        product = _product_for_update(product_id)
        if product is None:
            raise ListingValidationError(
                {"product": ["Produto não encontrado."]}
            )
        if operation is not None:
            receipt = ListingOperation.objects.filter(
                operation_id=operation
            ).select_related("listing").first()
            if receipt is not None:
                _ensure_receipt_matches(
                    receipt,
                    action="create",
                    product_id=product.pk,
                    signature=signature,
                )
                return receipt.listing
        listing = _create_with_slug(
            product,
            operation,
            starts_at=starts,
            ends_at=ends,
            featured=featured,
            sort_order=sort_order,
        )
        _replace_variants(
            listing, product, variants, cleaned=cleaned_variants
        )
        _replace_options(listing, options, cleaned=cleaned_options)
        _record_operation(
            listing,
            "create",
            operation,
            resulting_version=None,
            intent_signature=signature,
        )
        return listing


def update_listing(
    listing_id,
    changes,
    expected_version,
    *,
    operation_id=None,
):
    if not isinstance(changes, dict):
        raise ListingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(changes) - LISTING_UPDATE_FIELDS:
        raise ListingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise ListingValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )
    expected = _expected_version(expected_version)
    operation = _operation_id(operation_id)
    listing_for_target = _positive_id(listing_id, "listing_id")

    canonical_changes = {}
    cleaned_variants = None
    cleaned_options = None
    parsed_starts = None
    parsed_ends = None
    if "variants" in changes:
        cleaned_variants = _canonical_variants(changes["variants"])
        canonical_changes["variants"] = cleaned_variants
    if "options" in changes:
        cleaned_options = _canonical_options(changes["options"])
        canonical_changes["options"] = cleaned_options
    if "starts_at" in changes:
        parsed_starts = _moment(changes["starts_at"], "starts_at")
        canonical_changes["starts_at"] = _canonical_moment(parsed_starts)
    if "ends_at" in changes:
        parsed_ends = _moment(changes["ends_at"], "ends_at")
        canonical_changes["ends_at"] = _canonical_moment(parsed_ends)
    if "featured" in changes:
        canonical_changes["featured"] = _boolean(
            changes["featured"], "featured"
        )
    if "sort_order" in changes:
        canonical_changes["sort_order"] = _nonnegative_int(
            changes["sort_order"], "sort_order"
        )
    if "starts_at" in changes and "ends_at" in changes:
        _window(parsed_starts, parsed_ends)
    signature = _hash_intent(
        {
            "action": "update",
            "target": {"listing_id": listing_for_target},
            "base_version": expected,
            "payload": canonical_changes,
        }
    )

    with transaction.atomic():
        listing = _lock_listing(listing_id)
        if listing.kind != Listing.Kind.SINGLE:
            raise ListingConflict(
                "listing_kind_conflict",
                "Edite kits pela API de kits.",
            )
        if operation is not None:
            receipt = (
                ListingOperation.objects.filter(operation_id=operation)
                .select_related("listing")
                .first()
            )
            if receipt is not None:
                _ensure_receipt_matches(
                    receipt,
                    action="update",
                    listing_id=listing.pk,
                    signature=signature,
                )
                return listing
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
            parsed_ends
            if "ends_at" in changes
            else listing.ends_at
        )
        _window(starts, ends)

        if "variants" in changes:
            _replace_variants(
                listing,
                listing.product,
                changes["variants"],
                cleaned=cleaned_variants,
            )
        if "options" in changes:
            _replace_options(
                listing, changes["options"], cleaned=cleaned_options
            )

        listing.starts_at = starts
        listing.ends_at = ends
        if "featured" in changes:
            listing.featured = _boolean(changes["featured"], "featured")
        if "sort_order" in changes:
            listing.sort_order = _nonnegative_int(
                changes["sort_order"], "sort_order"
            )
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


def _product_eligible(product):
    if not product.is_active:
        return False
    node = category_node(product.category_id)
    return node is not None and node.effective_active


def _ensure_product_eligible(product):
    if not product.is_active:
        raise ListingValidationError({"product": ["Produto inativo."]})
    node = category_node(product.category_id)
    if node is None or not node.effective_active:
        raise ListingValidationError({"product": ["Categoria indisponível."]})


def _ensure_publishable_variants(listing):
    entries = list(
        listing.variants.select_related("variant").order_by("sort_order", "pk")
    )
    if not entries:
        raise ListingValidationError(
            {"variants": ["Selecione ao menos uma variante."]}
        )
    eligible = 0
    for entry in entries:
        variant = entry.variant
        if variant.product_id != listing.product_id:
            raise ListingValidationError(
                {"variants": ["A variante não pertence a este produto."]}
            )
        if entry.offer_price is not None:
            if (
                variant.base_price is None
                or entry.offer_price >= variant.base_price
            ):
                raise ListingValidationError(
                    {
                        "offer_price": [
                            f"A oferta de {variant.sku} deve ser menor que "
                            "o preço-base."
                        ]
                    }
                )
        if (
            variant.is_active
            and variant.base_price is not None
            and variant.base_price > 0
        ):
            eligible += 1
    if eligible == 0:
        raise ListingValidationError(
            {
                "variants": [
                    "Selecione ao menos uma variante ativa com preço-base."
                ]
            }
        )


def _ensure_publishable_options(listing):
    for option in listing.options.prefetch_related("choices").all():
        if option.kind == ListingOption.Kind.SINGLE_CHOICE:
            if option.required and not option.choices.exists():
                raise ListingValidationError(
                    {
                        "options": [
                            f"A opção obrigatória {option.name} precisa de "
                            "alternativas."
                        ]
                    }
                )
        elif option.max_length is None:
            raise ListingValidationError(
                {
                    "options": [
                        f"Defina o limite de texto da opção {option.name}."
                    ]
                }
            )


def _ensure_not_kit(listing, code="kit_action_unavailable"):
    if listing.kind == Listing.Kind.KIT:
        raise ListingConflict(
            code,
            "Kits ficam somente em rascunho nesta fase e não podem ser publicados ou ativados.",
        )


def _overlaps(listing, starts, ends):
    campaigns = Listing.objects.filter(
        kind=Listing.Kind.SINGLE,
        product_id=listing.product_id,
        state__in=OCCUPYING_STATES,
    ).exclude(pk=listing.pk)
    campaigns = campaigns.filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=starts)
    )
    if ends is not None:
        campaigns = campaigns.filter(starts_at__lt=ends)
    return campaigns.exists()


def _ensure_receipt_matches(
    receipt,
    *,
    action,
    signature,
    listing_id=None,
    product_id=None,
):
    if receipt.action != action:
        raise ListingConflict(
            "operation_conflict",
            "Esta operação já foi usada com outra intenção.",
        )
    if action == "create":
        if receipt.listing.product_id != product_id:
            raise ListingConflict(
                "operation_conflict",
                "Esta operação já foi usada com outra intenção.",
            )
    elif receipt.listing_id != listing_id:
        raise ListingConflict(
            "operation_conflict",
            "Esta operação já foi usada com outra intenção.",
        )
    if (
        receipt.intent_signature is None
        or receipt.intent_signature != signature
    ):
        raise ListingConflict(
            "operation_conflict",
            "Esta operação já foi usada com outra intenção ou possui "
            "recibo legado sem assinatura verificável.",
        )


def _operation_receipt(listing, action, operation_id, signature):
    operation = _operation_id(operation_id)
    if operation is None:
        return None, None
    existing = (
        ListingOperation.objects.filter(operation_id=operation)
        .select_related("listing")
        .first()
    )
    if existing is not None:
        _ensure_receipt_matches(
            existing,
            action=action,
            listing_id=listing.pk,
            signature=signature,
        )
        return listing, None
    return None, operation


def _record_operation(
    listing,
    action,
    operation,
    *,
    resulting_version=None,
    intent_signature=None,
):
    if operation is None:
        return
    try:
        with transaction.atomic():
            ListingOperation.objects.create(
                listing=listing,
                action=action,
                operation_id=operation,
                intent_signature=intent_signature,
                resulting_version=resulting_version,
            )
    except IntegrityError as exc:
        raise ListingConflict(
            "operation_conflict",
            "Esta operação já foi usada com outra intenção.",
        ) from exc


def _finish_operation(
    listing, action, operation, *, fields, intent_signature
):
    listing.version += 1
    listing.save(update_fields=[*fields, "version", "updated_at"])
    _record_operation(
        listing,
        action,
        operation,
        resulting_version=listing.version,
        intent_signature=intent_signature,
    )
    return listing


def _exposure_due(listing, now):
    """True when an active campaign is eligible inside its current window."""
    if listing.kind != Listing.Kind.SINGLE or listing.product_id is None:
        return False
    if listing.state not in (
        Listing.State.SCHEDULED,
        Listing.State.PUBLISHED,
    ):
        return False
    if listing.starts_at is None or listing.starts_at > now:
        return False
    if listing.ends_at is not None and listing.ends_at <= now:
        return False
    return _product_eligible(listing.product)


def _mark_exposed(listing, now):
    if listing.exposed_at is None:
        listing.exposed_at = now


def publish_listing(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    signature = _action_intent_signature("publish", listing_id)
    with transaction.atomic():
        listing = _lock_listing(listing_id)
        _ensure_not_kit(listing, code="kit_not_publishable")
        replay, operation = _operation_receipt(
            listing, "publish", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state == Listing.State.PAUSED:
            raise ListingConflict(
                "listing_state_conflict",
                "Retome o anúncio pausado em vez de publicá-lo.",
            )
        if listing.state == Listing.State.ENDED:
            raise ListingConflict(
                "listing_state_conflict",
                "Anúncio encerrado não pode ser publicado.",
            )
        if listing.starts_at is None:
            listing.starts_at = now
        if listing.ends_at is not None and listing.ends_at <= now:
            raise ListingConflict(
                "listing_window_ended", "A janela deste anúncio já terminou."
            )
        _window(listing.starts_at, listing.ends_at)
        _ensure_product_eligible(listing.product)
        _ensure_publishable_variants(listing)
        _ensure_publishable_options(listing)
        if _overlaps(listing, listing.starts_at, listing.ends_at):
            raise ListingConflict(
                "listing_overlap",
                "Já existe uma campanha deste produto neste período.",
            )
        listing.state = (
            Listing.State.SCHEDULED
            if listing.starts_at > now
            else Listing.State.PUBLISHED
        )
        if listing.published_at is None:
            listing.published_at = now
        if listing.state == Listing.State.PUBLISHED:
            _mark_exposed(listing, now)
        return _finish_operation(
            listing,
            "publish",
            operation,
            fields=["state", "starts_at", "published_at", "exposed_at"],
            intent_signature=signature,
        )


def pause_listing(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    signature = _action_intent_signature("pause", listing_id)
    with transaction.atomic():
        listing = _lock_listing(listing_id)
        _ensure_not_kit(listing)
        replay, operation = _operation_receipt(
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
                "Somente anúncios ativos podem ser pausados.",
            )
        if listing.ends_at is not None and listing.ends_at <= now:
            raise ListingConflict(
                "listing_window_ended", "A janela deste anúncio já terminou."
            )
        if _exposure_due(listing, now):
            _mark_exposed(listing, now)
        listing.state = Listing.State.PAUSED
        return _finish_operation(
            listing,
            "pause",
            operation,
            fields=["state", "exposed_at"],
            intent_signature=signature,
        )


def resume_listing(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    signature = _action_intent_signature("resume", listing_id)
    with transaction.atomic():
        listing = _lock_listing(listing_id)
        _ensure_not_kit(listing, code="kit_not_publishable")
        replay, operation = _operation_receipt(
            listing, "resume", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state != Listing.State.PAUSED:
            raise ListingConflict(
                "listing_state_conflict",
                "Somente anúncios pausados podem ser retomados.",
            )
        if listing.starts_at is None:
            raise ListingValidationError(
                {"starts_at": ["Defina o início antes de retomar."]}
            )
        if listing.ends_at is not None and listing.ends_at <= now:
            raise ListingConflict(
                "listing_window_ended", "A janela deste anúncio já terminou."
            )
        _ensure_product_eligible(listing.product)
        _ensure_publishable_variants(listing)
        _ensure_publishable_options(listing)
        if _overlaps(listing, listing.starts_at, listing.ends_at):
            raise ListingConflict(
                "listing_overlap",
                "Já existe uma campanha deste produto neste período.",
            )
        listing.state = (
            Listing.State.SCHEDULED
            if listing.starts_at > now
            else Listing.State.PUBLISHED
        )
        if listing.state == Listing.State.PUBLISHED:
            _mark_exposed(listing, now)
        return _finish_operation(
            listing,
            "resume",
            operation,
            fields=["state", "exposed_at"],
            intent_signature=signature,
        )


def republish_listing(listing_id, *, now=None, operation_id=None):
    now = now or timezone.now()
    signature = _action_intent_signature("republish", listing_id)
    with transaction.atomic():
        listing = _lock_listing(listing_id)
        _ensure_not_kit(listing, code="kit_not_publishable")
        replay, operation = _operation_receipt(
            listing, "republish", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state != Listing.State.ENDED:
            raise ListingConflict(
                "listing_state_conflict",
                "Somente anúncios encerrados podem ser publicados novamente.",
            )
        starts = listing.starts_at
        ends = listing.ends_at
        if ends is not None and ends <= now:
            starts = now
            ends = None
        if starts is None:
            starts = now
        _window(starts, ends)
        _ensure_product_eligible(listing.product)
        _ensure_publishable_variants(listing)
        _ensure_publishable_options(listing)
        if _overlaps(listing, starts, ends):
            raise ListingConflict(
                "listing_overlap",
                "Já existe uma campanha deste produto neste período.",
            )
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
            _mark_exposed(listing, now)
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


def delete_listing(listing_id):
    with transaction.atomic():
        listing = _lock_listing(listing_id)
        if listing.kind != Listing.Kind.SINGLE:
            raise ListingConflict(
                "listing_kind_conflict",
                "Kits não podem ser excluídos por esta rota.",
            )
        if listing.state != Listing.State.ENDED:
            raise ListingConflict(
                "listing_state_conflict",
                "Somente anúncios encerrados podem ser excluídos.",
            )
        deleted_id = listing.pk
        listing.delete()
        return deleted_id


def end_listing(listing_id, *, operation_id=None):
    now = timezone.now()
    signature = _action_intent_signature("end", listing_id)
    with transaction.atomic():
        listing = _lock_listing(listing_id)
        _ensure_not_kit(listing)
        replay, operation = _operation_receipt(
            listing, "end", operation_id, signature
        )
        if replay is not None:
            return replay
        if listing.state == Listing.State.ENDED:
            raise ListingConflict(
                "listing_state_conflict", "O anúncio já está encerrado."
            )
        if listing.state == Listing.State.DRAFT:
            raise ListingConflict(
                "listing_state_conflict",
                "Rascunho não pode ser encerrado: ele nunca foi público.",
            )
        if _exposure_due(listing, now):
            _mark_exposed(listing, now)
        listing.state = Listing.State.ENDED
        return _finish_operation(
            listing,
            "end",
            operation,
            fields=["state", "exposed_at"],
            intent_signature=signature,
        )
