"""Exact fictional D20 and D21 guard writes against external workerd storage."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

from desktop_outbox import _Ticket, guard_path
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
    revision = state["guard_revision"] if side == "desktop" else state["state"]["revision"]
    return {"revision": revision, "digest": sha256(_pack(state)).hexdigest()}


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires the local workerd fixture")
class PairedMarkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_type = type("PairedMarkerFixture", (paired.DurableAssignmentTests,), {})
        cls.addClassCleanup(cls.fixture_type.doClassCleanups)
        cls.fixture_type.setUpClass()

    def setUp(self):
        self.ask = self.enterContext(_marker())
        # The browser journey uses the D66 fictional material projection.
        # The D24-only fixture has no card payload the browser can open.
        material_journey = (self._testMethodName == "test_passkey_browser_return_reaches_the_guarded_desktop_journal"
                            or (self._testMethodName == "test_packaged_desktop_writer_sends_a_committed_card_to_portal"
                                and bool(os.environ.get("LTM_G41_PORTAL_STAGE_ROOT"))))
        seed = ("test_d66_paired_v2_passkey_and_card_browser_journey" if material_journey
                else "test_d24_r1_three_returns_shared_ack_lost_reply_and_restart")
        self.f = self.fixture_type(seed)
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def guards(self):
        desktop = self.f.store._desktop_outbox
        inbox = self.f.inbox
        with desktop.lock, _slot_lock(inbox.path.parent), inbox._db() as db:
            actual = d21._mark(db)
            self.assertEqual(d21._read_guard(inbox.guard), actual)
            return {"desktop": _pointer("desktop", desktop.verify()),
                    "portal": _pointer("portal", actual)}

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

    @contextmanager
    def mark_desktop(self):
        before = self.guards()
        desktop_begin, desktop_finish = _Ticket._begin, _Ticket.after_commit

        def begin(ticket):
            self.transition(200, "prepare", "desktop", ticket.commit_id, before, ticket.previous)
            return desktop_begin(ticket)

        def finish(ticket):
            desktop_finish(ticket)
            self.assertEqual(ticket.next, ticket.owner.verify())
            self.transition(200, "finish", "desktop", ticket.commit_id, before, ticket.next)

        with patch.object(_Ticket, "_begin", begin), patch.object(_Ticket, "after_commit", finish):
            yield

    @contextmanager
    def mark_portal(self):
        before = self.guards()
        inbox = self.f.inbox
        def marker(op, commit, mark):
            nonlocal before
            guards = {**before, "portal": _pointer("portal", mark)}
            fields = {"side": "portal", "ticket": UUID(commit).hex} if commit else {}
            self.assertEqual(self.ask(op, guards, **fields), 200)
            if op == "finish":
                before = guards
            return True

        with patch.object(inbox, "_fixture_marker", marker):
            yield

    def transfer_card(self):
        with self.mark_desktop():
            self.f.stage(self.f.digital, digital=True)
        sent = self.guards()
        self.assertEqual(self.ask("verify", sent), 200)
        source = self.f.witness()
        message = self.f.exchange(source, 1, 3)
        with self.mark_portal():
            self.assertEqual(json.loads(self.f.deliver(source, message))["status"], "committed")
        return source, sent

    def test_first_offer_uses_the_witnessed_desktop_prefix_over_a05(self):
        from concurrent.futures import ThreadPoolExecutor
        from portal.access_policy import AccessDenied
        from portal.card_assignments import _pack
        from scripts.ltm2_fictional_a05_exchange import (
            _first_offer, capture_first_offer, receive_exchange, send_exchange)
        from scripts.ltm2_fictional_pair_marker import PairMarker

        inbox = self.f.inbox
        def ask(request):
            return self.ask(request["op"], request["pair"], **{
                key: value for key, value in request.items() if key not in ("op", "pair")}) in (200, 201)

        marker = PairMarker(ask)
        outbox = self.f.store._desktop_outbox
        marker.provision(outbox.verify(), d21._read_guard(inbox.guard))
        old = outbox.verify()
        with self.mark_desktop():
            self.f.stage(self.f.digital, digital=True)
        source = self.f.witness()
        current = source.snapshot["state"]
        marker = PairMarker(ask)
        marker.resume(current, d21._read_guard(inbox.guard))
        with self.assertRaises(AccessDenied):
            with marker.desktop_offer(old):
                self.fail("An older Desktop pointer was accepted")
        evidence = capture_first_offer(self.f.store, self.f.desktop, self.f.client, self.f.credential)
        message = self.f.exchange(source, 1, 3)
        now = inbox.registry.clock()
        window = inbox.registry.deadlines.capture(now, int(now) + 6)
        with self.assertRaises(AccessDenied):
            _first_offer(evidence, inbox, {**message, "body": {}}, window)

        authority = b"ltm-portal-fixture.test"
        with patch.object(inbox, "_fixture_marker", marker.participant("portal")):
            with ThreadPoolExecutor(max_workers=1) as pool:
                worker = pool.submit(receive_exchange, self.f.server, inbox,
                    committed_offer=evidence, marker=marker, authority=authority)
                try:
                    reply = send_exchange(self.f.client, _pack(message), authority=authority)
                except Exception:
                    worker.result(timeout=7)
                    raise
                worker.result(timeout=7)
            self.assertEqual(json.loads(reply)["status"], "committed")
            self.assertEqual(self.ask("verify", self.guards()), 200)

    def test_existing_beta_login_reads_only_the_guarded_desktop_card(self):
        from portal.access_policy import AccessDenied, Session
        from portal.fixture_login import _owned_fixture_login
        from portal.paired_beta_read import PairedBetaRead
        from portal.public_beta_login import BETA_ORIGIN, BETA_HOST
        from uuid import uuid4

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        readonly = PairedBetaRead(self.f.inbox, self.f.server, source)
        config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        login = {"origin": BETA_ORIGIN, "rp_id": BETA_HOST, "with_card": True,
                 "card_journey_only": True, "beta_config": config}
        with _owned_fixture_login("small", **login) as active:
            descriptor = active.transport.descriptor()
        with self.mark_portal(), _owned_fixture_login("small", paired_read=readonly, **login) as active:
            self.assertEqual(active.transport.descriptor(), descriptor)
            routes = active.transport._routes
            self.assertIn("cards.available", routes)
            self.assertNotIn("cards.claim", routes)
            self.assertNotIn("cards.detail", routes)
            self.assertNotIn("loans.return", routes)
            route = routes["cards.available"]
            self.assertTrue(route.validate(b"{}"))
            self.assertFalse(route.validate(b'{"card_id":"untrusted"}'))
            login_instance, login_epoch = active.transport._b11._instance()
            account, publisher = self.f.accounts[0]
            actor = Session(account, publisher, login_instance, login_epoch, 1, "authenticated")
            result = route.handler(None, actor, None)
            self.assertEqual([card["number"] for card in result.result["cards"]], ["D21-D"])
            self.assertEqual(result.final_check(), source.check())
            wrong = Session(account, publisher, str(uuid4()), login_epoch, 1, "authenticated")
            with self.assertRaises(AccessDenied):
                route.handler(None, wrong, None)
        with _owned_fixture_login("small", **login) as reopened:
            self.assertEqual(reopened.transport.descriptor(), descriptor)
            self.assertIn("cards.claim", reopened.transport._routes)

    def test_beta_card_action_admission_is_rollback_safe_and_never_adopts_an_offer(self):
        from contextlib import closing
        from dataclasses import replace
        from datetime import datetime, timezone
        from hashlib import sha256
        import sqlite3
        from uuid import uuid4

        from portal.access_policy import AccessDenied, Session
        from portal.card_assignments import _pack
        from portal.content_transport import VerifiedEnvelope
        from portal.paired_beta_intent import PairedBetaIntentAdmission
        from portal.paired_beta_read import PairedBetaRead
        from portal.public_beta_login import BETA_ORIGIN

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        committed = self.guards()
        readonly = PairedBetaRead(self.f.inbox, self.f.server, source)
        account, publisher = self.f.accounts[0]
        instance, epoch = str(uuid4()), str(uuid4())
        actor = Session(account, publisher, instance, epoch, 1, "authenticated")
        current = [datetime.fromtimestamp(self.f.now, timezone.utc)]
        card = source.snapshot["events"][1]["payload"]
        body = _pack({**{k: card[k] for k in ("card_id", "card_revision", "projection_revision", "generation")},
                      "idempotency_key": str(uuid4())})
        request = VerifiedEnvelope(operation="cards.claim", body=body, payload_sha256=sha256(body).hexdigest(),
            request_id=str(uuid4()), operation_id=str(uuid4()), client_id=str(uuid4()), signing_kid="test",
            encryption_kid="test", installation_id=instance, epoch_id=epoch, session_id=str(uuid4()),
            auth_revision=1, origin=BETA_ORIGIN, server_signing_kid="test", server_encryption_kid="test",
            nonce_id=str(uuid4()), issued_at=self.f.now, expires_at=self.f.now+15,
            request_hash="fixture-only", contract_version="1.0.0")

        with self.mark_portal(), closing(sqlite3.connect(":memory:", isolation_level=None)) as login:
            login.execute("PRAGMA temp_store=MEMORY")
            admission = PairedBetaIntentAdmission(readonly, login, login_instance=instance,
                login_epoch=epoch, origin=BETA_ORIGIN, clock=lambda: current[0])
            admission._prepare()
            with self.assertRaises(AccessDenied):
                admission.stage(actor, request)
            login.execute("BEGIN")
            outcome = admission.stage(actor, request)
            self.assertEqual(outcome.result, {"status": "awaiting_verification", "operation_id": request.operation_id})
            self.assertLessEqual(outcome.final_check(), source.check())
            login.rollback()
            self.assertEqual(login.execute("SELECT count(*) FROM temp.ltm_paired_beta_intent").fetchone()[0], 0)
            login.execute("BEGIN")
            admission.stage(actor, request)
            login.commit()
            login.execute("BEGIN")
            self.assertEqual(admission.stage(actor, request, retry=True).result, outcome.result)
            with self.assertRaises(AccessDenied):
                admission.stage(actor, replace(request, operation_id=str(uuid4())))
            with self.assertRaises(AccessDenied):
                admission.stage(actor, replace(request, contract_version="2.0.0"))
            current[0] = datetime.fromtimestamp(request.expires_at, timezone.utc)
            with self.assertRaises(AccessDenied):
                outcome.final_check()
            login.rollback()
            self.assertEqual(login.execute("SELECT count(*) FROM temp.ltm_paired_beta_intent").fetchone()[0], 1)
        self.assertEqual(self.guards(), committed)
        with self.f.inbox._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM assignments").fetchone()[0], 0)

    def test_committed_beta_claim_and_return_reauthorize_without_v2_forgery(self):
        from datetime import datetime, timezone
        from dataclasses import replace
        from hashlib import sha256
        from uuid import uuid4

        from portal.access_policy import AccessDenied
        from portal.card_assignments import _pack
        from portal.content_transport import Binding, VerifiedEnvelope
        from portal.fixture_login import _owned_fixture_login
        from portal.paired_beta_intent import PairedBetaIntentAdmission
        from portal.paired_beta_read import PairedBetaRead
        from portal.public_beta_login import BETA_ORIGIN, BETA_HOST
        from portal.session_security import Context, Request

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        readonly = PairedBetaRead(self.f.inbox, self.f.server, source)
        config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        account, publisher = self.f.accounts[0]
        with self.mark_portal(), _owned_fixture_login("small", origin=BETA_ORIGIN, rp_id=BETA_HOST,
                with_card=True, card_journey_only=True, beta_config=config, paired_read=readonly) as login:
            transport = login.transport
            db, b11 = transport._db, transport._b11
            descriptor = transport.descriptor()
            instance, epoch = b11._instance()
            session_id, client_id = str(uuid4()), str(uuid4())
            admission = PairedBetaIntentAdmission(readonly, db, login_instance=instance,
                login_epoch=epoch, origin=BETA_ORIGIN, clock=lambda: datetime.now(timezone.utc))
            admission._attach(transport)
            # Seed the owned login fixture as already authenticated. Production
            # issuance stays exclusively in its normal WebAuthn transport.
            with b11._transaction(None, BETA_ORIGIN) as now:
                context = Context(session_id, "authenticated", instance, epoch, account, publisher, 1, client_id)
                session_secret = b11._issue(context, now, now+50)
                transport._store(Binding(session_id, client_id, b"fixture", b"fixture",
                                         descriptor["encryption_kid"], None, 1))
            card = source.snapshot["events"][1]["payload"]
            payload = _pack({**{k: card[k] for k in ("card_id", "card_revision", "projection_revision", "generation")},
                             "idempotency_key": str(uuid4())})
            wall = int(transport._checked_utc().timestamp())
            original = VerifiedEnvelope(operation="cards.claim", body=payload, payload_sha256=sha256(payload).hexdigest(),
                request_id=str(uuid4()), operation_id=str(uuid4()), client_id=client_id, signing_kid="fixture",
                encryption_kid="fixture", installation_id=instance, epoch_id=epoch, session_id=session_id,
                auth_revision=1, origin=BETA_ORIGIN, server_signing_kid=descriptor["signing_kid"],
                server_encryption_kid=descriptor["encryption_kid"], nonce_id=str(uuid4()), issued_at=wall,
                expires_at=wall+12, request_hash="fixture-only", contract_version="1.0.0")
            request = Request(BETA_ORIGIN, session_secret.token, session_secret.csrf, original)
            with self.assertRaises(AccessDenied):
                admission.execute(request)
            with b11._transaction(None, BETA_ORIGIN, session_secret.token):
                _, actor, _ = b11._policy(context)
                admission.stage(actor, original).final_check()
                with self.assertRaises(AccessDenied):
                    admission.execute(request)
            with self.assertRaises(AccessDenied):
                admission.execute(Request(BETA_ORIGIN, session_secret.token, "bad-csrf", original))
            claim = admission.execute(request)
            self.assertEqual(claim, admission.execute(request))
            with self.f.inbox._db() as paired:
                self.assertEqual(paired.execute("SELECT COUNT(*) FROM c64_loans WHERE active=1").fetchone()[0], 1)
            returned = _pack({**{k: card[k] for k in ("card_id", "card_revision", "projection_revision", "generation")},
                           **{k: claim[k] for k in ("loan_id", "loan_revision", "cycle_revision")},
                           "auth_revision": 1, "idempotency_key": str(uuid4()), "complete": False})
            return_intent = replace(original, operation="loans.return", body=returned,
                payload_sha256=sha256(returned).hexdigest(), request_id=str(uuid4()), operation_id=str(uuid4()))
            return_request = Request(BETA_ORIGIN, request.token, request.csrf, return_intent)
            with b11._transaction(None, BETA_ORIGIN, session_secret.token):
                admission.stage(actor, return_intent).final_check()
            closure = admission.execute(return_request)
            self.assertTrue(closure["closed"])
            self.assertEqual(closure, admission.execute(return_request))
            with self.f.inbox._db() as paired:
                self.assertEqual(paired.execute("SELECT COUNT(*) FROM c64_loans WHERE active=0").fetchone()[0], 1)
            with b11._transaction(None, BETA_ORIGIN, session_secret.token):
                db.execute("DELETE FROM temp.b11_sessions")
            with self.assertRaises(AccessDenied):
                admission.execute(request)
            self.assertEqual(original.contract_version, "1.0.0")
            self.assertEqual(original.installation_id, instance)

    def test_paired_beta_wire_confirms_claim_then_refreshes_own_territory(self):
        from types import SimpleNamespace
        from uuid import uuid4

        from portal import content_profile as profile
        from portal.content_transport import Binding
        from portal.fixture_login import _owned_fixture_login
        from portal.paired_beta_read import PairedBetaRead
        from portal.public_beta_login import BETA_ORIGIN, BETA_HOST
        from portal.session_security import Context
        from test_portal_content_encryption import Client

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        readonly = PairedBetaRead(self.f.inbox, self.f.server, source)
        config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        account, publisher = self.f.accounts[0]
        with self.mark_portal(), _owned_fixture_login("small", origin=BETA_ORIGIN, rp_id=BETA_HOST,
                with_card=True, card_journey_only=True, beta_config=config,
                paired_read=readonly, paired_actions=True) as login:
            transport = login.transport
            b11 = transport._b11
            client = Client(SimpleNamespace(transport=transport, clock=transport._checked_utc))
            instance, epoch = b11._instance()
            with b11._transaction(None, BETA_ORIGIN) as now:
                client.session, client.rev = str(uuid4()), 1
                ctx = Context(client.session, "authenticated", instance, epoch, account, publisher, 1, client.id)
                secret = b11._issue(ctx, now, now+50)
                client.token, client.csrf = secret.token, secret.csrf
                transport._store(Binding(client.session, client.id, profile.canonical(client.sign),
                    profile.canonical(client.enc), client.d["encryption_kid"], None, 1))
            card, = client.send("cards.available", {})["cards"]
            binding = {key: card[key] for key in ("card_id", "card_revision", "projection_revision", "generation")}
            claim = client.send("cards.claim", dict(binding, idempotency_key=str(uuid4())))
            self.assertIsInstance(claim, dict)
            self.assertEqual(set(claim), {"loan_id", "card_id", "generation", "loan_revision", "cycle_revision"})
            own, = client.send("cards.mine", {})["assignments"]
            self.assertEqual(own["loan_id"], claim["loan_id"])
            self.assertEqual(own["number"], "D21-D")
            return_binding = {key: own[key] for key in (*binding, "loan_id", "loan_revision", "cycle_revision", "auth_revision")}
            card_map = client.send("cards.detail", return_binding)
            self.assertEqual(card_map["number"], own["number"])
            self.assertTrue(card_map["boundary_simplified"])
            self.assertEqual(card_map["addresses"], [])
            self.assertTrue(client.send("loans.return", dict(return_binding, idempotency_key=str(uuid4()), complete=False))["closed"])
            self.assertEqual(client.send("cards.mine", {}), {"assignments": []})
            self.assertNotIn("boundary_simplified", client.send("cards.detail", return_binding) or {})

    def test_existing_channel_browser_origin_needs_original_private_lease(self):
        from portal.access_policy import AccessDenied
        from portal.container.haos_preview import existing_channel_paired_origin

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        launch = dict(inbox=self.f.inbox, connection=self.f.server, source=source,
                      beta_config=config, bundle=b"// fictional", certificate=None, key=None,
                      ca_bundle=None, runtime_directory=config / "run-unused")
        target = "scripts.ltm2_public_beta_login._owned_origin"
        with patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="0"), patch(target) as origin:
            with self.assertRaises(ValueError), existing_channel_paired_origin(**launch):
                self.fail("An ordinary preview must not start a paired origin")
            origin.assert_not_called()
        with (self.mark_portal(), patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="1"),
              patch.object(source, "check", side_effect=AccessDenied), patch(target) as origin):
            with self.assertRaises(AccessDenied), existing_channel_paired_origin(**launch):
                self.fail("A lost Desktop lease must not start a paired origin")
            origin.assert_not_called()
        with (self.mark_portal(), patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="1"),
              patch(target) as origin):
            with self.assertRaises(AccessDenied), existing_channel_paired_origin(**dict(launch, beta_config=None)):
                self.fail("Do not start a different passkey profile")
            origin.assert_not_called()
            with existing_channel_paired_origin(**launch):
                self.assertIs(origin.call_args.kwargs["beta_config"], config)
                self.assertIs(origin.call_args.kwargs["paired_read"].source, source)
                self.assertIs(origin.call_args.kwargs["paired_actions"], True)

    def test_paired_beta_origin_cannot_create_login_or_issue_invitation(self):
        from portal.paired_beta_read import PairedBetaRead
        from portal.public_beta_login import public_beta_login

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        readonly = PairedBetaRead(self.f.inbox, self.f.server, source)
        config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with self.mark_portal():
            def paired():
                return public_beta_login(enabled=True, bundle=b"// fictional", beta_config=config,
                                         paired_read=readonly, paired_actions=True)
            with self.assertRaises((ValueError, FileNotFoundError)), paired():
                self.fail("Paired startup unexpectedly created a new profile")
            self.assertEqual(list(config.iterdir()), [])
            with public_beta_login(enabled=True, bundle=b"// fictional", beta_config=config) as (_, beta):
                self.assertIsNotNone(beta.invitation)
            with self.assertRaisesRegex(ValueError, "enrolled fictional Beta passkey"), paired():
                self.fail("Paired startup offered its own invitation")
            with public_beta_login(enabled=True, bundle=b"// fictional", beta_config=config) as (_, same):
                self.assertEqual(same.url, beta.url)

    @unittest.skipUnless(os.environ.get("B62_BROWSER_BUNDLE"), "requires Chromium and the browser bundle")
    def test_beta_browser_reuses_passkey_to_view_guarded_desktop_card(self):
        import socket
        import ssl
        from datetime import datetime, timezone
        from concurrent.futures import ThreadPoolExecutor
        from time import monotonic, sleep
        from urllib.parse import urlsplit
        from cryptography import x509
        from cryptography.x509.oid import ExtendedKeyUsageOID
        from playwright.sync_api import sync_playwright
        from portal.container.haos_preview import existing_channel_paired_origin
        from portal.paired_beta_read import PairedBetaRead
        from portal.public_beta_login import BETA_HOST, BETA_ORIGIN
        from scripts.ltm2_public_beta_login import _owned_origin, SOCKET_NAME
        from scripts.ltm2_v2_fictional_certificates import _authority, _leaf
        from test_portal_public_beta_login import _packaged_request

        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        readonly = PairedBetaRead(self.f.inbox, self.f.server, source)
        try:
            with socket.socket(socket.AF_UNIX):
                pass
        except PermissionError:
            self.skipTest("Runner disallows private Unix sockets")
        config = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-beta-", dir="/tmp")))
        trust = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bundle = Path(os.environ["B62_BROWSER_BUNDLE"]).read_bytes()
        now = datetime.now(timezone.utc)
        ca, signer, roots = _authority(trust, "paired-browser-beta", now)
        certificate, key = _leaf(trust, "paired-browser-origin", ca, signer, now, x509.DNSName(BETA_HOST),
                                 ExtendedKeyUsageOID.SERVER_AUTH)
        tls = ssl.create_default_context(cafile=str(roots))

        @contextmanager
        def start(name, paired_read=None, paired_actions=False):
            runtime = config / ("run-" + name)
            runtime.mkdir(mode=0o700)
            launch = runtime / "portal-device-login.json"
            settings = dict(bundle=bundle, certificate=certificate, key=key, ca_bundle=roots,
                            runtime_directory=runtime, beta_config=config)
            with (patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="1") if paired_actions else
                  patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="0")):
                context = (existing_channel_paired_origin(inbox=paired_read.inbox, connection=paired_read.connection,
                            source=paired_read.source, **settings) if paired_actions else
                           _owned_origin(enabled=True, paired_read=paired_read, **settings))
                with mounted(context, runtime, launch) as endpoint:
                    yield endpoint

        @contextmanager
        def mounted(context, runtime, launch):
            with context as (server, listener):
                with ThreadPoolExecutor(max_workers=1) as worker:
                    running = worker.submit(server.run, sockets=[listener])
                    try:
                        deadline = monotonic() + 8
                        while not launch.exists() or not (raw := launch.read_bytes()).endswith(b"\n"):
                            if running.done():
                                running.result()
                                self.fail("Isolated Beta origin exited before publishing its launch pin")
                            self.assertLess(monotonic(), deadline)
                            sleep(.025)
                        yield (runtime / SOCKET_NAME, tls), json.loads(raw)
                    finally:
                        server.should_exit = True
                        running.result(timeout=8)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
            try:
                page = browser.new_page(locale="en-US", viewport={"width": 390, "height": 780})
                cdp = page.context.new_cdp_session(page)
                cdp.send("WebAuthn.enable")
                cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                    "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                    "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
                }})
                endpoint = None

                def fulfill(route):
                    req = route.request
                    headers = [(k.encode(), v.encode()) for k, v in req.all_headers().items()]
                    status, headers, body = _packaged_request(*endpoint, req.method, urlsplit(req.url).path,
                                                              headers, req.post_data_buffer or b"")
                    route.fulfill(status=status, headers=headers, body=body)

                page.route(BETA_ORIGIN + "/**", fulfill)
                with start("existing") as (endpoint, handoff):
                    url = handoff["url"]
                    page.goto(url)
                    page.get_by_role("button", name="I have an invitation").click()
                    page.get_by_label("Invitation code").fill(handoff["invitation"])
                    page.get_by_role("button", name="Verify invitation").click()
                    page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_role("button", name="Load available territories").wait_for()

                with self.mark_portal(), start("paired", readonly) as (endpoint, handoff):
                    self.assertEqual(handoff["url"], url)
                    self.assertIsNone(handoff["invitation"])
                    page.reload()
                    page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_role("button", name="Load available territories").click()
                    page.get_by_text("TEST-D21-DIGITAL", exact=False).wait_for()
                    self.assertEqual(page.locator("[data-claim-index]").count(), 0)
                    self.assertFalse(page.get_by_text("TEST-001", exact=False).is_visible())
                with self.mark_portal(), start("paired-actions", readonly, paired_actions=True) as (endpoint, handoff):
                    self.assertEqual(handoff["url"], url)
                    self.assertIsNone(handoff["invitation"])
                    page.reload()
                    page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_role("button", name="Load available territories").click()
                    page.get_by_role("button", name="Take territory · Territory D21-D", exact=True).click()
                    page.get_by_role("button", name="Confirm assignment", exact=True).click()
                    page.get_by_text("The territory is saved in Portal. Desktop syncs separately.",
                                     exact=True).wait_for()
                    page.get_by_role("button", name="Return territory · Territory D21-D", exact=True).click()
                    self.assertFalse(page.get_by_text("Mark as completed", exact=True).is_visible())
                    page.get_by_role("button", name="Confirm return", exact=True).click()
                    page.get_by_text("The return is saved in Portal. Desktop sync happens separately.",
                                     exact=True).wait_for()
                with self.mark_portal():
                    acknowledgment = self.f.d23_poll(source)
                with self.mark_desktop():
                    closed = paired.adopt_portal_poll(*acknowledgment)
                self.assertEqual(closed["contiguous_sequence"], 2)
                self.f.d24_r1_reopen()
                rows = self.f.store.db.execute("SELECT json_extract(envelope,'$.event_type'),commit_id,local_loan_id "
                    "FROM d23_inbox ORDER BY sequence").fetchall()
                self.assertEqual([row[0] for row in rows], ["digital.claim", "digital.return"])
                self.assertEqual(rows[-1][1], closed["commit_id"])
                self.assertEqual(rows[0][2], rows[-1][2])
                self.assertEqual(self.f.store.require("loans", rows[-1][2])["returned"], self.f.d23_v2_day())
            finally:
                browser.close()

    def test_marker_failure_after_portal_commit_returns_no_ack(self):
        self.assertEqual(self.ask("provision", self.guards()), 201)
        with self.mark_desktop():
            self.f.stage(self.f.digital, digital=True)
        before = self.guards()
        source = self.f.witness()
        message = self.f.exchange(source, 1, 3)
        stages = []

        def marker(op, commit, mark):
            stages.append(op)
            guards = {**before, "portal": _pointer("portal", mark)}
            if op == "finish":
                self.assertEqual(guards["portal"]["revision"], before["portal"]["revision"] + 1)
                # The write is durable locally but the external mark was not confirmed.
                return False
            fields = {"side": "portal", "ticket": UUID(commit).hex} if commit else {}
            return self.ask(op, guards, **fields) == 200

        with patch.object(self.f.inbox, "_fixture_marker", marker):
            with self.assertRaises(paired.AccessDenied):
                self.f.deliver(source, message)
        self.assertEqual(stages, ["verify", "prepare", "finish"])
        self.assertTrue(self.f.inbox.pending.is_file())
        self.assertEqual(self.ask("verify", self.guards()), 409)
        # Reopening the inbox cannot turn the ambiguous commit into a receipt.
        self.f.inbox = self.f.new_inbox()
        with self.assertRaises(paired.AccessDenied):
            self.f.deliver(source, message)

    def test_portal_worker_can_commit_while_desktop_offer_stays_frozen(self):
        from concurrent.futures import ThreadPoolExecutor
        from copy import deepcopy
        from uuid import uuid4

        from scripts.ltm2_fictional_pair_marker import open_pair_marker

        inbox = self.f.inbox
        desktop = self.f.store._desktop_outbox
        original_desktop = desktop.verify()
        original_portal = d21._read_guard(inbox.guard)
        next_portal = deepcopy(original_portal)
        next_portal["state"]["revision"] += 1
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-witness-")))
        def open_marker():
            return open_pair_marker(directory, independent_of=(self.f.root, inbox.path.parent))

        def commit_portal(marker):
            desktop_side, portal_side = (marker.participant(side) for side in ("desktop", "portal"))
            with self.assertRaises(paired.AccessDenied):
                desktop_side("prepare", str(uuid4()), original_desktop)
            ticket = str(uuid4())
            self.assertTrue(portal_side("prepare", ticket, original_portal))
            self.assertTrue(portal_side("finish", ticket, next_portal))

        # Put the pool outside the offer so a regression times out, unlocks
        # and terminates rather than blocking teardown on the worker.
        with open_marker() as marker, ThreadPoolExecutor(max_workers=1) as pool:
            marker.provision(original_desktop, original_portal)
            with marker.desktop_offer(original_desktop):
                pool.submit(commit_portal, marker).result(timeout=6)
                with self.assertRaises(paired.AccessDenied), marker.desktop_offer(original_desktop):
                    self.fail("A concurrent offer must not replace the first")
                self.assertTrue(marker.participant("desktop")("verify", None, original_desktop))
        with open_marker() as marker:
            marker.resume(original_desktop, next_portal)
            with self.assertRaises(RuntimeError), marker.desktop_offer(original_desktop):
                raise RuntimeError("The Portal worker failed")
            next_desktop = dict(original_desktop, guard_revision=original_desktop["guard_revision"] + 1)
            ticket = str(uuid4())
            self.assertTrue(marker.participant("desktop")("prepare", ticket, original_desktop))
            self.assertTrue(marker.participant("desktop")("finish", ticket, next_desktop))

    def test_reopened_marker_grants_receipt_only_for_latest_real_journals(self):
        from scripts.ltm2_fictional_pair_marker import open_pair_marker

        inbox = self.f.inbox
        desktop = self.f.store._desktop_outbox
        old_desktop = desktop.verify()
        old_portal = d21._read_guard(inbox.guard)
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-witness-")))
        def open_marker():
            return open_pair_marker(directory, independent_of=(self.f.root, inbox.path.parent))

        with open_marker() as participant:
            participant.provision(old_desktop, old_portal)
            with patch.object(desktop, "_fixture_marker", participant.participant("desktop")):
                self.f.stage(self.f.digital, digital=True)
            source = self.f.witness()
            message = self.f.exchange(source, 1, 3)
            request = _pack(message)
            with patch.object(inbox, "_fixture_marker", participant.participant("portal")):
                response = self.f.deliver(source, message)
        current_desktop = desktop.verify()
        current_portal = d21._read_guard(inbox.guard)

        for stale_desktop, stale_portal in (
            (old_desktop, current_portal), (current_desktop, old_portal), (old_desktop, old_portal)
        ):
            with open_marker() as participant, self.assertRaises(paired.AccessDenied):
                participant.resume(stale_desktop, stale_portal)

        # A receipt is refused when the independent witness is not answering.
        with patch.object(inbox, "_fixture_marker", return_value=False), self.assertRaises(paired.AccessDenied):
            inbox.committed_receipt(request, response, connection=self.f.server)

        with open_marker() as participant:
            participant.resume(current_desktop, current_portal)
            with patch.object(inbox, "_fixture_marker", participant.participant("portal")):
                receipt = inbox.committed_receipt(request, response, connection=self.f.server)
                self.assertEqual(receipt["proof"]["guard_revision"], current_portal["state"]["revision"])
                self.assertEqual(receipt["proof"]["ack"]["contiguous_sequence"], 3)

    def test_exact_journals_and_their_older_copies(self):
        before_desktop = self.desktop_snapshot()
        before_portal = self.portal_snapshot()
        first = self.guards()
        self.assertEqual(self.ask("provision", first), 201)
        _, sent = self.transfer_card()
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

    def test_claim_review_and_return_reach_the_guarded_desktop_journal(self):
        self.assertEqual(self.ask("provision", self.guards()), 201)
        source, _ = self.transfer_card()
        self.assert_return_reaches_desktop(source)

    def assert_return_reaches_desktop(self, source):
        digital = source.snapshot["events"][1]["payload"]
        with self.mark_portal():
            self.f.domain(source, "claim", evidence=self.f.claim_evidence(source, digital))
        with self.mark_portal():
            result = self.f.domain(source, "retain", evidence=self.f.d22_action_evidence(
                source, digital, "loans.retain", completion_date=self.f.d23_v2_day()))
            self.assertTrue(result["retained"])
        with self.mark_portal():
            result = self.f.domain(source, "return", evidence=self.f.d22_action_evidence(
                source, digital, "loans.return", complete=False, loan_revision=2, cycle_revision=2))
            self.assertTrue(result["closed"])
        # The poll is an actual mTLS exchange, then the Desktop independently commits the prefix.
        with self.mark_portal():
            acknowledgment = self.f.d23_poll(source)
        with self.mark_desktop():
            receipt = paired.adopt_portal_poll(*acknowledgment)
        self.f.assert_portal_return_saved_in_desktop(receipt)
        self.assertEqual(self.ask("verify", self.guards()), 200)

    @unittest.skipUnless(os.environ.get("B62_BROWSER_BUNDLE"), "requires Chromium and the browser bundle")
    def test_passkey_browser_return_reaches_the_guarded_desktop_journal(self):
        self.assertEqual(self.ask("provision", self.guards()), 201)
        receipt = self.f._paired_v2_browser(desktop_write=self.mark_desktop,
                                            portal_write=self.mark_portal)
        self.f.assert_portal_return_saved_in_desktop(receipt)
        self.assertEqual(self.ask("verify", self.guards()), 200)
        if os.environ.get("LTM_G41_PACKAGED_BUNDLE"):
            self.assert_packaged_readbacks()

    @unittest.skipUnless(os.environ.get("LTM_G41_PACKAGED_BUNDLE"), "requires both staged sources")
    def test_separate_packaged_processes_confirm_the_same_guard_pair(self):
        self.assertEqual(self.ask("provision", self.guards()), 201)
        self.transfer_card()
        self.assert_packaged_readbacks()

    def assert_packaged_readbacks(self):
        from scripts import stage_haos_desktop_beta, stage_haos_portal_app

        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        stage_root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-package-stage-")))
        desktop = stage_haos_desktop_beta.stage(revision, stage_root / "desktop")
        portal = stage_haos_portal_app.stage(os.environ["LTM_G41_PACKAGED_BUNDLE"], output_parent=stage_root)
        manifest = json.loads((portal / "stage.json").read_text())
        self.assertEqual((desktop / "source-commit.txt").read_text().strip(), revision)
        self.assertEqual(manifest["source_revision"], revision)
        self.assertFalse(manifest["publishable"])
        extracted = stage_root / "extracted-portal"
        with tarfile.open(portal / manifest["archive"]) as archive:
            archive.extractall(extracted, filter="data")
        portal_code = extracted / "ltm2-fictional-v2"

        expected = self.guards()
        snapshots = {"desktop": self.desktop_snapshot(), "portal": self.portal_snapshot()}
        copies = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-package-readback-")))
        readbacks = {}
        for side, package in (("desktop", desktop), ("portal", portal_code)):
            copied = copies / side
            copied.mkdir(mode=0o700)
            for original, content in snapshots[side].items():
                target = (guard_path(copied) if side == "desktop" and original.parent != self.f.root
                          else copied / original.name)
                target.write_bytes(content)
                target.chmod(0o600)
            result = subprocess.run([sys.executable, "-P", str(BRIDGE.with_name("read-packaged-guard.py")),
                                     side, str(package), str(copied)], cwd=package,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            readbacks[side] = json.loads(result.stdout)
        self.assertEqual(readbacks, expected)
        self.assertEqual(self.ask("verify", readbacks), 200)

    @unittest.skipUnless(os.environ.get("LTM_G41_PACKAGED_BUNDLE"), "requires staged sources")
    def test_packaged_desktop_writer_sends_a_committed_card_to_portal(self):
        from scripts import stage_haos_desktop_beta

        portal_stage = os.environ.get("LTM_G41_PORTAL_STAGE_ROOT")
        if portal_stage:
            # Prevent an accidentally passed test that imported the worktree.
            self.assertTrue(Path(d21.__file__).resolve().is_relative_to(Path(portal_stage)))
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        stage_root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-package-stage-")))
        package = stage_haos_desktop_beta.stage(revision, stage_root / "desktop")
        self.assertEqual((package / "source-commit.txt").read_text().strip(), revision)
        copy_root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-package-write-")))
        copied = copy_root / "desktop"
        copied.mkdir(mode=0o700)

        initial = self.guards()
        self.assertEqual(self.ask("provision", initial), 201)
        copies = {}
        for original, content in self.desktop_snapshot().items():
            target = guard_path(copied) if original.parent != self.f.root else copied / original.name
            target.write_bytes(content)
            target.chmod(0o600)
            copies[original] = target

        env = dict(os.environ, PYTHONUNBUFFERED="1")
        with subprocess.Popen([sys.executable, "-P", str(BRIDGE.with_name("write-packaged-desktop.py")),
                               str(package), str(copied)], cwd=package, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child, (
                selectors.DefaultSelector()) as selector:
            selector.register(child.stdout, selectors.EVENT_READ)

            def read():
                if not selector.select(10):
                    raise TimeoutError("The staged Desktop fixture did not respond")
                line = child.stdout.readline(1025)
                self.assertTrue(line.endswith("\n"), "The staged Desktop response was absent or truncated")
                return json.loads(line)

            try:
                for step in ("verify", "prepare", "finish"):
                    evidence = read()
                    self.assertEqual(evidence.keys(), {"op", "ticket", "marker"})
                    self.assertEqual(evidence["op"], step)
                    fields = {"side": "desktop", "ticket": evidence["ticket"]} if step != "verify" else {}
                    self.assertEqual(self.ask(step, {**initial, "desktop": evidence["marker"]}, **fields), 200)
                    child.stdin.write("ok\n")
                    child.stdin.flush()
                self.assertEqual(read(), {"state": "committed"})
                self.assertEqual(child.wait(timeout=5), 0)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
        self.desktop_snapshot({original: target.read_bytes() for original, target in copies.items()})
        self.assertEqual(self.ask("verify", self.guards()), 200)

        # The Portal fixture imports the real committed prefix produced by the separate Desktop process.
        source = self.f.witness()
        message = self.f.exchange(source, 1, 3)
        with self.mark_portal():
            self.assertEqual(json.loads(self.f.deliver(source, message))["status"], "committed")
        self.assertEqual(self.ask("verify", self.guards()), 200)
        # Exercise the actual staged Portal's claim and return when this test is
        # launched in the dedicated package process below.
        if portal_stage:
            if os.environ.get("B62_BROWSER_BUNDLE"):
                self.f._paired_v2_loopback_tls(
                    desktop_write=self.mark_desktop, portal_write=self.mark_portal,
                    delivered_source=source)
                self.assertEqual(self.ask("verify", self.guards()), 200)
                print("Staged Portal HTTPS Chromium return verified in Desktop")
            else:
                self.assert_return_reaches_desktop(source)

    @unittest.skipUnless(os.environ.get("LTM_G41_PACKAGED_BUNDLE"), "requires both staged sources")
    def test_staged_portal_process_returns_a_card_reserved_by_staged_desktop(self):
        from scripts import stage_haos_portal_app

        stage_root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-g41-portal-writer-")))
        bundle = os.environ["LTM_G41_PACKAGED_BUNDLE"]
        package = stage_haos_portal_app.stage(bundle, output_parent=stage_root)
        manifest = json.loads((package / "stage.json").read_text())
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        self.assertEqual(manifest["source_revision"], revision)
        self.assertFalse(manifest["publishable"])
        extracted = stage_root / "app"
        with tarfile.open(package / manifest["archive"]) as archive:
            archive.extractall(extracted, filter="data")
        portal_code = extracted / "ltm2-fictional-v2"
        workspace = BRIDGE.parents[2]
        paths = [str(portal_code), str(workspace), str(workspace / "distrikt/app")]
        for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep):
            if entry and Path(entry).is_absolute():
                paths.append(entry)
        env = dict(os.environ, LTM_G41_PORTAL_STAGE_ROOT=str(portal_code),
                   PYTHONPATH=os.pathsep.join(paths))
        result = subprocess.run([sys.executable, "-P", "-m", "unittest", "discover",
                                 "-s", "tests/integration", "-p", Path(__file__).name,
                                 "-k", "packaged_desktop_writer_sends", "-v"],
                                cwd=workspace, env=env, capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_packaged_desktop_writer_sends_a_committed_card_to_portal", result.stderr)
        self.assertIn("... ok", result.stderr)
        if os.environ.get("B62_BROWSER_BUNDLE"):
            self.assertIn("Staged Portal HTTPS Chromium return verified in Desktop", result.stdout)
            print("Staged Portal HTTPS Chromium return verified in Desktop", flush=True)


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires the local workerd fixture")
class SupervisorColdRestartWitnessTests(unittest.TestCase):
    """Prove the restart gate's prerequisite before wiring it to either app."""

    def setUp(self):
        import sqlite3
        from contextlib import closing

        folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-cold-restart-")))
        self.desktop, self.portal, self.witness = (folder / name for name in ("desktop", "portal", "witness"))
        for path in (self.desktop, self.portal, self.witness):
            path.mkdir(mode=0o700)
        self.database = self.desktop / "fictional.sqlite3"
        (self.desktop / "access.json").write_text('{"fictional":true}', encoding="ascii")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE cards (id TEXT PRIMARY KEY, label TEXT)")
            db.execute("INSERT INTO cards VALUES ('TEST-001','Before restart')")
        self.portal_state = {"state": {"revision": 1}, "profile": "fictional-cold-restart"}

    def marker(self):
        from scripts.ltm2_fictional_pair_marker import open_pair_marker

        return open_pair_marker(self.witness, independent_of=(self.desktop, self.portal))

    def state(self, revision):
        from haos_supervisor_desktop_rollback import inventory

        return {"guard_revision": revision, "profile": "fictional-cold-restart",
                "files": inventory(self.desktop)}

    def checkpoint(self, *, interrupt=False):
        import sqlite3
        from contextlib import closing
        from uuid import uuid4

        previous = self.state(1)
        ticket = str(uuid4())
        with self.marker() as marker:
            marker.provision(previous, self.portal_state)
            participant = marker.participant("desktop")
            participant("prepare", ticket, previous)
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("UPDATE cards SET label='After restart' WHERE id='TEST-001'")
            current = self.state(2)
            if not interrupt:
                participant("finish", ticket, current)
        return previous, current

    def test_exact_stopped_profile_resumes_but_replaced_old_file_does_not(self):
        from portal.access_policy import AccessDenied

        old_database = self.database.read_bytes()
        previous, current = self.checkpoint()
        with self.marker() as marker:
            marker.resume(current, self.portal_state)
        self.database.write_bytes(old_database)
        # Reusing the current revision cannot make old SQLite bytes current.
        rolled_back = self.state(2)
        self.assertEqual(rolled_back["files"], previous["files"])
        with self.marker() as marker, self.assertRaises(AccessDenied):
            marker.resume(rolled_back, self.portal_state)
        self.assertEqual(self.database.read_bytes(), old_database)

    def test_interrupted_checkpoint_does_not_resume_or_accept_the_old_profile(self):
        from portal.access_policy import AccessDenied

        previous, current = self.checkpoint(interrupt=True)
        for state in (previous, current):
            with self.marker() as marker, self.assertRaises(AccessDenied):
                marker.resume(state, self.portal_state)

    def test_signed_cold_restart_is_bound_to_boot_version_and_inventory(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from haos_cold_restart_proof import BootChallenge, witness_boot
        from portal.access_policy import AccessDenied

        # The signing side and its persisted G41 witness stay outside app data.
        key = Ed25519PrivateKey.generate()
        old, current = self.checkpoint()
        boot = BootChallenge("1" * 40, "isolated-run-42", current)
        with self.marker() as marker:
            signature = witness_boot(boot, marker=marker, signer=key,
                                     desktop_state=current, portal_state=self.portal_state)
        boot.authorize(key.public_key(), signature, current_state=current)
        with self.assertRaises(AccessDenied):
            boot.authorize(key.public_key(), signature, current_state=current)
        new_boot = BootChallenge("1" * 40, "isolated-run-42", current)
        with self.assertRaises(InvalidSignature):
            new_boot.authorize(key.public_key(), signature, current_state=current)
        with self.marker() as marker, self.assertRaises(AccessDenied):
            witness_boot(BootChallenge("1" * 40, "isolated-run-42", old),
                         marker=marker, signer=key, desktop_state=old,
                         portal_state=self.portal_state)
        migration = BootChallenge("2" * 40, "isolated-run-42", current)
        with self.assertRaises(InvalidSignature):
            migration.authorize(key.public_key(), signature, current_state=current)

    def test_fresh_restart_worker_accepts_only_an_external_witness_response(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from haos_cold_restart_proof import BootChallenge

        old_sqlite = self.database.read_bytes()
        _, current = self.checkpoint()
        key = Ed25519PrivateKey.generate()
        expected = BootChallenge("2" * 40, "isolated-run-99", current)
        from haos_cold_restart_proof import exercise_worker

        integration = Path(__file__).resolve().parent
        root = integration.parents[1]
        previous = os.environ.get("PYTHONPATH")
        search = [str(root), str(integration)]
        if previous:
            search.append(previous)

        def trial(*, available):
            command = [sys.executable, "-P", "-m", "haos_cold_restart_proof", str(self.desktop),
                       expected.candidate, expected.run, key.public_key().public_bytes_raw().hex()]
            return exercise_worker(command, expected=expected, key=key, marker_open=self.marker,
                                   portal_state=self.portal_state, available=available,
                                   cwd=root, env=dict(os.environ, PYTHONPATH=os.pathsep.join(search)))

        self.assertEqual(trial(available=True), (0, "verified stopped fictional profile\n"))
        self.assertEqual(trial(available=False), (2, ""))
        self.database.write_bytes(old_sqlite)
        self.assertEqual(trial(available=True), (2, ""))
        self.assertEqual(self.database.read_bytes(), old_sqlite)

    def test_worker_stops_waiting_for_a_partial_or_overlong_signature(self):
        from time import monotonic
        from haos_cold_restart_proof import read_restart_signature

        def trial(payload):
            read_fd, write_fd = os.pipe()
            try:
                # The writer intentionally stays open; a partial line cannot
                # delay startup beyond the original deadline.
                os.write(write_fd, payload)
                return read_restart_signature(read_fd, deadline=monotonic() + 0.1)
            finally:
                os.close(write_fd)
                os.close(read_fd)

        self.assertEqual(trial(b"a" * 128 + b"\n"), bytes.fromhex("a" * 128))
        self.assertIsNone(trial(b"a" * 60))
        self.assertIsNone(trial(b"a" * 129 + b"\n"))
        self.assertIsNone(trial(b"a" * 128 + b"\nextra"))
