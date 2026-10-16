"""Real access/auth helpers with isolated settings and no database/network I/O.

Run: python -m unittest discover -s tests -p test_security_boundaries.py -v
No app.main import, .env loading, or real account/credential is needed.
"""

import importlib.util
import io
import os
from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from fastapi import HTTPException
from jose import jwt


ROOT = Path(__file__).resolve().parents[1]


def load_source(relative_path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SecurityBoundariesTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.db = ModuleType("app.database")
        self.db.execute_query = Mock(side_effect=AssertionError("Unexpected database access"))
        self.db.transaction = MagicMock(side_effect=AssertionError("Unexpected transaction"))
        self.config = ModuleType("app.config")
        self.config.settings = SimpleNamespace(secret_key=secrets.token_urlsafe(48))
        self.agents = ModuleType("app.delivery_agents.service")
        self.agents.get_agent_by_id = Mock()
        self.stack.enter_context(patch.dict(sys.modules, {
            "app.database": self.db,
            "app.config": self.config,
            "app.delivery_agents.service": self.agents,
        }))
        self.auth = load_source("app/auth/service.py", "_qa_auth")
        self.stack.enter_context(patch.dict(sys.modules, {"app.auth.service": self.auth}))
        self.access = load_source("app/core/access.py", "_qa_access")
        self.admin_lookup = self.stack.enter_context(patch.object(self.access, "get_admin_by_id"))
        self.consumer_lookup = self.stack.enter_context(patch.object(self.access, "get_consumer_by_id_auth"))
        self.admin_lookup.return_value = {"admin_id": 5, "is_active": True, "role": "agency_admin", "agency_id": 3}
        self.consumer_lookup.return_value = {"consumer_id": 7, "is_active": True, "agency_id": 3}
        self.agents.get_agent_by_id.return_value = {"agent_id": 9, "is_active": True, "agency_id": 3}

    def token(self, subject, **extra):
        now = int(datetime.now(timezone.utc).timestamp())
        payload = {"sub": subject, "iat": now, "exp": now + 300, **extra}
        return jwt.encode(payload, self.config.settings.secret_key, algorithm="HS256")

    def assert_http(self, status, function, *args, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.status_code, status)
        return caught.exception

    def test_principal_resolves_each_subject_using_only_its_account_lookup(self):
        cases = (("5", "admin", 5), ("consumer:7", "consumer", 7), ("agent:9", "agent", 9))
        for subject, kind, account_id in cases:
            with self.subTest(kind=kind):
                for lookup in (self.admin_lookup, self.consumer_lookup, self.agents.get_agent_by_id):
                    lookup.reset_mock()
                user = self.access.principal(self.token(subject))
                self.assertEqual((user["kind"], user["id"]), (kind, account_id))
                lookups = {"admin": self.admin_lookup, "consumer": self.consumer_lookup,
                           "agent": self.agents.get_agent_by_id}
                lookups[kind].assert_called_once_with(account_id)
                for other_kind, lookup in lookups.items():
                    if other_kind != kind:
                        lookup.assert_not_called()
        self.db.execute_query.assert_not_called()

    def test_principal_rejects_expired_invalid_and_wrong_algorithm_tokens(self):
        invalid = ["not-a-jwt", self.token("5", exp=1)]
        invalid.append(jwt.encode({"sub": "5", "exp": 4102444800}, secrets.token_urlsafe(48), algorithm="HS256"))
        invalid.append(jwt.encode({"sub": "5", "exp": 4102444800}, self.config.settings.secret_key, algorithm="HS384"))
        for token in invalid:
            with self.subTest(token_type=invalid.index(token)):
                error = self.assert_http(401, self.access.principal, token)
                self.assertEqual(error.headers.get("WWW-Authenticate"), "Bearer")
        self.admin_lookup.assert_not_called()
        self.consumer_lookup.assert_not_called()
        self.agents.get_agent_by_id.assert_not_called()

    def test_principal_rejects_malformed_subjects_without_account_lookup(self):
        for subject in (None, "", "admin:5", "consumer:", "agent:no", "other:7", "bad", 7):
            with self.subTest(subject=subject):
                self.assert_http(401, self.access.principal, self.token(subject))
        self.admin_lookup.assert_not_called()
        self.consumer_lookup.assert_not_called()
        self.agents.get_agent_by_id.assert_not_called()

    def test_principal_rejects_missing_and_inactive_accounts(self):
        for subject, lookup in (("5", self.admin_lookup), ("consumer:7", self.consumer_lookup),
                                ("agent:9", self.agents.get_agent_by_id)):
            for record in (None, {"is_active": False}):
                with self.subTest(subject=subject, record=record):
                    lookup.return_value = record
                    self.assert_http(401, self.access.principal, self.token(subject))

    def test_principal_rejects_tokens_issued_before_password_reset(self):
        changed = datetime.now(timezone.utc) - timedelta(seconds=30)
        self.consumer_lookup.return_value["password_changed_at"] = changed
        self.assert_http(401, self.access.principal,
                         self.token("consumer:7", iat=int(changed.timestamp()) - 1))

    def test_admin_boundary_rejects_consumers_and_agents(self):
        for kind in ("consumer", "agent"):
            self.assert_http(403, self.access.admin, {"kind": kind})
        user = {"kind": "admin", "role": "viewer"}
        self.assertIs(self.access.admin(user), user)

    def test_operator_boundary_denies_viewer_and_unknown_roles(self):
        for role in ("viewer", "unknown", None):
            self.assert_http(403, self.access.operator, {"kind": "admin", "role": role})
        for role in ("superadmin", "agency_admin"):
            user = {"kind": "admin", "role": role}
            self.assertIs(self.access.operator(user), user)

    def test_agency_scope_never_defaults_unscoped_users_to_global(self):
        for kind in ("admin", "consumer", "agent"):
            with self.subTest(kind=kind):
                user = {"kind": kind, "role": "agency_admin", "agency_id": 3}
                self.assertEqual(self.access.scope(user), 3)
                self.assertEqual(self.access.scope(user, "3"), 3)
                self.assert_http(403, self.access.scope, user, 4)
                self.assert_http(403, self.access.scope, {**user, "agency_id": None})
        global_admin = {"kind": "admin", "role": "superadmin"}
        self.assertIsNone(self.access.scope(global_admin))
        self.assertEqual(self.access.scope(global_admin, 4), 4)

    def test_booking_access_enforces_consumer_ownership(self):
        booking = {"booking_id": 21, "agency_id": 3, "consumer_id": 7, "agent_id": 9}
        owner = {"kind": "consumer", "id": 7, "agency_id": 3}
        self.assertIs(self.access.booking_access(owner, booking), booking)
        self.assert_http(403, self.access.booking_access, {**owner, "id": 8}, booking)

    def test_booking_access_enforces_agent_assignment(self):
        booking = {"booking_id": 21, "agency_id": 3, "consumer_id": 7, "agent_id": 9}
        agent = {"kind": "agent", "id": 9, "agency_id": 3}
        self.assertIs(self.access.booking_access(agent, booking), booking)
        self.assert_http(403, self.access.booking_access, {**agent, "id": 10}, booking)
        self.assert_http(403, self.access.booking_access, agent, {**booking, "agent_id": None})

    def test_booking_access_enforces_agency_and_read_only_role(self):
        booking = {"booking_id": 21, "agency_id": 3, "consumer_id": 7}
        viewer = {"kind": "admin", "role": "viewer", "agency_id": 3}
        self.assertIs(self.access.booking_access(viewer, booking), booking)
        self.assert_http(403, self.access.booking_access, viewer, booking, write=True)
        self.assert_http(403, self.access.booking_access, {**viewer, "agency_id": 4}, booking)
        self.assert_http(404, self.access.booking_access, viewer, None)

    def test_role_specific_auth_rejects_cross_portal_tokens(self):
        admin_lookup = self.stack.enter_context(patch.object(self.auth, "get_admin_by_id"))
        consumer_lookup = self.stack.enter_context(patch.object(self.auth, "get_consumer_by_id_auth"))
        for subject in ("consumer:7", "agent:9"):
            self.assert_http(401, self.auth.get_current_admin, self.token(subject))
        for subject in ("5", "agent:9"):
            self.assert_http(401, self.auth.get_current_consumer, self.token(subject))
        for subject in ("5", "consumer:7"):
            self.assert_http(401, self.auth.get_current_agent, self.token(subject))
        admin_lookup.assert_not_called()
        consumer_lookup.assert_not_called()
        self.agents.get_agent_by_id.assert_not_called()

    def test_password_reset_timestamp_handles_naive_database_utc(self):
        changed = datetime(2025, 1, 1)
        self.assert_http(401, self.auth.validate_token_user,
                         {"iat": 1}, {"password_changed_at": changed})
        self.auth.validate_token_user({"iat": 2000000000}, {"password_changed_at": changed})

    def test_maintenance_imports_and_default_calls_do_not_write(self):
        reset = load_source("reset_pw.py", "_qa_reset")
        cleanup = load_source("cleanup_bad_delivery_agents.py", "_qa_cleanup")
        cursor = MagicMock()
        cursor.fetchone.return_value = {"admin_id": 5, "is_active": True}
        connection = MagicMock()
        connection.cursor.return_value = cursor
        self.db.transaction.side_effect = None
        self.db.transaction.return_value.__enter__.return_value = connection
        with patch.object(reset, "getpass", side_effect=AssertionError("Dry run must not prompt")), redirect_stdout(io.StringIO()):
            reset.reset_password("admin", 5)
        self.assertEqual(cursor.execute.call_count, 1)
        self.assertTrue(cursor.execute.call_args.args[0].startswith("SELECT "))
        cursor.reset_mock()
        cursor.fetchall.return_value = [{"agent_id": 9, "is_active": True}]
        cursor.fetchone.return_value = None
        with redirect_stdout(io.StringIO()):
            cleanup.cleanup([9])
        self.assertEqual(cursor.execute.call_count, 3)
        for call in cursor.execute.call_args_list:
            self.assertTrue(call.args[0].startswith("SELECT "))

    def test_agent_cleanup_refuses_targets_with_live_assignments(self):
        cleanup = load_source("cleanup_bad_delivery_agents.py", "_qa_cleanup")
        cursor = MagicMock()
        cursor.fetchall.return_value = [{"agent_id": 9, "is_active": True}]
        cursor.fetchone.side_effect = [None, {"assignment_id": 4}]
        connection = MagicMock()
        connection.cursor.return_value = cursor
        self.db.transaction.side_effect = None
        self.db.transaction.return_value.__enter__.return_value = connection
        with self.assertRaisesRegex(ValueError, "unfinished assignment"):
            cleanup.cleanup([9], apply=True)
        for call in cursor.execute.call_args_list:
            self.assertTrue(call.args[0].startswith("SELECT "))

    def test_agent_cleanup_apply_only_deactivates_exact_targets(self):
        cleanup = load_source("cleanup_bad_delivery_agents.py", "_qa_cleanup")
        cursor = MagicMock()
        cursor.fetchall.return_value = [{"agent_id": 9}, {"agent_id": 10}]
        cursor.fetchone.return_value = None
        connection = MagicMock()
        connection.cursor.return_value = cursor
        self.db.transaction.side_effect = None
        self.db.transaction.return_value.__enter__.return_value = connection
        with redirect_stdout(io.StringIO()):
            cleanup.cleanup([10, 9, 9], apply=True)
        writes = [call for call in cursor.execute.call_args_list if not call.args[0].startswith("SELECT ")]
        self.assertEqual(len(writes), 1)
        self.assertTrue(writes[0].args[0].startswith("UPDATE delivery_agents SET is_active=FALSE"))
        self.assertEqual(writes[0].args[1], (9, 10))
        self.assertIn("WHERE agent_id IN (%s,%s)", writes[0].args[0])
        self.assertNotIn("DELETE", writes[0].args[0])

    def test_agent_cleanup_refuses_missing_targets_and_unfinished_bookings(self):
        cleanup = load_source("cleanup_bad_delivery_agents.py", "_qa_cleanup")
        cursor = MagicMock()
        connection = MagicMock()
        connection.cursor.return_value = cursor
        self.db.transaction.side_effect = None
        self.db.transaction.return_value.__enter__.return_value = connection
        cursor.fetchall.return_value = []
        with self.assertRaisesRegex(ValueError, "do not exist"):
            cleanup.cleanup([9], apply=True)
        cursor.fetchall.return_value = [{"agent_id": 9}]
        cursor.fetchone.return_value = {"booking_id": 21}
        with self.assertRaisesRegex(ValueError, "unfinished booking"):
            cleanup.cleanup([9], apply=True)
        for call in cursor.execute.call_args_list:
            self.assertTrue(call.args[0].startswith("SELECT "))

    def test_password_reset_apply_prompts_and_updates_only_one_account(self):
        reset = load_source("reset_pw.py", "_qa_reset")
        cursor = MagicMock()
        cursor.fetchone.return_value = {"admin_id": 5, "is_active": True}
        cursor.rowcount = 1
        connection = MagicMock()
        connection.cursor.return_value = cursor
        self.db.transaction.side_effect = None
        self.db.transaction.return_value.__enter__.return_value = connection
        password = "Qa!" + secrets.token_urlsafe(20)
        with patch.object(reset, "getpass", side_effect=[password, password]) as prompt, \
                patch.object(self.auth, "hash_password", return_value="test-hash") as hash_password, \
                patch.object(self.auth, "validate_password_strength") as validate, redirect_stdout(io.StringIO()):
            reset.reset_password("admin", 5, apply=True)
        self.assertEqual(prompt.call_count, 2)
        validate.assert_called_once_with(password)
        hash_password.assert_called_once_with(password)
        writes = [call for call in cursor.execute.call_args_list if not call.args[0].startswith("SELECT ")]
        self.assertEqual(len(writes), 1)
        self.assertTrue(writes[0].args[0].startswith("UPDATE admins SET password_hash=%s"))
        self.assertIn("password_changed_at=UTC_TIMESTAMP()", writes[0].args[0])
        self.assertIn("WHERE admin_id=%s AND is_active=TRUE", writes[0].args[0])
        self.assertEqual(writes[0].args[1], ("test-hash", 5))

    def test_invalid_maintenance_targets_cannot_reach_database(self):
        reset = load_source("reset_pw.py", "_qa_reset")
        cleanup = load_source("cleanup_bad_delivery_agents.py", "_qa_cleanup")
        for kind, account_id in (("all", 5), ("admin", 0), ("admins; DROP TABLE", 5)):
            with self.assertRaises(ValueError):
                reset.reset_password(kind, account_id, apply=True)
        for targets in ([], [0], [-1], ["9 OR 1=1"]):
            with self.assertRaises(ValueError):
                cleanup.cleanup(targets, apply=True)
        self.db.transaction.assert_not_called()

    def test_demo_default_never_connects_and_cleanup_is_disabled(self):
        demo = load_source("demo_seed.py", "_qa_demo")
        with patch.object(demo.mysql.connector, "connect", side_effect=AssertionError("No demo DB connection")) as connect, \
                patch.dict(os.environ, {}, clear=True), redirect_stdout(io.StringIO()):
            demo.main([])
            with self.assertRaises(ValueError):
                demo.clean()
            with self.assertRaises(ValueError):
                demo.database_options()
        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
