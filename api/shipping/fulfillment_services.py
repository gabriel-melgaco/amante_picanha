"""Melhor Envio fulfillment: carrinho, compra, etiqueta e sincronização.

Provider calls always happen outside transactions; state transitions lock the
order/shipment rows and re-check state before and after each call. Ambiguous
failures (timeout/network/invalid response) become uncertain states and are
never retried automatically.
"""

import re
import uuid
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from orders.models import Order, OrderEmailNotification
from orders.notifications import queue_order_email
from orders.services import OrderNotFound

from .errors import MelhorEnvioDomainError, ShippingValidationError
from .melhor_envio import sanitize_validation_fields
from .melhor_envio_config import (
    BASE_URLS,
    get_melhor_envio_runtime,
    scopes_satisfy,
)
from .melhor_envio_services import (
    ERROR_DETAILS,
    ERROR_STATUS,
    add_melhor_envio_to_cart,
    ensure_melhor_envio_quote_scope,
    generate_melhor_envio_labels,
    get_melhor_envio_connection,
    get_melhor_envio_tracking,
    print_melhor_envio_labels,
    purchase_melhor_envio_shipments,
)
from .models import MelhorEnvioService, MelhorEnvioShipment
from .selectors import current_shipping_origin

CART_LEASE_SECONDS = 120
MAX_VOLUME_INDEX = 2**31 - 1

SHIPMENT_STATUS_LABELS = {
    value: label for value, label in MelhorEnvioShipment.Status.choices
}

_DOCUMENT_PATTERN = re.compile(r"(?:[0-9]{11}|[0-9]{14})")
_INVOICE_KEY_PATTERN = re.compile(r"[0-9]{44}")
_CART_TAG_PATTERN = re.compile(
    r"amante:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r":a([1-9][0-9]*):v(0|[1-9][0-9]*)"
)

# Provider errors that leave the operation outcome unknown.
_UNCERTAIN_CODES = frozenset(
    {
        "melhor_envio_provider_timeout",
        "melhor_envio_provider_network",
        "melhor_envio_provider_server_error",
        "melhor_envio_invalid_response",
    }
)
_RANK = {
    "pending": 0,
    "released": 1,
    "generated": 2,
    "received": 3,
    "posted": 4,
    "delivered": 5,
}
_EXCEPTION_STATES = frozenset({"undelivered", "paused", "suspended"})
_REMOTE_STATUSES = frozenset(_RANK) | _EXCEPTION_STATES | {"cancelled", "expired"}
_TERMINAL_STATES = frozenset({"cancelled", "expired", "delivered"})
# Active shipments for email aggregation exclude these statuses.
_EXCLUDED_STATES = frozenset({"cancelled", "expired", "cart_failed"})
_CART_TERMINAL_STATES = frozenset({"cart_failed", "cancelled", "expired"})
_POST_PURCHASE_STATES = frozenset(_RANK) - {"pending"} | _EXCEPTION_STATES
_POST_GENERATE_STATES = _POST_PURCHASE_STATES - {"released"}
_PRINTABLE_STATES = _POST_GENERATE_STATES
_LOCAL_CART_STATES = frozenset({"cart_preparing", "cart_failed", "cart_uncertain"})
_CAPABILITY_FLAGS = (
    "can_add_to_cart",
    "can_purchase",
    "can_generate",
    "can_print",
    "can_sync",
    "can_discard_uncertain",
)


def _now():
    return timezone.now()


def _error(code):
    return MelhorEnvioDomainError(
        code,
        ERROR_DETAILS.get(code, "Não foi possível concluir a operação."),
        status=ERROR_STATUS.get(code, 409),
    )


def _sanitized_code(code):
    return code if code in ERROR_DETAILS else "melhor_envio_provider_unavailable"


def _safe_http_status(value):
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 400 <= value <= 599
    ):
        return value
    return None


def _load_order(order_id):
    try:
        order = Order.objects.filter(pk=order_id).first()
    except (ValueError, TypeError, ValidationError):
        order = None
    if order is None:
        raise OrderNotFound("Order not found.")
    return order


def _lock_order(order_id):
    try:
        order = Order.objects.select_for_update().filter(pk=order_id).first()
    except (ValueError, TypeError, ValidationError):
        order = None
    if order is None:
        raise OrderNotFound("Order not found.")
    return order


def _require_paid(order):
    if order.status != Order.Status.PAID:
        raise _error("melhor_envio_order_not_paid")


def cart_tag(order_id, attempt, volume_index):
    return f"amante:{order_id}:a{attempt}:v{volume_index}"


def _order_url(order):
    base = settings.ACCOUNTS_FRONTEND_BASE_URL.rstrip("/")
    return f"{base}/account/orders/{order.pk}"


def _active_attempt(order, *, lock):
    queryset = order.melhor_envio_shipments.all()
    if lock:
        queryset = queryset.select_for_update()
    shipments = list(queryset.order_by("attempt", "volume_index"))
    if not shipments:
        return 1, []
    attempt = shipments[-1].attempt
    return attempt, [s for s in shipments if s.attempt == attempt]


def parse_cart_tag(tag):
    if not isinstance(tag, str):
        return None
    match = _CART_TAG_PATTERN.fullmatch(tag)
    if match is None:
        return None
    order_id, attempt, volume_index = match.groups()
    try:
        uuid.UUID(order_id)
    except ValueError:
        return None
    attempt = int(attempt)
    volume_index = int(volume_index)
    if attempt > MAX_VOLUME_INDEX or volume_index > MAX_VOLUME_INDEX:
        return None
    return order_id, attempt, volume_index


def validate_invoice_key(raw):
    if raw is None or raw == "":
        return ""
    if not isinstance(raw, str) or not _INVOICE_KEY_PATTERN.fullmatch(raw):
        raise ShippingValidationError(
            {"invoice_key": ["Informe uma chave de NF-e com 44 dígitos."]}
        )
    return raw


def refreshed_active_attempt(order):
    return _active_attempt(order, lock=False)


def _lock_active_attempt(order):
    return _active_attempt(order, lock=True)


def _enabled_service(order):
    snapshot = (
        order.service_snapshot if isinstance(order.service_snapshot, dict) else {}
    )
    external_id = snapshot.get("service_external_id")
    if not isinstance(external_id, int) or isinstance(external_id, bool):
        return None
    return MelhorEnvioService.objects.filter(
        external_id=external_id,
        is_enabled=True,
        is_available=True,
        company__is_available=True,
    ).first()


def _origin_document(origin):
    if origin is None or not _DOCUMENT_PATTERN.fullmatch(origin.document or ""):
        raise _error("melhor_envio_origin_incomplete")
    return origin.document


def _decimal(value, *, allow_zero=False):
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not parsed.is_finite() or parsed < 0 or (parsed == 0 and not allow_zero):
        return None
    return parsed


def _volume_mapping(order, items):
    """Map local boxes to provider packages; refuse ambiguous mappings."""
    unavailable = _error("melhor_envio_volume_mapping_unavailable")
    boxes = deepcopy(order.local_boxes_snapshot)
    packages = deepcopy(order.provider_packages_snapshot)
    if (
        not isinstance(boxes, list)
        or not boxes
        or not isinstance(packages, list)
        or len(packages) != len(boxes)
    ):
        raise unavailable
    counts = []
    totals = [0] * len(items)
    for box in boxes:
        if not isinstance(box, dict) or not isinstance(box.get("units"), list):
            raise unavailable
        per_line = {}
        for unit in box["units"]:
            if not isinstance(unit, dict):
                raise unavailable
            line_index = unit.get("line_index")
            if (
                not isinstance(line_index, int)
                or isinstance(line_index, bool)
                or not 0 <= line_index < len(items)
            ):
                raise unavailable
            per_line[line_index] = per_line.get(line_index, 0) + 1
            totals[line_index] += 1
        if not per_line:
            raise unavailable
        counts.append(per_line)
    if any(totals[i] != items[i].quantity for i in range(len(items))):
        raise unavailable
    parsed_packages = []
    insured_total = Decimal("0.00")
    for package in packages:
        if not isinstance(package, dict):
            raise unavailable
        dimensions = package.get("dimensions")
        if not isinstance(dimensions, dict):
            raise unavailable
        parsed = {}
        for key in ("height", "width", "length"):
            value = dimensions.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise unavailable
            parsed[key] = value
        weight = _decimal(package.get("weight"))
        insurance = _decimal(package.get("insurance_value"), allow_zero=True)
        if weight is None or insurance is None:
            raise unavailable
        insured_total += insurance
        parsed["weight"] = weight
        parsed["insurance_value"] = insurance
        parsed["format"] = package.get("format") or "box"
        parsed_packages.append(parsed)
    if insured_total != order.subtotal:
        raise unavailable
    return counts, parsed_packages


def _sender(origin, document, *, invoice_key):
    declared = (origin.state_register or "").strip()
    if invoice_key:
        if not declared:
            raise _error("melhor_envio_state_register_required")
        state_register = declared
    else:
        state_register = "ISENTO" if declared.upper() == "ISENTO" else ""
    return {
        "name": origin.sender_name,
        "phone": origin.phone,
        "email": origin.email,
        "document": document if len(document) == 11 else "",
        "company_document": document if len(document) == 14 else "",
        "state_register": state_register,
        "postal_code": origin.postal_code,
        "address": origin.street,
        "number": origin.number,
        "complement": origin.complement,
        "district": origin.district,
        "city": origin.city,
        "state_abbr": origin.state,
        "country_id": "BR",
    }


def _recipient(order):
    buyer = (
        order.buyer_snapshot if isinstance(order.buyer_snapshot, dict) else {}
    )
    address = (
        order.address_snapshot if isinstance(order.address_snapshot, dict) else {}
    )
    person_type = buyer.get("person_type")
    document = buyer.get("document") or ""
    if person_type == "PF" and re.fullmatch(r"[0-9]{11}", document):
        documents = {"document": document, "company_document": ""}
        name = buyer.get("full_name") or ""
    elif person_type == "PJ" and re.fullmatch(r"[0-9A-Z]{14}", document):
        documents = {"document": "", "company_document": document}
        name = (
            buyer.get("legal_name")
            or buyer.get("trade_name")
            or buyer.get("responsible_name")
            or ""
        )
    else:
        name = ""
    if not name:
        raise ShippingValidationError(
            {"non_field_errors": ["Dados do comprador incompletos para o envio."]}
        )
    return {
        "name": name,
        "phone": buyer.get("phone") or "",
        "email": order.user.email,
        **documents,
        "postal_code": address.get("postal_code") or "",
        "address": address.get("street") or "",
        "number": address.get("number") or "",
        "complement": address.get("complement") or "",
        "district": address.get("district") or "",
        "city": address.get("city") or "",
        "state_abbr": address.get("state") or "",
        "country_id": "BR",
    }


def build_cart_payloads(order, *, invoice_key="", attempt=1):
    _require_paid(order)
    invoice_key = validate_invoice_key(invoice_key)
    origin = current_shipping_origin()
    document = _origin_document(origin)
    service = _enabled_service(order)
    if service is None:
        raise _error("melhor_envio_service_unavailable")
    items = list(order.items.order_by("sort_order", "pk"))
    if not items:
        raise _error("melhor_envio_volume_mapping_unavailable")
    counts, packages = _volume_mapping(order, items)
    sender = _sender(origin, document, invoice_key=invoice_key)
    recipient = _recipient(order)
    order_url = _order_url(order)
    payloads = []
    for index, (per_line, package) in enumerate(zip(counts, packages)):
        products = [
            {
                "name": items[line_index].name,
                "quantity": str(quantity),
                "unitary_value": format(items[line_index].unit_price, ".2f"),
            }
            for line_index, quantity in sorted(per_line.items())
        ]
        options = {
            "insurance_value": package["insurance_value"],
            "receipt": False,
            "own_hand": False,
            "reverse": False,
            "tags": [
                {
                    "tag": cart_tag(order.pk, attempt, index),
                    "url": order_url,
                }
            ],
            "non_commercial": not invoice_key,
        }
        if invoice_key:
            options["invoice"] = {"key": invoice_key}
        payloads.append(
            {
                "service": service.external_id,
                "from": dict(sender),
                "to": dict(recipient),
                "products": products,
                "volumes": [
                    {
                        "height": package["height"],
                        "width": package["width"],
                        "length": package["length"],
                        "weight": package["weight"],
                    }
                ],
                "options": options,
            }
        )
    return payloads


def _save_shipment(shipment, fields):
    shipment.version += 1
    shipment.save(update_fields=[*fields, "version", "updated_at"])


def _create_preparing(order, environment, attempt, volume_index, invoice_key, now):
    return MelhorEnvioShipment.objects.create(
        order=order,
        environment=environment,
        attempt=attempt,
        volume_index=volume_index,
        invoice_key=invoice_key,
        status="cart_preparing",
        lease_expires_at=now + timedelta(seconds=CART_LEASE_SECONDS),
        cart_requested_at=now,
        status_changed_at=now,
    )


def _stale_preparing(shipments, now):
    return [
        shipment
        for shipment in shipments
        if shipment.status == "cart_preparing"
        and (shipment.lease_expires_at is None or shipment.lease_expires_at <= now)
    ]


def _mark_stale_preparing_uncertain(shipments, now):
    for shipment in shipments:
        shipment.status = "cart_uncertain"
        shipment.lease_expires_at = None
        shipment.status_changed_at = now
        shipment.last_error_code = "melhor_envio_provider_timeout"
        shipment.last_error_at = now
        shipment.last_error_http_status = None
        shipment.last_error_fields = []
        _save_shipment(
            shipment,
            [
                "status",
                "lease_expires_at",
                "status_changed_at",
                "last_error_code",
                "last_error_at",
                "last_error_http_status",
                "last_error_fields",
            ],
        )


def _sweep_expired_preparing(order, shipments, *, now):
    if not _stale_preparing(shipments, now):
        return shipments
    with transaction.atomic():
        locked_order = _lock_order(order.pk)
        _attempt, locked_shipments = _lock_active_attempt(locked_order)
        _mark_stale_preparing_uncertain(
            _stale_preparing(locked_shipments, now), now
        )
        return locked_shipments


def _finish_cart_volume(
    shipment_id,
    *,
    status,
    now,
    code="",
    info=None,
    http_status=None,
    validation_fields=(),
):
    with transaction.atomic():
        shipment = (
            MelhorEnvioShipment.objects.select_for_update()
            .filter(pk=shipment_id)
            .first()
        )
        if shipment is None or shipment.status != "cart_preparing":
            return
        shipment.status = status
        shipment.status_changed_at = now
        shipment.lease_expires_at = None
        if info is not None:
            shipment.remote_order_id = info.id
            shipment.protocol = info.protocol
            shipment.cart_price = info.price
            shipment.last_error_code = ""
            shipment.last_error_at = None
            shipment.last_error_http_status = None
            shipment.last_error_fields = []
        else:
            shipment.last_error_code = code
            shipment.last_error_at = now
            shipment.last_error_http_status = _safe_http_status(http_status)
            shipment.last_error_fields = list(
                sanitize_validation_fields(validation_fields)
            )
        _save_shipment(
            shipment,
            [
                "status",
                "status_changed_at",
                "lease_expires_at",
                "remote_order_id",
                "protocol",
                "cart_price",
                "last_error_code",
                "last_error_at",
                "last_error_http_status",
                "last_error_fields",
            ],
        )


def add_order_to_cart(order_id, *, invoice_key="", now=None):
    now = now or _now()
    invoice_key = validate_invoice_key(invoice_key)
    order = _load_order(order_id)
    _require_paid(order)
    ensure_melhor_envio_quote_scope()
    connection = get_melhor_envio_connection()
    if connection is None or connection.status != "connected":
        raise _error("melhor_envio_not_connected")
    environment = connection.environment

    blocked_error = None
    with transaction.atomic():
        order = _lock_order(order.pk)
        _require_paid(order)
        attempt, shipments = _lock_active_attempt(order)
        stale = _stale_preparing(shipments, now)
        if stale:
            _mark_stale_preparing_uncertain(stale, now)
            blocked_error = "melhor_envio_cart_uncertain"
        elif any(s.status == "cart_uncertain" for s in shipments):
            blocked_error = "melhor_envio_cart_uncertain"
        elif any(s.status == "cart_preparing" for s in shipments):
            blocked_error = "melhor_envio_cart_already_exists"
        else:
            payloads = build_cart_payloads(
                order, invoice_key=invoice_key, attempt=attempt
            )
            if shipments and len(shipments) != len(payloads):
                raise _error("melhor_envio_volume_mapping_unavailable")
            if shipments and all(
                s.status in _CART_TERMINAL_STATES for s in shipments
            ):
                attempt += 1
                payloads = build_cart_payloads(
                    order, invoice_key=invoice_key, attempt=attempt
                )
                targets = [
                    _create_preparing(
                        order, environment, attempt, index, invoice_key, now
                    )
                    for index in range(len(payloads))
                ]
            else:
                redo = [
                    s
                    for s in shipments
                    if s.status == "cart_failed" and not s.remote_order_id
                ]
                if shipments and not redo:
                    return order
                if redo:
                    if any(
                        s.volume_index >= len(payloads) for s in redo
                    ):
                        raise _error(
                            "melhor_envio_volume_mapping_unavailable"
                        )
                    targets = redo
                    for shipment in targets:
                        shipment.status = "cart_preparing"
                        shipment.invoice_key = invoice_key
                        shipment.lease_expires_at = now + timedelta(
                            seconds=CART_LEASE_SECONDS
                        )
                        shipment.cart_requested_at = now
                        shipment.status_changed_at = now
                        shipment.last_error_code = ""
                        shipment.last_error_at = None
                        shipment.last_error_http_status = None
                        shipment.last_error_fields = []
                        _save_shipment(
                            shipment,
                            [
                                "status",
                                "invoice_key",
                                "lease_expires_at",
                                "cart_requested_at",
                                "status_changed_at",
                                "last_error_code",
                                "last_error_at",
                                "last_error_http_status",
                                "last_error_fields",
                            ],
                        )
                else:
                    targets = [
                        _create_preparing(
                            order, environment, attempt, index, invoice_key, now
                        )
                        for index in range(len(payloads))
                    ]
            calls = [(s.pk, payloads[s.volume_index]) for s in targets]
    if blocked_error is not None:
        raise _error(blocked_error)

    uncertain = False
    failures = []
    for shipment_id, payload in calls:
        try:
            info = add_melhor_envio_to_cart(payload)
        except ShippingValidationError as exc:
            _finish_cart_volume(
                shipment_id, status="cart_failed", now=now, code="validation_error"
            )
            failures.append(exc)
        except MelhorEnvioDomainError as exc:
            if exc.code in _UNCERTAIN_CODES:
                uncertain = True
                _finish_cart_volume(
                    shipment_id,
                    status="cart_uncertain",
                    now=now,
                    code=exc.code,
                    http_status=getattr(exc, "http_status", None),
                    validation_fields=getattr(exc, "validation_fields", ()),
                )
            else:
                _finish_cart_volume(
                    shipment_id,
                    status="cart_failed",
                    now=now,
                    code=_sanitized_code(exc.code),
                    http_status=getattr(exc, "http_status", None),
                    validation_fields=getattr(exc, "validation_fields", ()),
                )
            failures.append(exc)
        else:
            _finish_cart_volume(
                shipment_id, status="pending", now=now, info=info
            )
    if uncertain:
        raise _error("melhor_envio_cart_uncertain")
    if failures:
        raise failures[0]
    return _load_order(order_id)


def discard_uncertain_cart(order_id, *, confirm, now=None):
    if confirm is not True:
        raise ShippingValidationError(
            {"confirm": ["Confirme o descarte do carrinho incerto."]}
        )
    now = now or _now()
    with transaction.atomic():
        order = _lock_order(order_id)
        _attempt, shipments = _lock_active_attempt(order)
        stale = _stale_preparing(shipments, now)
        if stale:
            _mark_stale_preparing_uncertain(stale, now)
        uncertain = [s for s in shipments if s.status == "cart_uncertain"]
        if not uncertain:
            raise _error("melhor_envio_cart_not_found")
        for shipment in uncertain:
            shipment.status = "cart_failed"
            shipment.status_changed_at = now
            shipment.lease_expires_at = None
            shipment.last_error_code = (
                shipment.last_error_code or "melhor_envio_cart_uncertain"
            )
            shipment.last_error_at = now
            _save_shipment(
                shipment,
                [
                    "status",
                    "status_changed_at",
                    "lease_expires_at",
                    "last_error_code",
                    "last_error_at",
                ],
            )
    return _load_order(order_id)


def _block_uncertain_states(shipments):
    for status, code in (
        ("cart_uncertain", "melhor_envio_cart_uncertain"),
        ("purchase_uncertain", "melhor_envio_purchase_uncertain"),
        ("generate_uncertain", "melhor_envio_generate_uncertain"),
    ):
        if any(s.status == status for s in shipments):
            raise _error(code)
    if any(s.status == "cart_preparing" for s in shipments):
        raise _error("melhor_envio_cart_already_exists")


def _mark_purchase_uncertain(shipments, now):
    for shipment in shipments:
        shipment.status = "purchase_uncertain"
        shipment.status_changed_at = now
        _save_shipment(shipment, ["status", "status_changed_at"])


def _resolve_purchase_error(ids, *, now, code, ambiguous):
    with transaction.atomic():
        rows = MelhorEnvioShipment.objects.select_for_update().filter(
            remote_order_id__in=ids
        )
        for shipment in rows:
            if shipment.status != "purchase_uncertain":
                continue
            shipment.last_error_code = code
            shipment.last_error_at = now
            if not ambiguous:
                shipment.status = "pending"
                shipment.status_changed_at = now
            _save_shipment(
                shipment,
                [
                    "status",
                    "status_changed_at",
                    "last_error_code",
                    "last_error_at",
                ],
            )


def purchase_order_shipments(order_id, *, confirm, now=None):
    if confirm is not True:
        raise ShippingValidationError(
            {"confirm": ["Confirme a compra do frete."]}
        )
    now = now or _now()
    order = _load_order(order_id)
    _require_paid(order)
    with transaction.atomic():
        order = _lock_order(order.pk)
        _require_paid(order)
        _attempt, shipments = _lock_active_attempt(order)
        _block_uncertain_states(shipments)
        pending = [s for s in shipments if s.status == "pending"]
        if not pending:
            if any(s.status in _POST_PURCHASE_STATES for s in shipments):
                return order
            raise _error("melhor_envio_purchase_not_ready")
        _mark_purchase_uncertain(pending, now)
        ids = [s.remote_order_id for s in pending]

    try:
        info = purchase_melhor_envio_shipments(ids)
    except MelhorEnvioDomainError as exc:
        _resolve_purchase_error(
            ids,
            now=now,
            code=_sanitized_code(exc.code),
            ambiguous=exc.code in _UNCERTAIN_CODES,
        )
        raise

    unresolved = False
    with transaction.atomic():
        rows = list(
            MelhorEnvioShipment.objects.select_for_update().filter(
                order_id=order.pk, remote_order_id__in=ids
            )
        )
        by_id = {item.id: item for item in info.shipments}
        for shipment in rows:
            if shipment.status != "purchase_uncertain":
                continue
            item = by_id.get(shipment.remote_order_id)
            if item is None:
                unresolved = True
                continue
            if item.status in _RANK and _RANK[item.status] >= _RANK["released"]:
                apply_shipment_status(
                    shipment, status=item.status, event_at=now, now=now
                )
                shipment.purchase_price = item.price
                if shipment.paid_at is None:
                    shipment.paid_at = now
                shipment.save(
                    update_fields=["purchase_price", "paid_at", "updated_at"]
                )
            else:
                shipment.status = "pending"
                shipment.last_error_code = "melhor_envio_purchase_not_ready"
                shipment.last_error_at = now
                shipment.status_changed_at = now
                _save_shipment(
                    shipment,
                    [
                        "status",
                        "last_error_code",
                        "last_error_at",
                        "status_changed_at",
                    ],
                )
    if unresolved:
        raise _error("melhor_envio_purchase_uncertain")
    return _load_order(order_id)


def _resolve_generate_error(ids, *, now, code, ambiguous):
    with transaction.atomic():
        rows = MelhorEnvioShipment.objects.select_for_update().filter(
            remote_order_id__in=ids
        )
        for shipment in rows:
            if shipment.status != "generate_uncertain":
                continue
            shipment.last_error_code = code
            shipment.last_error_at = now
            fields = ["last_error_code", "last_error_at"]
            if not ambiguous:
                shipment.status = "released"
                shipment.status_changed_at = now
                fields.extend(["status", "status_changed_at"])
            _save_shipment(shipment, fields)


def generate_order_labels(order_id, *, now=None):
    now = now or _now()
    order = _load_order(order_id)
    _require_paid(order)
    with transaction.atomic():
        order = _lock_order(order.pk)
        _require_paid(order)
        _attempt, shipments = _lock_active_attempt(order)
        _block_uncertain_states(shipments)
        released = [s for s in shipments if s.status == "released"]
        if not released:
            if any(s.status in _POST_GENERATE_STATES for s in shipments):
                return order
            raise _error("melhor_envio_generate_not_ready")
        for shipment in released:
            shipment.status = "generate_uncertain"
            shipment.status_changed_at = now
            _save_shipment(shipment, ["status", "status_changed_at"])
        ids = [s.remote_order_id for s in released]

    try:
        result = generate_melhor_envio_labels(ids)
    except MelhorEnvioDomainError as exc:
        _resolve_generate_error(
            ids,
            now=now,
            code=_sanitized_code(exc.code),
            ambiguous=exc.code in _UNCERTAIN_CODES,
        )
        raise

    unresolved = False
    with transaction.atomic():
        rows = list(
            MelhorEnvioShipment.objects.select_for_update().filter(
                order_id=order.pk, remote_order_id__in=ids
            )
        )
        for shipment in rows:
            if shipment.status != "generate_uncertain":
                continue
            entry = result.get(shipment.remote_order_id)
            if entry is None:
                unresolved = True
                continue
            generated, _message = entry
            if generated:
                apply_shipment_status(
                    shipment, status="generated", event_at=now, now=now
                )
            else:
                shipment.status = "released"
                shipment.last_error_code = "melhor_envio_generate_failed"
                shipment.last_error_at = now
                shipment.status_changed_at = now
                _save_shipment(
                    shipment,
                    [
                        "status",
                        "last_error_code",
                        "last_error_at",
                        "status_changed_at",
                    ],
                )
    if unresolved:
        raise _error("melhor_envio_generate_uncertain")
    return _load_order(order_id)


def _valid_print_url(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 2000
        or any(char.isspace() or ord(char) < 32 for char in value)
    ):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    runtime = get_melhor_envio_runtime()
    expected = urlsplit(BASE_URLS[runtime["environment"]]).hostname
    if parsed.hostname != expected:
        return None
    return value


def print_order_labels(order_id, *, now=None):
    order = _load_order(order_id)
    _require_paid(order)
    _attempt, shipments = refreshed_active_attempt(order)
    active = [s for s in shipments if s.status not in _EXCLUDED_STATES]
    if not active or any(
        s.status not in _PRINTABLE_STATES or not s.remote_order_id
        for s in active
    ):
        raise _error("melhor_envio_print_not_ready")
    url = _valid_print_url(
        print_melhor_envio_labels([s.remote_order_id for s in active])
    )
    if url is None:
        raise _error("melhor_envio_invalid_response")
    return url


def _parse_event_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def sync_order_shipments(order_id, *, now=None):
    now = now or _now()
    order = _load_order(order_id)
    attempt, shipments = refreshed_active_attempt(order)
    remote = [s for s in shipments if s.remote_order_id]
    if not remote:
        if any(s.status == "cart_uncertain" for s in shipments):
            raise _error("melhor_envio_cart_uncertain")
        raise _error("melhor_envio_cart_not_found")
    ids = [s.remote_order_id for s in remote]
    tracking = get_melhor_envio_tracking(ids)
    with transaction.atomic():
        rows = list(
            MelhorEnvioShipment.objects.select_for_update().filter(
                order_id=order.pk, attempt=attempt, remote_order_id__in=ids
            )
        )
        for shipment in rows:
            info = tracking.get(shipment.remote_order_id)
            if info is None:
                continue
            raw_time = (
                info.delivered_at
                if info.status == "delivered"
                else info.posted_at
            )
            event_at = _parse_event_time(raw_time) or now
            apply_shipment_status(
                shipment,
                status=info.status,
                event_at=event_at,
                tracking_code=info.tracking_code or "",
                tracking_url=info.tracking_url or "",
                now=now,
            )
        queue_fulfillment_emails(order)
    return _load_order(order_id)


def _safe_tracking_url(value):
    if not isinstance(value, str) or not value or len(value) > 500:
        return ""
    if any(char.isspace() or ord(char) < 32 for char in value):
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return ""
    return value


def apply_shipment_status(
    shipment,
    *,
    status,
    event_at=None,
    tracking_code="",
    tracking_url="",
    now=None,
):
    """Apply the spec transition matrix; return whether anything changed."""
    now = now or _now()
    if event_at is None:
        event_at = now
    elif not isinstance(event_at, datetime):
        event_at = _parse_event_time(event_at) or now
    elif timezone.is_naive(event_at):
        event_at = timezone.make_aware(event_at, timezone.get_current_timezone())
    if not isinstance(status, str) or status not in _REMOTE_STATUSES:
        return False
    if not isinstance(tracking_code, str):
        tracking_code = ""
    current = shipment.status
    if current in _LOCAL_CART_STATES or current in _TERMINAL_STATES:
        return False
    if (
        shipment.status_changed_at is not None
        and event_at < shipment.status_changed_at
    ):
        return False
    if status in _EXCEPTION_STATES:
        allowed = True
    elif status == "cancelled":
        allowed = True
    elif status == "expired":
        allowed = current in (
            "pending",
            "released",
            "generated",
            "purchase_uncertain",
            "generate_uncertain",
        )
    elif current in _EXCEPTION_STATES:
        allowed = _RANK[status] >= _RANK["posted"]
    elif current == "purchase_uncertain":
        allowed = _RANK[status] >= _RANK["pending"]
    elif current == "generate_uncertain":
        allowed = _RANK[status] >= _RANK["released"]
    else:
        allowed = _RANK[status] >= _RANK[current]
    if not allowed:
        return False

    changed = False
    fields = []
    if shipment.status != status:
        shipment.status = status
        fields.append("status")
        changed = True
    if (
        shipment.status_changed_at is None
        or event_at > shipment.status_changed_at
    ):
        shipment.status_changed_at = event_at
        fields.append("status_changed_at")
        changed = True
    milestones = {
        "released": "paid_at",
        "generated": "generated_at",
        "posted": "posted_at",
        "delivered": "delivered_at",
        "cancelled": "cancelled_at",
    }
    milestone = milestones.get(status)
    if milestone and getattr(shipment, milestone) is None:
        setattr(shipment, milestone, event_at)
        fields.append(milestone)
        changed = True
    if tracking_code and shipment.tracking_code != tracking_code:
        shipment.tracking_code = tracking_code[:128]
        fields.append("tracking_code")
        changed = True
    safe_url = _safe_tracking_url(tracking_url)
    if safe_url and shipment.tracking_url != safe_url:
        shipment.tracking_url = safe_url
        fields.append("tracking_url")
        changed = True
    if (
        shipment.last_error_code
        or shipment.last_error_at is not None
        or shipment.last_error_http_status is not None
        or shipment.last_error_fields
    ):
        shipment.last_error_code = ""
        shipment.last_error_at = None
        shipment.last_error_http_status = None
        shipment.last_error_fields = []
        fields.extend(
            [
                "last_error_code",
                "last_error_at",
                "last_error_http_status",
                "last_error_fields",
            ]
        )
        changed = True
    if changed:
        _save_shipment(shipment, fields)
    return changed


def queue_fulfillment_emails(order):
    _attempt, shipments = refreshed_active_attempt(order)
    active = [s for s in shipments if s.status not in _EXCLUDED_STATES]
    posted = bool(active) and all(
        s.status in ("posted", "delivered") for s in active
    )
    delivered = bool(active) and all(s.status == "delivered" for s in active)
    if posted:
        queue_order_email(order, OrderEmailNotification.Kind.POSTED)
    if delivered:
        queue_order_email(order, OrderEmailNotification.Kind.DELIVERED)
    return {"order_posted": posted, "order_delivered": delivered}


def shipment_capabilities(order):
    now = _now()
    attempt, shipments = refreshed_active_attempt(order)
    shipments = _sweep_expired_preparing(order, shipments, now=now)
    active = [s for s in shipments if s.status not in _EXCLUDED_STATES]
    price_mismatch = any(
        s.cart_price is not None
        and s.purchase_price is not None
        and s.cart_price != s.purchase_price
        for s in shipments
    )
    runtime = get_melhor_envio_runtime()
    connection = get_melhor_envio_connection()
    connection_ok = bool(
        runtime["enabled"]
        and runtime["configured"]
        and connection is not None
        and connection.status == "connected"
        and connection.environment == runtime["environment"]
    )
    scopes_ok = connection_ok and scopes_satisfy(connection.granted_scopes)
    origin = current_shipping_origin()
    origin_ok = (
        origin is not None
        and _DOCUMENT_PATTERN.fullmatch(origin.document or "") is not None
    )
    service_ok = _enabled_service(order) is not None

    flags = {flag: False for flag in _CAPABILITY_FLAGS}
    blocked = ""
    if order.status != Order.Status.PAID:
        blocked = "order_not_paid"
    elif not connection_ok:
        blocked = "connection_unavailable"
    elif not scopes_ok:
        blocked = "scope_reauthorization_required"
    else:
        uncertain_cart = any(s.status == "cart_uncertain" for s in shipments)
        uncertain_purchase = any(
            s.status == "purchase_uncertain" for s in shipments
        )
        uncertain_generate = any(
            s.status == "generate_uncertain" for s in shipments
        )
        preparing = any(s.status == "cart_preparing" for s in shipments)
        blocked_flow = (
            uncertain_cart
            or uncertain_purchase
            or uncertain_generate
            or preparing
        )
        terminal_all = bool(shipments) and all(
            s.status in _CART_TERMINAL_STATES for s in shipments
        )
        redo = any(
            s.status == "cart_failed" and not s.remote_order_id
            for s in shipments
        )
        flags["can_discard_uncertain"] = uncertain_cart
        flags["can_sync"] = any(s.remote_order_id for s in shipments)
        flags["can_add_to_cart"] = bool(
            origin_ok
            and service_ok
            and not blocked_flow
            and (not shipments or terminal_all or redo)
        )
        flags["can_purchase"] = bool(
            not blocked_flow and any(s.status == "pending" for s in shipments)
        )
        flags["can_generate"] = bool(
            not blocked_flow and any(s.status == "released" for s in shipments)
        )
        flags["can_print"] = bool(active) and all(
            s.status in _PRINTABLE_STATES and s.remote_order_id for s in active
        )
        if uncertain_cart:
            blocked = "cart_uncertain"
        elif uncertain_purchase:
            blocked = "purchase_uncertain"
        elif uncertain_generate:
            blocked = "generate_uncertain"
        elif preparing:
            blocked = "shipment_unavailable"
        elif not shipments:
            if not origin_ok:
                blocked = "origin_incomplete"
            elif not service_ok:
                blocked = "shipment_unavailable"
            else:
                blocked = "no_shipment"
        elif (terminal_all or redo) and not origin_ok:
            blocked = "origin_incomplete"
        elif (terminal_all or redo) and not service_ok:
            blocked = "shipment_unavailable"
        elif not any(flags.values()):
            blocked = "shipment_unavailable"
    return {
        "version": sum(s.version for s in shipments),
        "attempt": attempt,
        "invoice_key": next(
            (s.invoice_key for s in shipments if s.invoice_key), ""
        ),
        "blocked_code": blocked,
        "price_mismatch": price_mismatch,
        **flags,
    }