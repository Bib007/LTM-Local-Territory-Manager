"""D19 Desktop persistence and real local mTLS, isolated from real profiles."""
from dataclasses import replace
import hashlib
import hmac
from pathlib import Path
import secrets
import tempfile
import time
import unittest

from distrikt.app.peer_binding import (
    DesktopPeerStore, LocalBinding, PeerDenied, PeerQuarantined, admin_message,
)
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
        self.desktop = self.desktop_store()

    def desktop_store(self):
        return DesktopPeerStore(self.local_root, admin_key_file=self.admin_file,
                                clock=lambda: self.now)

    def signed_local(self, action, binding, previous=None, secret=None):
        nonce, deadline = fixture.uid(), self.now + 90
        signature = hmac.digest(self.admin_secret if secret is None else secret,
                                admin_message(action, binding, nonce, deadline, previous),
                                "sha256")
        return dict(nonce=nonce, deadline=deadline, signature=signature)

    def local_binding(self, credential, port, desktop_pin=None):
        return LocalBinding(self.binding.desktop_id, self.binding.portal_id,
                            self.binding.epoch_id, credential,
                            desktop_pin or self.pins["desktop"], self.pins["portal"], port)

    def local_connect(self, credential, name="desktop"):
        return self.desktop.open_transport(credential, ca_file=self.folder / "ca.pem",
                                           cert_file=self.folder / (name + ".pem"),
                                           key_file=self.folder / (name + ".key"))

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
        new_peer = replace(self.binding, desktop_pin=self.pins["desktop2"])
        challenge, code = self.issue(new_peer, old)
        new = self.redeem(challenge, code, new_peer)
        new_binding = self.local_binding(new, port, self.pins["desktop2"])
        with self.assertRaises(PeerDenied):
            self.desktop.rotate(new_binding, old,
                                **self.signed_local("rotate", new_binding, old, secret=b"x"*32))
        self.desktop.rotate(new_binding, old, **self.signed_local("rotate", new_binding, old))
        self.assertEqual(self.desktop_store().binding(new), new_binding)
        with self.local_connect(new, "desktop2") as secure:
            self.assertEqual(self.request(secure, self.message())[0], 503)
        with self.local_connect(old) as secure:
            self.assertEqual(self.desktop.authorize_transport(secure, old), binding)
            self.desktop.revoke(binding, **self.signed_local("revoke", binding))
            with self.assertRaises(PeerDenied):
                self.desktop.authorize_transport(secure, old)
        self.desktop = self.desktop_store()
        with self.assertRaises(PeerDenied):
            self.desktop.binding(old)
        with self.assertRaises(PeerDenied):
            self.local_connect(new, "desktop")
        reused = replace(binding, credential_id=fixture.uid())
        with self.assertRaises(PeerDenied):
            self.desktop.rotate(reused, new, **self.signed_local("rotate", reused, new))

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


# Do not discover the imported base or rerun its Portal tests in this module.
del PairingTests
for name in list(fixture.PairingTests.__dict__):
    if name.startswith("test_") and name not in DesktopBindingTests.__dict__:
        setattr(DesktopBindingTests, name, None)
