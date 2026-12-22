"""Exact fictional D20 and D21 guard writes against external workerd storage."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import subprocess
import unittest
from unittest.mock import patch
from uuid import UUID

from desktop_outbox import _Ticket
from portal import assignment_inbox as d21
from portal.card_assignments import _pack
from portal.storage import _slot_lock

import test_portal_d21_durable_sync as paired

BRIDGE = Path(__file__).resolve().parents[2] / "scripts/g41-fictional-marker/fixture-bridge.mjs"


@contextmanager
def _marker():
    with subprocess.Popen(["node", str(BRIDGE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as process, selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)

        def ask(op, guards, **fields):
            process.stdin.write(json.dumps({"op": op, "pair": guards, **fields}) + "\n")
            process.stdin.flush()
            if not selector.select(10):
                raise TimeoutError("The isolated workerd marker did not answer")
            reply = process.stdout.readline()
            if not reply:
                raise RuntimeError("The isolated workerd marker stopped")
            return json.loads(reply)["status"]
        try:
            yield ask
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _pointer(side, state):
    revision_key = {"desktop": "guard_revision", "portal": "revision"}[side]
    return {"revision": state[revision_key], "digest": sha256(_pack(state)).hexdigest()}


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires the local workerd fixture")
class PairedMarkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_type = type("PairedMarkerFixture", (paired.DurableAssignmentTests,), {})
        cls.addClassCleanup(cls.fixture_type.doClassCleanups)
        cls.fixture_type.setUpClass()

    def setUp(self):
        self.ask = self.enterContext(_marker())
        self.f = self.fixture_type("test_d24_r1_three_returns_shared_ack_lost_reply_and_restart")
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def guards(self):
        desktop = self.f.store._desktop_outbox
        inbox = self.f.inbox
        with desktop.lock, _slot_lock(inbox.path.parent), inbox._db() as db:
            actual = d21._mark(db)
            self.assertEqual(d21._read_guard(inbox.guard), actual)
            return {"desktop": _pointer("desktop", desktop.verify()),
                    "portal": _pointer("portal", actual["state"])}

    def desktop_snapshot(self, snapshot=None):
        store = self.f.store
        guard = store._desktop_outbox.path
        store.close()
        if snapshot is None:
            snapshot = {p: p.read_bytes() for p in (guard, *self.f.root.glob("*.sqlite3"))}
        else:
            for path, data in snapshot.items():
                path.write_bytes(data)
        self.f.d24_r1_reopen()
        return snapshot

    def portal_snapshot(self, snapshot=None):
        inbox = self.f.inbox
        with _slot_lock(inbox.path.parent):
            if snapshot is None:
                return {p: p.read_bytes() for p in (inbox.path, inbox.guard)}
            for path, data in snapshot.items():
                path.write_bytes(data)

    def transition(self, status, op, side, commit, peers, state):
        guards = {**peers, side: _pointer(side, state)}
        self.assertEqual(self.ask(op, guards, side=side, ticket=UUID(commit).hex), status)

    def test_exact_journals_and_their_older_copies(self):
        before_desktop = self.desktop_snapshot()
        before_portal = self.portal_snapshot()
        first = self.guards()
        self.assertEqual(self.ask("provision", first), 201)
        desktop_begin, desktop_finish = _Ticket._begin, _Ticket.after_commit

        def begin(ticket):
            self.transition(200, "prepare", "desktop", ticket.commit_id, first, ticket.previous)
            return desktop_begin(ticket)

        def finish(ticket):
            desktop_finish(ticket)
            self.assertEqual(ticket.next, ticket.owner.verify())
            self.transition(200, "finish", "desktop", ticket.commit_id, first, ticket.next)

        with patch.object(_Ticket, "_begin", begin), patch.object(_Ticket, "after_commit", finish):
            self.f.stage(self.f.digital, digital=True)
        sent = self.guards()
        self.assertEqual(self.ask("verify", sent), 200)

        inbox = self.f.inbox
        real_write, real_publish = d21._write_guard, inbox._publish_check
        commit = None

        def write(path, value):
            nonlocal commit
            if path == inbox.pending:
                commit = value["next_commit_id"]
                self.transition(200, "prepare", "portal", commit, sent, d21._read_guard(inbox.guard)["state"])
            return real_write(path, value)

        def publish(db, mark, *args, **kwargs):
            real_publish(db, mark, *args, **kwargs)
            self.assertEqual(mark, d21._mark(db))
            self.transition(200, "finish", "portal", commit, sent, mark["state"])

        source = self.f.witness()
        message = self.f.exchange(source, 1, 3)
        with patch.object(d21, "_write_guard", side_effect=write), patch.object(
                inbox, "_publish_check", side_effect=publish):
            self.assertEqual(json.loads(self.f.deliver(source, message))["status"], "committed")
        synced = self.guards()
        self.assertEqual(self.ask("verify", synced), 200)
        after_desktop = self.desktop_snapshot()
        after_portal = self.portal_snapshot()
        self.assertEqual(self.guards(), synced)
        self.portal_snapshot(before_portal)
        self.assertEqual(self.guards(), sent)
        self.assertEqual(self.ask("verify", self.guards()), 409)
        self.desktop_snapshot(before_desktop)
        self.assertEqual(self.guards(), first)
        self.assertEqual(self.ask("verify", self.guards()), 409)
        self.portal_snapshot(after_portal)
        self.assertEqual(self.guards(), {**synced, "desktop": first["desktop"]})
        self.assertEqual(self.ask("verify", self.guards()), 409)
        self.desktop_snapshot(after_desktop)
        self.assertEqual(self.guards(), synced)
        self.assertEqual(self.ask("verify", self.guards()), 200)
