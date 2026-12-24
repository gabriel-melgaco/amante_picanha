import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from celery.schedules import crontab, maybe_schedule, schedule as interval_schedule

logger = logging.getLogger(__name__)

DEFAULT_SNAPSHOT_PATH = "/tmp/celerybeat-effective-schedule.json"
# DatabaseScheduler loops at least every 5s; 60s tolerates transient pauses
# while rejecting a hung beat that stopped writing fresh ticks.
SNAPSHOT_MAX_AGE_SECONDS = 60
SNAPSHOT_FUTURE_TOLERANCE_SECONDS = 5


def snapshot_path():
    return Path(
        os.environ.get("CELERY_BEAT_SCHEDULE_SNAPSHOT_FILE")
        or DEFAULT_SNAPSHOT_PATH
    )


def snapshot_max_age_seconds():
    try:
        value = int(
            os.environ.get(
                "CELERY_BEAT_SNAPSHOT_MAX_AGE_SECONDS",
                str(SNAPSHOT_MAX_AGE_SECONDS),
            )
        )
    except (TypeError, ValueError):
        value = SNAPSHOT_MAX_AGE_SECONDS
    return max(5, min(3600, value))


def process_start_ticks(pid=None):
    resolved_pid = os.getpid() if pid is None else int(pid)
    try:
        with open(
            f"/proc/{resolved_pid}/stat", "r", encoding="utf-8"
        ) as handle:
            content = handle.read()
    except (OSError, ValueError):
        return None
    close_index = content.rfind(")")
    if close_index < 0:
        return None
    fields = content[close_index + 2 :].split()
    if len(fields) < 20:
        return None
    try:
        return int(fields[19])
    except (TypeError, ValueError):
        return None


def _process_started_at(pid, start_ticks=None):
    ticks = process_start_ticks(pid) if start_ticks is None else start_ticks
    if ticks is None:
        return None
    try:
        with open("/proc/stat", "r", encoding="utf-8") as handle:
            boot_time = None
            for line in handle:
                if line.startswith("btime "):
                    boot_time = int(line.split()[1])
                    break
        clock_ticks = os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError):
        return None
    if boot_time is None or clock_ticks <= 0:
        return None
    return datetime.fromtimestamp(
        boot_time + int(ticks) / clock_ticks, tz=timezone.utc
    )


def parse_snapshot_timestamp(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 64
        or value != value.strip()
    ):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def validate_beat_snapshot(
    snapshot,
    *,
    pid,
    now=None,
    max_age_seconds=None,
    live_start_ticks=None,
    live_started_at=None,
):
    result = {
        "timestamp_ok": False,
        "fresh": False,
        "process_ok": False,
        "started_ok": False,
        "age_seconds": None,
    }
    if not isinstance(snapshot, dict):
        return result
    updated_at = parse_snapshot_timestamp(snapshot.get("updated_at"))
    if updated_at is not None:
        result["timestamp_ok"] = True
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            current = current.replace(tzinfo=timezone.utc)
        age_seconds = (current - updated_at).total_seconds()
        result["age_seconds"] = age_seconds
        limit = (
            snapshot_max_age_seconds()
            if max_age_seconds is None
            else max(0.0, float(max_age_seconds))
        )
        result["fresh"] = (
            -SNAPSHOT_FUTURE_TOLERANCE_SECONDS
            <= age_seconds
            <= limit
        )

    try:
        expected_pid = int(pid)
    except (TypeError, ValueError):
        expected_pid = None
    snapshot_pid = snapshot.get("pid")
    snapshot_ticks = snapshot.get("process_start_ticks")
    if live_start_ticks is None and expected_pid is not None:
        live_start_ticks = process_start_ticks(expected_pid)
    result["process_ok"] = bool(
        expected_pid is not None
        and isinstance(snapshot_pid, int)
        and not isinstance(snapshot_pid, bool)
        and snapshot_pid == expected_pid
        and isinstance(snapshot_ticks, int)
        and not isinstance(snapshot_ticks, bool)
        and live_start_ticks is not None
        and snapshot_ticks == int(live_start_ticks)
    )

    if (
        live_started_at is None
        and expected_pid is not None
        and live_start_ticks is not None
    ):
        live_started_at = _process_started_at(
            expected_pid, live_start_ticks
        )
    if live_started_at is not None and updated_at is not None:
        if (
            live_started_at.tzinfo is None
            or live_started_at.utcoffset() is None
        ):
            live_started_at = live_started_at.replace(tzinfo=timezone.utc)
        result["started_ok"] = updated_at >= (
            live_started_at - timedelta(seconds=1)
        )
    return result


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
    start_ticks=None,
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
    resolved_pid = os.getpid() if pid is None else int(pid)
    if start_ticks is None:
        start_ticks = process_start_ticks(resolved_pid)
    timestamp = now or datetime.now(timezone.utc)
    return {
        "version": 1,
        "pid": resolved_pid,
        "process_start_ticks": (
            int(start_ticks) if start_ticks is not None else None
        ),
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
    start_ticks=None,
):
    target = Path(path) if path is not None else snapshot_path()
    payload = build_beat_snapshot(
        scheduler, pid=pid, now=now, start_ticks=start_ticks
    )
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
