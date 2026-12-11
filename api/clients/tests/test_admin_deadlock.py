import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import close_old_connections, connection
from django.test import TransactionTestCase

from allauth.account.models import EmailAddress

from accounts.constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME
from clients.models import ClientDocumentAudit, ClientProfile
from clients.services import (
    confirm_client_profile,
    correct_client_profile_document,
)

User = get_user_model()


def make_user(email):
    return User.objects.create_user(email, "password-123")


def make_admin(email, payload):
    user = make_user(email)
    EmailAddress.objects.create(
        user=user, email=user.email, primary=True, verified=True
    )
    permission = Permission.objects.get(
        content_type__app_label="accounts",
        content_type__model="user",
        codename=ADMIN_PERMISSION_CODENAME,
    )
    group, _created = Group.objects.get_or_create(name=ADMIN_GROUP_NAME)
    group.permissions.add(permission)
    user.groups.add(group)
    profile = confirm_client_profile(user, **payload)
    return user, profile


PF_A = {
    "person_type": "PF",
    "document": "529.982.247-25",
    "full_name": "Admin Alfa",
    "phone": "(11) 91234-5678",
}
PF_B = {
    "person_type": "PF",
    "document": "111.444.777-35",
    "full_name": "Admin Beta",
    "phone": "(11) 91234-5679",
}
PF_C = {
    "person_type": "PF",
    "document": "123.456.789-09",
    "full_name": "Cliente Gama",
    "phone": "(11) 91234-5680",
}
PF_D = {
    "person_type": "PF",
    "document": "987.654.321-00",
    "full_name": "Cliente Delta",
    "phone": "(11) 91234-5681",
}


class AuditGate:
    """Hold audit inserts until both workers are past their target locks.

    On the old lock order each worker locks a different target account, so
    both reach this gate; releasing them together makes the actor FK checks
    close the cycle. With the global account-lock order the second worker is
    still waiting for the first account and cannot reach the gate; the test
    observes that real lock wait and releases the single worker.
    """

    def __init__(self, original_create):
        self.original_create = original_create
        self._lock = threading.Lock()
        self.reached = 0
        self.serialized = False
        self.release = threading.Event()
        self.both_reached = threading.Event()
        self.barrier = threading.Barrier(2)

    def create(self, *args, **kwargs):
        with self._lock:
            self.reached += 1
            reached = self.reached
            serialized = self.serialized

        if serialized:
            return self.original_create(*args, **kwargs)

        if reached == 2:
            self.both_reached.set()
            self.release.set()
            self.barrier.wait(timeout=20)
            return self.original_create(*args, **kwargs)

        self.release.wait(timeout=20)
        with self._lock:
            serialized = self.serialized
        if not serialized:
            self.barrier.wait(timeout=20)
        return self.original_create(*args, **kwargs)

    def enable_serialized(self):
        with self._lock:
            self.serialized = True
        self.release.set()


class AdminCorrectionDeadlockTests(TransactionTestCase):
    def setUp(self):
        self.admin_a, self.profile_a = make_admin(
            "deadlock-admin-a@example.com", PF_A
        )
        self.admin_b, self.profile_b = make_admin(
            "deadlock-admin-b@example.com", PF_B
        )

    def _run_correction(
        self, actor_id, profile_id, new_document, app_name, barrier
    ):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('application_name', %s, false)",
                    [app_name],
                )
                cursor.fetchone()
            actor = User.objects.get(pk=actor_id)
            profile = ClientProfile.objects.get(pk=profile_id)
            barrier.wait(timeout=10)
            corrected = correct_client_profile_document(
                actor,
                profile,
                person_type="PF",
                document=new_document,
                reason_code="document_typo",
            )
            return "ok", corrected.document
        except Exception as exc:  # noqa: BLE001 - asserted in the test
            sqlstate = getattr(exc, "sqlstate", None)
            if sqlstate is None:
                sqlstate = getattr(exc.__cause__, "sqlstate", None)
            return "error", type(exc).__name__, sqlstate
        finally:
            close_old_connections()

    def _worker_waiting_on_lock(self, app_names):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT wait_event_type
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND application_name IN (%s, %s)
                """,
                list(app_names),
            )
            return any(row[0] == "Lock" for row in cursor.fetchall())

    def _wait_for_deadlock_window(self, gate, app_names):
        deadline = time.monotonic() + 15
        observed_lock_wait = False
        while time.monotonic() < deadline:
            if gate.both_reached.is_set():
                return False
            if gate.reached >= 1 and self._worker_waiting_on_lock(app_names):
                observed_lock_wait = True
                gate.enable_serialized()
                return observed_lock_wait
            time.sleep(0.01)
        self.fail("corrections did not reach the expected lock window")

    def test_reciprocal_admin_corrections_complete_without_deadlock(self):
        app_names = ("fix2-reciprocal-a", "fix2-reciprocal-b")
        start = threading.Barrier(2)
        gate = AuditGate(ClientDocumentAudit.objects.create)

        with patch(
            "clients.services.ClientDocumentAudit.objects.create",
            side_effect=gate.create,
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(
                        self._run_correction,
                        self.admin_a.pk,
                        self.profile_b.pk,
                        "12345678909",
                        app_names[0],
                        start,
                    ),
                    executor.submit(
                        self._run_correction,
                        self.admin_b.pk,
                        self.profile_a.pk,
                        "98765432100",
                        app_names[1],
                        start,
                    ),
                ]
                observed_lock_wait = self._wait_for_deadlock_window(
                    gate, app_names
                )
                results = [future.result(timeout=30) for future in futures]

        self.assertEqual(results, [("ok", "12345678909"), ("ok", "98765432100")])
        self.assertTrue(observed_lock_wait)
        self.assertEqual(ClientDocumentAudit.objects.count(), 2)

        self.profile_a.refresh_from_db()
        self.profile_b.refresh_from_db()
        self.assertEqual(self.profile_a.document, "98765432100")
        self.assertEqual(self.profile_b.document, "12345678909")

        audits = {
            audit.profile_id: audit
            for audit in ClientDocumentAudit.objects.all()
        }
        audit_a = audits[self.profile_a.pk]
        audit_b = audits[self.profile_b.pk]
        self.assertEqual(audit_a.actor_id, self.admin_b.pk)
        self.assertEqual(audit_b.actor_id, self.admin_a.pk)
        for audit in (audit_a, audit_b):
            self.assertEqual(audit.previous_person_type, "PF")
            self.assertEqual(audit.new_person_type, "PF")
            self.assertEqual(audit.reason_code, "document_typo")
            self.assertEqual(audit.reason, "")
            self.assertEqual(len(audit.previous_document_fingerprint), 64)
            self.assertEqual(len(audit.new_document_fingerprint), 64)
            self.assertNotIn(audit.profile.document, audit.new_document_fingerprint)

    def test_admin_can_correct_own_profile(self):
        corrected = correct_client_profile_document(
            self.admin_a,
            self.profile_a,
            person_type="PF",
            document="11122233396",
            reason_code="document_typo",
        )

        self.assertEqual(corrected.document, "11122233396")
        audit = ClientDocumentAudit.objects.get(profile=self.profile_a)
        self.assertEqual(audit.actor_id, self.admin_a.pk)
        self.assertEqual(audit.profile_id, self.profile_a.pk)
        self.assertEqual(ClientDocumentAudit.objects.count(), 1)

    def test_two_normal_concurrent_corrections_both_complete(self):
        admin_c, profile_c = make_admin(
            "deadlock-admin-c@example.com", PF_C
        )
        admin_d, profile_d = make_admin(
            "deadlock-admin-d@example.com", PF_D
        )
        start = threading.Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(
                    self._run_correction,
                    self.admin_a.pk,
                    profile_c.pk,
                    "11122233396",
                    "fix2-normal-a",
                    start,
                ),
                executor.submit(
                    self._run_correction,
                    self.admin_b.pk,
                    profile_d.pk,
                    "39053344705",
                    "fix2-normal-b",
                    start,
                ),
            ]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(results, [("ok", "11122233396"), ("ok", "39053344705")])
        profile_c.refresh_from_db()
        profile_d.refresh_from_db()
        self.assertEqual(profile_c.document, "11122233396")
        self.assertEqual(profile_d.document, "39053344705")
        self.assertEqual(ClientDocumentAudit.objects.count(), 2)
        self.assertEqual(admin_c.pk, profile_c.user_id)
        self.assertEqual(admin_d.pk, profile_d.user_id)

    def test_audit_failure_rolls_back_the_identity_correction(self):
        with patch(
            "clients.services.ClientDocumentAudit.objects.create",
            side_effect=RuntimeError("forced audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                correct_client_profile_document(
                    self.admin_a,
                    self.profile_b,
                    person_type="PF",
                    document="12345678909",
                    reason_code="document_typo",
                )

        self.profile_b.refresh_from_db()
        self.assertEqual(self.profile_b.document, "11144477735")
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)
