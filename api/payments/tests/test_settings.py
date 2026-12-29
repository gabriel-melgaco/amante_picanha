import json
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings

from accounts.tests.utils import APITestCase
from orders.models import Order
from payments.config import (
    get_mercado_pago_runtime,
    load_mercado_pago_settings,
)
from payments.models import (
    PaymentAttempt,
    PaymentInstallmentRate,
    PaymentSettings,
)
from payments.services import (
    PaymentValidationError,
    _safe_https_url,
    compute_plan,
    get_payment_settings,
    public_payment_options,
    update_payment_settings,
)
from payments.tests.utils import (
    PaymentAPITestBase,
    RUNTIME_OVERRIDES,
    provider_order,
)


class PaymentSettingsDefaultTests(TestCase):
    @override_settings(MERCADOPAGO_ENABLED=False)
    def test_methods_start_disabled_without_credentials_or_auto_activation(self):
        settings_obj = get_payment_settings()
        self.assertFalse(settings_obj.card_enabled)
        self.assertFalse(settings_obj.pix_enabled)
        self.assertEqual(settings_obj.pix_discount_percent, 0)
        self.assertEqual(settings_obj.max_installments, 0)
        self.assertFalse(settings_obj.seller_absorbs_installments)
        self.assertFalse(settings_obj.store_surcharge_enabled)
        self.assertEqual(settings_obj.version, 0)

    def test_production_is_default_off_and_enabled_configuration_fails_closed(self):
        disabled = load_mercado_pago_settings(
            {"MERCADOPAGO_ENVIRONMENT": "production"}
        )
        self.assertFalse(disabled["MERCADOPAGO_ENABLED"])
        self.assertEqual(disabled["MERCADOPAGO_ACCESS_TOKEN"], "")
        self.assertEqual(disabled["MERCADOPAGO_WEBHOOK_SECRET"], "")
        with self.assertRaises(ImproperlyConfigured):
            load_mercado_pago_settings(
                {
                    "MERCADOPAGO_ENABLED": "true",
                    "MERCADOPAGO_ENVIRONMENT": "production",
                    "MERCADOPAGO_PUBLIC_KEY": "APP_USR-public",
                    "MERCADOPAGO_ACCESS_TOKEN": "APP_USR-secret",
                    "MERCADOPAGO_WEBHOOK_SECRET": "APP_USR-public",
                    "MERCADOPAGO_SELLER_USER_ID": "12345",
                }
            )
        with self.settings(
            MERCADOPAGO_ENABLED=True,
            MERCADOPAGO_ENVIRONMENT="production",
            MERCADOPAGO_PUBLIC_KEY="",
            MERCADOPAGO_ACCESS_TOKEN="",
            MERCADOPAGO_WEBHOOK_SECRET="",
            MERCADOPAGO_SELLER_USER_ID="",
        ):
            runtime = get_mercado_pago_runtime()
            self.assertFalse(runtime.ready)
            self.assertEqual(runtime.error_code, "payment_provider_not_configured")

    def test_safe_challenge_url_allowlist_accepts_only_https_mercado_pago_hosts(self):
        allowed = (
            "https://mercadopago.com.br/auth/challenge",
            "https://www.mercadopago.com.br/auth/challenge",
            "https://api.mercadopago.com.br/auth/challenge",
            "https://mercadopago.com/auth/challenge",
            "https://sub.mercadopago.com/auth/challenge",
            "https://mercadopago.com.ar/auth/challenge",
            "https://www.mercadopago.com.ar/auth/challenge",
        )
        for url in allowed:
            with self.subTest(url=url):
                self.assertEqual(_safe_https_url(url), url)
        rejected = (
            "http://mercadopago.com.br/auth/challenge",
            "javascript:alert(1)",
            "https://evilmercadopago.com/auth/challenge",
            "https://mercadopago.com.evil.example/auth/challenge",
            "https://mercadopago.com.br.evil.example/auth/challenge",
            "https://mercadopago.com.br@evil.example/auth/challenge",
            "https://user:pass@mercadopago.com.br/auth/challenge",
            "https://mercadopago.com.br:bad/auth/challenge",
        )
        for url in rejected:
            with self.subTest(url=url):
                self.assertIsNone(_safe_https_url(url))


@override_settings(**RUNTIME_OVERRIDES)
class PaymentSettingsAPITests(PaymentAPITestBase):
    settings_url = "/api/management/payments/settings/"

    def test_pix_discount_is_validated_and_charged_on_order_total(self):
        for invalid in ("100", "-1", "10.00001", 10):
            with self.subTest(invalid=invalid):
                with self.assertRaises(PaymentValidationError):
                    update_payment_settings(
                        {"pix_discount_percent": invalid}, self.payment_settings.version
                    )

        updated = update_payment_settings(
            {"pix_discount_percent": "10.0000"}, self.payment_settings.version
        )
        self.assertEqual(updated.pix_discount_percent, Decimal("10.0000"))
        order, _listing, _variant, _quote = self.make_payment_order(
            price="100.00", shipping="20.00"
        )
        options = self.order_payment_options(order.pk)
        self.assertEqual(options["base_amount"], "120.00")
        self.assertEqual(options["pix"]["discount_percent"], "10.0000")
        self.assertEqual(options["pix"]["amount"], "108.00")

        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(payload)

        self.gateway.create_handler = create
        response = self.post_attempt(order.pk, self.attempt_payload("pix"))
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["base_amount"], "120.00")
        self.assertEqual(attempt["surcharge_amount"], "-12.00")
        self.assertEqual(attempt["total_amount"], "108.00")
        self.assertEqual(captured["payload"]["total_amount"], "108.00")
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["amount"],
            "108.00",
        )

    def test_management_requires_explicit_admin_grant_and_keeps_secrets_out(self):
        clean_user = self.create_user("not-admin-pay@example.com", verified=True)
        self.client.force_login(clean_user)
        response = self.client.get(self.settings_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

        admin = self.create_user("admin-pay@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        response = self.client.get(self.settings_url)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        settings_obj = body["settings"]
        self.assertTrue(settings_obj["card_enabled"])
        self.assertTrue(settings_obj["pix_enabled"])
        self.assertEqual(settings_obj["pix_discount_percent"], "0.0000")
        self.assertEqual(settings_obj["max_installments"], 3)
        self.assertTrue(settings_obj["store_surcharge_enabled"])
        self.assertEqual(
            [row["installments"] for row in settings_obj["rates"]],
            [1, 2, 3],
        )
        serialized = json.dumps(body)
        for forbidden in (
            "TEST-access-secret",
            "TEST-public-key",
            "TEST-webhook-secret",
            "TEST-webhook",
        ):
            self.assertNotIn(forbidden, serialized)

    def test_admin_update_validates_completeness_and_version_concurrency(self):
        admin = self.create_user("admin-pay2@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        current = self.payment_settings
        payload = {
            "expected_version": current.version,
            "card_enabled": True,
            "pix_enabled": False,
            "pix_discount_percent": "10.0000",
            "max_installments": 2,
            "seller_absorbs_installments": False,
            "store_surcharge_enabled": True,
            "rates": [
                {"installments": 1, "rate_percent": "0.0000"},
                {"installments": 2, "rate_percent": "3.50"},
            ],
        }
        response = self.client.patch(
            self.settings_url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        updated = response.json()["settings"]
        self.assertEqual(updated["max_installments"], 2)
        self.assertEqual(updated["version"], current.version + 1)
        self.assertFalse(updated["pix_enabled"])
        self.assertEqual(updated["pix_discount_percent"], "10.0000")

        stale = {
            **payload,
            "expected_version": current.version,
            "max_installments": 1,
            "rates": [{"installments": 1, "rate_percent": "1.00"}],
        }
        response = self.client.patch(
            self.settings_url,
            data=json.dumps(stale),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "payment_settings_conflict")

        missing = {
            **payload,
            "expected_version": updated["version"],
            "max_installments": 3,
            "rates": [{"installments": 1, "rate_percent": "0.00"}],
        }
        response = self.client.patch(
            self.settings_url,
            data=json.dumps(missing),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("rates", response.json()["fields"])

        duplicate = {
            **payload,
            "expected_version": updated["version"],
            "rates": [
                {"installments": 1, "rate_percent": "0.00"},
                {"installments": 1, "rate_percent": "1.00"},
            ],
        }
        response = self.client.patch(
            self.settings_url,
            data=json.dumps(duplicate),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)

        enabled_without_rates = {
            "expected_version": updated["version"],
            "card_enabled": True,
            "max_installments": 0,
            "rates": [],
        }
        response = self.client.patch(
            self.settings_url,
            data=json.dumps(enabled_without_rates),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 400)

    def test_sandbox_store_surcharge_flag_releases_configured_installments_and_matches_post(self):
        plan = compute_plan(Decimal("100.01"), Decimal("5.0000"), 2)
        self.assertEqual(plan["surcharge_amount"], Decimal("5.00"))
        self.assertEqual(plan["total_amount"], Decimal("105.01"))
        self.assertEqual(plan["installment_amount"], Decimal("52.51"))

        plan = compute_plan(Decimal("120.00"), Decimal("2.0000"), 1)
        self.assertEqual(plan["surcharge_amount"], Decimal("2.40"))
        self.assertEqual(plan["total_amount"], Decimal("122.40"))

        order, _listing, _variant, _quote = self.make_payment_order(
            price="100.00", shipping="20.00"
        )
        options = self.order_payment_options(order.pk)
        card = options["card"]
        self.assertTrue(card["enabled"])
        self.assertEqual(options["base_amount"], "120.00")
        self.assertEqual(
            [row["installments"] for row in card["installments"]], [1, 2, 3]
        )
        self.assertEqual(card["blocked_installments"], [])
        one, two, three = card["installments"]
        self.assertEqual(one["rate_percent"], "2.0000")
        self.assertEqual(one["surcharge_amount"], "2.40")
        self.assertEqual(one["total_amount"], "122.40")
        self.assertEqual(one["installment_amount"], "122.40")
        self.assertEqual(two["rate_percent"], "5.0000")
        self.assertEqual(two["surcharge_amount"], "6.00")
        self.assertEqual(two["total_amount"], "126.00")
        self.assertEqual(two["installment_amount"], "63.00")
        self.assertEqual(three["rate_percent"], "10.0000")
        self.assertEqual(three["surcharge_amount"], "12.00")
        self.assertEqual(three["total_amount"], "132.00")
        self.assertEqual(three["installment_amount"], "44.00")
        self.assertEqual(options["pix"]["amount"], "120.00")

        self.payment_settings.seller_absorbs_installments = False
        self.payment_settings.save(
            update_fields=["seller_absorbs_installments", "updated_at"]
        )
        options = self.order_payment_options(order.pk)
        self.assertEqual(
            [row["installments"] for row in options["card"]["installments"]],
            [1, 2, 3],
        )
        self.assertEqual(options["card"]["blocked_installments"], [])

        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(
                payload,
                order_id="ORD01SANDBOX3X1",
                config={"payment_method": {"installments_cost": "seller"}},
            )

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["rate_percent"], "10.0000")
        self.assertEqual(attempt["surcharge_amount"], "12.00")
        self.assertEqual(attempt["total_amount"], three["total_amount"])
        self.assertEqual(
            attempt["installment_amount"], three["installment_amount"]
        )
        self.assertEqual(attempt["installments"], three["installments"])
        self.assertEqual(captured["payload"]["total_amount"], "132.00")
        payment = captured["payload"]["transactions"]["payments"][0]
        self.assertEqual(payment["amount"], "132.00")
        self.assertEqual(payment["payment_method"]["installments"], 3)
        self.assertNotIn("installments_cost", payment["payment_method"])

    def test_production_keeps_multi_installments_blocked_even_with_store_flag(self):
        order, _listing, _variant, _quote = self.make_payment_order(
            price="100.00", shipping="20.00"
        )
        with self.settings(MERCADOPAGO_ENVIRONMENT="production"):
            options = self.order_payment_options(order.pk)
            card = options["card"]
            self.assertTrue(card["enabled"])
            self.assertEqual(
                [row["installments"] for row in card["installments"]], [1]
            )
            self.assertEqual(
                {row["installments"] for row in card["blocked_installments"]},
                {2, 3},
            )
            self.assertTrue(
                all(
                    row["reason"] == "seller_installment_interest_unverified"
                    for row in card["blocked_installments"]
                )
            )
            response = self.post_attempt(
                order.pk, self.attempt_payload("card", installments=3)
            )
            self.assertEqual(response.status_code, 409)
            self.assertEqual(
                response.json()["code"], "installment_interest_unverified"
            )
            self.assertEqual(self.gateway.create_count, 0)
            self.assertEqual(PaymentAttempt.objects.count(), 0)

            self.gateway.create_handler = lambda payload, key: provider_order(
                payload,
                order_id="ORD01PROD1X00001",
                config={"payment_method": {"installments_cost": "seller"}},
            )
            response = self.post_attempt(
                order.pk, self.attempt_payload("card", installments=1)
            )
            self.assertEqual(response.status_code, 201, response.content.decode())
            self.assertEqual(response.json()["attempt"]["status"], "approved")
            self.assertEqual(self.gateway.create_count, 1)

    def test_store_surcharge_requires_explicit_enable_and_zero_when_disabled(self):
        version = self.payment_settings.version
        with self.assertRaises(PaymentValidationError) as caught:
            update_payment_settings(
                {"store_surcharge_enabled": False}, version
            )
        self.assertIn("rates", caught.exception.fields)

        update_payment_settings(
            {
                "store_surcharge_enabled": False,
                "rates": [
                    {"installments": 1, "rate_percent": "0.0000"},
                    {"installments": 2, "rate_percent": "0.0000"},
                    {"installments": 3, "rate_percent": "0.0000"},
                ],
            },
            version,
        )
        order, _listing, _variant, _quote = self.make_payment_order()
        options = self.order_payment_options(order.pk)
        self.assertTrue(options["card"]["enabled"])
        self.assertFalse(options["card"]["store_surcharge_enabled"])
        self.assertEqual(
            [row["installments"] for row in options["card"]["installments"]],
            [1],
        )
        self.assertEqual(
            options["card"]["installments"][0]["surcharge_amount"], "0.00"
        )
        self.assertEqual(
            options["card"]["installments"][0]["total_amount"], "120.00"
        )
        self.assertEqual(
            {row["installments"] for row in options["card"]["blocked_installments"]},
            {2, 3},
        )
        self.assertTrue(
            all(
                row["reason"] == "store_surcharge_disabled"
                for row in options["card"]["blocked_installments"]
            )
        )

        legacy = PaymentSettings.objects.get(pk=1)
        legacy.store_surcharge_enabled = False
        legacy.save(update_fields=["store_surcharge_enabled", "updated_at"])
        PaymentInstallmentRate.objects.filter(
            settings=legacy, installments=2
        ).update(rate_percent="5.0000")
        options = self.order_payment_options(order.pk)
        self.assertFalse(options["card"]["enabled"])
        self.assertEqual(options["card"]["reason"], "configuration_incomplete")
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=1)
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "payment_method_unavailable")
        self.assertEqual(self.gateway.create_count, 0)

    def test_store_surcharge_off_blocks_three_x_even_with_seller_checkbox(self):
        update_payment_settings(
            {
                "store_surcharge_enabled": False,
                "rates": [
                    {"installments": 1, "rate_percent": "0.0000"},
                    {"installments": 2, "rate_percent": "0.0000"},
                    {"installments": 3, "rate_percent": "0.0000"},
                ],
            },
            self.payment_settings.version,
        )
        order, _listing, _variant, _quote = self.make_payment_order()
        options = self.order_payment_options(order.pk)
        self.assertEqual(
            [row["installments"] for row in options["card"]["installments"]],
            [1],
        )
        self.assertEqual(
            options["card"]["installments"][0]["surcharge_amount"], "0.00"
        )
        self.assertEqual(
            options["card"]["installments"][0]["total_amount"], "120.00"
        )
        self.assertEqual(
            {row["installments"] for row in options["card"]["blocked_installments"]},
            {2, 3},
        )
        self.assertTrue(
            all(
                row["reason"] == "store_surcharge_disabled"
                for row in options["card"]["blocked_installments"]
            )
        )
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "store_surcharge_disabled")
        self.assertEqual(self.gateway.create_count, 0)

    def test_store_surcharge_is_explicit_and_payload_charges_real_total(self):
        update_payment_settings(
            {
                "store_surcharge_enabled": True,
                "rates": [
                    {"installments": 1, "rate_percent": "2.0000"},
                    {"installments": 2, "rate_percent": "5.0000"},
                    {"installments": 3, "rate_percent": "8.0000"},
                ],
            },
            self.payment_settings.version,
        )
        order, _listing, _variant, _quote = self.make_payment_order()
        options = self.order_payment_options(order.pk)
        self.assertTrue(options["card"]["store_surcharge_enabled"])
        self.assertEqual(
            [row["installments"] for row in options["card"]["installments"]],
            [1, 2, 3],
        )
        self.assertEqual(options["card"]["blocked_installments"], [])
        one, two, three = options["card"]["installments"]
        self.assertEqual(one["surcharge_amount"], "2.40")
        self.assertEqual(one["total_amount"], "122.40")
        self.assertEqual(two["surcharge_amount"], "6.00")
        self.assertEqual(two["total_amount"], "126.00")
        self.assertEqual(three["surcharge_amount"], "9.60")
        self.assertEqual(three["total_amount"], "129.60")
        self.assertEqual(three["installment_amount"], "43.20")
        captured = []

        def create(payload, key):
            captured.append(payload)
            return provider_order(
                payload,
                order_id=f"ORD01STORE{len(captured):02d}",
                config={
                    "payment_method": {"installments_cost": "seller"}
                },
            )

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=1)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assertEqual(response.json()["attempt"]["status"], "approved")
        self.assertEqual(captured[0]["total_amount"], "122.40")
        self.assertEqual(
            captured[0]["transactions"]["payments"][0]["amount"], "122.40"
        )

        second_order, _l2, _v2, _q2 = self.make_payment_order()
        response = self.post_attempt(second_order.pk, self.attempt_payload("card", installments=3))
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["surcharge_amount"], "9.60")
        self.assertEqual(attempt["total_amount"], "129.60")
        self.assertEqual(attempt["installment_amount"], "43.20")
        self.assertEqual(attempt["installments"], 3)
        self.assertEqual(self.gateway.create_count, 2)
        self.assertEqual(captured[1]["total_amount"], "129.60")
        payment = captured[1]["transactions"]["payments"][0]
        self.assertEqual(payment["amount"], "129.60")
        self.assertEqual(payment["payment_method"]["installments"], 3)
        self.assertNotIn("installments_cost", payment["payment_method"])

    def test_store_surcharge_flag_allows_configured_installments_without_seller_absorbing_declaration(self):
        update_payment_settings(
            {
                "seller_absorbs_installments": False,
                "store_surcharge_enabled": True,
                "rates": [
                    {"installments": 1, "rate_percent": "2.0000"},
                    {"installments": 2, "rate_percent": "5.0000"},
                    {"installments": 3, "rate_percent": "8.0000"},
                ],
            },
            self.payment_settings.version,
        )
        order, _listing, _variant, _quote = self.make_payment_order()
        options = self.order_payment_options(order.pk)
        self.assertEqual(
            [row["installments"] for row in options["card"]["installments"]],
            [1, 2, 3],
        )
        self.assertEqual(options["card"]["blocked_installments"], [])
        self.assertEqual(
            options["card"]["installments"][0]["total_amount"], "122.40"
        )
        self.assertEqual(
            options["card"]["installments"][2]["total_amount"], "129.60"
        )
        captured = {}

        def create(payload, key):
            captured["payload"] = payload
            return provider_order(
                payload,
                order_id="ORD01FEESTORE1",
                config={"payment_method": {"installments_cost": "seller"}},
            )

        self.gateway.create_handler = create
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=3)
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        attempt = response.json()["attempt"]
        self.assertEqual(attempt["status"], "approved")
        self.assertEqual(attempt["installments"], 3)
        self.assertEqual(attempt["surcharge_amount"], "9.60")
        self.assertEqual(attempt["total_amount"], "129.60")
        self.assertEqual(captured["payload"]["total_amount"], "129.60")
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["amount"],
            "129.60",
        )
        self.assertEqual(
            captured["payload"]["transactions"]["payments"][0]["payment_method"][
                "installments"
            ],
            3,
        )

    def test_installment_amount_limit_still_blocks_preview_and_post(self):
        order, _listing, _variant, _quote = self.make_payment_order(
            price="100.00", shipping="20.00"
        )
        with patch("payments.services.MAX_MONEY", Decimal("125.00")):
            options = self.order_payment_options(order.pk)
            card = options["card"]
            self.assertEqual(
                [row["installments"] for row in card["installments"]], [1]
            )
            self.assertEqual(
                {row["installments"] for row in card["blocked_installments"]},
                {2, 3},
            )
            self.assertTrue(
                all(
                    row["reason"] == "amount_limit"
                    for row in card["blocked_installments"]
                )
            )
            response = self.post_attempt(
                order.pk, self.attempt_payload("card", installments=2)
            )
            self.assertEqual(response.status_code, 409)
            self.assertEqual(
                response.json()["code"], "payment_amount_unavailable"
            )
            self.assertEqual(self.gateway.create_count, 0)
            self.assertEqual(PaymentAttempt.objects.count(), 0)

    def test_missing_rate_table_disables_card_and_public_config_exposes_no_secrets(self):
        PaymentInstallmentRate.objects.filter(
            settings=self.payment_settings, installments=3
        ).delete()
        order, _listing, _variant, _quote = self.make_payment_order()
        options = self.order_payment_options(order.pk)
        self.assertFalse(options["card"]["enabled"])
        self.assertEqual(options["card"]["reason"], "configuration_incomplete")
        response = self.post_attempt(
            order.pk, self.attempt_payload("card", installments=1)
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "payment_method_unavailable")
        self.assertEqual(self.gateway.create_count, 0)

        config = self.client.get("/api/payments/config/")
        self.assertEqual(config.status_code, 200)
        body = config.json()
        self.assertEqual(body["provider"], "mercado_pago")
        self.assertEqual(body["public_key"], "TEST-public-key")
        serialized = json.dumps(body)
        self.assertNotIn("TEST-access-secret", serialized)
        self.assertNotIn("TEST-webhook-secret", serialized)

    def test_settings_change_between_preview_and_submit_conflicts_without_charge(self):
        order, _listing, _variant, _quote = self.make_payment_order()
        preview = self.order_payment_options(order.pk)
        old_version = preview["settings_version"]
        admin = self.create_user("admin-pay3@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        response = self.client.patch(
            self.settings_url,
            data=json.dumps(
                {
                    "expected_version": old_version,
                    "rates": [
                        {"installments": 1, "rate_percent": "0.0000"},
                        {"installments": 2, "rate_percent": "4.0000"},
                        {"installments": 3, "rate_percent": "9.0000"},
                    ],
                }
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 200)
        self.client.force_login(self.user)
        response = self.post_attempt(
            order.pk,
            self.attempt_payload(
                "card", installments=2, settings_version=old_version
            ),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "payment_options_changed")
        self.assertIn("options", response.json())
        self.assertEqual(self.gateway.create_count, 0)
        self.assertEqual(PaymentAttempt.objects.count(), 0)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)
        self.assertEqual(order.total, Decimal("120.00"))
