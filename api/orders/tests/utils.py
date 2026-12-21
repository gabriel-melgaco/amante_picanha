import json
import uuid
from decimal import Decimal

from shipping.tests.test_quotes import (
    KEY,
    REDIRECT,
    QuoteAPITestBase,
    provider_service,
)

ORDERS_URL = "/api/orders/"
MANAGEMENT_ORDERS_URL = "/api/management/orders/"


def order_url(order_id):
    return f"{ORDERS_URL}{order_id}/"


def cancel_order_url(order_id):
    return f"{ORDERS_URL}{order_id}/cancel/"


def management_order_url(order_id):
    return f"{MANAGEMENT_ORDERS_URL}{order_id}/"


def management_cancel_order_url(order_id):
    return f"{MANAGEMENT_ORDERS_URL}{order_id}/cancel/"


def priced_service(
    payload,
    *,
    service_id=10,
    company_id=1,
    custom_price="20.00",
    price="25.00",
    custom_time=3,
    delivery_time=5,
):
    """Provider fake whose package insurance always matches quoted volumes."""
    subtotal = sum(
        (Decimal(volume["insurance"]) for volume in payload["volumes"]),
        Decimal("0.00"),
    )
    return provider_service(
        service_id=service_id,
        company_id=company_id,
        custom_price=custom_price,
        price=price,
        custom_time=custom_time,
        delivery_time=delivery_time,
        packages=[
            {
                "format": "box",
                "dimensions": {"height": 10, "width": 20, "length": 30},
                "weight": "1.450",
                "insurance_value": format(subtotal, ".2f"),
                "products": [],
            }
        ],
    )


def priced_provider(**overrides):
    return lambda payload: [priced_service(payload, **overrides)]


class OrderAPITestBase(QuoteAPITestBase):
    def use_priced_provider(self, **overrides):
        self.patch_provider(side_effect=priced_provider(**overrides))

    def create_quote(
        self,
        items,
        *,
        address_id=None,
        provider=None,
    ):
        if provider is not None:
            self.patch_provider(side_effect=provider)
        payload = {
            "address_id": address_id or self.address.pk,
            "items": items,
        }
        response = self.post_quote(payload)
        self.assertEqual(
            response.status_code,
            201,
            response.content.decode(),
        )
        return response.json()["quote"]

    def single_item(
        self,
        listing,
        variant,
        *,
        quantity=1,
        options=None,
    ):
        item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": quantity,
        }
        if options is not None:
            item["options"] = options
        return item

    def kit_item(self, kit, *, quantity=1):
        return {
            "listing_id": kit.pk,
            "kind": "kit",
            "quantity": quantity,
        }

    def order_payload(self, quote, *, service_id=10, operation_id=None):
        return {
            "quote_id": quote["quote_id"],
            "service_id": service_id,
            "operation_id": operation_id or str(uuid.uuid4()),
        }

    def post_order(
        self,
        payload,
        *,
        token=None,
        path=ORDERS_URL,
    ):
        if token is None:
            token = self.csrf_token()
        return self.client.post(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def create_order(self, quote, *, service_id=10, operation_id=None):
        response = self.post_order(
            self.order_payload(
                quote,
                service_id=service_id,
                operation_id=operation_id,
            )
        )
        self.assertEqual(
            response.status_code,
            201,
            response.content.decode(),
        )
        return response.json()["order"]

    def relative_iso(self, field="created_at"):
        return getattr(self, field)
