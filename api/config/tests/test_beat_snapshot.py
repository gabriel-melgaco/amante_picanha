import json
import os
import tempfile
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
            self.assertEqual(
                json.loads(target.read_text())["pid"], 77
            )
            self.assertEqual(
                [path.name for path in Path(tmp).iterdir()],
                ["effective.json"],
            )
