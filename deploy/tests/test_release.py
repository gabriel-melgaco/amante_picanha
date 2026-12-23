import io
import json
import os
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
        self.api_container = "api_old"
        self.web_container = "web_old"
        self.probe_direct = "ok"
        self.probe_web_clients = "ok"
        self.up_calls = []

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

    def docker(self, argv):
        if argv[1] == "version":
            return Result(0, b"29.0.0\n")
        if argv[1:3] in (["volume", "inspect"], ["network", "inspect"]):
            return Result(0, b"[]")
        if argv[1] == "tag":
            return Result(0, b"")
        if argv[1:3] == ["image", "inspect"]:
            fmt = argv[4]
            tag = argv[-1]
            service = "api" if "-api:" in tag else "web"
            identifier = f"sha256:{service}new"
            if "Config.Labels" in fmt:
                return Result(0, f"{identifier}|{self.sha}\n".encode())
            return Result(0, (identifier + "\n").encode())
        if argv[1] == "inspect":
            fmt = argv[3]
            container = argv[-1]
            if ".Config.Image" in fmt:
                service = "api" if container.startswith("api") else "web"
                return Result(
                    0,
                    f"sha256:{service}old|amante-picanha-{service}:local|running\n".encode(),
                )
            service = "api" if container.startswith("api") else "web"
            return Result(
                0,
                f"running|{self.sha}|sha256:{service}new\n".encode(),
            )
        return Result(1, b"", b"unexpected docker command")

    def compose(self, rest, stdout):
        if rest[0] == "config":
            return Result(0, b"")
        if rest[0] == "build":
            return Result(0, b"")
        if rest[0] == "ps":
            service = rest[-1]
            if service == "db":
                return Result(0, b"dbcid\n")
            if service == "api":
                return Result(0, (self.api_container + "\n").encode())
            return Result(0, (self.web_container + "\n").encode())
        if rest[0] == "up":
            service = rest[-1]
            self.up_calls.append(service)
            if service == "api":
                self.api_container = "api_new"
            elif service == "web":
                self.web_container = "web_new"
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
