#!/usr/bin/env python3
"""Release one verified revision to the existing Compose project.

The operational checkout is never modified: Docker builds from the runner's
exact checkout and every Compose command is pinned to the project name and
the operational env file. PostgreSQL is backed up before an explicit
migration; the API must answer HTTP before the web container is recreated so
nginx resolves the new API address.
"""

from __future__ import annotations

import fcntl
import hashlib
import inspect
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO, Callable, Mapping, Sequence

IMAGE_REPOS = {
    "api": "amante-picanha-api",
    "web": "amante-picanha-web",
}
RUNTIME_SERVICES = {
    "api": "api",
    "web": "web",
    "celery-worker": "api",
    "celery-beat": "api",
}
PUBLISH_ORDER = ("api", "celery-worker", "celery-beat", "web")
ROLLBACK_ORDER = tuple(reversed(PUBLISH_ORDER))
PAYMENT_WORKER_TASKS = (
    "payments.tasks.process_payment_webhook_event",
    "payments.tasks.reconcile_pending_payments",
    "payments.tasks.cleanup_payment_webhook_events",
)
PAYMENT_BEAT_TASKS = (
    "payments.tasks.reconcile_pending_payments",
    "payments.tasks.cleanup_payment_webhook_events",
)
PAYMENT_BEAT_SCHEDULES = {
    "payments_reconcile_pending": {
        "task": "payments.tasks.reconcile_pending_payments",
        "schedule": {"type": "interval", "seconds": 60.0},
        "args": [],
        "kwargs": {},
    },
    "payments_cleanup_webhooks": {
        "task": "payments.tasks.cleanup_payment_webhook_events",
        "schedule": {
            "type": "crontab",
            "minute": [30],
            "hour": [4],
            "day_of_week": list(range(0, 7)),
            "day_of_month": list(range(1, 32)),
            "month_of_year": list(range(1, 13)),
        },
        "args": [],
        "kwargs": {},
    },
}
BUILD_ATTEMPTS = 3
CLIENTS_MIGRATIONS = (
    "0001_initial",
    "0002_structured_audit_reason",
    "0003_identity_and_audit_guards",
)

DJANGO_BOOTSTRAP = (
    "import os; "
    "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
    "import django; django.setup(); "
)

PROBE = r"""
import json
import sys
import urllib.error
import urllib.request

url = sys.argv[1]
request = urllib.request.Request(
    url,
    headers={"Accept": "application/json", "Host": "PUBLIC_HOST"},
)
try:
    response = urllib.request.urlopen(request, timeout=5)
    status = response.status
    content_type = response.headers.get_content_type()
    body = response.read(65536)
except urllib.error.HTTPError as exc:
    status = exc.code
    content_type = exc.headers.get_content_type()
    body = exc.read(65536)
print("STATUS=%s" % status)
print("CONTENT_TYPE=%s" % content_type)
code = ""
try:
    parsed = json.loads(body)
    if isinstance(parsed, dict):
        code = parsed.get("code") or ""
except Exception:
    pass
print("CODE=%s" % code)
print("HAS_ROOT=%s" % int(b'id="root"' in body))
print("HAS_CSRF=%s" % int(b"csrfToken" in body))
"""

def _probe_parse_snapshot_timestamp(value):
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


def _probe_snapshot_max_age_seconds():
    try:
        value = int(
            os.environ.get(
                "CELERY_BEAT_SNAPSHOT_MAX_AGE_SECONDS", "60"
            )
        )
    except (TypeError, ValueError):
        value = 60
    return max(5, min(3600, value))


def _probe_snapshot_process_start_ticks(pid):
    try:
        with open(f"/proc/{int(pid)}/stat", "r", encoding="utf-8") as handle:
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


def _probe_snapshot_started_at(pid, ticks):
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


def _probe_snapshot_health_compat(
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
    updated_at = _probe_parse_snapshot_timestamp(snapshot.get("updated_at"))
    if updated_at is not None:
        result["timestamp_ok"] = True
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            current = current.replace(tzinfo=timezone.utc)
        age_seconds = (current - updated_at).total_seconds()
        result["age_seconds"] = age_seconds
        limit = (
            _probe_snapshot_max_age_seconds()
            if max_age_seconds is None
            else max(0.0, float(max_age_seconds))
        )
        result["fresh"] = -5 <= age_seconds <= limit

    try:
        expected_pid = int(pid)
    except (TypeError, ValueError):
        expected_pid = None
    snapshot_pid = snapshot.get("pid")
    pid_matches = bool(
        expected_pid is not None
        and isinstance(snapshot_pid, int)
        and not isinstance(snapshot_pid, bool)
        and snapshot_pid == expected_pid
    )
    if live_start_ticks is None and expected_pid is not None:
        live_start_ticks = _probe_snapshot_process_start_ticks(expected_pid)
    if "process_start_ticks" in snapshot:
        snapshot_ticks = snapshot.get("process_start_ticks")
        ticks_match = bool(
            isinstance(snapshot_ticks, int)
            and not isinstance(snapshot_ticks, bool)
            and live_start_ticks is not None
            and snapshot_ticks == int(live_start_ticks)
        )
    else:
        # v1 snapshots (440d9dc) only recorded pid; require the live process
        # and reject a snapshot older than that process (PID reuse).
        ticks_match = live_start_ticks is not None
    result["process_ok"] = bool(pid_matches and ticks_match)

    if (
        live_started_at is None
        and expected_pid is not None
        and live_start_ticks is not None
    ):
        live_started_at = _probe_snapshot_started_at(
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


_BEAT_SNAPSHOT_COMPAT_SOURCE = "\n\n".join(
    inspect.getsource(function)
    for function in (
        _probe_parse_snapshot_timestamp,
        _probe_snapshot_max_age_seconds,
        _probe_snapshot_process_start_ticks,
        _probe_snapshot_started_at,
        _probe_snapshot_health_compat,
    )
)

BEAT_SCHEDULE_PROBE = (
    r"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django

django.setup()

from celery.schedules import maybe_schedule
from django.conf import settings
from django_celery_beat.models import PeriodicTask

from config import beat_snapshot

schedule_to_data = beat_snapshot.schedule_to_data
snapshot_path = beat_snapshot.snapshot_path
validate_beat_snapshot = getattr(
    beat_snapshot, "validate_beat_snapshot", None
)

"""
    + _BEAT_SNAPSHOT_COMPAT_SOURCE
    + r"""

expected_spec = json.loads(sys.argv[1])

def normalize_entry(fields):
    return {
        "task": str(fields.get("task") or ""),
        "schedule": schedule_to_data(
            maybe_schedule(fields.get("schedule"))
        ),
        "args": list(fields.get("args") or []),
        "kwargs": dict(fields.get("kwargs") or {}),
    }

schedule_config = getattr(settings, "CELERY_BEAT_SCHEDULE", {}) or {}
settings_spec = {}
for name, expected in expected_spec.items():
    entry = schedule_config.get(name)
    if isinstance(entry, dict):
        try:
            settings_spec[name] = normalize_entry(entry)
        except Exception:
            pass
settings_ok = settings_spec == expected_spec
expected_names = sorted(expected_spec)

row_by_name = {
    row.name: row
    for row in PeriodicTask.objects.filter(
        name__in=expected_names
    ).order_by("name")
}
db_rows = sorted(row_by_name)
configured = []
for name, expected in expected_spec.items():
    row = row_by_name.get(name)
    if row is None:
        continue
    try:
        row_args = json.loads(row.args or "[]")
        row_kwargs = json.loads(row.kwargs or "{}")
    except Exception:
        row_args, row_kwargs = None, None
    try:
        row_schedule = schedule_to_data(row.schedule)
    except Exception:
        row_schedule = None
    if (
        row.enabled
        and row.task == expected["task"]
        and row_schedule == expected["schedule"]
        and row_args == expected["args"]
        and row_kwargs == expected["kwargs"]
    ):
        configured.append(name)
expected_tasks = [entry["task"] for entry in expected_spec.values()]
extra_db = sorted(
    PeriodicTask.objects.filter(task__in=expected_tasks)
    .exclude(name__in=expected_names)
    .values_list("name", flat=True)
)
db_config_ok = configured == expected_names and not extra_db

snapshot = {}
try:
    with open(snapshot_path(), "r", encoding="utf-8") as handle:
        snapshot = json.load(handle)
except Exception:
    snapshot = {}
loaded = []
loaded_mismatch = []
process_ok = False
snapshot_health = {
    "timestamp_ok": False,
    "fresh": False,
    "process_ok": False,
    "started_ok": False,
    "age_seconds": None,
}
snapshot_validator = "unavailable"
if isinstance(snapshot, dict):
    snap_entries = snapshot.get("entries")
    if (
        snapshot.get("scheduler") == settings.CELERY_BEAT_SCHEDULER
        and isinstance(snap_entries, dict)
    ):
        for name, expected in expected_spec.items():
            got = snap_entries.get(name)
            ok = (
                isinstance(got, dict)
                and got.get("enabled") is True
                and got.get("task") == expected["task"]
                and got.get("schedule") == expected["schedule"]
                and got.get("args") == expected["args"]
                and got.get("kwargs") == expected["kwargs"]
            )
            if ok:
                loaded.append(name)
            else:
                loaded_mismatch.append(name)
        for name, got in snap_entries.items():
            if (
                name not in expected_spec
                and isinstance(got, dict)
                and got.get("task") in expected_tasks
            ):
                loaded_mismatch.append(name)
    try:
        with open("/tmp/celerybeat.pid", "r", encoding="utf-8") as handle:
            pid = int(handle.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            cmdline = handle.read().decode("utf-8", "replace")
        if callable(validate_beat_snapshot):
            snapshot_health = validate_beat_snapshot(snapshot, pid=pid)
            snapshot_validator = "native"
        else:
            snapshot_health = _probe_snapshot_health_compat(
                snapshot, pid=pid
            )
            snapshot_validator = "legacy_compat"
        process_ok = bool(
            "celery" in cmdline
            and "beat" in cmdline
            and snapshot.get("pid") == pid
            and snapshot_health["timestamp_ok"]
            and snapshot_health["fresh"]
            and snapshot_health["process_ok"]
            and snapshot_health["started_ok"]
        )
    except Exception:
        process_ok = False

age = snapshot_health.get("age_seconds")
age_text = f"{age:.3f}" if isinstance(age, (int, float)) else ""
print("SCHEDULER=" + str(settings.CELERY_BEAT_SCHEDULER))
print("SETTINGS_OK=" + ("1" if settings_ok else "0"))
print("EXPECTED_NAMES=" + ",".join(expected_names))
print("EXPECTED=" + ",".join(sorted(expected_tasks)))
print("DB_ROWS=" + ",".join(db_rows))
print("CONFIGURED=" + ",".join(sorted(configured)))
print("EXTRA_DB=" + ",".join(extra_db))
print("DB_CONFIG_OK=" + ("1" if db_config_ok else "0"))
print("LOADED=" + ",".join(sorted(loaded)))
print("LOADED_MISMATCH=" + ",".join(sorted(set(loaded_mismatch))))
print("SNAPSHOT_TIMESTAMP_OK=" + ("1" if snapshot_health["timestamp_ok"] else "0"))
print("SNAPSHOT_FRESH_OK=" + ("1" if snapshot_health["fresh"] else "0"))
print("SNAPSHOT_PROCESS_OK=" + ("1" if snapshot_health["process_ok"] else "0"))
print("SNAPSHOT_STARTED_OK=" + ("1" if snapshot_health["started_ok"] else "0"))
print("SNAPSHOT_AGE_SECONDS=" + age_text)
print("PROCESS_OK=" + ("1" if process_ok else "0"))
print("SNAPSHOT_VALIDATOR=" + snapshot_validator)
print(
    "SNAPSHOT_SCHEDULER="
    + str(snapshot.get("scheduler", "") if isinstance(snapshot, dict) else "")
)
"""
)

SCHEMA_SQL = """
SELECT
  (to_regclass('public.clients_clientprofile') IS NOT NULL)::text || ',' ||
  (to_regclass('public.clients_address') IS NOT NULL)::text || ',' ||
  (to_regclass('public.clients_clientdocumentaudit') IS NOT NULL)::text || ',' ||
  (SELECT count(*) FROM pg_constraint WHERE conname IN (
     'clients_profile_person_type_valid',
     'clients_profile_document_shape',
     'clients_profile_type_fields',
     'clients_profile_phone_shape',
     'clients_profile_document_unique',
     'clients_address_postal_code_shape',
     'clients_address_state_valid',
     'clients_address_required_text',
     'clients_address_number_exclusive',
     'clients_audit_reason_code_valid',
     'clients_audit_reason_shape'
  ))::text || ',' ||
  (SELECT count(*) FROM pg_trigger WHERE tgname IN (
     'clients_profile_identity_guard',
     'clients_audit_insert_guard',
     'clients_audit_append_only'
  ))::text || ',' ||
  (SELECT count(*) FROM pg_proc WHERE proname IN (
     'clients_reject_untrusted_identity_change',
     'clients_guard_audit_insert',
     'clients_reject_audit_mutation',
     'clients_apply_identity_correction'
  ))::text || ',' ||
  (SELECT count(*) FROM django_migrations WHERE app = 'clients')::text;
""".strip()
EXPECTED_SCHEMA = "true,true,true,11,3,4,3"


class ReleaseError(RuntimeError):
    def __init__(self, stage: str, message: str) -> None:
        self.stage = stage
        self.message = message
        super().__init__(f"{stage}: {message}")


@dataclass
class Result:
    returncode: int
    stdout: bytes = b""
    stderr: bytes = b""


class SubprocessRunner:
    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        stdout: BinaryIO | None = None,
        stdin: BinaryIO | None = None,
        timeout: float | None = None,
    ) -> Result:
        try:
            completed = subprocess.run(
                list(argv),
                env=dict(env) if env is not None else None,
                stdin=stdin,
                stdout=stdout if stdout is not None else subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            return Result(127, b"", f"executable not found: {argv[0]}".encode())
        except subprocess.TimeoutExpired as exc:
            return Result(
                124,
                exc.stdout or b"",
                f"command timed out after {timeout}s".encode(),
            )
        return Result(completed.returncode, completed.stdout or b"", completed.stderr or b"")


def _text(value: bytes) -> str:
    return value.decode("utf-8", errors="replace")


def _tail(value: str, limit: int = 1600) -> str:
    value = value.strip()
    return value if len(value) <= limit else value[-limit:]


def _sanitize(value: str) -> str:
    """Hide accidental env dumps without touching normal command output."""
    redacted = re.sub(
        r"(?im)^(\s*[A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|API_KEY)[A-Z0-9_]*\s*=).*$",
        r"\1<redacted>",
        value,
    )
    return re.sub(r"postgres(?:ql)?://[^\s]+", "<redacted-database-url>", redacted)


def _describe(argv: Sequence[str]) -> str:
    parts = list(argv)
    if parts and parts[0].endswith("docker") and "compose" in parts:
        tail = parts[parts.index("compose") + 1 :]
        commands = [part for part in tail if not part.startswith("-")]
        return "docker compose " + (commands[0] if commands else "?")
    if parts and parts[0].endswith("git"):
        return "git " + (parts[-2] if len(parts) > 1 else "?")
    return Path(parts[0]).name if parts else "?"


def _atomic_json(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
    )
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temporary, path)
    os.chmod(path, 0o600)


def _private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)


def _read_env_value(path: Path, key: str) -> str | None:
    """Read one non-secret key without logging the file or its contents."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    prefix = key + "="
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or not stripped.startswith(prefix):
            continue
        value = stripped[len(prefix) :].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value
    return None


@dataclass(frozen=True)
class Config:
    source: Path
    ops_dir: Path
    env_file: Path
    project: str
    sha: str
    environment: str
    backup_dir: Path
    state_dir: Path
    docker: str = "docker"
    run_id: str = "local"
    timeout_seconds: float = 180.0
    interval_seconds: float = 3.0
    command_timeout_seconds: float = 1800.0

    @property
    def compose_file(self) -> Path:
        return self.source / "compose.yaml"

    @property
    def compose_argv(self) -> list[str]:
        return [
            self.docker,
            "compose",
            "--ansi",
            "never",
            "--project-name",
            self.project,
            "--env-file",
            str(self.env_file),
            "--file",
            str(self.compose_file),
        ]

    def subprocess_env(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["GIT_SHA"] = self.sha
        environment["API_ENV_FILE"] = str(self.env_file)
        return environment

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Config":
        source = Path(__file__).resolve().parent.parent
        home = Path(env.get("HOME") or str(Path.home()))
        ops_dir = Path(env.get("OPS_DIR") or home / "amante_picanha")
        env_file = Path(env.get("ENV_FILE") or ops_dir / ".env")
        project = env.get("COMPOSE_PROJECT", "amante_picanha").strip()
        sha = env.get("DEPLOY_SHA", "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ReleaseError("config", "DEPLOY_SHA must be a full 40-character git SHA")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
            raise ReleaseError("config", "COMPOSE_PROJECT contains unsupported characters")
        environment = env.get("DEPLOY_ENV", "production").strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", environment):
            raise ReleaseError("config", "DEPLOY_ENV contains unsupported characters")
        run_id = re.sub(
            r"[^A-Za-z0-9_.-]",
            "_",
            env.get("GITHUB_RUN_ID") or f"local-{os.getpid()}",
        )[:32]
        try:
            timeout = float(env.get("DEPLOY_TIMEOUT_SECONDS", "180"))
            interval = float(env.get("DEPLOY_INTERVAL_SECONDS", "3"))
        except ValueError as exc:
            raise ReleaseError("config", "timeout/interval must be numeric") from exc
        if timeout <= 0 or interval <= 0:
            raise ReleaseError("config", "timeout/interval must be positive")
        return cls(
            source=source,
            ops_dir=ops_dir,
            env_file=env_file,
            project=project,
            sha=sha,
            environment=environment,
            backup_dir=Path(
                env.get("BACKUP_DIR") or home / "backups" / "amante_picanha"
            ),
            state_dir=Path(
                env.get("STATE_DIR")
                or home / ".local" / "state" / "amante_picanha-deploy"
            ),
            docker=env.get("DOCKER", "docker"),
            run_id=run_id,
            timeout_seconds=timeout,
            interval_seconds=interval,
        )


@dataclass
class Release:
    config: Config
    runner: object = field(default_factory=SubprocessRunner)
    clock: Callable[[], datetime] = field(
        default_factory=lambda: lambda: datetime.now(timezone.utc)
    )
    sleep: Callable[[float], None] = field(default_factory=lambda: time.sleep)

    def __post_init__(self) -> None:
        self._lock_handle = None
        self._previous: dict[str, object] = {}
        self._new_images: dict[str, dict[str, str]] = {}
        self._backup_file: str | None = None
        self._backup_sha256: str | None = None
        self._public_host = "localhost"
        self._migration_step = "not-run"
        self._api_replaced = False
        self._web_replaced = False
        self._attempted_services: set[str] = set()
        self._replaced_services: set[str] = set()
        self._image_restored_services: set[str] = set()
        self._rolled_back_services: set[str] = set()
        self._rollback_failed_services: dict[str, str] = {}
        self._rollback_warnings: dict[str, str] = {}
        self._service_states: dict[str, dict[str, object]] = {}
        self._proxy_refresh_required = False
        self._proxy_refreshed = False
        self._proxy_refresh_error = ""
        self._rollback_attempted = False
        self._stage = "preflight"
        self._attempts = max(
            1, int(self.config.timeout_seconds / self.config.interval_seconds)
        )

    # ----- command helpers -------------------------------------------------

    def _run(
        self,
        stage: str,
        argv: Sequence[str],
        *,
        check: bool = True,
        stdout: BinaryIO | None = None,
        stdin: BinaryIO | None = None,
    ) -> Result:
        result = self.runner.run(
            argv,
            env=self.config.subprocess_env(),
            stdout=stdout,
            stdin=stdin,
            timeout=self.config.command_timeout_seconds,
        )
        if check and result.returncode != 0:
            detail = _tail(_sanitize(_text(result.stderr))) or _tail(
                _sanitize(_text(result.stdout))
            )
            raise ReleaseError(
                stage,
                f"{_describe(argv)} exited {result.returncode}"
                + (f"\n{detail}" if detail else ""),
            )
        return result

    def _compose(self, stage: str, *args: str, **kwargs) -> Result:
        return self._run(stage, self.config.compose_argv + list(args), **kwargs)

    def _compose_output(self, stage: str, *args: str) -> str:
        return _text(self._compose(stage, *args).stdout)

    def _docker(self, stage: str, *args: str, **kwargs) -> Result:
        return self._run(stage, [self.config.docker, *args], **kwargs)

    def _git(self, stage: str, *args: str) -> str:
        result = self._run(
            stage, ["git", "-C", str(self.config.source), *args]
        )
        return _text(result.stdout)

    # ----- preflight -------------------------------------------------------

    def _validate_paths(self) -> None:
        source = self.config.source.resolve()
        if not source.is_dir():
            raise ReleaseError("preflight", f"source checkout missing: {source}")
        if not self.config.compose_file.is_file():
            raise ReleaseError(
                "preflight", f"compose file missing: {self.config.compose_file}"
            )
        if not self.config.ops_dir.is_dir():
            raise ReleaseError(
                "preflight", f"operational directory missing: {self.config.ops_dir}"
            )
        if not self.config.env_file.is_file():
            raise ReleaseError(
                "preflight", f"env file missing: {self.config.env_file}"
            )
        env_mode = stat.S_IMODE(self.config.env_file.stat().st_mode)
        if env_mode & 0o077:
            raise ReleaseError(
                "preflight",
                f"env file must not be readable by group/others (mode {env_mode:o})",
            )
        env_resolved = self.config.env_file.resolve()
        if env_resolved == source or env_resolved.is_relative_to(source):
            raise ReleaseError(
                "preflight", "env file must live outside the release checkout"
            )
        for name, path in (
            ("backup directory", self.config.backup_dir),
            ("state directory", self.config.state_dir),
        ):
            resolved = path.resolve()
            if (
                resolved == source
                or resolved.is_relative_to(source)
                or resolved == self.config.ops_dir.resolve()
                or resolved.is_relative_to(self.config.ops_dir.resolve())
            ):
                raise ReleaseError(
                    "preflight",
                    f"{name} must live outside the release and operational checkouts",
                )

    def _acquire_lock(self) -> None:
        _private_dir(self.config.state_dir)
        self._lock_handle = open(self.config.state_dir / "release.lock", "a+")
        try:
            fcntl.flock(self._lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ReleaseError(
                "preflight", "another release is already running for this environment"
            ) from exc

    def _release_lock(self) -> None:
        if self._lock_handle is not None:
            try:
                fcntl.flock(self._lock_handle.fileno(), fcntl.LOCK_UN)
            finally:
                self._lock_handle.close()
                self._lock_handle = None

    def _state_path(self) -> Path:
        return self.config.state_dir / "state.json"

    def _check_revision_order(self) -> None:
        state_path = self._state_path()
        if not state_path.is_file():
            return
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ReleaseError("preflight", f"cannot read release state: {exc}") from exc
        previous = str(state.get("sha", ""))
        if not re.fullmatch(r"[0-9a-f]{40}", previous) or previous == self.config.sha:
            return
        result = self.runner.run(
            [
                "git",
                "-C",
                str(self.config.source),
                "merge-base",
                "--is-ancestor",
                self.config.sha,
                previous,
            ],
            env=self.config.subprocess_env(),
            timeout=self.config.command_timeout_seconds,
        )
        if result.returncode == 0:
            raise ReleaseError(
                "preflight",
                f"refusing to overwrite deployed {previous[:12]} with older "
                f"revision {self.config.sha[:12]}",
            )
        if result.returncode != 1:
            raise ReleaseError(
                "preflight",
                f"cannot verify revision order against deployed {previous[:12]}",
            )

    def _read_public_host(self) -> str:
        allowed = _read_env_value(self.config.env_file, "DJANGO_ALLOWED_HOSTS") or ""
        for candidate in allowed.split(","):
            candidate = candidate.strip()
            if candidate and candidate not in {"localhost", "127.0.0.1", "api", "*"}:
                return candidate
        return "localhost"

    def _preflight(self) -> None:
        self._stage = "preflight"
        head = self._git("preflight", "rev-parse", "HEAD").strip()
        if head != self.config.sha:
            raise ReleaseError(
                "preflight",
                f"checkout is {head[:12]}, workflow requested {self.config.sha[:12]}",
            )
        if self._git("preflight", "status", "--porcelain").strip():
            raise ReleaseError(
                "preflight", "release checkout is not clean; refusing to build"
            )

        self._compose("preflight", "config", "--quiet")
        self._docker("preflight", "version", "--format", "{{.Server.Version}}")
        self._docker(
            "preflight", "volume", "inspect", f"{self.config.project}_pgdata"
        )
        self._docker(
            "preflight", "network", "inspect", f"{self.config.project}_default"
        )
        db_container = self._compose_output(
            "preflight", "ps", "-q", "db"
        ).strip()
        if not db_container:
            raise ReleaseError("preflight", "database service is not running")
        self._compose(
            "preflight",
            "exec",
            "-T",
            "db",
            "sh",
            "-c",
            'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
        )
        self._check_revision_order()
        self._public_host = self._read_public_host()
        print(
            f"preflight ok: project={self.config.project} "
            f"revision={self.config.sha[:12]} env={self.config.environment}"
        )

    # ----- build and image identity ---------------------------------------

    def _build(self) -> None:
        self._stage = "build"
        for attempt in range(1, BUILD_ATTEMPTS + 1):
            try:
                self._compose(
                    "build",
                    "build",
                    "--build-arg",
                    f"GIT_SHA={self.config.sha}",
                    "api",
                    "web",
                )
            except ReleaseError:
                if attempt == BUILD_ATTEMPTS:
                    raise
                print(
                    f"build failed (attempt {attempt}/{BUILD_ATTEMPTS}); retrying"
                )
                self.sleep(self.config.interval_seconds)
                continue
            print("images built")
            return

    def _inspect_new_images(self) -> None:
        self._stage = "inspect"
        for service, repository in IMAGE_REPOS.items():
            local_tag = f"{repository}:local"
            inspected = self._docker(
                "inspect",
                "image",
                "inspect",
                "--format",
                '{{.Id}}|{{index .Config.Labels "org.opencontainers.image.revision"}}',
                local_tag,
            )
            identifier, _, revision = _text(inspected.stdout).strip().partition("|")
            if not identifier.startswith("sha256:") or revision != self.config.sha:
                raise ReleaseError(
                    "inspect",
                    f"{local_tag} is not labelled with the requested revision",
                )
            release_tag = f"{repository}:git-{self.config.sha}"
            self._docker("inspect", "tag", identifier, release_tag)
            tagged = self._docker(
                "inspect",
                "image",
                "inspect",
                "--format",
                "{{.Id}}",
                release_tag,
            )
            if _text(tagged.stdout).strip() != identifier:
                raise ReleaseError(
                    "inspect", f"could not pin {repository} to {release_tag}"
                )
            self._new_images[service] = {
                "id": identifier,
                "local_tag": local_tag,
                "release_tag": release_tag,
            }

        self._compose(
            "inspect",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "manage.py",
            "check",
        )
        self._compose(
            "inspect",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "manage.py",
            "makemigrations",
            "--check",
            "--dry-run",
        )
        plan = self._compose_output(
            "inspect",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "manage.py",
            "migrate",
            "--plan",
        )
        if plan.strip():
            print("migration plan:\n" + plan.strip())

        db_name = self._compose_output(
            "inspect",
            "exec",
            "-T",
            "db",
            "sh",
            "-c",
            'printf %s "$POSTGRES_DB"',
        ).strip()
        django_name = self._compose_output(
            "inspect",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "-c",
            DJANGO_BOOTSTRAP
            + 'from django.conf import settings; '
            'print(settings.DATABASES["default"]["NAME"])',
        ).strip()
        if not db_name or db_name != django_name:
            raise ReleaseError(
                "inspect", "API settings do not target the service database"
            )

        route = self._compose_output(
            "inspect",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "-c",
            DJANGO_BOOTSTRAP
            + "from django.urls import resolve; "
            "print(resolve('/api/clients/me/').func.view_class.__name__)",
        ).strip()
        if route != "MeView":
            raise ReleaseError(
                "inspect", "the new image does not resolve /api/clients/me/"
            )
        print("new images inspected: check, drift, plan, route")

    # ----- backup and migration -------------------------------------------

    def _preserve_previous_images(self) -> None:
        self._stage = "backup"
        stamp = self.clock().strftime("%Y%m%dT%H%M%SZ")
        previous: dict[str, object] = {}
        for service, image_key in RUNTIME_SERVICES.items():
            repository = IMAGE_REPOS[image_key]
            container = self._compose_output(
                "backup", "ps", "-q", service
            ).strip().splitlines()
            if not container:
                previous[service] = None
                continue
            container_id = container[0]
            inspected = self._docker(
                "backup",
                "inspect",
                "--format",
                "{{.Image}}|{{.Config.Image}}|{{.State.Status}}",
                container_id,
            )
            image_id, _, rest = _text(inspected.stdout).strip().partition("|")
            image_name, _, state = rest.partition("|")
            if not image_id.startswith("sha256:"):
                raise ReleaseError(
                    "backup", f"cannot identify the running {service} image"
                )
            rollback_tag = (
                f"{repository}:rollback-{service}-{stamp}-{self.config.run_id}"
            )
            self._docker("backup", "tag", image_id, rollback_tag)
            previous[service] = {
                "container": container_id,
                "image_id": image_id,
                "image_name": image_name,
                "state": state,
                "service": service,
                "image": image_key,
                "rollback_tag": rollback_tag,
            }
        self._previous = previous
        _atomic_json(
            self.config.state_dir
            / f"previous-images-{stamp}-{self.config.run_id}.json",
            {
                "revision": self.config.sha,
                "environment": self.config.environment,
                "project": self.config.project,
                "images": previous,
            },
        )
        print("previous images preserved")

    def _backup(self) -> None:
        self._stage = "backup"
        _private_dir(self.config.backup_dir)
        stamp = self.clock().strftime("%Y%m%dT%H%M%SZ")
        name = (
            f"{self.config.environment}-{self.config.sha[:12]}-"
            f"{stamp}-{self.config.run_id}.dump"
        )
        final_path = self.config.backup_dir / name
        partial_path = self.config.backup_dir / (name + ".partial")
        if final_path.exists() or partial_path.exists():
            raise ReleaseError("backup", f"backup already exists: {name}")
        descriptor = os.open(
            partial_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
        try:
            with os.fdopen(descriptor, "wb") as handle:
                result = self._compose(
                    "backup",
                    "exec",
                    "-T",
                    "db",
                    "sh",
                    "-c",
                    'pg_dump --format=custom -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                    stdout=handle,
                    check=False,
                )
            if result.returncode != 0:
                detail = _tail(_sanitize(_text(result.stderr)))
                raise ReleaseError(
                    "backup",
                    f"pg_dump failed with exit {result.returncode}; "
                    f"partial file kept at {partial_path}"
                    + (f"\n{detail}" if detail else ""),
                )
            if partial_path.stat().st_size == 0:
                raise ReleaseError("backup", "pg_dump produced an empty file")
            with open(partial_path, "rb") as handle:
                listed = self._compose(
                    "backup",
                    "exec",
                    "-T",
                    "db",
                    "pg_restore",
                    "--list",
                    stdin=handle,
                    check=False,
                )
            if listed.returncode != 0 or not _text(listed.stdout).strip():
                raise ReleaseError(
                    "backup", "the dump is not readable as a custom archive"
                )
            os.replace(partial_path, final_path)
            os.chmod(final_path, 0o600)
        except Exception:
            if partial_path.exists():
                os.chmod(partial_path, 0o600)
            raise

        digest = hashlib.sha256()
        with open(final_path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        metadata = {
            "file": str(final_path),
            "bytes": final_path.stat().st_size,
            "sha256": digest.hexdigest(),
            "created_at": self.clock().isoformat(),
            "revision": self.config.sha,
            "environment": self.config.environment,
            "project": self.config.project,
            "run_id": self.config.run_id,
        }
        _atomic_json(
            self.config.backup_dir / (name + ".json"), metadata
        )
        self._backup_file = str(final_path)
        self._backup_sha256 = digest.hexdigest()
        print(
            f"backup ok: {name} bytes={metadata['bytes']} "
            f"sha256={metadata['sha256']}"
        )

    def _migrate(self) -> None:
        self._stage = "migrate"
        result = self._compose(
            "migrate",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "manage.py",
            "migrate",
            "--noinput",
        )
        output = _sanitize(_text(result.stdout)).strip()
        if output:
            print(output)
        self._compose(
            "migrate",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "manage.py",
            "migrate",
            "--check",
        )
        applied = self._compose_output(
            "migrate",
            "run",
            "--rm",
            "--no-deps",
            "--entrypoint",
            "python",
            "api",
            "manage.py",
            "showmigrations",
            "clients",
        )
        missing = [
            name
            for name in CLIENTS_MIGRATIONS
            if f"[X] {name}" not in applied
        ]
        if missing:
            raise ReleaseError(
                "migrate", "clients migrations still pending: " + ", ".join(missing)
            )
        self._migration_step = "completed"
        print("migrations completed: clients 0001..0003")

    # ----- runtime ---------------------------------------------------------

    def _probe_url(self, path: str, *, stage: str = "gate") -> dict[str, object]:
        url = f"http://web{path}"
        program = PROBE.replace("PUBLIC_HOST", self._public_host)
        result = self._compose(
            stage,
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            program,
            url,
            check=False,
        )
        if result.returncode != 0:
            raise ReleaseError(
                stage,
                f"probe failed for {path}: "
                + _tail(_sanitize(_text(result.stderr))),
            )
        values: dict[str, str] = {}
        for line in _text(result.stdout).splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key] = value
        try:
            return {
                "status": int(values["STATUS"]),
                "content_type": values.get("CONTENT_TYPE", ""),
                "code": values.get("CODE", ""),
                "has_root": values.get("HAS_ROOT", "0") == "1",
                "has_csrf": values.get("HAS_CSRF", "0") == "1",
            }
        except (KeyError, ValueError) as exc:
            raise ReleaseError(stage, f"unreadable probe result for {path}") from exc

    def _service_state(
        self, service: str, *, stage: str | None = None
    ) -> dict[str, object]:
        stage = stage or self._stage
        container = self._compose_output(
            stage, "ps", "-q", service
        ).strip().splitlines()
        if not container:
            return {
                "container_id": "",
                "status": "missing",
                "health": "none",
                "revision": "",
                "image_id": "",
            }
        container_id = container[0]
        inspected = self._docker(
            stage,
            "inspect",
            "--format",
            '{{.State.Status}}|'
            '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|'
            '{{index .Config.Labels "org.opencontainers.image.revision"}}|'
            '{{.Image}}',
            container_id,
        )
        parts = _text(inspected.stdout).strip().split("|")
        if len(parts) != 4:
            raise ReleaseError(
                stage, f"unreadable container state for {service}"
            )
        status, health, revision, image_id = parts
        if not image_id.startswith("sha256:"):
            raise ReleaseError(
                stage, f"cannot identify the running {service} image"
            )
        return {
            "container_id": container_id,
            "status": status,
            "health": health or "none",
            "revision": revision,
            "image_id": image_id,
        }

    def _safe_service_state(
        self, service: str, *, stage: str = "report"
    ) -> dict[str, object]:
        try:
            return self._service_state(service, stage=stage)
        except Exception as exc:
            return {
                "container_id": "",
                "status": "unknown",
                "health": "unknown",
                "revision": "",
                "image_id": "",
                "error": _tail(
                    _sanitize(f"{type(exc).__name__}: {exc}"), 400
                ),
            }

    def _assert_running_image(
        self, service: str, *, require_healthy: bool = False
    ) -> None:
        state = self._service_state(service)
        expected = self._new_images[RUNTIME_SERVICES[service]]["id"]
        if state["status"] != "running":
            raise ReleaseError(
                self._stage,
                f"{service} container is {state['status'] or 'missing'}",
            )
        if state["revision"] != self.config.sha:
            raise ReleaseError(
                self._stage,
                f"{service} is not running revision {self.config.sha[:12]}",
            )
        if state["image_id"] != expected:
            raise ReleaseError(
                self._stage, f"{service} is not running the built image"
            )
        if require_healthy and state["health"] not in ("healthy", "none"):
            raise ReleaseError(
                self._stage,
                f"{service} container health is {state['health']}",
            )

    def _mark_attempted(self, service: str) -> None:
        self._attempted_services.add(service)

    def _service_matches_previous(self, service: str) -> bool:
        previous = self._previous.get(service)
        if not previous:
            return False
        try:
            state = self._service_state(service)
        except Exception:
            return False
        return (
            state.get("status") == "running"
            and state.get("container_id") == previous.get("container")
            and state.get("image_id") == previous.get("image_id")
        )

    def _recreate_service(self, service: str, stage: str) -> None:
        self._mark_attempted(service)
        try:
            self._compose(
                stage,
                "up",
                "-d",
                "--no-deps",
                "--force-recreate",
                service,
            )
        except Exception:
            if not self._service_matches_previous(service):
                self._mark_replaced(service)
            raise
        self._mark_replaced(service)

    def _mark_replaced(self, service: str) -> None:
        self._replaced_services.add(service)
        if service == "api":
            self._api_replaced = True
        if service == "web":
            self._web_replaced = True

    def _is_replaced(self, service: str) -> bool:
        return (
            service in self._replaced_services
            and service not in self._rolled_back_services
        )

    def _wait_until_ready(self, stage: str, label: str, check) -> None:
        self._stage = stage
        last = "no attempt"
        for _ in range(self._attempts):
            try:
                check()
                print(f"{label} ready")
                return
            except ReleaseError as exc:
                last = exc.message
            self.sleep(self.config.interval_seconds)
        raise ReleaseError(
            stage,
            f"{label} did not become ready within {self.config.timeout_seconds:g}s "
            f"(last: {last})",
        )

    def _api_ready(self) -> str:
        result = self._compose(
            "api-readiness",
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            PROBE.replace("PUBLIC_HOST", "localhost"),
            "http://127.0.0.1:8000/api/clients/me/",
            check=False,
        )
        if result.returncode != 0:
            return _tail(_sanitize(_text(result.stderr))) or "request failed"
        values: dict[str, str] = {}
        for line in _text(result.stdout).splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key] = value
        status = values.get("STATUS")
        code = values.get("CODE", "")
        if status == "401" and code == "authentication_required":
            return "401 authentication_required"
        if status == "503" and code == "authentication_api_disabled":
            return "503 authentication_api_disabled"
        return f"unexpected status={status} code={code or '-'}"

    def _wait_for_api(self) -> None:
        self._stage = "api-readiness"
        last = "no attempt"
        for _ in range(self._attempts):
            try:
                self._assert_running_image("api", require_healthy=True)
                ready = self._api_ready()
                if ready.startswith(("401 ", "503 ")):
                    self._compose(
                        "api-readiness",
                        "exec",
                        "-T",
                        "api",
                        "python",
                        "manage.py",
                        "migrate",
                        "--check",
                    )
                    route = self._compose_output(
                        "api-readiness",
                        "exec",
                        "-T",
                        "api",
                        "python",
                        "-c",
                        DJANGO_BOOTSTRAP
                        + "from django.urls import resolve; "
                        "print(resolve('/api/clients/me/').func.view_class.__name__)",
                    ).strip()
                    if route != "MeView":
                        raise ReleaseError(
                            "api-readiness", "running API does not resolve the clients route"
                        )
                    print(f"api ready: {ready}")
                    return
                last = ready
            except ReleaseError as exc:
                last = exc.message
            self.sleep(self.config.interval_seconds)
        raise ReleaseError(
            "api-readiness",
            f"API did not become ready within {self.config.timeout_seconds:g}s "
            f"(last: {last})",
        )

    def _start_api(self) -> None:
        self._stage = "api-readiness"
        self._recreate_service("api", "api-readiness")
        self._wait_for_api()

    def _worker_node(self) -> str:
        result = self._compose(
            self._stage,
            "exec",
            "-T",
            "celery-worker",
            "python",
            "-c",
            "import socket; print(socket.gethostname())",
            check=False,
        )
        hostname = _text(result.stdout).strip()
        if (
            result.returncode != 0
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", hostname)
        ):
            raise ReleaseError(
                self._stage,
                "cannot determine the target celery-worker hostname: "
                + _tail(
                    _sanitize(_text(result.stderr) or _text(result.stdout))
                ),
            )
        return f"celery@{hostname}"

    def _worker_inspect(self, command: str):
        target = self._worker_node()
        result = self._compose(
            self._stage,
            "exec",
            "-T",
            "celery-worker",
            "celery",
            "-A",
            "config",
            "inspect",
            command,
            "--destination",
            target,
            "--timeout",
            "5",
            "--json",
            check=False,
        )
        output = _text(result.stdout).strip()
        stderr = _text(result.stderr).strip()
        if result.returncode != 0:
            raise ReleaseError(
                self._stage,
                f"celery-worker inspect {command} failed: "
                + _tail(_sanitize(stderr or output)),
            )
        try:
            payload = json.loads(output)
        except ValueError as exc:
            raise ReleaseError(
                self._stage,
                f"celery-worker inspect {command} returned unreadable JSON",
            ) from exc
        if not isinstance(payload, dict) or set(payload) != {target}:
            received = sorted(payload) if isinstance(payload, dict) else type(payload).__name__
            raise ReleaseError(
                self._stage,
                f"celery-worker inspect {command} response did not come "
                f"from the target worker {target} (received {received})",
            )
        return payload[target]

    def _worker_ping(self) -> None:
        reply = self._worker_inspect("ping")
        if not isinstance(reply, dict) or reply.get("ok") != "pong":
            raise ReleaseError(
                self._stage,
                "target celery-worker did not answer inspect ping with pong",
            )

    def _assert_worker_payment_tasks(self) -> None:
        reply = self._worker_inspect("registered")
        if not isinstance(reply, list):
            raise ReleaseError(
                self._stage,
                "target celery-worker returned unreadable registered tasks",
            )
        registered = {str(name) for name in reply}
        missing = [
            name for name in PAYMENT_WORKER_TASKS if name not in registered
        ]
        if missing:
            raise ReleaseError(
                self._stage,
                "target celery-worker does not register payments tasks: "
                + ", ".join(missing),
            )

    def _check_worker_ready(self) -> None:
        self._assert_running_image("celery-worker", require_healthy=True)
        self._worker_ping()
        self._assert_worker_payment_tasks()

    def _start_worker(self) -> None:
        self._stage = "worker-readiness"
        self._recreate_service("celery-worker", "worker-readiness")
        self._wait_until_ready(
            "worker-readiness", "worker", self._check_worker_ready
        )

    def _beat_health(self) -> None:
        result = self._compose(
            self._stage,
            "exec",
            "-T",
            "celery-beat",
            "sh",
            "-c",
            'kill -0 "$(cat /tmp/celerybeat.pid 2>/dev/null)" 2>/dev/null',
            check=False,
        )
        if result.returncode != 0:
            raise ReleaseError(
                self._stage, "celery-beat healthcheck failed (pidfile)"
            )

    def _assert_beat_schedule(self) -> None:
        expected = json.dumps(PAYMENT_BEAT_SCHEDULES, sort_keys=True)
        result = self._compose(
            self._stage,
            "exec",
            "-T",
            "celery-beat",
            "python",
            "-c",
            BEAT_SCHEDULE_PROBE,
            expected,
            check=False,
        )
        if result.returncode != 0:
            raise ReleaseError(
                self._stage,
                "cannot inspect effective beat schedule: "
                + _tail(_sanitize(_text(result.stderr) or _text(result.stdout))),
            )
        values: dict[str, str] = {}
        for line in _text(result.stdout).splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key] = value
        if (
            values.get("SCHEDULER")
            != "django_celery_beat.schedulers:DatabaseScheduler"
        ):
            raise ReleaseError(
                self._stage,
                "celery-beat is not using the database scheduler",
            )
        if values.get("SETTINGS_OK") != "1":
            raise ReleaseError(
                self._stage,
                "celery-beat settings CELERY_BEAT_SCHEDULE do not match "
                "the expected payments task configuration",
            )
        expected_names = set(PAYMENT_BEAT_SCHEDULES)
        expected_tasks = {
            entry["task"] for entry in PAYMENT_BEAT_SCHEDULES.values()
        }
        if not set(PAYMENT_BEAT_TASKS) <= expected_tasks:
            raise ReleaseError(
                self._stage,
                "release expectations are missing payments beat tasks",
            )
        observed_expected = {
            item for item in values.get("EXPECTED", "").split(",") if item
        }
        missing_expected = expected_tasks - observed_expected
        if missing_expected:
            raise ReleaseError(
                self._stage,
                "celery-beat settings are missing payments tasks: "
                + ", ".join(sorted(missing_expected)),
            )
        db_rows = {
            item for item in values.get("DB_ROWS", "").split(",") if item
        }
        missing_rows = expected_names - db_rows
        if missing_rows:
            raise ReleaseError(
                self._stage,
                "PeriodicTask database row missing for payments tasks: "
                + ", ".join(sorted(missing_rows)),
            )
        configured = {
            item for item in values.get("CONFIGURED", "").split(",") if item
        }
        missing_configured = expected_names - configured
        extra_db = {
            item for item in values.get("EXTRA_DB", "").split(",") if item
        }
        if (
            missing_configured
            or extra_db
            or values.get("DB_CONFIG_OK") != "1"
        ):
            details = sorted(missing_configured | extra_db)
            raise ReleaseError(
                self._stage,
                "effective beat schedule is missing payments tasks: "
                "PeriodicTask configuration mismatch (disabled, wrong name, "
                "interval or timing): " + ", ".join(details),
            )
        loaded = {
            item for item in values.get("LOADED", "").split(",") if item
        }
        loaded_mismatch = {
            item
            for item in values.get("LOADED_MISMATCH", "").split(",")
            if item
        }
        missing_loaded = expected_names - loaded
        if (
            missing_loaded
            or loaded_mismatch
            or values.get("SNAPSHOT_SCHEDULER")
            != "django_celery_beat.schedulers:DatabaseScheduler"
        ):
            raise ReleaseError(
                self._stage,
                "effective beat schedule is missing payments tasks: not "
                "loaded by the running beat process: "
                + ", ".join(sorted(missing_loaded | loaded_mismatch)),
            )
        if values.get("SNAPSHOT_TIMESTAMP_OK") != "1":
            raise ReleaseError(
                self._stage,
                "celery-beat schedule snapshot timestamp is missing or invalid",
            )
        if values.get("SNAPSHOT_PROCESS_OK") != "1":
            raise ReleaseError(
                self._stage,
                "celery-beat schedule snapshot does not belong to the "
                "running beat process (process identity mismatch)",
            )
        if values.get("SNAPSHOT_STARTED_OK") != "1":
            raise ReleaseError(
                self._stage,
                "celery-beat schedule snapshot predates the running beat "
                "process",
            )
        if values.get("SNAPSHOT_FRESH_OK") != "1":
            raise ReleaseError(
                self._stage,
                "celery-beat schedule snapshot is stale (beat is not ticking)",
            )
        if values.get("PROCESS_OK") != "1":
            raise ReleaseError(
                self._stage,
                "celery-beat process identity check failed (pidfile, "
                "running process or live schedule snapshot)",
            )

    def _check_beat_ready(self) -> None:
        self._assert_running_image("celery-beat", require_healthy=True)
        self._beat_health()
        self._assert_beat_schedule()

    def _start_beat(self) -> None:
        self._stage = "beat-readiness"
        self._recreate_service("celery-beat", "beat-readiness")
        self._wait_until_ready("beat-readiness", "beat", self._check_beat_ready)

    def _web_ready(self) -> bool:
        result = self._compose(
            "web-readiness",
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            PROBE.replace("PUBLIC_HOST", self._public_host),
            "http://web/",
            check=False,
        )
        if result.returncode != 0:
            return False
        return "STATUS=200" in _text(result.stdout) and "CONTENT_TYPE=text/html" in _text(
            result.stdout
        )

    def _wait_for_web(self) -> None:
        self._stage = "web-readiness"
        for _ in range(self._attempts):
            try:
                self._assert_running_image("web", require_healthy=True)
                if self._web_ready():
                    print("web ready")
                    return
            except ReleaseError:
                pass
            self.sleep(self.config.interval_seconds)
        raise ReleaseError(
            "web-readiness",
            f"web did not become ready within {self.config.timeout_seconds:g}s",
        )

    def _start_web(self) -> None:
        self._stage = "web-readiness"
        self._recreate_service("web", "web-readiness")
        self._wait_for_web()

    def _assert_migrations(self) -> None:
        self._compose(
            "gates",
            "exec",
            "-T",
            "api",
            "python",
            "manage.py",
            "migrate",
            "--check",
        )
        applied = self._compose_output(
            "gates",
            "exec",
            "-T",
            "api",
            "python",
            "manage.py",
            "showmigrations",
            "clients",
        )
        missing = [
            name
            for name in CLIENTS_MIGRATIONS
            if f"[X] {name}" not in applied
        ]
        if missing:
            raise ReleaseError(
                "gates", "clients migrations missing: " + ", ".join(missing)
            )

    def _assert_schema(self) -> None:
        shell_command = (
            'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc '
            + shlex.quote(SCHEMA_SQL)
        )
        observed = self._compose_output(
            "gates", "exec", "-T", "db", "sh", "-c", shell_command
        ).strip()
        if observed != EXPECTED_SCHEMA:
            raise ReleaseError(
                "gates", f"clients schema mismatch (observed {observed!r})"
            )

    def _assert_http(self) -> None:
        clients = self._probe_url("/api/clients/me/")
        status = clients["status"]
        if not (
            (
                status == 401
                and clients["code"] == "authentication_required"
                and clients["content_type"] == "application/json"
            )
            or (
                status == 503
                and clients["code"] == "authentication_api_disabled"
                and clients["content_type"] == "application/json"
            )
        ):
            raise ReleaseError(
                "gates",
                "clients endpoint is not the expected private JSON "
                f"(status={status} type={clients['content_type']})",
            )

        csrf = self._probe_url("/api/accounts/csrf/")
        if csrf["status"] == 200:
            if csrf["content_type"] != "application/json" or not csrf["has_csrf"]:
                raise ReleaseError("gates", "auth csrf endpoint is not JSON")
        elif csrf["status"] == 503 and csrf["code"] == "authentication_api_disabled":
            if csrf["content_type"] != "application/json":
                raise ReleaseError("gates", "disabled auth endpoint is not JSON")
        else:
            raise ReleaseError(
                "gates", f"auth endpoint failed through nginx (status={csrf['status']})"
            )

        headless = self._probe_url("/api/auth/browser/v1/config")
        if not (
            (headless["status"] == 200 and headless["content_type"] == "application/json")
            or (
                headless["status"] == 503
                and headless["code"] == "authentication_api_disabled"
                and headless["content_type"] == "application/json"
            )
        ):
            raise ReleaseError(
                "gates",
                "headless auth endpoint failed through nginx "
                f"(status={headless['status']})",
            )

        frontend = self._probe_url("/")
        if not (
            frontend["status"] == 200
            and frontend["content_type"] == "text/html"
            and frontend["has_root"]
        ):
            raise ReleaseError(
                "gates",
                "frontend did not return the SPA shell through nginx "
                f"(status={frontend['status']})",
            )
        print(
            f"http gates ok: clients={clients['status']} "
            f"auth={csrf['status']} frontend=200"
        )

    def _gates(self) -> None:
        self._stage = "gates"
        for service in RUNTIME_SERVICES:
            self._assert_running_image(service, require_healthy=True)
        self._worker_ping()
        self._assert_worker_payment_tasks()
        self._beat_health()
        self._assert_beat_schedule()
        self._assert_migrations()
        self._assert_schema()
        self._assert_http()

    def _assert_running_previous_image(self, service, previous) -> None:
        state = self._service_state(service, stage="rollback")
        if state["status"] != "running":
            raise ReleaseError(
                "rollback",
                f"{service} container is {state['status'] or 'missing'}",
            )
        if state["image_id"] != previous["image_id"]:
            raise ReleaseError(
                "rollback", f"{service} did not return to the previous image"
            )
        if state["health"] not in ("healthy", "none"):
            raise ReleaseError(
                "rollback",
                f"{service} container health is {state['health']}",
            )

    def _wait_for_previous_image(self, service, previous) -> None:
        self._stage = "rollback"
        last = "no attempt"
        for _ in range(self._attempts):
            try:
                self._assert_running_previous_image(service, previous)
                return
            except ReleaseError as exc:
                last = exc.message
            self.sleep(self.config.interval_seconds)
        raise ReleaseError(
            "rollback",
            f"{service} did not return to the previous image within "
            f"{self.config.timeout_seconds:g}s (last: {last})",
        )

    def _clients_probe_ok(self, probe) -> bool:
        status = probe.get("status")
        code = probe.get("code")
        content_type = probe.get("content_type")
        return bool(
            (
                status == 401
                and code == "authentication_required"
                and content_type == "application/json"
            )
            or (
                status == 503
                and code == "authentication_api_disabled"
                and content_type == "application/json"
            )
        )

    def _assert_web_proxy(self) -> None:
        clients = self._probe_url("/api/clients/me/", stage="rollback")
        if not self._clients_probe_ok(clients):
            raise ReleaseError(
                "rollback",
                "web proxy did not reach the API through nginx "
                f"(status={clients['status']} "
                f"code={clients['code'] or '-'})",
            )

    def _wait_for_previous_web_proxy(self, previous) -> None:
        last = "no attempt"
        for _ in range(self._attempts):
            try:
                self._assert_running_previous_image("web", previous)
                if not self._web_ready():
                    raise ReleaseError(
                        "rollback", "web root is not ready through nginx"
                    )
                self._assert_web_proxy()
                return
            except ReleaseError as exc:
                last = exc.message
            self.sleep(self.config.interval_seconds)
        raise ReleaseError(
            "rollback",
            "web proxy did not become ready within "
            f"{self.config.timeout_seconds:g}s (last: {last})",
        )

    def _wait_for_previous_service_ready(self, service, previous) -> None:
        last = "no attempt"
        for _ in range(self._attempts):
            try:
                self._assert_running_previous_image(service, previous)
                if service == "celery-worker":
                    self._worker_ping()
                    self._assert_worker_payment_tasks()
                elif service == "celery-beat":
                    self._beat_health()
                    self._assert_beat_schedule()
                return
            except ReleaseError as exc:
                last = exc.message
            self.sleep(self.config.interval_seconds)
        raise ReleaseError(
            "rollback",
            f"{service} did not become ready on the previous image within "
            f"{self.config.timeout_seconds:g}s (last: {last})",
        )

    def _restore_service(
        self, service: str, previous: Mapping[str, object]
    ):
        repository = IMAGE_REPOS[RUNTIME_SERVICES[service]]
        command_error = None
        try:
            self._docker(
                "rollback",
                "tag",
                previous["rollback_tag"],
                f"{repository}:local",
            )
            self._compose(
                "rollback",
                "up",
                "-d",
                "--no-deps",
                "--force-recreate",
                service,
            )
        except Exception as exc:
            command_error = exc
        previous_image_error = None
        if command_error is None:
            try:
                self._wait_for_previous_image(service, previous)
            except ReleaseError as exc:
                previous_image_error = exc
        state = self._safe_service_state(service, stage="rollback")
        image_restored = (
            state.get("status") == "running"
            and state.get("image_id") == previous.get("image_id")
        )
        if not image_restored:
            error = command_error or previous_image_error
            if error is None:
                detail = f"{service} did not return to the previous image"
            else:
                detail = _tail(
                    _sanitize(f"{type(error).__name__}: {error}"),
                    400,
                )
            return False, False, state, detail
        try:
            self._wait_for_previous_service_ready(service, previous)
        except ReleaseError as exc:
            state = self._safe_service_state(service, stage="rollback")
            return (
                True,
                False,
                state,
                _tail(
                    _sanitize(
                        f"{service} image restored but service readiness "
                        f"failed: {exc.message}"
                    ),
                    400,
                ),
            )
        state = self._safe_service_state(service, stage="rollback")
        error = command_error or previous_image_error
        warning = (
            _tail(
                _sanitize(f"{type(error).__name__}: {error}"),
                400,
            )
            if error is not None
            else None
        )
        return True, True, state, warning

    def _refresh_web_proxy(self):
        previous = self._previous.get("web")
        if not previous:
            return (
                False,
                self._safe_service_state("web", stage="rollback"),
                "no previous web image snapshot",
            )
        repository = IMAGE_REPOS["web"]
        command_error = None
        try:
            self._docker(
                "rollback",
                "tag",
                previous["rollback_tag"],
                f"{repository}:local",
            )
            self._compose(
                "rollback",
                "up",
                "-d",
                "--no-deps",
                "--force-recreate",
                "web",
            )
        except Exception as exc:
            command_error = exc
        state = self._safe_service_state("web", stage="rollback")
        restored = (
            state.get("status") == "running"
            and state.get("image_id") == previous.get("image_id")
        )
        if not restored:
            if command_error is None:
                detail = "web proxy container is not running the previous image"
            else:
                detail = _tail(
                    _sanitize(
                        f"{type(command_error).__name__}: {command_error}"
                    ),
                    400,
                )
            return False, state, detail
        try:
            self._wait_for_previous_web_proxy(previous)
        except ReleaseError as exc:
            return False, state, _tail(_sanitize(exc.message), 400)
        if "web" in self._replaced_services:
            self._rolled_back_services.add("web")
            self._rollback_failed_services.pop("web", None)
        warning = (
            _tail(
                _sanitize(
                    f"{type(command_error).__name__}: {command_error}"
                ),
                400,
            )
            if command_error is not None
            else None
        )
        return True, state, warning

    def _sync_local_tags_to_effective(self) -> None:
        for image_key, service in (("api", "api"), ("web", "web")):
            repository = IMAGE_REPOS[image_key]
            state = self._safe_service_state(service, stage="rollback")
            image_id = str(state.get("image_id") or "")
            if not image_id.startswith("sha256:"):
                continue
            try:
                self._docker(
                    "rollback", "tag", image_id, f"{repository}:local"
                )
            except Exception as exc:
                self._rollback_warnings[f"tag-{image_key}"] = _tail(
                    _sanitize(
                        f"{type(exc).__name__}: {exc}"
                    ),
                    400,
                )

    def _collect_service_states(self) -> dict[str, dict[str, object]]:
        return {
            service: self._safe_service_state(service, stage="report")
            for service in RUNTIME_SERVICES
        }

    def _rollback_replaced_services(self) -> None:
        if not self._previous:
            return
        active = [
            service
            for service in ROLLBACK_ORDER
            if service in self._replaced_services
        ]
        if active:
            self._rollback_attempted = True
            self._stage = "rollback"
            print("rolling back replaced images: " + ", ".join(active))
            for service in active:
                previous = self._previous.get(service)
                if not previous:
                    self._rollback_failed_services[service] = (
                        "no previous image snapshot"
                    )
                    continue
                restored, ready, state, detail = self._restore_service(
                    service, previous
                )
                self._service_states[service] = state
                if restored:
                    self._image_restored_services.add(service)
                if restored and ready:
                    self._rolled_back_services.add(service)
                    if detail:
                        self._rollback_warnings[service] = detail
                    print(
                        f"rolled back {service} to "
                        f"{str(previous['image_id'])[:19]}"
                    )
                else:
                    self._rollback_failed_services[service] = detail
                    print(
                        f"rollback failed for {service}: {detail}",
                        file=sys.stderr,
                    )
        previous_api = self._previous.get("api")
        if previous_api:
            api_state = self._safe_service_state("api", stage="rollback")
            if (
                api_state.get("container_id") != previous_api.get("container")
                or api_state.get("image_id") != previous_api.get("image_id")
            ):
                self._proxy_refresh_required = True
                refreshed, state, detail = self._refresh_web_proxy()
                self._service_states["web"] = state
                if refreshed:
                    self._proxy_refreshed = True
                    if detail:
                        self._rollback_warnings["proxy"] = detail
                else:
                    self._proxy_refresh_error = detail or (
                        "web proxy refresh failed"
                    )
                    print(
                        f"web proxy refresh failed after API rollback: "
                        f"{self._proxy_refresh_error}",
                        file=sys.stderr,
                    )
        self._sync_local_tags_to_effective()
        self._service_states = self._collect_service_states()
        self._api_replaced = self._is_replaced("api")
        self._web_replaced = self._is_replaced("web")

    # ----- state -----------------------------------------------------------

    def _record_success(self) -> None:
        state = {
            "environment": self.config.environment,
            "project": self.config.project,
            "sha": self.config.sha,
            "run_id": self.config.run_id,
            "released_at": self.clock().isoformat(),
            "images": self._new_images,
            "runtime_services": {
                service: {
                    "image": image_key,
                    "image_id": self._new_images[image_key]["id"],
                    "release_tag": self._new_images[image_key]["release_tag"],
                    "revision": self.config.sha,
                }
                for service, image_key in RUNTIME_SERVICES.items()
            },
            "previous_images": self._previous,
            "migrations": list(CLIENTS_MIGRATIONS),
            "worker_tasks": list(PAYMENT_WORKER_TASKS),
            "beat_tasks": list(PAYMENT_BEAT_TASKS),
            "backup": {
                key: value
                for key, value in {
                    "file": self._backup_file,
                    "sha256": self._backup_sha256,
                }.items()
                if value
            },
        }
        _atomic_json(self._state_path(), state)
        print(
            f"release state recorded: {self._state_path()} "
            f"api={self._new_images['api']['id'][:19]} "
            f"web={self._new_images['web']['id'][:19]} "
            f"worker={self._new_images['api']['id'][:19]} "
            f"beat={self._new_images['api']['id'][:19]}"
        )

    def _record_failure(self, stage: str, message: str) -> None:
        if self._lock_handle is None:
            return
        try:
            states = self._service_states or self._collect_service_states()
            _atomic_json(
                self.config.state_dir / "last-failure.json",
                {
                    "environment": self.config.environment,
                    "project": self.config.project,
                    "sha": self.config.sha,
                    "run_id": self.config.run_id,
                    "failed_at": self.clock().isoformat(),
                    "stage": stage,
                    "message": _tail(_sanitize(message), 4000),
                    "migration": self._migration_step,
                    "api_replaced": self._is_replaced("api"),
                    "web_replaced": self._is_replaced("web"),
                    "worker_replaced": self._is_replaced("celery-worker"),
                    "beat_replaced": self._is_replaced("celery-beat"),
                    "services_attempted": sorted(self._attempted_services),
                    "services_replaced": sorted(self._replaced_services),
                    "services_image_restored": sorted(
                        self._image_restored_services
                    ),
                    "services_rolled_back": sorted(
                        self._rolled_back_services
                    ),
                    "rollback_failed": dict(self._rollback_failed_services),
                    "rollback_warnings": dict(self._rollback_warnings),
                    "service_states": states,
                    "proxy_refresh_required": self._proxy_refresh_required,
                    "proxy_refreshed": self._proxy_refreshed,
                    "proxy_refresh_error": self._proxy_refresh_error,
                    "image_rollback": (
                        "not-attempted"
                        if not self._rollback_attempted
                        else (
                            "partial"
                            if (
                                self._rollback_failed_services
                                or self._proxy_refresh_error
                            )
                            else "completed"
                        )
                    ),
                },
            )
        except OSError:
            pass

    def _print_failure_state(self) -> None:
        print(
            f"release state: migration={self._migration_step} "
            f"api_replaced={int(self._is_replaced('api'))} "
            f"web_replaced={int(self._is_replaced('web'))} "
            f"worker_replaced={int(self._is_replaced('celery-worker'))} "
            f"beat_replaced={int(self._is_replaced('celery-beat'))}",
            file=sys.stderr,
        )
        if self._rollback_attempted:
            print(
                "image rollback: images_restored="
                + (",".join(sorted(self._image_restored_services)) or "none")
                + " ready="
                + (",".join(sorted(self._rolled_back_services)) or "none")
                + " failed="
                + (",".join(sorted(self._rollback_failed_services)) or "none")
                + f" proxy_refreshed={int(self._proxy_refreshed)}"
                + (
                    f" proxy_error={self._proxy_refresh_error}"
                    if self._proxy_refresh_error
                    else ""
                )
                + "; database migrations are not reverted",
                file=sys.stderr,
            )

    def run(self) -> int:
        try:
            self._validate_paths()
            self._acquire_lock()
            self._preflight()
            self._build()
            self._inspect_new_images()
            self._preserve_previous_images()
            self._backup()
            self._migrate()
            self._start_api()
            self._start_worker()
            self._start_beat()
            self._start_web()
            self._gates()
            self._record_success()
        except ReleaseError as exc:
            self._rollback_replaced_services()
            print(
                f"RELEASE FAILED stage={exc.stage}: {exc.message}",
                file=sys.stderr,
            )
            self._record_failure(exc.stage, exc.message)
            self._print_failure_state()
            return 1
        except Exception as exc:  # keep the operator-facing summary predictable
            stage = self._stage
            self._rollback_replaced_services()
            print(
                f"RELEASE FAILED stage={stage}: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            self._record_failure(stage, f"{type(exc).__name__}: {exc}")
            self._print_failure_state()
            return 1
        finally:
            self._release_lock()
        print("RELEASE OK")
        return 0


def main(env: Mapping[str, str] | None = None) -> int:
    try:
        config = Config.from_env(env or os.environ)
    except ReleaseError as exc:
        print(f"RELEASE FAILED stage=config: {exc.message}", file=sys.stderr)
        return 1
    return Release(config).run()


if __name__ == "__main__":
    sys.exit(main())
