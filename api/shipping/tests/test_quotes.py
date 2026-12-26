import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from accounts.tests.utils import APITestCase
from categories.services import create_category
from clients.models import ClientProfile
from clients.services import create_address, confirm_client_profile
from clients.tests.api_utils import PF, PJ, address_payload
from listings.kit_services import create_kit_draft
from listings.models import Listing
from listings.services import (
    create_listing,
    pause_listing,
    publish_listing,
)
from products.models import StockMovement, Variant
from products.services import create_product, create_variant
from shipping.crypto import encrypt_token
from shipping.errors import MelhorEnvioDomainError
from shipping.melhor_envio import (
    MelhorEnvioForbidden,
    MelhorEnvioInvalidGrant,
    MelhorEnvioRateLimited,
    MelhorEnvioServerError,
    MelhorEnvioTimeout,
    MelhorEnvioUnauthorized,
    TokenSet,
)
from shipping.melhor_envio_services import OAUTH_SESSION_KEY
from shipping.models import (
    DispatchBox,
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
    ShippingOrigin,
    ShippingQuote,
    ShippingQuoteOption,
    ShippingSettings,
)

KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
REDIRECT = (
    "http://localhost:8000/api/management/shipping/melhor-envio/callback/"
)
QUOTES_URL = "/api/shipping/quotes/"


def quote_url(quote_id):
    return f"{QUOTES_URL}{quote_id}/"


def provider_service(
    service_id=10,
    *,
    company_id=1,
    custom_price="20.00",
    price="25.00",
    custom_time=3,
    delivery_time=5,
    packages=None,
):
    if packages is None:
        packages = [
            {
                "format": "box",
                "dimensions": {"height": 10, "width": 20, "length": 30},
                "weight": "1.450",
                "insurance_value": "100.00",
                "products": [],
            }
        ]
    return {
        "id": service_id,
        "name": "PAC",
        "price": price,
        "custom_price": custom_price,
        "delivery_time": delivery_time,
        "custom_delivery_time": custom_time,
        "packages": packages,
        "company": {"id": company_id, "name": "Correios"},
    }


@override_settings(
    MELHOR_ENVIO_ENABLED=True,
    MELHOR_ENVIO_ENVIRONMENT="sandbox",
    MELHOR_ENVIO_CLIENT_ID="client-quote-id",
    MELHOR_ENVIO_CLIENT_SECRET="client-quote-secret-must-not-leak",
    MELHOR_ENVIO_REDIRECT_URI=REDIRECT,
    MELHOR_ENVIO_USER_AGENT="Amante Picanha (suporte@example.com)",
    MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS=[KEY],
    MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS=2.0,
    MELHOR_ENVIO_READ_TIMEOUT_SECONDS=5.0,
    SHIPPING_QUOTE_RATE_LIMIT_USER=100,
    SHIPPING_QUOTE_RATE_LIMIT_IP=200,
)
class QuoteAPITestBase(APITestCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        self.user = self.create_user(
            "buyer-quote@example.com", verified=True
        )
        self.profile = confirm_client_profile(self.user, **PF)
        self.address = create_address(self.user, **address_payload())
        self.client.force_login(self.user)
        self.category = create_category(name="Facas", slug="facas-quote")
        self.kit_category = create_category(name="Kits", slug="kits-quote")
        ShippingSettings.objects.create(pk=1)
        self.origin = ShippingOrigin.objects.create(
            pk=1,
            sender_name="Amante da Picanha",
            postal_code="01310100",
            street="Avenida Paulista",
            number="1000",
            complement="",
            district="Bela Vista",
            city="São Paulo",
            state="SP",
            phone="11999999999",
            email="expedicao@example.com",
        )
        self.box_small = DispatchBox.objects.create(
            name="Caixa pequena",
            inner_length_cm=Decimal("30.00"),
            inner_width_cm=Decimal("20.00"),
            inner_height_cm=Decimal("10.00"),
            tare_weight_kg=Decimal("0.200"),
            max_gross_weight_kg=Decimal("5.000"),
            is_active=True,
            sort_order=1,
        )
        self.box_medium = DispatchBox.objects.create(
            name="Caixa média",
            inner_length_cm=Decimal("50.00"),
            inner_width_cm=Decimal("35.00"),
            inner_height_cm=Decimal("20.00"),
            tare_weight_kg=Decimal("0.400"),
            max_gross_weight_kg=Decimal("10.000"),
            is_active=True,
            sort_order=2,
        )
        self.admin_company = MelhorEnvioCompany.objects.create(
            external_id=1, name="Correios", is_available=True
        )
        self.jadlog_company = MelhorEnvioCompany.objects.create(
            external_id=2, name="Jadlog", is_available=True
        )
        self.pac = MelhorEnvioService.objects.create(
            external_id=10,
            company=self.admin_company,
            name="PAC",
            type="normal",
            range="interstate",
            is_available=True,
            is_enabled=True,
        )
        self.sedex = MelhorEnvioService.objects.create(
            external_id=11,
            company=self.admin_company,
            name="SEDEX",
            type="express",
            range="interstate",
            is_available=True,
            is_enabled=False,
        )
        self.package = MelhorEnvioService.objects.create(
            external_id=20,
            company=self.jadlog_company,
            name=".Package",
            type="normal",
            range="interstate",
            is_available=True,
            is_enabled=True,
        )
        self.connection = MelhorEnvioConnection.objects.create(
            pk=1,
            environment="sandbox",
            status="connected",
            external_account_id="account-quote",
            account_name="Conta Quote",
            account_email="quote@example.com",
            granted_scopes=[
                "users-read",
                "shipping-companies",
                "shipping-calculate",
                "cart-write",
                "shipping-checkout",
                "shipping-generate",
                "shipping-print",
                "shipping-tracking",
            ],
            access_token_ciphertext=encrypt_token("fixture-quote-access"),
            refresh_token_ciphertext=encrypt_token("fixture-quote-refresh"),
            access_token_expires_at=self.now + timedelta(days=10),
            refresh_token_expires_at=self.now + timedelta(days=30),
            connected_at=self.now - timedelta(days=1),
        )
        self.calls = []

    def patch_provider(self, response=None, *, side_effect=None):
        calls = self.calls

        def fake(payload):
            calls.append(payload)
            if side_effect is not None:
                if callable(side_effect):
                    return side_effect(payload)
                raise side_effect
            return response

        patcher = patch(
            "shipping.quote_services.calculate_melhor_envio_shipping",
            side_effect=fake,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def post_quote(self, payload, *, token=None, remote_addr=None):
        if token is None:
            token = self.csrf_token()
        kwargs = {
            "data": json.dumps(payload),
            "content_type": "application/json",
            "HTTP_X_CSRFTOKEN": token,
        }
        if remote_addr:
            kwargs["REMOTE_ADDR"] = remote_addr
        return self.client.post(QUOTES_URL, **kwargs)

    def make_single(
        self,
        *,
        name="Faca",
        sku="FACA-1",
        base_price="100.00",
        offer_price=None,
        commercial_limit=None,
        stock=10,
        profile=("1.250", "25.00", "10.00", "5.00"),
        options=None,
        publish=True,
        active=True,
        product_active=True,
        variant_active=True,
    ):
        product = create_product(name=name, category=self.category.pk)
        if not product_active:
            product.is_active = False
            product.save(update_fields=["is_active"])
        variant_kwargs = {
            "sku": sku,
            "label": "9 polegadas",
            "base_price": base_price,
            "attributes": {"aço": "carbono"},
        }
        if profile is not None:
            (
                variant_kwargs["shipping_weight_kg"],
                variant_kwargs["shipping_length_cm"],
                variant_kwargs["shipping_width_cm"],
                variant_kwargs["shipping_height_cm"],
            ) = profile
        variant = create_variant(product.pk, **variant_kwargs)
        Variant.objects.filter(pk=variant.pk).update(
            stock_quantity=stock, is_active=variant_active
        )
        variant.refresh_from_db()
        entry = {"variant": variant.pk}
        if offer_price is not None:
            entry["offer_price"] = offer_price
        if commercial_limit is not None:
            entry["commercial_limit"] = commercial_limit
        listing = create_listing(
            product_id=product.pk,
            variants=[entry],
            options=options or [],
        )
        if publish:
            listing = publish_listing(listing.pk)
        return listing, variant

    def make_kit(
        self,
        components,
        *,
        title="Kit Churrasco",
        price="199.90",
        profile=("3.200", "45.00", "25.00", "12.00"),
        publish=True,
    ):
        kwargs = {
            "title": title,
            "description": "Kit completo",
            "category_id": self.kit_category.pk,
            "price": price,
            "items": components,
        }
        if profile is not None:
            (
                kwargs["shipping_weight_kg"],
                kwargs["shipping_length_cm"],
                kwargs["shipping_width_cm"],
                kwargs["shipping_height_cm"],
            ) = profile
        kit = create_kit_draft(**kwargs)
        if publish:
            now = timezone.now()
            Listing.objects.filter(pk=kit.pk).update(
                state=Listing.State.PUBLISHED,
                starts_at=now - timedelta(minutes=1),
                published_at=now - timedelta(minutes=1),
                exposed_at=now - timedelta(minutes=1),
            )
            kit.refresh_from_db()
        return kit

    def single_payload(self, listing, variant, quantity=1, **extra):
        item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": quantity,
        }
        item.update(extra)
        return {"address_id": self.address.pk, "items": [item]}

    def kit_payload(self, kit, quantity=1):
        return {
            "address_id": self.address.pk,
            "items": [
                {
                    "listing_id": kit.pk,
                    "kind": "kit",
                    "quantity": quantity,
                }
            ],
        }


class QuoteAuthAndInputTests(QuoteAPITestBase):
    def test_requires_authentication_and_csrf(self):
        self.client.logout()
        token = self.csrf_token()
        response = self.post_quote({"address_id": 1, "items": []}, token=token)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

        self.client.force_login(self.user)
        response = self.client.post(
            QUOTES_URL,
            data=json.dumps({"address_id": self.address.pk, "items": []}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

    def test_email_verification_and_profile_gates(self):
        listing, variant = self.make_single()
        payload = self.single_payload(listing, variant)
        unverified = self.create_user(
            "unverified-quote@example.com", verified=False
        )
        confirm_client_profile(unverified, **PJ)
        address = create_address(unverified, **address_payload())
        self.client.force_login(unverified)
        response = self.post_quote(
            {"address_id": address.pk, "items": payload["items"]}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )

        no_profile = self.create_user(
            "noprofile-quote@example.com", verified=True
        )
        self.client.force_login(no_profile)
        response = self.post_quote(payload)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "profile_required")

    def test_other_users_address_is_not_found_and_does_not_call_provider(self):
        other = self.create_user("other-quote@example.com", verified=True)
        confirm_client_profile(other, **PJ)
        other_address = create_address(other, **address_payload())
        self.patch_provider([provider_service()])
        listing, variant = self.make_single()
        payload = self.single_payload(listing, variant)
        payload["address_id"] = other_address.pk
        response = self.post_quote(payload)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "not_found")
        self.assertEqual(self.calls, [])
        self.assertEqual(ShippingQuote.objects.count(), 0)

    def test_strict_body_limits_and_unknown_fields(self):
        self.patch_provider([provider_service()])
        listing, variant = self.make_single()
        base = self.single_payload(listing, variant)

        for patch_payload in (
            {**base, "unknown": True},
            {**base, "origin_postal_code": "99999999"},
        ):
            response = self.post_quote(patch_payload)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "validation_error")
            self.assertIn("non_field_errors", response.json()["fields"])

        for bad_item in (
            {},
            {"listing_id": listing.pk, "kind": "single", "variant_id": variant.pk, "quantity": 0},
            {"listing_id": listing.pk, "kind": "single", "variant_id": variant.pk, "quantity": 1, "weight_kg": "1"},
            {"listing_id": listing.pk, "kind": "kit", "variant_id": variant.pk, "quantity": 1},
        ):
            response = self.post_quote({
                "address_id": self.address.pk,
                "items": [bad_item],
            })
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "validation_error")

        response = self.post_quote({"address_id": self.address.pk, "items": []})
        self.assertEqual(response.status_code, 400)
        response = self.post_quote({**base, "items": base["items"] * 51})
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            QUOTES_URL,
            data="not-json",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_json")

        response = self.client.post(
            QUOTES_URL,
            data=json.dumps(base),
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 415)
        self.assertEqual(self.calls, [])

        with self.settings(SHIPPING_QUOTE_API_MAX_BODY_BYTES=64):
            response = self.post_quote(base)
        self.assertEqual(response.status_code, 413)

    def test_rate_limit_by_user_and_ip(self):
        self.patch_provider([provider_service()])
        listing, variant = self.make_single()
        payload = self.single_payload(listing, variant)
        with self.settings(
            SHIPPING_QUOTE_RATE_LIMIT_USER=2,
            SHIPPING_QUOTE_RATE_LIMIT_IP=100,
        ):
            first = self.post_quote(payload)
            second = self.post_quote(payload)
            third = self.post_quote(payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(third.status_code, 429)
        self.assertEqual(third.json()["code"], "shipping_quote_rate_limited")
        self.assertIn("Retry-After", third)

        from django.core.cache import cache

        cache.clear()
        with self.settings(
            SHIPPING_QUOTE_RATE_LIMIT_USER=100,
            SHIPPING_QUOTE_RATE_LIMIT_IP=2,
        ):
            one = self.post_quote(payload, remote_addr="10.0.0.1")
            two = self.post_quote(payload, remote_addr="10.0.0.1")
            three = self.post_quote(payload, remote_addr="10.0.0.1")
            other_ip = self.post_quote(payload, remote_addr="10.0.0.2")
        self.assertEqual(
            [one.status_code, two.status_code, three.status_code],
            [201, 201, 429],
        )
        self.assertEqual(other_ip.status_code, 201)


class QuoteSuccessAndInternalTests(QuoteAPITestBase):
    def test_happy_path_public_response_payload_and_internal_snapshot(self):
        listing, variant = self.make_single(base_price="50.00")
        self.patch_provider([
            provider_service(
                service_id=10,
                custom_price="23.45",
                price="30.00",
                custom_time=4,
                delivery_time=7,
                packages=[
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "2.700",
                        "insurance_value": "100.00",
                        "products": [
                            {"id": "line-000", "quantity": 2}
                        ],
                    }
                ],
            ),
            provider_service(service_id=11, custom_price="10.00"),
            provider_service(service_id=999, custom_price="5.00"),
            {"id": 30, "custom_price": "bad"},
        ])
        stock_before = Variant.objects.get(pk=variant.pk).stock_quantity
        response = self.post_quote(self.single_payload(listing, variant, 2))
        self.assertEqual(response.status_code, 201)
        self.assert_no_store(response)
        body = response.json()
        self.assertEqual(set(body), {"quote"})
        quote = body["quote"]
        self.assertEqual(
            set(quote), {"quote_id", "expires_at", "subtotal", "options"}
        )
        self.assertEqual(quote["subtotal"], "100.00")
        self.assertEqual(len(quote["options"]), 1)
        option = quote["options"][0]
        self.assertEqual(
            set(option),
            {
                "service_id",
                "company_name",
                "service_name",
                "custom_price",
                "custom_delivery_time",
                "total_estimated",
            },
        )
        self.assertEqual(option["service_id"], 10)
        self.assertEqual(option["company_name"], "Correios")
        self.assertEqual(option["service_name"], "PAC")
        self.assertEqual(option["custom_price"], "23.45")
        self.assertEqual(option["custom_delivery_time"], 4)
        self.assertEqual(option["total_estimated"], "123.45")
        parsed = uuid.UUID(quote["quote_id"])
        self.assertEqual(ShippingQuote.objects.filter(pk=parsed).count(), 1)

        self.assertEqual(len(self.calls), 1)
        payload = self.calls[0]
        self.assertEqual(
            set(payload), {"from", "to", "volumes", "options", "services"}
        )
        self.assertEqual(payload["from"], {"postal_code": "01310100"})
        self.assertEqual(payload["to"], {"postal_code": "01310100"})
        self.assertEqual(
            payload["options"], {"receipt": False, "own_hand": False}
        )
        self.assertEqual(
            sorted(payload["services"].split(",")), ["10", "20"]
        )
        self.assertEqual(len(payload["volumes"]), 1)
        volume = payload["volumes"][0]
        self.assertEqual(
            set(volume),
            {"width", "height", "length", "weight", "insurance"},
        )
        self.assertNotIn("products", payload)
        self.assertNotIn("package", payload)
        self.assertEqual(volume["width"], Decimal("20.00"))
        self.assertEqual(volume["height"], Decimal("10.00"))
        self.assertEqual(volume["length"], Decimal("30.00"))
        self.assertEqual(volume["weight"], Decimal("2.700"))
        self.assertEqual(volume["insurance"], Decimal("100.00"))

        stored = ShippingQuote.objects.get(pk=parsed)
        self.assertEqual(stored.user_id, self.user.pk)
        self.assertEqual(stored.address_id, self.address.pk)
        self.assertEqual(stored.subtotal, Decimal("100.00"))
        self.assertEqual(len(stored.fingerprint), 64)
        self.assertEqual(len(stored.composition), 1)
        line = stored.composition[0]
        self.assertEqual(line["listing_id"], listing.pk)
        self.assertEqual(line["variant_id"], variant.pk)
        self.assertEqual(line["quantity"], 2)
        self.assertEqual(line["unit_price"], "50.00")
        self.assertEqual(stored.local_boxes[0]["insurance"], "100.00")
        self.assertEqual(
            stored.packing_algorithm_version, "v1"
        )
        self.assertGreater(stored.expires_at, stored.created_at)
        stored_option = ShippingQuoteOption.objects.get(quote=stored)
        self.assertEqual(stored_option.original_price, Decimal("30.00"))
        self.assertEqual(stored_option.custom_price, Decimal("23.45"))
        self.assertEqual(stored_option.original_delivery_time, 7)
        self.assertEqual(stored_option.custom_delivery_time, 4)
        self.assertEqual(
            stored_option.packages_link["insured_total"], "100.00"
        )
        self.assertEqual(
            stored_option.packages_link["provider_insured_total"], "100.00"
        )
        self.assertEqual(len(stored_option.provider_packages), 1)

        text = response.content.decode()
        for forbidden in (
            "client-quote-secret-must-not-leak",
            "fixture-quote-access",
            "fixture-quote-refresh",
            "Avenida Paulista",
            "529.982.247-25",
            "Ana Silva",
            "original_price",
            "original_delivery_time",
            "provider_packages",
            "composition",
            "local_boxes",
        ):
            self.assertNotIn(forbidden, text)
        self.assertEqual(
            Variant.objects.get(pk=variant.pk).stock_quantity, stock_before
        )
        self.assertEqual(
            StockMovement.objects.filter(variant=variant).count(), 0
        )

    def test_quote_options_sorted_and_never_preselected_or_leaking_original(self):
        listing, variant = self.make_single()
        MelhorEnvioService.objects.create(
            external_id=21,
            company=self.jadlog_company,
            name=".Com",
            type="normal",
            range="interstate",
            is_available=True,
            is_enabled=True,
        )
        self.patch_provider([
            provider_service(service_id=20, company_id=2, custom_price="30.00", price="99.00"),
            provider_service(service_id=10, custom_price="20.00", price="25.00", custom_time=2),
            provider_service(service_id=21, company_id=2, custom_price="20.00", price="25.00", custom_time=4),
        ])
        ShippingSettings.objects.filter(pk=1).update(quote_ttl_minutes=7)
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 201)
        options = response.json()["quote"]["options"]
        self.assertEqual(
            [item["service_id"] for item in options], [10, 21, 20]
        )
        self.assertEqual(
            [item["custom_price"] for item in options],
            ["20.00", "20.00", "30.00"],
        )
        for item in options:
            self.assertNotIn("selected", item)
            self.assertNotIn("price", item)
            self.assertNotIn("delivery_time", item)
        stored = ShippingQuote.objects.get()
        self.assertAlmostEqual(
            (stored.expires_at - stored.created_at).total_seconds(),
            7 * 60,
            delta=5,
        )

    def test_quote_stores_decimal_options_and_line_identity_merges(self):
        listing, variant = self.make_single(
            base_price="33.33",
            options=[
                {
                    "name": "Tamanho",
                    "kind": "single_choice",
                    "required": True,
                    "choices": [{"label": "P"}, {"label": "M"}],
                },
                {
                    "name": "Observação",
                    "kind": "free_text",
                    "required": False,
                    "max_length": 20,
                },
            ],
        )
        size = listing.options.get(name="Tamanho")
        choice_p = size.choices.get(label="P")
        choice_m = size.choices.get(label="M")
        note = listing.options.get(name="Observação")
        self.patch_provider([
            provider_service(
                service_id=10,
                custom_price="7.77",
                packages=[{
                    "format": "box",
                    "dimensions": {"height": 10, "width": 20, "length": 30},
                    "weight": "2.000",
                    "insurance_value": "99.99",
                    "products": [],
                }],
            )
        ])
        item_one = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
            "options": [
                {"option_id": size.pk, "choice_id": choice_p.pk},
                {"option_id": note.pk, "text": "  Prato   especial \n"},
            ],
        }
        item_same = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
            "options": [
                {"option_id": note.pk, "text": "Prato especial"},
                {"option_id": size.pk, "choice_id": choice_p.pk},
            ],
        }
        item_other = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
            "options": [
                {"option_id": size.pk, "choice_id": choice_m.pk},
            ],
        }
        response = self.post_quote({
            "address_id": self.address.pk,
            "items": [item_one, item_same, item_other],
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["quote"]["subtotal"], "99.99")
        stored = ShippingQuote.objects.get()
        self.assertEqual(len(stored.composition), 2)
        quantities = sorted(line["quantity"] for line in stored.composition)
        self.assertEqual(quantities, [1, 2])
        merged = next(
            line for line in stored.composition if line["quantity"] == 2
        )
        self.assertEqual(
            [(opt["option_id"], opt["choice_id"]) for opt in merged["options"] if "choice_id" in opt],
            [(size.pk, choice_p.pk)],
        )
        self.assertIn(
            "Prato especial",
            [opt.get("text") for line in stored.composition for opt in line["options"]],
        )
        self.assertNotIn(
            "  Prato   especial \n",
            json.dumps(stored.composition),
        )

    def test_options_required_invalid_and_too_long_are_rejected(self):
        listing, variant = self.make_single(
            options=[
                {
                    "name": "Tamanho",
                    "kind": "single_choice",
                    "required": True,
                    "choices": [{"label": "P"}],
                },
                {
                    "name": "Observação",
                    "kind": "free_text",
                    "required": True,
                    "max_length": 5,
                },
            ],
        )
        size = listing.options.get(name="Tamanho")
        note = listing.options.get(name="Observação")
        choice = size.choices.get()
        self.patch_provider([provider_service()])
        base_item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
        }
        cases = [
            [],
            [{"option_id": size.pk, "choice_id": choice.pk}],
            [{"option_id": size.pk, "choice_id": choice.pk}, {"option_id": note.pk, "text": "   "}],
            [{"option_id": size.pk, "choice_id": choice.pk}, {"option_id": note.pk, "text": "123456"}],
            [{"option_id": size.pk, "choice_id": 999999}, {"option_id": note.pk, "text": "ok"}],
            [{"option_id": size.pk, "text": "P"}, {"option_id": note.pk, "text": "ok"}],
            [{"option_id": 999999, "choice_id": choice.pk}, {"option_id": note.pk, "text": "ok"}],
            [{"option_id": size.pk, "choice_id": choice.pk}, {"option_id": size.pk, "choice_id": choice.pk}, {"option_id": note.pk, "text": "ok"}],
        ]
        for options in cases:
            with self.subTest(options=options):
                response = self.post_quote({
                    "address_id": self.address.pk,
                    "items": [{**base_item, "options": options}],
                })
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
        self.assertEqual(self.calls, [])
        self.assertEqual(ShippingQuote.objects.count(), 0)


class QuoteListingAndStockTests(QuoteAPITestBase):
    def test_paused_expired_inactive_and_incompatible_items_fail_safely(self):
        self.patch_provider([provider_service()])
        listing, variant = self.make_single()
        other_listing, other_variant = self.make_single(
            name="Outra faca", sku="OUTRA-1"
        )
        payload = self.single_payload(listing, variant)

        pause_listing(listing.pk)
        response = self.post_quote(payload)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )

        Listing.objects.filter(pk=listing.pk).update(
            state=Listing.State.PUBLISHED,
            starts_at=timezone.now() - timedelta(days=2),
            ends_at=timezone.now() - timedelta(seconds=1),
        )
        response = self.post_quote(payload)
        self.assertEqual(response.status_code, 409)

        Listing.objects.filter(pk=listing.pk).update(ends_at=None)
        Variant.objects.filter(pk=variant.pk).update(is_active=False)
        response = self.post_quote(payload)
        self.assertEqual(response.status_code, 409)
        Variant.objects.filter(pk=variant.pk).update(is_active=True)

        response = self.post_quote(
            self.single_payload(listing, other_variant)
        )
        self.assertEqual(response.status_code, 409)

        response = self.post_quote({
            "address_id": self.address.pk,
            "items": [{
                "listing_id": listing.pk,
                "kind": "kit",
                "quantity": 1,
            }],
        })
        self.assertEqual(response.status_code, 409)

        response = self.post_quote({
            "address_id": self.address.pk,
            "items": [{
                "listing_id": 999999,
                "kind": "single",
                "variant_id": variant.pk,
                "quantity": 1,
            }],
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.calls, [])

    def test_kit_and_single_share_variant_stock_demand(self):
        listing, variant = self.make_single(
            name="Faca A", sku="FACA-A", stock=2
        )
        other_product = create_product(
            name="Tábua", category=self.category.pk
        )
        board = create_variant(
            other_product.pk,
            sku="TABUA-1",
            label="Grande",
            base_price="50.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="2.00",
        )
        Variant.objects.filter(pk=board.pk).update(stock_quantity=10)
        kit = self.make_kit([
            {"variant": variant.pk, "quantity": 2},
            {"variant": board.pk, "quantity": 1},
        ])
        self.patch_provider([
            provider_service(
                service_id=20,
                company_id=2,
                custom_price="15.00",
                price="18.00",
                packages=[
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "1.450",
                        "insurance_value": "100.00",
                        "products": [],
                    },
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "3.600",
                        "insurance_value": "199.90",
                        "products": [],
                    },
                ],
            )
        ])
        items = [
            {
                "listing_id": listing.pk,
                "kind": "single",
                "variant_id": variant.pk,
                "quantity": 1,
            },
            {
                "listing_id": kit.pk,
                "kind": "kit",
                "quantity": 1,
            },
        ]
        # single 1 + kit 1 consumes 3 units of the shared variant.
        response = self.post_quote({
            "address_id": self.address.pk,
            "items": items,
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_item_unavailable"
        )
        self.assertEqual(self.calls, [])

        Variant.objects.filter(pk=variant.pk).update(stock_quantity=4)
        response = self.post_quote({
            "address_id": self.address.pk,
            "items": items,
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["quote"]["subtotal"], "299.90")
        self.assertEqual(len(self.calls[0]["volumes"]), 1)
        self.assertEqual(
            Decimal(self.calls[0]["volumes"][0]["insurance"]),
            Decimal("299.90"),
        )

    def test_kit_is_validated_and_success_mixed_cart(self):
        listing, variant = self.make_single(
            name="Faca A", sku="FACA-A", stock=10, base_price="100.00"
        )
        other_product = create_product(
            name="Tábua", category=self.category.pk
        )
        board = create_variant(
            other_product.pk,
            sku="TABUA-1",
            label="Grande",
            base_price="50.00",
            shipping_weight_kg="1.000",
            shipping_length_cm="20.00",
            shipping_width_cm="10.00",
            shipping_height_cm="2.00",
        )
        Variant.objects.filter(pk=board.pk).update(stock_quantity=10)
        kit = self.make_kit([
            {"variant": variant.pk, "quantity": 2},
            {"variant": board.pk, "quantity": 1},
        ])
        self.patch_provider([
            provider_service(
                service_id=20,
                company_id=2,
                custom_price="15.00",
                price="18.00",
                packages=[
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "1.450",
                        "insurance_value": "100.00",
                        "products": [],
                    },
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "3.400",
                        "insurance_value": "199.90",
                        "products": [],
                    },
                ],
            )
        ])
        response = self.post_quote({
            "address_id": self.address.pk,
            "items": [
                {
                    "listing_id": listing.pk,
                    "kind": "single",
                    "variant_id": variant.pk,
                    "quantity": 1,
                },
                {
                    "listing_id": kit.pk,
                    "kind": "kit",
                    "quantity": 1,
                },
            ],
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["quote"]["subtotal"], "299.90")
        self.assertEqual(len(self.calls[0]["volumes"]), 1)
        self.assertEqual(
            Decimal(self.calls[0]["volumes"][0]["insurance"]),
            Decimal("299.90"),
        )

        response = self.post_quote({
            "address_id": self.address.pk,
            "items": [{
                "listing_id": kit.pk,
                "kind": "kit",
                "quantity": 1,
                "options": [{"option_id": 1, "choice_id": 1}],
            }],
        })
        self.assertEqual(response.status_code, 400)

    def test_physical_profile_and_boxes_missing_block_without_provider_call(self):
        listing, variant = self.make_single(profile=None)
        self.patch_provider([provider_service()])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_packing_unavailable"
        )
        self.assertEqual(self.calls, [])

        listing, variant = self.make_single(
            name="Faca grande",
            sku="FACA-G",
            profile=("1.250", "25.00", "10.00", "5.00"),
        )
        DispatchBox.objects.update(is_active=False)
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_packing_unavailable"
        )
        self.assertEqual(self.calls, [])

        DispatchBox.objects.update(is_active=True)
        DispatchBox.objects.update(
            inner_length_cm=Decimal("1.00"),
            inner_width_cm=Decimal("1.00"),
            inner_height_cm=Decimal("1.00"),
        )
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.calls, [])

    def test_origin_missing_blocks_without_provider_call(self):
        listing, variant = self.make_single()
        self.patch_provider([provider_service()])
        ShippingOrigin.objects.all().delete()
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_origin_unavailable"
        )
        self.assertEqual(self.calls, [])

    def test_multi_box_packing_and_exact_insurance_allocation(self):
        DispatchBox.objects.filter(pk=self.box_medium.pk).update(
            is_active=False
        )
        listing, variant = self.make_single(
            base_price="33.33",
            profile=("2.000", "25.00", "10.00", "5.00"),
        )
        self.patch_provider([
            provider_service(
                service_id=10,
                custom_price="10.00",
                packages=[
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "4.200",
                        "insurance_value": "66.66",
                        "products": [],
                    },
                    {
                        "format": "box",
                        "dimensions": {"height": 10, "width": 20, "length": 30},
                        "weight": "2.200",
                        "insurance_value": "33.33",
                        "products": [],
                    },
                ],
            )
        ])
        response = self.post_quote(self.single_payload(listing, variant, 3))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["quote"]["subtotal"], "99.99")
        volumes = self.calls[0]["volumes"]
        self.assertEqual(len(volumes), 2)
        self.assertEqual(
            sorted(Decimal(volume["insurance"]) for volume in volumes),
            [Decimal("33.33"), Decimal("66.66")],
        )
        self.assertEqual(
            sum((Decimal(volume["insurance"]) for volume in volumes), Decimal("0")),
            Decimal("99.99"),
        )
        stored = ShippingQuote.objects.get()
        self.assertEqual(
            [box["insurance"] for box in stored.local_boxes],
            ["66.66", "33.33"],
        )
        self.assertEqual(
            sum(
                (Decimal(box["insurance"]) for box in stored.local_boxes),
                Decimal("0"),
            ),
            Decimal("99.99"),
        )
        stored_option = ShippingQuoteOption.objects.get(quote=stored)
        self.assertEqual(
            stored_option.packages_link["provider_package_count"], 2
        )

    def test_partial_and_allowlist_filtering_and_no_options(self):
        listing, variant = self.make_single()
        self.patch_provider([
            provider_service(service_id=10, custom_price="20.00", price="25.00"),
            provider_service(service_id=11, custom_price="5.00", price="6.00"),
            provider_service(service_id=999, custom_price="1.00", price="2.00"),
            {"id": 30},
        ])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            [item["service_id"] for item in response.json()["quote"]["options"]],
            [10],
        )

        self.calls.clear()
        self.patch_provider([
            provider_service(service_id=11, custom_price="5.00", price="6.00"),
            provider_service(service_id=999, custom_price="1.00", price="2.00"),
        ])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"], "shipping_quote_no_options"
        )

        self.calls.clear()
        self.patch_provider([{"id": 10, "custom_price": "bad"}])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["code"], "melhor_envio_invalid_response"
        )

    def test_provider_failures_are_sanitized_and_create_no_quote(self):
        listing, variant = self.make_single()
        payload = self.single_payload(listing, variant)
        cases = [
            (MelhorEnvioDomainError("melhor_envio_provider_timeout", "Tempo esgotado.", status=504), 504, "melhor_envio_provider_timeout"),
            (MelhorEnvioDomainError("melhor_envio_provider_unavailable", "Provedor indisponível.", status=502), 502, "melhor_envio_provider_unavailable"),
            (MelhorEnvioDomainError("melhor_envio_rate_limited", "Muitas requisições.", status=503, retry_after_seconds=30), 503, "melhor_envio_rate_limited"),
            (MelhorEnvioDomainError("melhor_envio_reauthorization_required", "Reautorize.", status=409), 409, "melhor_envio_reauthorization_required"),
            (MelhorEnvioDomainError("melhor_envio_disabled", "Desativado.", status=503), 503, "melhor_envio_disabled"),
        ]
        for exc, status, code in cases:
            with self.subTest(code=code):
                self.patch_provider(side_effect=exc)
                response = self.post_quote(payload)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["code"], code)
                self.assertNotIn("fixture-quote-access", response.content.decode())
                self.assertNotIn("client-quote-secret", response.content.decode())
        self.assertEqual(ShippingQuote.objects.count(), 0)

    def test_timeout_rate_limit_and_server_errors_from_client_map(self):
        listing, variant = self.make_single()
        payload = self.single_payload(listing, variant)

        class FailingClient:
            error = None

            def __init__(self, config):
                self.config = config

            def calculate_shipping(self, token, payload):
                raise type(self).error("fixture")

        for exc, status, code in (
            (MelhorEnvioTimeout, 504, "melhor_envio_provider_timeout"),
            (MelhorEnvioRateLimited, 503, "melhor_envio_rate_limited"),
            (MelhorEnvioServerError, 502, "melhor_envio_provider_server_error"),
        ):
            with self.subTest(code=code):
                FailingClient.error = exc
                with patch(
                    "shipping.melhor_envio_services.MelhorEnvioClient",
                    FailingClient,
                ):
                    response = self.post_quote(payload)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["code"], code)
                self.assertNotIn("fixture", response.content.decode())
        self.assertEqual(ShippingQuote.objects.count(), 0)


class QuoteTokenRefreshTests(QuoteAPITestBase):
    def test_old_scope_blocks_quote_before_provider_call(self):
        listing, variant = self.make_single()
        MelhorEnvioConnection.objects.filter(pk=1).update(
            granted_scopes=["users-read", "shipping-companies"]
        )
        self.patch_provider([provider_service()])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"],
            "melhor_envio_reauthorization_required",
        )
        self.assertEqual(self.calls, [])
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)

    def test_previous_three_scope_connection_blocks_quote(self):
        listing, variant = self.make_single()
        MelhorEnvioConnection.objects.filter(pk=1).update(
            granted_scopes=[
                "users-read", "shipping-companies", "shipping-calculate"
            ]
        )
        self.patch_provider([provider_service()])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"],
            "melhor_envio_reauthorization_required",
        )
        self.assertEqual(self.calls, [])
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)

    def test_expired_access_token_refreshes_and_quotes(self):
        listing, variant = self.make_single()
        now = timezone.now()
        MelhorEnvioConnection.objects.filter(pk=1).update(
            access_token_expires_at=now - timedelta(minutes=1),
            refresh_token_expires_at=now + timedelta(days=10),
            access_token_ciphertext=encrypt_token("old-access"),
        )
        calls = {"refresh": 0, "calc": 0}

        class RefreshingClient:
            def __init__(self, config):
                self.config = config

            def refresh_token(self, refresh_token):
                calls["refresh"] += 1
                return TokenSet(
                    access_token="new-access",
                    refresh_token="new-refresh",
                    expires_in=30 * 24 * 3600,
                    refresh_expires_in=45 * 24 * 3600,
                    scopes=(
                        "users-read",
                        "shipping-companies",
                        "shipping-calculate",
                        "cart-write",
                        "shipping-checkout",
                        "shipping-generate",
                        "shipping-print",
                        "shipping-tracking",
                    ),
                )

            def calculate_shipping(self, token, payload):
                calls["calc"] += 1
                assert token == "new-access"
                return [provider_service()]

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            RefreshingClient,
        ):
            response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(calls, {"refresh": 1, "calc": 1})
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "connected")

    def test_expired_refresh_requires_reauth_and_clears_tokens(self):
        listing, variant = self.make_single()
        MelhorEnvioConnection.objects.filter(pk=1).update(
            refresh_token_expires_at=timezone.now() - timedelta(minutes=1)
        )
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"],
            "melhor_envio_reauthorization_required",
        )
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)
        self.assertIsNone(connection.refresh_token_ciphertext)

    def test_401_refreshes_once_and_retries_once(self):
        listing, variant = self.make_single()
        now = timezone.now()
        MelhorEnvioConnection.objects.filter(pk=1).update(
            access_token_expires_at=now + timedelta(days=10),
        )
        calls = {"refresh": 0, "calc": 0}
        state = {"fail_once": True}

        class UnauthorizedOnceClient:
            def __init__(self, config):
                self.config = config

            def refresh_token(self, refresh_token):
                calls["refresh"] += 1
                return TokenSet(
                    access_token="fresh-access",
                    refresh_token="fresh-refresh",
                    expires_in=30 * 24 * 3600,
                    refresh_expires_in=45 * 24 * 3600,
                    scopes=(
                        "users-read",
                        "shipping-companies",
                        "shipping-calculate",
                        "cart-write",
                        "shipping-checkout",
                        "shipping-generate",
                        "shipping-print",
                        "shipping-tracking",
                    ),
                )

            def calculate_shipping(self, token, payload):
                calls["calc"] += 1
                if state["fail_once"]:
                    state["fail_once"] = False
                    raise MelhorEnvioUnauthorized("401")
                return [provider_service()]

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            UnauthorizedOnceClient,
        ):
            response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(calls, {"refresh": 1, "calc": 2})

    def test_invalid_grant_on_refresh_marks_reauth(self):
        listing, variant = self.make_single()
        now = timezone.now()
        MelhorEnvioConnection.objects.filter(pk=1).update(
            access_token_expires_at=now + timedelta(days=10),
        )
        state = {"fail_once": True}

        class InvalidGrantClient:
            def __init__(self, config):
                self.config = config

            def refresh_token(self, refresh_token):
                raise MelhorEnvioInvalidGrant("invalid_grant")

            def calculate_shipping(self, token, payload):
                if state["fail_once"]:
                    state["fail_once"] = False
                    raise MelhorEnvioUnauthorized("401")
                raise MelhorEnvioForbidden("403")

        with patch(
            "shipping.melhor_envio_services.MelhorEnvioClient",
            InvalidGrantClient,
        ):
            response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["code"],
            "melhor_envio_reauthorization_required",
        )
        connection = MelhorEnvioConnection.objects.get(pk=1)
        self.assertEqual(connection.status, "reauthorization_required")
        self.assertIsNone(connection.access_token_ciphertext)


class QuoteSessionReadTests(QuoteAPITestBase):
    def create_quote(self):
        listing, variant = self.make_single()
        self.patch_provider([provider_service()])
        response = self.post_quote(self.single_payload(listing, variant))
        self.assertEqual(response.status_code, 201)
        return response.json()["quote"]

    def test_owner_can_read_active_quote_and_others_cannot(self):
        quote = self.create_quote()
        response = self.client.get(quote_url(quote["quote_id"]))
        self.assertEqual(response.status_code, 200)
        self.assert_no_store(response)
        self.assertEqual(response.json(), {"quote": quote})

        other = self.create_user("other-read@example.com", verified=True)
        confirm_client_profile(other, **PJ)
        create_address(other, **address_payload())
        self.client.force_login(other)
        other_response = self.client.get(quote_url(quote["quote_id"]))
        missing_response = self.client.get(quote_url(uuid.uuid4()))
        self.assertEqual(other_response.status_code, 404)
        self.assertEqual(missing_response.status_code, 404)
        self.assertEqual(other_response.json(), missing_response.json())
        self.assertEqual(
            other_response.json()["code"], "shipping_quote_not_found"
        )

        self.client.logout()
        response = self.client.get(quote_url(quote["quote_id"]))
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

    def test_expired_quote_is_rejected_for_owner_only(self):
        quote = self.create_quote()
        parsed = uuid.UUID(quote["quote_id"])
        ShippingQuote.objects.filter(pk=parsed).update(
            expires_at=timezone.now() - timedelta(hours=1),
        )
        response = self.client.get(quote_url(quote["quote_id"]))
        self.assertEqual(response.status_code, 410)
        self.assertEqual(response.json()["code"], "shipping_quote_expired")
        self.assertNotIn("composition", response.content.decode())

        other = self.create_user("other-expired@example.com", verified=True)
        confirm_client_profile(other, **PJ)
        create_address(other, **address_payload())
        self.client.force_login(other)
        response = self.client.get(quote_url(quote["quote_id"]))
        self.assertEqual(response.status_code, 404)

    def test_model_serialization_never_contains_raw_secrets(self):
        quote = self.create_quote()
        stored = ShippingQuote.objects.get(pk=quote["quote_id"])
        option = stored.options.get()
        for value in (stored, option):
            representation = repr(value)
            for forbidden in (
                "fixture-quote-access",
                "fixture-quote-refresh",
                "client-quote-secret",
                "Avenida Paulista",
                "529.982.247-25",
            ):
                self.assertNotIn(forbidden, representation)
