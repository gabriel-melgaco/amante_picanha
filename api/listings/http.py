import json
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone

from accounts.views import private_json
from categories.selectors import category_node, path_label
from orders.availability import (
    reserved_commercial_by_listing_variant,
    reserved_stock_by_variant,
)
from products.gallery import active_gallery_assets
from products.http import image_payload, paginate
from shipping.physical import (
    PHYSICAL_FIELDS,
    has_complete_physical_profile,
    serialize_physical_profile,
)

from .kit_services import KIT_CREATE_FIELDS
from .models import Listing
from .services import effective_pricing

CREATE_FIELDS = frozenset(
    {
        "product",
        "variants",
        "options",
        "starts_at",
        "ends_at",
        "featured",
        "sort_order",
        "operation_id",
    }
)
KNOWN_ERROR_FIELDS = frozenset(
    {
        "product",
        "variants",
        "options",
        "starts_at",
        "ends_at",
        "featured",
        "sort_order",
        "variant",
        "offer_price",
        "commercial_limit",
        "name",
        "kind",
        "required",
        "choices",
        "label",
        "slug",
        "state",
        "q",
        "category",
        "page",
        "page_size",
        "operation_id",
        "expected_version",
        "max_length",
        "title",
        "description",
        "price",
        "items",
        "quantity",
        "listing_id",
        "intent_signature",
        "image",
        "action",
        "non_field_errors",
        "available",
        "unavailable_reason",
        *PHYSICAL_FIELDS,
    }
)
UNKNOWN_MESSAGE = "Campo desconhecido."


def _safe_fields(fields):
    safe = {}
    for field, messages in fields.items():
        key = field if field in KNOWN_ERROR_FIELDS else "non_field_errors"
        bucket = safe.setdefault(key, [])
        for message in messages:
            if message not in bucket:
                bucket.append(message)
    return safe


def error_response(status, code, detail, fields=None, **extra):
    data = {"code": code, "detail": detail}
    if fields is not None:
        data["fields"] = _safe_fields(fields)
    data.update(extra)
    return private_json(data, status=status)


def field_error_response(fields):
    return error_response(
        400, "validation_error", "Dados inválidos.", fields=fields
    )


def public_error(status, code, detail, fields=None):
    data = {"code": code, "detail": detail}
    if fields is not None:
        data["fields"] = _safe_fields(fields)
    return JsonResponse(data, status=status)


def _payload_too_large():
    return error_response(
        413, "payload_too_large", "Corpo da requisição muito grande."
    )


def parse_json_object(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return None, error_response(
            415,
            "unsupported_media_type",
            "Envie o corpo como application/json.",
        )

    limit = getattr(settings, "LISTINGS_API_MAX_BODY_BYTES", 16384)
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length < 0:
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        if length > limit:
            return None, _payload_too_large()

    try:
        body = request.body
    except RequestDataTooBig:
        return None, _payload_too_large()
    if len(body) > limit:
        return None, _payload_too_large()
    if not body:
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")

    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None, error_response(400, "invalid_json", "Corpo JSON inválido.")
    if not isinstance(data, dict):
        return None, error_response(
            400, "invalid_payload", "O corpo deve ser um objeto JSON."
        )
    return data, None


def validate_create_payload(data):
    if set(data) - CREATE_FIELDS:
        return {"non_field_errors": [UNKNOWN_MESSAGE]}
    errors = {}
    product = data.get("product")
    if product is None:
        errors["product"] = ["Este campo é obrigatório."]
    elif (
        not isinstance(product, int)
        or isinstance(product, bool)
        or not 1 <= product <= 2**63 - 1
    ):
        errors["product"] = ["ID inválido."]
    for field in ("variants", "options"):
        if field in data and not isinstance(data[field], list):
            errors[field] = ["Envie uma lista."]
    return errors


def validate_kit_create_payload(data):
    if set(data) - KIT_CREATE_FIELDS:
        return {"non_field_errors": [UNKNOWN_MESSAGE]}
    errors = {}
    if "kind" not in data:
        errors["kind"] = ["Este campo é obrigatório."]
    elif data["kind"] != "kit":
        errors["kind"] = ["Somente kits podem ser criados nesta rota."]
    if "items" in data and not isinstance(data["items"], list):
        errors["items"] = ["Envie os itens como lista."]
    return errors


def parse_pagination(request):
    raw_page = request.GET.get("page", "1")
    raw_size = request.GET.get("page_size", "20")
    try:
        page = int(raw_page)
        page_size = int(raw_size)
    except (TypeError, ValueError):
        return None, None, {
            "page": ["Use números inteiros para página e tamanho."]
        }
    if page < 1:
        return None, None, {"page": ["A página deve ser no mínimo 1."]}
    if not 1 <= page_size <= 100:
        return None, None, {"page_size": ["Use um tamanho entre 1 e 100."]}
    return page, page_size, None


def _query_bool(request, name):
    raw = request.GET.get(name)
    if raw is None:
        return None, None
    if raw == "true":
        return True, None
    if raw == "false":
        return False, None
    return None, {name: ["Use true ou false."]}


def _iso(value):
    return value.isoformat() if value is not None else None


def _money(value):
    return format(value, ".2f") if value is not None else None


def _percent(value):
    return format(value, ".2f") if value is not None else None


def _category_payload_from_id(category_id, *, public=False, nodes=None):
    node = (
        nodes.get(category_id)
        if nodes is not None
        else category_node(category_id)
    )
    if node is None:
        return {
            "id": None,
            "name": "Categoria indisponível",
            "path": "",
            "effective_active": False,
            "blocked_by": None,
        }
    blocked = node.blocked_by
    payload = {
        "id": node.category.pk,
        "name": node.category.name,
        "path": path_label(node),
        "effective_active": node.effective_active,
        "blocked_by": (
            {"id": blocked.pk, "name": blocked.name}
            if blocked is not None
            else None
        ),
    }
    if public:
        payload["slug"] = node.category.slug
        payload.pop("blocked_by")
        payload.pop("effective_active")
    return payload


def _category_payload(product, *, public=False, nodes=None):
    return _category_payload_from_id(
        product.category_id, public=public, nodes=nodes
    )


def _public_image(asset, url):
    if asset is None or url is None:
        return None
    return {
        "url": f"{url}?v={asset.pk}",
        "width": asset.width,
        "height": asset.height,
    }


def product_image_url(listing):
    return reverse("listings:product_image", args=[listing.slug])


def variant_image_url(listing, variant):
    return reverse(
        "listings:variant_image", args=[listing.slug, variant.pk]
    )


def kit_management_image_url(listing):
    if listing.image_id is None:
        return None
    return (
        reverse(
            "listings_management:kit_image", args=[listing.pk]
        )
        + f"?v={listing.image_id}"
    )


def kit_management_image_asset_url(listing, asset):
    return (
        f"{reverse('listings_management:kit_image', args=[listing.pk])}"
        f"?v={asset.pk}"
    )


def kit_management_gallery_payload(listing):
    assets = getattr(listing, "active_gallery", None)
    if assets is None:
        assets = active_gallery_assets(listing)
    return [
        image_payload(asset, kit_management_image_asset_url(listing, asset))
        for asset in assets
    ]


def kit_public_image_url(listing):
    return reverse("listings:product_image", args=[listing.slug])


def _public_gallery(owner, listing):
    assets = getattr(owner, "active_gallery", None)
    if assets is None:
        assets = active_gallery_assets(owner)
    return [
        _public_image(asset, product_image_url(listing))
        for asset in assets
    ]


def reservation_maps_for_listings(listings, *, now=None):
    now = now or timezone.now()
    variant_ids = set()
    listing_variant_ids = set()
    for listing in listings:
        for entry in listing.variants.all():
            variant_ids.add(entry.variant_id)
            listing_variant_ids.add(entry.pk)
        for item in listing.kit_items.all():
            variant_ids.add(item.variant_id)
    return (
        reserved_stock_by_variant(variant_ids, now=now),
        reserved_commercial_by_listing_variant(
            listing_variant_ids, now=now
        ),
    )


def _public_variant(
    listing,
    entry,
    *,
    reserved_stock=None,
    reserved_commercial=None,
):
    variant = entry.variant
    if not variant.is_active or variant.base_price is None:
        return None
    base, offer, effective, percent = effective_pricing(
        variant.base_price, entry.offer_price
    )
    if reserved_stock is None or reserved_commercial is None:
        fallback_stock, fallback_commercial = reservation_maps_for_listings(
            [listing]
        )
        if reserved_stock is None:
            reserved_stock = fallback_stock
        if reserved_commercial is None:
            reserved_commercial = fallback_commercial
    free_stock = variant.stock_quantity - reserved_stock.get(variant.pk, 0)
    if entry.commercial_limit is None:
        limit_ok = True
    else:
        limit_ok = (
            entry.commercial_limit
            - reserved_commercial.get(entry.pk, 0)
            > 0
        )
    in_stock = free_stock > 0 and limit_ok
    profile_complete = has_complete_physical_profile(variant)
    sold_out = not in_stock
    available = in_stock and profile_complete
    unavailable_reason = None
    if not available:
        unavailable_reason = (
            "out_of_stock" if sold_out else "shipping_profile_missing"
        )
    image = (
        _public_image(variant.image, variant_image_url(listing, variant))
        if variant.image_id is not None
        else None
    )
    return {
        "id": variant.pk,
        "label": variant.label,
        "attributes": variant.attributes or {},
        "image": image,
        "base_price": _money(base),
        "offer_price": _money(offer),
        "effective_price": _money(effective),
        "discount_percent": _percent(percent),
        "available": available,
        "sold_out": sold_out,
        "unavailable_reason": unavailable_reason,
        "purchase_limit": entry.commercial_limit,
    }


def public_variants(
    listing, *, reserved_stock=None, reserved_commercial=None
):
    if reserved_stock is None or reserved_commercial is None:
        fallback_stock, fallback_commercial = reservation_maps_for_listings(
            [listing]
        )
        if reserved_stock is None:
            reserved_stock = fallback_stock
        if reserved_commercial is None:
            reserved_commercial = fallback_commercial
    entries = (entry for entry in listing.variants.all())
    return [
        payload
        for entry in entries
        if (
            payload := _public_variant(
                listing,
                entry,
                reserved_stock=reserved_stock,
                reserved_commercial=reserved_commercial,
            )
        )
    ]


def _listing_image(listing, variants):
    if listing.product.image_id is not None:
        return _public_image(
            listing.product.image, product_image_url(listing)
        )
    for item in variants:
        if item["image"] is not None:
            return item["image"]
    return None


def _listing_sold_out(variants):
    return not variants or all(item["sold_out"] for item in variants)


def _listing_available(variants):
    return any(item["available"] for item in variants)


def _listing_unavailable_reason(variants):
    if _listing_available(variants):
        return None
    if not variants or all(item["sold_out"] for item in variants):
        return "out_of_stock"
    for item in variants:
        if item.get("unavailable_reason") == "shipping_profile_missing":
            return "shipping_profile_missing"
    for item in variants:
        if item.get("unavailable_reason"):
            return item["unavailable_reason"]
    return None


def _summary_prices(variants):
    if not variants:
        return None, None, None
    cheapest = min(
        variants,
        key=lambda item: (Decimal(item["effective_price"]), item["id"]),
    )
    return (
        cheapest["effective_price"],
        cheapest["base_price"],
        cheapest["discount_percent"],
    )


def _base_payload(listing):
    return {
        "id": listing.pk,
        "kind": listing.kind,
        "slug": listing.slug,
        "featured": listing.featured,
        "sort_order": listing.sort_order,
        "starts_at": _iso(listing.starts_at),
        "ends_at": _iso(listing.ends_at),
    }


def _public_product(listing, *, image=None, minimal=False, nodes=None):
    product = listing.product
    if minimal:
        return {
            "id": product.pk,
            "name": product.name,
            "description": "",
            "category": _category_payload(product, public=True, nodes=nodes),
            "image": None,
        }
    return {
        "id": product.pk,
        "name": product.name,
        "description": product.description,
        "category": _category_payload(product, public=True, nodes=nodes),
        "image": image,
    }


def serialize_public_summary(
    listing,
    *,
    variants=None,
    category_nodes=None,
    reserved_stock=None,
    reserved_commercial=None,
):
    if listing.kind == Listing.Kind.KIT:
        return serialize_public_kit_summary(
            listing,
            category_nodes=category_nodes,
            reserved_stock=reserved_stock,
        )
    variants = (
        variants
        if variants is not None
        else public_variants(
            listing,
            reserved_stock=reserved_stock,
            reserved_commercial=reserved_commercial,
        )
    )
    image = _listing_image(listing, variants)
    for item in variants:
        if item["image"] is None:
            item["image"] = image
    price_from, base_from, percent = _summary_prices(variants)
    payload = _base_payload(listing)
    payload.update(
        {
            "product": _public_product(
                listing, image=image, nodes=category_nodes
            ),
            "images": (
                _public_gallery(listing.product, listing)
                if listing.product_id is not None
                else []
            ),
            "variant_count": len(variants),
            "sold_out": _listing_sold_out(variants),
            "available": _listing_available(variants),
            "unavailable_reason": _listing_unavailable_reason(variants),
            "price_from": price_from,
            "base_price_from": base_from,
            "discount_percent": percent,
        }
    )
    return payload


def _public_kit_items(listing, *, reserved_stock=None):
    items = list(listing.kit_items.all())
    if reserved_stock is None:
        reserved_stock = reserved_stock_by_variant(
            [item.variant_id for item in items]
        )
    payload_items = []
    sold_out = not items
    normal_total = Decimal("0")
    normal_complete = bool(items)
    for item in items:
        variant = item.variant
        product = variant.product
        free_stock = variant.stock_quantity - reserved_stock.get(
            variant.pk, 0
        )
        if (
            not variant.is_active
            or not product.is_active
            or free_stock < item.quantity
        ):
            sold_out = True
        if variant.base_price is None or variant.base_price <= 0:
            normal_complete = False
        elif normal_complete:
            normal_total += variant.base_price * item.quantity
        payload_items.append(
            {
                "product": {"id": product.pk, "name": product.name},
                "variant": {
                    "id": variant.pk,
                    "label": variant.label,
                    "attributes": variant.attributes or {},
                },
                "quantity": item.quantity,
            }
        )
    return (
        payload_items,
        sold_out,
        normal_total if normal_complete else None,
    )


def _kit_summary_prices(listing, normal_total):
    kit_price = listing.kit_price
    if (
        kit_price is None
        or kit_price <= 0
        or normal_total is None
        or normal_total <= kit_price
    ):
        return _money(kit_price), None, None
    percent = (
        (normal_total - kit_price) * Decimal("100") / normal_total
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return _money(kit_price), _money(normal_total), _percent(percent)


def serialize_public_kit_summary(
    listing, *, category_nodes=None, reserved_stock=None
):
    items, sold_out, normal_total = _public_kit_items(
        listing, reserved_stock=reserved_stock
    )
    profile_complete = has_complete_physical_profile(listing)
    available = not sold_out and profile_complete
    unavailable_reason = None
    if not available:
        unavailable_reason = (
            "out_of_stock" if sold_out else "shipping_profile_missing"
        )
    price_from, base_from, percent = _kit_summary_prices(
        listing, normal_total
    )
    payload = _base_payload(listing)
    payload.update(
        {
            "title": listing.kit_title,
            "description": listing.kit_description,
            "category": _category_payload_from_id(
                listing.kit_category_id, public=True, nodes=category_nodes
            ),
            "image": (
                _public_image(
                    listing.image, kit_public_image_url(listing)
                )
                if listing.image_id is not None
                else None
            ),
            "images": _public_gallery(listing, listing),
            "product": None,
            "price_from": price_from,
            "base_price_from": base_from,
            "discount_percent": percent,
            "sold_out": sold_out,
            "available": available,
            "unavailable_reason": unavailable_reason,
            "items": items,
        }
    )
    return payload


def serialize_public_kit_detail(
    listing, *, notice=None, category_nodes=None, reserved_stock=None
):
    payload = serialize_public_kit_summary(
        listing,
        category_nodes=category_nodes,
        reserved_stock=reserved_stock,
    )
    if notice is not None:
        payload["available"] = False
        payload["unavailable_reason"] = "notice"
    payload["notice"] = notice
    return payload


def serialize_public_historical(
    listing, *, notice, category_nodes=None
):
    """Minimal historical page: no variants, options, prices or media."""
    if listing.kind == Listing.Kind.KIT:
        payload = _base_payload(listing)
        payload.update(
            {
                "title": listing.kit_title,
                "description": "",
                "category": _category_payload_from_id(
                    listing.kit_category_id,
                    public=True,
                    nodes=category_nodes,
                ),
                "image": None,
                "images": [],
                "product": None,
                "price_from": None,
                "base_price_from": None,
                "discount_percent": None,
                "sold_out": True,
                "available": False,
                "unavailable_reason": "notice",
                "items": [],
                "notice": notice,
            }
        )
        return payload
    payload = _base_payload(listing)
    payload.update(
        {
            "product": _public_product(
                listing, minimal=True, nodes=category_nodes
            ),
            "images": [],
            "variant_count": 0,
            "sold_out": True,
            "available": False,
            "unavailable_reason": "notice",
            "price_from": None,
            "base_price_from": None,
            "discount_percent": None,
            "notice": notice,
            "variants": [],
            "options": [],
        }
    )
    return payload


def serialize_public_detail(
    listing,
    *,
    notice=None,
    category_nodes=None,
    reserved_stock=None,
    reserved_commercial=None,
):
    if listing.kind == Listing.Kind.KIT:
        return serialize_public_kit_detail(
            listing,
            notice=notice,
            category_nodes=category_nodes,
            reserved_stock=reserved_stock,
        )
    variants = public_variants(
        listing,
        reserved_stock=reserved_stock,
        reserved_commercial=reserved_commercial,
    )
    if notice is not None:
        # A paused or historical campaign is never purchasable, even when
        # the physical stock is positive.
        for item in variants:
            item["available"] = False
            item["unavailable_reason"] = "notice"
    payload = serialize_public_summary(
        listing,
        variants=variants,
        category_nodes=category_nodes,
        reserved_stock=reserved_stock,
        reserved_commercial=reserved_commercial,
    )
    payload["notice"] = notice
    payload["variants"] = variants
    payload["options"] = [
        {
            "id": option.pk,
            "name": option.name,
            "kind": option.kind,
            "required": option.required,
            "max_length": option.max_length,
            "choices": [
                {"id": choice.pk, "label": choice.label}
                for choice in option.choices.all()
            ],
        }
        for option in listing.options.all()
    ]
    return payload


def serialize_management_variant(
    entry, *, reserved_stock=None, reserved_commercial=None
):
    variant = entry.variant
    base, offer, effective, percent = effective_pricing(
        variant.base_price, entry.offer_price
    )
    if reserved_stock is None:
        reserved_stock = reserved_stock_by_variant([variant.pk])
    if reserved_commercial is None:
        reserved_commercial = reserved_commercial_by_listing_variant(
            [entry.pk]
        )
    free_stock = variant.stock_quantity - reserved_stock.get(variant.pk, 0)
    if entry.commercial_limit is None:
        limit_ok = True
    else:
        limit_ok = (
            entry.commercial_limit
            - reserved_commercial.get(entry.pk, 0)
            > 0
        )
    available = (
        variant.is_active
        and variant.base_price is not None
        and free_stock > 0
        and limit_ok
    )
    return {
        "id": entry.pk,
        "variant_id": variant.pk,
        "sku": variant.sku,
        "label": variant.label,
        "attributes": variant.attributes or {},
        "base_price": _money(variant.base_price),
        "is_active": variant.is_active,
        "stock_quantity": variant.stock_quantity,
        "offer_price": _money(entry.offer_price),
        "commercial_limit": entry.commercial_limit,
        "sort_order": entry.sort_order,
        "effective_price": _money(effective),
        "discount_percent": _percent(percent),
        "available": available,
        **serialize_physical_profile(variant),
    }


def serialize_management_summary(
    listing, *, reserved_stock=None, reserved_commercial=None
):
    variants = public_variants(
        listing,
        reserved_stock=reserved_stock,
        reserved_commercial=reserved_commercial,
    )
    price_from, _, percent = _summary_prices(variants)
    return {
        "id": listing.pk,
        "slug": listing.slug,
        "state": listing.state,
        "featured": listing.featured,
        "sort_order": listing.sort_order,
        "starts_at": _iso(listing.starts_at),
        "ends_at": _iso(listing.ends_at),
        "published_at": _iso(listing.published_at),
        "product": {
            "id": listing.product.pk,
            "name": listing.product.name,
            "description": listing.product.description,
            "is_active": listing.product.is_active,
            "category": _category_payload(listing.product),
        },
        "variant_count": len(listing.variants.all()),
        "sold_out": _listing_sold_out(variants),
        "available": _listing_available(variants),
        "unavailable_reason": _listing_unavailable_reason(variants),
        "price_from": price_from,
        "discount_percent": percent,
        "version": listing.version,
        "created_at": listing.created_at.isoformat(),
        "updated_at": listing.updated_at.isoformat(),
    }


def serialize_management(listing):
    reserved_stock, reserved_commercial = reservation_maps_for_listings(
        [listing]
    )
    payload = serialize_management_summary(
        listing,
        reserved_stock=reserved_stock,
        reserved_commercial=reserved_commercial,
    )
    payload["variants"] = [
        serialize_management_variant(
            entry,
            reserved_stock=reserved_stock,
            reserved_commercial=reserved_commercial,
        )
        for entry in listing.variants.all()
    ]
    payload["editable"] = listing.state == listing.State.DRAFT
    payload["operation_id"] = (
        str(listing.operation_id) if listing.operation_id else None
    )
    payload["options"] = [
        {
            "id": option.pk,
            "name": option.name,
            "kind": option.kind,
            "required": option.required,
            "max_length": option.max_length,
            "sort_order": option.sort_order,
            "choices": [
                {
                    "id": choice.pk,
                    "label": choice.label,
                    "sort_order": choice.sort_order,
                }
                for choice in option.choices.all()
            ],
        }
        for option in listing.options.all()
    ]
    return payload


def serialize_management_kit(listing):
    items = []
    for item in listing.kit_items.all():
        variant = item.variant
        product = variant.product
        items.append(
            {
                "id": item.pk,
                "variant_id": variant.pk,
                "sku": variant.sku,
                "label": variant.label,
                "attributes": variant.attributes or {},
                "product_id": product.pk,
                "product_name": product.name,
                "product": {
                    "id": product.pk,
                    "name": product.name,
                },
                "quantity": item.quantity,
                "sort_order": item.sort_order,
            }
        )
    return {
        "id": listing.pk,
        "kind": listing.kind,
        "slug": listing.slug,
        "state": listing.state,
        "version": listing.version,
        "title": listing.kit_title,
        "description": listing.kit_description,
        "category": _category_payload_from_id(
            listing.kit_category_id
        ),
        "price": _money(listing.kit_price),
        **serialize_physical_profile(listing),
        "starts_at": _iso(listing.starts_at),
        "ends_at": _iso(listing.ends_at),
        "featured": listing.featured,
        "sort_order": listing.sort_order,
        "published_at": _iso(listing.published_at),
        "editable": listing.state == Listing.State.DRAFT,
        "operation_id": (
            str(listing.operation_id)
            if listing.operation_id
            else None
        ),
        "product": None,
        "image": (
            image_payload(listing.image, kit_management_image_url(listing))
            if listing.image_id is not None
            else None
        ),
        "images": kit_management_gallery_payload(listing),
        "items": items,
        "created_at": listing.created_at.isoformat(),
        "updated_at": listing.updated_at.isoformat(),
    }


def serialize_operation(receipt):
    """Receipt metadata only; never exposes the normalized payload itself."""
    return {
        "operation_id": str(receipt.operation_id),
        "kind": "create" if receipt.action == "create" else "action",
        "action": receipt.action,
        "listing_id": receipt.listing_id,
        "listing_kind": receipt.listing.kind,
        "resulting_version": receipt.resulting_version,
        "intent_signature": receipt.intent_signature,
        "current_version": receipt.listing.version,
    }


def paginated_payload(queryset, page, page_size, serializer):
    count, pages, items = paginate(queryset, page, page_size)
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "results": [serializer(item) for item in items],
    }
