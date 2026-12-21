"""Snapshots, invitation defaults and concurrent export invalidation on temporary SQLite files."""
import io
import json
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from check_phase3_multi import DemoApp, NOW, PASSWORD, local_pilot, login, seed_load
from demo_server import build_archive
from demo_workflows import ApiError
from pilot_auth import read_cookie
from pilot_recovery import backup_database, restore_database, rights_manifest


class ProfileBoundaryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "new.sqlite3"
        self.clock = NOW

    def single(self, **kwargs):
        return DemoApp(self.path, lambda: self.clock, **kwargs)

    def test_legacy_demo_cannot_be_relabelled_or_overwritten(self):
        app = self.single(phase3_poc=True)
        app.run(lambda data, *_: [data.pop(k, None) for k in ("profile_mode", "admission", "formal_plan")])
        original = self.single(phase3_poc=True).route("GET", ("state",), {}, {})
        with self.assertRaises(ValueError):
            self.single(learner=True, admitted=True)
        self.assertEqual(original, self.single().route("GET", ("state",), {}, {}))
        self.assertTrue(original["admission"]["active"])
        self.assertEqual(original["profile_mode"], "demo")

    def test_no_upgrade_on_restart_or_expiry(self):
        self.single(learner=True)
        with self.assertRaises(ValueError):
            self.single(learner=True, admitted=True)
        self.path = self.path.with_name("pilot.sqlite3")
        self.single(learner=True, admitted=True)
        self.clock += timedelta(days=21)
        with self.assertRaises(ValueError):
            self.single(learner=True, admitted=True)
        self.assertFalse(self.single(learner=True).route("GET", ("state",), {}, {})["admission"]["active"])

    def test_default_invitation_and_operator_access(self):
        with local_pilot(0, "initial") as (app, _, base, _):
            for name, admitted in [("blank-profile", False), ("pilot-profile", True)]:
                app.invite(name, PASSWORD, **({"admitted": True} if admitted else {}))
                client = login(base, name)
                full = client.expect("GET", "/api/state")
                home = client.expect("GET", "/api/state?view=home")
                for key in ("account", "tasks", "admission", "quiz_eligibility", "server_now", "revision"):
                    self.assertEqual(full[key], home[key])
                self.assertFalse({"logs", "report", "report_history", "exports"} & home.keys())
                self.assertFalse(any("evidence_timeline" in t or "evidence" in t for t in home["topics"]))
                self.assertEqual(full["profile_mode"], "learner")
                self.assertEqual(full["logs"], [])
                self.assertEqual(full["report"]["quiz_batches"], 0)
                self.assertFalse(any(t["score"] is not None or t["evidence_timeline"] for t in full["topics"]))
                self.assertEqual(bool(home["admission"]), admitted)
                self.assertEqual(full["tasks"][0]["topic_id"], "K10" if admitted else "K01")

    def test_stale_history_snapshot(self):
        app = self.single(phase3_poc=True)
        api = ("topics", "K10", "history")
        page = app.route("GET", api, {"limit": ["1"]}, {})
        self.clock += timedelta(days=1)
        with self.assertRaises(ApiError) as rejected:
            app.route("GET", api, {"offset": ["1"], "snapshot": [page["snapshot"]]}, {})
        self.assertEqual(rejected.exception.status, 409)

    def test_graded_history_restart_retry_export_and_erasure(self):
        ledger = self.path.with_suffix(".jsonl")

        def start():
            return DemoApp(self.path, lambda: self.clock, multi_pilot=True, deletion_log=ledger)

        app = start()
        key = "load-quiz-000"
        names = ["paper-one", "paper-two"]
        owners = [app.invite(name, PASSWORD) for name in names]
        for i, owner in enumerate(owners):
            def populate(data, now, db):
                seed_load(data, now, db)
                paper = data["quizzes"][key]
                paper["questions"][0]["text"] = names[i]
                return paper["answers"]
            answers = app.run(populate, account_id=owner)
        with closing(app.connection()) as db:
            stored = json.loads(db.execute("SELECT body FROM profile WHERE id=?", (owners[0],)).fetchone()[0])
            self.assertIsInstance(stored["quizzes"][key], str)
            self.assertGreater(db.execute("SELECT COUNT(*) FROM graded_papers").fetchone()[0], 0)
        app = start()

        def call(method, path, payload=None):
            result = app.route(method, tuple(path.split("/")), {}, payload or {}, session_token=token)
            return result[0] if isinstance(result, tuple) else result

        for name in reversed(names):
            token = read_cookie(app.session("POST", None, {"username": name, "password": PASSWORD})[1])
            snapshot = call("GET", "quizzes/" + key)
            self.assertEqual(snapshot["questions"][0]["text"], name)
            retry = call("POST", f"quizzes/{key}/submit", {"answers": answers})
            self.assertEqual(retry["correct"], snapshot["result"]["correct"])
            self.assertEqual(retry["state"]["report"]["learning"]["practice_activity"]["batches"], 500)
        export = call("POST", "exports")["id"]
        app.tick()
        with ZipFile(io.BytesIO(call("GET", f"exports/{export}/download"))) as archive:
            papers = json.loads(archive.read("skillpath.json"))["quizzes"]
            self.assertEqual(len(papers), 500)
            self.assertEqual(papers[0]["questions"][0]["text"], names[0])
        call("POST", "account/deletion")
        backup, restored = self.path.with_suffix(".backup"), self.path.with_suffix(".restore")
        backup_database(self.path, backup)
        self.clock += timedelta(days=8)
        app.tick()
        with closing(app.connection()) as db:
            self.assertEqual(db.execute("SELECT DISTINCT account_id FROM graded_papers").fetchall(), [(owners[1],)])
        self.assertFalse(any(owner == owners[0] for owner, _ in app._graded.cache))
        restore_database(backup, restored, ledger)
        app = DemoApp(restored, lambda: self.clock, multi_pilot=True, deletion_log=ledger)
        with closing(app.connection()) as db:
            self.assertEqual(db.execute("SELECT id FROM profile").fetchall(), [(owners[1],)])
            self.assertEqual(db.execute("SELECT id FROM pilot_accounts").fetchall(), [(owners[1],)])
        for path in ("topics/K01/history", "quizzes/" + key, f"exports/{export}/download"):
            with self.assertRaises(ApiError) as stale:
                call("GET", path)
            self.assertEqual(stale.exception.status, 401)
        with self.assertRaises(ApiError):
            app.session("POST", None, {"username": names[0], "password": PASSWORD})
        token = read_cookie(app.session("POST", None, {"username": names[1], "password": PASSWORD})[1])
        self.assertGreater(call("GET", "topics/K01/history")["total"], 0)
        self.assertEqual(call("GET", "quizzes/" + key)["questions"][0]["text"], names[1])
        with self.assertRaises(ApiError) as foreign:
            call("GET", f"exports/{export}/download")
        self.assertEqual(foreign.exception.status, 404)

    def test_interrupted_withdrawal_survives_repeated_restores_and_export(self):
        ledger = self.path.with_suffix(".jsonl")
        app = DemoApp(self.path, lambda: self.clock, multi_pilot=True, deletion_log=ledger)
        app.invite("withdraw", PASSWORD)
        credentials = {"username": "withdraw", "password": PASSWORD}
        token = read_cookie(app.session("POST", None, credentials)[1])
        control = rights_manifest(ledger, app.recovery_id)

        def call(method, path, payload=None):
            response = app.route(method, tuple(path.split("/")), {}, payload or {}, session_token=token)
            return response[0] if isinstance(response, tuple) else response

        call("PATCH", "account/consent", {"enabled": True})
        job = call("POST", "exports")["id"]
        backup = self.path.with_suffix(".backup")
        backup_database(self.path, backup)
        withdraw = {"enabled": False, "scope": "plan"}

        def interrupt(snapshot, now):
            content = build_archive(snapshot, now)
            with patch("pilot_recovery._checkpoint", side_effect=RuntimeError("before SQLite commit")):
                with self.assertRaisesRegex(RuntimeError, "before SQLite commit"):
                    call("PATCH", "account/consent", withdraw)
            return content

        with patch("demo_server.build_archive", side_effect=interrupt):
            with self.assertRaises(ApiError) as blocked:
                app.tick()
        self.assertEqual(blocked.exception.status, 503)
        recorded = control.read_bytes()
        expected = {"plan": False, "journal": True}
        for run in (1, 2):
            restored = self.path.with_suffix(f".restore-{run}")
            restore_database(backup, restored, ledger)
            app = DemoApp(restored, lambda: self.clock, multi_pilot=True, deletion_log=ledger)
            with self.assertRaises(ApiError) as old_session:
                call("GET", "state")
            self.assertEqual(old_session.exception.status, 401)
            token = read_cookie(app.session("POST", None, credentials)[1])
            self.assertEqual(call("GET", "state")["account"]["consents"], expected)
            self.assertEqual(call("PATCH", "account/consent", withdraw)["account"]["consents"], expected)
            app.tick()
            with ZipFile(io.BytesIO(call("GET", f"exports/{job}/download"))) as archive:
                exported = json.loads(archive.read("skillpath.json"))
                self.assertEqual(exported["account"]["consents"], expected)
            self.assertEqual(control.read_bytes(), recorded)

        with patch("demo_server.state_view", side_effect=RuntimeError("lost response after commit")):
            with self.assertRaises(RuntimeError):
                call("PATCH", "account/consent", {"enabled": False, "scope": "journal"})
        committed = control.read_bytes()
        self.assertEqual(json.loads(committed)["sequence"], json.loads(recorded)["sequence"] + 1)
        self.assertFalse(any(call("PATCH", "account/consent", {"enabled": False})["account"]["consents"].values()))
        self.assertEqual(control.read_bytes(), committed)

    def test_delete_during_zip_generation_cannot_republish_journal(self):
        app = DemoApp(self.path, lambda: self.clock, multi_pilot=True, deletion_log=self.path.with_suffix(".jsonl"))
        app.invite("zip-race", PASSWORD)
        _, cookie = app.session("POST", None, {"username": "zip-race", "password": PASSWORD})
        token = read_cookie(cookie)

        def call(method, path, payload=None):
            response = app.route(method, tuple(path.split("/")), {}, payload or {}, session_token=token)
            return response[0] if isinstance(response, tuple) else response

        key = call("POST", "journals", {"text": "delete-while-zipping"})["logs"][0]["id"]
        job = call("POST", "exports")["id"]

        def interleaved(source, now):
            self.assertFalse(app._writer.locked())
            saved = build_archive(source, now)
            preview = call("POST", "journals/" + key + "/delete-preview")
            call("DELETE", "journals/" + key, {"preview_token": preview["preview_token"]})
            return saved

        with patch("demo_server.build_archive", side_effect=interleaved):
            app.tick()
        self.assertEqual(call("GET", "exports/" + job)["status"], "pending")
        app.tick()
        with ZipFile(io.BytesIO(call("GET", f"exports/{job}/download"))) as archive:
            self.assertEqual(json.loads(archive.read("skillpath.json"))["journals"], [])
            self.assertFalse(any(b"delete-while-zipping" in archive.read(n) for n in archive.namelist()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
