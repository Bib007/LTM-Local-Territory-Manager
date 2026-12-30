from dataclasses import replace
import hmac
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from distrikt.app import haos_peer_registry
from distrikt.app.peer_binding import DesktopPeerStore, LocalBinding, PeerDenied, admin_message
from portal.haos_deployment import BETA_ORIGIN, FILE, HAOSDeployment


class HAOSDesktopPeerRegistryTests(unittest.TestCase):
    def test_persistent_store_is_separate_and_bound_to_local_installation(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            self.enterContext(patch.object(haos_peer_registry, "DEPLOYMENT_ROOT", root))
            settings = HAOSDeployment(str(uuid4()), "desktop", BETA_ORIGIN,
                                      "https://version.example.test")
            settings.write_new(root)
            private = root / "desktop-peer"
            private.mkdir(mode=0o700)
            admin = private / "admin.key"
            admin.touch(mode=0o600)
            secret = b"x" * 32
            admin.write_bytes(secret)

            with self.assertRaises(PeerDenied):
                DesktopPeerStore(private, admin_key_file=admin)
            store = haos_peer_registry.HAOSDesktopPeerRegistry()
            self.assertFalse(store.path.exists())
            binding = LocalBinding(settings.installation, str(uuid4()), str(uuid4()),
                                   str(uuid4()), "1" * 64, "2" * 64, 19443)

            def provision(candidate):
                nonce, expires = store.prepare_admin()
                message = admin_message("pair", candidate, nonce, expires)
                store.provision(candidate, nonce=nonce, deadline=expires,
                                signature=hmac.digest(secret, message, "sha256"))

            with self.assertRaises(PeerDenied):
                provision(replace(binding, desktop_id=str(uuid4())))
            self.assertFalse(store.path.exists())
            provision(binding)
            self.assertEqual(haos_peer_registry.HAOSDesktopPeerRegistry().binding(binding.credential_id),
                             binding)

            (root / FILE).unlink()
            replace(settings, installation=str(uuid4())).write_new(root)
            for view in (store, haos_peer_registry.HAOSDesktopPeerRegistry()):
                with self.assertRaises(PeerDenied):
                    view.binding(binding.credential_id)
