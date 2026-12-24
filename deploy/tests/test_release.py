import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from deploy.release import (  # noqa: E402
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
        self.missing_worker_tasks = set()
        self.beat_health_failing = False
        self.beat_schedule_failing = False
        self.missing_beat_tasks = set()
        self.unscheduled_beat_tasks = set()
        self.beat_scheduler = (
            "django_celery_beat.schedulers:DatabaseScheduler"
        )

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
                return Result(
                    0,
                    f"running|{revision}|{image_id}\n".encode(),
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
            if self.up_counts[service] in self.fail_up_counts.get(service, set()):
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
                container_id = f"{service}_{self.up_counts[service]}"
                self.containers[service] = container_id
                self.container_services[container_id] = service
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
            if "inspect" in args and "ping" in args:
                if self.worker_ping_failing:
                    return Result(1, b"", b"Error: No nodes replied")
                return Result(0, b"->  celery@worker: OK\n    pong\n")
            if "inspect" in args and "registered" in args:
                if self.worker_registered_failing:
                    return Result(1, b"", b"Error: No nodes replied")
                tasks = [
                    name
                    for name in PAYMENT_WORKER_TASKS
                    if name not in self.missing_worker_tasks
                ]
                body = "->  celery@worker: OK\n" + "".join(
                    f"    {name}\n" for name in tasks
                )
                return Result(0, body.encode())
            return Result(1, b"", b"unexpected worker exec")
        if service == "celery-beat":
            args = rest[rest.index("celery-beat") + 1 :]
            if args[0] == "sh" and "kill -0" in args[-1]:
                if self.beat_health_failing:
                    return Result(1, b"", b"process not running")
                return Result(0, b"")
            if args[0] == "python" and "PeriodicTask" in args[-1]:
                if self.beat_schedule_failing:
                    return Result(1, b"", b"cannot inspect schedule")
                expected = sorted(
                    task
                    for task in PAYMENT_BEAT_TASKS
                    if task not in self.missing_beat_tasks
                )
                scheduled = sorted(
                    task
                    for task in expected
                    if task not in self.unscheduled_beat_tasks
                )
                return Result(
                    0,
                    (
                        f"SCHEDULER={self.beat_scheduler}\n"
                        f"EXPECTED={','.join(expected)}\n"
                        f"SCHEDULED={','.join(scheduled)}\n"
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
            self.assertFalse(any("up -d --no-deps --force-recreate web" in " ".join(call) for call in fake.calls))
            self.assertNotIn("web", fake.up_calls)
            self.assertFalse((root / "state" / "state.json").exists())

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
            self.assertNotIn("web", fake.up_calls)
            self.assertFalse((root / "state" / "state.json").exists())
            failure = json.loads(
                (root / "state" / "last-failure.json").read_text()
            )
            self.assertEqual(failure["stage"], "worker-readiness")
            self.assertEqual(failure["migration"], "completed")
            self.assertIn("api", failure["services_replaced"])
            self.assertIn("celery-worker", failure["services_replaced"])
            self.assertIn("api", failure["services_rolled_back"])
            self.assertEqual(failure["image_rollback"], "completed")
            self.assertFalse(failure["api_replaced"])
            self.assertEqual(fake.service_images["api"], fake.old_image_ids["api"])
            self.assertEqual(
                fake.service_images["celery-worker"],
                fake.old_image_ids["celery-worker"],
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
            self.assertIn("effective beat schedule is missing payments tasks", errors)
            self.assertNotIn("web", fake.up_calls)
            last_ups = [
                call[-1]
                for call in fake.calls
                if " up " in " ".join(call)
                and "up -d --no-deps --force-recreate" in " ".join(call)
            ]
            self.assertEqual(
                fake.up_calls,
                list(PUBLISH_ORDER[:3]) + list(ROLLBACK_ORDER[1:]),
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
            self.assertTrue(last_ups)

    def test_stale_beat_image_fails_and_rolls_back_api_worker_and_beat(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeDocker()
            fake.stale_services.add("celery-beat")
            release, fake, root = self.make_release(tmp, fake=fake)
            code, output, errors = self.run_release(release)

            self.assertEqual(code, 1)
            self.assertIn("stage=beat-readiness", errors)
            self.assertNotIn("web", fake.up_calls)
            self.assertEqual(
                fake.service_images["celery-beat"],
                fake.old_image_ids["celery-beat"],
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
                    self.assertNotIn("web", fake.up_calls)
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
