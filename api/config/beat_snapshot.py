import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from celery.schedules import crontab, maybe_schedule, schedule as interval_schedule

logger = logging.getLogger(__name__)

DEFAULT_SNAPSHOT_PATH = "/tmp/celerybeat-effective-schedule.json"


def snapshot_path():
    return Path(
        os.environ.get("CELERY_BEAT_SCHEDULE_SNAPSHOT_FILE")
        or DEFAULT_SNAPSHOT_PATH
    )


def schedule_to_data(value):
    if value is None:
        return None
    value = maybe_schedule(value)
    if isinstance(value, crontab):
        return {
            "type": "crontab",
            "minute": sorted(value.minute),
            "hour": sorted(value.hour),
            "day_of_week": sorted(value.day_of_week),
            "day_of_month": sorted(value.day_of_month),
            "month_of_year": sorted(value.month_of_year),
        }
    if isinstance(value, interval_schedule):
        return {
            "type": "interval",
            "seconds": value.run_every.total_seconds(),
        }
    return {
        "type": type(value).__name__,
        "repr": repr(value)[:200],
    }


def _entry_data(entry):
    model = getattr(entry, "model", None)
    last_run_at = getattr(entry, "last_run_at", None)
    return {
        "name": str(getattr(entry, "name", "")),
        "task": str(getattr(entry, "task", "")),
        "enabled": bool(getattr(model, "enabled", True)),
        "schedule": schedule_to_data(getattr(entry, "schedule", None)),
        "args": list(getattr(entry, "args", ()) or ()),
        "kwargs": dict(getattr(entry, "kwargs", {}) or {}),
        "total_run_count": int(getattr(entry, "total_run_count", 0) or 0),
        "last_run_at": (
            last_run_at.isoformat()
            if hasattr(last_run_at, "isoformat")
            else None
        ),
    }


def build_beat_snapshot(
    scheduler,
    *,
    scheduler_class=None,
    pid=None,
    now=None,
):
    schedule = getattr(scheduler, "_schedule", None)
    if schedule is None:
        schedule = getattr(scheduler, "schedule", {}) or {}
    entries = {}
    for name, entry in sorted(dict(schedule).items()):
        try:
            data = _entry_data(entry)
        except Exception:
            logger.warning(
                "cannot serialize beat schedule entry %r", name,
                exc_info=False,
            )
            continue
        if not data["task"].startswith("payments.tasks."):
            continue
        entries[str(name)] = data
    if scheduler_class is None:
        scheduler_class = (
            f"{type(scheduler).__module__}:{type(scheduler).__qualname__}"
        )
    timestamp = now or datetime.now(timezone.utc)
    return {
        "version": 1,
        "pid": os.getpid() if pid is None else int(pid),
        "scheduler": scheduler_class,
        "updated_at": timestamp.isoformat(),
        "entries": entries,
    }


def write_beat_snapshot(
    scheduler,
    *,
    path=None,
    pid=None,
    now=None,
):
    target = Path(path) if path is not None else snapshot_path()
    payload = build_beat_snapshot(scheduler, pid=pid, now=now)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(
        f"{target.name}.{os.getpid()}.tmp"
    )
    serialized = json.dumps(payload, sort_keys=True) + "\n"
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            0o600,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(serialized)
        os.replace(temporary, target)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return payload


def attach_beat_snapshot_observer(service, *, path=None):
    scheduler = getattr(service, "scheduler", None)
    if scheduler is None:
        return None
    if getattr(scheduler, "_beat_snapshot_observer_attached", False):
        return scheduler
    original_tick = scheduler.tick

    def observed_tick(*args, **kwargs):
        result = original_tick(*args, **kwargs)
        try:
            write_beat_snapshot(scheduler, path=path)
        except Exception:
            logger.warning(
                "cannot write beat schedule snapshot", exc_info=False
            )
        return result

    scheduler.tick = observed_tick
    scheduler._beat_snapshot_observer_attached = True
    try:
        write_beat_snapshot(scheduler, path=path)
    except Exception:
        logger.warning("cannot write initial beat schedule snapshot", exc_info=False)
    return scheduler
