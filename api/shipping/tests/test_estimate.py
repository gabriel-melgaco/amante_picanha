import json
from decimal import Decimal

from django.core.cache import cache
from django.test import override_settings

from clients.models import Address
from shipping.errors import MelhorEnvioDomainError
from shipping.models import (
    DispatchBox,
    MelhorEnvioService,
    ShippingOrigin,
    ShippingQuote,
)
from shipping.tests.test_quotes import (
    QUOTES_URL,
    QuoteAPITestBase,
    provider_service,
)

ESTIMATE_URL = "/api/shipping/quotes/estimate/"


def priced_service(payload, **overrides):
    subtotal = sum(
        (Decimal(volume["insurance"]) for volume in payload["volumes"]),
        Decimal("0.00"),
    )
    packages = [
        {
            "format": "box",
            "dimensions": {"height": 10, "width": 20, "length": 30},
            "weight": "1.450",
            "insurance_value": format(subtotal, ".2f"),
            "products": [],
        }
    ]
    return provider_service(packages=packages, **overrides)


class PublicShippingEstimateAPITests(QuoteAPITestBase):
    def post_estimate(
        self,
        payload,
        *,
        token=None,
        remote_addr=None,
    ):
        if token is None:
            token = self.csrf_token()
        kwargs = {
            "data": json.dumps(payload),
            "content_type": "application/json",
            "HTTP_X_CSRFTOKEN": token,
        }
        if remote_addr is not None:
            kwargs["REMOTE_ADDR"] = remote_addr
        return self.client.post(ESTIMATE_URL, **kwargs)

    def make_option_item(self):
        listing, variant = self.make_single(
            base_price="100.00",
            options=[
                {
                    "name": "Tamanho",
                    "kind": "single_choice",
                    "required": True,
                    "choices": [{"label": "P"}, {"label": "M"}],
                }
            ],
        )
        option = listing.options.get(name="Tamanho")
        choice = option.choices.get(label="P")
        item = {
            "listing_id": listing.pk,
            "kind": "single",
            "variant_id": variant.pk,
            "quantity": 1,
            "options": [{"option_id": option.pk, "choice_id": choice.pk}],
        }
        return listing, variant, item

    def estimate_payload(self, item, **extra):
        payload = {"postal_code": "01310100", "items": [item]}
        payload.update(extra)
        return payload

    def patch_priced_provider(self, **overrides):
        self.patch_provider(
            side_effect=lambda payload: [priced_service(payload, **overrides)]
        )

    def test_anonymous_estimate_returns_options_without_persisting_quote_or_address(self):
        self.client.logout()
        listing, variant, item = self.make_option_item()
        self.patch_priced_provider(
            custom_price="20.03",
            price="25.00",
            custom_time=6,
            delivery_time=7,
        )
        addresses_before = Address.objects.count()

        response = self.post_estimate(self.estimate_payload(item))

        self.assertEqual(response.status_code, 200)
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])
        body = response.json()
        self.assertEqual(set(body), {"estimate"})
        estimate = body["estimate"]
        self.assertEqual(set(estimate), {"postal_code", "subtotal", "options"})
        self.assertEqual(estimate["postal_code"], "01310100")
        self.assertEqual(estimate["subtotal"], "100.00")
        self.assertEqual(len(estimate["options"]), 1)
        option = estimate["options"][0]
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
        self.assertEqual(option["custom_price"], "20.03")
        self.assertEqual(option["custom_delivery_time"], 6)
        self.assertEqual(option["total_estimated"], "120.03")

        self.assertEqual(len(self.calls), 1)
        provider_payload = self.calls[0]
        self.assertEqual(
            provider_payload["from"], {"postal_code": "01310100"}
        )
        self.assertEqual(provider_payload["to"], {"postal_code": "01310100"})
        self.assertEqual(provider_payload["services"], "10,20")
        self.assertEqual(
            provider_payload["options"], {"receipt": False, "own_hand": False}
        )
        self.assertEqual(
            provider_payload["volumes"][0]["insurance"], Decimal("100.00")
        )

        self.assertEqual(ShippingQuote.objects.count(), 0)
        self.assertEqual(Address.objects.count(), addresses_before)
        text = response.content.decode()
        for forbidden in (
            "client-quote-secret-must-not-leak",
            "fixture-quote-access",
            "fixture-quote-refresh",
            "Avenida Paulista",
            "Ana Silva",
            "original_price",
            "provider_packages",
            "composition",
            "quote_id",
        ):
            self.assertNotIn(forbidden, text)

    def test_estimate_requires_csrf_and_strict_json_shape(self):
        listing, variant, item = self.make_option_item()
        self.patch_priced_provider()
        valid = self.estimate_payload(item)
        token = self.csrf_token()

        missing_csrf = self.client.post(
            ESTIMATE_URL,
            data=json.dumps(valid),
            content_type="application/json",
        )
        self.assertEqual(missing_csrf.status_code, 403)
        self.assertEqual(missing_csrf.json()["code"], "csrf_failed")

        get_response = self.client.get(ESTIMATE_URL)
        self.assertEqual(get_response.status_code, 405)
        self.assertEqual(get_response.json()["code"], "method_not_allowed")

        wrong_content_type = self.client.post(
            ESTIMATE_URL,
            data=json.dumps(valid),
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(wrong_content_type.status_code, 415)
        self.assertEqual(
            wrong_content_type.json()["code"], "unsupported_media_type"
        )

        empty_body = self.client.post(
            ESTIMATE_URL,
            data="",
            content_type="application/json",
            CONTENT_TYPE="application/json",
            CONTENT_LENGTH="0",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(empty_body.status_code, 400)
        self.assertEqual(empty_body.json()["code"], "invalid_json")

        extra_field = self.post_estimate({**valid, "extra": True}, token=token)
        self.assertEqual(extra_field.status_code, 400)
        self.assertIn("non_field_errors", extra_field.json()["fields"])

        for bad_postal_code in (None, "", "123", "abcdefgh", "013101009", 12345678):
            with self.subTest(postal_code=bad_postal_code):
                payload = {
                    "postal_code": bad_postal_code,
                    "items": valid["items"],
                }
                response = self.post_estimate(payload, token=token)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertIn("postal_code", response.json()["fields"])

        for bad_items in ([], "items", [{"listing_id": listing.pk}], [{
            **item,
            "extra": True,
        }]):
            with self.subTest(items=bad_items):
                response = self.post_estimate(
                    {"postal_code": "01310100", "items": bad_items},
                    token=token,
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertIn("items", response.json()["fields"])

        self.assertEqual(self.calls, [])

    def test_estimate_enforces_body_limit_and_rate_limit(self):
        listing, variant, item = self.make_option_item()
        payload = self.estimate_payload(item)
        self.patch_priced_provider()

        with self.settings(SHIPPING_QUOTE_API_MAX_BODY_BYTES=64):
            too_large = self.post_estimate(payload)
        self.assertEqual(too_large.status_code, 413)
        self.assertEqual(too_large.json()["code"], "payload_too_large")
        self.assertEqual(self.calls, [])

        cache.clear()
        with self.settings(
            SHIPPING_QUOTE_RATE_LIMIT_USER=100,
            SHIPPING_QUOTE_RATE_LIMIT_IP=1,
        ):
            first = self.post_estimate(payload, remote_addr="10.0.0.1")
            second = self.post_estimate(payload, remote_addr="10.0.0.1")
            other_ip = self.post_estimate(payload, remote_addr="10.0.0.2")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()["code"], "shipping_quote_rate_limited")
        self.assertIn("Retry-After", second)
        self.assertEqual(other_ip.status_code, 200)

        # The public estimate counter is separate from the authenticated IP
        # counter, so the authenticated quote still has its own budget.
        cache.clear()
        self.client.force_login(self.user)
        with self.settings(
            SHIPPING_QUOTE_RATE_LIMIT_USER=100,
            SHIPPING_QUOTE_RATE_LIMIT_IP=1,
        ):
            estimate = self.post_estimate(payload, remote_addr="10.0.0.9")
            quote = self.post_quote(
                {
                    "address_id": self.address.pk,
                    "items": payload["items"],
                },
                remote_addr="10.0.0.9",
            )
        self.assertEqual(estimate.status_code, 200)
        self.assertEqual(quote.status_code, 201)

    def test_estimate_uses_same_availability_packing_and_error_contract(self):
        self.client.logout()
        listing, variant, item = self.make_option_item()
        payload = self.estimate_payload(item)

        stockless, stockless_variant = self.make_single(
            name="Sem estoque", sku="SEM-ESTOQUE", stock=0
        )
        self.patch_provider(side_effect=lambda p: [priced_service(p)])
        no_stock = self.post_estimate({
            "postal_code": "01310100",
            "items": [{
                "listing_id": stockless.pk,
                "kind": "single",
                "variant_id": stockless_variant.pk,
                "quantity": 1,
            }],
        })
        self.assertEqual(no_stock.status_code, 409)
        self.assertEqual(
            no_stock.json()["code"], "shipping_quote_item_unavailable"
        )

        limited, limited_variant = self.make_single(
            name="Limitada",
            sku="LIMITADA",
            stock=5,
            commercial_limit=1,
        )
        over_limit = self.post_estimate({
            "postal_code": "01310100",
            "items": [{
                "listing_id": limited.pk,
                "kind": "single",
                "variant_id": limited_variant.pk,
                "quantity": 2,
            }],
        })
        self.assertEqual(over_limit.status_code, 409)
        self.assertEqual(
            over_limit.json()["code"], "shipping_quote_item_unavailable"
        )

        self.patch_priced_provider()
        no_profile, no_profile_variant = self.make_single(
            name="Sem perfil", sku="SEM-PERFIL", profile=None
        )
        packing_missing = self.post_estimate({
            "postal_code": "01310100",
            "items": [{
                "listing_id": no_profile.pk,
                "kind": "single",
                "variant_id": no_profile_variant.pk,
                "quantity": 1,
            }],
        })
        self.assertEqual(packing_missing.status_code, 409)
        self.assertEqual(
            packing_missing.json()["code"],
            "shipping_quote_packing_unavailable",
        )

        DispatchBox.objects.update(is_active=False)
        no_box = self.post_estimate(payload)
        self.assertEqual(no_box.status_code, 409)
        self.assertEqual(
            no_box.json()["code"], "shipping_quote_packing_unavailable"
        )

        DispatchBox.objects.update(is_active=True)
        ShippingOrigin.objects.all().delete()
        no_origin = self.post_estimate(payload)
        self.assertEqual(no_origin.status_code, 409)
        self.assertEqual(
            no_origin.json()["code"], "shipping_quote_origin_unavailable"
        )

        ShippingOrigin.objects.create(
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
        MelhorEnvioService.objects.update(is_enabled=False)
        no_service = self.post_estimate(payload)
        self.assertEqual(no_service.status_code, 409)
        self.assertEqual(no_service.json()["code"], "shipping_quote_no_options")

        MelhorEnvioService.objects.filter(pk=self.pac.pk).update(is_enabled=True)
        MelhorEnvioService.objects.filter(pk=self.package.pk).update(is_enabled=True)
        self.patch_provider(
            side_effect=MelhorEnvioDomainError(
                "melhor_envio_provider_timeout",
                "Tempo esgotado.",
                status=504,
            )
        )
        timeout = self.post_estimate(payload)
        self.assertEqual(timeout.status_code, 504)
        self.assertEqual(
            timeout.json()["code"], "melhor_envio_provider_timeout"
        )
        self.assertNotIn("client-quote-secret", timeout.content.decode())

        self.patch_provider([{"id": 10, "custom_price": "bad"}])
        invalid = self.post_estimate(payload)
        self.assertEqual(invalid.status_code, 502)
        self.assertEqual(
            invalid.json()["code"], "melhor_envio_invalid_response"
        )
        self.assertEqual(ShippingQuote.objects.count(), 0)

    def test_estimate_and_authenticated_quote_share_pricing_but_keep_quote_contract(self):
        listing, variant, item = self.make_option_item()
        payload = self.estimate_payload(item)
        self.patch_priced_provider(custom_price="20.03", custom_time=6)

        self.client.logout()
        anonymous_quote = self.post_quote(
            {
                "address_id": self.address.pk,
                "items": payload["items"],
            }
        )
        self.assertEqual(anonymous_quote.status_code, 401)
        self.assertEqual(
            anonymous_quote.json()["code"], "authentication_required"
        )
        self.assertEqual(ShippingQuote.objects.count(), 0)

        estimate = self.post_estimate(payload)
        self.assertEqual(estimate.status_code, 200)
        self.assertEqual(ShippingQuote.objects.count(), 0)

        self.client.force_login(self.user)
        quote_response = self.post_quote({
            "address_id": self.address.pk,
            "items": payload["items"],
        })
        self.assertEqual(quote_response.status_code, 201)
        quote = quote_response.json()["quote"]
        self.assertEqual(ShippingQuote.objects.count(), 1)

        self.assertEqual(estimate.json()["estimate"]["subtotal"], quote["subtotal"])
        estimate_option = estimate.json()["estimate"]["options"][0]
        quote_option = quote["options"][0]
        self.assertEqual(
            {
                key: estimate_option[key]
                for key in (
                    "service_id",
                    "company_name",
                    "service_name",
                    "custom_price",
                    "custom_delivery_time",
                    "total_estimated",
                )
            },
            quote_option,
        )
        self.assertEqual(len(self.calls), 2)

        # Repeating the estimate still does not create a persisted quote.
        again = self.post_estimate(payload)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(ShippingQuote.objects.count(), 1)
