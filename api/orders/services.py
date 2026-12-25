import copy
import hashlib
import json
import time
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from clients.models import Address, ClientProfile
from clients.services import (
    InactiveAccount,
    ProfileIncomplete,
    ProfileNotFound,
    review_checkout_selection,
)
from listings.models import (
    Listing,
    ListingKitItem,
    ListingOption,
    ListingOptionChoice,
    ListingVariant,
)
from products.models import Product, Variant
from shipping.errors import ShippingValidationError
from shipping.models import (
    DispatchBox,
    MelhorEnvioCompany,
    MelhorEnvioService,
    ShippingOrigin,
    ShippingQuote,
    ShippingQuoteOption,
    ShippingSettings,
)
from shipping.quote_services import (
    build_quote_candidate,
    build_quote_state,
    candidate_has_same_contract,
    candidate_option_snapshot,
    get_owned_quote,
    persist_quote_candidate,
    quote_is_expired,
    quote_items_payload,
    snapshot_address,
)
from shipping.services import _lock_config, get_shipping_settings

from .models import (
    CommercialLimitReservation,
    Order,
    OrderEmailNotification,
    OrderItem,
    OrderItemComponent,
    OrderOperation,
    StockReservation,
)
from .notifications import queue_order_email

CREATE_FIELDS = frozenset({"quote_id", "service_id", "operation_id"})
MAX_MONEY = Decimal("9999999999.99")


class OrderError(Exception):
    """Base local-order refusal."""


class OrderValidationError(OrderError):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid order data.")


class OrderNotFound(OrderError):
    pass


class ShippingQuoteNotFound(OrderError):
    pass


class OrderConflict(OrderError):
    def __init__(self, code, detail, *, quote=None, retry_after=None):
        self.code = code
        self.detail = detail
        self.quote = quote
        self.retry_after = retry_after
        super().__init__(detail)


class _QuoteChangedDuringCommit(Exception):
    pass


class _QuoteExpiredDuringCommit(Exception):
    pass


def _now():
    return timezone.now()


def _positive_uuid(value, field):
    if not isinstance(value, str):
        raise OrderValidationError({field: ["Identificador inválido."]})
    try:
        parsed = uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise OrderValidationError({field: ["Identificador inválido."]}) from None
    return parsed


def parse_order_create_payload(data):
    if not isinstance(data, dict):
        raise OrderValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    if set(data) - CREATE_FIELDS:
        raise OrderValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    errors = {}
    try:
        quote_id = _positive_uuid(data.get("quote_id"), "quote_id")
    except OrderValidationError as exc:
        errors.update(exc.fields)
        quote_id = None
    try:
        operation_id = _positive_uuid(
            data.get("operation_id"), "operation_id"
        )
    except OrderValidationError as exc:
        errors.update(exc.fields)
        operation_id = None
    service_id = data.get("service_id")
    if (
        not isinstance(service_id, int)
        or isinstance(service_id, bool)
        or not 1 <= service_id <= 2**63 - 1
    ):
        errors["service_id"] = ["Serviço de frete inválido."]
    if errors:
        raise OrderValidationError(errors)
    return quote_id, service_id, operation_id


def order_intent_signature(quote_id, service_id):
    if isinstance(quote_id, str):
        quote_id = uuid.UUID(quote_id)
    payload = {
        "version": 1,
        "quote_id": str(quote_id),
        "service_id": int(service_id),
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_order_uuid(value):
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _validate_active_profile(user):
    User = get_user_model()
    if not User.objects.filter(pk=user.pk, is_active=True).exists():
        raise InactiveAccount("Only an active account can create orders.")
    profile = ClientProfile.objects.filter(user_id=user.pk).first()
    if profile is None:
        raise ProfileNotFound("A confirmed commercial profile is required.")
    errors = []
    try:
        profile.full_clean(validate_unique=False, validate_constraints=False)
    except ValidationError as exc:
        if hasattr(exc, "message_dict"):
            errors.extend(exc.message_dict.keys())
        else:
            errors.append("non_field_errors")
    if not profile.phone:
        errors.append("phone")
    if errors:
        raise ProfileIncomplete(tuple(dict.fromkeys(errors)))
    return profile


def _lease_seconds():
    try:
        return max(
            1, int(getattr(settings, "ORDERS_OPERATION_LEASE_SECONDS", 120))
        )
    except (TypeError, ValueError):
        return 120


def _wait_seconds():
    try:
        return max(
            0.0,
            float(getattr(settings, "ORDERS_OPERATION_WAIT_SECONDS", 8.0)),
        )
    except (TypeError, ValueError):
        return 8.0


def _load_operation(user_id, operation_id):
    return (
        OrderOperation.objects.select_related("order")
        .filter(user_id=user_id, operation_id=operation_id)
        .first()
    )


def _acquire_or_wait_operation(user, operation_id, signature):
    """Return (order, None) for replay or (None, lease_token) to execute."""
    deadline = time.monotonic() + _wait_seconds()
    while True:
        now = _now()
        token = uuid.uuid4()
        retry = False
        with transaction.atomic():
            operation = (
                OrderOperation.objects.select_for_update()
                .filter(user_id=user.pk, operation_id=operation_id)
                .first()
            )
            if operation is None:
                try:
                    with transaction.atomic():
                        OrderOperation.objects.create(
                            user=user,
                            operation_id=operation_id,
                            intent_signature=signature,
                            status=OrderOperation.Status.PENDING,
                            lease_token=token,
                            lease_expires_at=now
                            + timedelta(seconds=_lease_seconds()),
                            attempt_count=1,
                        )
                    return None, token
                except IntegrityError:
                    retry = True
            elif operation.intent_signature != signature:
                raise OrderConflict(
                    "order_operation_conflict",
                    "Esta operação já foi usada com outra intenção.",
                )
            elif operation.status == OrderOperation.Status.COMPLETED:
                if operation.order is None:
                    raise OrderConflict(
                        "order_operation_conflict",
                        "O recibo da operação está incompleto.",
                    )
                return operation.order, None
            elif (
                operation.lease_expires_at is not None
                and operation.lease_expires_at > now
            ):
                pass
            else:
                operation.lease_token = token
                operation.lease_expires_at = now + timedelta(seconds=_lease_seconds())
                operation.attempt_count += 1
                operation.save(
                    update_fields=[
                        "lease_token",
                        "lease_expires_at",
                        "attempt_count",
                        "updated_at",
                    ]
                )
                return None, token
        if retry:
            time.sleep(0.01)
            continue
        if time.monotonic() >= deadline:
            raise OrderConflict(
                "order_operation_in_progress",
                "A confirmação deste pedido ainda está em andamento. Tente novamente.",
                retry_after=1,
            )
        remaining = deadline - time.monotonic()
        time.sleep(min(0.05, max(0.0, remaining)))


def _release_owned_pending_operation(user, operation_id, token):
    """Release only this attempt's lease; the intent receipt stays unique."""
    if token is None:
        return
    try:
        with transaction.atomic():
            operation = (
                OrderOperation.objects.select_for_update()
                .filter(
                    user_id=user.pk,
                    operation_id=operation_id,
                    status=OrderOperation.Status.PENDING,
                    lease_token=token,
                )
                .first()
            )
            if operation is not None:
                operation.lease_token = None
                operation.lease_expires_at = None
                operation.save(
                    update_fields=[
                        "lease_token",
                        "lease_expires_at",
                        "updated_at",
                    ]
                )
    except Exception:
        # Cleanup must never hide the original refusal; the lease expires.
        return


def _candidate_or_item_conflict(user, address_id, lines, *, now):
    try:
        return build_quote_candidate(
            user, address_id, lines, now=now
        )
    except ShippingValidationError:
        raise OrderConflict(
            "shipping_quote_item_unavailable",
            "Um ou mais itens da cotação não estão disponíveis para recotação.",
        ) from None


def _quote_lines(quote):
    try:
        items = quote_items_payload(quote)
        _address_id, lines = parse_quote_lines_payload(quote.address_id, items)
        return lines
    except (ValueError, TypeError, ShippingValidationError):
        raise OrderConflict(
            "shipping_quote_item_unavailable",
            "Um ou mais itens da cotação não estão disponíveis.",
        ) from None


def parse_quote_lines_payload(address_id, items):
    from shipping.quote_services import parse_quote_payload

    return parse_quote_payload({"address_id": address_id, "items": items})


def _option_matches_snapshot(option, snapshot):
    return (
        option.service_id == snapshot["service_id"]
        and option.service_external_id == snapshot["service_external_id"]
        and option.company_external_id == snapshot["company_external_id"]
        and option.service_name == snapshot["service_name"]
        and option.company_name == snapshot["company_name"]
        and option.custom_price == snapshot["custom_price"]
        and option.original_price == snapshot["original_price"]
        and option.custom_delivery_time == snapshot["custom_delivery_time"]
        and option.original_delivery_time
        == snapshot["original_delivery_time"]
        and option.provider_packages == snapshot["provider_packages"]
        and option.packages_link == snapshot["packages_link"]
    )


def _buyer_snapshot(profile):
    return {
        "person_type": profile.person_type,
        "document": profile.document,
        "full_name": profile.full_name,
        "legal_name": profile.legal_name,
        "trade_name": profile.trade_name,
        "responsible_name": profile.responsible_name,
        "phone": profile.phone,
    }


def _lock_creation_dependencies(user, quote, lines):
    """Lock account/address, catalog, commercial and packing inputs in order."""
    User = get_user_model()
    if (
        User.objects.select_for_update()
        .filter(pk=user.pk, is_active=True)
        .first()
        is None
    ):
        raise InactiveAccount("Only an active account can create orders.")

    profile = (
        ClientProfile.objects.select_for_update()
        .filter(user_id=user.pk)
        .first()
    )
    if profile is not None:
        Address.objects.select_for_update().filter(
            pk=quote.address_id, profile_id=profile.pk
        ).first()

    listing_ids = sorted({line["listing_id"] for line in lines})
    kit_listing_ids = sorted(
        {line["listing_id"] for line in lines if line["kind"] == "kit"}
    )
    single_variant_ids = {
        line["variant_id"] for line in lines if line["kind"] == "single"
    }
    current_kit_variant_ids = set(
        ListingKitItem.objects.filter(
            listing_id__in=kit_listing_ids
        ).values_list("variant_id", flat=True)
    )
    all_variant_ids = single_variant_ids | current_kit_variant_ids
    variant_products = dict(
        Variant.objects.filter(pk__in=all_variant_ids).values_list(
            "pk", "product_id"
        )
    )
    listing_products = set(
        Listing.objects.filter(
            pk__in=listing_ids, product_id__isnull=False
        ).values_list("product_id", flat=True)
    )
    product_ids = listing_products | set(variant_products.values())

    list(
        Product.objects.select_for_update()
        .filter(pk__in=product_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        Variant.objects.select_for_update()
        .filter(pk__in=all_variant_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        Listing.objects.select_for_update()
        .filter(pk__in=listing_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        ListingVariant.objects.select_for_update()
        .filter(listing_id__in=listing_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    stable_kit_variant_ids = set(
        ListingKitItem.objects.filter(
            listing_id__in=kit_listing_ids
        ).values_list("variant_id", flat=True)
    )
    if not stable_kit_variant_ids.issubset(all_variant_ids):
        raise _QuoteChangedDuringCommit()
    list(
        ListingKitItem.objects.select_for_update()
        .filter(listing_id__in=kit_listing_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    option_ids = list(
        ListingOption.objects.select_for_update()
        .filter(listing_id__in=listing_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        ListingOptionChoice.objects.select_for_update()
        .filter(option_id__in=option_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )

    _lock_config()
    if (
        ShippingSettings.objects.select_for_update()
        .filter(pk=1)
        .first()
        is None
    ):
        get_shipping_settings()
    ShippingOrigin.objects.select_for_update().filter(pk=1).first()
    list(
        DispatchBox.objects.select_for_update()
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        MelhorEnvioCompany.objects.select_for_update()
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    list(
        MelhorEnvioService.objects.select_for_update()
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def _commit_order(
    *,
    user,
    operation_id,
    signature,
    token,
    quote,
    option,
    candidate,
    option_snapshot,
    service_id,
    lines,
):
    now = _now()
    with transaction.atomic():
        operation = (
            OrderOperation.objects.select_for_update()
            .filter(user_id=user.pk, operation_id=operation_id)
            .first()
        )
        if operation is None or operation.status != OrderOperation.Status.PENDING:
            raise OrderConflict(
                "order_operation_in_progress",
                "A confirmação deste pedido foi retomada em outra tentativa.",
            )
        if operation.intent_signature != signature:
            raise OrderConflict(
                "order_operation_conflict",
                "Esta operação já foi usada com outra intenção.",
            )
        if operation.lease_token != token:
            raise OrderConflict(
                "order_operation_in_progress",
                "A confirmação deste pedido foi retomada em outra tentativa.",
            )

        quote_locked = (
            ShippingQuote.objects.select_for_update()
            .filter(pk=quote.pk, user_id=user.pk)
            .first()
        )
        if quote_locked is None:
            raise ShippingQuoteNotFound()
        if quote_locked.expires_at <= now:
            raise _QuoteExpiredDuringCommit()
        option_locked = (
            ShippingQuoteOption.objects.select_for_update()
            .filter(
                pk=option.pk,
                quote=quote_locked,
                service_external_id=service_id,
            )
            .first()
        )
        if option_locked is None:
            raise OrderConflict(
                "shipping_quote_option_unavailable",
                "A opção de frete escolhida não está disponível nesta cotação.",
            )

        _lock_creation_dependencies(user, quote_locked, lines)
        now = _now()
        if quote_locked.expires_at <= now:
            raise _QuoteExpiredDuringCommit()
        review = review_checkout_selection(user, quote_locked.address_id)
        fresh = build_quote_state(
            user, quote_locked.address_id, lines, now=now
        )
        if (
            fresh["fingerprint"] != candidate["fingerprint"]
            or fresh["fingerprint"] != quote_locked.fingerprint
            or fresh["composition"] != candidate["composition"]
            or fresh["composition"] != quote_locked.composition
            or fresh["local_boxes"] != candidate["local_boxes"]
            or fresh["local_boxes"] != quote_locked.local_boxes
            or fresh["subtotal"] != candidate["subtotal"]
            or fresh["subtotal"] != quote_locked.subtotal
            or fresh["packing_algorithm_version"]
            != candidate["packing_algorithm_version"]
            or fresh["packing_settings_version"]
            != candidate["packing_settings_version"]
            or fresh["enabled_service_snapshot"]
            != candidate["enabled_service_snapshot"]
        ):
            raise _QuoteChangedDuringCommit()
        if option_snapshot is None or not _option_matches_snapshot(
            option_locked, option_snapshot
        ):
            raise _QuoteChangedDuringCommit()

        if quote_locked.expires_at <= now:
            raise _QuoteExpiredDuringCommit()
        shipping_amount = option_locked.custom_price.quantize(
            Decimal("0.01")
        )
        subtotal = fresh["subtotal"].quantize(Decimal("0.01"))
        total = (subtotal + shipping_amount).quantize(Decimal("0.01"))
        if (
            subtotal < 0
            or shipping_amount < 0
            or total <= 0
            or total > MAX_MONEY
        ):
            raise OrderConflict(
                "order_amount_unavailable",
                "O valor deste pedido excede o limite permitido.",
            )
        reservation_expires_at = now + timedelta(
            minutes=max(1, int(fresh["shipping_settings"].reservation_minutes))
        )
        service_snapshot = {
            "service_external_id": option_locked.service_external_id,
            "company_external_id": option_locked.company_external_id,
            "service_name": option_locked.service_name,
            "company_name": option_locked.company_name,
            "custom_price": format(option_locked.custom_price, ".2f"),
            "original_price": format(option_locked.original_price, ".2f"),
            "custom_delivery_time": option_locked.custom_delivery_time,
            "original_delivery_time": option_locked.original_delivery_time,
        }
        order = Order.objects.create(
            user_id=user.pk,
            quote=quote_locked,
            quote_option=option_locked,
            address=review.address,
            status=Order.Status.AWAITING_PAYMENT,
            fulfillment_method=Order.FulfillmentMethod.CARRIER_DELIVERY,
            buyer_snapshot=_buyer_snapshot(review.profile),
            address_snapshot=snapshot_address(review.address),
            service_snapshot=service_snapshot,
            local_boxes_snapshot=copy.deepcopy(fresh["local_boxes"]),
            provider_packages_snapshot=copy.deepcopy(
                option_locked.provider_packages
            ),
            packages_link_snapshot=copy.deepcopy(
                option_locked.packages_link
            ),
            quote_fingerprint=quote_locked.fingerprint,
            packing_algorithm_version=fresh["packing_algorithm_version"],
            packing_settings_version=fresh["packing_settings_version"],
            subtotal=subtotal,
            shipping_amount=shipping_amount,
            total=total,
            reservation_expires_at=reservation_expires_at,
        )
        for index, line in enumerate(fresh["resolved"]):
            composition_line = fresh["composition"][index]
            is_single = line["kind"] == "single"
            item = OrderItem.objects.create(
                order=order,
                sort_order=index,
                kind=line["kind"],
                listing_id=line["listing"].pk,
                variant=line["variant"] if is_single else None,
                listing_variant=line["listing_variant"] if is_single else None,
                name=line["name"],
                sku=line["sku"] or "",
                variant_label=line["variant_label"],
                quantity=line["quantity"],
                unit_price=line["unit_price"].quantize(Decimal("0.01")),
                total_price=(
                    line["unit_price"] * line["quantity"]
                ).quantize(Decimal("0.01")),
                options=copy.deepcopy(line["options"]),
                physical_snapshot=copy.deepcopy(
                    composition_line.get("physical", {})
                ),
            )
            if is_single:
                StockReservation.objects.create(
                    order=order,
                    order_item=item,
                    component=None,
                    variant=line["variant"],
                    quantity=line["quantity"],
                    status=StockReservation.Status.ACTIVE,
                    expires_at=reservation_expires_at,
                )
                entry = line["listing_variant"]
                if entry.commercial_limit is not None:
                    CommercialLimitReservation.objects.create(
                        order=order,
                        order_item=item,
                        listing_variant=entry,
                        quantity=line["quantity"],
                        status=CommercialLimitReservation.Status.ACTIVE,
                        expires_at=reservation_expires_at,
                    )
            else:
                for kit_component in line["kit_items"]:
                    component_variant = kit_component.variant
                    component = OrderItemComponent.objects.create(
                        order_item=item,
                        variant=component_variant,
                        product_id=component_variant.product_id,
                        product_name=component_variant.product.name[:120],
                        sku=component_variant.sku[:64],
                        variant_label=component_variant.label[:80],
                        quantity=kit_component.quantity,
                    )
                    StockReservation.objects.create(
                        order=order,
                        order_item=item,
                        component=component,
                        variant=component_variant,
                        quantity=line["quantity"] * kit_component.quantity,
                        status=StockReservation.Status.ACTIVE,
                        expires_at=reservation_expires_at,
                    )
        operation.status = OrderOperation.Status.COMPLETED
        operation.order = order
        operation.lease_token = None
        operation.lease_expires_at = None
        operation.completed_at = now
        operation.save(
            update_fields=[
                "status",
                "order",
                "lease_token",
                "lease_expires_at",
                "completed_at",
                "updated_at",
            ]
        )
        queue_order_email(order, OrderEmailNotification.Kind.CREATED)
    return order


def create_order(user, data):
    quote_id, service_id, operation_id = parse_order_create_payload(data)
    _validate_active_profile(user)
    signature = order_intent_signature(quote_id, service_id)
    existing_order, token = _acquire_or_wait_operation(
        user, operation_id, signature
    )
    if existing_order is not None:
        return existing_order, True
    try:
        now = _now()
        quote = get_owned_quote(user, quote_id)
        if quote is None:
            raise ShippingQuoteNotFound()
        if quote_is_expired(quote, now):
            raise OrderConflict(
                "shipping_quote_expired",
                "A cotação expirou. Calcule o frete novamente.",
            )
        option = (
            quote.options.select_related("service", "service__company")
            .filter(service_external_id=service_id)
            .first()
        )
        if option is None:
            raise OrderConflict(
                "shipping_quote_option_unavailable",
                "A opção de frete escolhida não está disponível nesta cotação.",
            )
        lines = _quote_lines(quote)
        candidate = _candidate_or_item_conflict(
            user, quote.address_id, lines, now=now
        )
        same, option_snapshot = candidate_has_same_contract(
            candidate, quote, service_id
        )
        if not same or option_snapshot is None:
            replacement = persist_quote_candidate(candidate)
            raise OrderConflict(
                "shipping_quote_changed",
                "Os dados da cotação mudaram. Escolha novamente o frete para confirmar.",
                quote=replacement,
            )
        try:
            order = _commit_order(
                user=user,
                operation_id=operation_id,
                signature=signature,
                token=token,
                quote=quote,
                option=option,
                candidate=candidate,
                option_snapshot=option_snapshot,
                service_id=service_id,
                lines=lines,
            )
        except _QuoteChangedDuringCommit:
            _release_owned_pending_operation(user, operation_id, token)
            replacement_candidate = _candidate_or_item_conflict(
                user, quote.address_id, lines, now=_now()
            )
            replacement = persist_quote_candidate(replacement_candidate)
            raise OrderConflict(
                "shipping_quote_changed",
                "Os dados da cotação mudaram. Escolha novamente o frete para confirmar.",
                quote=replacement,
            ) from None
        except _QuoteExpiredDuringCommit:
            raise OrderConflict(
                "shipping_quote_expired",
                "A cotação expirou. Calcule o frete novamente.",
            ) from None
        return order, False
    except Exception:
        _release_owned_pending_operation(user, operation_id, token)
        raise


def effective_order_deadline(order):
    """Effective reservation deadline; contracted snapshot stays untouched."""
    original = order.reservation_expires_at
    hold = getattr(order, "payment_hold_until", None)
    if hold is not None and hold > original:
        return hold
    return original


def _preparing_payment_active(order_id, now):
    from payments.models import PaymentAttempt

    return PaymentAttempt.objects.filter(
        order_id=order_id,
        status=PaymentAttempt.Status.PREPARING,
        preparing_until__gt=now,
    ).exists()


def _blocking_payment_attempts(order_id):
    from payments.models import PaymentAttempt

    return PaymentAttempt.objects.filter(
        order_id=order_id,
        status__in=(
            PaymentAttempt.Status.PREPARING,
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.ACTION_REQUIRED,
            PaymentAttempt.Status.UNCERTAIN,
        ),
    )


def effective_order_status(order, now=None):
    now = now or _now()
    if order.status == Order.Status.AWAITING_PAYMENT:
        if getattr(order, "payment_review_required", False):
            return Order.Status.AWAITING_PAYMENT
        if effective_order_deadline(order) <= now:
            if _blocking_payment_attempts(order.pk).exists():
                return Order.Status.AWAITING_PAYMENT
            return Order.Status.EXPIRED
    return order.status


def _release_order_reservations(order, now):
    if order.status == Order.Status.PAID:
        return
    StockReservation.objects.filter(
        order_id=order.pk, status=StockReservation.Status.ACTIVE
    ).update(
        status=StockReservation.Status.RELEASED,
        released_at=now,
        updated_at=now,
    )
    CommercialLimitReservation.objects.filter(
        order_id=order.pk,
        status=CommercialLimitReservation.Status.ACTIVE,
    ).update(
        status=CommercialLimitReservation.Status.RELEASED,
        released_at=now,
        updated_at=now,
    )


def _payment_review_open(order):
    return bool(
        getattr(order, "payment_review_required", False)
        or getattr(order, "payment_review_reason", "")
    )


def _transition_locked_order(order, requested_status, now):
    if order.status == Order.Status.PAID:
        return order, False
    if _payment_review_open(order):
        return order, False
    if order.status != Order.Status.AWAITING_PAYMENT:
        _release_order_reservations(order, now)
        return order, False
    if _blocking_payment_attempts(order.pk).exists():
        return order, False
    if effective_order_deadline(order) <= now:
        if _preparing_payment_active(order.pk, now):
            return order, False
        target = Order.Status.EXPIRED
    elif requested_status == Order.Status.CANCELLED:
        target = Order.Status.CANCELLED
    else:
        return order, False
    if target == Order.Status.EXPIRED:
        order.status = Order.Status.EXPIRED
        order.expired_at = order.expired_at or now
        order.cancelled_at = None
    else:
        order.status = Order.Status.CANCELLED
        order.cancelled_at = order.cancelled_at or now
        order.expired_at = None
    order.save(
        update_fields=[
            "status",
            "expired_at",
            "cancelled_at",
            "updated_at",
        ]
    )
    _release_order_reservations(order, now)
    return order, True


def _reconcile_before_transition(order_id, *, reason, now):
    from payments.models import PaymentAttempt
    from payments.services import reconcile_and_cancel_order

    blocking = PaymentAttempt.objects.filter(
        order_id=order_id,
        status__in=(
            PaymentAttempt.Status.PREPARING,
            PaymentAttempt.Status.PENDING,
            PaymentAttempt.Status.ACTION_REQUIRED,
            PaymentAttempt.Status.UNCERTAIN,
        ),
    ).exists()
    review_required = Order.objects.filter(
        pk=order_id, payment_review_required=True
    ).exists()
    if not blocking and not review_required:
        return None
    return reconcile_and_cancel_order(
        order_id, reason=reason, cancel_if_pending=True, now=now
    )


def cancel_owned_order(user, order_id, *, now=None):
    parsed = _parse_order_uuid(order_id)
    if parsed is None:
        raise OrderNotFound("Order not found.")
    now = now or _now()
    for _attempt in range(2):
        order = (
            Order.objects.filter(pk=parsed, user_id=user.pk).first()
        )
        if order is None:
            raise OrderNotFound("Order not found.")
        outcome = _reconcile_before_transition(
            order.pk, reason="cancel_requested", now=now
        )
        if outcome is not None:
            if outcome.status == "paid":
                return Order.objects.get(pk=order.pk), False
            if outcome.status == "in_progress":
                raise OrderConflict(
                    "payment_in_progress",
                    "Uma cobrança deste pedido ainda está em andamento. Tente novamente.",
                    retry_after=2,
                )
            if outcome.status == "review":
                raise OrderConflict(
                    "payment_review_required",
                    "Há uma cobrança em análise. O pedido não foi liberado.",
                    retry_after=5,
                )
        with transaction.atomic():
            order = (
                Order.objects.select_for_update()
                .filter(pk=parsed, user_id=user.pk)
                .first()
            )
            if order is None:
                raise OrderNotFound("Order not found.")
            if _payment_review_open(order):
                raise OrderConflict(
                    "payment_review_required",
                    "Há uma cobrança em análise. O pedido não foi liberado.",
                    retry_after=5,
                )
            if _blocking_payment_attempts(order.pk).exists():
                continue
            return _transition_locked_order(order, Order.Status.CANCELLED, now)
    raise OrderConflict(
        "payment_review_required",
        "Há uma cobrança em andamento. Tente novamente em instantes.",
        retry_after=5,
    )


def cancel_order_by_id(order_id, *, now=None):
    parsed = _parse_order_uuid(order_id)
    if parsed is None:
        raise OrderNotFound("Order not found.")
    now = now or _now()
    for _attempt in range(2):
        order = Order.objects.filter(pk=parsed).first()
        if order is None:
            raise OrderNotFound("Order not found.")
        outcome = _reconcile_before_transition(
            order.pk, reason="cancel_requested", now=now
        )
        if outcome is not None:
            if outcome.status == "paid":
                return Order.objects.get(pk=order.pk), False
            if outcome.status == "in_progress":
                raise OrderConflict(
                    "payment_in_progress",
                    "Uma cobrança deste pedido ainda está em andamento. Tente novamente.",
                    retry_after=2,
                )
            if outcome.status == "review":
                raise OrderConflict(
                    "payment_review_required",
                    "Há uma cobrança em análise. O pedido não foi liberado.",
                    retry_after=5,
                )
        with transaction.atomic():
            order = (
                Order.objects.select_for_update().filter(pk=parsed).first()
            )
            if order is None:
                raise OrderNotFound("Order not found.")
            if _payment_review_open(order):
                raise OrderConflict(
                    "payment_review_required",
                    "Há uma cobrança em análise. O pedido não foi liberado.",
                    retry_after=5,
                )
            if _blocking_payment_attempts(order.pk).exists():
                continue
            return _transition_locked_order(order, Order.Status.CANCELLED, now)
    raise OrderConflict(
        "payment_review_required",
        "Há uma cobrança em andamento. Tente novamente em instantes.",
        retry_after=5,
    )


def expire_overdue_orders(limit=None, *, now=None):
    now = now or _now()
    if limit is None:
        try:
            limit = int(
                getattr(settings, "ORDERS_EXPIRY_BATCH_SIZE", 100)
            )
        except (TypeError, ValueError):
            limit = 100
    limit = max(1, min(limit, 1000))
    order_ids = list(
        Order.objects.filter(
            status=Order.Status.AWAITING_PAYMENT,
        )
        .filter(
            Q(reservation_expires_at__lte=now, payment_hold_until__isnull=True)
            | Q(payment_hold_until__lte=now)
        )
        .order_by("reservation_expires_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    expired = 0
    processed = 0
    for order_id in order_ids:
        processed += 1
        outcome = _reconcile_before_transition(
            order_id, reason="expiry_reconcile", now=now
        )
        if outcome is not None and outcome.status in ("review", "in_progress"):
            continue
        with transaction.atomic():
            order = (
                Order.objects.select_for_update()
                .filter(pk=order_id)
                .first()
            )
            if order is None:
                continue
            if _blocking_payment_attempts(order.pk).exists():
                continue
            changed = False
            if (
                order.status == Order.Status.AWAITING_PAYMENT
                and not _payment_review_open(order)
                and effective_order_deadline(order) <= now
            ):
                order, changed = _transition_locked_order(
                    order, Order.Status.EXPIRED, now
                )
            elif (
                order.status != Order.Status.AWAITING_PAYMENT
                and not _payment_review_open(order)
            ):
                _release_order_reservations(order, now)
            if changed and order.status == Order.Status.EXPIRED:
                expired += 1
    return {"expired": expired, "processed": processed}
