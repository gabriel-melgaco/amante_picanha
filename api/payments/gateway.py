"""Strict official-SDK adapter for Mercado Pago Orders API calls.

The SDK version pinned by this project exposes /v1/orders create/get/search/
cancel, so no ad-hoc HTTP transport is needed. Transport failures are reduced
to stable local codes and never include provider payloads or credentials.
"""
from dataclasses import dataclass

import requests

from .config import get_mercado_pago_runtime

MAX_IDEMPOTENCY_KEY_LENGTH = 128


class PaymentProviderError(Exception):
    def __init__(self, code, *, retryable=False, status_code=0):
        self.code = code
        self.retryable = bool(retryable)
        self.status_code = status_code
        super().__init__(code)


@dataclass(frozen=True)
class ProviderResponse:
    status_code: int
    data: object


def _safe_int(value):
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


class MercadoPagoGateway:
    def __init__(self, runtime):
        if not runtime.ready:
            raise PaymentProviderError(
                runtime.error_code or "payment_provider_not_configured"
            )
        self.runtime = runtime

    def _options(self, idempotency_key=None):
        import mercadopago

        headers = {}
        if idempotency_key is not None:
            key = str(idempotency_key)
            if not 1 <= len(key) <= MAX_IDEMPOTENCY_KEY_LENGTH:
                raise PaymentProviderError("payment_invalid_idempotency_key")
            headers["x-idempotency-key"] = key
        return mercadopago.config.RequestOptions(
            access_token=self.runtime.access_token,
            connection_timeout=float(self.runtime.timeout_seconds),
            max_retries=0,
            custom_headers=headers or None,
        )

    def _client(self):
        import mercadopago

        return mercadopago.SDK(
            self.runtime.access_token,
            request_options=self._options(),
        )

    def _call(self, action):
        try:
            result = action()
        except requests.Timeout:
            raise PaymentProviderError(
                "payment_provider_timeout", retryable=True
            ) from None
        except requests.RequestException:
            raise PaymentProviderError(
                "payment_provider_unavailable", retryable=True
            ) from None
        except PaymentProviderError:
            raise
        except Exception:
            # SDK parse/serialization errors can contain provider payloads.
            raise PaymentProviderError(
                "payment_provider_invalid_response", retryable=True
            ) from None
        if not isinstance(result, dict):
            raise PaymentProviderError(
                "payment_provider_invalid_response", retryable=True
            )
        status_code = _safe_int(result.get("status"))
        if status_code == 0:
            raise PaymentProviderError(
                "payment_provider_unavailable", retryable=True
            )
        data = result.get("response")
        if status_code >= 200 and status_code < 300:
            if not isinstance(data, (dict, list)):
                raise PaymentProviderError(
                    "payment_provider_invalid_response", retryable=True
                )
        elif data is not None and not isinstance(data, (dict, list)):
            data = {}
        return ProviderResponse(status_code=status_code, data=data)

    def create_order(self, payload, *, idempotency_key):
        import mercadopago

        options = self._options(idempotency_key)

        def action():
            sdk = mercadopago.SDK(
                self.runtime.access_token,
                request_options=self._options(),
            )
            return sdk.order().create(payload, options)

        return self._call(action)

    def get_order(self, order_id):
        if not isinstance(order_id, str) or not order_id:
            raise PaymentProviderError("payment_invalid_provider_order_id")

        def action():
            return self._client().order().get(order_id)

        return self._call(action)

    def cancel_order(self, order_id, *, idempotency_key):
        if not isinstance(order_id, str) or not order_id:
            raise PaymentProviderError("payment_invalid_provider_order_id")
        options = self._options(idempotency_key)

        def action():
            return self._client().order().cancel(order_id, options)

        return self._call(action)

    def search_order_by_reference(
        self, external_reference, *, begin_date, end_date, page=None, page_size=None
    ):
        filters = {
            "external_reference": external_reference,
            "type": "online",
            "begin_date": begin_date,
            "end_date": end_date,
            "page": 1 if page is None else page,
            "page_size": 20 if page_size is None else page_size,
        }

        def action():
            return self._client().order().search(filters)

        return self._call(action)


def get_gateway(runtime=None):
    runtime = runtime or get_mercado_pago_runtime()
    return MercadoPagoGateway(runtime)
