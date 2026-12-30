"""Normal Portal verifies a provisioned, paired slot without writing card data."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from portal import haos_pair_setup
from portal.access_policy import AccessDenied
from portal.assignment_inbox import SyntheticInbox
from portal.beta_data_version import BetaDataVersion
from portal.haos_card_journal import (_open_portal_card_snapshot, verify_desktop_card_journal,
                                      verify_portal_card_journal)
from portal.haos_card_provision import _slot_metadata, _write_slot
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.peer_pairing import Binding, PairingRegistry
from portal.storage import DB_NAME
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import pair_trial_link


class NormalPortalCardJournalTests(unittest.TestCase):
    def test_paired_portal_checks_provisioned_slot_without_writing(self):
        with TemporaryDirectory() as work, disposable_certificates() as certs:
            root = Path(work)
            desk_root = root / "desk"
            portal_root = root / "portal"
            journal = portal_root / "card-journal"
            for folder in (desk_root, portal_root, journal):
                folder.mkdir(mode=0o700)
            target = journal / DB_NAME
            guard = journal / ".d21-guard.json"
            origin = "https://witness.example.test"
            material = {name: certs[name] for name in
                        ("peer_ca", "desktop_cert", "desktop_key", "portal_cert", "portal_key")}
            with pair_trial_link(**material) as (source, registry, binding, credential, desktop, tls, client, server):
                desktop_stream, portal_stream = str(uuid4()), str(uuid4())
                receipt_key = b"w" * 32
                inbox = SyntheticInbox(source, registry, binding, credential, desktop_stream, portal_stream,
                                       witness_key=receipt_key, tls=tls)
                inbox.provision()
                # This is explicit disposable provisioning, never part of normal open.
                for path, data in ((target, source.read_bytes()), (guard, inbox.guard.read_bytes())):
                    path.write_bytes(data)
                    path.chmod(0o600)
                _write_slot(journal, _slot_metadata("portal", binding, desktop_stream, portal_stream, receipt_key))
                normal = PairingRegistry(target, admin_public_key=registry.admin)
                for role, folder, token in (("desktop", desk_root, "d"), ("portal", portal_root, "p")):
                    HAOSDeployment(binding.desktop_id, role, BETA_ORIGIN, origin).write_new(folder)
                    key = folder / "beta-card-data-version.json"
                    key.write_text(f'{{"origin":"{origin}","role":"{role}","token":"{token * 43}"}}')
                    key.chmod(0o600)
                before = target.read_bytes(), guard.read_bytes()
                compared = []

                def witness(adapter, payload):
                    compared.append((adapter.channel, payload))
                    return True

                with patch.object(haos_pair_setup, "DESKTOP", desk_root), \
                        patch.object(haos_pair_setup, "PORTAL", portal_root), \
                        patch.object(BetaDataVersion, "__call__", witness), ThreadPoolExecutor() as workers:
                    end = monotonic() + 5
                    desk_folder = desk_root / "card-journal" / "workspace"
                    desk_folder.parent.mkdir(mode=0o700)
                    desk_folder.mkdir(mode=0o700)
                    _write_slot(desk_folder.parent,
                                _slot_metadata("desktop", binding, desktop_stream, portal_stream, receipt_key))
                    db = MagicMock(in_transaction=False)
                    db.execute.return_value.fetchone.return_value = (portal_stream, sha256(receipt_key).hexdigest())
                    guard_state = {
                        "installation_id": binding.desktop_id, "peer_id": binding.portal_id,
                        "security_epoch_id": binding.epoch_id, "contract_version": binding.contract_version,
                        "guard_revision": 1, "stream_id": desktop_stream,
                    }
                    outbox = SimpleNamespace(root=desk_folder, db=db, lock=RLock(), active=None,
                                             verify=lambda: guard_state)
                    store = SimpleNamespace(root=desk_folder, db=db, lock=RLock(), _desktop_outbox=outbox)

                    def desktop_transport(conn):
                        actual = desktop.authorize_transport(conn, credential)
                        return Binding(*actual.identity()[:3], actual.desktop_pin, actual.portal_pin,
                                       actual.contract_version)

                    offer = workers.submit(verify_desktop_card_journal, client, store=store,
                                           authorize_transport=desktop_transport, deadline=end)
                    self.assertEqual(verify_portal_card_journal(
                        server, registry=normal, binding=binding, credential_id=credential,
                        tls=tls, deadline=end), 1)
                    self.assertEqual(offer.result(timeout=5), 1)
                    outbox.active = object()
                    with self.assertRaises(AccessDenied):
                        verify_desktop_card_journal(client, store=store, authorize_transport=desktop_transport,
                                                    deadline=monotonic()+3)
                    self.assertEqual(len(compared), 2)
                    self.assertEqual(compared[0], compared[1])
                    self.assertEqual(set(compared[0][1]), {"op", "pair"})
                    self.assertEqual((target.read_bytes(), guard.read_bytes()), before)
                    pending = journal / ".d21-pending.json"
                    pending.touch(mode=0o600)
                    with self.assertRaises(AccessDenied):
                        with _open_portal_card_snapshot(normal, binding):
                            self.fail("pending journal may not open")
                    pending.unlink()
                    guard.write_bytes(b'{}')
                    with self.assertRaises(AccessDenied):
                        with _open_portal_card_snapshot(normal, binding):
                            self.fail("mismatched journal guard may not open")
                    guard.unlink()
                    target.unlink()
                    with self.assertRaises(FileNotFoundError):
                        with _open_portal_card_snapshot(normal, binding):
                            self.fail("missing journal may not be initialized")
                    self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
