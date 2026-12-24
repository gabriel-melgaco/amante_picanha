import json
import math

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.urls import reverse

from accounts.views import private_json
from shipping.physical import (
    PHYSICAL_FIELDS,
    PhysicalProfileValidation,
    normalize_physical_profile,
    serialize_physical_profile,
)

from .gallery import active_gallery_assets
from .selectors import product_category_node
from .services import ProductValidationError, normalize_base_price

PRODUCT_CREATE_FIELDS = frozenset(
    {"name", "description", "category", "is_active"}
)
PRODUCT_PATCH_FIELDS = PRODUCT_CREATE_FIELDS
VARIANT_CREATE_FIELDS = frozenset(
    {
        "sku",
        "label",
        "attributes",
        "is_active",
        "base_price",
        *PHYSICAL_FIELDS,
    }
)
VARIANT_PATCH_FIELDS = VARIANT_CREATE_FIELDS
MOVEMENT_FIELDS = frozenset(
    {"type", "quantity", "target_balance", "reason", "operation_id"}
)
KNOWN_ERROR_FIELDS = frozenset(
    {
        "name",
        "description",
        "category",
        "is_active",
        "sku",
        "label",
        "attributes",
        "base_price",
        *PHYSICAL_FIELDS,
        "type",
        "quantity",
        "target_balance",
        "reason",
        "operation_id",
        "image",
        "page",
        "page_size",
        "q",
        "ordering",
        "non_field_errors",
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

    limit = getattr(settings, "PRODUCTS_API_MAX_BODY_BYTES", 16384)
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


def _check_text(data, field, required=False, maximum=None):
    if field not in data:
        if required:
            return {field: ["Este campo é obrigatório."]}
        return {}
    value = data[field]
    if not isinstance(value, str):
        return {field: ["Deve ser um texto."]}
    if "\x00" in value:
        return {field: ["Texto inválido."]}
    if required and not value.strip():
        return {field: ["Este campo é obrigatório."]}
    if maximum is not None and len(value.strip()) > maximum:
        return {field: ["Texto muito longo."]}
    return {}


def _check_id(data, field, required=False):
    if field not in data:
        if required:
            return {field: ["Este campo é obrigatório."]}
        return {}
    value = data[field]
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= 2**63 - 1
    ):
        return {field: ["ID inválido."]}
    return {}


def validate_product_payload(data, *, create):
    allowed = PRODUCT_CREATE_FIELDS if create else PRODUCT_PATCH_FIELDS
    if any(field not in allowed for field in data):
        return {"non_field_errors": [UNKNOWN_MESSAGE]}
    if not create and not data:
        return {"non_field_errors": ["Nenhum campo para atualizar."]}

    errors = {}
    errors.update(_check_text(data, "name", required=create, maximum=120))
    errors.update(_check_text(data, "description", maximum=2000))
    errors.update(_check_id(data, "category", required=create))
    if "is_active" in data and not isinstance(data["is_active"], bool):
        errors["is_active"] = ["Deve ser verdadeiro ou falso."]
    return errors


def validate_variant_payload(data, *, create):
    allowed = VARIANT_CREATE_FIELDS if create else VARIANT_PATCH_FIELDS
    if any(field not in allowed for field in data):
        return {"non_field_errors": [UNKNOWN_MESSAGE]}
    if not create and not data:
        return {"non_field_errors": ["Nenhum campo para atualizar."]}

    errors = {}
    errors.update(_check_text(data, "sku", required=create, maximum=64))
    errors.update(_check_text(data, "label", required=create, maximum=80))
    if "attributes" in data:
        value = data["attributes"]
        if not isinstance(value, dict):
            errors["attributes"] = ["Envie os atributos como objeto."]
        elif len(value) > 12:
            errors["attributes"] = ["Informe no máximo 12 atributos."]
        else:
            for key, item in value.items():
                if not isinstance(key, str) or not isinstance(item, str):
                    errors["attributes"] = [
                        "Chaves e valores devem ser texto."
                    ]
                    break
                if not key.strip() or len(key.strip()) > 40:
                    errors["attributes"] = ["Nome de atributo inválido."]
                    break
                if len(item.strip()) > 120:
                    errors["attributes"] = ["Valor de atributo muito longo."]
                    break
                if "\x00" in key or "\x00" in item:
                    errors["attributes"] = ["Texto inválido."]
                    break
    if "base_price" in data:
        try:
            normalize_base_price(data["base_price"])
        except ProductValidationError as exc:
            errors.update(exc.fields)
    physical_data = {
        field: data[field] for field in PHYSICAL_FIELDS if field in data
    }
    if physical_data:
        try:
            normalize_physical_profile(physical_data, partial=True)
        except PhysicalProfileValidation as exc:
            errors.update(exc.fields)
    if "is_active" in data and not isinstance(data["is_active"], bool):
        errors["is_active"] = ["Deve ser verdadeiro ou falso."]
    return errors


def validate_movement_payload(data):
    if any(field not in MOVEMENT_FIELDS for field in data):
        return {"non_field_errors": [UNKNOWN_MESSAGE]}

    errors = {}
    movement_type = data.get("type")
    if (
        not isinstance(movement_type, str)
        or movement_type not in {"in", "out", "adjust"}
    ):
        errors["type"] = ["Escolha entrada, saída ou ajuste."]
    elif movement_type == "adjust":
        if "target_balance" not in data:
            errors["target_balance"] = ["Informe o saldo contado."]
        elif (
            not isinstance(data["target_balance"], int)
            or isinstance(data["target_balance"], bool)
            or not 0 <= data["target_balance"] <= 2**31 - 1
        ):
            errors["target_balance"] = [
                "Informe um saldo inteiro não negativo."
            ]
        if "quantity" in data:
            errors["quantity"] = ["Não envie quantidade em um ajuste."]
    else:
        if "quantity" not in data:
            errors["quantity"] = ["Informe a quantidade."]
        elif (
            not isinstance(data["quantity"], int)
            or isinstance(data["quantity"], bool)
            or not 1 <= data["quantity"] <= 2**31 - 1
        ):
            errors["quantity"] = ["Informe um inteiro positivo."]
        if "target_balance" in data:
            errors["target_balance"] = [
                "Use o saldo contado apenas no ajuste."
            ]

    errors.update(_check_text(data, "reason", required=True, maximum=500))
    if "operation_id" not in data:
        errors["operation_id"] = ["Identificador da operação obrigatório."]
    elif not isinstance(data["operation_id"], str):
        errors["operation_id"] = ["Identificador da operação inválido."]
    return errors


def build_product_values(data):
    return {field: data[field] for field in PRODUCT_CREATE_FIELDS if field in data}


def build_variant_values(data):
    return {
        field: data[field] for field in VARIANT_CREATE_FIELDS if field in data
    }


def parse_pagination(request):
    raw_page = request.GET.get("page", "1")
    raw_size = request.GET.get("page_size", "20")
    try:
        page = int(raw_page)
        page_size = int(raw_size)
    except (TypeError, ValueError):
        return None, None, field_error_response(
            {"page": ["Use números inteiros para página e tamanho."]}
        )
    if page < 1:
        return None, None, field_error_response(
            {"page": ["A página deve ser no mínimo 1."]}
        )
    if not 1 <= page_size <= 100:
        return None, None, field_error_response(
            {"page_size": ["Use um tamanho entre 1 e 100."]}
        )
    return page, page_size, None


def paginate(queryset, page, page_size):
    count = queryset.count()
    pages = math.ceil(count / page_size) if count else 0
    start = (page - 1) * page_size
    return count, pages, list(queryset[start:start + page_size])


def _category_payload(node):
    if node is None:
        return {
            "id": None,
            "name": "Categoria indisponível",
            "path": "",
            "effective_active": False,
            "blocked_by": None,
        }
    blocked = node.blocked_by
    return {
        "id": node.category.pk,
        "name": node.category.name,
        "path": " / ".join(item.name for item in node.path),
        "effective_active": node.effective_active,
        "blocked_by": (
            {"id": blocked.pk, "name": blocked.name}
            if blocked is not None
            else None
        ),
    }


def image_payload(asset, url):
    if asset is None:
        return None
    return {
        "id": asset.pk,
        "operation_id": str(asset.operation_id),
        "url": url,
        "width": asset.width,
        "height": asset.height,
        "content_type": asset.content_type,
        "byte_size": asset.byte_size,
        "created_at": asset.created_at.isoformat(),
    }


def product_image_url(product):
    if product.image_id is None:
        return None
    return f"{reverse('products_management:image', args=[product.pk])}?v={product.image_id}"


def product_image_asset_url(product, asset):
    return (
        f"{reverse('products_management:image', args=[product.pk])}"
        f"?v={asset.pk}"
    )


def product_gallery_payload(product):
    assets = getattr(product, "active_gallery", None)
    if assets is None:
        assets = active_gallery_assets(product)
    return [
        image_payload(asset, product_image_asset_url(product, asset))
        for asset in assets
    ]


def variant_image_url(product_id, variant):
    if variant.image_id is None:
        return None
    return (
        f"{reverse('products_management:variant_image', args=[product_id, variant.pk])}"
        f"?v={variant.image_id}"
    )


def serialize_variant(variant):
    return {
        "id": variant.pk,
        "product_id": variant.product_id,
        "sku": variant.sku,
        "label": variant.label,
        "attributes": variant.attributes or {},
        "base_price": (
            format(variant.base_price, ".2f")
            if variant.base_price is not None
            else None
        ),
        **serialize_physical_profile(variant),
        "is_active": variant.is_active,
        "stock_quantity": variant.stock_quantity,
        "image": image_payload(
            variant.image,
            variant_image_url(variant.product_id, variant),
        ),
        "created_at": variant.created_at.isoformat(),
        "updated_at": variant.updated_at.isoformat(),
    }


def serialize_product(product, *, nodes=None, variants=None):
    node = product_category_node(product, nodes)
    variant_count = getattr(product, "variant_count", None)
    payload = {
        "id": product.pk,
        "name": product.name,
        "description": product.description,
        "category": _category_payload(node),
        "image": image_payload(product.image, product_image_url(product)),
        "images": product_gallery_payload(product),
        "is_active": product.is_active,
        "variant_count": (
            variant_count
            if variant_count is not None
            else len(variants) if variants is not None else 0
        ),
        "created_at": product.created_at.isoformat(),
        "updated_at": product.updated_at.isoformat(),
    }
    if variants is not None:
        payload["variants"] = [serialize_variant(variant) for variant in variants]
    return payload


def serialize_movement(movement):
    operator = movement.operator
    return {
        "id": movement.pk,
        "variant_id": movement.variant_id,
        "type": movement.movement_type,
        "quantity": movement.quantity,
        "delta": movement.delta,
        "previous_balance": movement.previous_balance,
        "resulting_balance": movement.resulting_balance,
        "reason": movement.reason,
        "operator": (
            {
                "id": operator.pk,
                "email": operator.email,
                "display_name": operator.get_full_name().strip() or operator.email,
            }
            if operator is not None
            else None
        ),
        "origin": movement.origin,
        "reservation_id": movement.reservation_id,
        "operation_id": str(movement.operation_id),
        "created_at": movement.created_at.isoformat(),
    }
