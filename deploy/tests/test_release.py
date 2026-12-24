import ast
import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from deploy.release import (  # noqa: E402
    BEAT_SCHEDULE_PROBE,
    CLIENTS_MIGRATIONS,
    EXPECTED_SCHEMA,
    PAYMENT_BEAT_TASKS,
    PAYMENT_WORKER_TASKS,
    PUBLISH_ORDER,
    ROLLBACK_ORDER,
    RUNTIME_SERVICES,
    Config,
    Release,
    Result,
)

SHA = "a" * 40


def command(argv):
    if "compose" not in argv:
        return []
    rest = argv[argv.index("compose") + 1 :]
    index = 0
    while index < len(rest):
        token = rest[index]
        if token in ("--project-name", "--env-file", "--file", "--ansi"):
            index += 2
            continue
        if token.startswith("--"):
            index += 1
            continue
        return rest[index:]
    return []


def exec_service(rest):
    if not rest or rest[0] != "exec":
        return None
    index = 1
    while index < len(rest) and rest[index].startswith("-"):
        index += 1
    return rest[index] if index < len(rest) else None


def run_service(rest):
    if not rest or rest[0] != "run":
        return None
    index = 1
    while index < len(rest):
        token = rest[index]
        if token in ("--rm", "--no-deps"):
            index += 1
            continue
        if token == "--entrypoint":
            index += 2
            continue
        return token
    return None


def applied_migrations():
    return "".join(f"[X] {name}\n" for name in CLIENTS_MIGRATIONS).encode()


def probe_imports_validate_helper(probe):
    tree = ast.parse(probe)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module == "config.beat_snapshot"
            and any(
                alias.name == "validate_beat_snapshot"
                for alias in node.names
            )
        ):
            return True
    return False


class FakeDocker:
    def __init__(self, sha=SHA):
        self.sha = sha
        self.calls = []
        self.probe_direct = "ok"
        self.probe_web_clients = "ok"
        self.up_calls = []
        self.services = list(RUNTIME_SERVICES)
        self.containers = {
            "api": "api_old",
            "web": "web_old",
            "celery-worker": "worker_old",
            "celery-beat": "beat_old",
            "db": "dbcid",
        }
        self.container_services = {
            "api_old": "api",
            "web_old": "web",
            "worker_old": "celery-worker",
            "beat_old": "celery-beat",
        }
        self.new_image_ids = {
            "api": "sha256:apinew",
            "web": "sha256:webnew",
        }
        self.old_image_ids = {
            "api": "sha256:apiold",
            "web": "sha256:webold",
            "celery-worker": "sha256:workerold",
            "celery-beat": "sha256:beatold",
        }
        self.service_images = dict(self.old_image_ids)
        self.tags = {
            "amante-picanha-api:local": self.old_image_ids["api"],
            "amante-picanha-web:local": self.old_image_ids["web"],
        }
        self.up_counts = {service: 0 for service in self.services}
        self.stale_services = set()
        self.fail_up_counts = {}
        self.worker_ping_failing = False
        self.worker_registered_failing = False
        self.worker_wrong_responder = False
        self.missing_worker_tasks = set()
        self.worker_hostname = "worker_old"
        self.rollback_worker_ping_failing = False
        self.rollback_worker_registered_failing = False
        self.beat_health_failing = False
        self.beat_schedule_failing = False
        self.beat_process_failing = False
        self.beat_snapshot_missing_timestamp = False
        self.beat_snapshot_stale = False
        self.beat_snapshot_new_process_old_snapshot = False
        self.beat_snapshot_process_mismatch = False
        self.rollback_beat_health_failing = False
        self.rollback_beat_snapshot_missing_timestamp = False
        self.rollback_beat_snapshot_stale = False
        self.rollback_beat_snapshot_predates_process = False
        self.rollback_beat_process_failing = False
        self.rollback_beat_probe_succeeded = False
        self.missing_beat_tasks = set()
        self.disabled_beat_tasks = set()
        self.wrong_timing_beat_tasks = set()
        self.unloaded_beat_tasks = set()
        self.unscheduled_beat_tasks = set()
        self.up_replaces_then_fails = {}
        self.new_image_up_services = set()
        self.service_health = {
            service: "healthy" for service in self.services
        }
        self.unhealthy_services = set()
        self.beat_scheduler = (
            "django_celery_beat.schedulers:DatabaseScheduler"
        )
        self.web_upstream_api = self.containers["api"]

    def run(self, argv, *, env=None, stdout=None, stdin=None, timeout=None):
        return self(argv, env=env, stdout=stdout, stdin=stdin, timeout=timeout)

    def __call__(self, argv, *, env=None, stdout=None, stdin=None, timeout=None):
        self.calls.append(list(argv))
        return self.handle(list(argv), stdout)

    def handle(self, argv, stdout):
        if argv[0].endswith("git"):
            if "rev-parse" in argv:
                return Result(0, (self.sha + "\n").encode())
            if "status" in argv:
                return Result(0, b"")
            if "merge-base" in argv:
                return Result(1, b"")
            return Result(1, b"", b"unexpected git command")

        rest = command(argv)
        if rest:
            return self.compose(rest, stdout)

        if argv[0].endswith("docker"):
            return self.docker(argv)
        return Result(1, b"", b"unexpected executable")

    def image_for_tag(self, tag):
        if tag in self.tags:
            return self.tags[tag]
        if tag.startswith("sha256:"):
            return tag
        return None

    def revision_for_image(self, image_id):
        if image_id in self.new_image_ids.values():
            return self.sha
        return "b" * 40

    def service_is_new(self, service):
        return (
            self.service_images.get(service)
            == self.new_image_ids[RUNTIME_SERVICES[service]]
        )

    def docker(self, argv):
        if argv[1] == "version":
            return Result(0, b"29.0.0\n")
        if argv[1:3] in (["volume", "inspect"], ["network", "inspect"]):
            return Result(0, b"[]")
        if argv[1] == "tag":
            source = self.image_for_tag(argv[2])
            if source is None:
                return Result(1, b"", b"unknown source image")
            self.tags[argv[3]] = source
            return Result(0, b"")
        if argv[1:3] == ["image", "inspect"]:
            fmt = argv[4]
            tag = argv[-1]
            identifier = self.image_for_tag(tag)
            if identifier is None:
                return Result(1, b"", b"No such image")
            if "Config.Labels" in fmt:
                return Result(
                    0,
                    f"{identifier}|{self.revision_for_image(identifier)}\n".encode(),
                )
            return Result(0, (identifier + "\n").encode())
        if argv[1] == "inspect":
            fmt = argv[3]
            container = argv[-1]
            service = self.container_services.get(container)
            if service is None:
                return Result(1, b"", b"No such container")
            image_id = self.service_images[service]
            if ".Config.Image" in fmt:
                image_name = (
                    f"amante-picanha-{RUNTIME_SERVICES[service]}:local"
                )
                return Result(
                    0,
                    f"{image_id}|{image_name}|running\n".encode(),
                )
            if "org.opencontainers.image.revision" in fmt:
                revision = self.revision_for_image(image_id)
                health = (
                    "unhealthy"
                    if (
                        service in self.unhealthy_services
                        and self.service_is_new(service)
                    )
                    else self.service_health.get(service, "healthy")
                )
                return Result(
                    0,
                    f"running|{health}|{revision}|{image_id}\n".encode(),
                )
            return Result(0, f"running|{self.sha}|{image_id}\n".encode())
        return Result(1, b"", b"unexpected docker command")

    def compose(self, rest, stdout):
        if rest[0] == "config":
            return Result(0, b"")
        if rest[0] == "build":
            self.tags["amante-picanha-api:local"] = self.new_image_ids["api"]
            self.tags["amante-picanha-web:local"] = self.new_image_ids["web"]
            return Result(0, b"")
        if rest[0] == "ps":
            service = rest[-1]
            container = self.containers.get(service)
            if not container:
                return Result(0, b"")
            return Result(0, (container + "\n").encode())
        if rest[0] == "up":
            service = rest[-1]
            self.up_calls.append(service)
            self.up_counts[service] = self.up_counts.get(service, 0) + 1
            count = self.up_counts[service]
            if count in self.fail_up_counts.get(service, set()):
                return Result(
                    1, b"", f"compose up failed for {service}".encode()
                )
            if service in self.services:
                if service not in self.stale_services:
                    image_key = RUNTIME_SERVICES[service]
                    local_tag = f"amante-picanha-{image_key}:local"
                    image_id = self.tags.get(
                        local_tag, self.new_image_ids[image_key]
                    )
                    self.service_images[service] = image_id
                    if image_id == self.new_image_ids[image_key]:
                        self.new_image_up_services.add(service)
                container_id = f"{service}_{count}"
                self.containers[service] = container_id
                self.container_services[container_id] = service
                if service == "web":
                    self.web_upstream_api = self.containers.get("api")
                if service == "celery-worker":
                    self.worker_hostname = container_id
            if count in self.up_replaces_then_fails.get(service, set()):
                return Result(
                    1,
                    b"",
                    (
                        f"compose up failed after recreating {service}"
                    ).encode(),
                )
            return Result(0, b"")
        if rest[0] == "exec":
            return self.exec_command(rest, stdout)
        if rest[0] == "run":
            return self.run_command(rest)
        return Result(1, b"", b"unexpected compose command")

    def exec_command(self, rest, stdout):
        service = exec_service(rest)
        if service == "db":
            shell = rest[-1]
            if "pg_isready" in shell:
                return Result(0, b"")
            if "printf" in shell:
                return Result(0, b"testdb")
            if "pg_dump" in shell:
                if stdout is not None:
                    stdout.write(b"PGDMP-test-backup")
                return Result(0, b"")
            if "pg_restore" in shell or "pg_restore" in rest:
                return Result(0, b"; Archive created\n")
            if "psql" in shell:
                return Result(0, (EXPECTED_SCHEMA + "\n").encode())
            return Result(1, b"", b"unexpected db command")
        if service == "api":
            args = rest[rest.index("api") + 1 :]
            if "manage.py" in args:
                index = args.index("manage.py")
                manage = args[index + 1 :]
                if "migrate" in manage and "--check" in manage:
                    return Result(0, b"")
                if "shell" in manage:
                    return Result(0, b"MeView\n")
                if "showmigrations" in manage:
                    return Result(0, applied_migrations())
                return Result(0, b"")
            if "-c" in args:
                code = args[args.index("-c") + 1]
                if "resolve(" in code:
                    return Result(0, b"MeView\n")
                url = args[-1]
                return Result(0, self.probe_output(url))
            return Result(1, b"", b"unexpected api exec")
        if service == "celery-worker":
            args = rest[rest.index("celery-worker") + 1 :]
            if args[:2] == ["python", "-c"] and any(
                "gethostname" in arg or "socket" in arg for arg in args
            ):
                return Result(0, (self.worker_hostname + "\n").encode())
            if args[:2] == ["sh", "-c"] and "hostname" in args[-1]:
                return Result(0, (self.worker_hostname + "\n").encode())
            if "inspect" in args:
                destination = None
                if "--destination" in args:
                    destination = args[args.index("--destination") + 1]
                elif "-d" in args:
                    destination = args[args.index("-d") + 1]
                target = f"celery@{self.worker_hostname}"
                is_new = (
                    self.service_images.get("celery-worker")
                    == self.new_image_ids["api"]
                )
                ping_failing = (
                    self.worker_ping_failing
                    if is_new
                    else self.rollback_worker_ping_failing
                )
                registered_failing = (
                    self.worker_registered_failing
                    if is_new
                    else self.rollback_worker_registered_failing
                )
                node = (
                    "celery@wrong-worker"
                    if is_new and self.worker_wrong_responder
                    else (destination or target)
                )
                if "ping" in args:
                    if ping_failing:
                        return Result(1, b"", b"Error: No nodes replied")
                    payload = {node: {"ok": "pong"}}
                elif "registered" in args:
                    if registered_failing:
                        return Result(1, b"", b"Error: No nodes replied")
                    tasks = [
                        name
                        for name in PAYMENT_WORKER_TASKS
                        if (not is_new or name not in self.missing_worker_tasks)
                    ]
                    payload = {node: tasks}
                else:
                    return Result(1, b"", b"unexpected worker inspect")
                if "--json" in args or "-j" in args:
                    return Result(0, json.dumps(payload).encode())
                if "ping" in args:
                    return Result(
                        0, f"->  {node}: OK\n    pong\n".encode()
                    )
                body = f"->  {node}: OK\n" + "".join(
                    f"    {name}\n" for name in payload[node]
                )
                return Result(0, body.encode())
            return Result(1, b"", b"unexpected worker exec")
        if service == "celery-beat":
            args = rest[rest.index("celery-beat") + 1 :]
            is_new = (
                self.service_images.get("celery-beat")
                == self.new_image_ids["api"]
            )
            if args[0] == "sh" and "kill -0" in args[-1]:
                health_failing = (
                    self.beat_health_failing
                    if is_new
                    else self.rollback_beat_health_failing
                )
                if health_failing:
                    return Result(1, b"", b"process not running")
                return Result(0, b"")
            if args[0] == "python" and any(
                "beat_snapshot" in arg or "PeriodicTask" in arg
                for arg in args
            ):
                probe_code = (
                    args[args.index("-c") + 1] if "-c" in args else ""
                )
                # The 440d9dc image has config.beat_snapshot without
                # validate_beat_snapshot; importing that name fails there.
                if (
                    not is_new
                    and probe_code
                    and probe_imports_validate_helper(probe_code)
                ):
                    return Result(
                        1,
                        b"",
                        b"ImportError: cannot import name "
                        b"'validate_beat_snapshot' from "
                        b"'config.beat_snapshot' (440d9dc image)",
                    )
                if is_new and self.beat_schedule_failing:
                    return Result(1, b"", b"cannot inspect schedule")
                task_to_name = {
                    "payments.tasks.reconcile_pending_payments": (
                        "payments_reconcile_pending"
                    ),
                    "payments.tasks.cleanup_payment_webhook_events": (
                        "payments_cleanup_webhooks"
                    ),
                }
                names = sorted(task_to_name.values())
                db_rows = []
                configured = []
                loaded = []
                for name, task in sorted(
                    (v, k) for k, v in task_to_name.items()
                ):
                    if is_new and task in self.missing_beat_tasks:
                        continue
                    db_rows.append(name)
                    if is_new and (
                        task in self.disabled_beat_tasks
                        or task in self.wrong_timing_beat_tasks
                    ):
                        continue
                    configured.append(name)
                    if is_new and (
                        task in self.unloaded_beat_tasks
                        or task in self.unscheduled_beat_tasks
                    ):
                        continue
                    loaded.append(name)
                expected = sorted(task_to_name)
                timestamp_ok = not (
                    (is_new and self.beat_snapshot_missing_timestamp)
                    or (
                        not is_new
                        and self.rollback_beat_snapshot_missing_timestamp
                    )
                )
                fresh = timestamp_ok and not (
                    (is_new and self.beat_snapshot_stale)
                    or (not is_new and self.rollback_beat_snapshot_stale)
                )
                started_ok = timestamp_ok and not (
                    is_new and self.beat_snapshot_new_process_old_snapshot
                )
                if not is_new and self.rollback_beat_snapshot_predates_process:
                    started_ok = False
                process_identity_ok = not (
                    (
                        is_new
                        and (
                            self.beat_process_failing
                            or self.beat_snapshot_process_mismatch
                        )
                    )
                    or (not is_new and self.rollback_beat_process_failing)
                )
                age = "5.000" if fresh else "3600.000"
                all_ok = (
                    timestamp_ok
                    and fresh
                    and started_ok
                    and process_identity_ok
                )
                if not is_new and all_ok:
                    self.rollback_beat_probe_succeeded = True
                return Result(
                    0,
                    (
                        f"SCHEDULER={self.beat_scheduler}\n"
                        f"EXPECTED_NAMES={','.join(names)}\n"
                        f"EXPECTED={','.join(expected)}\n"
                        f"DB_ROWS={','.join(db_rows)}\n"
                        f"CONFIGURED={','.join(configured)}\n"
                        f"DB_CONFIG_OK=1\n"
                        f"SETTINGS_OK=1\n"
                        f"EXTRA_DB=\n"
                        f"LOADED={','.join(loaded)}\n"
                        f"LOADED_MISMATCH=\n"
                        f"SNAPSHOT_TIMESTAMP_OK={'1' if timestamp_ok else '0'}\n"
                        f"SNAPSHOT_FRESH_OK={'1' if fresh else '0'}\n"
                        f"SNAPSHOT_PROCESS_OK={'1' if process_identity_ok else '0'}\n"
                        f"SNAPSHOT_STARTED_OK={'1' if started_ok else '0'}\n"
                        f"SNAPSHOT_AGE_SECONDS={age}\n"
                        f"PROCESS_OK={'1' if all_ok else '0'}\n"
                        f"SNAPSHOT_VALIDATOR="
                        f"{'native' if is_new else 'legacy_compat'}\n"
                        f"SNAPSHOT_SCHEDULER={self.beat_scheduler}\n"
                    ).encode(),
                )
            return Result(1, b"", b"unexpected beat exec")
        return Result(1, b"", b"unexpected exec service")

    def probe_output(self, url):
        if url.startswith("http://127.0.0.1:8000/api/clients/me/"):
            if self.probe_direct == "failed":
                return b"STATUS=500\nCONTENT_TYPE=text/html\nCODE=\nHAS_ROOT=0\nHAS_CSRF=0\n"
            return (
                b"STATUS=401\nCONTENT_TYPE=application/json\n"
                b"CODE=authentication_required\nHAS_ROOT=0\nHAS_CSRF=0\n"
            )
        if self.probe_web_clients == "404" and url.startswith(
            "http://web/api/clients/me/"
        ):
            return (
                b"STATUS=404\nCONTENT_TYPE=text/html\n"
                b"CODE=\nHAS_ROOT=0\nHAS_CSRF=0\n"
            )
        if url.startswith("http://web/"):
            if self.probe_web_clients == "404" and url.startswith(
                "http://web/api/clients/me/"
            ):
                return (
                    b"STATUS=404\nCONTENT_TYPE=text/html\n"
                    b"CODE=\nHAS_ROOT=0\nHAS_CSRF=0\n"
                )
            if "/api/" in url and (
                self.web_upstream_api != self.containers.get("api")
            ):
                return (
                    b"STATUS=502\nCONTENT_TYPE=text/html\n"
                    b"CODE=\nHAS_ROOT=0\nHAS_CSRF=0\n"
                )
            if url.rstrip("/") == "http://web":
                return (
                    b"STATUS=200\nCONTENT_TYPE=text/html\n"
                    b"CODE=\nHAS_ROOT=1\nHAS_CSRF=0\n"
                )
            if "api/accounts/csrf" in url:
                return (
                    b"STATUS=200\nCONTENT_TYPE=application/json\n"
                    b"CODE=\nHAS_ROOT=0\nHAS_CSRF=1\n"
                )
            if "api/auth/browser/v1/config" in url:
                return (
                    b"STATUS=200\nCONTENT_TYPE=application/json\n"
                    b"CODE=\nHAS_ROOT=0\nHAS_CSRF=0\n"
                )
            return (
                b"STATUS=401\nCONTENT_TYPE=application/json\n"
                b"CODE=authentication_required\nHAS_ROOT=0\nHAS_CSRF=0\n"
            )
        return b"STATUS=500\nCONTENT_TYPE=text/html\nCODE=\nHAS_ROOT=0\nHAS_CSRF=0\n"

    def run_command(self, rest):
        service = run_service(rest)
        if service != "api":
            return Result(1, b"", b"unexpected run service")
        args = rest[rest.index("api") + 1 :]
        if not args:
            return Result(0, b"")
        if args[0] == "-c":
            code = args[1]
            if "resolve(" in code:
                return Result(0, b"MeView\n")
            if "DATABASES" in code:
                return Result(0, b"testdb\n")
            return Result(0, b"")
        if args[0] == "manage.py":
            manage = args[1:]
            if "check" in manage:
                return Result(0, b"System check identified no issues")
            if "makemigrations" in manage:
                return Result(0, b"No changes detected")
            if "migrate" in manage:
                if "--plan" in manage:
                    return Result(0, b"clients\n   0001_initial\n")
                if "--check" in manage:
                    return Result(0, b"")
                return Result(0, b"Applying clients.0001_initial... OK")
            if "showmigrations" in manage:
                return Result(0, applied_migrations())
            if "shell" in manage:
                if any("DATABASES" in arg for arg in manage):
                    return Result(0, b"testdb\n")
                return Result(0, b"MeView\n")
        return Result(1, b"", b"unexpected api run")


class ReleaseTests(unittest.TestCase):
    def make_release(self, tmp, fake=None, **overrides):
        root = Path(tmp)
        source = root / "source"
        source.mkdir(exist_ok=True)
        (source / "compose.yaml").write_text("services: {}\n")
        ops = root / "ops"
        ops.mkdir(exist_ok=True)
        env_file = root / "ops.env"
        env_file.write_text(
            "POSTGRES_DB=testdb\n"
            "POSTGRES_PASSWORD=super-secret-value\n"
            "DJANGO_ALLOWED_HOSTS=rehearsal.invalid,localhost\n"
        )
        os.chmod(env_file, 0o600)
        values = dict(
            source=source,
            ops_dir=ops,
            env_file=env_file,
            project="testproj",
            sha=SHA,
            environment="test",
            backup_dir=root / "backups",
            state_dir=root / "state",
            run_id="run-1",
            timeout_seconds=1,
            interval_seconds=10,
        )
        values.update(overrides)
        fake = fake or FakeDocker()
        release = Release(
            Config(**values),
            runner=fake,
            clock=lambda: datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc),
            sleep=lambda _seconds: None,
        )
        return release, fake, root

    def run_release(self, release):
        output = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = release.run()
        return code, output.getvalue(), errors.getvalue()

    def test_success_builds_backs_up_migrates_then_publishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(tmp)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 0, errors)
            self.assertIn("RELEASE OK", output)
            commands = [" ".join(call) for call in fake.calls]
            build = next(item for item in commands if " build " in item)
            backup = next(item for item in commands if "pg_dump" in item)
            migrate = next(
                item
                for item in commands
                if "manage.py migrate --noinput" in item
            )
            api_up = next(
                item for item in commands if "up -d --no-deps --force-recreate api" in item
            )
            web_up = next(
                item for item in commands if "up -d --no-deps --force-recreate web" in item
            )
            self.assertLess(commands.index(build), commands.index(backup))
            self.assertLess(commands.index(backup), commands.index(migrate))
            self.assertLess(commands.index(migrate), commands.index(api_up))
            self.assertLess(commands.index(api_up), commands.index(web_up))
            self.assertIn(f"GIT_SHA={SHA}", build)

            state = json.loads((root / "state" / "state.json").read_text())
            self.assertEqual(state["sha"], SHA)
            self.assertEqual(state["images"]["api"]["release_tag"], f"amante-picanha-api:git-{SHA}")
            self.assertTrue(Path(state["backup"]["file"]).is_file())
            self.assertEqual(stat.S_IMODE(Path(state["backup"]["file"]).stat().st_mode), 0o600)
            self.assertTrue(state["previous_images"]["api"]["rollback_tag"].startswith("amante-picanha-api:rollback-"))

            for call in fake.calls:
                self.assertNotIn("--remove-orphans", call)
                self.assertNotIn("down", call)
                self.assertNotIn("-v", call)
                self.assertNotIn("reset", call)
                self.assertNotIn("clean", call)
            for call in fake.calls:
                if "compose" in call:
                    self.assertIn("--project-name", call)
                    self.assertIn("testproj", call)
                    self.assertIn("--env-file", call)
            self.assertNotIn("super-secret-value", output + errors)

    def test_transient_build_failure_is_retried_before_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            build_attempts = []

            def flaky_build(argv, stdout):
                if command(argv)[:1] == ["build"]:
                    build_attempts.append(1)
                    if len(build_attempts) == 1:
                        return Result(
                            1,
                            b"",
                            b"failed to resolve source metadata: i/o timeout",
                        )
                return FakeDocker.handle(fake, argv, stdout)

            class Runner(FakeDocker):
                def handle(self, argv, stdout):
                    return flaky_build(argv, stdout)

            release, fake, root = self.make_release(tmp, fake=Runner())
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 0, errors)
            self.assertEqual(len(build_attempts), 2)
            self.assertIn("RELEASE OK", output)
            self.assertTrue((root / "state" / "state.json").is_file())
            self.assertIn("web", fake.up_calls)

    def test_build_failure_touches_no_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()

            def fail_build(argv, stdout):
                if command(argv)[:1] == ["build"]:
                    return Result(1, b"", b"build failed")
                return FakeDocker.handle(fake, argv, stdout)

            class Runner(FakeDocker):
                def handle(self, argv, stdout):
                    return fail_build(argv, stdout)

            release, fake, root = self.make_release(tmp, fake=Runner())
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=build", errors)
            build_calls = [
                call for call in fake.calls if command(call)[:1] == ["build"]
            ]
            self.assertEqual(len(build_calls), 3)
            joined = [" ".join(call) for call in fake.calls]
            self.assertFalse(any("pg_dump" in item for item in joined))
            self.assertFalse(any(" manage.py migrate" in item for item in joined))
            self.assertFalse(any(" up -d " in item for item in joined))
            self.assertFalse((root / "state" / "state.json").exists())
            failure = json.loads((root / "state" / "last-failure.json").read_text())
            self.assertEqual(failure["stage"], "build")
            self.assertEqual(failure["sha"], SHA)

    def test_backup_failure_prevents_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()

            def fail_backup(argv, stdout):
                rest = command(argv)
                if exec_service(rest) == "db" and "pg_dump" in rest[-1]:
                    return Result(2, b"", b"pg_dump failed")
                return FakeDocker.handle(fake, argv, stdout)

            class Runner(FakeDocker):
                def handle(self, argv, stdout):
                    return fail_backup(argv, stdout)

            release, fake, root = self.make_release(tmp, fake=Runner())
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=backup", errors)
            joined = [" ".join(call) for call in fake.calls]
            self.assertFalse(any("manage.py migrate --noinput" in item for item in joined))
            self.assertFalse(any(" up -d " in item for item in joined))
            self.assertFalse((root / "state" / "state.json").exists())

    def test_migration_failure_prevents_api_and_frontend(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()

            def fail_migration(argv, stdout):
                rest = command(argv)
                if run_service(rest) == "api":
                    args = rest[rest.index("api") + 1 :]
                    if "migrate" in args and "--noinput" in args:
                        return Result(1, b"", b"migration failed")
                return FakeDocker.handle(fake, argv, stdout)

            class Runner(FakeDocker):
                def handle(self, argv, stdout):
                    return fail_migration(argv, stdout)

            release, fake, root = self.make_release(tmp, fake=Runner())
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=migrate", errors)
            joined = [" ".join(call) for call in fake.calls]
            self.assertFalse(any(" up -d " in item for item in joined))
            self.assertFalse(any("up -d --no-deps --force-recreate web" in item for item in joined))
            self.assertFalse((root / "state" / "state.json").exists())

    def test_api_readiness_failure_prevents_frontend(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.probe_direct = "failed"
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=api-readiness", errors)
            self.assertNotIn("web", fake.new_image_up_services)
            self.assertFalse((root / "state" / "state.json").exists())
            self.assertEqual(
                fake.service_images["api"], fake.old_image_ids["api"]
            )
            self.assertEqual(
                fake.service_images["web"], fake.old_image_ids["web"]
            )
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertTrue(failure["proxy_refreshed"])

    def test_proxy_failure_makes_release_red(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.probe_web_clients = "404"
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=gates", errors)
            self.assertIn("clients endpoint", errors)
            self.assertIn("web", fake.up_calls)
            self.assertFalse((root / "state" / "state.json").exists())

    def test_older_revision_is_refused_before_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(tmp)
            (root / "state").mkdir()
            (root / "state" / "state.json").write_text(
                json.dumps({"sha": "b" * 40})
            )
            fake.handle = lambda argv, stdout: (
                Result(0, b"")
                if "merge-base" in argv
                else FakeDocker.handle(fake, argv, stdout)
            )
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("older revision", errors)
            self.assertFalse(any(" compose build " in " ".join(call) for call in fake.calls))
            self.assertFalse((root / "state" / "state.json").read_text() == "")

    def test_env_file_permissions_are_checked_before_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(tmp)
            os.chmod(release.config.env_file, 0o644)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("group/others", errors)
            self.assertEqual(fake.calls, [])

    def test_backup_outside_checkout_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(
                tmp, backup_dir=Path(tmp) / "source" / "backups"
            )
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("outside the release", errors)
            self.assertEqual(fake.calls, [])

    def test_second_run_uses_a_distinct_backup_and_preserves_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(tmp)
            code, _, errors = self.run_release(release)
            self.assertEqual(code, 0, errors)

            second, fake2, _ = self.make_release(
                tmp, run_id="run-2"
            )
            code, _, errors = self.run_release(second)
            self.assertEqual(code, 0, errors)

            backups = sorted((root / "backups").glob("*.dump"))
            self.assertEqual(len(backups), 2)
            self.assertEqual(len({path.name for path in backups}), 2)

    def test_success_publishes_api_worker_beat_web_in_order_and_records_service_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(tmp)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 0, errors)
            self.assertIn("worker ready", output)
            self.assertIn("beat ready", output)
            self.assertEqual(fake.up_calls, list(PUBLISH_ORDER))
            joined = [" ".join(call) for call in fake.calls]
            for service in ("db", "redis", "minio", "cloudflared"):
                self.assertFalse(
                    any(
                        f" up " in item and item.endswith(service)
                        for item in joined
                    ),
                    f"{service} must not be recreated",
                )
            rollback_tags = [
                call[-1]
                for call in fake.calls
                if len(call) > 3
                and call[0].endswith("docker")
                and call[1] == "tag"
                and ":rollback-" in call[-1]
            ]
            self.assertEqual(len(rollback_tags), 4)
            for service in RUNTIME_SERVICES:
                self.assertTrue(
                    any(f":rollback-{service}-" in tag for tag in rollback_tags),
                    rollback_tags,
                )

            state = json.loads((root / "state" / "state.json").read_text())
            self.assertEqual(set(state["runtime_services"]), set(RUNTIME_SERVICES))
            self.assertEqual(
                set(state["previous_images"]), set(RUNTIME_SERVICES)
            )
            for service in ("celery-worker", "celery-beat"):
                self.assertEqual(
                    state["runtime_services"][service]["image_id"],
                    state["images"]["api"]["id"],
                )
                self.assertEqual(
                    state["previous_images"][service]["image_id"],
                    fake.old_image_ids[service],
                )
            self.assertEqual(
                state["previous_images"]["celery-worker"]["image_id"],
                fake.old_image_ids["celery-worker"],
            )
            self.assertEqual(state["worker_tasks"], list(PAYMENT_WORKER_TASKS))
            self.assertEqual(state["beat_tasks"], list(PAYMENT_BEAT_TASKS))

    def test_stale_worker_image_fails_and_rolls_back_api_and_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.stale_services.add("celery-worker")
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=worker-readiness", errors)
            self.assertNotIn("web", fake.new_image_up_services)
            self.assertFalse((root / "state" / "state.json").exists())
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["stage"], "worker-readiness")
            self.assertEqual(failure["migration"], "completed")
            self.assertIn("api", failure["services_replaced"])
            self.assertIn("celery-worker", failure["services_replaced"])
            self.assertIn("api", failure["services_rolled_back"])
            self.assertTrue(failure["proxy_refreshed"])
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertFalse(failure["api_replaced"])
            self.assertEqual(fake.service_images["api"], fake.old_image_ids["api"])
            self.assertEqual(
                fake.service_images["celery-worker"],
                fake.old_image_ids["celery-worker"],
            )
            self.assertEqual(
                fake.service_images["web"], fake.old_image_ids["web"]
            )
            self.assertIn("database migrations are not reverted", errors)

    def test_beat_schedule_missing_payment_tasks_fails_and_rolls_back_three_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.unscheduled_beat_tasks.add(PAYMENT_BEAT_TASKS[0])
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            self.assertIn("effective beat schedule", errors)
            self.assertNotIn("web", fake.new_image_up_services)
            self.assertEqual(
                fake.up_calls,
                list(PUBLISH_ORDER[:3]) + list(ROLLBACK_ORDER[1:]) + ["web"],
            )
            self.assertEqual(fake.service_images["api"], fake.old_image_ids["api"])
            self.assertEqual(
                fake.service_images["celery-worker"],
                fake.old_image_ids["celery-worker"],
            )
            self.assertEqual(
                fake.service_images["celery-beat"],
                fake.old_image_ids["celery-beat"],
            )
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["services_rolled_back"], [
                "api",
                "celery-beat",
                "celery-worker",
            ])

    def test_stale_beat_image_fails_and_rolls_back_api_worker_and_beat(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.stale_services.add("celery-beat")
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            self.assertNotIn("web", fake.new_image_up_services)
            self.assertEqual(
                fake.service_images["celery-beat"],
                fake.old_image_ids["celery-beat"],
            )
            self.assertEqual(
                fake.service_images["web"], fake.old_image_ids["web"]
            )
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["stage"], "beat-readiness")
            self.assertEqual(failure["migration"], "completed")
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertEqual(failure["services_rolled_back"], [
                "api",
                "celery-beat",
                "celery-worker",
            ])

    def test_worker_and_beat_healthcheck_failures_block_publication(self):
        for failure_kind in (
            "worker_ping",
            "worker_registered",
            "beat_health",
        ):
            with self.subTest(failure_kind=failure_kind):
                with tempfile.TemporaryDirectory() as tmp:
                    fake = FakeDocker()
                    if failure_kind == "worker_ping":
                        fake.worker_ping_failing = True
                        expected_stage = "worker-readiness"
                    elif failure_kind == "worker_registered":
                        fake.worker_registered_failing = True
                        expected_stage = "worker-readiness"
                    else:
                        fake.beat_health_failing = True
                        expected_stage = "beat-readiness"
                    release, fake, root = self.make_release(tmp, fake=fake)
                    code, output, errors = self.run_release(release)

                    self.assertEqual(code, 1)
                    self.assertIn(f"stage={expected_stage}", errors)
                    self.assertNotIn("web", fake.new_image_up_services)
                    self.assertFalse((root / "state" / "state.json").exists())
                    failure = json.loads(
                        (root / "state" / "last-failure.json").read_text()
                    )
                    self.assertEqual(failure["stage"], expected_stage)
                    self.assertEqual(failure["migration"], "completed")
                    self.assertEqual(failure["image_rollback"], "completed")

    def test_partial_rollback_failure_is_reported_separately_from_applied_migrations(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.beat_health_failing = True
            fake.fail_up_counts["api"] = {2}
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("release state: migration=completed", errors)
            self.assertIn("image rollback:", errors)
            self.assertIn("database migrations are not reverted", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["migration"], "completed")
            self.assertEqual(failure["image_rollback"], "partial")
            self.assertEqual(failure["services_rolled_back"], [
                "celery-beat",
                "celery-worker",
            ])
            self.assertIn("api", failure["rollback_failed"])
            self.assertTrue(failure["api_replaced"])
            self.assertEqual(fake.service_images["api"], fake.new_image_ids["api"])
            self.assertEqual(
                fake.service_images["celery-worker"],
                fake.old_image_ids["celery-worker"],
            )
            self.assertEqual(
                fake.service_images["celery-beat"],
                fake.old_image_ids["celery-beat"],
            )

    def test_same_revision_release_is_idempotent_and_still_updates_worker_and_beat(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, fake, root = self.make_release(tmp, run_id="run-1")
            code, _, errors = self.run_release(first)
            self.assertEqual(code, 0, errors)
            second, fake2, _ = self.make_release(tmp, run_id="run-2")
            code2, _, errors2 = self.run_release(second)
            self.assertEqual(code2, 0, errors2)
            self.assertEqual(fake.up_calls, list(PUBLISH_ORDER))
            self.assertEqual(fake2.up_calls, list(PUBLISH_ORDER))
            backups = sorted((root / "backups").glob("*.dump"))
            self.assertEqual(len(backups), 2)
            self.assertEqual(
                len({path.name for path in backups}),
                2,
            )
            state = json.loads((root / "state" / "state.json").read_text())
            self.assertEqual(state["run_id"], "run-2")
            self.assertEqual(
                set(state["runtime_services"]), set(RUNTIME_SERVICES)
            )

    def test_real_compose_exposes_worker_and_beat_with_shared_api_image_and_healthchecks(self):
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        self.assertIn("x-api-common:", compose)
        self.assertIn("image: amante-picanha-api:local", compose)
        for service in ("api", "celery-worker", "celery-beat"):
            match = re.search(
                rf"^  {service}:\n(?P<body>(?:    .*\n|\n)+)",
                compose,
                re.M,
            )
            self.assertIsNotNone(match, service)
            self.assertIn("<<: *api-common", match.group("body"))
            self.assertIn("healthcheck:", match.group("body"))
        worker = re.search(
            r"^  celery-worker:\n(?P<body>(?:    .*\n|\n)+)",
            compose,
            re.M,
        ).group("body")
        beat = re.search(
            r"^  celery-beat:\n(?P<body>(?:    .*\n|\n)+)",
            compose,
            re.M,
        ).group("body")
        self.assertIn('"worker"', worker)
        self.assertIn('"beat"', beat)
        self.assertIn(
            "django_celery_beat.schedulers:DatabaseScheduler", beat
        )
        tasks_text = (ROOT / "api" / "payments" / "tasks.py").read_text(
            encoding="utf-8"
        )
        settings_text = (ROOT / "api" / "config" / "settings.py").read_text(
            encoding="utf-8"
        )
        for task in PAYMENT_WORKER_TASKS:
            self.assertIn(task, tasks_text)
        for task in PAYMENT_BEAT_TASKS:
            self.assertIn(task, settings_text)
            self.assertIn(task, tasks_text)

    def test_disabled_auth_flag_is_accepted_as_json_503(self):
        class Disabled(FakeDocker):
            def probe_output(self, url):
                if "/api/clients/me/" in url or "api/accounts/csrf" in url:
                    return (
                        b"STATUS=503\nCONTENT_TYPE=application/json\n"
                        b"CODE=authentication_api_disabled\nHAS_ROOT=0\nHAS_CSRF=0\n"
                    )
                if "api/auth/browser/v1/config" in url:
                    return (
                        b"STATUS=503\nCONTENT_TYPE=application/json\n"
                        b"CODE=authentication_api_disabled\nHAS_ROOT=0\nHAS_CSRF=0\n"
                    )
                return super().probe_output(url)

        with tempfile.TemporaryDirectory() as tmp:
            release, fake, root = self.make_release(tmp, fake=Disabled())
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 0, errors)
            self.assertIn("clients=503", output)

    def test_worker_up_replaces_then_fails_rolls_back_worker_api_and_refreshes_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.up_replaces_then_fails["celery-worker"] = {1}
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=worker-readiness", errors)
            self.assertFalse((root / "state" / "state.json").exists())
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertIn("celery-worker", failure["services_replaced"])
            self.assertIn("api", failure["services_replaced"])
            self.assertEqual(
                failure["services_rolled_back"],
                ["api", "celery-worker"],
            )
            self.assertEqual(failure["rollback_failed"], {})
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertTrue(failure["proxy_refreshed"])
            self.assertEqual(
                fake.service_images["celery-worker"],
                fake.old_image_ids["celery-worker"],
            )
            self.assertEqual(
                fake.service_images["api"], fake.old_image_ids["api"]
            )
            self.assertEqual(
                fake.service_images["web"], fake.old_image_ids["web"]
            )
            self.assertEqual(
                fake.web_upstream_api, fake.containers["api"]
            )
            self.assertIn("web", fake.up_calls)

    def test_beat_up_replaces_then_fails_rolls_back_beat_worker_api_and_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.up_replaces_then_fails["celery-beat"] = {1}
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(
                failure["services_rolled_back"],
                ["api", "celery-beat", "celery-worker"],
            )
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertTrue(failure["proxy_refreshed"])
            for service in ("api", "celery-worker", "celery-beat", "web"):
                self.assertEqual(
                    fake.service_images[service],
                    fake.old_image_ids[service],
                )
            self.assertEqual(
                fake.web_upstream_api, fake.containers["api"]
            )

    def test_rollback_failure_reports_actual_service_states_and_syncs_local_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.beat_health_failing = True
            fake.fail_up_counts["celery-worker"] = {2}
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["image_rollback"], "partial")
            self.assertEqual(
                failure["services_rolled_back"], ["api", "celery-beat"]
            )
            self.assertIn("celery-worker", failure["rollback_failed"])
            self.assertEqual(
                fake.service_images["api"], fake.old_image_ids["api"]
            )
            self.assertEqual(
                fake.service_images["celery-beat"],
                fake.old_image_ids["celery-beat"],
            )
            self.assertEqual(
                fake.service_images["celery-worker"],
                fake.new_image_ids["api"],
            )
            states = failure["service_states"]
            self.assertEqual(
                states["api"]["image_id"], fake.old_image_ids["api"]
            )
            self.assertEqual(
                states["celery-worker"]["image_id"],
                fake.new_image_ids["api"],
            )
            self.assertEqual(
                states["web"]["image_id"], fake.old_image_ids["web"]
            )
            self.assertEqual(
                fake.tags["amante-picanha-api:local"],
                fake.service_images["api"],
            )
            self.assertEqual(
                fake.tags["amante-picanha-web:local"],
                fake.service_images["web"],
            )
            self.assertTrue(failure["proxy_refreshed"])

    def test_failure_before_web_recreates_and_verifies_web_proxy_after_api_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.beat_health_failing = True
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertNotIn("web", failure["services_replaced"])
            self.assertFalse(failure["web_replaced"])
            self.assertTrue(failure["proxy_refreshed"])
            self.assertEqual(failure["proxy_refresh_error"], "")
            self.assertEqual(
                failure["service_states"]["web"]["image_id"],
                fake.old_image_ids["web"],
            )
            self.assertEqual(
                fake.service_images["web"], fake.old_image_ids["web"]
            )
            self.assertEqual(
                fake.tags["amante-picanha-web:local"],
                fake.old_image_ids["web"],
            )
            self.assertEqual(
                fake.web_upstream_api, fake.containers["api"]
            )
            web_ups = [
                call for call in fake.calls
                if command(call)[:2] == ["up", "-d"]
                and call[-1] == "web"
            ]
            self.assertEqual(len(web_ups), 1)

    def test_worker_requires_targeted_response_and_rejects_other_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.worker_wrong_responder = True
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=worker-readiness", errors)
            joined = [" ".join(call) for call in fake.calls]
            ping_calls = [
                item for item in joined if "inspect ping" in item
            ]
            self.assertTrue(ping_calls)
            self.assertTrue(
                any(
                    "--destination celery@celery-worker_1" in item
                    or "-d celery@celery-worker_1" in item
                    for item in ping_calls
                ),
                ping_calls,
            )
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(
                failure["services_rolled_back"],
                ["api", "celery-worker"],
            )
            self.assertEqual(failure["image_rollback"], "completed")

    def test_beat_rejects_missing_row_wrong_config_and_unloaded_schedule(self):
        cases = (
            (
                "disabled",
                lambda fake: fake.disabled_beat_tasks.add(
                    PAYMENT_BEAT_TASKS[0]
                ),
                "configuration",
            ),
            (
                "wrong_timing",
                lambda fake: fake.wrong_timing_beat_tasks.add(
                    PAYMENT_BEAT_TASKS[0]
                ),
                "configuration",
            ),
            (
                "unloaded",
                lambda fake: fake.unloaded_beat_tasks.add(
                    PAYMENT_BEAT_TASKS[0]
                ),
                "running beat",
            ),
            (
                "process",
                lambda fake: setattr(fake, "beat_process_failing", True),
                "process",
            ),
            (
                "missing",
                lambda fake: fake.missing_beat_tasks.add(
                    PAYMENT_BEAT_TASKS[0]
                ),
                "PeriodicTask",
            ),
        )
        for name, configure, expected_text in cases:
            with self.subTest(case=name):
                with tempfile.TemporaryDirectory() as tmp:
                    fake = FakeDocker()
                    configure(fake)
                    release, fake, root = self.make_release(tmp, fake=fake)
                    code, output, errors = self.run_release(release)

                    self.assertEqual(code, 1)
                    self.assertIn("stage=beat-readiness", errors)
                    self.assertIn(expected_text, errors)
                    failure = json.loads(
                        (root / "state" / "last-failure.json").read_text()
                    )
                    self.assertEqual(
                        failure["services_rolled_back"],
                        ["api", "celery-beat", "celery-worker"],
                    )
                    self.assertEqual(failure["image_rollback"], "completed")
                    self.assertEqual(
                        fake.service_images["web"],
                        fake.old_image_ids["web"],
                    )

    def test_beat_snapshot_requires_timestamp_freshness_and_process_identity(self):
        cases = (
            (
                "missing_timestamp",
                lambda fake: setattr(
                    fake, "beat_snapshot_missing_timestamp", True
                ),
                "timestamp",
            ),
            (
                "stale",
                lambda fake: setattr(fake, "beat_snapshot_stale", True),
                "stale",
            ),
            (
                "new_process_old_snapshot",
                lambda fake: setattr(
                    fake, "beat_snapshot_new_process_old_snapshot", True
                ),
                "predates",
            ),
            (
                "process_mismatch",
                lambda fake: setattr(
                    fake, "beat_snapshot_process_mismatch", True
                ),
                "process",
            ),
        )
        for name, configure, expected_text in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                fake = FakeDocker()
                configure(fake)
                release, fake, root = self.make_release(tmp, fake=fake)
                code, output, errors = self.run_release(release)

                self.assertEqual(code, 1)
                self.assertIn("stage=beat-readiness", errors)
                self.assertIn(expected_text, errors)
                failure = json.loads(
                    (root / "state" / "last-failure.json").read_text()
                )
                self.assertEqual(
                    failure["services_rolled_back"],
                    ["api", "celery-beat", "celery-worker"],
                )
                self.assertEqual(
                    failure["services_image_restored"],
                    ["api", "celery-beat", "celery-worker"],
                )
                self.assertEqual(failure["image_rollback"], "completed")

    def test_rollback_worker_readiness_failure_is_partial_after_image_restored(self):
        cases = (
            ("rollback_worker_ping_failing", "ping"),
            ("rollback_worker_registered_failing", "register"),
        )
        for flag, expected_text in cases:
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as tmp:
                fake = FakeDocker()
                fake.beat_health_failing = True
                setattr(fake, flag, True)
                release, fake, root = self.make_release(tmp, fake=fake)
                code, output, errors = self.run_release(release)

                self.assertEqual(code, 1)
                self.assertIn("stage=beat-readiness", errors)
                failure = json.loads(
                    (root / "state" / "last-failure.json").read_text()
                )
                self.assertEqual(
                    failure["services_image_restored"],
                    ["api", "celery-beat", "celery-worker"],
                )
                self.assertEqual(
                    failure["services_rolled_back"],
                    ["api", "celery-beat"],
                )
                self.assertIn("celery-worker", failure["rollback_failed"])
                self.assertIn(
                    expected_text,
                    failure["rollback_failed"]["celery-worker"],
                )
                self.assertEqual(failure["image_rollback"], "partial")
                self.assertTrue(failure["proxy_refreshed"])
                self.assertEqual(
                    fake.service_images["celery-worker"],
                    fake.old_image_ids["celery-worker"],
                )
                self.assertEqual(
                    fake.tags["amante-picanha-api:local"],
                    fake.service_images["api"],
                )

    def test_rollback_beat_without_ticks_is_reported_incomplete_after_image_restored(self):
        cases = (
            ("rollback_beat_snapshot_stale", "stale"),
            ("rollback_beat_process_failing", "process"),
            ("rollback_beat_health_failing", "healthcheck"),
        )
        for flag, expected_text in cases:
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as tmp:
                fake = FakeDocker()
                fake.beat_schedule_failing = True
                setattr(fake, flag, True)
                release, fake, root = self.make_release(tmp, fake=fake)
                code, output, errors = self.run_release(release)

                self.assertEqual(code, 1)
                self.assertIn("stage=beat-readiness", errors)
                failure = json.loads(
                    (root / "state" / "last-failure.json").read_text()
                )
                self.assertEqual(
                    failure["services_image_restored"],
                    ["api", "celery-beat", "celery-worker"],
                )
                self.assertEqual(
                    failure["services_rolled_back"],
                    ["api", "celery-worker"],
                )
                self.assertIn("celery-beat", failure["rollback_failed"])
                self.assertIn(
                    expected_text, failure["rollback_failed"]["celery-beat"]
                )
                self.assertEqual(failure["image_rollback"], "partial")
                self.assertTrue(failure["proxy_refreshed"])
                self.assertEqual(
                    fake.service_images["celery-beat"],
                    fake.old_image_ids["celery-beat"],
                )

    def test_rollback_checks_worker_and_beat_readiness_before_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.beat_schedule_failing = True
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(
                failure["services_image_restored"],
                ["api", "celery-beat", "celery-worker"],
            )
            self.assertEqual(
                failure["services_rolled_back"],
                ["api", "celery-beat", "celery-worker"],
            )
            self.assertEqual(failure["rollback_failed"], {})
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertTrue(failure["proxy_refreshed"])
            self.assertTrue(fake.rollback_beat_probe_succeeded)
            joined = [" ".join(call) for call in fake.calls]
            self.assertGreaterEqual(
                sum("inspect ping" in item for item in joined), 2
            )
            self.assertGreaterEqual(
                sum("beat_snapshot" in item for item in joined), 2
            )

    def test_rollback_to_440d9dc_v1_snapshot_without_helper_is_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.beat_schedule_failing = True
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(
                failure["services_image_restored"],
                ["api", "celery-beat", "celery-worker"],
            )
            self.assertEqual(
                failure["services_rolled_back"],
                ["api", "celery-beat", "celery-worker"],
            )
            self.assertEqual(failure["rollback_failed"], {})
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertTrue(failure["proxy_refreshed"])
            self.assertTrue(fake.rollback_beat_probe_succeeded)
            self.assertEqual(
                fake.service_images["celery-beat"],
                fake.old_image_ids["celery-beat"],
            )

    def test_rollback_beat_legacy_snapshot_failures_remain_partial(self):
        cases = (
            (
                "rollback_beat_snapshot_missing_timestamp",
                "timestamp",
            ),
            ("rollback_beat_snapshot_stale", "stale"),
            ("rollback_beat_snapshot_predates_process", "predates"),
            ("rollback_beat_process_failing", "process"),
        )
        for flag, expected_text in cases:
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as tmp:
                fake = FakeDocker()
                fake.beat_schedule_failing = True
                setattr(fake, flag, True)
                release, fake, root = self.make_release(tmp, fake=fake)
                code, output, errors = self.run_release(release)

                self.assertEqual(code, 1)
                self.assertIn("stage=beat-readiness", errors)
                failure = json.loads(
                    (root / "state" / "last-failure.json").read_text()
                )
                self.assertEqual(
                    failure["services_image_restored"],
                    ["api", "celery-beat", "celery-worker"],
                )
                self.assertEqual(
                    failure["services_rolled_back"],
                    ["api", "celery-worker"],
                )
                self.assertIn("celery-beat", failure["rollback_failed"])
                self.assertIn(
                    expected_text,
                    failure["rollback_failed"]["celery-beat"],
                )
                self.assertEqual(failure["image_rollback"], "partial")
                self.assertTrue(failure["proxy_refreshed"])
                self.assertFalse(fake.rollback_beat_probe_succeeded)
                self.assertEqual(
                    fake.service_images["celery-beat"],
                    fake.old_image_ids["celery-beat"],
                )

    def test_probe_snapshot_health_compat_validates_v1_without_helper(self):
        from deploy.release import _probe_snapshot_health_compat

        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        started = now - timedelta(minutes=5)
        base = {
            "version": 1,
            "pid": 42,
            "scheduler": (
                "django_celery_beat.schedulers:DatabaseScheduler"
            ),
            "updated_at": (now - timedelta(seconds=5)).isoformat(),
            "entries": {},
        }
        healthy = _probe_snapshot_health_compat(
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

        stale = _probe_snapshot_health_compat(
            {
                **base,
                "updated_at": (now - timedelta(seconds=61)).isoformat(),
            },
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertTrue(stale["timestamp_ok"])
        self.assertFalse(stale["fresh"])
        self.assertTrue(stale["process_ok"])

        future = _probe_snapshot_health_compat(
            {
                **base,
                "updated_at": (now + timedelta(seconds=10)).isoformat(),
            },
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertFalse(future["fresh"])

        for invalid in (None, "", "not-a-timestamp", "2026-01-01T12:00:00"):
            with self.subTest(updated_at=invalid):
                result = _probe_snapshot_health_compat(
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
                self.assertIsNone(result["age_seconds"])

        wrong_pid = _probe_snapshot_health_compat(
            {**base, "pid": 99},
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertFalse(wrong_pid["process_ok"])

        new_process_old_snapshot = _probe_snapshot_health_compat(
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

        wrong_ticks = _probe_snapshot_health_compat(
            {**base, "process_start_ticks": 1001},
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertFalse(wrong_ticks["process_ok"])

        missing_ticks_value = _probe_snapshot_health_compat(
            {**base, "process_start_ticks": None},
            pid=42,
            now=now,
            max_age_seconds=60,
            live_start_ticks=1000,
            live_started_at=started,
        )
        self.assertFalse(missing_ticks_value["process_ok"])

    def test_beat_schedule_probe_does_not_require_missing_helper(self):
        probe = BEAT_SCHEDULE_PROBE
        self.assertFalse(probe_imports_validate_helper(probe))
        self.assertIn("_probe_snapshot_health_compat", probe)
        compile(probe, "beat_schedule_probe", "exec")

    def test_unhealthy_service_blocks_publication_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.unhealthy_services.add("api")
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=api-readiness", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(
                fake.service_images["api"], fake.old_image_ids["api"]
            )
            self.assertEqual(
                failure["services_rolled_back"], ["api"]
            )
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertTrue(failure["proxy_refreshed"])

    def test_up_failure_before_container_swap_syncs_local_tags_to_effective_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.fail_up_counts["api"] = {1}
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=api-readiness", errors)
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["services_replaced"], [])
            self.assertEqual(failure["services_rolled_back"], [])
            for service in RUNTIME_SERVICES:
                self.assertEqual(
                    failure["service_states"][service]["image_id"],
                    fake.old_image_ids[service],
                )
            self.assertEqual(
                fake.tags["amante-picanha-api:local"],
                fake.old_image_ids["api"],
            )
            self.assertEqual(
                fake.tags["amante-picanha-web:local"],
                fake.old_image_ids["web"],
            )

    def test_beat_schedule_probe_bootstraps_django_before_model_imports(self):
        probe = BEAT_SCHEDULE_PROBE
        setup_index = probe.index("django.setup()")
        settings_index = probe.index('"config.settings"')
        model_index = probe.index("from django_celery_beat.models")
        self.assertLess(settings_index, setup_index)
        self.assertLess(setup_index, model_index)
        compile(probe, "beat_schedule_probe", "exec")

    def test_workflow_has_no_global_cancellation_or_old_pull_deploy(self):
        workflow = (ROOT / ".github/workflows/ci-cd.yml").read_text()
        self.assertNotIn("\nconcurrency:\n", workflow)
        self.assertIn("group: ci-web-${{ github.ref }}", workflow)
        self.assertIn("group: ci-api-${{ github.ref }}", workflow)
        self.assertIn("group: deploy-amante-picanha", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("github.event_name == 'push'", workflow)
        self.assertIn("github.ref == 'refs/heads/develop'", workflow)
        self.assertIn("runs-on: [self-hosted, melgaserver]", workflow)
        self.assertIn("needs: [ci, api, deploy-check]", workflow)
        self.assertIn("fetch-depth: 0", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("OPS_DIR: /home/melgaserver/amante_picanha", workflow)
        self.assertIn("ENV_FILE: /home/melgaserver/amante_picanha/.env", workflow)
        self.assertIn("deploy/release.py", workflow)
        self.assertNotIn("git pull", workflow)
        self.assertNotIn("stash", workflow)
        self.assertNotIn("up -d --build web", workflow)
        self.assertNotIn("refs/heads/main'", workflow)
        self.assertNotIn("pull_request_target", workflow)
        self.assertIn("runs-on: ubuntu-26.04", workflow)
        self.assertIn("sudo systemctl start postgresql.service", workflow)
        self.assertIn("CREATE ROLE amante LOGIN CREATEDB", workflow)
        self.assertIn("sudo -u postgres createdb --owner=amante amante_picanha", workflow)


if __name__ == "__main__":
    unittest.main()
