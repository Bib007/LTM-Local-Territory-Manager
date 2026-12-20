"""D19 Desktop persistence and real local mTLS, isolated from real profiles."""
from dataclasses import replace
from functools import partial
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

from distrikt.app.peer_binding import (
    DesktopPeerStore, LocalBinding, PeerDenied, PeerQuarantined, admin_message,
    rotation_intent_message,
)
from distrikt.app.peer_deadlines import DeadlineBook as DesktopDeadlineBook
from test_portal_d19_pairing import PairingTests
import test_portal_d19_pairing as fixture


class DesktopBindingTests(fixture.PairingTests):
    """Reuse the actual Portal ceremony and listener, not a mocked TLS verifier."""

    def setUp(self):
        super().setUp()
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix="d19-synthetic-"))
        self.local_root = Path(temp).resolve()
        self.admin_secret = secrets.token_bytes(32)
        self.admin_file = self.local_root / "admin.key"
        self.admin_file.touch(mode=0o600)
        self.admin_file.write_bytes(self.admin_secret)
        self.desktop_ticks = 2000.0
        self.desktop_deadlines = DesktopDeadlineBook(monotonic=lambda: self.desktop_ticks)
        self.desktop = self.desktop_store()

    def desktop_store(self):
        return DesktopPeerStore(self.local_root, admin_key_file=self.admin_file,
                                clock=lambda: self.now, deadlines=self.desktop_deadlines)

    def restart_desktop(self):
        self.desktop_deadlines = DesktopDeadlineBook(monotonic=lambda: self.desktop_ticks)
        self.desktop = self.desktop_store()

    def signed_local(self, action, binding, previous=None, secret=None, rotation=None):
        nonce, deadline = self.desktop.prepare_admin()
        rotation = rotation or {}
        signature = hmac.digest(self.admin_secret if secret is None else secret,
                                admin_message(action, binding, nonce, deadline, previous,
                                              rotation.get("rotation_id"), rotation.get("overlap_until")),
                                "sha256")
        return dict(nonce=nonce, deadline=deadline, signature=signature)

    def arm(self, old_binding, new_peer, *, secret=None):
        rotation_id, origin_until = self.desktop.prepare_rotation(
            old_binding.credential_id, desktop_pin=new_peer.desktop_pin,
            portal_pin=new_peer.portal_pin)
        nonce, deadline = self.desktop.prepare_admin()
        message = rotation_intent_message(old_binding, new_peer.desktop_pin, new_peer.portal_pin,
                                          rotation_id, origin_until, nonce, deadline)
        args = dict(desktop_pin=new_peer.desktop_pin, portal_pin=new_peer.portal_pin,
                    rotation_id=rotation_id, origin_until=origin_until, nonce=nonce,
                    deadline=deadline, signature=hmac.digest(
                        self.admin_secret if secret is None else secret, message, "sha256"))
        self.desktop.arm_rotation(old_binding, **args)
        return rotation_id, origin_until

    def begin_rotation(self, old_binding):
        new_peer = replace(self.binding, desktop_pin=self.pins["desktop2"])
        rotation_id, origin_until = self.arm(old_binding, new_peer)
        challenge, code = self.issue(new_peer, old_binding.credential_id, rotation_id=rotation_id)
        self.assertEqual(challenge, rotation_id)
        credential = self.redeem(challenge, code, new_peer)
        deadline, receipt = self.registry.rotation_receipt(
            challenge, new_peer, key_file=self.folder / "portal.key")
        new_binding = self.local_binding(credential, old_binding.port, self.pins["desktop2"])
        return new_binding, origin_until, dict(rotation_id=rotation_id, overlap_until=deadline,
                                               portal_certificate=self.certificates(new_peer)["portal_certificate"],
                                               receipt=receipt)

    def install_rotation(self, old_binding, new_binding, args, *, secret=None):
        self.desktop.rotate(new_binding, old_binding.credential_id, **args,
                            **self.signed_local("rotate", new_binding, old_binding.credential_id,
                                                secret=secret, rotation=args))

    def local_binding(self, credential, port, desktop_pin=None):
        return LocalBinding(self.binding.desktop_id, self.binding.portal_id,
                            self.binding.epoch_id, credential,
                            desktop_pin or self.pins["desktop"], self.pins["portal"], port,
                            contract_version=self.binding.contract_version)

    def local_connect(self, credential, name="desktop"):
        return self.desktop.open_transport(credential, ca_file=self.folder / "ca.pem",
                                           cert_file=self.folder / (name + ".pem"),
                                           key_file=self.folder / (name + ".key"))

    def test_f31_desktop_http_probe_rechecks_real_local_pairing(self):
        from distrikt.app.portal_setup import verify_local_transport

        # The Desktop server uses flat imports in its installed layout.
        self.enterContext(patch.object(sys, "path", [str(fixture.ROOT / "distrikt/app"), *sys.path]))
        from server import Server
        from store import Store

        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        transport = partial(verify_local_transport, self.desktop, credential,
                            ca_file=self.folder / "ca.pem",
                            cert_file=self.folder / "desktop.pem",
                            key_file=self.folder / "desktop.key")
        calls = []

        def probe():
            calls.append(True)
            return transport()

        store = Store(str(self.local_root / "app-state"))
        self.addCleanup(store.close)
        server = Server(("127.0.0.1", 0), store, portal_transport_probe=probe)
        admin_name, password = "Fiktiv F31 administrator", "Fiktiv-Portal-123"
        server.accounts.bootstrap(admin_name, password)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def shutdown():
            server.shutdown()
            server.server_close()
            thread.join()

        self.addCleanup(shutdown)
        headers = {"Origin": server.origin, "Content-Type": "application/json"}

        def request(path, data=None):
            body = json.dumps(data).encode() if data is not None else None
            return urlopen(Request(server.origin + path, data=body, headers=headers), timeout=10)

        def fetch(path, data=None):
            with request(path, data) as response:
                return json.load(response)

        with request("/api/login", {"name": admin_name, "password": password}) as response:
            self.assertTrue(json.load(response)["ok"])
            headers["Cookie"] = response.headers["Set-Cookie"].split(";", 1)[0]
        headers["X-Distrikt-Token"] = server.profiles.csrf(headers["Cookie"].split("=", 1)[1])

        route = "/api/portal/connection-test"
        state = fetch("/api/state")
        self.assertEqual(fetch(route, {})["result"], {"transport": "unavailable"})
        self.assertFalse(calls)
        fetch("/api/mutate", {"action": "portal.setup.enable", "data": {},
                              "profile_snapshot": state["profile"]["snapshot"]})
        state = fetch("/api/state")
        self.assertEqual(state["settings"]["portal_setup"]["state"], "setup")
        self.assertIs(state["settings"]["portal_setup"]["can_test_connection"], True)
        self.assertNotIn("last_probe",state["settings"]["portal_setup"])
        self.assertFalse(calls)
        revision = store.revision
        self.assertEqual(fetch(route, {})["result"], {"transport": "unverified"})
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        self.assertEqual(fetch(route, {})["result"], {"transport": "verified"})
        verified = fetch("/api/state")["settings"]["portal_setup"]
        self.assertGreater(verified.pop("last_probe_remaining_ms"),0)
        self.assertEqual(verified,dict(state["settings"]["portal_setup"],last_probe="verified"))
        with self.local_connect(credential) as connection:
            with self.assertRaises(PeerQuarantined):
                self.desktop.authorize_sync(connection, credential)
        self.desktop.revoke(binding, **self.signed_local("revoke", binding))
        self.assertEqual(fetch(route, {})["result"], {"transport": "unverified"})
        self.assertEqual(calls, [True, True, True])
        self.assertEqual(store.revision, revision)
        pending = fetch("/api/state")["settings"]["portal_setup"]
        self.assertGreater(pending.pop("last_probe_remaining_ms"),0)
        self.assertEqual(pending,dict(state["settings"]["portal_setup"],last_probe="unverified"))
        import time
        saved = server.portal_last_probe
        server.portal_last_probe = (*saved[:5],time.monotonic()-301,saved[-1])
        self.assertEqual(fetch("/api/state")["settings"]["portal_setup"],state["settings"]["portal_setup"])
        self.assertEqual(calls, [True, True, True])

    def test_f31_signed_binding_with_no_listener_is_not_a_trust_failure(self):
        from distrikt.app.portal_setup import probe_local_transport

        credential = self.pair()
        with socket.socket() as stopped:
            stopped.bind(("127.0.0.1", 0))
            binding = self.local_binding(credential, stopped.getsockname()[1])
            files = dict(ca_file=self.folder / "ca.pem", cert_file=self.folder / "desktop.pem",
                         key_file=self.folder / "desktop.key")
            self.assertEqual(probe_local_transport(self.desktop, credential, **files), "unverified")
            self.desktop.provision(binding, **self.signed_local("pair", binding))
            # The port is reserved but has no listening socket; no TLS bytes are sent.
            self.assertEqual(probe_local_transport(self.desktop, credential, **files), "unreachable")
            self.assertEqual(probe_local_transport(self.desktop, credential,
                             **{**files,"cert_file":self.folder / "desktop2.pem"}), "unverified")
            self.desktop.revoke(binding, **self.signed_local("revoke", binding))
            self.assertEqual(probe_local_transport(self.desktop, credential, **files), "unverified")

    def test_desktop_requires_explicit_authorized_provisioning(self):
        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        with self.assertRaises(PeerDenied):
            self.desktop.binding(credential)
        self.assertFalse(self.desktop.path.exists())
        with self.assertRaises(PeerDenied):
            self.desktop.provision(binding, **self.signed_local("pair", binding, secret=b"x"*32))
        self.assertFalse(self.desktop.path.exists())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        self.assertEqual(self.desktop_store().binding(credential), binding)
        self.assertNotIn(self.admin_secret, self.desktop.path.read_bytes())
        with self.assertRaises(PeerDenied):
            self.desktop.provision(binding, **self.signed_local("pair", binding))
        with self.local_connect(credential) as secure:
            self.assertEqual(self.desktop.authorize_transport(secure, credential), binding)
            with self.assertRaises(PeerQuarantined):
                self.desktop.authorize_sync(secure, credential)
            self.assertEqual(self.request(secure, self.message())[0], 503)

    def test_desktop_rotation_revocation_established_connection_and_restart(self):
        old = self.pair()
        port = self.listener()
        binding = self.local_binding(old, port)
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        with self.local_connect(old) as established:
            new_binding, _, args = self.begin_rotation(binding)
            new = new_binding.credential_id
            with self.assertRaises(PeerDenied):
                self.install_rotation(binding, new_binding, args, secret=b"x"*32)
            self.install_rotation(binding, new_binding, args)
            self.assertEqual(self.desktop_store().binding(new), new_binding)
            self.assertEqual(self.desktop.authorize_transport(established, old), binding)
            # Same Portal certificate, different actual local certificate.
            with self.assertRaises(PeerDenied):
                self.desktop.authorize_transport(established, new)
            self.desktop.revoke(binding, **self.signed_local("revoke", binding))
            for credential in (old, new):
                with self.assertRaises(PeerDenied):
                    self.desktop.authorize_transport(established, credential)
        with self.local_connect(new, "desktop2") as secure:
            self.assertEqual(self.desktop.authorize_transport(secure, new), new_binding)
            self.assertEqual(self.request(secure, self.message())[0], 503)
        self.desktop = self.desktop_store()
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        with self.assertRaises(PeerDenied):
            self.local_connect(new, "desktop")
        with self.assertRaises(PeerDenied):
            self.desktop.prepare_rotation(new, desktop_pin=binding.desktop_pin,
                                          portal_pin=binding.portal_pin)

    def test_unknown_or_unbound_tls_socket_is_not_authorized(self):
        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        with self.connect(binding.port) as unbound:
            with self.assertRaises(PeerDenied):
                self.desktop.authorize_transport(unbound, credential)
        with self.local_connect(credential) as established:
            # Even another adapter on the same DB cannot adopt the socket.
            with self.assertRaises(PeerDenied):
                self.desktop_store().authorize_transport(established, credential)

    def short_certificate(self):
        self.binding = replace(self.binding, desktop_pin=self.pins["desktop_short"])
        credential = self.pair()
        binding = self.local_binding(credential, self.listener(), self.pins["desktop_short"])
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        cert = fixture.x509.load_der_x509_certificate(self.certificates(self.binding)["desktop_certificate"])
        return credential, binding, int(cert.not_valid_after_utc.timestamp())

    def test_established_socket_rechecks_actual_local_certificate_expiry(self):
        credential, binding, expiration = self.short_certificate()
        with self.local_connect(credential, "desktop_short") as established:
            self.assertEqual(self.desktop.authorize_transport(established, credential), binding)
            self.now = expiration
            with self.assertRaises(PeerDenied):
                self.desktop.authorize_transport(established, credential)

    def test_established_local_certificate_expiry_with_frozen_utc(self):
        credential, binding, expiration = self.short_certificate()
        with self.local_connect(credential, "desktop_short") as established:
            self.assertEqual(self.desktop.authorize_transport(established, credential), binding)
            self.desktop_ticks += expiration - self.now + 1
            with self.assertRaises(PeerDenied):
                self.desktop.authorize_transport(established, credential)

    def test_original_admin_deadline_with_frozen_utc_and_restart(self):
        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        signed = self.signed_local("pair", binding)
        self.desktop_ticks += 121
        with self.assertRaises(PeerDenied):
            self.desktop.provision(binding, **signed)
        self.assertFalse(self.desktop.path.exists())
        signed = self.signed_local("pair", binding)
        self.restart_desktop()
        with self.assertRaises(PeerDenied):
            self.desktop.provision(binding, **signed)
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        signed = self.signed_local("revoke", binding)
        self.desktop_ticks += 121
        with self.assertRaises(PeerDenied):
            self.desktop.revoke(binding, **signed)
        self.assertEqual(self.desktop.binding(credential), binding)
        self.desktop.revoke(binding, **self.signed_local("revoke", binding))

    def test_delayed_installation_preserves_original_monotone_overlap(self):
        old = self.pair()
        binding = self.local_binding(old, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        new_binding, origin_until, args = self.begin_rotation(binding)
        # Wall clock is frozen. Installation happens 240 seconds after the
        # original D intent; it must not buy another 300 seconds.
        self.desktop_ticks += 240
        self.install_rotation(binding, new_binding, args)
        with fixture.closing(fixture.sqlite3.connect(self.desktop.path)) as db:
            self.assertLessEqual(db.execute("SELECT overlap_until FROM credentials WHERE credential_id=?",
                                           (old,)).fetchone()[0], min(origin_until, args["overlap_until"]))
        with self.local_connect(old) as established:
            self.assertEqual(self.desktop.authorize_transport(established, old), binding)
            self.desktop_ticks += 61
            with self.assertRaises(PeerDenied):
                self.desktop.authorize_transport(established, old)
        self.assertEqual(self.desktop.binding(new_binding.credential_id), new_binding)

    def test_expired_delayed_install_and_missing_proof_cannot_reopen_old(self):
        old = self.pair()
        binding = self.local_binding(old, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        new_binding, _, args = self.begin_rotation(binding)
        self.desktop_ticks += 301
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        with self.assertRaises(PeerDenied):
            self.install_rotation(binding, new_binding, args)
        self.restart_desktop()
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        with self.assertRaises(PeerDenied):
            self.install_rotation(binding, new_binding, args)

    def test_restart_during_armed_rotation_retires_old_without_install(self):
        old = self.pair()
        binding = self.local_binding(old, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        new_binding, _, args = self.begin_rotation(binding)
        self.restart_desktop()
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        with self.assertRaises(PeerDenied):
            self.install_rotation(binding, new_binding, args)

    def test_restart_during_installed_overlap_retires_only_old(self):
        old = self.pair()
        binding = self.local_binding(old, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        new_binding, _, args = self.begin_rotation(binding)
        self.install_rotation(binding, new_binding, args)
        self.restart_desktop()
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        self.assertEqual(self.desktop.binding(new_binding.credential_id), new_binding)

    def test_unauthorized_preflight_and_forged_rotation_receipt(self):
        old = self.pair()
        binding = self.local_binding(old, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        new_peer = replace(self.binding, desktop_pin=self.pins["desktop2"])
        with self.assertRaises(PeerDenied):
            self.arm(binding, new_peer, secret=b"x"*32)
        with fixture.closing(fixture.sqlite3.connect(self.desktop.path)) as db:
            self.assertEqual(db.execute("SELECT overlap_until FROM credentials").fetchone(), (None,))
        new_binding, _, args = self.begin_rotation(binding)
        for tampered in (dict(args, receipt=b"invalid"),
                         dict(args, overlap_until=args["overlap_until"] + 300),
                         dict(args, rotation_id=fixture.uid())):
            with self.assertRaises(PeerDenied):
                self.install_rotation(binding, new_binding, tampered)
        self.install_rotation(binding, new_binding, args)

    def test_desktop_monotonic_clock_regression_fails_closed(self):
        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        self.desktop_ticks += 10
        self.desktop.binding(credential)
        self.desktop_ticks -= 1
        with self.assertRaises(PeerDenied):
            self.desktop.binding(credential)
        self.desktop_ticks += 100
        with self.assertRaises(PeerDenied):
            self.desktop.prepare_admin()

    def test_desktop_admin_secret_replacement_and_clock_rollback_fail_closed(self):
        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        self.admin_file.write_bytes(b"x"*32)
        with self.assertRaises(PeerDenied):
            self.desktop_store().binding(credential)
        self.admin_file.write_bytes(self.admin_secret)
        self.now += 10
        self.desktop.binding(credential)
        self.now -= 10
        with self.assertRaises(PeerDenied):
            self.desktop_store().binding(credential)

    def test_desktop_old_snapshot_and_missing_registry_do_not_authorize_sync(self):
        old = self.pair()
        binding = self.local_binding(old, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        snapshot = self.desktop.path.read_bytes()
        self.desktop.revoke(binding, **self.signed_local("revoke", binding))
        self.desktop.path.write_bytes(snapshot)
        self.desktop = self.desktop_store()
        with self.local_connect(old) as secure:
            with self.assertRaises(PeerQuarantined):
                self.desktop.authorize_sync(secure, old)
        self.desktop.path.unlink()
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        self.assertFalse(self.desktop.path.exists())



    def test_d21_reads_committed_synthetic_prefix_without_opening_sync(self):
        from datetime import date
        from uuid import uuid4
        import test_portal_d20_desktop as d20
        from distrikt.app.assignment_sync import read_synthetic_prefix

        credential = self.pair()
        binding = self.local_binding(credential, self.listener())
        self.desktop.provision(binding, **self.signed_local("pair", binding))
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="d21-fixture-"))) / "data"
        fixture = d20.suite_module
        stream = str(uuid4())
        store = fixture.Store(folder)
        try:
            card = store.mutate("card.save", {"number": "101", "temporary": True, "kind": "By"})["id"]
            publisher = store.mutate("publisher.save", {"name": "Fiktiv Person"})["id"]
            store.mutate("loan.issue", {"card_id": card, "publisher_id": publisher,
                                      "date": date.today().isoformat(), "initial": True})
            fixture.provision(store, [(card, "desktop")], (card,),
                              identity=(binding.desktop_id, binding.portal_id, binding.epoch_id, stream))
        finally:
            store.close()
        with self.local_connect(credential) as secure:
            store = fixture.open_fixture(folder)
            try:
                self.assertIsNone(read_synthetic_prefix(store, self.desktop, secure, credential))
                with store.transaction():
                    record = store.require("cards", card)
                    record["name"] = "D21 fictional update"
                    store.put("cards", record)
                batch = read_synthetic_prefix(store, self.desktop, secure, credential)
                self.assertEqual((batch["from_sequence"], batch["to_sequence"]), (1, 1))
                self.assertEqual(batch["stream_id"], stream)
                self.assertEqual(batch["events"][0]["event_type"], "projection.invalidate")
                with self.assertRaises(PeerDenied):
                    read_synthetic_prefix(store, self.desktop, secure, str(uuid4()))
            finally:
                store.close()
            store = fixture.open_fixture(folder)
            try:
                self.assertEqual(read_synthetic_prefix(store, self.desktop, secure, credential), batch)
            finally:
                store.close()
            with self.assertRaises(PeerQuarantined):
                self.desktop.authorize_sync(secure, credential)
            self.assertEqual(self.request(secure, self.message())[0], 503)

# Do not discover the imported base or rerun its Portal tests in this module.
del PairingTests
for name in list(fixture.PairingTests.__dict__):
    if name.startswith("test_") and name not in DesktopBindingTests.__dict__:
        setattr(DesktopBindingTests, name, None)
