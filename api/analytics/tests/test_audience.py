import json
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import patch

from django.test import override_settings

from accounts.tests.utils import APITestCase

from analytics.audience import (
    client_ip,
    is_public_referer,
    local_day,
    prune_audience_data,
    visitor_digest,
)
from analytics.models import DailyAudience, DailyVisitor

VISIT_URL = "/api/audience/visit/"
CONFIG_URL = "/api/audience/config/"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"


@override_settings(
    AUDIENCE_TRACKING_ENABLED=True,
    AUDIENCE_HMAC_SECRET="audience-test-secret",
    AUDIENCE_SESSION_INACTIVITY_MINUTES=30,
    AUDIENCE_VISITOR_RETENTION_HOURS=48,
    AUDIENCE_AGGREGATE_RETENTION_DAYS=180,
    AUDIENCE_RATE_LIMIT_PER_MINUTE=30,
    AUDIENCE_TRUSTED_PROXY_COUNT=0,
    AUDIENCE_INTERNAL_IPS=[],
)
class AudienceTrackingAPITests(APITestCase):
    def post_visit(
        self,
        *,
        referer="http://testserver/",
        user_agent=UA,
        remote_addr="198.51.100.10",
        extra_headers=None,
        data=None,
        content_type=None,
    ):
        kwargs = {
            "HTTP_REFERER": referer,
            "HTTP_USER_AGENT": user_agent,
            "REMOTE_ADDR": remote_addr,
        }
        for key, value in (extra_headers or {}).items():
            kwargs[f"HTTP_{key}"] = value
        if data is not None:
            kwargs["data"] = data
        if content_type:
            kwargs["content_type"] = content_type
        return self.client.post(VISIT_URL, **kwargs)

    def at(self, moment):
        return patch("analytics.views.timezone.now", return_value=moment)

    def test_collection_is_disabled_by_default_and_config_reports_it(self):
        with override_settings(AUDIENCE_TRACKING_ENABLED=False):
            config = self.client.get(CONFIG_URL)
            self.assertEqual(config.status_code, 200)
            self.assertFalse(config.json()["enabled"])
            self.post_visit()
            self.assertEqual(DailyAudience.objects.count(), 0)
            self.assertEqual(DailyVisitor.objects.count(), 0)

    def test_public_visit_records_once_and_config_flag(self):
        config = self.client.get(CONFIG_URL)
        self.assertEqual(config.status_code, 200)
        self.assertTrue(config.json()["enabled"])
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        with self.at(now):
            response = self.post_visit()
        self.assertEqual(response.status_code, 204)
        self.assertIsNone(response.get("Set-Cookie"))
        audience = DailyAudience.objects.get(day=local_day(now))
        self.assertEqual(audience.visits, 1)
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)
        self.assertEqual(DailyVisitor.objects.count(), 1)
        # The response body must not expose identifiers, and the DB stores
        # only an HMAC digest, never IP/User-Agent.
        visitor = DailyVisitor.objects.get()
        self.assertRegex(visitor.digest, r"^[0-9a-f]{64}$")
        self.assertNotIn("198.51.100.10", visitor.digest)
        stored_fields = {
            field.name for field in DailyVisitor._meta.get_fields()
        }
        self.assertEqual(
            stored_fields,
            {"id", "day", "digest", "last_seen_at", "created_at"},
        )

    def test_spa_route_changes_and_reloads_within_window_do_not_inflate_visits(self):
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        with self.at(now):
            self.post_visit(referer="http://testserver/")
            self.post_visit(referer="http://testserver/produto/faca-chef")
            self.post_visit(referer="http://testserver/")
        audience = DailyAudience.objects.get(day=local_day(now))
        self.assertEqual(audience.visits, 1)
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)

    def test_inactivity_window_starts_a_new_visit_but_not_a_new_daily_unique(self):
        start = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        with self.at(start):
            self.post_visit()
        with self.at(start + timedelta(minutes=29)):
            self.post_visit()
        audience = DailyAudience.objects.get(day=local_day(start))
        self.assertEqual(audience.visits, 1)
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)
        # Inactivity is measured from the last activity (15:29), not the
        # session start; 15:59 is exactly 30 minutes later.
        with self.at(start + timedelta(minutes=59)):
            self.post_visit()
        audience.refresh_from_db()
        self.assertEqual(audience.visits, 2)
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)

    def test_session_continues_across_midnight_and_hmac_rotates_daily(self):
        before_midnight = datetime(2026, 12, 28, 2, 50, tzinfo=dt_timezone.utc)
        after_midnight = datetime(2026, 12, 28, 3, 10, tzinfo=dt_timezone.utc)
        with self.at(before_midnight):
            self.post_visit()
        with self.at(after_midnight):
            self.post_visit()
        first = DailyVisitor.objects.filter(day="2026-12-27").get()
        second = DailyVisitor.objects.filter(day="2026-12-28").get()
        self.assertNotEqual(first.digest, second.digest)
        self.assertEqual(
            first.digest,
            visitor_digest("198.51.100.10", local_day(before_midnight)),
        )
        # The 00:10 session is within 30 minutes of 23:50, so no second visit.
        total_visits = sum(DailyAudience.objects.values_list("visits", flat=True))
        self.assertEqual(total_visits, 1)
        self.assertEqual(
            DailyAudience.objects.get(day="2026-12-27").estimated_daily_unique_visitors,
            1,
        )
        self.assertEqual(
            DailyAudience.objects.get(day="2026-12-28").estimated_daily_unique_visitors,
            1,
        )

    def test_different_days_rotate_digest_and_count_a_new_day(self):
        day1 = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        day2 = datetime(2026, 12, 28, 15, 0, tzinfo=dt_timezone.utc)
        with self.at(day1):
            self.post_visit()
        with self.at(day2):
            self.post_visit()
        days = list(DailyAudience.objects.order_by("day"))
        self.assertEqual([item.day.isoformat() for item in days], ["2026-12-27", "2026-12-28"])
        self.assertEqual([item.visits for item in days], [1, 1])
        self.assertEqual(
            [item.estimated_daily_unique_visitors for item in days], [1, 1]
        )
        digests = list(DailyVisitor.objects.order_by("day").values_list("digest", flat=True))
        self.assertEqual(len(set(digests)), 2)

    def test_only_public_storefront_pages_are_accepted(self):
        accepted = ("http://testserver/", "http://testserver/produto/faca-chef/")
        rejected = (
            "http://testserver/management",
            "http://testserver/management/orders",
            "http://testserver/account/login",
            "http://testserver/checkout",
            "http://testserver/api/listings/",
            "http://testserver/api/management/orders/",
            "http://testserver/assets/app.js",
            "http://testserver/static/logo.png",
            "http://testserver/healthz",
            "http://testserver/admin/",
            "https://evil.example/",
            "http://user:pass@testserver/",
            "",
        )
        for index, referer in enumerate(accepted + rejected):
            with self.subTest(referer=referer):
                now = datetime(2026, 12, 27, 15, index, tzinfo=dt_timezone.utc)
                with self.at(now), override_settings(
                    AUDIENCE_RATE_LIMIT_PER_MINUTE=100
                ):
                    response = self.post_visit(referer=referer)
                self.assertEqual(response.status_code, 204)
        # Accepted paths exist; all rejected paths did not create days.
        self.assertEqual(
            list(DailyAudience.objects.values_list("day", flat=True)),
            [local_day(datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc))],
        )
        request = type("Request", (), {
            "META": {"HTTP_REFERER": "http://testserver/management"},
            "get_host": lambda self: "testserver",
        })()
        self.assertFalse(is_public_referer(request))

    def test_bots_and_missing_user_agent_are_ignored(self):
        for user_agent in (
            "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
            "curl/8.5.0",
            "python-requests/2.32.0",
            "Mozilla/5.0 HeadlessChrome/120",
            "",
        ):
            with self.subTest(user_agent=user_agent):
                self.post_visit(user_agent=user_agent)
        self.assertEqual(DailyAudience.objects.count(), 0)
        self.assertEqual(DailyVisitor.objects.count(), 0)

    def test_admin_and_internal_traffic_are_ignored(self):
        admin = self.create_user("admin-audience@example.com", verified=True)
        self.grant_admin(admin)
        self.client.force_login(admin)
        self.post_visit()
        self.assertEqual(DailyAudience.objects.count(), 0)
        self.client.logout()

        with override_settings(AUDIENCE_INTERNAL_IPS=["203.0.113.0/24"]):
            self.post_visit(remote_addr="203.0.113.9")
        self.assertEqual(DailyAudience.objects.count(), 0)

    def test_trusted_proxy_header_is_ignored_unless_configured(self):
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        with override_settings(AUDIENCE_TRUSTED_PROXY_COUNT=0), self.at(now):
            self.post_visit(
                remote_addr="198.51.100.10",
                extra_headers={"X_FORWARDED_FOR": "203.0.113.1"},
            )
            self.post_visit(
                remote_addr="198.51.100.10",
                extra_headers={"X_FORWARDED_FOR": "203.0.113.2"},
            )
        audience = DailyAudience.objects.get(day=local_day(now))
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)

        DailyAudience.objects.all().delete()
        DailyVisitor.objects.all().delete()
        with override_settings(AUDIENCE_TRUSTED_PROXY_COUNT=1), self.at(now):
            self.post_visit(
                remote_addr="10.0.0.1",
                extra_headers={"X_FORWARDED_FOR": "203.0.113.1, 198.51.100.20"},
            )
            self.post_visit(
                remote_addr="10.0.0.1",
                extra_headers={"X_FORWARDED_FOR": "203.0.113.2, 198.51.100.21"},
            )
        audience = DailyAudience.objects.get(day=local_day(now))
        self.assertEqual(audience.estimated_daily_unique_visitors, 2)

        fake = type("Request", (), {
            "META": {
                "REMOTE_ADDR": "10.0.0.1",
                "HTTP_X_FORWARDED_FOR": "203.0.113.1, 198.51.100.20",
            }
        })()
        with override_settings(AUDIENCE_TRUSTED_PROXY_COUNT=1):
            self.assertEqual(client_ip(fake), "198.51.100.20")
        with override_settings(AUDIENCE_TRUSTED_PROXY_COUNT=2):
            self.assertEqual(client_ip(fake), "203.0.113.1")
        with override_settings(AUDIENCE_TRUSTED_PROXY_COUNT=3):
            self.assertIsNone(client_ip(fake))

    def test_rate_limit_returns_429_and_does_not_inflate_counts(self):
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        with override_settings(AUDIENCE_RATE_LIMIT_PER_MINUTE=2), self.at(now):
            self.assertEqual(self.post_visit().status_code, 204)
            self.assertEqual(self.post_visit().status_code, 204)
            limited = self.post_visit()
            self.assertEqual(limited.status_code, 429)
            self.assertEqual(limited["Retry-After"], "60")
        audience = DailyAudience.objects.get(day=local_day(now))
        self.assertEqual(audience.visits, 1)
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)

    def test_browser_supplied_counts_are_ignored(self):
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        payload = json.dumps({"visits": 999, "count": 999, "unique": 500})
        with self.at(now):
            response = self.post_visit(
                data=payload,
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 204)
        audience = DailyAudience.objects.get(day=local_day(now))
        self.assertEqual(audience.visits, 1)
        self.assertEqual(audience.estimated_daily_unique_visitors, 1)

    def test_retention_prunes_old_identifiers_and_aggregates(self):
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        old_day = local_day(now) - timedelta(days=200)
        kept_day = local_day(now) - timedelta(days=179)
        DailyAudience.objects.create(
            day=old_day, visits=1, estimated_daily_unique_visitors=1
        )
        DailyAudience.objects.create(
            day=kept_day, visits=1, estimated_daily_unique_visitors=1
        )
        old_visitor = DailyVisitor.objects.create(
            day=local_day(now),
            digest="a" * 64,
            last_seen_at=now - timedelta(hours=49),
        )
        kept_visitor = DailyVisitor.objects.create(
            day=local_day(now),
            digest="b" * 64,
            last_seen_at=now - timedelta(hours=47),
        )
        prune_audience_data(now=now)
        self.assertFalse(DailyAudience.objects.filter(pk=old_day).exists())
        self.assertTrue(DailyAudience.objects.filter(pk=kept_day).exists())
        self.assertFalse(DailyVisitor.objects.filter(pk=old_visitor.pk).exists())
        self.assertTrue(DailyVisitor.objects.filter(pk=kept_visitor.pk).exists())

    def test_hmac_secret_change_rotates_digest_without_persisting_secret(self):
        now = datetime(2026, 12, 27, 15, 0, tzinfo=dt_timezone.utc)
        day = local_day(now)
        with override_settings(AUDIENCE_HMAC_SECRET="secret-one"):
            first = visitor_digest("198.51.100.10", day)
            with self.at(now):
                self.post_visit()
        with override_settings(AUDIENCE_HMAC_SECRET="secret-two"):
            second = visitor_digest("198.51.100.10", day)
        self.assertNotEqual(first, second)
        stored = DailyVisitor.objects.get()
        self.assertEqual(stored.digest, first)
        self.assertNotIn("secret-one", stored.digest)
        self.assertNotIn("198.51.100.10", stored.digest)

    def test_get_visit_is_not_allowed_and_no_tracking_on_other_methods(self):
        self.assertEqual(self.client.get(VISIT_URL).status_code, 405)
        self.assertEqual(self.client.get(CONFIG_URL).status_code, 200)
