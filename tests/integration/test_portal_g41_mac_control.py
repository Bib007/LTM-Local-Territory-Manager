"""The isolated witness authenticates both peers without enabling sync."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import sqlite3
from unittest.mock import patch
from ipaddress import ip_address
import multiprocessing
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID
from portal import assignment_inbox as d21
from portal.storage import _slot_owned
from scripts.ltm2_fictional_pair_anchor import _portal
import test_portal_d21_durable_sync as paired
from scripts import ltm2_fictional_mac_control as witness
from scripts.ltm2_v2_fictional_certificates import _authority, _leaf


def ident():
    return str(uuid4())


class MacWitnessControlTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=Path("/tmp").resolve(), prefix="ltm-g41-fictional-")))
        self.root = root
        folder = root / "creds"
        folder.mkdir(mode=0o700)
        now = datetime.now(timezone.utc)
        ca, key, self.ca = _authority(folder, "independent-witness", now)
        self.material = {}
        for role in ("desktop", "portal", "witness", "unregistered"):
            server = role == "witness"
            self.material[role] = _leaf(folder, role, ca, key, now,
                x509.IPAddress(ip_address(witness.LOOPBACK)) if server else x509.DNSName(role + ".test"),
                ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH)
        self.pins = {role: witness.leaf_pin(self.material[role][0])
                     for role in ("desktop", "portal", "witness")}
        self.epoch, self.credential = ident(), ident()
        d, p = ident(), ident()
        self.marks = dict(desktop=dict(installation=d, peer=p, epoch=self.epoch,
            stream=ident(), commit=ident(), high_water=0, journal="0"*64),
            portal=dict(installation=p, peer=d, epoch=self.epoch, stream=ident(),
                        commit=ident(), high_water=0, journal="0"*64))
        self.marks["portal"]["desktop_stream"] = self.marks["desktop"]["stream"]
        witness.provision(root, marks=self.marks, credential=self.credential, pins=self.pins)

    @contextmanager
    def server(self):
        context = multiprocessing.get_context("spawn")
        here, there = context.Pipe()
        cert, key = self.material["witness"]
        process = context.Process(target=witness.serve, args=(self.root,),
            kwargs=dict(cert_file=cert, key_file=key, ca_file=self.ca, control=there))
        process.start()
        there.close()
        try:
            self.assertTrue(here.poll(10))
            self.assertNotEqual(process.pid, multiprocessing.current_process().pid)
            yield here.recv()
        finally:
            here.send("stop")
            process.join(7)
            here.close()
            if process.is_alive():
                process.kill()
                process.join()
            self.assertEqual(process.exitcode, 0)

    def peer(self, port, role, pin=None):
        cert, key = self.material[role]
        return witness.connect(port=port, witness_pin=pin or self.pins["witness"],
                               ca_file=self.ca, cert_file=cert, key_file=key)

    def envelope(self):
        return dict(profile=witness.PROFILE, op="verify", credential=self.credential, epoch=self.epoch,
                    request=ident(), operation=ident(), body_sha256="f"*64, previous=self.marks)

    def check(self, peer, body, state):
        result = witness.request(peer, body)
        self.assertEqual(result["state"], state)
        self.assertIs(result["authorization"], False)
        return result

    def test_exact_pins_foreign_commit_replay_and_correct_control_record(self):
        envelope = self.envelope()
        prep = dict(envelope, op="prepare", next_commit=ident())
        with self.server() as port:
            with self.assertRaises(ValueError):
                self.peer(port, "desktop", pin=self.pins["portal"])
            with self.peer(port, "unregistered") as peer:
                try:
                    reply = witness.request(peer, envelope)
                except (BrokenPipeError, ConnectionResetError):
                    reply = None
                self.assertIsNone(reply)
            with self.peer(port, "desktop") as origin:
                self.check(origin, dict(envelope, epoch=ident()), "quarantined")
                self.check(origin, envelope, "matched")
                attempt = self.check(origin, prep, "pending")["attempt"]
                commit = dict(prep, op="commit", attempt=attempt, next_journal="1"*64)
                with self.peer(port, "portal") as foreign:
                    self.check(foreign, commit, "quarantined")
                self.check(origin, commit, "recorded")
            with self.peer(port, "desktop") as origin:
                self.check(origin, prep, "quarantined")  # old paired marks
                current = witness._read_guard(self.root / "mac-control.json")["marks"]
                self.check(origin, dict(prep, previous=current, next_commit=ident()), "quarantined")
                self.check(origin, dict(envelope, previous=current), "matched")

    def test_pending_survives_restart_but_cannot_be_finished_by_reconnect(self):
        envelope = self.envelope()
        prep = dict(envelope, op="prepare", next_commit=ident())
        with self.server() as port, self.peer(port, "desktop") as origin:
            attempt = self.check(origin, prep, "pending")["attempt"]
        with self.server() as port, self.peer(port, "desktop") as origin:
            self.check(origin, dict(prep, op="commit", attempt=attempt, next_journal="1"*64), "quarantined")
            self.check(origin, envelope, "quarantined")

    def test_control_round_trips_bracket_real_d21_write_without_network_in_tx(self):
        fixture_type = type("MacControlPairedFixture", (paired.DurableAssignmentTests,), {})
        self.addCleanup(fixture_type.doClassCleanups)
        fixture_type.setUpClass()
        fixture = fixture_type("test_d24_r1_three_returns_shared_ack_lost_reply_and_restart")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.stage(fixture.digital, digital=True)
        source = fixture.witness()
        message = fixture.exchange(source, 1, 3)
        state = source.snapshot["state"]
        self.marks = dict(desktop=dict(installation=state["installation_id"], peer=state["peer_id"],
            epoch=state["security_epoch_id"], stream=state["stream_id"], commit=state["commit_id"],
            high_water=state["commit_watermark"], journal=state["journal_head_sha256"]),
            portal=_portal(fixture.path))
        self.credential, self.epoch = fixture.credential, fixture.binding.epoch_id
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=Path("/tmp").resolve(), prefix="ltm-g41-fictional-")))
        witness.provision(self.root, marks=self.marks, credential=self.credential, pins=self.pins)
        request = dict(self.envelope(), op="prepare", request=message["request_id"],
                       operation=message["operation_id"], body_sha256=message["payload_sha256"])
        io_order = []
        real_write = d21._write_guard
        real_publish = fixture.inbox._publish_check

        with self.server() as port, self.peer(port, "portal") as peer:
            def before_write(path, data):
                if path == fixture.inbox.pending:
                    self.assertTrue(_slot_owned(fixture.path.parent))
                    # An independent connection can still acquire the SQLite
                    # writer; nothing in the application's TX has started.
                    sql = sqlite3.connect(fixture.path, timeout=0)
                    try:
                        sql.execute("BEGIN IMMEDIATE")
                        sql.rollback()
                    finally:
                        sql.close()
                    request["next_commit"] = data["next_commit_id"]
                    io_order.append("pending")
                    request["attempt"] = self.check(peer, request, "pending")["attempt"]
                return real_write(path, data)

            def before_publish(db, mark, *args, **kwargs):
                real_publish(db, mark, *args, **kwargs)
                self.assertTrue(_slot_owned(fixture.path.parent))
                self.assertFalse(db.in_transaction)
                self.assertEqual(mark["state"]["commit_id"], request["next_commit"])
                io_order.append("recorded")
                self.check(peer, dict(request, op="commit",
                    next_journal=mark["state"]["journal_head"]), "recorded")

            with patch.object(d21, "_write_guard", side_effect=before_write), patch.object(
                    fixture.inbox, "_publish_check", side_effect=before_publish):
                self.assertEqual(json.loads(fixture.deliver(source, message))["status"], "committed")
        self.assertEqual(io_order, ["pending", "recorded"])
        receipt = witness._read_guard(self.root / "mac-control.json")
        self.assertEqual(receipt["marks"]["portal"]["commit"], request["next_commit"])
        self.assertIsNone(receipt["pending"])
