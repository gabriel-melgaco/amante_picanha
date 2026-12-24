import re
import unicodedata
import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from categories.selectors import category_node
from shipping.physical import (
    PHYSICAL_FIELDS,
    PhysicalProfileValidation,
    normalize_physical_profile,
)

from .models import Product, StockMovement, Variant

NAME_MAX_LENGTH = 120
DESCRIPTION_MAX_LENGTH = 2000
LABEL_MAX_LENGTH = 80
SKU_MAX_LENGTH = 64
REASON_MAX_LENGTH = 500
ATTRIBUTES_MAX = 12
ATTRIBUTE_KEY_MAX = 40
ATTRIBUTE_VALUE_MAX = 120
BASE_PRICE_MAX = Decimal("9999999999.99")

PRODUCT_FIELDS = frozenset({"name", "description", "category", "is_active"})
VARIANT_FIELDS = frozenset(
    {
        "sku",
        "label",
        "attributes",
        "is_active",
        "base_price",
        *PHYSICAL_FIELDS,
    }
)
MOVEMENT_FIELDS = frozenset(
    {"type", "quantity", "target_balance", "reason", "operation_id"}
)
SKU_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._/-]*$")
BASE_PRICE_PATTERN = re.compile(r"^([+-]?)([0-9]+)(?:\.([0-9]+))?$")


class ProductError(Exception):
    """Base class for product domain refusals."""


class ProductValidationError(ProductError):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid product data.")


class ProductNotFound(ProductError):
    pass


class VariantNotFound(ProductError):
    pass


class SkuConflict(ProductError):
    pass


class OperationConflict(ProductError):
    pass


class InsufficientStock(ProductError):
    def __init__(self, available):
        self.available = available
        super().__init__("Insufficient stock.")


def _text(value, field, *, maximum, required):
    if not isinstance(value, str):
        raise ProductValidationError({field: ["Deve ser um texto."]})
    if "\x00" in value:
        raise ProductValidationError({field: ["Texto inválido."]})
    value = value.strip()
    if required and not value:
        raise ProductValidationError({field: ["Este campo é obrigatório."]})
    if len(value) > maximum:
        raise ProductValidationError({field: ["Texto muito longo."]})
    return value


def _boolean(value, field):
    if not isinstance(value, bool):
        raise ProductValidationError(
            {field: ["Deve ser verdadeiro ou falso."]}
        )
    return value


def _positive_id(value, field):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= 2**63 - 1
    ):
        raise ProductValidationError({field: ["ID inválido."]})
    return value


def normalize_sku(value):
    if not isinstance(value, str):
        raise ProductValidationError({"sku": ["Deve ser um texto."]})
    if "\x00" in value:
        raise ProductValidationError({"sku": ["Texto inválido."]})
    text = unicodedata.normalize("NFKC", value)
    text = "".join(text.split()).upper()
    if not text:
        raise ProductValidationError({"sku": ["Este campo é obrigatório."]})
    if len(text) > SKU_MAX_LENGTH:
        raise ProductValidationError({"sku": ["Texto muito longo."]})
    if not SKU_PATTERN.fullmatch(text):
        raise ProductValidationError(
            {"sku": ["Use letras, números, ponto, hífen, barra ou sublinhado."]}
        )
    return text


def normalize_base_price(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ProductValidationError(
            {"base_price": ["Deve ser um texto decimal."]}
        )
    match = BASE_PRICE_PATTERN.fullmatch(value)
    if match is None:
        raise ProductValidationError(
            {"base_price": ["Informe um decimal finito, como 189.90."]}
        )

    sign, whole, fraction = match.groups()
    parsed = Decimal(
        f"{sign}{whole}" + (f".{fraction}" if fraction is not None else "")
    )
    if parsed <= 0:
        raise ProductValidationError(
            {"base_price": ["O preço-base deve ser maior que zero."]}
        )
    if fraction is not None and len(fraction) > 2:
        raise ProductValidationError(
            {"base_price": ["Use no máximo duas casas decimais."]}
        )
    if (
        sign == "+"
        or fraction is None
        or len(fraction) != 2
        or (len(whole) > 1 and whole.startswith("0"))
    ):
        raise ProductValidationError(
            {"base_price": ["Informe o decimal no formato 189.90, sem sinal."]}
        )
    if parsed > BASE_PRICE_MAX:
        raise ProductValidationError(
            {
                "base_price": [
                    "O preço-base excede o limite de R$ 9.999.999.999,99."
                ]
            }
        )
    return parsed


def _attributes(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ProductValidationError(
            {"attributes": ["Envie os atributos como objeto."]}
        )
    if len(value) > ATTRIBUTES_MAX:
        raise ProductValidationError(
            {"attributes": ["Informe no máximo 12 atributos."]}
        )
    clean = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise ProductValidationError(
                {"attributes": ["Chaves e valores devem ser texto."]}
            )
        key = key.strip()
        item = item.strip()
        if not key or len(key) > ATTRIBUTE_KEY_MAX:
            raise ProductValidationError(
                {"attributes": ["Nome de atributo inválido."]}
            )
        if len(item) > ATTRIBUTE_VALUE_MAX:
            raise ProductValidationError(
                {"attributes": ["Valor de atributo muito longo."]}
            )
        if "\x00" in key or "\x00" in item:
            raise ProductValidationError(
                {"attributes": ["Texto inválido."]}
            )
        clean[key] = item
    return clean


def _operation_id(value):
    if not isinstance(value, str):
        raise ProductValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise ProductValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    if parsed.version not in (1, 3, 4, 5, 6, 7):
        raise ProductValidationError(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    return parsed


def _quantity(value):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProductValidationError(
            {"quantity": ["Informe um inteiro positivo."]}
        )
    if not 1 <= value <= 2**31 - 1:
        raise ProductValidationError(
            {"quantity": ["Informe um inteiro positivo."]}
        )
    return value


def _target_balance(value):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ProductValidationError(
            {"target_balance": ["Informe um saldo inteiro não negativo."]}
        )
    if not 0 <= value <= 2**31 - 1:
        raise ProductValidationError(
            {"target_balance": ["Informe um saldo inteiro não negativo."]}
        )
    return value


def _movement_type(value):
    allowed = {choice for choice, _ in StockMovement.Type.choices}
    if not isinstance(value, str) or value not in allowed:
        raise ProductValidationError(
            {"type": ["Escolha entrada, saída ou ajuste."]}
        )
    return value


def _category_for_new(category_id):
    _positive_id(category_id, "category")
    node = category_node(category_id)
    if node is None:
        raise ProductValidationError({"category": ["Categoria não encontrada."]})
    if not node.effective_active:
        raise ProductValidationError(
            {"category": ["Escolha uma categoria disponível."]}
        )
    return node.category


def _category_for_update(category_id, current):
    _positive_id(category_id, "category")
    if category_id == current.pk:
        return current
    return _category_for_new(category_id)


def create_product(
    *,
    name,
    description="",
    category,
    is_active=True,
):
    name = _text(name, "name", maximum=NAME_MAX_LENGTH, required=True)
    description = _text(
        description,
        "description",
        maximum=DESCRIPTION_MAX_LENGTH,
        required=False,
    )
    is_active = _boolean(is_active, "is_active")

    with transaction.atomic():
        selected = _category_for_new(category)
        return Product.objects.create(
            name=name,
            description=description,
            category=selected,
            is_active=is_active,
        )


def update_product(product_id, changes):
    unknown = set(changes) - PRODUCT_FIELDS
    if unknown:
        raise ProductValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise ProductValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )

    with transaction.atomic():
        product = (
            Product.objects.select_for_update()
            .filter(pk=product_id)
            .first()
        )
        if product is None:
            raise ProductNotFound("product not found")

        if "name" in changes:
            product.name = _text(
                changes["name"],
                "name",
                maximum=NAME_MAX_LENGTH,
                required=True,
            )
        if "description" in changes:
            product.description = _text(
                changes["description"],
                "description",
                maximum=DESCRIPTION_MAX_LENGTH,
                required=False,
            )
        if "category" in changes:
            product.category = _category_for_update(
                changes["category"], product.category
            )
        if "is_active" in changes:
            product.is_active = _boolean(changes["is_active"], "is_active")
        product.save()
        return product


def _locked_product(product_id):
    return (
        Product.objects.select_for_update()
        .filter(pk=product_id)
        .first()
    )


def create_variant(
    product_id,
    *,
    sku,
    label,
    attributes=None,
    is_active=True,
    base_price=None,
    shipping_weight_kg=None,
    shipping_length_cm=None,
    shipping_width_cm=None,
    shipping_height_cm=None,
):
    sku = normalize_sku(sku)
    label = _text(label, "label", maximum=LABEL_MAX_LENGTH, required=True)
    attributes = _attributes(attributes)
    is_active = _boolean(is_active, "is_active")
    base_price = normalize_base_price(base_price)
    physical_payload = {
        "shipping_weight_kg": shipping_weight_kg,
        "shipping_length_cm": shipping_length_cm,
        "shipping_width_cm": shipping_width_cm,
        "shipping_height_cm": shipping_height_cm,
    }
    try:
        physical = normalize_physical_profile(
            physical_payload, partial=True
        )
    except PhysicalProfileValidation as exc:
        raise ProductValidationError(exc.fields) from exc
    has_physical = any(
        value is not None for value in physical_payload.values()
    )

    with transaction.atomic():
        product = _locked_product(product_id)
        if product is None:
            raise ProductNotFound("product not found")
        if Variant.objects.filter(sku=sku).exists():
            raise SkuConflict("sku already exists")
        try:
            with transaction.atomic():
                return Variant.objects.create(
                    product=product,
                    sku=sku,
                    label=label,
                    attributes=attributes,
                    base_price=base_price,
                    is_active=is_active,
                    shipping_weight_kg=physical.weight_kg,
                    shipping_length_cm=physical.length_cm,
                    shipping_width_cm=physical.width_cm,
                    shipping_height_cm=physical.height_cm,
                    shipping_profile_updated_at=(
                        timezone.now() if has_physical else None
                    ),
                )
        except IntegrityError as exc:
            if Variant.objects.filter(sku=sku).exists():
                raise SkuConflict("sku already exists") from exc
            raise


def _active_offer_conflict(variant, new_base_price):
    """Is an active campaign's offer invalidated by the new base price?

    Callers must already hold the Product row lock: publication takes the
    same lock before it validates offers, so the two cannot interleave.
    """
    from listings.models import ListingVariant
    from listings.services import OCCUPYING_STATES

    offers = ListingVariant.objects.filter(
        variant_id=variant.pk,
        offer_price__isnull=False,
        listing__state__in=OCCUPYING_STATES,
    ).filter(
        Q(listing__ends_at__isnull=True)
        | Q(listing__ends_at__gt=timezone.now())
    )
    if new_base_price is None:
        return offers.exists()
    return offers.filter(offer_price__gte=new_base_price).exists()


def update_variant(product_id, variant_id, changes):
    unknown = set(changes) - VARIANT_FIELDS
    if unknown:
        raise ProductValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if not changes:
        raise ProductValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )

    with transaction.atomic():
        if "base_price" in changes:
            # Same lock order as listing publication: product, then variant.
            if (
                Product.objects.select_for_update()
                .filter(pk=product_id)
                .first()
                is None
            ):
                raise VariantNotFound("variant not found")
        variant = (
            Variant.objects.select_for_update()
            .filter(pk=variant_id, product_id=product_id)
            .first()
        )
        if variant is None:
            raise VariantNotFound("variant not found")

        if "sku" in changes:
            sku = normalize_sku(changes["sku"])
            if (
                Variant.objects.filter(sku=sku)
                .exclude(pk=variant.pk)
                .exists()
            ):
                raise SkuConflict("sku already exists")
            variant.sku = sku
        if "label" in changes:
            variant.label = _text(
                changes["label"],
                "label",
                maximum=LABEL_MAX_LENGTH,
                required=True,
            )
        if "attributes" in changes:
            variant.attributes = _attributes(changes["attributes"])
        if "base_price" in changes:
            new_base_price = normalize_base_price(changes["base_price"])
            if _active_offer_conflict(variant, new_base_price):
                raise ProductValidationError(
                    {
                        "base_price": [
                            "O preço-base não pode ficar menor ou igual à "
                            "oferta de um anúncio ativo."
                        ]
                    }
                )
            variant.base_price = new_base_price
        if "is_active" in changes:
            variant.is_active = _boolean(changes["is_active"], "is_active")
        physical_fields = [
            field for field in PHYSICAL_FIELDS if field in changes
        ]
        if physical_fields:
            try:
                physical = normalize_physical_profile(
                    {field: changes[field] for field in physical_fields},
                    partial=True,
                )
            except PhysicalProfileValidation as exc:
                raise ProductValidationError(exc.fields) from exc
            if "shipping_weight_kg" in changes:
                variant.shipping_weight_kg = physical.weight_kg
            if "shipping_length_cm" in changes:
                variant.shipping_length_cm = physical.length_cm
            if "shipping_width_cm" in changes:
                variant.shipping_width_cm = physical.width_cm
            if "shipping_height_cm" in changes:
                variant.shipping_height_cm = physical.height_cm
            variant.shipping_profile_updated_at = timezone.now()
        try:
            with transaction.atomic():
                variant.save()
        except IntegrityError as exc:
            if Variant.objects.filter(sku=variant.sku).exclude(
                pk=variant.pk
            ).exists():
                raise SkuConflict("sku already exists") from exc
            raise
        return variant


def _same_movement(existing, variant, movement_type, reason, *, quantity=None,
                   target_balance=None):
    if (
        existing.variant_id != variant.pk
        or existing.movement_type != movement_type
        or existing.reason != reason
    ):
        return False
    if movement_type == StockMovement.Type.ADJUST:
        return existing.resulting_balance == target_balance
    return existing.quantity == quantity


def record_movement(
    *,
    product_id,
    variant_id,
    movement_type,
    reason,
    operator,
    operation_id,
    quantity=None,
    target_balance=None,
):
    movement_type = _movement_type(movement_type)
    if operator is None:
        raise ProductValidationError(
            {"operator": ["Operador obrigatório para movimentação manual."]}
        )
    reason = _text(
        reason,
        "reason",
        maximum=REASON_MAX_LENGTH,
        required=True,
    )
    operation_id = _operation_id(operation_id)

    if movement_type == StockMovement.Type.ADJUST:
        if target_balance is None:
            raise ProductValidationError(
                {"target_balance": ["Informe o saldo contado."]}
            )
        if quantity is not None:
            raise ProductValidationError(
                {"quantity": ["Não envie quantidade em um ajuste."]}
            )
        target = _target_balance(target_balance)
        amount = None
    else:
        if quantity is None:
            raise ProductValidationError(
                {"quantity": ["Informe a quantidade."]}
            )
        if target_balance is not None:
            raise ProductValidationError(
                {"target_balance": ["Use o saldo contado apenas no ajuste."]}
            )
        amount = _quantity(quantity)
        target = None

    with transaction.atomic():
        variant = (
            Variant.objects.select_for_update()
            .filter(pk=variant_id, product_id=product_id)
            .first()
        )
        if variant is None:
            raise VariantNotFound("variant not found")

        existing = StockMovement.objects.filter(
            operation_id=operation_id
        ).first()
        if existing is not None:
            if _same_movement(
                existing,
                variant,
                movement_type,
                reason,
                quantity=amount,
                target_balance=target,
            ):
                return existing, False
            raise OperationConflict("operation already used")

        from orders.availability import reserved_stock_for_variant

        previous = variant.stock_quantity
        reserved = reserved_stock_for_variant(
            variant.pk, now=timezone.now()
        )
        available = max(previous - reserved, 0)
        if movement_type == StockMovement.Type.IN:
            delta = amount
        elif movement_type == StockMovement.Type.OUT:
            if amount > available:
                raise InsufficientStock(available)
            delta = -amount
        else:
            if target < reserved:
                raise InsufficientStock(available)
            delta = target - previous

        if delta == 0:
            field = (
                "target_balance"
                if movement_type == StockMovement.Type.ADJUST
                else "quantity"
            )
            raise ProductValidationError(
                {field: ["O saldo informado já confere."]}
            )
        resulting = previous + delta
        if resulting < 0:
            raise InsufficientStock(available)

        try:
            with transaction.atomic():
                movement = StockMovement.objects.create(
                    variant=variant,
                    movement_type=movement_type,
                    quantity=abs(delta),
                    delta=delta,
                    previous_balance=previous,
                    resulting_balance=resulting,
                    reason=reason,
                    operator=operator,
                    origin=StockMovement.Origin.MANUAL,
                    operation_id=operation_id,
                )
        except IntegrityError as exc:
            existing = StockMovement.objects.filter(
                operation_id=operation_id
            ).first()
            if existing is not None and _same_movement(
                existing,
                variant,
                movement_type,
                reason,
                quantity=amount,
                target_balance=target,
            ):
                return existing, False
            raise OperationConflict("operation already used") from exc

        variant.stock_quantity = resulting
        variant.save(update_fields=["stock_quantity", "updated_at"])
        return movement, True


def consume_reserved_stock(
    *,
    variant_id,
    reservation_id,
    quantity,
    reason,
    operation_id,
    minimum_resulting=0,
):
    """Automatic physical exit for one paid reservation, without fake operator.

    The caller owns the surrounding transaction and order locks. Each
    reservation maps to at most one StockMovement through ``reservation_id``.
    """
    if reservation_id is None:
        raise ProductValidationError(
            {"reservation_id": ["Reserva obrigatória."]}
        )
    quantity = _quantity(quantity)
    reason = _text(
        reason,
        "reason",
        maximum=REASON_MAX_LENGTH,
        required=True,
    )
    operation_id = _operation_id(operation_id)
    try:
        minimum_resulting = int(minimum_resulting)
    except (TypeError, ValueError):
        minimum_resulting = 0
    minimum_resulting = max(0, minimum_resulting)

    with transaction.atomic():
        variant = (
            Variant.objects.select_for_update()
            .filter(pk=variant_id)
            .first()
        )
        if variant is None:
            raise VariantNotFound("variant not found")
        existing = StockMovement.objects.filter(
            reservation_id=reservation_id
        ).first()
        if existing is not None:
            if (
                existing.variant_id == variant.pk
                and existing.movement_type == StockMovement.Type.OUT
                and existing.quantity == quantity
                and existing.origin == StockMovement.Origin.ORDER_PAYMENT
                and existing.operator_id is None
            ):
                return existing, False
            raise OperationConflict("reservation already consumed")
        if StockMovement.objects.filter(operation_id=operation_id).exists():
            raise OperationConflict("operation already used")

        previous = variant.stock_quantity
        if quantity > previous:
            raise InsufficientStock(previous)
        resulting = previous - quantity
        if resulting < minimum_resulting or resulting < 0:
            raise InsufficientStock(max(previous - minimum_resulting, 0))
        movement = StockMovement.objects.create(
            variant=variant,
            movement_type=StockMovement.Type.OUT,
            quantity=quantity,
            delta=-quantity,
            previous_balance=previous,
            resulting_balance=resulting,
            reason=reason,
            operator=None,
            origin=StockMovement.Origin.ORDER_PAYMENT,
            reservation_id=reservation_id,
            operation_id=operation_id,
        )
        variant.stock_quantity = resulting
        variant.save(update_fields=["stock_quantity", "updated_at"])
        return movement, True
