"""Exercise independent identity storage, real cookies, and legacy data migration."""

from contextlib import contextmanager, nullcontext
from hashlib import pbkdf2_hmac
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from learning_web.auth_admin import AccountAdmin, migrate_legacy, open_deployed_auth, prepare_runtime_workspaces
from learning_web.account_backup import recover_backup_set
from learning_web.account_export import _canonical
from learning_web.account_retention import RETENTION_SECONDS, initialize_ledger, purge_approved
from learning_web.auth_cli import backup_set, verify_backup, verify_backup_set
from learning_web.auth_service import AuthError, AuthService, new_password
from learning_web.auth_store import AuthStore, auth_path
from learning_web.http import make_server
from learning_web.workspace_registry import WorkspaceRegistry
from tests.test_phase2 import WebModel


OLD_PASSWORD = "synthetic old 4.0 password"
NEW_PASSWORD = "ordinary river lanterns change color"
LEGACY_TOKEN = "synthetic-legacy-activation-" + "a" * 24


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def old_hash(password):
    salt = b"sixteen-byte-key"
    return salt.hex() + "$" + pbkdf2_hmac("sha256", password.encode(), salt, 600000).hex()


@contextmanager
def account_server(registry, auth, **kwargs):
    with make_server(("127.0.0.1", 0), registry.root, {}, auth=auth, development_auth=True, **kwargs) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


class Client:
    def __init__(self, origin):
        self.origin = origin
        self.jar = CookieJar()
        self.opener = build_opener(NoRedirect(), HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def call(self, path, data=None, *, headers=None, origin=True):
        merged = {}
        if data is not None:
            merged.update({"Content-Type": "application/json", "X-Study-Auth": "1",
                           "X-CSRF-Token": self.csrf, "Idempotency-Key": uuid4().hex})
            if origin:
                merged["Origin"] = self.origin
        merged.update(headers or {})
        payload = json.dumps(data).encode() if data is not None else None
        try:
            reply = self.opener.open(Request(self.origin + path, payload, merged), timeout=12)
        except HTTPError as failure:
            reply = failure
        with reply:
            raw = reply.read()
            value = json.loads(raw) if raw and "application/json" in reply.headers.get("Content-Type", "") else raw
            if isinstance(value, dict) and value.get("csrf_token"):
                self.csrf = value["csrf_token"]
            return reply.code, value, reply.headers

    def login(self, username, password=OLD_PASSWORD):
        return self.call("/v1/auth/login", {"username": username, "password": password})


class AccountTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.registry = WorkspaceRegistry(self.root / "workspaces")
        self.db = AuthStore(auth_path(self.registry.root))
        self.db.initialize()
        self.admin = AccountAdmin(self.db, self.registry)
        self.registry.provision("Original")
        self.registry.provision("Invite")
        self.legacy = (self.registry, {"Original": old_hash(OLD_PASSWORD)}, {"Invite": LEGACY_TOKEN},
                       frozenset({"Original"}))
        with self.registry.application("Original", "unlimited").store() as store:
            self.original = store.session_open("Existing class", "Existing class")["session_id"]
        self.assertEqual(migrate_legacy(self.db, *self.legacy)["password_accounts"], 1)
        migrate_legacy(self.db, *self.legacy, apply=True)
        self.auth = AuthService(self.db)

    def test_session_list_distinguishes_device_family_without_raw_agent(self):
        with account_server(self.registry, self.auth) as origin:
            phone, desktop = Client(origin), Client(origin)
            credentials = {"username": "Original", "password": OLD_PASSWORD}
            for browser, label in ((phone, "iPhone"), (desktop, "Windows")):
                self.assertEqual(browser.call("/v1/auth/login", credentials, headers={"User-Agent": label + " private fixture"})[0], 200)
            status, data, _ = phone.call("/v1/auth/sessions")
            self.assertEqual(status, 200)
            self.assertEqual({row["device"]: row["current"] for row in data["sessions"]}, {"iPhone": True, "Windows": False})
            self.assertNotIn("private fixture", json.dumps(data))

    def test_password_minimum_public_policy(self):
        with patch.dict(os.environ, {"STUDY_AUTH_MIN_PASSWORD_LENGTH": "15"}):
            with self.assertRaisesRegex(ValueError, "15"):
                new_password("zQh4da7L", "original")
            with account_server(self.registry, self.auth) as origin:
                code, policy, _ = Client(origin).call("/v1/auth/policy")
                self.assertEqual((code, policy["minimum_length"]), (200, 15))
        with patch.dict(os.environ, {"STUDY_AUTH_MIN_PASSWORD_LENGTH": "8"}):
            with self.assertRaisesRegex(ValueError, "15"):
                new_password("zQh4da7L", "original")

    def test_offline_blocklist_matches_normalized_passwords_and_checks_external_digest(self):
        from hashlib import sha256

        listed = sha256(b"standalone synthetic passphrase").hexdigest()
        path = self.root / "fixture-blocklist.txt"
        data = (listed + "\n").encode("ascii")
        path.write_bytes(data)
        configuration = {"STUDY_AUTH_PASSWORD_BLOCKLIST": str(path),
                         "STUDY_AUTH_PASSWORD_BLOCKLIST_SHA256": sha256(data).hexdigest()}
        with patch.dict(os.environ, configuration):
            with self.assertRaisesRegex(ValueError, "15"):
                new_password("Ｓtandalone Synthetic Passphrase", "original")
            self.assertTrue(new_password("another private synthetic passphrase", "original"))
        with patch.dict(os.environ, {**configuration, "STUDY_AUTH_PASSWORD_BLOCKLIST_SHA256": "0" * 64}):
            with self.assertRaisesRegex(ValueError, "digest"):
                AuthService(self.db)
            with self.assertRaisesRegex(ValueError, "digest"):
                new_password("another private synthetic passphrase", "original")

    def test_correct_privacy_reauthentication_keeps_the_global_budget(self):
        token, session = self.auth.login("Original", OLD_PASSWORD)
        for _ in range(6):
            self.auth.reauthenticate(session, OLD_PASSWORD)
        with self.db.connect() as db:
            self.assertIsNone(db.execute("SELECT count FROM auth_throttle WHERE key='!privacy:original'").fetchone())
            self.assertEqual(db.execute("SELECT count FROM auth_throttle WHERE key='!account-action'").fetchone()[0], 6)
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.reauthenticate(session, "Not the account password")
        with self.assertRaises(AuthError) as problem:
            self.auth.reauthenticate(session, OLD_PASSWORD)
        self.assertEqual(problem.exception.status, 429)
        self.assertIsNotNone(self.auth.load(token, touch=False))

    def test_existing_short_password_can_sign_in_only_to_change(self):
        self.registry.provision("Earlier")
        migrate_legacy(self.db, self.registry, {"Earlier": old_hash("Fable-24")}, {}, frozenset(), apply=True)
        first = AuthService(self.db)
        with account_server(self.registry, first) as origin:
            client = Client(origin)
            self.assertTrue(client.login("Earlier", "Fable-24")[1]["must_change_password"])
            self.assertEqual(client.call("/v1/profile/me")[0], 401)
            self.assertEqual(client.call("/v1/workspace/recent", {})[0], 403)
            status, session, _ = client.call("/v1/auth/password/change", {
                "current_password": "Fable-24", "new_password": "river granite bookcase",
            })
            self.assertEqual(status, 200)
            self.assertFalse(session["must_change_password"])

    def test_approval_matches_current_request_and_revokes_access(self):
        with account_server(self.registry, self.auth) as origin:
            owner = Client(origin)
            owner.login("Original")
            self.assertEqual(owner.call("/v1/privacy/delete-request",
                                        {"confirmation": "DELETE", "current_password": OLD_PASSWORD})[0], 200)
            request = self.admin.deletion_requests()[0]
            self.assertFalse(request["approved"])
            with self.assertRaisesRegex(ValueError, "changed"):
                self.admin.approve_deletion("Original", "different-request")
            self.admin.approve_deletion("Original", request["request_id"])
            self.admin.approve_deletion("Original", request["request_id"])
            self.assertTrue(self.admin.deletion_requests()[0]["approved"])
            self.assertEqual(owner.call("/v1/auth/session")[0], 401)
            self.assertEqual(owner.login("Original")[0], 401)
            with self.assertRaisesRegex(ValueError, "frozen"):
                self.admin.manage("Original", "enable")
            self.assertTrue((self.registry.path("Original") / "data" / "study.db").is_file())

    def test_owner_export_includes_history_and_template_store(self):
        from hashlib import sha256

        with self.registry.application("Original", "unlimited").store() as store:
            for index in range(105):
                store.session_open(f"Synthetic course {index}", f"Synthetic course {index}")
        with self.registry.application("Invite", "default").store() as store:
            store.session_open("Separate workspace exercise", "Separate workspace exercise")
        with account_server(self.registry, self.auth) as origin:
            client = Client(origin)
            client.login("Original")
            route = "/v1/privacy/export-full"
            payload = {"current_password": OLD_PASSWORD}
            self.assertEqual(client.call(route, payload, headers={"X-CSRF-Token": ""})[0], 403)
            code, result, headers = client.call(route, payload)
            self.assertEqual(code, 200, result)
            self.assertEqual(headers.get("Cache-Control"), "no-store")
            records = result["records"]
            self.assertEqual(len(records["study"]["session"]), 106)
            self.assertIn("template", records["templates"])
            self.assertNotIn("Separate workspace exercise", json.dumps(records))
            self.assertNotIn("password_hash", records["identity"])
            self.assertNotIn("web_receipt", records["study"])
            self.assertEqual(result["section_sha256"], {
                section: sha256(_canonical(value)).hexdigest() for section, value in records.items()})
            with patch("learning_web.account_export._LIMIT_ROWS", 10):
                limited = client.call(route, payload)
                self.assertEqual((limited[0], limited[1]["code"]), (413, "E_EXPORT_LIMIT"))

    def test_erasure_retries_and_is_applied_when_recovering_an_older_set(self):
        captured = self.root / "before-erasure"
        snapshot = backup_set(self.db, self.registry, captured, rehearse=True)
        ledger = self.root / "isolated-ledger"
        ledger.mkdir()
        checkpoint = self.root / "trusted-checkpoints"
        checkpoint.mkdir()
        marker = initialize_ledger(ledger, self.registry.root, self.db.path.parent, checkpoint=checkpoint)
        with account_server(self.registry, self.auth) as origin:
            client = Client(origin)
            client.login("Original")
            self.assertEqual(client.call("/v1/privacy/delete-request",
                                        {"confirmation": "DELETE", "current_password": OLD_PASSWORD})[0], 200)
        request = self.admin.deletion_requests()[0]
        ident = request["request_id"]
        self.admin.approve_deletion("Original", ident)
        args = (self.db, self.registry, "Original", ident, ledger, marker)
        kwargs = {"checkpoint": checkpoint}
        with self.assertRaisesRegex(ValueError, "retention"):
            purge_approved(*args, **kwargs)
        with self.db.connect() as db:
            approved = db.execute("SELECT updated_at FROM users WHERE username='Original'").fetchone()[0]
        with patch("learning_web.account_retention.time", return_value=approved + RETENTION_SECONDS):
            with patch("learning_web.account_retention.forget_identity", side_effect=RuntimeError("interrupted")):
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    purge_approved(*args, **kwargs)
            from store import Store
            from errors import ToolError
            with self.assertRaises(ToolError):
                Store(self.registry.path("Original"))
            in_progress = backup_set(self.db, self.registry, self.root / "interrupted-backup", rehearse=True)
            self.assertEqual(in_progress["workspaces"], 1)
            self.assertEqual(purge_approved(*args, **kwargs)["state"], "erased")
            self.assertEqual(purge_approved(*args, **kwargs)["state"], "already_erased")
        self.assertFalse(self.registry.path("Original").exists())
        self.assertTrue(self.registry.path("Invite").exists())
        restored = self.root / "restored-isolated"
        kwargs = {"expected_digest": snapshot["manifest_sha256"], "ledger": ledger, "ledger_id": marker,
                  "checkpoint": checkpoint}
        with self.assertRaisesRegex(ValueError, "ledger ID"):
            recover_backup_set(captured, restored, **{**kwargs, "ledger_id": "0" * 32})
        result = recover_backup_set(captured, restored, **kwargs)
        self.assertEqual(result["workspaces"], 1)
        self.assertTrue(result["production_reconciliation_required"])
        self.assertFalse((restored / "workspaces" / "Original").exists())
        self.assertTrue((restored / "workspaces" / "Invite" / ".model-disabled-restore").is_file())
        target = AuthStore(restored / "workspaces-auth" / "accounts.db")
        with target.connect() as db:
            rows = [tuple(row) for row in db.execute("SELECT username,status,password_hash FROM users")]
        self.assertEqual(rows, [("Invite", "disabled", None)])
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            AccountAdmin(target, WorkspaceRegistry(restored / "workspaces")).manage("Invite", "enable")
        head = json.loads((checkpoint / "deletion-head.json").read_text(encoding="ascii"))
        (ledger / (head["sha256"] + ".json")).unlink()
        with self.assertRaisesRegex(ValueError, "ledger record"):
            recover_backup_set(captured, self.root / "incomplete-recovery", **kwargs)

    def test_account_requests_do_not_run_privileged_workspace_migrations(self):
        from errors import ToolError
        from storage.security_gateway import connect
        from store import RUNTIME_SCHEMA
        path = self.registry.path("Original") / "data" / "study.db"
        with self.registry.application("Original", "unlimited").store() as store:
            self.assertTrue(store.prepared())
        db = connect(path)
        try:
            with db:
                db.execute("UPDATE meta SET key='obsolete_runtime_schema' WHERE key=?", (RUNTIME_SCHEMA,))
        finally:
            db.close()
        with patch("store.migrate_main", side_effect=AssertionError("runtime tried migration")):
            with self.assertRaisesRegex(ToolError, "维护检查"):
                with self.registry.application("Original", "unlimited").store():
                    self.fail("unprepared workspace unexpectedly opened")
        archives = self.root / "runtime-preflight"
        with patch.dict(os.environ, {"STUDY_AUTH_UPGRADE_BACKUPS": ""}):
            with self.assertRaisesRegex(ValueError, "verified backup destination"):
                prepare_runtime_workspaces(self.db, self.registry, self.auth.workspaces(), require_backup=True)
        self.assertEqual(self.registry.unprepared(self.auth.workspaces()), ["Original"])
        with patch.dict(os.environ, {"STUDY_AUTH_UPGRADE_BACKUPS": str(archives)}):
            prepare_runtime_workspaces(self.db, self.registry, self.auth.workspaces())
            prepare_runtime_workspaces(self.db, self.registry, self.auth.workspaces())
        snapshots = list(archives.iterdir())
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(verify_backup_set(snapshots[0])["integrity"], "ok")
        with self.registry.application("Original", "unlimited").store() as store:
            self.assertTrue(store.prepared())

    def test_profile_revisions_session_revocation_and_export_stay_owner_scoped(self):
        self.admin.add("Another", NEW_PASSWORD)
        with account_server(self.registry, self.auth) as origin:
            first, second, device = (Client(origin) for _ in range(3))
            self.assertEqual(first.login("Original")[0], 200)
            self.assertEqual(device.login("Original")[0], 200)
            second.login("Another", NEW_PASSWORD)
            self.assertEqual(second.call("/v1/auth/password/change", {
                "current_password": NEW_PASSWORD, "new_password": "quiet bridge between rivers",
            })[0], 200)
            value = {"display_name": "My nickname", "locale": "en", "timezone": "UTC",
                     "draft_policy": "same_tab_explicit", "revision": 0}
            self.assertEqual(first.call("/v1/profile/update", {**value, "role": "owner"})[0], 400)
            self.assertEqual(first.call("/v1/profile/update", value)[1]["revision"], 1)
            self.assertEqual(first.call("/v1/profile/update", value)[0], 409)
            self.assertEqual(second.call("/v1/profile/me")[1]["display_name"], "")
            other = next(row for row in first.call("/v1/auth/sessions")[1]["sessions"] if not row["current"])
            self.assertEqual(second.call("/v1/auth/session/revoke", {
                "session_id": other["id"], "current_password": "quiet bridge between rivers",
            })[0], 404)
            self.assertEqual(first.call("/v1/auth/session/revoke", {
                "session_id": other["id"], "current_password": OLD_PASSWORD,
            })[0], 200)
            self.assertEqual(device.call("/v1/profile/me")[0], 401)
            status, export, headers = first.call("/v1/privacy/export", {"current_password": OLD_PASSWORD})
            self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
            self.assertEqual(export["study"]["courses"]["records"][0]["id"], self.original)
            self.assertNotIn("password", json.dumps(export))
            self.assertNotIn("token_digest", json.dumps(export))
            pending = first.call("/v1/privacy/delete-request", {
                "current_password": OLD_PASSWORD, "confirmation": "DELETE",
            })[1]
            self.assertTrue(pending["deletion_request"]["request_id"])
            self.assertIsNone(first.call("/v1/privacy/cancel-delete", {"current_password": OLD_PASSWORD})[1]["deletion_request"])

    def test_revoked_session_cannot_commit_inflight_model_result(self):
        entered, release = Event(), Event()

        class DelayedModel(WebModel):
            def generate(self, *args, **kwargs):
                generated = super().generate(*args, **kwargs)
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("Test did not release provider")
                return generated

        with account_server(self.registry, self.auth, provider=DelayedModel()) as origin:
            learner = Client(origin)
            learner.login("Original")
            token = next(iter(learner.jar)).value
            replies = []
            worker = Thread(target=lambda: replies.append(learner.call("/v1/knowledge/answer", {"question": "A topic"})[0]))
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                self.auth.logout(self.auth.load(token))
            finally:
                release.set()
                worker.join(7)
            self.assertEqual(replies, [401])
        with self.registry.application("Original", "unlimited").store() as store:
            self.assertEqual(store.main.execute("SELECT count(*) FROM knowledge_note").fetchone()[0], 0)
            self.assertEqual(store.main.execute("SELECT status FROM web_model_run").fetchone()[0], "ok")

    def test_coordinated_backup_set_restores_all_bound_workspaces(self):
        destination = self.root / "private-backup-set"
        captured = backup_set(self.db, self.registry, destination)
        self.assertEqual(captured["workspaces"], 2)
        checked = verify_backup_set(destination, captured["manifest_sha256"])
        self.assertEqual((checked["workspaces"], checked["manifest_verification"]), (2, "external_digest"))
        self.assertEqual(verify_backup_set(destination)["manifest_verification"], "internal_only")
        alias = self.root / "alias"
        alias.mkdir()
        with TemporaryDirectory(dir=self.root) as scratch:
            noncanonical = alias / ".." / Path(scratch).name
            with patch("learning_web.account_backup.TemporaryDirectory", return_value=nullcontext(noncanonical)):
                checked = verify_backup_set(destination, captured["manifest_sha256"])
                self.assertEqual(checked["workspaces"], 2)
        with self.assertRaisesRegex(ValueError, "external SHA-256"):
            verify_backup_set(destination, "0" * 64)
        archive = next(destination.glob("*.tar.gz"))
        with archive.open("ab") as output:
            output.write(b"changed")
        with self.assertRaisesRegex(ValueError, "external SHA-256"):
            verify_backup_set(destination, captured["manifest_sha256"])

    def test_production_upgrade_rehearses_backup_before_revoking_old_sessions(self):
        token, existing = self.auth.login("Original", OLD_PASSWORD)
        with self.db.connect(write=True, maintenance=True) as db:
            db.execute("ALTER TABLE auth_sessions DROP COLUMN device")
            db.execute("DROP TABLE user_profile")
            db.execute("DROP TABLE data_requests")
            db.execute("DELETE FROM schema_migrations WHERE version>=2")
        self.assertTrue(self.auth.load(token))
        self.db.path.with_name(".initialized").touch()
        archives = self.root / "safe-preflight"
        with patch.dict(os.environ, {"STUDY_AUTH_UPGRADE_BACKUPS": str(archives)}):
            open_deployed_auth(self.db, self.registry, migrate=False)
        self.assertEqual(self.db.version(), 3)
        self.assertIsNone(self.auth.load(token))
        self.assertEqual(self.auth.login("Original", OLD_PASSWORD)[1].user["id"], existing.user["id"])
        saved, = archives.iterdir()
        self.assertEqual(verify_backup_set(saved)["workspaces"], 2)

    def test_http_cookie_migration_csrf_isolation_and_logout(self):
        with account_server(self.registry, self.auth) as origin:
            alice, bob = Client(origin), Client(origin)
            self.assertIn(b'id="login-form"', alice.call("/")[1])
            self.assertEqual(alice.call("/app")[2]["Location"], "/login")
            self.assertEqual(alice.call("/app.js")[0], 401)
            self.assertEqual(alice.call("/v1/workspace/recent", {}, headers={"Authorization": "Bearer " + LEGACY_TOKEN})[0], 401)
            data = {"username": "original", "password": OLD_PASSWORD}
            self.assertEqual(alice.call("/v1/auth/login", data, origin=False)[0], 403)
            self.assertEqual(alice.call("/v1/auth/login", data, headers={"Origin": "https://other.example"})[0], 403)
            self.assertEqual(alice.login("unknown", "wrong")[1], alice.login("Original", "wrong")[1])
            code, session, response = alice.login("original")
            self.assertEqual(code, 200)
            self.assertNotIn("workspace_key", session)
            self.assertFalse(session["must_change_password"])
            cookie = response["Set-Cookie"]
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=Lax", cookie)
            raw_token = next(iter(alice.jar)).value
            with self.db.connect() as db:
                saved = dict(db.execute("SELECT * FROM auth_sessions").fetchone())
                self.assertNotIn(raw_token, saved.values())
                self.assertEqual(len(saved["token_digest"]), 64)
            self.assertEqual(alice.call("/v1/auth/session")[1], session)
            self.assertEqual(alice.call("/app")[0], 200)
            from project_version import SERVER_VERSION
            self.assertEqual(alice.call("/versionz")[1]["version"], SERVER_VERSION)
            self.assertEqual(alice.call("/v1/workspace/recent", {}, origin=False)[0], 403)
            self.assertEqual(alice.call("/v1/workspace/recent", {}, headers={"X-CSRF-Token": "false"})[0], 403)
            self.assertEqual(alice.call("/v1/workspace/recent", {}, headers={"Authorization": "Bearer " + LEGACY_TOKEN})[0], 401)
            existing = {"session_id": self.original}
            self.assertEqual(alice.call("/v1/learning/state", existing)[0], 200)
            self.assertIsNone(alice.call("/v1/model/status", {})[1]["call_limit"])
            activation = {"username": "Invite", "activation_code": LEGACY_TOKEN, "new_password": NEW_PASSWORD}
            self.assertEqual(bob.call("/v1/auth/activate", activation)[0], 200)
            self.assertEqual(bob.call("/v1/auth/activate", activation)[0], 401)
            self.assertEqual(bob.call("/v1/learning/state", existing, headers={"X-Study-Workspace": "Original"})[0], 404)
            self.assertEqual(bob.call("/v1/workspace/recent", {})[1]["history"], [])
            self.assertEqual(alice.call("/v1/auth/logout", {})[0], 204)
            self.assertEqual(Client(origin).call("/v1/auth/session",
                             headers={"Cookie": "study_dev_session=" + raw_token})[0], 401)
            self.assertEqual(alice.call("/v1/auth/logout", {})[0], 204)

    def test_password_rotation_restarts_and_independent_backup(self):
        token, current = self.auth.login("Original", OLD_PASSWORD)
        other, _ = self.auth.login("Original", OLD_PASSWORD)
        self.assertIsNotNone(AuthService(self.db).load(token))
        replacement, _ = self.auth.change(current, OLD_PASSWORD, NEW_PASSWORD)
        self.assertIsNone(self.auth.load(token))
        self.assertIsNone(self.auth.load(other))
        self.assertEqual(migrate_legacy(self.db, *self.legacy, apply=True)["already_imported"], 2)
        with self.assertRaises(AuthError):
            self.auth.login("Original", OLD_PASSWORD)
        self.assertEqual(self.auth.load(replacement).user["workspace_key"], "Original")
        self.admin.manage("Original", "disable")
        self.assertIsNone(self.auth.load(replacement))
        migrate_legacy(self.db, *self.legacy, apply=True)
        with self.assertRaises(AuthError):
            self.auth.login("Original", NEW_PASSWORD)
        self.admin.manage("Original", "enable")
        valid, _ = self.auth.login("Original", NEW_PASSWORD)
        archive = self.root / "isolated" / "account-backup.db"
        self.db.backup(archive)
        self.assertEqual(verify_backup(archive)["sessions"], 0)
        isolated = AuthService(AuthStore(archive))
        self.assertIsNone(isolated.load(valid))
        dry = self.admin.list()
        self.assertNotIn("password_hash", dry[0])
        self.assertNotIn("password_hash", dry[1])

    def test_new_account_force_change_and_rate_limit(self):
        with account_server(self.registry, self.auth) as origin:
            account = Client(origin)
            self.admin.add("New-Student", OLD_PASSWORD)
            self.assertTrue(account.login("new-student")[1]["must_change_password"])
            self.assertEqual(account.call("/v1/workspace/recent", {})[1]["code"], "E_PASSWORD_CHANGE_REQUIRED")
            self.assertEqual(account.call("/v1/auth/password/change", {
                "current_password": OLD_PASSWORD, "new_password": "short"})[1]["code"], "E_PASSWORD_POLICY")
            self.assertEqual(account.call("/v1/auth/password/change", {
                "current_password": OLD_PASSWORD, "new_password": "password"})[1]["code"], "E_PASSWORD_POLICY")
            status, updated, _ = account.call("/v1/auth/password/change", {
                "current_password": OLD_PASSWORD, "new_password": "Navo-seven-24-Fox"})
            self.assertEqual(status, 200)
            self.assertFalse(updated["must_change_password"])
            self.assertEqual(account.call("/v1/workspace/recent", {})[0], 200)
            for _ in range(5):
                self.assertEqual(account.login("not-a-user", "wrong")[0], 401)
            status, _, headers = account.login("not-a-user", "wrong")
            self.assertEqual(status, 429)
            self.assertGreater(int(headers["Retry-After"]), 0)
            self.assertEqual(account.call("/healthz")[0], 200)

    def test_expired_sessions_invalid_initialization_and_conflict(self):
        clock = [1_000_000]
        auth = AuthService(self.db, idle=60, lifetime=120, clock=lambda: clock[0])
        token, _ = auth.login("Original", OLD_PASSWORD)
        clock[0] += 55
        self.assertIsNotNone(auth.load(token))
        clock[0] += 60
        self.assertIsNone(auth.load(token))
        with self.assertRaisesRegex(ValueError, "conflict"):
            migrate_legacy(self.db, self.registry, {"original": old_hash(OLD_PASSWORD)},
                           {"Original": LEGACY_TOKEN}, frozenset())
        other = AuthStore(self.root / "another-auth" / "accounts.db")
        other.path.parent.mkdir()
        (other.path.parent / ".initialized").touch()
        with self.assertRaisesRegex(ValueError, "missing"):
            open_deployed_auth(other, self.registry, migrate=True)
