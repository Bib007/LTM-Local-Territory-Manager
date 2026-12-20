"""Transactional synthetic admin decisions after signed f71-fixture/1 intake."""
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from portal import content_profile as p
from portal.fixtures import fixture_id, generate
from portal.fixture_proposal_delivery import VERSION, _Receiver
from portal.fixture_proposal_decisions import FixtureProposalDecisions
from scripts.start_ltm2_fixture import ROOT, seed_desktop


class FixtureProposalDecisionsTest(unittest.TestCase):
    def test_exact_approval_paths_and_current_admin(self):
        import sys

        sys.path.insert(0, str(ROOT / "distrikt/app"))
        self.addCleanup(sys.path.remove, str(ROOT / "distrikt/app"))
        from profile_accounts import ProfileAccounts
        from store import Store

        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm2-desktop-fictional-")))
        store = Store(root)
        self.addCleanup(store.close)
        seed_desktop(store, generate("small"))
        accounts = ProfileAccounts(root)
        password = "fictional decision fixture only"
        accounts.bootstrap("Administrator", password)
        token = accounts.login("Administrator", password, "test-admin")
        role = accounts.save_role(token, "Reader", ["publishers.view"])
        accounts.save_user(token, "Reader", [role], password=password)
        reader = accounts.login("Reader", password, "test-reader")
        people = {row["name"]: row for row in store.all("publishers")}
        sender, desktop = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        uid = lambda: str(uuid4())
        scope = uid(), uid(), uid(), 1, fixture_id("group", 1), 1
        receiver = _Receiver(root / "f71-fictional-inbox.sqlite", sender.public_key(), desktop, scope)
        journal = FixtureProposalDecisions(receiver, accounts, store, "small")

        def submit(name):
            row = dict(zip(("installation", "epoch", "actor", "auth_revision", "group", "group_revision"), scope))
            row.update(version=VERSION, proposal=uid(), request=uid(), operation=uid(),
                       payload_sha256="b"*64, name=name, reason="Fiktiv begrundelse")
            raw = p.canonical(row)
            ack, signature = receiver.deliver(raw, sender.sign(raw))
            desktop.public_key().verify(signature, ack)
            return dict(proposal_id=row["proposal"], digest=p.loads(ack)["digest"])

        first = submit("TEST-PUBLISHER-001")
        second = submit("TEST-PUBLISHER-002")
        third = submit("Fiktivt navn")
        fourth = submit("Fiktivt andet forslag")
        with self.assertRaises(PermissionError):
            journal.list(reader)
        with self.assertRaises(PermissionError):
            journal.decide(reader, **first, action="reject")
        with self.assertRaises(ValueError):
            journal.decide(token, **(first | {"digest": "a"*64}), action="reject")
        with self.assertRaises(ValueError):
            journal.decide(token, **second, action="existing", publisher_id=people["TEST-PUBLISHER-002"]["id"])
        with self.assertRaises(ValueError):
            journal.decide(token, **first, action="existing", publisher_id=people["TEST-PUBLISHER-003"]["id"])
        self.assertTrue(all(row["action"] is None for row in journal.list(token)))

        action = dict(action="existing", publisher_id=people["TEST-PUBLISHER-001"]["id"])
        decision = journal.decide(token, **first, **action)
        self.assertEqual(journal.decide(token, **first, **action), decision)
        with self.assertRaises(ValueError):
            journal.decide(token, **first, action="reject")

        self.assertEqual(journal.decide(token, **second, action="reject")["action"], "reject")
        with self.assertRaises(ValueError):
            journal.decide(token, **third, action="new_name", new_name="test-publisher-002")
        self.assertEqual(journal.decide(token, **third, action="new_name", new_name="TEST Nyt navn")["action"], "new_name")
        with self.assertRaises(ValueError):
            journal.decide(token, **fourth, action="new_name", new_name="ＴＥＳＴ  nyt navn")

        self.assertEqual([row["action"] for row in journal.list(token)], ["existing", "reject", "new_name", None])
        self.assertEqual({row["name"]: row for row in store.all("publishers")}, people)
        self.assertEqual(len(accounts.data["users"]), 2)
        accounts.logout(token)
        with self.assertRaises(PermissionError):
            journal.decide(token, **fourth, action="reject")

    def test_decision_over_real_desktop_http(self):
        import http.cookiejar
        import json
        import re
        import sys
        import sqlite3
        from contextlib import closing
        from threading import Thread
        from unittest.mock import patch
        from urllib.error import HTTPError
        from urllib.request import build_opener, HTTPCookieProcessor, Request

        sys.path.insert(0, str(ROOT / "distrikt/app"))
        self.addCleanup(sys.path.remove, str(ROOT / "distrikt/app"))
        from server import Server
        from store import Store

        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm2-desktop-fictional-")))
        store = Store(root)
        self.addCleanup(store.close)
        seed_desktop(store, generate("small"))
        server = Server(("127.0.0.1", 0), store)
        self.addCleanup(server.server_close)
        server.update_checker.fetcher = lambda: []
        password = "fictional decision fixture only"
        server.accounts.bootstrap("Administrator", password)
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

        def request(path, data=None, token=None):
            headers = {"Origin": server.origin}
            payload = None
            if token:
                headers["X-Distrikt-Token"] = token
            if data is not None:
                payload = json.dumps(data).encode()
                headers["Content-Type"] = "application/json"
            try:
                response = opener.open(Request(server.origin + path, data=payload, headers=headers), timeout=5)
            except HTTPError as error:
                response = error
            with response:
                return response.status, response.read()

        route = "/api/portal/fixture-proposal-decision"
        self.assertEqual(request("/api/login", {"name":"Administrator", "password":password})[0], 200)
        code, html = request("/")
        self.assertEqual(code, 200)
        token = re.search(rb'<meta name="app-token" content="([^"]+)">', html).group(1).decode()
        self.assertEqual(request(route, {}, token)[0], 404)

        uid = lambda: str(uuid4())
        sender, desktop = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        scope = uid(), uid(), uid(), 1, fixture_id("group", 1), 1
        receiver = _Receiver(root / "f71-fictional-inbox.sqlite", sender.public_key(), desktop, scope)
        server.fixture_proposal_inbox = receiver.inbox
        server.fixture_proposal_decisions = FixtureProposalDecisions(receiver, server.accounts, store, "small")
        row = dict(zip(("installation", "epoch", "actor", "auth_revision", "group", "group_revision"), scope))
        row.update(version=VERSION, proposal=uid(), request=uid(), operation=uid(),
                   payload_sha256="b"*64, name="TEST-PUBLISHER-001", reason="Fictitious")
        raw = p.canonical(row)
        ack, signature = receiver.deliver(raw, sender.sign(raw))
        desktop.public_key().verify(signature, ack)
        data = {"proposal_id": row["proposal"], "digest": p.loads(ack)["digest"], "action": "reject"}

        code, raw_state = request("/api/state", token=token)
        self.assertEqual(code, 200)
        before = json.loads(raw_state)
        self.assertEqual(before["settings"]["fixture_proposal_review"][0]["matches"][0]["name"],
                         "TEST-PUBLISHER-001")
        self.assertEqual(request(route, data)[0], 403)
        self.assertEqual(request(route, data | {"group_id": uid()}, token)[0], 400)

        def copy_db(src, dst):
            self.assertFalse(dst.exists())
            dst.touch(mode=0o600, exist_ok=False)
            with (closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as source,
                  closing(sqlite3.connect(dst)) as output):
                source.backup(output)
                self.assertEqual(output.execute("PRAGMA quick_check").fetchall(), [("ok",)])

        original = receiver.path
        old_copy = root / "f71-test-before-decision.sqlite"
        copy_db(original, old_copy)
        for _ in range(2):
            code, response = request(route, data, token)
            self.assertEqual(code, 200, response)
            self.assertEqual(json.loads(response), {"ok": True, "action": "reject"})
        code, raw_state = request("/api/state", token=token)
        self.assertEqual(code, 200)
        after = json.loads(raw_state)
        self.assertEqual(after["settings"]["fixture_proposal_review"][0]["action"], "reject")
        self.assertEqual(after["publishers"], before["publishers"])
        decision, signature = receiver.signed_decision(row["proposal"])
        desktop.public_key().verify(signature, decision)
        self.assertEqual(p.loads(decision), {"version": VERSION, "proposal": row["proposal"],
                                             "digest": data["digest"], "state": "rejected_in_fixture_desktop"})

        # Rehearse a cold restore into newly created, disconnected test
        # storage. The existing browser-authorized HTTP handler and signed
        # response read the copied SQLite bytes, not a mock decision.
        original_bytes = original.read_bytes()
        backup = root / "f71-test-current-checkpoint.sqlite"
        restored = root / "f71-test-restored.sqlite"
        copy_db(original, backup)
        copy_db(backup, restored)
        with patch.object(receiver, "path", old_copy):
            self.assertIsNone(receiver.signed_decision(row["proposal"]))
        with patch.object(receiver, "path", restored):
            self.assertEqual(receiver.signed_decision(row["proposal"]), (decision, signature))
            self.assertEqual(receiver.deliver(raw, sender.sign(raw)), (ack, desktop.sign(ack)))
            self.assertEqual(receiver.inbox(), [{"name": "TEST-PUBLISHER-001", "reason": "Fictitious"}])
            self.assertEqual(request(route, data, token)[0], 200)
            result_code, result_body = request("/api/state", token=token)
            self.assertEqual(result_code, 200)
            restored_state = json.loads(result_body)
            self.assertEqual(restored_state["settings"]["fixture_proposal_review"],
                             after["settings"]["fixture_proposal_review"])
            self.assertEqual(restored_state["publishers"], before["publishers"])
        self.assertEqual(original.read_bytes(), original_bytes)
