"""D19 real TLS, local signed admin and durable pairing integration."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import io
import ipaddress
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import ssl
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from distrikt.app.peer_tls import connect_local_peer
from distrikt.app.peer_binding import PeerDenied, sign_pairing_proof
from portal.access_policy import AccessDenied
from portal.peer_deadlines import DeadlineBook
from portal.app import create_app
from portal.peer_listener import LocalListenerConfig, local_listener
from portal.peer_pairing import (
    Binding, PairingRegistry, admin_message, admin_root_message, sign_local_proof,
)
from portal.storage import development_store

ROOT = Path(__file__).resolve().parents[2]


def uid():
    return str(uuid4())


def material(folder, *, valid_from=None):
    now = datetime.now(timezone.utc)
    valid_from = min(now - timedelta(days=2), valid_from or now)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TEST CA")])
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(valid_from).not_valid_after(now + timedelta(days=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .sign(ca_key, hashes.SHA256()))
    (folder / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    pins = {}
    for label in ("portal", "portal2", "portal_short", "desktop", "desktop2", "desktop_short", "unknown", "expired"):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TEST " + label)])
        server = label.startswith("portal")
        san = x509.IPAddress(ipaddress.ip_address("127.0.0.1")) if server else x509.DNSName(label + ".test")
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(valid_from)
                .not_valid_after(now - timedelta(days=1) if label == "expired" else
                                 now + timedelta(minutes=10) if label in ("desktop_short","portal_short") else
                                 now + timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName([san]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH if server
                                                       else ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
                .sign(ca_key, hashes.SHA256()))
        private = folder / (label + ".key")
        private.touch(mode=0o600)
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        (folder / (label + ".pem")).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        pins[label] = cert.fingerprint(hashes.SHA256()).hex()
    return pins


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class PairingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name).resolve()
        cls.pins = material(cls.folder)
        cls.hello = json.loads((ROOT / "shared/contracts/v1/examples.json").read_text())["positive_sync"][0]

    CONTRACT_VERSION = "1.0.0"

    def setUp(self):
        self.path = self.enterContext(development_store("small",contract_version=self.CONTRACT_VERSION,
            service_timezone="Europe/Copenhagen" if self.CONTRACT_VERSION == "2.0.0" else None))
        with closing(sqlite3.connect(self.path)) as db:
            portal_id, epoch_id = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
        self.binding = Binding(uid(), portal_id, epoch_id, self.pins["desktop"], self.pins["portal"], self.CONTRACT_VERSION)
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.now = getattr(self, "fixture_now", int(time.time()))
        self.ticks = 1000.0
        self.deadlines = DeadlineBook(monotonic=lambda: self.ticks)
        self.registry = self.fresh_registry()
        nonce, deadline = self.registry.prepare_admin()
        self.registry.provision_admin(
            portal_id, epoch_id, nonce=nonce, deadline=deadline,
            signature=self.key.sign(admin_root_message(portal_id, epoch_id, nonce, deadline,
                                                       self.key.public_key())))

    def fresh_registry(self):
        return PairingRegistry(self.path, admin_public_key=self.key.public_key(),
                               clock=lambda: self.now, deadlines=self.deadlines)

    def restart_portal(self):
        # A new process has no old monotonic proof, even if the OS tick origin
        # and UTC still match. The database and pinned admin root survive.
        self.deadlines = DeadlineBook(monotonic=lambda: self.ticks)
        self.registry = self.fresh_registry()

    def signed(self, action, binding=None, credential=None, signer=None, rotation_id=None):
        binding = binding or self.binding
        nonce, deadline = self.registry.prepare_admin()
        signature = (signer or self.key).sign(admin_message(
            action, nonce, deadline, binding, credential, rotation_id))
        return dict(nonce=nonce, deadline=deadline, signature=signature)

    def issue(self, binding=None, old=None, rotation_id=None):
        binding = binding or self.binding
        return self.registry.issue(binding, previous_id=old, rotation_id=rotation_id,
                                   **self.certificates(binding),
                                   **self.signed("pair" if old is None else "rotate", binding, old,
                                                 rotation_id=rotation_id))

    def cert_name(self, fingerprint):
        return next(name for name, value in self.pins.items() if value == fingerprint)

    def certificates(self, binding):
        def der(pin):
            return ssl.PEM_cert_to_DER_cert((self.folder / (self.cert_name(pin) + ".pem")).read_text())
        return dict(desktop_certificate=der(binding.desktop_pin),
                    portal_certificate=der(binding.portal_pin))

    def redeem(self, challenge, code, binding, *, registry=None, **overrides):
        args = self.certificates(binding)
        try:
            args["desktop_proof"] = sign_pairing_proof(
                key_file=self.folder / (self.cert_name(binding.desktop_pin) + ".key"),
                challenge_id=challenge, code=code, desktop_id=binding.desktop_id,
                portal_id=binding.portal_id, epoch_id=binding.epoch_id,
                desktop_pin=binding.desktop_pin, portal_pin=binding.portal_pin,
                contract_version=binding.contract_version)
            args["portal_proof"] = sign_local_proof(
                self.folder / (self.cert_name(binding.portal_pin) + ".key"), challenge, code, binding)
        except (PeerDenied, AccessDenied):
            args.update(desktop_proof=b"invalid", portal_proof=b"invalid")
        args.update(overrides)
        return (registry or self.registry).redeem(challenge, code, binding, **args)

    def pair(self):
        challenge, code = self.issue()
        credential = self.redeem(challenge, code, self.binding)
        self.assertNotIn(code.encode(), self.path.read_bytes())
        return credential

    def revoke(self, credential, binding=None):
        binding = binding or self.binding
        self.registry.revoke(binding, credential, **self.signed("revoke", binding, credential))

    def listener(self, name="portal"):
        port = free_port()
        config = LocalListenerConfig(port, self.folder / "ca.pem", self.folder / (name + ".pem"),
                                     self.folder / (name + ".key"), self.key.public_key())
        server = self.enterContext(local_listener(self.path, config, browser_port=8790,
                                                  clock=lambda: self.now, deadlines=self.deadlines))
        return server.server_address[1]

    def connect(self, port, name="desktop", portal_name="portal"):
        return connect_local_peer(port=port, endpoint="127.0.0.1",
                                  expected_fingerprint=self.pins[portal_name],
                                  ca_file=self.folder / "ca.pem",
                                  cert_file=self.folder / (name + ".pem"),
                                  key_file=self.folder / (name + ".key"))

    def message(self, **overrides):
        result = dict(self.hello, installation_id=self.binding.desktop_id,
                      peer_id=self.binding.portal_id, security_epoch_id=self.binding.epoch_id)
        result.update(overrides)
        return result

    def request(self, secure, message=None, *, target="/v1/sync/hello", method="POST", extra=""):
        raw = json.dumps(message).encode() if message is not None else b""
        secure.sendall((method + " " + target + " HTTP/1.1\r\nHost: localhost\r\n"
                        "Content-Type: application/json\r\nContent-Length: " + str(len(raw))
                        + "\r\n" + extra + "\r\n").encode("ascii") + raw)
        with http.client.HTTPResponse(secure) as response:
            response.begin()
            body = response.read()
            return response.status, json.loads(body) if body else None

    def test_real_paired_tls_is_quarantined_without_independent_guard(self):
        self.pair()
        with self.connect(self.listener()) as secure:
            self.assertEqual(secure.version(), "TLSv1.3")
            status, body = self.request(secure, self.message())
            self.assertEqual(status, 503)
            self.assertEqual(body["error"]["code"], "QUARANTINED")
            self.assertEqual(body["request_id"], self.hello["request_id"])
            self.assertEqual(body["operation_id"], self.hello["operation_id"])
            self.assertNotIn("committed_at", body)
            self.assertEqual(self.request(secure, target="/v1/sync/status", method="GET")[0], 503)

    def test_unknown_same_ca_and_unpaired_certificates(self):
        port = self.listener()
        with self.connect(port) as secure:
            self.assertEqual(self.request(secure, self.message())[0], 403)
        self.pair()
        with self.connect(port, "unknown") as secure:
            status, body = self.request(secure, self.message(),
                                        extra="X-Client-Cert: " + self.pins["desktop"] + "\r\n")
            self.assertEqual(status, 403)
            self.assertEqual(body["error"]["code"], "FORBIDDEN")

    def test_expired_client_certificate(self):
        self.pair()
        port = self.listener()
        with self.assertRaises((ssl.SSLError, OSError, http.client.RemoteDisconnected)):
            with self.connect(port, "expired") as secure:
                self.request(secure, self.message())

    def test_wrong_installation_peer_epoch_version_schema_and_hash(self):
        self.pair()
        with self.connect(self.listener()) as secure:
            for field in ("installation_id", "peer_id", "security_epoch_id"):
                with self.subTest(field=field):
                    self.assertEqual(self.request(secure, self.message(**{field: uid()}))[0], 403)
            for updates in ({"contract_version": "1.0.1"}, {"unexpected": True},
                            {"payload_sha256": "0"*64}, {"body": {}}):
                self.assertEqual(self.request(secure, self.message(**updates))[0], 400)

    def test_expired_reused_and_key_bound_code(self):
        challenge, code = self.issue()
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, replace(self.binding, desktop_pin=self.pins["desktop2"]))
        self.now += 121
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding)
        challenge, code = self.issue()
        self.redeem(challenge, code, self.binding)
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding)

    def test_rate_limit_survives_registry_restart(self):
        challenge, code = self.issue()
        for _ in range(5):
            with self.assertRaises(AccessDenied):
                self.redeem(challenge, "invalid", self.binding, registry=self.fresh_registry())
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding, registry=self.fresh_registry())
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT attempts,consumed FROM d19_challenges").fetchone(), (5, 0))

    def test_simultaneous_redemption_exactly_one_durable_success(self):
        challenge, code = self.issue()
        barrier = threading.Barrier(2)
        def redeem():
            barrier.wait(timeout=5)
            try:
                return self.redeem(challenge, code, self.binding, registry=self.fresh_registry())
            except AccessDenied:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: redeem(), range(2)))
        self.assertEqual(sum(value is not None for value in outcomes), 1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM d19_credentials").fetchone()[0], 1)

    def test_unauthorized_bootstrap_rotation_and_replayed_signature(self):
        unauthorized = ed25519.Ed25519PrivateKey.generate()
        with self.assertRaises(AccessDenied):
            self.registry.issue(self.binding, **self.certificates(self.binding),
                                **self.signed("pair", signer=unauthorized))
        signed = self.signed("pair")
        challenge, code = self.registry.issue(self.binding, **self.certificates(self.binding), **signed)
        self.now += 121
        with self.assertRaises(AccessDenied):
            self.registry.issue(self.binding, **self.certificates(self.binding), **signed)
        credential = self.pair()
        new = replace(self.binding, desktop_pin=self.pins["desktop2"])
        with self.assertRaises(AccessDenied):
            self.registry.issue(new, previous_id=credential, **self.certificates(new),
                                **self.signed("rotate", new, credential, signer=unauthorized))
        with self.assertRaises(AccessDenied):
            self.registry.revoke(self.binding, credential,
                                 **self.signed("revoke", self.binding, credential, signer=unauthorized))

    def test_admin_root_cannot_be_replaced_on_restart(self):
        rogue = ed25519.Ed25519PrivateKey.generate()
        restarted = PairingRegistry(self.path, admin_public_key=rogue.public_key(),
                                    clock=lambda: self.now, deadlines=self.deadlines)
        with self.assertRaises(AccessDenied):
            restarted.issue(self.binding, **self.certificates(self.binding),
                            **self.signed("pair", signer=rogue))
        nonce, deadline = restarted.prepare_admin()
        with self.assertRaises(AccessDenied):
            restarted.provision_admin(self.binding.portal_id, self.binding.epoch_id,
                nonce=nonce, deadline=deadline,
                signature=rogue.sign(admin_root_message(self.binding.portal_id, self.binding.epoch_id,
                                                        nonce, deadline, rogue.public_key())))
        self.pair()

    def test_wrong_service_key_proof_consumed_and_both_keys_required(self):
        challenge, code = self.issue()
        for field in ("desktop_proof", "portal_proof"):
            with self.assertRaises(AccessDenied):
                self.redeem(challenge, code, self.binding, **{field: b"bad signature"})
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT attempts,consumed FROM d19_challenges").fetchone(), (2, 0))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM d19_credentials").fetchone()[0], 0)
        self.redeem(challenge, code, self.binding)

    def test_same_private_key_with_distinct_leaf_certificates_rejected(self):
        key = serialization.load_pem_private_key((self.folder / "desktop.key").read_bytes(), None)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TEST shared key")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .sign(key, hashes.SHA256()))
        binding = replace(self.binding, portal_pin=cert.fingerprint(hashes.SHA256()).hex())
        with self.assertRaises(AccessDenied):
            self.registry.issue(binding, desktop_certificate=self.certificates(self.binding)["desktop_certificate"],
                                portal_certificate=cert.public_bytes(serialization.Encoding.DER),
                                **self.signed("pair", binding))

    def test_clock_rollback_cannot_reopen_expired_challenge(self):
        challenge, code = self.issue()
        original = self.now
        self.now += 121
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding)
        self.now = original
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding)
        self.now = original + 122
        self.pair()

    def test_original_admin_and_code_windows_with_frozen_utc(self):
        original = self.now
        signed = self.signed("pair")
        self.ticks += 121
        with self.assertRaises(AccessDenied):
            self.registry.issue(self.binding, **self.certificates(self.binding), **signed)
        # Issue a code late in a new admin window; issuance cannot start a
        # second window. UTC deliberately never moves.
        signed = self.signed("pair")
        self.ticks += 100
        challenge, code = self.registry.issue(self.binding, **self.certificates(self.binding), **signed)
        self.ticks += 21
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding)
        self.assertEqual(self.now, original)
        self.pair()

    def test_pending_admin_and_code_rejected_after_process_restart(self):
        signed = self.signed("pair")
        self.restart_portal()
        with self.assertRaises(AccessDenied):
            self.registry.issue(self.binding, **self.certificates(self.binding), **signed)
        challenge, code = self.issue()
        self.restart_portal()
        with self.assertRaises(AccessDenied):
            self.redeem(challenge, code, self.binding)
        # Explicit fresh approval is allowed only because no peer was paired.
        self.pair()

    def test_root_provisioning_has_original_monotone_deadline(self):
        path = self.enterContext(development_store("small"))
        with closing(sqlite3.connect(path)) as db:
            portal_id, epoch_id = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
        registry = PairingRegistry(path, admin_public_key=self.key.public_key(),
                                   clock=lambda: self.now, deadlines=self.deadlines)
        nonce, deadline = registry.prepare_admin()
        signature = self.key.sign(admin_root_message(portal_id, epoch_id, nonce, deadline,
                                                      self.key.public_key()))
        self.ticks += 121
        with self.assertRaises(AccessDenied):
            registry.provision_admin(portal_id, epoch_id, nonce=nonce, deadline=deadline, signature=signature)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM d19_admin_root").fetchone()[0], 0)

    def test_revoke_admin_deadline_cannot_be_refreshed_at_execution(self):
        credential = self.pair()
        signed = self.signed("revoke", credential=credential)
        self.ticks += 121
        with self.assertRaises(AccessDenied):
            self.registry.revoke(self.binding, credential, **signed)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT revoked_at FROM d19_credentials").fetchone(), (None,))
        self.revoke(credential)

    def test_monotonic_clock_regression_fails_closed(self):
        self.pair()
        self.ticks += 10
        with self.registry._transaction():
            pass
        self.ticks -= 1
        with self.assertRaises(AccessDenied):
            with self.registry._transaction():
                pass
        self.ticks += 100
        with self.assertRaises(AccessDenied):
            self.registry.prepare_admin()

    def test_portal_frozen_utc_never_extends_established_overlap(self):
        old = self.pair()
        new = replace(self.binding, desktop_pin=self.pins["desktop2"])
        challenge, code = self.issue(new, old)
        self.redeem(challenge, code, new)
        port = self.listener()
        with self.connect(port) as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)
            self.ticks += 301
            self.assertEqual(self.request(secure, self.message())[0], 403)
            self.now -= 1
            self.assertEqual(self.request(secure, self.message())[0], 403)
            self.now += 1
            self.assertEqual(self.request(secure, self.message())[0], 403)
        with self.connect(port, "desktop2") as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)

    def test_portal_restart_retires_unprovable_overlap(self):
        old = self.pair()
        new = replace(self.binding, desktop_pin=self.pins["desktop2"])
        challenge, code = self.issue(new, old)
        current = self.redeem(challenge, code, new)
        self.restart_portal()
        with self.registry._transaction() as db:
            self.assertEqual([r[0] for r in self.registry._active(db, self.now)], [current])
        port = self.listener()
        with self.connect(port) as secure:
            self.assertEqual(self.request(secure, self.message())[0], 403)
        with self.connect(port, "desktop2") as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)
        with self.assertRaises(AccessDenied):
            self.registry.rotation_receipt(challenge, new, key_file=self.folder / "portal.key")

    def test_rotation_and_revocation_on_established_tls_connection(self):
        old = self.pair()
        new = replace(self.binding, desktop_pin=self.pins["desktop2"])
        challenge, code = self.issue(new, old)
        new_credential = self.redeem(challenge, code, new)
        port = self.listener()
        with self.connect(port, "desktop2") as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)
        with self.connect(port) as established:
            self.assertEqual(self.request(established, self.message())[0], 503)
            self.revoke(old)
            self.assertEqual(self.request(established, self.message())[0], 403)
        with self.connect(port, "desktop2") as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT revoked_at FROM d19_credentials WHERE credential_id=?",
                                        (old,)).fetchone()[0], self.now)
        self.assertNotEqual(old, new_credential)

    def test_portal_key_rotation_requires_new_independently_approved_pin(self):
        old = self.pair()
        new = replace(self.binding, portal_pin=self.pins["portal2"])
        challenge, code = self.issue(new, old)
        current = self.redeem(challenge, code, new)
        port = self.listener("portal2")
        with self.assertRaises(ValueError):
            self.connect(port)
        with self.connect(port, portal_name="portal2") as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)
        self.revoke(old)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT revoked_at FROM d19_credentials WHERE credential_id=?",
                                        (old,)).fetchone(), (self.now,))
            self.assertEqual(db.execute("SELECT revoked_at FROM d19_credentials WHERE credential_id=?",
                                        (current,)).fetchone(), (None,))

    def test_rotation_overlap_is_bounded_and_old_pin_cannot_be_reused(self):
        old = self.pair()
        new = replace(self.binding, desktop_pin=self.pins["desktop2"])
        challenge, code = self.issue(new, old)
        current = self.redeem(challenge, code, new)
        self.now += 301
        # The listener uses real time; registry checks the synthetic deadline
        # directly for deterministic overlap coverage.
        with self.registry._transaction() as db:
            self.assertEqual([row[0] for row in self.registry._active(db, self.now)], [current])
        with self.assertRaises(AccessDenied):
            self.issue(self.binding, current)

    def test_revoke_persists_and_no_repair_or_reservation_change(self):
        # Seed existing closed/fenced generation, journal and deny state.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            card = db.execute("SELECT card_id FROM cards LIMIT 1").fetchone()[0]
            publisher = db.execute("SELECT publisher_id FROM publishers LIMIT 1").fetchone()[0]
            event = uid()
            db.execute("INSERT INTO accounts VALUES (?,?,7,0)", (uid(), publisher))
            db.execute("INSERT INTO c16_projections VALUES (?,7,'digital_reservation',0,7,?,NULL)",
                       (card, b"synthetic closed projection"))
            db.execute("INSERT INTO c64_reservations VALUES (?,7,?,NULL,NULL,'in_box')", (card, uid()))
            db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (event, "1.0.0", self.binding.portal_id, self.binding.desktop_id,
                        self.binding.epoch_id, uid(), uid(), "2026-12-11T12:00:00Z",
                        uid(), 1, "reservation.fence.result", "a"*64))
            db.execute("INSERT INTO c64_closures VALUES (?,7,?,'unused_fence',NULL,NULL)", (card, event))
            db.commit()
            before = {name: db.execute("SELECT * FROM " + name).fetchall()
                      for name in ("accounts", "c16_projections", "c64_reservations", "c64_closures", "events")}
        credential = self.pair()
        self.revoke(credential)
        self.registry = self.fresh_registry()
        with self.assertRaises(AccessDenied):
            self.issue()
        with self.connect(self.listener()) as secure:
            self.assertEqual(self.request(secure, self.message())[0], 403)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual({name: db.execute("SELECT * FROM " + name).fetchall() for name in before}, before)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM d19_peer").fetchone()[0], 1)

    def test_failed_rotation_rolls_back_old_binding_and_challenge(self):
        old = self.pair()
        new = replace(self.binding, desktop_pin=self.pins["desktop2"])
        challenge, code = self.issue(new, old)
        with patch("portal.peer_pairing.uuid4", return_value=UUID(old)):
            with self.assertRaises(AccessDenied):
                self.redeem(challenge, code, new)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT overlap_until FROM d19_credentials").fetchone(), (None,))
            self.assertEqual(db.execute("SELECT consumed FROM d19_challenges WHERE challenge_id=?",
                                        (challenge,)).fetchone(), (0,))
        self.redeem(challenge, code, new)

    def test_stale_restore_never_reopens_application_authority(self):
        credential = self.pair()
        snapshot = self.path.read_bytes()
        self.revoke(credential)
        self.path.write_bytes(snapshot)
        self.registry = self.fresh_registry()
        with self.connect(self.listener()) as secure:
            status, body = self.request(secure, self.message())
            self.assertEqual(status, 503)
            self.assertEqual(body["error"]["code"], "QUARANTINED")
        with self.assertRaises(AccessDenied):
            self.issue()

    def test_local_listener_does_not_mount_browser_or_pairing_routes(self):
        self.pair()
        port = self.listener()
        for route in ("/", "/health", "/v1/pairing/redeem", "/v1/sync/hello?x=1"):
            with self.connect(port) as secure:
                self.assertEqual(self.request(secure, self.message(), target=route)[0], 404)

    def test_no_secret_logging_and_private_key_permissions(self):
        self.pair()
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            with self.connect(self.listener()) as secure:
                self.assertEqual(self.request(secure, self.message(payload_sha256="0"*64))[0], 400)
        self.assertEqual(output.getvalue(), "")
        path = self.folder / "desktop.key"
        path.chmod(0o644)
        try:
            with self.assertRaises(ValueError):
                self.connect(free_port())
        finally:
            path.chmod(0o600)


class BrowserIsolation(unittest.IsolatedAsyncioTestCase):
    async def test_browser_never_mounts_sync_or_pairing_with_spoofed_headers(self):
        app = create_app(mode="test")
        async with app.router.lifespan_context(app):
            for method, path in (("POST", "/v1/sync/hello"), ("GET", "/v1/sync/status"),
                                 ("POST", "/v1/pairing/redeem")):
                sent = []
                first = True
                async def receive():
                    nonlocal first
                    if first:
                        first = False
                        return {"type": "http.request", "body": b"{}", "more_body": False}
                    await asyncio.Event().wait()
                async def send(message):
                    sent.append(message)
                await asyncio.wait_for(app({
                    "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                    "http_version": "1.1", "method": method, "scheme": "http",
                    "path": path, "raw_path": path.encode(), "query_string": b"",
                    "root_path": "", "headers": [(b"host", b"127.0.0.1"),
                                                  (b"x-client-cert", b"trusted"),
                                                  (b"x-forwarded-client-cert", b"trusted"),
                                                  (b"x-ssl-client-verify", b"SUCCESS"),
                                                  (b"x-forwarded-proto", b"https")],
                    "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 8790),
                }, receive, send), timeout=5)
                self.assertEqual(sent[0]["status"], 404)


if __name__ == "__main__":
    unittest.main()
