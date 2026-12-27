from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from clients.services import create_address, confirm_client_profile
from clients.tests.api_utils import PJ, address_payload
from orders.models import Order, OrderEmailNotification
from orders.services import OrderNotFound
from orders.tests.utils import OrderAPITestBase
from shipping.errors import MelhorEnvioDomainError, ShippingValidationError
from shipping.fulfillment_services import (
    SHIPMENT_STATUS_LABELS,
    add_order_to_cart,
    apply_shipment_status,
    build_cart_payloads,
    cart_tag,
    discard_uncertain_cart,
    generate_order_labels,
    parse_cart_tag,
    print_order_labels,
    purchase_order_shipments,
    queue_fulfillment_emails,
    refreshed_active_attempt,
    shipment_capabilities,
    sync_order_shipments,
    validate_invoice_key,
)
from shipping.melhor_envio import (
    CartShipmentInfo,
    CheckoutShipmentInfo,
    PurchaseInfo,
    TrackingInfo,
)
from shipping.crypto import encrypt_token
from shipping.models import (
    MelhorEnvioConnection,
    MelhorEnvioService,
    MelhorEnvioShipment,
    ShippingOrigin,
)
from shipping.tests.test_quotes import provider_service

INVOICE_KEY = "12345678901234567890123456789012345678901234"


def domain_error(code, status=409):
    return MelhorEnvioDomainError(code, "sanitized", status=status)


def cart_info(remote_id, price="20.00"):
    return CartShipmentInfo(
        id=remote_id, protocol=f"protocol-{remote_id}", price=Decimal(price),
        status="pending",
    )


def purchase_info(*shipments):
    return PurchaseInfo(
        id="purchase-1",
        total=sum((item.price for item in shipments), Decimal("0.00")),
        status="released",
        shipments=tuple(shipments),
    )


def tracking_info(remote_id, status, **overrides):
    values = {
        "id": remote_id,
        "status": status,
        "tracking_code": None,
        "tracking_url": None,
        "protocol": "",
        "posted_at": None,
        "delivered_at": None,
    }
    values.update(overrides)
    return TrackingInfo(**values)


def multi_volume_provider(payload):
    """One provider package per quoted volume, insurance matching each box."""
    packages = [
        {
            "format": "box",
            "dimensions": {
                "height": int(volume["height"]),
                "width": int(volume["width"]),
                "length": int(volume["length"]),
            },
            "weight": format(Decimal(volume["weight"]), ".3f"),
            "insurance_value": format(Decimal(volume["insurance"]), ".2f"),
            "products": [],
        }
        for volume in payload["volumes"]
    ]
    return [
        provider_service(
            service_id=10, company_id=1, custom_price="20.00", price="25.00",
            packages=packages,
        )
    ]


class FulfillmentTestBase(OrderAPITestBase):
    def setUp(self):
        super().setUp()
        ShippingOrigin.objects.filter(pk=1).update(
            document="52998224725", state_register="ISENTO"
        )
        self.origin.refresh_from_db()
        self.full_scopes = list(self.connection.granted_scopes)
        self.listing, self.variant = self.make_single()
        self.use_priced_provider()
        self.order = self.make_paid_order(
            [self.single_item(self.listing, self.variant)]
        )

    def recreate_connection(self):
        now = timezone.now()
        self.connection = MelhorEnvioConnection.objects.create(
            pk=1,
            environment="sandbox",
            status="connected",
            external_account_id="account-quote",
            account_name="Conta Quote",
            account_email="quote@example.com",
            granted_scopes=list(self.full_scopes),
            access_token_ciphertext=encrypt_token("fixture-quote-access"),
            refresh_token_ciphertext=encrypt_token("fixture-quote-refresh"),
            access_token_expires_at=now + timedelta(days=10),
            refresh_token_expires_at=now + timedelta(days=30),
            connected_at=now - timedelta(days=1),
        )

    def make_paid_order(self, items, *, user=None, address_id=None, provider=None):
        if user is not None:
            self.client.force_login(user)
        quote = self.create_quote(
            items, address_id=address_id, provider=provider
        )
        data = self.create_order(quote)
        order = Order.objects.get(pk=data["order_id"])
        Order.objects.filter(pk=order.pk).update(
            status="paid", paid_at=timezone.now()
        )
        order.refresh_from_db()
        return order

    def make_shipment(self, order=None, **overrides):
        values = {
            "order": order or self.order,
            "environment": "sandbox",
            "attempt": 1,
            "volume_index": 0,
            "status": "pending",
            "remote_order_id": "ME-1",
            "cart_price": Decimal("20.00"),
        }
        values.update(overrides)
        return MelhorEnvioShipment.objects.create(**values)

    def patch_cart(self, side_effect):
        patcher = patch(
            "shipping.fulfillment_services.add_melhor_envio_to_cart",
            side_effect=side_effect,
        )
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def patch_purchase(self, side_effect):
        patcher = patch(
            "shipping.fulfillment_services.purchase_melhor_envio_shipments",
            side_effect=side_effect,
        )
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def patch_generate(self, side_effect):
        patcher = patch(
            "shipping.fulfillment_services.generate_melhor_envio_labels",
            side_effect=side_effect,
        )
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def patch_print(self, side_effect):
        patcher = patch(
            "shipping.fulfillment_services.print_melhor_envio_labels",
            side_effect=side_effect,
        )
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def patch_tracking(self, side_effect):
        patcher = patch(
            "shipping.fulfillment_services.get_melhor_envio_tracking",
            side_effect=side_effect,
        )
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def shipments(self, order=None):
        return list(
            (order or self.order).melhor_envio_shipments.order_by(
                "attempt", "volume_index"
            )
        )

    def expected_tags(self, order, attempt, volume_index):
        base = settings.ACCOUNTS_FRONTEND_BASE_URL.rstrip("/")
        return [
            {
                "tag": cart_tag(order.pk, attempt, volume_index),
                "url": f"{base}/account/orders/{order.pk}",
            }
        ]


class CartTagAndInvoiceKeyTests(FulfillmentTestBase):
    def test_cart_tag_roundtrip_and_parse_rejects_invalid(self):
        tag = cart_tag(self.order.pk, 2, 3)
        self.assertEqual(tag, f"amante:{self.order.pk}:a2:v3")
        self.assertEqual(parse_cart_tag(tag), (str(self.order.pk), 2, 3))
        for invalid in (
            None,
            "",
            "amante:123:a1:v0",
            f"amante:{self.order.pk}:a0:v0",
            f"amante:{self.order.pk}:a1:v-1",
            f"amante:{self.order.pk}:a1",
            f"other:{self.order.pk}:a1:v0",
            f"amante:{self.order.pk}:a1:v0:extra",
            "amante:not-a-uuid:a1:v0",
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(parse_cart_tag(invalid))

    def test_validate_invoice_key_accepts_empty_and_44_digits(self):
        self.assertEqual(validate_invoice_key(""), "")
        self.assertEqual(validate_invoice_key(None), "")
        self.assertEqual(validate_invoice_key(INVOICE_KEY), INVOICE_KEY)
        for invalid in ("123", INVOICE_KEY[:-1], INVOICE_KEY + "0",
                        INVOICE_KEY[:-1] + "a", 44 * 1):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ShippingValidationError) as caught:
                    validate_invoice_key(invalid)
                self.assertIn("invoice_key", caught.exception.fields)

    def test_status_labels_cover_all_model_states(self):
        self.assertEqual(
            set(SHIPMENT_STATUS_LABELS),
            {value for value, _label in MelhorEnvioShipment.Status.choices},
        )
        self.assertTrue(all(SHIPMENT_STATUS_LABELS.values()))


class BuildCartPayloadTests(FulfillmentTestBase):
    SENDER_KEYS = {
        "name",
        "phone",
        "email",
        "document",
        "company_document",
        "state_register",
        "postal_code",
        "address",
        "number",
        "complement",
        "district",
        "city",
        "state_abbr",
        "country_id",
    }
    RECIPIENT_KEYS = {
        "name",
        "phone",
        "email",
        "document",
        "company_document",
        "postal_code",
        "address",
        "number",
        "complement",
        "district",
        "city",
        "state_abbr",
        "country_id",
    }
    PRODUCT_KEYS = {"name", "quantity", "unitary_value"}
    VOLUME_KEYS = {"height", "width", "length", "weight"}
    OPTION_KEYS = {
        "insurance_value",
        "receipt",
        "own_hand",
        "reverse",
        "non_commercial",
        "tags",
    }

    def assert_remote_address(self, party, *, keys, address):
        street = address["street"] if isinstance(address, dict) else address.street
        state = address["state"] if isinstance(address, dict) else address.state
        self.assertEqual(set(party), keys)
        self.assertEqual(party["address"], street)
        self.assertEqual(party["state_abbr"], state)
        self.assertEqual(party["country_id"], "BR")
        self.assertNotIn("street", party)
        self.assertNotIn("state", party)

    def make_kit_order(self):
        kit = self.make_kit([{"variant": self.variant.pk, "quantity": 2}])
        return self.make_paid_order(
            [
                self.single_item(self.listing, self.variant, quantity=2),
                self.kit_item(kit),
            ]
        )

    def test_build_cart_payload_pf_pj_with_and_without_invoice(self):
        order = self.make_kit_order()
        snapshot_fields = (
            "local_boxes_snapshot",
            "provider_packages_snapshot",
            "address_snapshot",
            "buyer_snapshot",
            "service_snapshot",
        )
        snapshots = {
            field: deepcopy(getattr(order, field))
            for field in snapshot_fields
        }
        payloads = build_cart_payloads(order)
        self.assertEqual(len(payloads), 1)
        payload = payloads[0]
        self.assertEqual(
            set(payload), {"service", "from", "to", "products", "volumes", "options"}
        )
        self.assertEqual(payload["service"], 10)

        sender = payload["from"]
        self.assert_remote_address(
            sender, keys=self.SENDER_KEYS, address=self.origin
        )
        self.assertEqual(sender["document"], "52998224725")
        self.assertEqual(sender["company_document"], "")
        self.assertEqual(sender["name"], "Amante da Picanha")
        self.assertEqual(sender["postal_code"], "01310100")
        self.assertEqual(sender["state_register"], "ISENTO")

        recipient = payload["to"]
        self.assert_remote_address(
            recipient,
            keys=self.RECIPIENT_KEYS,
            address=order.address_snapshot,
        )
        self.assertEqual(recipient["document"], "52998224725")
        self.assertEqual(recipient["company_document"], "")
        self.assertEqual(recipient["name"], "Ana Silva")
        self.assertEqual(recipient["email"], order.user.email)
        self.assertEqual(recipient["postal_code"], "01310100")
        self.assertEqual(recipient["number"], "1000")
        self.assertEqual(recipient["complement"], "10o andar")
        self.assertEqual(recipient["district"], "Bela Vista")
        self.assertEqual(recipient["city"], "São Paulo")

        items = list(order.items.order_by("sort_order", "pk"))
        products = payload["products"]
        self.assertEqual(len(products), 2)
        self.assertEqual(set(products[0]), self.PRODUCT_KEYS)
        self.assertNotIn("id", products[0])
        self.assertEqual(products[0]["name"], items[0].name)
        self.assertEqual(products[0]["quantity"], "2")
        self.assertEqual(products[0]["unitary_value"], "100.00")
        self.assertEqual(set(products[1]), self.PRODUCT_KEYS)
        self.assertNotIn("id", products[1])
        self.assertEqual(products[1]["name"], items[1].name)
        self.assertEqual(products[1]["quantity"], "1")
        self.assertEqual(products[1]["unitary_value"], "199.90")

        volumes = payload["volumes"]
        self.assertEqual(len(volumes), 1)
        volume = volumes[0]
        self.assertEqual(set(volume), self.VOLUME_KEYS)
        self.assertNotIn("format", volume)
        self.assertNotIn("insurance_value", volume)
        for key in ("height", "width", "length"):
            self.assertIsInstance(volume[key], int)
        self.assertIsInstance(volume["weight"], Decimal)

        options = payload["options"]
        self.assertEqual(set(options), self.OPTION_KEYS)
        self.assertEqual(Decimal(options["insurance_value"]), order.subtotal)
        self.assertIs(options["receipt"], False)
        self.assertIs(options["own_hand"], False)
        self.assertIs(options["reverse"], False)
        self.assertIs(options["non_commercial"], True)
        self.assertNotIn("invoice", options)
        self.assertEqual(options["tags"], self.expected_tags(order, 1, 0))

        with_invoice = build_cart_payloads(order, invoice_key=INVOICE_KEY)[0]
        self.assertEqual(
            set(with_invoice["options"]), self.OPTION_KEYS | {"invoice"}
        )
        self.assertEqual(
            Decimal(with_invoice["options"]["insurance_value"]),
            order.subtotal,
        )
        self.assertIs(with_invoice["options"]["non_commercial"], False)
        self.assertEqual(with_invoice["options"]["invoice"], {"key": INVOICE_KEY})
        self.assertEqual(
            with_invoice["from"]["state_register"], self.origin.state_register
        )
        self.assert_remote_address(
            with_invoice["from"], keys=self.SENDER_KEYS, address=self.origin
        )
        self.assert_remote_address(
            with_invoice["to"],
            keys=self.RECIPIENT_KEYS,
            address=order.address_snapshot,
        )

        ShippingOrigin.objects.filter(pk=1).update(state_register="")
        without_register = build_cart_payloads(order)[0]
        self.assertEqual(without_register["from"]["state_register"], "")
        self.assertNotIn("invoice", without_register["options"])
        self.assertEqual(
            Decimal(without_register["options"]["insurance_value"]),
            order.subtotal,
        )

        for field, expected in snapshots.items():
            self.assertEqual(getattr(order, field), expected, field)
        order.refresh_from_db()
        for field, expected in snapshots.items():
            self.assertEqual(getattr(order, field), expected, field)

    def test_build_cart_payload_pj_sender_and_recipient(self):
        ShippingOrigin.objects.filter(pk=1).update(document="12345678901234")
        pj_user = self.create_user("pj-fulfillment@example.com", verified=True)
        confirm_client_profile(pj_user, **PJ)
        pj_address = create_address(pj_user, **address_payload())
        order = self.make_paid_order(
            [self.single_item(self.listing, self.variant)],
            user=pj_user,
            address_id=pj_address.pk,
        )
        payload = build_cart_payloads(order)[0]
        self.assert_remote_address(
            payload["from"], keys=self.SENDER_KEYS, address=self.origin
        )
        self.assert_remote_address(
            payload["to"],
            keys=self.RECIPIENT_KEYS,
            address=order.address_snapshot,
        )
        self.assertEqual(payload["from"]["company_document"], "12345678901234")
        self.assertEqual(payload["from"]["document"], "")
        self.assertEqual(payload["to"]["company_document"], "12ABC34501DE35")
        self.assertEqual(payload["to"]["document"], "")
        self.assertEqual(payload["to"]["name"], "Picanha Alfa Ltda")
        self.assertEqual(
            Decimal(payload["options"]["insurance_value"]), order.subtotal
        )

        with_invoice = build_cart_payloads(order, invoice_key=INVOICE_KEY)[0]
        self.assertEqual(with_invoice["from"]["company_document"], "12345678901234")
        self.assertEqual(with_invoice["from"]["document"], "")
        self.assertEqual(with_invoice["to"]["company_document"], "12ABC34501DE35")
        self.assertEqual(with_invoice["to"]["document"], "")
        self.assertEqual(
            with_invoice["from"]["state_register"], self.origin.state_register
        )
        self.assertEqual(with_invoice["options"]["invoice"], {"key": INVOICE_KEY})
        self.assertIs(with_invoice["options"]["non_commercial"], False)
        self.assertEqual(
            Decimal(with_invoice["options"]["insurance_value"]), order.subtotal
        )

    def test_build_cart_payload_multiple_volumes_have_unique_tags(self):
        order = self.make_paid_order(
            [self.single_item(self.listing, self.variant, quantity=9)],
            provider=multi_volume_provider,
        )
        snapshot = deepcopy(order.provider_packages_snapshot)
        payloads = build_cart_payloads(order)
        self.assertEqual(len(payloads), 2)
        tags = [payload["options"]["tags"] for payload in payloads]
        self.assertEqual(
            tags,
            [
                self.expected_tags(order, 1, 0),
                self.expected_tags(order, 1, 1),
            ],
        )
        tag_names = [entry[0]["tag"] for entry in tags]
        self.assertEqual(len(set(tag_names)), 2)
        for index, payload in enumerate(payloads):
            self.assertEqual(len(payload["volumes"]), 1)
            self.assertEqual(set(payload["volumes"][0]), self.VOLUME_KEYS)
            self.assertNotIn("insurance_value", payload["volumes"][0])
            self.assertNotIn("format", payload["volumes"][0])
            self.assertEqual(set(payload["options"]), self.OPTION_KEYS)
            self.assertEqual(
                Decimal(payload["options"]["insurance_value"]),
                Decimal(snapshot[index]["insurance_value"]),
            )
            self.assert_remote_address(
                payload["from"], keys=self.SENDER_KEYS, address=self.origin
            )
            self.assert_remote_address(
                payload["to"],
                keys=self.RECIPIENT_KEYS,
                address=order.address_snapshot,
            )
            for product in payload["products"]:
                self.assertEqual(set(product), self.PRODUCT_KEYS)
                self.assertNotIn("id", product)
                self.assertIsInstance(product["quantity"], str)
                self.assertIsInstance(product["unitary_value"], str)
        insured = sum(
            (Decimal(payload["options"]["insurance_value"]) for payload in payloads),
            Decimal("0.00"),
        )
        self.assertEqual(insured, order.subtotal)
        quantities = [payload["products"][0]["quantity"] for payload in payloads]
        self.assertEqual(quantities, ["3", "6"])
        self.assertEqual(order.provider_packages_snapshot, snapshot)

    def test_build_cart_payload_blocks_invalid_inputs_before_provider(self):
        unpaid = self.make_paid_order(
            [self.single_item(self.listing, self.variant)]
        )
        Order.objects.filter(pk=unpaid.pk).update(status="awaiting_payment")
        unpaid.refresh_from_db()
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(unpaid)
        self.assertEqual(caught.exception.code, "melhor_envio_order_not_paid")

        with self.assertRaises(ShippingValidationError):
            build_cart_payloads(self.order, invoice_key="123")

        ShippingOrigin.objects.filter(pk=1).update(document="")
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(self.order)
        self.assertEqual(caught.exception.code, "melhor_envio_origin_incomplete")

        ShippingOrigin.objects.filter(pk=1).update(document="123")
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(self.order)
        self.assertEqual(caught.exception.code, "melhor_envio_origin_incomplete")

        ShippingOrigin.objects.filter(pk=1).delete()
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(self.order)
        self.assertEqual(caught.exception.code, "melhor_envio_origin_incomplete")

    def test_build_cart_payload_blocks_unmappable_volumes(self):
        Order.objects.filter(pk=self.order.pk).update(provider_packages_snapshot=[])
        self.order.refresh_from_db()
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(self.order)
        self.assertEqual(
            caught.exception.code, "melhor_envio_volume_mapping_unavailable"
        )

        Order.objects.filter(pk=self.order.pk).update(
            local_boxes_snapshot=[
                {
                    "index": 0,
                    "units": [{"key": "line-000-unit-0000", "line_index": 9}],
                }
            ]
        )
        self.order.refresh_from_db()
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(self.order)
        self.assertEqual(
            caught.exception.code, "melhor_envio_volume_mapping_unavailable"
        )

    def test_build_cart_payload_enforces_state_register_rules(self):
        ShippingOrigin.objects.filter(pk=1).update(state_register="123456789")
        non_commercial = build_cart_payloads(self.order)[0]
        self.assertEqual(non_commercial["from"]["state_register"], "")
        self.assertIs(non_commercial["options"]["non_commercial"], True)
        self.assertNotIn("invoice", non_commercial["options"])

        ShippingOrigin.objects.filter(pk=1).update(state_register="")
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            build_cart_payloads(self.order, invoice_key=INVOICE_KEY)
        self.assertEqual(
            caught.exception.code, "melhor_envio_state_register_required"
        )

        ShippingOrigin.objects.filter(pk=1).update(state_register="123456789")
        with_invoice = build_cart_payloads(
            self.order, invoice_key=INVOICE_KEY
        )[0]
        self.assertEqual(with_invoice["from"]["state_register"], "123456789")
        self.assertIs(with_invoice["options"]["non_commercial"], False)
        self.assertEqual(with_invoice["options"]["invoice"], {"key": INVOICE_KEY})


class AddToCartTests(FulfillmentTestBase):
    def two_volume_order(self):
        return self.make_paid_order(
            [self.single_item(self.listing, self.variant, quantity=9)],
            provider=multi_volume_provider,
        )

    def test_add_to_cart_is_idempotent_and_preserves_volume_partial_failure(self):
        order = self.two_volume_order()
        cart = self.patch_cart(
            [cart_info("ME-1"), domain_error("melhor_envio_provider_timeout", 504)]
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        rows = self.shipments(order)
        self.assertEqual([row.status for row in rows], ["pending", "cart_uncertain"])
        self.assertEqual(rows[0].remote_order_id, "ME-1")
        self.assertEqual(rows[0].protocol, "protocol-ME-1")
        self.assertEqual(rows[0].cart_price, Decimal("20.00"))
        self.assertIsNone(rows[0].lease_expires_at)
        self.assertIsNotNone(rows[0].status_changed_at)
        self.assertIsNone(rows[1].remote_order_id)

        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        self.assertEqual(cart.call_count, 2)

    def test_add_to_cart_definitive_partial_failure_retries_only_missing_volume(self):
        order = self.two_volume_order()
        self.patch_cart(
            [cart_info("ME-1"), domain_error("melhor_envio_provider_unavailable", 502)]
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_provider_unavailable")
        rows = self.shipments(order)
        self.assertEqual([row.status for row in rows], ["pending", "cart_failed"])
        self.assertEqual(rows[1].last_error_code, "melhor_envio_provider_unavailable")
        self.assertIsNotNone(rows[1].last_error_at)
        self.assertIsNone(rows[1].lease_expires_at)
        self.assertIsNone(rows[1].last_error_http_status)
        self.assertEqual(rows[1].last_error_fields, [])

        cart = self.patch_cart([cart_info("ME-2")])
        result = add_order_to_cart(order.pk)
        self.assertEqual(result.pk, order.pk)
        self.assertEqual(cart.call_count, 1)
        payload = cart.call_args[0][0]
        self.assertEqual(payload["options"]["tags"], self.expected_tags(order, 1, 1))
        rows = self.shipments(order)
        self.assertEqual([row.status for row in rows], ["pending", "pending"])
        self.assertEqual(rows[0].remote_order_id, "ME-1")
        self.assertEqual(rows[1].remote_order_id, "ME-2")
        self.assertEqual([row.attempt for row in rows], [1, 1])

    def test_add_to_cart_validation_error_retains_sanitized_metadata_and_retries_only_missing_volume(
        self,
    ):
        order = self.two_volume_order()
        validation = MelhorEnvioDomainError(
            "melhor_envio_provider_validation_error",
            "O Melhor Envio recusou os dados do envio.",
            status=422,
            http_status=422,
            validation_fields=("volumes", "from.document", "token"),
        )
        cart = self.patch_cart([cart_info("ME-1"), validation])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(order.pk)
        self.assertEqual(
            caught.exception.code, "melhor_envio_provider_validation_error"
        )
        self.assertEqual(caught.exception.status, 422)
        self.assertNotEqual(
            caught.exception.code, "melhor_envio_provider_unavailable"
        )
        rows = self.shipments(order)
        self.assertEqual([row.status for row in rows], ["pending", "cart_failed"])
        self.assertEqual(rows[0].remote_order_id, "ME-1")
        self.assertIsNone(rows[1].remote_order_id)
        self.assertEqual(
            rows[1].last_error_code, "melhor_envio_provider_validation_error"
        )
        self.assertEqual(rows[1].last_error_http_status, 422)
        self.assertEqual(
            rows[1].last_error_fields, ["from.document", "volumes"]
        )
        self.assertIsNone(rows[1].lease_expires_at)
        self.assertIsNotNone(rows[1].last_error_at)
        for secret in ("token", "52998224725", "Rua Confidencial"):
            self.assertNotIn(secret, repr(rows[1].last_error_fields))

        cart_retry = self.patch_cart([cart_info("ME-2")])
        result = add_order_to_cart(order.pk)
        self.assertEqual(result.pk, order.pk)
        self.assertEqual(cart.call_count, 2)
        self.assertEqual(cart_retry.call_count, 1)
        payload = cart_retry.call_args[0][0]
        self.assertEqual(
            payload["options"]["tags"], self.expected_tags(order, 1, 1)
        )
        rows = self.shipments(order)
        self.assertEqual([row.status for row in rows], ["pending", "pending"])
        self.assertEqual(rows[0].remote_order_id, "ME-1")
        self.assertEqual(rows[1].remote_order_id, "ME-2")
        self.assertEqual(rows[1].last_error_code, "")
        self.assertIsNone(rows[1].last_error_http_status)
        self.assertEqual(rows[1].last_error_fields, [])

    def test_add_to_cart_validation_failure_without_remote_id_follows_existing_retry(
        self,
    ):
        validation = MelhorEnvioDomainError(
            "melhor_envio_provider_validation_error",
            "O Melhor Envio recusou os dados do envio.",
            status=422,
            http_status=422,
            validation_fields=("volumes",),
        )
        self.patch_cart([validation])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(
            caught.exception.code, "melhor_envio_provider_validation_error"
        )
        first = self.shipments()[0]
        self.assertEqual(first.status, "cart_failed")
        self.assertIsNone(first.remote_order_id)
        self.assertEqual(first.last_error_http_status, 422)
        self.assertEqual(first.last_error_fields, ["volumes"])
        self.assertIsNone(first.lease_expires_at)

        cart_retry = self.patch_cart([cart_info("ME-2")])
        add_order_to_cart(self.order.pk)
        self.assertEqual(cart_retry.call_count, 1)
        rows = self.shipments()
        self.assertEqual([row.attempt for row in rows], [1, 2])
        self.assertEqual(rows[0].status, "cart_failed")
        self.assertEqual(rows[1].status, "pending")
        self.assertEqual(rows[1].remote_order_id, "ME-2")
        self.assertEqual(
            cart_retry.call_args[0][0]["options"]["tags"],
            self.expected_tags(self.order, 2, 0),
        )

    def test_add_to_cart_full_success_is_idempotent(self):
        cart = self.patch_cart([cart_info("ME-1")])
        result = add_order_to_cart(self.order.pk)
        self.assertEqual(result.pk, self.order.pk)
        self.assertEqual(cart.call_count, 1)
        row = self.shipments()[0]
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.cart_requested_at is not None, True)

        result = add_order_to_cart(self.order.pk)
        self.assertEqual(result.pk, self.order.pk)
        self.assertEqual(cart.call_count, 1)
        self.assertEqual(len(self.shipments()), 1)

    def test_add_to_cart_requires_paid_order_and_valid_invoice_key(self):
        Order.objects.filter(pk=self.order.pk).update(status="awaiting_payment")
        cart = self.patch_cart([cart_info("ME-1")])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_order_not_paid")
        cart.assert_not_called()

        with self.assertRaises(ShippingValidationError) as caught:
            add_order_to_cart(self.order.pk, invoice_key="bad")
        self.assertIn("invoice_key", caught.exception.fields)
        cart.assert_not_called()

    def test_add_to_cart_invoice_requires_state_register_before_provider(self):
        Order.objects.filter(pk=self.order.pk).update(status="paid")
        self.order.refresh_from_db()
        ShippingOrigin.objects.filter(pk=1).update(state_register="")
        cart = self.patch_cart([cart_info("ME-1")])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk, invoice_key=INVOICE_KEY)
        self.assertEqual(
            caught.exception.code, "melhor_envio_state_register_required"
        )
        cart.assert_not_called()
        self.assertEqual(self.shipments(), [])

    def test_add_to_cart_uncertain_requires_explicit_discard_and_new_attempt(self):
        cart = self.patch_cart(domain_error("melhor_envio_provider_timeout", 504))
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        row = self.shipments()[0]
        self.assertEqual(row.status, "cart_uncertain")
        self.assertEqual(row.last_error_code, "melhor_envio_provider_timeout")

        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        self.assertEqual(cart.call_count, 1)

        with self.assertRaises(ShippingValidationError) as caught:
            discard_uncertain_cart(self.order.pk, confirm=False)
        self.assertIn("confirm", caught.exception.fields)
        self.assertEqual(self.shipments()[0].status, "cart_uncertain")

        with self.assertRaises(OrderNotFound):
            discard_uncertain_cart("not-a-uuid", confirm=True)

        discard_uncertain_cart(self.order.pk, confirm=True)
        self.assertEqual(self.shipments()[0].status, "cart_failed")

        cart = self.patch_cart([cart_info("ME-9")])
        add_order_to_cart(self.order.pk)
        self.assertEqual(cart.call_count, 1)
        self.assertEqual(
            cart.call_args[0][0]["options"]["tags"],
            self.expected_tags(self.order, 2, 0),
        )
        rows = self.shipments()
        self.assertEqual([row.attempt for row in rows], [1, 2])
        self.assertEqual(rows[1].status, "pending")
        attempt, active = refreshed_active_attempt(self.order)
        self.assertEqual(attempt, 2)
        self.assertEqual([row.pk for row in active], [rows[1].pk])

    def test_add_to_cart_server_error_becomes_uncertain(self):
        cart = self.patch_cart(
            domain_error("melhor_envio_provider_server_error", 502)
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        row = self.shipments()[0]
        self.assertEqual(row.status, "cart_uncertain")
        self.assertEqual(row.last_error_code, "melhor_envio_provider_server_error")
        self.assertIsNone(row.lease_expires_at)
        self.assertIsNotNone(row.last_error_at)

        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        self.assertEqual(cart.call_count, 1)

    def test_discard_handles_expired_cart_preparing_lease(self):
        self.make_shipment(
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )
        discard_uncertain_cart(self.order.pk, confirm=True)
        row = self.shipments()[0]
        self.assertEqual(row.status, "cart_failed")
        self.assertIsNone(row.lease_expires_at)
        self.assertEqual(row.last_error_code, "melhor_envio_provider_timeout")

    def test_expired_cart_preparing_lease_becomes_uncertain_without_provider(self):
        self.make_shipment(
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )
        cart = self.patch_cart([cart_info("ME-1")])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        cart.assert_not_called()
        row = self.shipments()[0]
        self.assertEqual(row.status, "cart_uncertain")
        self.assertIsNone(row.lease_expires_at)

    def test_live_cart_preparing_lease_blocks_concurrent_add(self):
        self.make_shipment(
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() + timedelta(seconds=60),
        )
        cart = self.patch_cart([cart_info("ME-1")])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_already_exists")
        cart.assert_not_called()

    def test_add_to_cart_creates_preparing_rows_with_lease_before_call(self):
        seen = []

        def fake(payload):
            row = self.shipments()[0]
            seen.append((row.status, row.lease_expires_at))
            return cart_info("ME-1")

        self.patch_cart(fake)
        add_order_to_cart(self.order.pk)
        self.assertEqual(len(seen), 1)
        status, lease = seen[0]
        self.assertEqual(status, "cart_preparing")
        self.assertIsNotNone(lease)
        self.assertGreater(lease, timezone.now())
        self.assertLessEqual(lease, timezone.now() + timedelta(seconds=120))

    def test_add_to_cart_stale_sweep_locks_shipments_before_mutation(self):
        self.make_shipment(
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )
        cart = self.patch_cart([cart_info("ME-1")])
        with CaptureQueriesContext(connection) as queries:
            with self.assertRaises(MelhorEnvioDomainError) as caught:
                add_order_to_cart(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        cart.assert_not_called()
        sqls = [entry["sql"] for entry in queries.captured_queries]
        lock_indexes = [
            index
            for index, sql in enumerate(sqls)
            if "shipping_melhorenvioshipment" in sql.lower()
            and "for update" in sql.lower()
        ]
        update_indexes = [
            index
            for index, sql in enumerate(sqls)
            if sql.lstrip().upper().startswith("UPDATE")
            and "shipping_melhorenvioshipment" in sql.lower()
        ]
        self.assertTrue(lock_indexes)
        self.assertTrue(update_indexes)
        self.assertLess(lock_indexes[0], update_indexes[0])


class PurchaseTests(FulfillmentTestBase):
    def test_purchase_requires_confirm_and_confirms_all_shipments_with_price_mismatch(self):
        self.make_shipment(volume_index=0, remote_order_id="ME-1")
        self.make_shipment(volume_index=1, remote_order_id="ME-2")
        purchase = self.patch_purchase([])
        with self.assertRaises(ShippingValidationError) as caught:
            purchase_order_shipments(self.order.pk, confirm=False)
        self.assertIn("confirm", caught.exception.fields)
        purchase.assert_not_called()

        purchase = self.patch_purchase(
            [
                purchase_info(
                    CheckoutShipmentInfo("ME-1", "released", Decimal("21.00")),
                    CheckoutShipmentInfo("ME-2", "released", Decimal("20.00")),
                )
            ]
        )
        result = purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(result.pk, self.order.pk)
        purchase.assert_called_once_with(["ME-1", "ME-2"])
        rows = self.shipments()
        self.assertEqual([row.status for row in rows], ["released", "released"])
        self.assertEqual(rows[0].purchase_price, Decimal("21.00"))
        self.assertEqual(rows[1].purchase_price, Decimal("20.00"))
        self.assertIsNotNone(rows[0].paid_at)
        capabilities = shipment_capabilities(self.order)
        self.assertIs(capabilities["price_mismatch"], True)
        self.assertIs(capabilities["can_generate"], True)

        purchase = self.patch_purchase([])
        purchase_order_shipments(self.order.pk, confirm=True)
        purchase.assert_not_called()

    def test_purchase_definitive_rejection_returns_to_pending_with_sanitized_code(self):
        self.make_shipment()
        self.patch_purchase(domain_error("melhor_envio_provider_unavailable", 502))
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(caught.exception.code, "melhor_envio_provider_unavailable")
        row = self.shipments()[0]
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.last_error_code, "melhor_envio_provider_unavailable")
        self.assertIsNotNone(row.last_error_at)
        self.assertIsNone(row.purchase_price)

    def test_purchase_server_error_becomes_uncertain(self):
        self.make_shipment()
        self.patch_purchase(
            domain_error("melhor_envio_provider_server_error", 502)
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(
            caught.exception.code, "melhor_envio_provider_server_error"
        )
        row = self.shipments()[0]
        self.assertEqual(row.status, "purchase_uncertain")
        self.assertEqual(row.last_error_code, "melhor_envio_provider_server_error")
        purchase = self.patch_purchase([])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(caught.exception.code, "melhor_envio_purchase_uncertain")
        purchase.assert_not_called()

    def test_purchase_success_clears_previous_error(self):
        self.make_shipment(
            status="pending",
            last_error_code="melhor_envio_provider_unavailable",
            last_error_at=timezone.now(),
        )
        self.patch_purchase(
            [
                purchase_info(
                    CheckoutShipmentInfo("ME-1", "released", Decimal("20.00"))
                )
            ]
        )
        purchase_order_shipments(self.order.pk, confirm=True)
        row = self.shipments()[0]
        self.assertEqual(row.status, "released")
        self.assertEqual(row.last_error_code, "")
        self.assertIsNone(row.last_error_at)

    def test_purchase_timeout_becomes_uncertain_and_sync_resolves(self):
        self.make_shipment()
        self.patch_purchase(domain_error("melhor_envio_provider_timeout", 504))
        with self.assertRaises(MelhorEnvioDomainError):
            purchase_order_shipments(self.order.pk, confirm=True)
        row = self.shipments()[0]
        self.assertEqual(row.status, "purchase_uncertain")

        purchase = self.patch_purchase([])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(caught.exception.code, "melhor_envio_purchase_uncertain")
        purchase.assert_not_called()

        self.patch_tracking([{"ME-1": tracking_info("ME-1", "pending")}])
        sync_order_shipments(self.order.pk)
        self.assertEqual(self.shipments()[0].status, "pending")

        self.patch_purchase(
            [purchase_info(CheckoutShipmentInfo("ME-1", "released", Decimal("20.00")))]
        )
        purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(self.shipments()[0].status, "released")

    def test_purchase_uncertain_resolved_to_released_by_sync(self):
        self.make_shipment(status="purchase_uncertain")
        self.patch_tracking(
            [{"ME-1": tracking_info("ME-1", "released", tracking_code="BR123")}]
        )
        sync_order_shipments(self.order.pk)
        row = self.shipments()[0]
        self.assertEqual(row.status, "released")
        self.assertEqual(row.tracking_code, "BR123")
        self.assertIsNotNone(row.paid_at)

    def test_purchase_without_pending_shipments_is_refused_or_idempotent(self):
        purchase = self.patch_purchase([])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(caught.exception.code, "melhor_envio_purchase_not_ready")
        purchase.assert_not_called()

        self.make_shipment(status="released", purchase_price=Decimal("20.00"))
        purchase_order_shipments(self.order.pk, confirm=True)
        purchase.assert_not_called()

    def test_purchase_partial_response_preserves_confirmed_volume(self):
        self.make_shipment(volume_index=0, remote_order_id="ME-1")
        self.make_shipment(volume_index=1, remote_order_id="ME-2")
        self.patch_purchase(
            [
                purchase_info(
                    CheckoutShipmentInfo("ME-1", "released", Decimal("20.00"))
                )
            ]
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertEqual(caught.exception.code, "melhor_envio_purchase_uncertain")
        rows = self.shipments()
        self.assertEqual(rows[0].status, "released")
        self.assertEqual(rows[0].purchase_price, Decimal("20.00"))
        self.assertIsNotNone(rows[0].paid_at)
        self.assertEqual(rows[1].status, "purchase_uncertain")
        self.assertIsNone(rows[1].purchase_price)


class GenerateAndPrintTests(FulfillmentTestBase):
    def test_generate_server_error_becomes_uncertain(self):
        self.make_shipment(status="released")
        generate = self.patch_generate(
            domain_error("melhor_envio_provider_server_error", 502)
        )
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            generate_order_labels(self.order.pk)
        self.assertEqual(
            caught.exception.code, "melhor_envio_provider_server_error"
        )
        row = self.shipments()[0]
        self.assertEqual(row.status, "generate_uncertain")
        self.assertEqual(row.last_error_code, "melhor_envio_provider_server_error")
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            generate_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_generate_uncertain")
        self.assertEqual(generate.call_count, 1)

    def test_generate_success_clears_previous_error(self):
        self.make_shipment(
            status="released",
            last_error_code="melhor_envio_generate_failed",
            last_error_at=timezone.now(),
        )
        self.patch_generate([{"ME-1": (True, "ok")}])
        generate_order_labels(self.order.pk)
        row = self.shipments()[0]
        self.assertEqual(row.status, "generated")
        self.assertEqual(row.last_error_code, "")
        self.assertIsNone(row.last_error_at)

    def test_generate_uncertain_blocks_until_sync_or_webhook(self):
        self.make_shipment(status="released")
        generate = self.patch_generate(
            domain_error("melhor_envio_provider_timeout", 504)
        )
        with self.assertRaises(MelhorEnvioDomainError):
            generate_order_labels(self.order.pk)
        row = self.shipments()[0]
        self.assertEqual(row.status, "generate_uncertain")

        with self.assertRaises(MelhorEnvioDomainError) as caught:
            generate_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_generate_uncertain")
        self.assertEqual(generate.call_count, 1)

        self.patch_tracking([{"ME-1": tracking_info("ME-1", "generated")}])
        sync_order_shipments(self.order.pk)
        row = self.shipments()[0]
        self.assertEqual(row.status, "generated")
        self.assertIsNotNone(row.generated_at)

        generate = self.patch_generate([])
        generate_order_labels(self.order.pk)
        generate.assert_not_called()

    def test_generate_uncertain_with_released_tracking_allows_retry(self):
        self.make_shipment(status="generate_uncertain")
        self.patch_tracking([{"ME-1": tracking_info("ME-1", "released")}])
        sync_order_shipments(self.order.pk)
        self.assertEqual(self.shipments()[0].status, "released")

        self.patch_generate([{"ME-1": (True, "ok")}])
        generate_order_labels(self.order.pk)
        self.assertEqual(self.shipments()[0].status, "generated")

    def test_generate_definitive_failure_returns_to_released_with_code(self):
        self.make_shipment(status="released")
        self.patch_generate([{"ME-1": (False, "provider message")}])
        generate_order_labels(self.order.pk)
        row = self.shipments()[0]
        self.assertEqual(row.status, "released")
        self.assertEqual(row.last_error_code, "melhor_envio_generate_failed")
        self.assertIsNotNone(row.last_error_at)
        self.assertNotIn("provider message", row.last_error_code)

    def test_generate_requires_released_and_is_idempotent_when_generated(self):
        self.make_shipment(status="pending")
        generate = self.patch_generate([])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            generate_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_generate_not_ready")
        generate.assert_not_called()

        self.make_shipment(status="generated", attempt=2, remote_order_id="ME-2")
        generate_order_labels(self.order.pk)
        generate.assert_not_called()

    def test_generate_provider_rejection_returns_to_released_with_sanitized_code(self):
        self.make_shipment(status="released")
        self.patch_generate(domain_error("melhor_envio_provider_unavailable", 502))
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            generate_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_provider_unavailable")
        row = self.shipments()[0]
        self.assertEqual(row.status, "released")
        self.assertEqual(row.last_error_code, "melhor_envio_provider_unavailable")
        self.assertIsNotNone(row.last_error_at)

    def test_generate_partial_response_preserves_confirmed_volume(self):
        self.make_shipment(volume_index=0, remote_order_id="ME-1", status="released")
        self.make_shipment(volume_index=1, remote_order_id="ME-2", status="released")
        self.patch_generate([{"ME-1": (True, "ok")}])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            generate_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_generate_uncertain")
        rows = self.shipments()
        self.assertEqual(rows[0].status, "generated")
        self.assertIsNotNone(rows[0].generated_at)
        self.assertEqual(rows[1].status, "generate_uncertain")

    def test_print_requires_generated_and_returns_provider_url(self):
        self.make_shipment(status="released")
        printer = self.patch_print([])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            print_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_print_not_ready")
        printer.assert_not_called()

        row = self.shipments()[0]
        row.status = "generated"
        row.save(update_fields=["status"])
        url = "https://sandbox.melhorenvio.com.br/imprimir/abc"
        printer = self.patch_print([url])
        result = print_order_labels(self.order.pk)
        self.assertEqual(result, url)
        printer.assert_called_once_with(["ME-1"])
        row.refresh_from_db()
        self.assertEqual(row.tracking_url, "")

        row.status = "posted"
        row.save(update_fields=["status"])
        printer = self.patch_print([url])
        self.assertEqual(print_order_labels(self.order.pk), url)
        printer.assert_called_once_with(["ME-1"])

        for invalid in (
            "javascript:alert(1)",
            "https://evil.example/imprimir/abc",
            "not-a-url",
        ):
            with self.subTest(invalid=invalid):
                self.patch_print([invalid])
                with self.assertRaises(MelhorEnvioDomainError) as caught:
                    print_order_labels(self.order.pk)
                self.assertEqual(
                    caught.exception.code, "melhor_envio_invalid_response"
                )

        self.patch_print(domain_error("melhor_envio_provider_unavailable", 502))
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            print_order_labels(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_provider_unavailable")


class SyncAndStatusMatrixTests(FulfillmentTestBase):
    def test_sync_applies_events_and_never_regresses(self):
        self.make_shipment(volume_index=0, remote_order_id="ME-1", status="released")
        self.make_shipment(volume_index=1, remote_order_id="ME-2", status="released")
        posted_at = timezone.now() - timedelta(minutes=5)
        tracking = self.patch_tracking(
            [
                {
                    "ME-1": tracking_info(
                        "ME-1", "posted", tracking_code="BR1",
                        tracking_url="https://sandbox.melhorenvio.com.br/rastreio/BR1",
                        posted_at=posted_at.isoformat(),
                    ),
                    "ME-2": tracking_info("ME-2", "delivered",
                                          delivered_at=timezone.now().isoformat()),
                }
            ]
        )
        sync_order_shipments(self.order.pk)
        tracking.assert_called_once_with(["ME-1", "ME-2"])
        rows = self.shipments()
        self.assertEqual(rows[0].status, "posted")
        self.assertEqual(rows[0].tracking_code, "BR1")
        self.assertEqual(
            rows[0].tracking_url,
            "https://sandbox.melhorenvio.com.br/rastreio/BR1",
        )
        self.assertIsNotNone(rows[0].posted_at)
        self.assertEqual(rows[1].status, "delivered")
        self.assertIsNotNone(rows[1].delivered_at)

        self.patch_tracking([{"ME-1": tracking_info("ME-1", "released")}])
        sync_order_shipments(self.order.pk)
        self.assertEqual(self.shipments()[0].status, "posted")

    def test_sync_cancelled_is_terminal_and_excludes_volume(self):
        self.make_shipment(volume_index=0, remote_order_id="ME-1", status="released")
        self.make_shipment(volume_index=1, remote_order_id="ME-2", status="released")
        self.patch_tracking(
            [
                {
                    "ME-1": tracking_info("ME-1", "cancelled"),
                    "ME-2": tracking_info("ME-2", "posted"),
                }
            ]
        )
        with patch("orders.tasks.send_order_email.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                sync_order_shipments(self.order.pk)
        rows = self.shipments()
        self.assertEqual(rows[0].status, "cancelled")
        self.assertIsNotNone(rows[0].cancelled_at)
        self.assertEqual(rows[1].status, "posted")
        self.assertTrue(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.POSTED
            ).exists()
        )
        self.assertEqual(delay.call_count, 1)

        self.patch_tracking([{"ME-1": tracking_info("ME-1", "released")}])
        sync_order_shipments(self.order.pk)
        self.assertEqual(self.shipments()[0].status, "cancelled")

    def test_sync_without_remote_ids_keeps_cart_uncertain_block(self):
        self.make_shipment(
            status="cart_uncertain", remote_order_id=None, cart_price=None
        )
        tracking = self.patch_tracking([])
        with self.assertRaises(MelhorEnvioDomainError) as caught:
            sync_order_shipments(self.order.pk)
        self.assertEqual(caught.exception.code, "melhor_envio_cart_uncertain")
        tracking.assert_not_called()
        self.assertEqual(self.shipments()[0].status, "cart_uncertain")

    def test_sync_clears_previous_error_on_status_update(self):
        now = timezone.now()
        self.make_shipment(
            status="pending",
            last_error_code="melhor_envio_provider_unavailable",
            last_error_at=now - timedelta(minutes=5),
        )
        self.patch_tracking(
            [{"ME-1": tracking_info("ME-1", "released", tracking_code="BR123")}]
        )
        sync_order_shipments(self.order.pk)
        row = self.shipments()[0]
        self.assertEqual(row.status, "released")
        self.assertEqual(row.last_error_code, "")
        self.assertIsNone(row.last_error_at)

    def test_apply_shipment_status_clears_error_on_success_only(self):
        now = timezone.now()
        shipment = self.make_shipment(
            status="pending",
            last_error_code="melhor_envio_provider_unavailable",
            last_error_at=now,
            last_error_http_status=422,
            last_error_fields=["volumes"],
            status_changed_at=now - timedelta(minutes=10),
        )
        self.assertIs(
            apply_shipment_status(shipment, status="pending", event_at=now),
            True,
        )
        shipment.refresh_from_db()
        self.assertEqual(shipment.last_error_code, "")
        self.assertIsNone(shipment.last_error_at)
        self.assertIsNone(shipment.last_error_http_status)
        self.assertEqual(shipment.last_error_fields, [])

        shipment.last_error_code = "melhor_envio_provider_unavailable"
        shipment.last_error_at = now
        shipment.last_error_http_status = 422
        shipment.last_error_fields = ["volumes"]
        shipment.save(
            update_fields=[
                "last_error_code",
                "last_error_at",
                "last_error_http_status",
                "last_error_fields",
            ]
        )
        self.assertIs(
            apply_shipment_status(
                shipment, status="released", event_at=now - timedelta(minutes=1)
            ),
            False,
        )
        shipment.refresh_from_db()
        self.assertEqual(
            shipment.last_error_code, "melhor_envio_provider_unavailable"
        )
        self.assertEqual(shipment.last_error_at, now)
        self.assertEqual(shipment.last_error_http_status, 422)
        self.assertEqual(shipment.last_error_fields, ["volumes"])

    def test_apply_shipment_status_matrix(self):
        now = timezone.now()
        cases = [
            ("pending", "released", True),
            ("released", "posted", True),
            ("posted", "undelivered", True),
            ("undelivered", "delivered", True),
            ("undelivered", "pending", False),
            ("generated", "cancelled", True),
            ("generated", "expired", True),
            ("delivered", "posted", False),
            ("delivered", "cancelled", False),
            ("cancelled", "released", False),
            ("expired", "pending", False),
            ("posted", "released", False),
            ("purchase_uncertain", "pending", True),
            ("purchase_uncertain", "released", True),
            ("generate_uncertain", "released", True),
            ("generate_uncertain", "generated", True),
            ("cart_uncertain", "pending", False),
            ("cart_preparing", "pending", False),
        ]
        for current, target, expected in cases:
            with self.subTest(current=current, target=target):
                shipment = self.make_shipment(
                    status=current,
                    remote_order_id=None,
                    cart_price=None,
                    status_changed_at=now - timedelta(minutes=10),
                )
                changed = apply_shipment_status(
                    shipment, status=target, event_at=now
                )
                self.assertIs(changed, expected)
                shipment.refresh_from_db()
                self.assertEqual(
                    shipment.status, target if expected else current
                )
                shipment.delete()

        shipment = self.make_shipment(status="posted", status_changed_at=now)
        self.assertIs(
            apply_shipment_status(
                shipment, status="delivered", event_at=now - timedelta(minutes=1)
            ),
            False,
        )
        self.assertIs(
            apply_shipment_status(shipment, status="unknown_status", event_at=now),
            False,
        )
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "posted")

    def test_apply_shipment_status_updates_tracking_and_milestones(self):
        now = timezone.now()
        shipment = self.make_shipment(status="generated")
        changed = apply_shipment_status(
            shipment,
            status="posted",
            event_at=now,
            tracking_code="BR999",
            tracking_url="https://sandbox.melhorenvio.com.br/rastreio/BR999",
        )
        self.assertIs(changed, True)
        shipment.refresh_from_db()
        self.assertEqual(shipment.status, "posted")
        self.assertEqual(shipment.tracking_code, "BR999")
        self.assertEqual(
            shipment.tracking_url,
            "https://sandbox.melhorenvio.com.br/rastreio/BR999",
        )
        self.assertEqual(shipment.posted_at, now)
        self.assertEqual(shipment.status_changed_at, now)

        self.assertIs(
            apply_shipment_status(
                shipment,
                status="posted",
                event_at=now,
                tracking_url="javascript:alert(1)",
            ),
            False,
        )
        shipment.refresh_from_db()
        self.assertEqual(
            shipment.tracking_url,
            "https://sandbox.melhorenvio.com.br/rastreio/BR999",
        )

        changed = apply_shipment_status(
            shipment, status="delivered", event_at=now + timedelta(minutes=1)
        )
        self.assertIs(changed, True)
        shipment.refresh_from_db()
        self.assertEqual(shipment.delivered_at, now + timedelta(minutes=1))


class ShipmentCapabilitiesTests(FulfillmentTestBase):
    def test_shipment_capabilities_reflect_state_connection_origin_and_blockers(self):
        Order.objects.filter(pk=self.order.pk).update(status="awaiting_payment")
        self.order.refresh_from_db()
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "order_not_paid")
        for key in (
            "can_add_to_cart", "can_purchase", "can_generate", "can_print",
            "can_sync", "can_discard_uncertain",
        ):
            self.assertIs(capabilities[key], False)
        Order.objects.filter(pk=self.order.pk).update(status="paid")
        self.order.refresh_from_db()

        MelhorEnvioConnection.objects.filter(pk=1).delete()
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "connection_unavailable")
        self.assertIs(capabilities["can_add_to_cart"], False)
        self.recreate_connection()

        MelhorEnvioConnection.objects.filter(pk=1).update(
            granted_scopes=["users-read", "shipping-companies", "shipping-calculate"]
        )
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(
            capabilities["blocked_code"], "scope_reauthorization_required"
        )
        self.assertIs(capabilities["can_add_to_cart"], False)
        MelhorEnvioConnection.objects.filter(pk=1).update(
            granted_scopes=list(self.full_scopes)
        )

        ShippingOrigin.objects.filter(pk=1).update(document="")
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "origin_incomplete")
        self.assertIs(capabilities["can_add_to_cart"], False)
        ShippingOrigin.objects.filter(pk=1).update(document="52998224725")

        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "no_shipment")
        self.assertIs(capabilities["can_add_to_cart"], True)
        self.assertEqual(capabilities["attempt"], 1)
        self.assertEqual(capabilities["invoice_key"], "")
        self.assertIs(capabilities["price_mismatch"], False)
        self.assertEqual(
            set(capabilities),
            {
                "version", "attempt", "invoice_key", "blocked_code",
                "price_mismatch", "can_add_to_cart", "can_purchase",
                "can_generate", "can_print", "can_sync",
                "can_discard_uncertain",
            },
        )

        expectations = {
            "pending": {"can_purchase", "can_sync"},
            "released": {"can_generate", "can_sync"},
            "generated": {"can_print", "can_sync"},
            "posted": {"can_print", "can_sync"},
            "cart_uncertain": {"can_discard_uncertain"},
            "purchase_uncertain": {"can_sync"},
            "generate_uncertain": {"can_sync"},
        }
        flags = (
            "can_add_to_cart", "can_purchase", "can_generate", "can_print",
            "can_sync", "can_discard_uncertain",
        )
        for status, allowed in expectations.items():
            with self.subTest(status=status):
                shipment = self.make_shipment(
                    status=status,
                    remote_order_id=None if status == "cart_uncertain" else "ME-1",
                    cart_price=None if status == "cart_uncertain" else Decimal("20.00"),
                )
                capabilities = shipment_capabilities(self.order)
                for flag in flags:
                    self.assertIs(capabilities[flag], flag in allowed)
                if status in ("cart_uncertain", "purchase_uncertain", "generate_uncertain"):
                    self.assertEqual(capabilities["blocked_code"], status)
                else:
                    self.assertEqual(capabilities["blocked_code"], "")
                shipment.delete()

    def test_price_mismatch_does_not_block_generation_or_print(self):
        self.make_shipment(
            status="released",
            cart_price=Decimal("20.00"),
            purchase_price=Decimal("25.00"),
        )
        capabilities = shipment_capabilities(self.order)
        self.assertIs(capabilities["price_mismatch"], True)
        self.assertIs(capabilities["can_generate"], True)
        self.assertEqual(capabilities["blocked_code"], "")
        row = self.shipments()[0]
        row.status = "generated"
        row.save(update_fields=["status"])
        capabilities = shipment_capabilities(self.order)
        self.assertIs(capabilities["can_print"], True)

    def test_blockers_gate_sync_and_discard_capabilities(self):
        self.make_shipment(
            volume_index=0, remote_order_id="ME-1", status="pending"
        )
        self.make_shipment(
            volume_index=1,
            remote_order_id=None,
            cart_price=None,
            status="cart_uncertain",
        )
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "cart_uncertain")
        self.assertIs(capabilities["can_sync"], True)
        self.assertIs(capabilities["can_discard_uncertain"], True)
        self.assertIs(capabilities["can_purchase"], False)

        MelhorEnvioConnection.objects.filter(pk=1).delete()
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "connection_unavailable")
        self.assert_capabilities_all_blocked(capabilities)
        self.recreate_connection()

        MelhorEnvioConnection.objects.filter(pk=1).update(
            granted_scopes=["users-read", "shipping-companies", "shipping-calculate"]
        )
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(
            capabilities["blocked_code"], "scope_reauthorization_required"
        )
        self.assert_capabilities_all_blocked(capabilities)
        MelhorEnvioConnection.objects.filter(pk=1).update(
            granted_scopes=list(self.full_scopes)
        )

        Order.objects.filter(pk=self.order.pk).update(status="awaiting_payment")
        self.order.refresh_from_db()
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "order_not_paid")
        self.assert_capabilities_all_blocked(capabilities)

    def assert_capabilities_all_blocked(self, capabilities):
        for key in (
            "can_add_to_cart", "can_purchase", "can_generate", "can_print",
            "can_sync", "can_discard_uncertain",
        ):
            self.assertIs(capabilities[key], False, key)

    def test_capabilities_service_disabled_and_preparing_block_add(self):
        MelhorEnvioService.objects.filter(external_id=10).update(is_enabled=False)
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "shipment_unavailable")
        self.assertIs(capabilities["can_add_to_cart"], False)
        MelhorEnvioService.objects.filter(external_id=10).update(is_enabled=True)

        self.make_shipment(
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() + timedelta(seconds=60),
        )
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "shipment_unavailable")
        self.assert_capabilities_all_blocked(capabilities)

    def test_capabilities_sweep_expired_cart_preparing_lease(self):
        self.make_shipment(
            status="cart_preparing",
            remote_order_id=None,
            cart_price=None,
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["blocked_code"], "cart_uncertain")
        self.assertIs(capabilities["can_discard_uncertain"], True)
        for key in (
            "can_add_to_cart", "can_purchase", "can_generate", "can_print",
            "can_sync",
        ):
            self.assertIs(capabilities[key], False, key)
        row = self.shipments()[0]
        self.assertEqual(row.status, "cart_uncertain")
        self.assertIsNone(row.lease_expires_at)
        self.assertEqual(row.last_error_code, "melhor_envio_provider_timeout")
        self.assertIsNotNone(row.last_error_at)

    def test_capabilities_version_and_attempt_track_latest_shipments(self):
        first = self.make_shipment(status="cart_failed", remote_order_id=None,
                                   cart_price=None)
        MelhorEnvioShipment.objects.filter(pk=first.pk).update(version=7)
        second = self.make_shipment(status="pending", attempt=2,
                                    remote_order_id="ME-2")
        third = self.make_shipment(
            status="pending",
            attempt=2,
            volume_index=1,
            remote_order_id="ME-3",
        )
        MelhorEnvioShipment.objects.filter(pk=second.pk).update(version=3)
        MelhorEnvioShipment.objects.filter(pk=third.pk).update(version=2)
        capabilities = shipment_capabilities(self.order)
        self.assertEqual(capabilities["attempt"], 2)
        self.assertEqual(capabilities["version"], 5)
        self.assertIs(capabilities["can_purchase"], True)
        self.assertIs(capabilities["can_add_to_cart"], False)

    def test_capabilities_include_latest_attempt_invoice_key(self):
        self.assertEqual(shipment_capabilities(self.order)["invoice_key"], "")
        self.make_shipment(status="pending", invoice_key=INVOICE_KEY)
        self.assertEqual(
            shipment_capabilities(self.order)["invoice_key"], INVOICE_KEY
        )
        self.make_shipment(
            attempt=2,
            volume_index=0,
            status="cart_failed",
            remote_order_id=None,
            cart_price=None,
        )
        self.assertEqual(shipment_capabilities(self.order)["invoice_key"], "")


class FulfillmentLockingTests(FulfillmentTestBase):
    def locked_shipment_selects(self, queries):
        return [
            entry["sql"]
            for entry in queries.captured_queries
            if "shipping_melhorenvioshipment" in entry["sql"].lower()
            and "for update" in entry["sql"].lower()
        ]

    def test_purchase_locks_shipments_before_marking_uncertain(self):
        self.make_shipment(status="pending")
        observed = {}

        def fake(ids):
            observed["status"] = self.shipments()[0].status
            observed["locked"] = bool(self.locked_shipment_selects(queries))
            return purchase_info(
                CheckoutShipmentInfo("ME-1", "released", Decimal("20.00"))
            )

        self.patch_purchase(fake)
        with CaptureQueriesContext(connection) as queries:
            purchase_order_shipments(self.order.pk, confirm=True)
        self.assertTrue(observed["locked"])
        self.assertEqual(observed["status"], "purchase_uncertain")
        self.assertEqual(self.shipments()[0].status, "released")

    def test_generate_locks_shipments_before_marking_uncertain(self):
        self.make_shipment(status="released")
        observed = {}

        def fake(ids):
            observed["status"] = self.shipments()[0].status
            observed["locked"] = bool(self.locked_shipment_selects(queries))
            return {"ME-1": (True, "ok")}

        self.patch_generate(fake)
        with CaptureQueriesContext(connection) as queries:
            generate_order_labels(self.order.pk)
        self.assertTrue(observed["locked"])
        self.assertEqual(observed["status"], "generate_uncertain")
        self.assertEqual(self.shipments()[0].status, "generated")


class FulfillmentEmailTests(FulfillmentTestBase):
    def queue(self):
        with patch("orders.tasks.send_order_email.delay") as delay:
            with self.captureOnCommitCallbacks(execute=True):
                result = queue_fulfillment_emails(self.order)
        return result, delay

    def test_fulfillment_email_aggregation_for_multiple_volumes(self):
        self.make_shipment(volume_index=0, remote_order_id="ME-1", status="posted")
        self.make_shipment(volume_index=1, remote_order_id="ME-2", status="released")
        result, delay = self.queue()
        self.assertEqual(result, {"order_posted": False, "order_delivered": False})
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=self.order,
                kind__in=[
                    OrderEmailNotification.Kind.POSTED,
                    OrderEmailNotification.Kind.DELIVERED,
                ],
            ).exists()
        )
        delay.assert_not_called()

        second = self.shipments()[1]
        second.status = "posted"
        second.save(update_fields=["status"])
        result, delay = self.queue()
        self.assertIs(result["order_posted"], True)
        self.assertIs(result["order_delivered"], False)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.POSTED
            ).count(),
            1,
        )
        self.assertEqual(delay.call_count, 1)

        result, delay = self.queue()
        self.assertIs(result["order_posted"], True)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.POSTED
            ).count(),
            1,
        )
        delay.assert_not_called()

        for shipment in self.shipments():
            shipment.status = "delivered"
            shipment.save(update_fields=["status"])
        result, delay = self.queue()
        self.assertIs(result["order_delivered"], True)
        self.assertEqual(
            OrderEmailNotification.objects.filter(
                order=self.order, kind=OrderEmailNotification.Kind.DELIVERED
            ).count(),
            1,
        )
        self.assertEqual(delay.call_count, 1)

    def test_cancelled_expired_and_cart_failed_volumes_are_excluded(self):
        for index, status in enumerate(("cancelled", "expired", "cart_failed")):
            with self.subTest(status=status):
                OrderEmailNotification.objects.filter(order=self.order).delete()
                self.make_shipment(
                    volume_index=index,
                    remote_order_id=f"ME-{index}",
                    status=status,
                )
                posted = self.make_shipment(
                    volume_index=3, remote_order_id="ME-posted", status="posted"
                )
                result, _delay = self.queue()
                self.assertIs(result["order_posted"], True)
                self.assertIs(result["order_delivered"], False)
                posted.status = "delivered"
                posted.save(update_fields=["status"])
                result, _delay = self.queue()
                self.assertIs(result["order_delivered"], True)
                MelhorEnvioShipment.objects.filter(order=self.order).delete()

    def test_no_active_shipments_never_queues_emails(self):
        self.make_shipment(status="cancelled")
        result, delay = self.queue()
        self.assertEqual(result, {"order_posted": False, "order_delivered": False})
        delay.assert_not_called()
        self.assertFalse(
            OrderEmailNotification.objects.filter(
                order=self.order,
                kind__in=[
                    OrderEmailNotification.Kind.POSTED,
                    OrderEmailNotification.Kind.DELIVERED,
                ],
            ).exists()
        )