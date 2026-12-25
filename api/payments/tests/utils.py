import hashlib
import hmac
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from orders.models import Order
from orders.tests.utils import OrderAPITestBase
from payments.gateway import PaymentProviderError, ProviderResponse
from payments.models import PaymentAttempt, PaymentInstallmentRate, PaymentSettings
from payments.services import compute_plan, public_payment_options
from products.models import StockMovement, Variant
from shipping.models import ShippingQuote, ShippingQuoteOption

RUNTIME_OVERRIDES = dict(
    MERCADOPAGO_ENABLED=True,
    MERCADOPAGO_ENVIRONMENT="sandbox",
    MERCADOPAGO_PUBLIC_KEY="TEST-public-key",
    MERCADOPAGO_ACCESS_TOKEN="TEST-access-secret",
    MERCADOPAGO_WEBHOOK_SECRET="TEST-webhook-secret",
    MERCADOPAGO_SELLER_USER_ID="12345",
    MERCADOPAGO_TIMEOUT_SECONDS=5.0,
    PAYMENTS_API_RATE_LIMIT_USER=1000,
    PAYMENTS_RECONCILE_INTERVAL_SECONDS=0,
)


class FakeGateway:
    def __init__(self, create=None, get=None, cancel=None, search=None):
        self.calls = []
        self.create_handler = create
        self.get_handler = get
        self.cancel_handler = cancel
        self.search_handler = search
        self.create_count = 0

    def _resolve(self, handler, default_status, *args):
        if handler is None:
            raise PaymentProviderError("payment_provider_unavailable", retryable=True)
        if isinstance(handler, list):
            if not handler:
                raise PaymentProviderError("payment_provider_unavailable", retryable=True)
            handler = handler.pop(0)
        if callable(handler):
            value = handler(*args)
        else:
            value = handler
        if isinstance(value, Exception):
            raise value
        if isinstance(value, ProviderResponse):
            return value
        if isinstance(value, dict):
            return ProviderResponse(default_status, value)
        if isinstance(value, tuple):
            status, data = value
            return ProviderResponse(status, data)
        raise AssertionError("invalid fake handler result")

    def create_order(self, payload, *, idempotency_key):
        self.calls.append(("create", payload, idempotency_key))
        self.create_count += 1
        return self._resolve(
            self.create_handler, 201, payload, idempotency_key
        )

    def get_order(self, order_id):
        self.calls.append(("get", order_id))
        return self._resolve(self.get_handler, 200, order_id)

    def cancel_order(self, order_id, *, idempotency_key):
        self.calls.append(("cancel", order_id, idempotency_key))
        return self._resolve(self.cancel_handler, 200, order_id)

    def search_order_by_reference(
        self, external_reference, *, begin_date, end_date, page=None, page_size=None
    ):
        self.calls.append(
            ("search", external_reference, begin_date, end_date, page, page_size)
        )
        args = (external_reference, begin_date, end_date)
        if page is not None:
            args = (*args, page, page_size)
        try:
            return self._resolve(
                self.search_handler, 200, *args
            )
        except TypeError:
            if page is None:
                raise
            return self._resolve(
                self.search_handler,
                200,
                external_reference,
                begin_date,
                end_date,
            )


def provider_order(
    payload,
    *,
    order_id="ORD01TESTORDER0001",
    status="processed",
    status_detail="accredited",
    payment_status=None,
    payment_status_detail=None,
    amount=None,
    currency="BRL",
    user_id="12345",
    external_reference=None,
    payment_method_id=None,
    payment_type=None,
    installments=None,
    method_extra=None,
    extra=None,
    config=None,
):
    money = amount if amount is not None else payload["total_amount"]
    payment = payload["transactions"]["payments"][0]
    pm_payload = payment["payment_method"]
    method_type = payment_type or pm_payload["type"]
    method_id = payment_method_id or pm_payload.get("id")
    installments_value = (
        installments
        if installments is not None
        else pm_payload.get("installments", 1)
    )
    data = {
        "id": order_id,
        "type": "online",
        "processing_mode": "automatic",
        "external_reference": (
            external_reference
            if external_reference is not None
            else payload["external_reference"]
        ),
        "total_amount": money,
        "currency": currency,
        "user_id": user_id,
        "status": status,
        "status_detail": status_detail,
        "transactions": {
            "payments": [
                {
                    "id": "PAY01TESTTRANSACTION01",
                    "amount": money,
                    "paid_amount": money,
                    "status": payment_status or status,
                    "status_detail": payment_status_detail or status_detail,
                    "payment_method": {
                        "id": method_id,
                        "type": method_type,
                        "installments": installments_value,
                        **(method_extra or {}),
                    },
                }
            ]
        },
    }
    if status == "processed" and status_detail == "accredited":
        data["total_paid_amount"] = money
    if config is not None:
        data["config"] = config
    if extra:
        data.update(extra)
    return data


def pix_pending_order(payload, **overrides):
    method_extra = {
        "qr_code": "00020126580014br.gov.bcb.pix-test-code",
        "qr_code_base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB",
        "ticket_url": "https://www.mercadopago.com.br/sandbox/payments/1/ticket",
    }
    method_extra.update(overrides.pop("method_extra", {}))
    return provider_order(
        payload,
        status="action_required",
        status_detail="waiting_transfer",
        payment_status="action_required",
        payment_status_detail="waiting_transfer",
        method_extra=method_extra,
        **overrides,
    )


def challenge_order(payload, **overrides):
    method_extra = {
        "transaction_security": {
            "status": "CHALLENGE",
            "type": "three_ds",
            "url": (
                "https://www.mercadopago.com.br/auth/card/validation/pages/"
                "remedies/test-challenge?display_mode=self_hosted"
            ),
        }
    }
    method_extra.update(overrides.pop("method_extra", {}))
    return provider_order(
        payload,
        status="action_required",
        status_detail="pending_challenge",
        payment_status="action_required",
        payment_status_detail="pending_challenge",
        method_extra=method_extra,
        **overrides,
    )


def signed_webhook_headers(
    data_id,
    *,
    secret="TEST-webhook-secret",
    request_id="req-123",
    timestamp_ms=None,
):
    timestamp_ms = timestamp_ms or int(timezone.now().timestamp() * 1000)
    manifest = f"id:{data_id.lower()};request-id:{request_id};ts:{timestamp_ms};"
    signature = hmac.new(
        secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return {
        "HTTP_X_SIGNATURE": f"ts={timestamp_ms},v1={signature}",
        "HTTP_X_REQUEST_ID": request_id,
    }


def webhook_body(data, *, action="order.processed", live_mode=False, user_id="12345"):
    sanitized_data = {
        "id": data["id"],
        "external_reference": data["external_reference"],
        "status": data["status"],
        "status_detail": data["status_detail"],
        "total_amount": data["total_amount"],
        "currency_id": data.get("currency") or data.get("currency_id") or "BRL",
        "transactions": data["transactions"],
    }
    return {
        "action": action,
        "api_version": "v1",
        "application_id": "app-test",
        "data": sanitized_data,
        "date_created": "2026-12-23T12:00:00Z",
        "live_mode": live_mode,
        "type": "order",
        "user_id": user_id,
    }


@override_settings(**RUNTIME_OVERRIDES)
class PaymentAPITestBase(OrderAPITestBase):
    def setUp(self):
        super().setUp()
        self.payment_settings = PaymentSettings.objects.create(
            pk=1,
            card_enabled=True,
            pix_enabled=True,
            max_installments=3,
            seller_absorbs_installments=True,
            store_surcharge_enabled=True,
        )
        PaymentInstallmentRate.objects.bulk_create(
            [
                PaymentInstallmentRate(
                    settings=self.payment_settings,
                    installments=1,
                    rate_percent=Decimal("2.0000"),
                ),
                PaymentInstallmentRate(
                    settings=self.payment_settings,
                    installments=2,
                    rate_percent=Decimal("5.0000"),
                ),
                PaymentInstallmentRate(
                    settings=self.payment_settings,
                    installments=3,
                    rate_percent=Decimal("10.0000"),
                ),
            ]
        )
        self.gateway = FakeGateway()
        self.gateway_patcher = patch(
            "payments.services.get_gateway",
            side_effect=lambda runtime=None: self.gateway,
        )
        self.gateway_patcher.start()
        self.addCleanup(self.gateway_patcher.stop)

    def make_payment_order(self, *, quantity=1, stock=3, commercial_limit=5, price="100.00", shipping="20.00"):
        listing, variant = self.make_single(
            name=f"Faca Pay {uuid.uuid4().hex[:5]}",
            sku=f"PAY-{uuid.uuid4().hex[:8]}",
            base_price=price,
            stock=stock,
            commercial_limit=commercial_limit,
        )
        self.use_priced_provider(custom_price=shipping)
        quote = self.create_quote(
            [self.single_item(listing, variant, quantity=quantity)]
        )
        order = self.create_order(quote)
        stored = Order.objects.get(pk=order["order_id"])
        return stored, listing, variant, quote

    def order_payment_options(self, order_id):
        response = self.client.get(
            f"/api/orders/{order_id}/payment-options/"
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        return response.json()["options"]

    def post_attempt(self, order_id, payload, *, token=None):
        return self.post_order(
            payload,
            token=token,
            path=f"/api/orders/{order_id}/payments/",
        )

    def attempt_payload(self, method="pix", *, installments=1, token="a" * 32, brand="visa", settings_version=None, operation_id=None):
        if settings_version is None:
            settings_version = PaymentSettings.objects.get(pk=1).version
        payload = {
            "operation_id": operation_id or str(uuid.uuid4()),
            "method": method,
            "settings_version": settings_version,
        }
        if method == "card":
            payload.update(
                {
                    "installments": installments,
                    "card_token": token,
                    "payment_method_id": brand,
                }
            )
        return payload

    def create_pix_attempt(self, order, **kwargs):
        payload = self.attempt_payload("pix", **kwargs)
        response = self.post_attempt(order.pk, payload)
        self.assertEqual(response.status_code, 201, response.content.decode())
        return response.json()["attempt"], payload

    def create_card_attempt(self, order, **kwargs):
        payload = self.attempt_payload("card", **kwargs)
        response = self.post_attempt(order.pk, payload)
        self.assertEqual(response.status_code, 201, response.content.decode())
        return response.json()["attempt"], payload

    def historical_card_attempt(self, order, *, installments=3, rate="8.0000"):
        operation_id = uuid.uuid4()
        plan = compute_plan(order.total, Decimal(rate), installments)
        return PaymentAttempt.objects.create(
            order=order,
            user=self.user,
            method=PaymentAttempt.Method.CARD,
            operation_id=operation_id,
            intent_signature="a" * 64,
            reference=f"AP{operation_id.hex}",
            provider_idempotency_key=str(operation_id),
            status=PaymentAttempt.Status.PREPARING,
            base_amount=plan["base_amount"],
            rate_percent=Decimal(rate),
            surcharge_amount=plan["surcharge_amount"],
            total_amount=plan["total_amount"],
            installment_amount=plan["installment_amount"],
            installments=installments,
            settings_version=self.payment_settings.version,
            environment=PaymentAttempt.Environment.SANDBOX,
            credential_fingerprint=hashlib.sha256(b"TEST-access-secret").hexdigest(),
            card_brand="visa",
        )

    def historical_card_provider_order(self, attempt, **overrides):
        return provider_order(
            {
                "total_amount": str(attempt.total_amount),
                "external_reference": attempt.reference,
                "transactions": {"payments": [{"payment_method": {
                    "id": attempt.card_brand,
                    "type": "credit_card",
                    "installments": attempt.installments,
                }}]},
            },
            **overrides,
        )

    def get_attempt(self, order_id, attempt_id):
        return self.client.get(
            f"/api/orders/{order_id}/payments/{attempt_id}/"
        )
