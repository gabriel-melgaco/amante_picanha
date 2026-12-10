#!/usr/bin/env python
"""Rehearse fresh-install and legacy accounts migrations.

This script is intentionally separate from the regular test suite. It needs an
isolated PostgreSQL server and creates databases prefixed with
``accounts_rehearsal_``. Databases are kept for inspection.

Usage:
    ACCOUNTS_MIGRATION_REHEARSAL=1 \
    ACCOUNTS_TEST_PG_HOST=127.0.0.1 \
    ACCOUNTS_TEST_PG_PORT=55432 \
    ACCOUNTS_TEST_PG_USER=rehearsal \
    ACCOUNTS_TEST_PG_PASSWORD=... \
    python accounts/tests/rehearse_migrations.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import traceback
import uuid
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql

API_DIR = Path(__file__).resolve().parents[2]
FINAL_SETTINGS = "config.settings"
LEGACY_SETTINGS = "accounts.tests.legacy_settings"
TRANSITION_SETTINGS = "accounts.tests.legacy_transition_settings"
DB_PREFIX = "accounts_rehearsal_"


def require_env(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} must be set")
    return value


HOST = require_env("ACCOUNTS_TEST_PG_HOST")
PORT = require_env("ACCOUNTS_TEST_PG_PORT")
USER = require_env("ACCOUNTS_TEST_PG_USER")
PASSWORD = os.environ.get("ACCOUNTS_TEST_PG_PASSWORD", "")
MAINTENANCE_DB = os.environ.get("ACCOUNTS_TEST_PG_MAINTENANCE_DB", "postgres")

if os.environ.get("ACCOUNTS_MIGRATION_REHEARSAL") != "1":
    raise SystemExit(
        "Set ACCOUNTS_MIGRATION_REHEARSAL=1 to confirm this is a disposable "
        "isolated PostgreSQL server."
    )
if PORT == "5432":
    raise SystemExit("Refusing port 5432. Point this script at an isolated server.")


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def connect(dbname):
    return psycopg.connect(
        host=HOST,
        port=PORT,
        user=USER,
        password=PASSWORD,
        dbname=dbname,
        connect_timeout=10,
    )


def fetchall(dbname, query, params=None):
    with connect(dbname) as connection:
        return connection.execute(query, params).fetchall()


def scalar(dbname, query, params=None):
    rows = fetchall(dbname, query, params)
    return rows[0][0] if rows else None


def create_database(label):
    name = (
        f"{DB_PREFIX}{label}_{datetime.now():%Y%m%d_%H%M%S}_"
        f"{uuid.uuid4().hex[:6]}"
    )
    with connect(MAINTENANCE_DB) as connection:
        connection.autocommit = True
        connection.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
        )

    actual = scalar(name, "SELECT current_database()")
    check(actual == name, f"database read-back failed: expected {name}, got {actual}")
    print(f"\n=== database {name} ===")
    return name


def manage_env(dbname, settings):
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("S3_"):
            env.pop(key, None)
    env.update(
        {
            "POSTGRES_HOST": HOST,
            "POSTGRES_PORT": PORT,
            "POSTGRES_DB": dbname,
            "POSTGRES_USER": USER,
            "POSTGRES_PASSWORD": PASSWORD,
            "DJANGO_SETTINGS_MODULE": settings,
            "DJANGO_SECRET_KEY": "accounts-rehearsal-only",
            "DJANGO_DEBUG": "false",
            "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
            "ACCOUNTS_MIGRATION_REHEARSAL": "1",
            "ACCOUNTS_LEGACY_TRANSITION": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return env


def run_manage(dbname, settings, *args, expect_success=True):
    print(f"$ manage.py {' '.join(args)}  [settings={settings}, db={dbname}]")
    result = subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=API_DIR,
        env=manage_env(dbname, settings),
        text=True,
        capture_output=True,
        timeout=300,
    )
    output = result.stdout + result.stderr
    if result.returncode != 0:
        print(textwrap.indent(output.strip(), "  "))
        if expect_success:
            raise AssertionError(
                f"command failed with exit {result.returncode}: {' '.join(args)}"
            )
    else:
        interesting = [
            line
            for line in output.splitlines()
            if line.startswith(("Applying ", "  Applying ", "No changes"))
            or "No migrations" in line
            or "System check identified" in line
            or line.endswith(" OK")
        ]
        if interesting:
            print(textwrap.indent("\n".join(interesting), "  "))
    return result


def run_shell(dbname, settings, code, marker):
    result = run_manage(
        dbname,
        settings,
        "shell",
        "-c",
        textwrap.dedent(code).strip(),
    )
    check(marker in result.stdout, f"missing shell marker {marker}")
    print(f"  {marker}")


def table_names(dbname):
    return {
        row[0]
        for row in fetchall(
            dbname,
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'",
        )
    }


def column_info(dbname, table):
    rows = fetchall(
        dbname,
        """
        SELECT column_name, is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position
        """,
        [table],
    )
    return {name: nullable for name, nullable in rows}


def column_type(dbname, table, column):
    return scalar(
        dbname,
        """
        SELECT data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s AND column_name = %s
        """,
        [table, column],
    )


def column_details(dbname, table):
    return fetchall(
        dbname,
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position
        """,
        [table],
    )


def migration_set(dbname):
    return {
        (app, name)
        for app, name in fetchall(dbname, "SELECT app, name FROM django_migrations")
    }


def foreign_key_targets(dbname, table, column):
    rows = fetchall(
        dbname,
        """
        SELECT confrelid::regclass::text
        FROM pg_constraint
        WHERE conrelid = to_regclass(%s)
          AND contype = 'f'
          AND pg_get_constraintdef(oid) LIKE %s
        """,
        [table, f"FOREIGN KEY ({column})%"],
    )
    return {row[0] for row in rows}


def constraint_definitions(dbname, table):
    return [
        row[0]
        for row in fetchall(
            dbname,
            """
            SELECT pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid = to_regclass(%s)
            """,
            [table],
        )
    ]


def assert_final_schema(dbname):
    tables = table_names(dbname)
    for table in (
        "accounts_user",
        "accounts_user_groups",
        "accounts_user_user_permissions",
        "django_admin_log",
    ):
        check(table in tables, f"missing table {table}")
    for table in ("auth_user", "auth_user_groups", "auth_user_user_permissions"):
        check(table not in tables, f"legacy table still present: {table}")

    columns = column_info(dbname, "accounts_user")
    check("email" in columns, "accounts_user.email is missing")
    check(columns["email"] == "NO", "accounts_user.email must be NOT NULL")
    check("username" not in columns, "accounts_user.username must not exist")
    check(
        "google_link_prompt_seen" in columns,
        "accounts_user.google_link_prompt_seen is missing",
    )
    check(
        columns["google_link_prompt_seen"] == "NO",
        "accounts_user.google_link_prompt_seen must be NOT NULL",
    )
    check(
        column_type(dbname, "accounts_user", "id") == "bigint",
        "accounts_user.id must be bigint",
    )
    for table in (
        "accounts_user_groups",
        "accounts_user_user_permissions",
        "django_admin_log",
    ):
        check(
            column_type(dbname, table, "user_id") == "bigint",
            f"{table}.user_id must be bigint",
        )

    definitions = constraint_definitions(dbname, "accounts_user")
    check(
        any("UNIQUE (email)" in definition for definition in definitions),
        "plain unique email constraint is missing",
    )

    indexes = {
        indexname: indexdef
        for indexname, indexdef in fetchall(
            dbname,
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = 'accounts_user'
            """,
        )
    }
    check(
        "accounts_user_email_ci_unique" in indexes,
        "accounts_user_email_ci_unique index is missing",
    )
    ci_index = indexes["accounts_user_email_ci_unique"].lower()
    check(
        "unique index" in ci_index and "lower" in ci_index,
        "case-insensitive lower(email) unique index is invalid",
    )
    check(
        any("varchar_pattern_ops" in definition for definition in indexes.values()),
        "email varchar_pattern_ops index is missing",
    )

    fk_targets = foreign_key_targets(dbname, "django_admin_log", "user_id")
    check(
        fk_targets == {"accounts_user"},
        f"django_admin_log.user_id FKs point to {sorted(fk_targets)}, "
        "expected accounts_user",
    )
    check(
        ("accounts", "0001_initial") in migration_set(dbname),
        "accounts.0001_initial is not recorded as applied",
    )
    check(
        ("accounts", "0002_user_google_link_prompt_seen") in migration_set(dbname),
        "accounts.0002_user_google_link_prompt_seen is not recorded as applied",
    )
    check(
        ("accounts", "0003_alter_user_options") in migration_set(dbname),
        "accounts.0003_alter_user_options is not recorded as applied",
    )


def assert_admin_permission(dbname):
    rows = fetchall(
        dbname,
        """
        SELECT p.codename, p.name
        FROM auth_permission p
        JOIN django_content_type ct ON ct.id = p.content_type_id
        WHERE ct.app_label = 'accounts' AND ct.model = 'user'
          AND p.codename = 'access_admin_panel'
        """,
    )
    check(
        rows == [("access_admin_panel", "Can access the application admin panel")],
        f"admin permission is missing or divergent: {rows}",
    )
    check(
        scalar(dbname, "SELECT count(*) FROM auth_group WHERE name = 'Administradores da aplicação'")
        == 0,
        "migrations must not create the admin group",
    )


def assert_allauth_schema(dbname):
    tables = table_names(dbname)
    for table in (
        "account_emailaddress",
        "django_site",
        "socialaccount_socialapp",
        "socialaccount_socialaccount",
        "socialaccount_socialtoken",
    ):
        check(table in tables, f"missing allauth/socialaccount table {table}")
    applied = migration_set(dbname)
    for app, name in (
        ("account", "0001_initial"),
        ("sites", "0001_initial"),
        ("socialaccount", "0001_initial"),
        ("socialaccount", "0006_alter_socialaccount_extra_data"),
    ):
        check((app, name) in applied, f"{app}.{name} is not recorded as applied")
    fk_targets = foreign_key_targets(dbname, "account_emailaddress", "user_id")
    check(
        fk_targets == {"accounts_user"},
        f"account_emailaddress.user_id FKs point to {sorted(fk_targets)}, "
        "expected accounts_user",
    )
    fk_targets = foreign_key_targets(dbname, "socialaccount_socialaccount", "user_id")
    check(
        fk_targets == {"accounts_user"},
        f"socialaccount_socialaccount.user_id FKs point to {sorted(fk_targets)}, "
        "expected accounts_user",
    )


def assert_legacy_schema(dbname):
    tables = table_names(dbname)
    for table in (
        "auth_user",
        "auth_user_groups",
        "auth_user_user_permissions",
        "django_admin_log",
    ):
        check(table in tables, f"missing legacy table {table}")
    for table in (
        "accounts_user",
        "accounts_user_groups",
        "accounts_user_user_permissions",
        "account_emailaddress",
        "django_site",
        "socialaccount_socialapp",
        "socialaccount_socialaccount",
        "socialaccount_socialtoken",
    ):
        check(table not in tables, f"accounts table already exists: {table}")

    columns = column_info(dbname, "auth_user")
    check("username" in columns, "legacy auth_user.username is missing")
    check("email" in columns, "legacy auth_user.email is missing")
    check(columns["email"] == "NO", "legacy auth_user.email must be NOT NULL")

    fk_targets = foreign_key_targets(dbname, "django_admin_log", "user_id")
    check(
        fk_targets == {"auth_user"},
        f"django_admin_log.user_id FKs point to {sorted(fk_targets)}, "
        "expected auth_user",
    )


def scenario_fresh():
    dbname = create_database("fresh")
    run_manage(dbname, FINAL_SETTINGS, "migrate", "--noinput", "-v", "2")
    assert_final_schema(dbname)
    assert_admin_permission(dbname)
    assert_allauth_schema(dbname)

    second = run_manage(dbname, FINAL_SETTINGS, "migrate", "--noinput", "-v", "1")
    check("No migrations to apply" in second.stdout, "second migrate was not a no-op")
    plan = run_manage(dbname, FINAL_SETTINGS, "migrate", "--plan")
    check(
        "No planned migration operations" in plan.stdout,
        "migrate --plan still has pending operations",
    )
    run_manage(dbname, FINAL_SETTINGS, "check")
    run_manage(dbname, FINAL_SETTINGS, "makemigrations", "--check", "--dry-run")

    run_shell(
        dbname,
        FINAL_SETTINGS,
        """
        from django.contrib.admin.models import LogEntry
        from django.contrib.auth import authenticate, get_user_model
        from django.contrib.contenttypes.models import ContentType
        from django.db import IntegrityError, transaction

        User = get_user_model()
        assert User._meta.label_lower == "accounts.user"
        user = User.objects.create_user("  Fresh@Example.COM ", "fresh-pass-123")
        assert user.email == "fresh@example.com"
        assert user.check_password("fresh-pass-123")
        stored = User.objects.values_list("password", flat=True).get(pk=user.pk)
        assert stored != "fresh-pass-123"
        assert authenticate(email=" FRESH@example.COM ", password="fresh-pass-123") == user
        user.is_active = False
        user.save(update_fields=["is_active"])
        assert authenticate(email="fresh@example.com", password="fresh-pass-123") is None
        user.is_active = True
        user.save(update_fields=["is_active"])
        try:
            with transaction.atomic():
                User.objects.create_user("fresh@example.com", "other-pass")
        except IntegrityError:
            pass
        else:
            raise AssertionError("case-insensitive duplicate was accepted")
        content_type = ContentType.objects.get_for_model(User)
        log = LogEntry.objects.create(
            user=user,
            content_type=content_type,
            object_id=str(user.pk),
            object_repr=str(user),
            action_flag=1,
            change_message="fresh install rehearsal",
        )
        assert log.user_id == user.pk
        print("FRESH_RUNTIME_OK")
        """,
        "FRESH_RUNTIME_OK",
    )
    print(f"fresh install: PASS ({dbname})")
    return dbname


def scenario_legacy():
    dbname = create_database("legacy")
    run_manage(dbname, LEGACY_SETTINGS, "migrate", "--noinput", "-v", "2")

    applied_before = migration_set(dbname)
    for app, expected_count in {
        "admin": 3,
        "auth": 12,
        "contenttypes": 2,
        "sessions": 1,
    }.items():
        actual_count = len({name for app_name, name in applied_before if app_name == app})
        check(
            actual_count == expected_count,
            f"{app} has {actual_count} applied migrations, expected {expected_count}",
        )
    check(
        not any(app == "accounts" for app, _ in applied_before),
        "accounts migrations must not be applied in the legacy state",
    )
    assert_legacy_schema(dbname)

    run_shell(
        dbname,
        LEGACY_SETTINGS,
        """
        from datetime import timedelta

        from django.contrib.auth.models import Group, Permission
        from django.contrib.sessions.models import Session
        from django.utils import timezone

        group = Group.objects.create(name="Legacy Group")
        permission = Permission.objects.order_by("pk").first()
        assert permission is not None
        group.permissions.add(permission)
        Session.objects.create(
            session_key="legacy-session-key",
            session_data="legacy-data",
            expire_date=timezone.now() + timedelta(days=1),
        )
        print("LEGACY_SEED_OK")
        """,
        "LEGACY_SEED_OK",
    )

    group_id = scalar(dbname, "SELECT id FROM auth_group WHERE name = 'Legacy Group'")
    permission_id = scalar(
        dbname,
        """
        SELECT permission_id
        FROM auth_group_permissions
        WHERE group_id = %s
        ORDER BY permission_id
        LIMIT 1
        """,
        [group_id],
    )
    check(group_id is not None, "legacy group was not created")
    check(permission_id is not None, "legacy group permission was not assigned")

    transition = run_manage(
        dbname, TRANSITION_SETTINGS, "migrate", "accounts", "--noinput", "-v", "2"
    )
    check(
        "Applying accounts.0001_initial... OK" in transition.stdout,
        "accounts.0001_initial was not applied during the transition",
    )

    assert_final_schema(dbname)
    check(
        scalar(dbname, "SELECT count(*) FROM auth_group WHERE id = %s", [group_id]) == 1,
        "legacy group row was not preserved",
    )
    check(
        scalar(
            dbname,
            """
            SELECT count(*)
            FROM auth_group_permissions
            WHERE group_id = %s AND permission_id = %s
            """,
            [group_id, permission_id],
        )
        == 1,
        "legacy group permission row was not preserved",
    )
    check(
        scalar(
            dbname,
            "SELECT count(*) FROM django_session WHERE session_key = 'legacy-session-key'",
        )
        == 1,
        "legacy session row was not preserved",
    )
    check(
        applied_before <= migration_set(dbname),
        "legacy migration history was not preserved",
    )

    final = run_manage(dbname, FINAL_SETTINGS, "migrate", "--noinput", "-v", "2")
    check(
        "InconsistentMigrationHistory" not in final.stdout + final.stderr,
        "final migrate raised InconsistentMigrationHistory",
    )
    assert_admin_permission(dbname)
    check(
        "Applying account.0001_initial... OK" in final.stdout,
        "allauth migrations were not applied after the auth switch",
    )
    post_allauth_migrate = run_manage(
        dbname, FINAL_SETTINGS, "migrate", "--noinput", "-v", "1"
    )
    check(
        "No migrations to apply" in post_allauth_migrate.stdout,
        "post-allauth migrate was not a no-op",
    )
    assert_allauth_schema(dbname)
    plan = run_manage(dbname, FINAL_SETTINGS, "migrate", "--plan")
    check(
        "No planned migration operations" in plan.stdout,
        "migrate --plan still has pending operations",
    )
    run_manage(dbname, FINAL_SETTINGS, "check")
    run_manage(dbname, FINAL_SETTINGS, "makemigrations", "--check", "--dry-run")

    run_shell(
        dbname,
        FINAL_SETTINGS,
        """
        from django.db import connection
        from django.db.migrations.loader import MigrationLoader

        loader = MigrationLoader(connection)
        loader.check_consistent_history(connection)
        assert ("accounts", "0001_initial") in loader.applied_migrations
        assert ("accounts", "0002_user_google_link_prompt_seen") in loader.applied_migrations
        assert ("accounts", "0003_alter_user_options") in loader.applied_migrations
        parents = loader.graph.node_map[("admin", "0001_initial")].parents
        assert ("accounts", "0001_initial") in parents, parents
        print("MIGRATION_LOADER_OK")
        """,
        "MIGRATION_LOADER_OK",
    )

    run_shell(
        dbname,
        FINAL_SETTINGS,
        """
        from django.contrib.admin.models import LogEntry
        from django.contrib.auth import authenticate, get_user_model
        from django.contrib.auth.models import Group, Permission
        from django.contrib.contenttypes.models import ContentType
        from django.db import IntegrityError, transaction

        User = get_user_model()
        group = Group.objects.get(name="Legacy Group")
        permission = Permission.objects.order_by("pk").first()
        assert group.permissions.filter(pk=permission.pk).exists()
        user = User.objects.create_user("  Legacy.User@Example.COM ", "legacy-pass-123")
        assert user.email == "legacy.user@example.com"
        assert user.check_password("legacy-pass-123")
        user.groups.add(group)
        assert user.groups.filter(pk=group.pk).exists()
        user.user_permissions.add(permission)
        assert user.user_permissions.filter(pk=permission.pk).exists()
        assert authenticate(email=" LEGACY.USER@example.com ", password="legacy-pass-123") == user
        try:
            with transaction.atomic():
                User.objects.create_user("legacy.user@example.com", "other-pass")
        except IntegrityError:
            pass
        else:
            raise AssertionError("case-insensitive duplicate was accepted")
        content_type = ContentType.objects.get_for_model(User)
        log = LogEntry.objects.create(
            user=user,
            content_type=content_type,
            object_id=str(user.pk),
            object_repr=str(user),
            action_flag=1,
            change_message="legacy transition rehearsal",
        )
        assert log.user_id == user.pk
        print("LEGACY_RUNTIME_OK")
        """,
        "LEGACY_RUNTIME_OK",
    )

    tables_before_rerun = table_names(dbname)
    migrations_before_rerun = migration_set(dbname)
    counts_before_rerun = (
        scalar(dbname, "SELECT count(*) FROM accounts_user"),
        scalar(dbname, "SELECT count(*) FROM auth_group"),
        scalar(dbname, "SELECT count(*) FROM django_session"),
        scalar(dbname, "SELECT count(*) FROM django_admin_log"),
    )

    second_transition = run_manage(
        dbname, TRANSITION_SETTINGS, "migrate", "accounts", "--noinput", "-v", "1"
    )
    check(
        "No migrations to apply" in second_transition.stdout,
        "rerunning the transition step was not a no-op",
    )
    second_final = run_manage(dbname, FINAL_SETTINGS, "migrate", "--noinput", "-v", "1")
    check(
        "No migrations to apply" in second_final.stdout,
        "rerunning the final migrate step was not a no-op",
    )
    check(table_names(dbname) == tables_before_rerun, "second run changed tables")
    check(
        migration_set(dbname) == migrations_before_rerun,
        "second run changed django_migrations",
    )
    check(
        (
            scalar(dbname, "SELECT count(*) FROM accounts_user"),
            scalar(dbname, "SELECT count(*) FROM auth_group"),
            scalar(dbname, "SELECT count(*) FROM django_session"),
            scalar(dbname, "SELECT count(*) FROM django_admin_log"),
        )
        == counts_before_rerun,
        "second run changed preserved rows",
    )
    print(f"legacy transition: PASS ({dbname})")
    return dbname


def scenario_refusal():
    dbname = create_database("refusal")
    run_manage(dbname, LEGACY_SETTINGS, "migrate", "--noinput", "-v", "2")
    assert_legacy_schema(dbname)

    run_shell(
        dbname,
        LEGACY_SETTINGS,
        """
        from django.contrib.auth import get_user_model

        User = get_user_model()
        User.objects.create_user(
            username="legacy-user",
            email="legacy@example.com",
            password="legacy-pass-123",
        )
        print("REFUSAL_SEED_OK")
        """,
        "REFUSAL_SEED_OK",
    )

    legacy_tables = (
        "auth_user",
        "auth_user_groups",
        "auth_user_user_permissions",
        "django_admin_log",
    )
    tables_before = table_names(dbname)
    migrations_before = migration_set(dbname)
    columns_before = {
        table: column_details(dbname, table) for table in legacy_tables
    }
    constraints_before = {
        table: sorted(constraint_definitions(dbname, table))
        for table in legacy_tables
    }
    result = run_manage(
        dbname,
        TRANSITION_SETTINGS,
        "migrate",
        "accounts",
        "--noinput",
        "-v",
        "2",
        expect_success=False,
    )
    output = result.stdout + result.stderr
    check(result.returncode != 0, "transition unexpectedly accepted an existing user")
    check(
        "legacy auth_user contains 1 row" in output,
        "refusal did not explain the legacy user precondition",
    )

    check(table_names(dbname) == tables_before, "refusal changed the table set")
    check(
        migration_set(dbname) == migrations_before,
        "refusal changed django_migrations",
    )
    for table in legacy_tables:
        check(
            column_details(dbname, table) == columns_before[table],
            f"refusal changed columns of {table}",
        )
        check(
            sorted(constraint_definitions(dbname, table))
            == constraints_before[table],
            f"refusal changed constraints of {table}",
        )
    assert_legacy_schema(dbname)
    check(
        scalar(dbname, "SELECT count(*) FROM auth_user") == 1,
        "refusal changed the legacy user row",
    )
    check(
        scalar(dbname, "SELECT email FROM auth_user") == "legacy@example.com",
        "refusal changed the legacy user email",
    )
    print(f"refusal safety: PASS ({dbname})")
    return dbname


def main():
    print(f"PostgreSQL {HOST}:{PORT} user={USER} maintenance_db={MAINTENANCE_DB}")
    fresh = scenario_fresh()
    legacy = scenario_legacy()
    refusal = scenario_refusal()
    print("\nALL SCENARIOS PASSED")
    print(f"kept databases: {fresh} {legacy} {refusal}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
