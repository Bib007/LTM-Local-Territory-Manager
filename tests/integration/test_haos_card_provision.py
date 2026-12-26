"""Normal app-owned empty slots, no fixture adoption or overwrite."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from portal import haos_pair_setup
from portal.access_policy import AccessDenied
from portal.haos_card_provision import prepare_empty_card_journal
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.peer_pairing import Binding
from portal.storage import DB_NAME


class EmptyNormalCardJournalTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.binding = Binding(*(str(uuid4()) for _ in range(3)), "a" * 64, "b" * 64, "2.0.0")
        self.opts = dict(binding=self.binding, desktop_stream=str(uuid4()), portal_stream=str(uuid4()),
                         receipt_key=b"x" * 32)
        self.roots = {}
        for role in ("desktop", "portal"):
            root = self.home / role
            root.mkdir(mode=0o700)
            self.roots[role] = root
            HAOSDeployment(self.binding.desktop_id, role, BETA_ORIGIN,
                           "https://witness.example.test").write_new(root)
            (root / "card-journal").mkdir(mode=0o700)
            (root / "existing-data").write_bytes(b"untouched")
        self.enterContext(patch.object(haos_pair_setup, "DESKTOP", self.roots["desktop"]))
        self.enterContext(patch.object(haos_pair_setup, "PORTAL", self.roots["portal"]))
        self.enterContext(patch("portal.haos_card_provision.isolated_owned_login_image",
                                return_value=False))

    def test_prepare_both_separate_empty_schemas_and_preserve_existing_data(self):
        from distrikt.app.desktop_outbox import guard_path, read_guard

        desktop = prepare_empty_card_journal("desktop", **self.opts)
        portal = prepare_empty_card_journal("portal", **self.opts)
        self.assertEqual(desktop, self.roots["desktop"] / "card-journal")
        self.assertEqual(portal, self.roots["portal"] / "card-journal")
        desk_guard = read_guard(guard_path(desktop / "workspace"))
        self.assertEqual(desk_guard["state"]["stream_id"], self.opts["desktop_stream"])
        self.assertEqual(desk_guard["state"]["stream_sequence"], 0)
        self.assertNotIn(self.opts["receipt_key"].hex(), guard_path(desktop / "workspace").read_text())
        self.assertFalse((portal / ".d21-guard.json").exists())
        with closing(sqlite3.connect((portal / DB_NAME).as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT * FROM instance").fetchone(),
                             (self.binding.portal_id, self.binding.epoch_id, 0))
            for table in ("cards", "accounts", "b12_credentials", "d19_peer", "d21_state"):
                self.assertIsNone(db.execute("SELECT 1 FROM " + table).fetchone())
        for role, journal in (("desktop", desktop), ("portal", portal)):
            original = {x.relative_to(journal): x.read_bytes() for x in journal.rglob("*") if x.is_file()}
            with self.assertRaises(AccessDenied):
                prepare_empty_card_journal(role, **self.opts)
            self.assertEqual({x.relative_to(journal): x.read_bytes() for x in journal.rglob("*") if x.is_file()}, original)
            self.assertEqual((self.roots[role] / "existing-data").read_bytes(), b"untouched")

    def test_neither_fixture_mode_nor_foreign_deployment_can_prepare(self):
        with patch("portal.haos_card_provision.isolated_owned_login_image", return_value=True):
            with self.assertRaises(AccessDenied):
                prepare_empty_card_journal("desktop", **self.opts)
        opts = dict(self.opts, binding=Binding(str(uuid4()), self.binding.portal_id, self.binding.epoch_id,
                                              self.binding.desktop_pin, self.binding.portal_pin, "2.0.0"))
        with self.assertRaises(AccessDenied):
            prepare_empty_card_journal("portal", **opts)
        self.assertTrue(all(not list((root / "card-journal").iterdir()) for root in self.roots.values()))

    def test_signed_v2_pair_seals_empty_slots_and_recovers_exact_pointers(self):
        self._signed_v2(startup=False)

    def test_normal_paired_startup_checks_both_baselines_and_witness(self):
        self._signed_v2(startup=True)

    def test_normal_desktop_opens_only_the_compared_card_workspace(self):
        self._signed_v2(startup=True, open_workspace=True)

    def _signed_v2(self, *, startup, open_workspace=False):
        from concurrent.futures import ThreadPoolExecutor
        from dataclasses import replace
        from hashlib import sha256
        import hmac
        import socket
        from ssl import PEM_cert_to_DER_cert

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry, HAOSDesktopPeerRegistry
        from distrikt.app.peer_binding import LocalBinding, PeerDenied, admin_message, sign_pairing_proof
        from portal.haos_card_activation import (initialize_portal_card_baseline, pair_empty_portal_card_slot,
                                                 read_desktop_card_baseline, read_portal_card_baseline)
        from portal.peer_deadlines import DeadlineBook
        from portal.peer_pairing import PairingRegistry, admin_message as portal_admin_message
        from portal.peer_tls import BoundPortalTLS
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates

        cert = self.enterContext(disposable_certificates())
        desktop_leaf, portal_leaf = (PEM_cert_to_DER_cert(cert[role+"_cert"].read_text("ascii"))
                                    for role in ("desktop","portal"))
        binding = replace(self.binding,desktop_pin=sha256(desktop_leaf).hexdigest(),
                          portal_pin=sha256(portal_leaf).hexdigest())
        if startup:
            from portal.haos_peer_registry import HAOSPortalPeerRegistry
            from portal.haos_pair_setup import _save
            from portal.peer_pairing import admin_root_message, sign_local_proof

            for role,root in self.roots.items():
                self.enterContext(patch(f"{'portal' if role=='portal' else 'distrikt.app'}.haos_peer_registry.DEPLOYMENT_ROOT",root))
                if role == "desktop":
                    HAOSDesktopPeerRegistry.initialize_local_admin()
                else:
                    (root/"portal-peer").mkdir(mode=0o700)
                for target,source in (("app.pem",role+"_cert"),("app.key",role+"_key"),("ca.pem","peer_ca")):
                    _save(root/(role+"-peer")/target,cert[source].read_bytes())
            key = Ed25519PrivateKey.generate()
            public = key.public_key()
            _save(self.roots["portal"]/"portal-peer"/"admin.pub",public.public_bytes(
                serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
            accounts = HAOSPortalPeerRegistry.from_owned_admin_key()
            portal_id,epoch_id = accounts.initialize()
            binding = replace(binding,portal_id=portal_id,epoch_id=epoch_id)
            account_bind = replace(binding,contract_version="1.0.0")
            nonce,deadline = accounts.prepare_admin()
            accounts.provision_admin(portal_id,epoch_id,nonce=nonce,deadline=deadline,
                signature=key.sign(admin_root_message(portal_id,epoch_id,nonce,deadline,public)))
            nonce,deadline = accounts.prepare_admin()
            certs = dict(desktop_certificate=desktop_leaf,portal_certificate=portal_leaf)
            c,code = accounts.issue(account_bind,nonce=nonce,deadline=deadline,
                signature=key.sign(portal_admin_message("pair",nonce,deadline,account_bind)),**certs)
            account_credential = accounts.redeem(c,code,account_bind,**certs,
                desktop_proof=sign_pairing_proof(key_file=cert["desktop_key"],challenge_id=c,code=code,**vars(account_bind)),
                portal_proof=sign_local_proof(cert["portal_key"],c,code,account_bind))
            ap = HAOSDesktopPeerRegistry()
            local_account = LocalBinding(**vars(account_bind),credential_id=account_credential,port=9245)
            nonce,deadline = ap.prepare_admin()
            ap.provision(local_account,nonce=nonce,deadline=deadline,
                signature=hmac.digest(ap._key(),admin_message("pair",local_account,nonce,deadline),"sha256"))
        if startup:
            from contextlib import redirect_stderr, redirect_stdout
            from io import StringIO
            from portal.haos_setup import main as setup

            inputs = self.roots["portal"].parent / "operator-receipt.key"
            with inputs.open("xb") as file:
                inputs.chmod(0o600)
                file.write(self.opts["receipt_key"])
            for role, root in self.roots.items():
                args = ["prepare-card-journal", "--role", role,
                        "--desktop-stream", self.opts["desktop_stream"],
                        "--portal-stream", self.opts["portal_stream"], "--receipt-key-file", str(inputs)]
                self.assertEqual(setup(args), 0)
                receipt_file = root / "card-startup-receipt.key"
                self.assertEqual(receipt_file.read_bytes(), self.opts["receipt_key"])
                with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
                    self.assertEqual(setup(args), 2)
                self.assertEqual(receipt_file.read_bytes(), self.opts["receipt_key"])
            workspace, slot = (self.roots[role] / "card-journal" for role in ("desktop", "portal"))
        else:
            workspace = prepare_empty_card_journal("desktop",**dict(self.opts,binding=binding))
            slot = prepare_empty_card_journal("portal",**dict(self.opts,binding=binding))
        desktop_root = self.roots["desktop"]
        self.enterContext(patch("distrikt.app.haos_peer_registry.DEPLOYMENT_ROOT",desktop_root))
        approval = Ed25519PrivateKey.generate()
        registry = PairingRegistry(slot/DB_NAME,admin_public_key=approval.public_key(),deadlines=DeadlineBook())
        desktop_settings = HAOSDeployment.load(desktop_root,role="desktop")

        def sign(challenge, code, target):
            self.assertEqual(target,binding)
            return sign_pairing_proof(key_file=cert["desktop_key"],challenge_id=challenge,code=code,**vars(target))

        credential = pair_empty_portal_card_slot(registry=registry,binding=binding,
            desktop_settings=desktop_settings,desktop_certificate=desktop_leaf,portal_certificate=portal_leaf,
            approve_locally=approval.sign,prove_on_desktop=sign,portal_key_file=cert["portal_key"])
        self.assertFalse((slot/".d21-guard.json").exists())
        HAOSDesktopCardPeerRegistry.initialize_local_admin()
        peers = HAOSDesktopCardPeerRegistry()
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            listener.settimeout(4)
            local = LocalBinding(**vars(binding),credential_id=credential,port=listener.getsockname()[1])
            nonce,deadline = peers.prepare_admin()
            with self.assertRaises(PeerDenied):
                peers.provision(replace(local,contract_version="1.0.0"),nonce=nonce,deadline=deadline,
                                signature=b"0"*32)
            signature = hmac.digest(peers._key(),admin_message("pair",local,nonce,deadline),"sha256")
            peers.provision(local,nonce=nonce,deadline=deadline,signature=signature)
            tls = BoundPortalTLS(ca_file=cert["peer_ca"],cert_file=cert["portal_cert"],key_file=cert["portal_key"])

            def server_connection():
                raw,_ = listener.accept()
                with raw:
                    raw.settimeout(4)
                    return tls.wrap(raw,binding=binding,credential_id=credential)

            with ThreadPoolExecutor(max_workers=1) as pool:
                accepted = pool.submit(server_connection)
                with peers.open_transport(credential,ca_file=cert["peer_ca"],cert_file=cert["desktop_cert"],
                                          key_file=cert["desktop_key"]) as client, accepted.result(timeout=5) as server:
                    desktop_inputs = dict(peers=peers,binding=binding,credential_id=credential)
                    portal_inputs = dict(tls=tls,registry=registry,binding=binding,credential_id=credential)
                    with self.assertRaises(AccessDenied):
                        initialize_portal_card_baseline(server,receipt_key=b"z"*32,**portal_inputs)
                    self.assertFalse((slot/".d21-pending.json").exists())
                    original = (workspace/"workspace"/"indstillinger.sqlite3").read_bytes()
                    desktop = read_desktop_card_baseline(client,**desktop_inputs)
                    self.assertEqual((workspace/"workspace"/"indstillinger.sqlite3").read_bytes(),original)
                    if open_workspace:
                        self._exercise_workspace(pool, client, server, desktop_inputs, portal_inputs)
                        return
                    if not startup:
                        portal = initialize_portal_card_baseline(server,receipt_key=self.opts["receipt_key"],**portal_inputs)
                        with self.assertRaises(AccessDenied):
                            initialize_portal_card_baseline(server,receipt_key=self.opts["receipt_key"],**portal_inputs)
                        with self.assertRaises(AccessDenied):
                            read_portal_card_baseline(server,**dict(portal_inputs,credential_id=str(uuid4())))
                        reopened = PairingRegistry(registry.path,admin_public_key=approval.public_key(),deadlines=DeadlineBook())
                        self.assertEqual(read_portal_card_baseline(server,**dict(portal_inputs,registry=reopened)),portal)
                        self.assertEqual(read_desktop_card_baseline(client,**desktop_inputs),desktop)
                        self.assertEqual(set(portal),{"revision","digest"})
                        self.assertEqual(set(desktop),set(portal))
                        self.assertNotEqual(portal,desktop)
                        nonce,deadline = reopened.prepare_admin()
                        signature = approval.sign(portal_admin_message("revoke",nonce,deadline,binding,credential))
                        reopened.revoke(binding,credential,nonce=nonce,deadline=deadline,signature=signature)
                        with self.assertRaises(AccessDenied):
                            read_portal_card_baseline(server,**dict(portal_inputs,registry=reopened))
        if startup:
            import json
            from types import SimpleNamespace
            from time import monotonic, sleep
            from portal.beta_data_version import BetaDataVersion
            from portal.haos_card_startup import collect_initial_card_pointers, probe_desktop_card_startup

            _save(self.roots["portal"]/"portal-card-admin.pub",approval.public_key().public_bytes(
                serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
            roles = {"desktop": "d"*43, "portal": "p"*43}
            for role,root in self.roots.items():
                _save(root/"beta-card-data-version.json",
                      json.dumps(dict(role=role,origin="https://witness.example.test",token=roles[role])).encode())
            expected = {"desktop":desktop}
            guard = slot/".d21-guard.json"
            secret = self.roots["portal"]/"card-startup-receipt.key"
            self.assertFalse(guard.exists())
            observed = set()
            available = True

            def check(marker, packet):
                self.assertEqual(marker.channel,"cards")
                self.assertEqual(marker._token,roles[marker.role])
                from portal.assignment_inbox import _read_guard
                from portal.card_assignments import _pack
                self.assertEqual(packet,{"op":"verify","pair":{**expected,
                    "portal":{"revision":1,"digest":sha256(_pack(_read_guard(guard))).hexdigest()}}})
                observed.add(marker.role)
                return available

            with socket.socket() as port:
                port.bind(("127.0.0.2",0))
                number = port.getsockname()[1]
            with (patch("portal.haos_card_startup._CARD_PORT",number),
                  patch("portal.haos_card_startup._addresses",return_value=("127.0.0.3","127.0.0.2")),
                  patch("portal.haos_pair_setup.pair_from_options",return_value="existing"),
                  patch("portal.haos_peer_transport.portal_transport_service",
                        side_effect=lambda:closing(SimpleNamespace(close=lambda:None))),
                  patch.object(BetaDataVersion,"__call__",check)):
                state = SimpleNamespace(peer_listener_started=False,pair_help=None)
                with haos_pair_setup.serve_portal_pairing({},state):
                    end = monotonic()+4
                    while getattr(state,"card_startup",None) != "listening" and monotonic() < end:
                        sleep(.025)
                    self.assertTrue(state.peer_listener_started)
                    self.assertEqual(state.card_startup,"listening")
                    operator_copy = secret.with_name("operator-held.key")
                    secret.rename(operator_copy)
                    try:
                        with self.assertRaises((AccessDenied,OSError)):
                            probe_desktop_card_startup()
                        self.assertFalse(guard.exists())
                        self.assertTrue(state.peer_listener_started)
                    finally:
                        operator_copy.rename(secret)
                    self.assertEqual(secret.read_bytes(), self.opts["receipt_key"])
                    self.assertFalse(observed)
                    initial = collect_initial_card_pointers()
                    self.assertEqual(initial["desktop"], desktop)
                    self.assertEqual(initial["portal"]["revision"], 1)
                    self.assertEqual(set(initial["portal"]), {"revision", "digest"})
                    self.assertFalse(observed)
                    self.assertEqual(probe_desktop_card_startup(),"verified_baseline")
                    initial_guard = guard.read_bytes()
                    secret.unlink()
                    self.assertEqual(probe_desktop_card_startup(),"verified_baseline")
                    self.assertEqual(guard.read_bytes(),initial_guard)
                    self.assertEqual(observed,{"portal","desktop"})
                    available = False
                    with self.assertRaises(AccessDenied):
                        probe_desktop_card_startup()
                    self.assertTrue(state.peer_listener_started)
        with closing(sqlite3.connect((slot/DB_NAME).as_uri()+"?mode=ro",uri=True)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],0)
        self.assertEqual([(r/"existing-data").read_bytes() for r in self.roots.values()],
                         [b"untouched",b"untouched"])
        self.assertEqual((desktop_root/"desktop-peer").exists(),startup)

    def _exercise_workspace(self, pool, client, server, desktop_inputs, portal_inputs):
        from hashlib import sha256
        from time import monotonic

        from desktop_outbox import OutboxQuarantined
        from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
        from distrikt.app.store import Store
        from portal.beta_data_version import BetaDataVersion
        from portal.card_assignments import _pack
        from portal.haos_card_activation import initialize_portal_card_baseline
        from portal.haos_card_journal import verify_portal_card_journal
        from portal.haos_pair_setup import _save

        workspace = self.roots["desktop"]/"card-journal"/"workspace"
        with self.assertRaises(OutboxQuarantined):
            Store(workspace)
        proof = initialize_portal_card_baseline(server,receipt_key=self.opts["receipt_key"],**portal_inputs)
        for role, token in (("desktop","d"),("portal","p")):
            _save(self.roots[role]/"beta-card-data-version.json",
                  _pack(dict(role=role,origin="https://witness.example.test",token=token*43)))
        allowed = False
        state = {}
        def witness(adapter, packet):
            self.assertEqual(adapter.channel,"cards")
            self.assertEqual(packet["pair"]["portal"],proof)
            if packet["op"] == "verify":
                return allowed and (not state or state["desktop"] == packet["pair"]["desktop"])
            self.assertEqual(adapter.role,"desktop")
            if packet["op"] == "prepare":
                self.assertEqual(packet["pair"]["desktop"],state["desktop"])
                return True
            if packet["op"] == "finish":
                self.assertEqual(packet["pair"]["desktop"]["revision"],state["desktop"]["revision"]+1)
                state["desktop"] = packet["pair"]["desktop"]
                return True
            return False

        args = {k:v for k,v in desktop_inputs.items() if k != "binding"}
        with patch.object(BetaDataVersion,"__call__",witness):
            def start():
                deadline = monotonic()+4
                return deadline,pool.submit(verify_portal_card_journal,server,deadline=deadline,**portal_inputs)
            end,other = start()
            with self.assertRaises(AccessDenied):
                with _open_haos_desktop_card_store(client,deadline=end,**args):
                    self.fail("An unavailable witness opened the workspace")
            with self.assertRaises(AccessDenied):
                other.result(timeout=5)

            allowed = True
            end,other = start()
            with _open_haos_desktop_card_store(client,deadline=end,**args) as store:
                self.assertEqual(other.result(timeout=5),1)
                current = store._desktop_outbox.verify()
                state["desktop"] = dict(revision=current["guard_revision"],digest=sha256(_pack(current)).hexdigest())
                from desktop_outbox import guard_path
                archived = {path:path.read_bytes() for path in
                            (*workspace.glob("*.sqlite3"),guard_path(workspace))}
                with store.transaction():
                    prefs = dict(store.get("settings","config"),congregation="Isolated beta")
                    store.put("settings",prefs)
            end,other = start()
            with _open_haos_desktop_card_store(client,deadline=end,**args) as store:
                self.assertEqual(other.result(timeout=5),1)
                self.assertEqual(store.get("settings","config")["congregation"],"Isolated beta")
                self.assertEqual(store._desktop_outbox.verify()["guard_revision"],2)

            # A structurally intact earlier workspace is not an allowed write source.
            for path,raw in archived.items():
                path.write_bytes(raw)
            end,other = start()
            with self.assertRaises(AccessDenied):
                with _open_haos_desktop_card_store(client,deadline=end,**args):
                    self.fail("A valid older journal was accepted")
            with self.assertRaises(AccessDenied):
                other.result(timeout=5)

        self.assertEqual((self.roots["desktop"]/"existing-data").read_bytes(),b"untouched")


if __name__ == "__main__":
    unittest.main()
