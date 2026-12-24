import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from celery.schedules import crontab, schedule
from django.test import SimpleTestCase

from config.beat_snapshot import (
    attach_beat_snapshot_observer,
    build_beat_snapshot,
    schedule_to_data,
    snapshot_path,
    validate_beat_snapshot,
    write_beat_snapshot,
)


def entry(name, task, entry_schedule, *, enabled=True, args=(), kwargs=None):
    return SimpleNamespace(
        name=name,
        task=task,
        schedule=entry_schedule,
        args=tuple(args),
        kwargs=dict(kwargs or {}),
        total_run_count=3,
        last_run_at=None,
        model=SimpleNamespace(enabled=enabled),
    )


class BeatSnapshotTests(SimpleTestCase):
    def test_schedule_to_data_normalizes_interval_and_crontab(self):
        self.assertEqual(
            schedule_to_data(schedule(run_every=60)),
            {"type": "interval", "seconds": 60.0},
        )
        self.assertEqual(
            schedule_to_data(crontab(minute=30, hour=4)),
            {
                "type": "crontab",
                "minute": [30],
                "hour": [4],
                "day_of_week": list(range(0, 7)),
                "day_of_month": list(range(1, 32)),
                "month_of_year": list(range(1, 13)),
            },
        )
        self.assertIsNone(schedule_to_data(None))

    def test_snapshot_only_exposes_payment_entries_and_identity(self):
        scheduler = SimpleNamespace(
            _schedule={
                "payments_reconcile_pending": entry(
                    "payments_reconcile_pending",
                    "payments.tasks.reconcile_pending_payments",
                    schedule(run_every=60),
                ),
                "payments_disabled": entry(
                    "payments_disabled",
                    "payments.tasks.cleanup_payment_webhook_events",
                    crontab(minute=30, hour=4),
                    enabled=False,
                ),
                "other": entry(
                    "other",
                    "shipping.tasks.refresh_melhor_envio_token",
                    crontab(minute=0, hour=6),
                ),
            }
        )
        # Qualify as the real class path used by the running scheduler.
        snapshot = build_beat_snapshot(
            scheduler,
            scheduler_class="django_celery_beat.schedulers:DatabaseScheduler",
            pid=123,
        )
        self.assertEqual(snapshot["version"], 1)
        self.assertEqual(snapshot["pid"], 123)
        self.assertEqual(
            snapshot["scheduler"],
            "django_celery_beat.schedulers:DatabaseScheduler",
        )
        self.assertEqual(
            set(snapshot["entries"]),
            {"payments_reconcile_pending", "payments_disabled"},
        )
        reconcile = snapshot["entries"]["payments_reconcile_pending"]
        self.assertEqual(
            reconcile["task"], "payments.tasks.reconcile_pending_payments"
        )
        self.assertTrue(reconcile["enabled"])
        self.assertEqual(
            reconcile["schedule"], {"type": "interval", "seconds": 60.0}
        )
        self.assertEqual(reconcile["args"], [])
        self.assertEqual(reconcile["kwargs"], {})
        disabled = snapshot["entries"]["payments_disabled"]
        self.assertFalse(disabled["enabled"])
        self.assertNotIn("provider_token", json.dumps(snapshot))

    def test_attach_observer_writes_effective_schedule_after_each_tick(self):
        scheduler = SimpleNamespace(
            _schedule={},
            tick_count=0,
            tick=lambda: setattr(
                SimpleNamespace(), "x", 1
            ),
        )

        def tick():
            scheduler.tick_count += 1
            if scheduler.tick_count == 1:
                scheduler._schedule = {}
            else:
                scheduler._schedule = {
                    "payments_reconcile_pending": entry(
                        "payments_reconcile_pending",
                        "payments.tasks.reconcile_pending_payments",
                        schedule(run_every=60),
                    )
                }
            return 1

        scheduler.tick = tick
        service = SimpleNamespace(scheduler=scheduler)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "schedule.json"
            with patch.dict(
                os.environ,
                {"CELERY_BEAT_SCHEDULE_SNAPSHOT_FILE": str(target)},
            ):
                self.assertEqual(snapshot_path(), target)
                attached = attach_beat_snapshot_observer(service)
                self.assertIs(attached, scheduler)
                first = json.loads(target.read_text())
                self.assertEqual(first["entries"], {})
                self.assertEqual(scheduler.tick(), 1)
                self.assertEqual(scheduler.tick(), 1)
                second = json.loads(target.read_text())
                self.assertIn(
                    "payments_reconcile_pending", second["entries"]
                )
                self.assertEqual(second["scheduler"].split(":")[-1], "SimpleNamespace")

    def test_write_snapshot_uses_atomic_private_file(self):
        scheduler = SimpleNamespace(_schedule={})
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "effective.json"
            write_beat_snapshot(scheduler, path=target, pid=77)
            self.assertTrue(target.is_file())
            payload = json.loads(target.read_text())
            self.assertEqual(payload["pid"], 77)
            self.assertIsInstance(payload["updated_at"], str)
            self.assertEqual(
                [path.name for path in Path(tmp).iterdir()],
                ["effective.json"],
            )

    def test_build_snapshot_includes_process_start_identity(self):
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        snapshot = build_beat_snapshot(
            SimpleNamespace(_schedule={}),
            pid=4321,
            now=now,
            start_ticks=98765,
        )
        self.assertEqual(snapshot["updated_at"], now.isoformat())
        self.assertEqual(snapshot["pid"], 4321)
        self.assertEqual(snapshot["process_start_ticks"], 98765)

    def test_validate_snapshot_rejects_missing_or_invalid_timestamp(self):
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        started = now - timedelta(minutes=5)
        base = {
            "pid": 42,
            "process_start_ticks": 1000,
            "updated_at": (now - timedelta(seconds=5)).isoformat(),
        }
        healthy = validate_beat_snapshot(
            base,
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertTrue(healthy["timestamp_ok"])
        self.assertTrue(healthy["fresh"])
        self.assertTrue(healthy["process_ok"])
        self.assertTrue(healthy["started_ok"])
        self.assertAlmostEqual(healthy["age_seconds"], 5.0)

        for invalid in (None, "", "not-a-timestamp", "2026-01-01T12:00:00"):
            with self.subTest(updated_at=invalid):
                result = validate_beat_snapshot(
                    {**base, "updated_at": invalid},
                    pid=42,
                    now=now,
                    max_age_seconds=60,
                    live_start_ticks=1000,
                    live_started_at=started,
                )
                self.assertFalse(result["timestamp_ok"])
                self.assertFalse(result["fresh"])
                self.assertFalse(result["started_ok"])
                self.assertTrue(result["process_ok"])
                self.assertIsNone(result["age_seconds"])

    def test_validate_snapshot_rejects_stale_future_and_process_mismatches(self):
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        started = now - timedelta(minutes=5)
        base = {
            "pid": 42,
            "process_start_ticks": 1000,
            "updated_at": (now - timedelta(seconds=5)).isoformat(),
        }
        stale = validate_beat_snapshot(
            {**base, "updated_at": (now - timedelta(seconds=61)).isoformat()},
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertTrue(stale["timestamp_ok"])
        self.assertFalse(stale["fresh"])
        self.assertTrue(stale["process_ok"])

        future = validate_beat_snapshot(
            {**base, "updated_at": (now + timedelta(seconds=10)).isoformat()},
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertTrue(future["timestamp_ok"])
        self.assertFalse(future["fresh"])

        other_process = validate_beat_snapshot(
            base,
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=7777,
            live_started_at=started,
        )
        self.assertFalse(other_process["process_ok"])

        new_process_old_snapshot = validate_beat_snapshot(
            {
                **base,
                "updated_at": (now - timedelta(minutes=4)).isoformat(),
            },
            pid=42,
            now=now,
            max_age_seconds=300,
            live_start_ticks=1000,
            live_started_at=now - timedelta(minutes=2),
        )
        self.assertTrue(new_process_old_snapshot["timestamp_ok"])
        self.assertTrue(new_process_old_snapshot["fresh"])
        self.assertTrue(new_process_old_snapshot["process_ok"])
        self.assertFalse(new_process_old_snapshot["started_ok"])

        wrong_snapshot_pid = validate_beat_snapshot(
            {**base, "pid": 99},
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertFalse(wrong_snapshot_pid["process_ok"])
