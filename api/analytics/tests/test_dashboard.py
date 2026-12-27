import json
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from analytics.audience import SAO_PAULO, local_day
from analytics.models import DailyAudience
from orders.models import Order
from payments.models import PaymentAttempt, PaymentIncident
from shipping.models import MelhorEnvioShipment
from shipping.tests.test_fulfillment_services import FulfillmentTestBase

DASHBOARD_URL = "/api/management/dashboard/"


class DashboardAPITests(FulfillmentTestBase):
    def setUp(self):
        super().setUp()
        Order.objects.filter(pk=self.order.pk).update(
            status="cancelled",
            paid_at=None,
            cancelled_at=timezone.now(),
            created_at=timezone.now() - timedelta(days=400),
        )
        self.admin = self.create_user(
            "admin-dashboard@example.com", verified=True
        )
        self.grant_admin(self.admin)
        self.client.force_login(self.admin)
        self.attempt_counter = 0

    def get_dashboard(self, query=""):
        query = query.lstrip("?")
        suffix = f"?{query}" if query else ""
        return self.client.get(f"{DASHBOARD_URL}{suffix}")

    def make_order(
        self,
        *,
        status="paid",
        paid_at=None,
        created_at=None,
        subtotal="100.00",
        shipping="20.00",
        payment_review_required=False,
        reservation_expires_at=None,
    ):
        source = self.order
        subtotal_value = Decimal(subtotal)
        shipping_value = Decimal(shipping)
        total = subtotal_value + shipping_value
        order = Order.objects.create(
            user=source.user,
            quote_id=source.quote_id,
            quote_option_id=source.quote_option_id,
            address_id=source.address_id,
            status=status,
            buyer_snapshot=source.buyer_snapshot,
            address_snapshot=source.address_snapshot,
            service_snapshot=source.service_snapshot,
            local_boxes_snapshot=source.local_boxes_snapshot,
            provider_packages_snapshot=source.provider_packages_snapshot,
            packages_link_snapshot=source.packages_link_snapshot,
            quote_fingerprint="a" * 64,
            packing_algorithm_version=source.packing_algorithm_version,
            packing_settings_version=source.packing_settings_version,
            subtotal=subtotal_value,
            shipping_amount=shipping_value,
            total=total,
            reservation_expires_at=(
                reservation_expires_at
                or timezone.now() + timedelta(minutes=30)
            ),
            payment_review_required=payment_review_required,
        )
        updates = {}
        if paid_at is not None:
            updates["paid_at"] = paid_at
        if created_at is not None:
            updates["created_at"] = created_at
        if updates:
            Order.objects.filter(pk=order.pk).update(**updates)
        return Order.objects.get(pk=order.pk)

    def add_attempt(
        self,
        order,
        *,
        status="approved",
        environment="sandbox",
        total="100.00",
    ):
        self.attempt_counter += 1
        return PaymentAttempt.objects.create(
            order=order,
            user=order.user,
            method="pix",
            operation_id=uuid.uuid4(),
            intent_signature=f"{self.attempt_counter:064x}",
            reference=f"ref-{uuid.uuid4().hex}",
            provider_idempotency_key=f"idem-{uuid.uuid4().hex}",
            status=status,
            base_amount=Decimal(total),
            surcharge_amount=Decimal("0.00"),
            total_amount=Decimal(total),
            installment_amount=Decimal(total),
            installments=1,
            settings_version=0,
            environment=environment,
            credential_fingerprint="b" * 64,
            approved_at=timezone.now() if status == "approved" else None,
        )

    def add_incident(self, order):
        return PaymentIncident.objects.create(
            order=order,
            kind="post_approval_incident",
            detail_code="amount_mismatch",
            status=PaymentIncident.Status.OPEN,
            dedupe_key=f"incident-{uuid.uuid4().hex}",
        )

    def add_shipment(self, order, status, *, volume_index=0, attempt=1):
        return MelhorEnvioShipment.objects.create(
            order=order,
            environment="sandbox",
            attempt=attempt,
            volume_index=volume_index,
            status=status,
            remote_order_id=f"ME-{uuid.uuid4().hex[:12]}",
            cart_price=Decimal("20.00"),
        )

    def at_day(self, day, hour=12):
        return datetime.combine(day, time(hour), tzinfo=SAO_PAULO)

    def test_dashboard_requires_explicit_admin_grant(self):
        self.client.logout()
        self.assertEqual(self.get_dashboard().status_code, 401)
        self.assertEqual(
            self.get_dashboard().json()["code"], "authentication_required"
        )
        plain = self.create_user("plain-dashboard@example.com", verified=True)
        self.client.force_login(plain)
        denied = self.get_dashboard()
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["code"], "admin_access_denied")
        self.client.force_login(self.admin)
        response = self.get_dashboard("?period=today")
        self.assertEqual(response.status_code, 200, response.content)
        self.assert_no_store(response)
        token = self.csrf_token()
        self.assertEqual(
            self.client.post(
                DASHBOARD_URL, HTTP_X_CSRFTOKEN=token
            ).status_code,
            405,
        )

    def test_contract_is_explicit_and_contains_no_personal_data(self):
        day = local_day()
        order = self.make_order(paid_at=self.at_day(day))
        self.add_attempt(order)
        response = self.get_dashboard("?period=today")
        body = response.json()
        self.assertEqual(
            set(body),
            {
                "environment",
                "is_sandbox",
                "financial_scope",
                "generated_at",
                "timezone",
                "period",
                "audience",
                "sales",
                "orders",
                "shipping",
                "pending_classification",
                "financial_review",
            },
        )
        self.assertEqual(body["financial_scope"], "commercial_revenue")
        self.assertEqual(body["timezone"], "America/Sao_Paulo")
        self.assertEqual(
            set(body["period"]), {"key", "start", "end", "days"}
        )
        self.assertEqual(
            set(body["audience"]),
            {"enabled", "visits", "estimated_daily_unique_sum", "series"},
        )
        self.assertEqual(
            set(body["sales"]),
            {
                "reference",
                "paid_orders",
                "revenue",
                "average_ticket",
                "product_subtotal",
                "contracted_shipping",
                "series",
            },
        )
        self.assertEqual(
            set(body["orders"]), {"reference", "statuses"}
        )
        self.assertEqual(
            set(body["orders"]["statuses"]),
            {"awaiting_payment", "paid", "cancelled", "expired"},
        )
        self.assertEqual(
            set(body["shipping"]),
            {
                "reference",
                "stages",
                "posted_or_delivered",
                "awaiting_action_or_shipment",
            },
        )
        self.assertEqual(
            set(body["pending_classification"]), {"paid_orders", "total"}
        )
        self.assertEqual(
            set(body["financial_review"]), {"paid_orders", "total"}
        )
        for key in ("profit", "cost", "costs", "net_cash", "gateway_fees"):
            self.assertNotIn(key, json.dumps(body))
        text = json.dumps(body)
        for forbidden in (
            "buyer-quote@example.com",
            "52998224725",
            "Avenida Paulista",
            "buyer_snapshot",
        ):
            self.assertNotIn(forbidden, text)

    def test_invalid_period_dates_and_range_are_rejected(self):
        bad_period = self.get_dashboard("?period=year")
        self.assertEqual(bad_period.status_code, 400)
        self.assertEqual(bad_period.json()["code"], "validation_error")
        self.assertIn("period", bad_period.json()["fields"])

        missing = self.get_dashboard("?period=custom")
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(
            set(missing.json()["fields"]), {"from", "to"}
        )

        invalid_date = self.get_dashboard(
            "?period=custom&from=2026-02-30&to=2026-03-01"
        )
        self.assertEqual(invalid_date.status_code, 400)
        self.assertIn("from", invalid_date.json()["fields"])

        reversed_range = self.get_dashboard(
            "?period=custom&from=2026-03-02&to=2026-03-01"
        )
        self.assertEqual(reversed_range.status_code, 400)
        self.assertIn("to", reversed_range.json()["fields"])

        too_long = self.get_dashboard(
            "?period=custom&from=2026-01-01&to=2026-07-01"
        )
        self.assertEqual(too_long.status_code, 400)
        self.assertIn("to", too_long.json()["fields"])

    def test_period_buttons_return_inclusive_sao_paulo_ranges(self):
        today = local_day()
        expectations = {
            "today": (today, today),
            "7d": (today - timedelta(days=6), today),
            "30d": (today - timedelta(days=29), today),
        }
        for key, (start, end) in expectations.items():
            with self.subTest(period=key):
                body = self.get_dashboard(f"?period={key}").json()
                self.assertEqual(body["period"]["key"], key)
                self.assertEqual(body["period"]["start"], start.isoformat())
                self.assertEqual(body["period"]["end"], end.isoformat())
                self.assertEqual(
                    body["period"]["days"], (end - start).days + 1
                )
        custom = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-22"
        ).json()
        self.assertEqual(
            custom["period"],
            {
                "key": "custom",
                "start": "2026-12-20",
                "end": "2026-12-22",
                "days": 3,
            },
        )
        self.assertEqual(len(custom["audience"]["series"]), 3)
        self.assertEqual(len(custom["sales"]["series"]), 3)

    def test_day_boundary_is_inclusive_in_america_sao_paulo(self):
        # UTC 02:59:59 is still 23:59:59 in São Paulo on 2026-12-19.
        late_previous_day = datetime.fromisoformat(
            "2026-12-20T02:59:59+00:00"
        )
        start_of_day = datetime.fromisoformat("2026-12-20T03:00:00+00:00")
        first = self.make_order(paid_at=late_previous_day)
        self.add_attempt(first)
        second = self.make_order(paid_at=start_of_day)
        self.add_attempt(second)

        day_19 = self.get_dashboard(
            "?period=custom&from=2026-12-19&to=2026-12-19"
        ).json()
        self.assertEqual(day_19["sales"]["paid_orders"], 1)
        self.assertEqual(day_19["sales"]["series"][0]["date"], "2026-12-19")
        day_20 = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-20"
        ).json()
        self.assertEqual(day_20["sales"]["paid_orders"], 1)
        both = self.get_dashboard(
            "?period=custom&from=2026-12-19&to=2026-12-20"
        ).json()
        self.assertEqual(
            [(row["date"], row["paid_orders"]) for row in both["sales"]["series"]],
            [("2026-12-19", 1), ("2026-12-20", 1)],
        )

    def test_paid_order_with_multiple_attempts_is_counted_once(self):
        day = date(2026, 12, 20)
        first = self.make_order(
            paid_at=self.at_day(day), subtotal="200.00", shipping="30.00"
        )
        self.add_attempt(first, status="declined", total="999.99")
        self.add_attempt(first, status="approved", total="230.00")
        self.add_attempt(first, status="approved", total="500.00")
        self.add_attempt(first, status="uncertain", total="700.00")
        second = self.make_order(
            paid_at=self.at_day(day, 13), subtotal="50.00", shipping="10.00"
        )
        self.add_attempt(second, total="60.00")
        body = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-20"
        ).json()
        self.assertEqual(body["sales"]["paid_orders"], 2)
        self.assertEqual(body["sales"]["revenue"], "290.00")
        self.assertEqual(body["sales"]["average_ticket"], "145.00")
        self.assertEqual(body["sales"]["product_subtotal"], "250.00")
        self.assertEqual(body["sales"]["contracted_shipping"], "40.00")
        self.assertEqual(body["sales"]["series"][0]["revenue"], "290.00")
        self.assertEqual(body["sales"]["series"][0]["paid_orders"], 2)

    def test_uncertain_attempt_is_not_revenue_and_is_pending_classification(self):
        day = date(2026, 12, 20)
        uncertain = self.make_order(
            paid_at=self.at_day(day), subtotal="80.00", shipping="20.00"
        )
        self.add_attempt(uncertain, status="uncertain", total="100.00")
        clean = self.make_order(
            paid_at=self.at_day(day, 13), subtotal="40.00", shipping="10.00"
        )
        self.add_attempt(clean, status="approved", total="50.00")
        body = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-20"
        ).json()
        self.assertEqual(body["sales"]["paid_orders"], 1)
        self.assertEqual(body["sales"]["revenue"], "50.00")
        self.assertEqual(
            body["pending_classification"],
            {"paid_orders": 1, "total": "100.00"},
        )
        self.assertEqual(
            sum(body["shipping"]["stages"].values()), 1
        )

    def test_financial_review_and_open_incident_are_not_revenue(self):
        day = date(2026, 12, 20)
        review = self.make_order(
            paid_at=self.at_day(day),
            subtotal="70.00",
            shipping="10.00",
            payment_review_required=True,
        )
        self.add_attempt(review)
        with_incident = self.make_order(
            paid_at=self.at_day(day, 13), subtotal="60.00", shipping="10.00"
        )
        self.add_attempt(with_incident)
        self.add_incident(with_incident)
        clean = self.make_order(
            paid_at=self.at_day(day, 14), subtotal="40.00", shipping="10.00"
        )
        self.add_attempt(clean)
        body = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-20"
        ).json()
        self.assertEqual(body["sales"]["paid_orders"], 1)
        self.assertEqual(body["sales"]["revenue"], "50.00")
        self.assertEqual(
            body["financial_review"],
            {"paid_orders": 2, "total": "150.00"},
        )
        self.assertEqual(
            body["pending_classification"],
            {"paid_orders": 0, "total": "0.00"},
        )

    def test_sandbox_and_production_are_separated_even_with_copied_database(self):
        day = date(2026, 12, 20)
        sandbox_order = self.make_order(
            paid_at=self.at_day(day), subtotal="100.00", shipping="20.00"
        )
        self.add_attempt(
            sandbox_order, environment="sandbox", total="120.00"
        )
        production_order = self.make_order(
            paid_at=self.at_day(day, 13), subtotal="50.00", shipping="10.00"
        )
        self.add_attempt(
            production_order, environment="production", total="60.00"
        )
        no_origin = self.make_order(
            paid_at=self.at_day(day, 14), subtotal="30.00", shipping="5.00"
        )
        query = "?period=custom&from=2026-12-20&to=2026-12-20"
        with override_settings(SITE_ENVIRONMENT="sandbox"):
            sandbox = self.client.get(DASHBOARD_URL + query).json()
        self.assertEqual(sandbox["environment"], "sandbox")
        self.assertTrue(sandbox["is_sandbox"])
        self.assertEqual(sandbox["sales"]["paid_orders"], 1)
        self.assertEqual(sandbox["sales"]["revenue"], "120.00")
        self.assertEqual(
            sandbox["pending_classification"],
            {"paid_orders": 2, "total": "95.00"},
        )

        with override_settings(SITE_ENVIRONMENT="production", DEBUG=True):
            production = self.client.get(DASHBOARD_URL + query).json()
        self.assertEqual(production["environment"], "production")
        self.assertFalse(production["is_sandbox"])
        self.assertEqual(production["sales"]["paid_orders"], 1)
        self.assertEqual(production["sales"]["revenue"], "60.00")
        self.assertEqual(
            production["pending_classification"],
            {"paid_orders": 2, "total": "155.00"},
        )

    def test_pending_cancelled_and_expired_are_separated_from_revenue(self):
        day = date(2026, 12, 20)
        created = self.at_day(day)
        future = timezone.now() + timedelta(minutes=30)
        past = timezone.now() - timedelta(minutes=30)
        awaiting = self.make_order(
            status="awaiting_payment",
            created_at=created,
            reservation_expires_at=future,
        )
        effective_expired = self.make_order(
            status="awaiting_payment",
            created_at=created,
            reservation_expires_at=past,
        )
        extended = self.make_order(
            status="awaiting_payment",
            created_at=created,
            reservation_expires_at=past,
        )
        Order.objects.filter(pk=extended.pk).update(
            payment_hold_until=future
        )
        expired = self.make_order(status="expired", created_at=created)
        cancelled = self.make_order(status="cancelled", created_at=created)
        paid = self.make_order(
            status="paid", created_at=created, paid_at=created
        )
        self.add_attempt(paid)
        body = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-20"
        ).json()
        self.assertEqual(
            body["orders"]["statuses"],
            {
                "awaiting_payment": 2,
                "paid": 1,
                "cancelled": 1,
                "expired": 2,
            },
        )
        self.assertEqual(body["sales"]["paid_orders"], 1)
        self.assertEqual(body["sales"]["revenue"], "120.00")
        self.assertEqual(body["financial_review"]["paid_orders"], 0)
        for order in (awaiting, effective_expired, extended, expired, cancelled):
            self.assertIsNotNone(order.pk)

    def test_shipping_uses_persisted_progress_and_keeps_paid_distinct_from_sent(self):
        day = date(2026, 12, 20)
        not_started = self.make_order(paid_at=self.at_day(day))
        self.add_attempt(not_started)
        label = self.make_order(paid_at=self.at_day(day, 13))
        self.add_attempt(label)
        self.add_shipment(label, "generated")
        posted = self.make_order(paid_at=self.at_day(day, 14))
        self.add_attempt(posted)
        self.add_shipment(posted, "posted")
        delivered = self.make_order(paid_at=self.at_day(day, 15))
        self.add_attempt(delivered)
        self.add_shipment(delivered, "delivered")
        body = self.get_dashboard(
            "?period=custom&from=2026-12-20&to=2026-12-20"
        ).json()
        stages = body["shipping"]["stages"]
        self.assertEqual(stages["not_started"], 1)
        self.assertEqual(stages["label_generated"], 1)
        self.assertEqual(stages["posted"], 1)
        self.assertEqual(stages["delivered"], 1)
        self.assertEqual(sum(stages.values()), 4)
        self.assertEqual(body["shipping"]["posted_or_delivered"], 2)
        self.assertEqual(body["shipping"]["awaiting_action_or_shipment"], 2)
        self.assertEqual(body["sales"]["paid_orders"], 4)

    def test_audience_daily_unique_is_sum_of_days_with_zero_fill(self):
        with override_settings(AUDIENCE_TRACKING_ENABLED=True):
            DailyAudience.objects.create(
                day=date(2026, 12, 20), visits=5, estimated_daily_unique_visitors=3
            )
            DailyAudience.objects.create(
                day=date(2026, 12, 22), visits=10, estimated_daily_unique_visitors=8
            )
            body = self.get_dashboard(
                "?period=custom&from=2026-12-20&to=2026-12-22"
            ).json()
        self.assertTrue(body["audience"]["enabled"])
        self.assertEqual(body["audience"]["visits"], 15)
        self.assertEqual(body["audience"]["estimated_daily_unique_sum"], 11)
        self.assertEqual(
            body["audience"]["series"],
            [
                {
                    "date": "2026-12-20",
                    "visits": 5,
                    "estimated_daily_unique": 3,
                },
                {
                    "date": "2026-12-21",
                    "visits": 0,
                    "estimated_daily_unique": 0,
                },
                {
                    "date": "2026-12-22",
                    "visits": 10,
                    "estimated_daily_unique": 8,
                },
            ],
        )

    def test_query_count_does_not_grow_with_number_of_orders(self):
        day = date(2026, 12, 20)
        order = self.make_order(paid_at=self.at_day(day))
        self.add_attempt(order)
        query = "?period=custom&from=2026-12-20&to=2026-12-20"
        with CaptureQueriesContext(connection) as baseline:
            response = self.client.get(DASHBOARD_URL + query)
            self.assertEqual(response.status_code, 200)
        for index in range(1, 6):
            extra = self.make_order(paid_at=self.at_day(day, 12 + index))
            self.add_attempt(extra)
            self.add_shipment(extra, "generated")
        with CaptureQueriesContext(connection) as with_more_orders:
            response = self.client.get(DASHBOARD_URL + query)
            self.assertEqual(response.status_code, 200)
        self.assertEqual(len(baseline), len(with_more_orders))
