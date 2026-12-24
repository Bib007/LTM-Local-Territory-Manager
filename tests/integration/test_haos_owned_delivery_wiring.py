"""Private account-scope wiring never relies on a browser or stored grant."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_account_runtime import HAOSAccountRuntime
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer


class OwnedDeliveryWiringTests(unittest.TestCase):
    def test_scope_is_fresh_and_only_read_from_owned_image(self):
        account,publisher,group,portal,epoch = (str(uuid4()) for _ in range(5))
        login_pointer = VersionPointer("portal",1,"a"*64)
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                    VersionPointer("desktop",1,"b"*64))
        broker = Mock()
        broker.request.return_value = scope
        owner = HAOSAccountRuntime(None,SimpleNamespace(descriptor=lambda:{}),None,broker)
        owner.pointer = Mock(return_value=login_pointer)
        with patch("portal.haos_deployment.isolated_owned_login_image",return_value=False):
            with self.assertRaises(AccessDenied):
                owner.owned_card_delivery_scope(account)
            broker.request.assert_not_called()
        with patch("portal.haos_deployment.isolated_owned_login_image",return_value=True):
            self.assertIs(owner.owned_card_delivery_scope(account),scope)
            broker.request.assert_called_once_with(account,timeout=2,portal_pointer=login_pointer)
            owner.pointer.side_effect = [login_pointer,VersionPointer("portal",2,"c"*64)]
            with self.assertRaises(AccessDenied):
                owner.owned_card_delivery_scope(account)

    def test_only_the_isolated_image_can_reopen_the_fresh_protected_card_workspace(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from portal.peer_pairing import Binding
        from scripts import ltm2_haos_desktop_sync as tx
        from scripts.ltm2_owned_card_fixture import prepare_desktop_card_store

        desk,portal,epoch,account,publisher,group,first,second = (str(uuid4()) for _ in range(8))
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
            VersionPointer("desktop",1,"a"*64),binding=Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0"))
        with TemporaryDirectory(prefix="ltm-haos-owned-card-") as folder:
            root = Path(folder)/"workspace"
            state,_,_ = prepare_desktop_card_store(root,scope=scope,streams=(first,second),receipt_key=b"k"*32)
            with (patch.dict(os.environ,{"LTM_PRIVATE_PAIR_CANDIDATE":"1"}),
                  patch.object(tx,"_HAOS_OWNED_CARD_DESKTOP",root),
                  patch("portal.haos_deployment.isolated_owned_login_image",return_value=False) as flag):
                with self.assertRaises(AccessDenied),tx.open_owned_haos_card_workspace():
                    self.fail("An ordinary image must not reopen the isolated store")
                flag.return_value = True
                with tx.open_owned_haos_card_workspace() as store:
                    self.assertEqual(store._desktop_outbox.verify(),state)
                    self.assertIs(store._desktop_outbox._fixture_marker,tx._require_live_operation)
                    with self.assertRaises(BlockingIOError),tx.open_owned_haos_card_workspace():
                        self.fail("A second writer must not claim the same store")

    def test_desktop_card_scope_uses_only_installed_fixture_version_check(self):
        from portal import haos_peer_transport as peer

        owner = object()
        account = str(uuid4())
        with (patch.object(peer,"isolated_owned_login_image",return_value=False) as flag,
              patch.object(peer,"_desktop_exchange") as exchange):
            with self.assertRaises(AccessDenied):
                peer.read_verified_owned_desktop_scope(owner,account)
            exchange.assert_not_called()
            flag.return_value = True
            with self.assertRaises(AccessDenied):
                peer.read_verified_owned_desktop_scope(owner,"invented account")
            exchange.assert_not_called()
            self.assertIs(peer.read_verified_owned_desktop_scope(owner,account),exchange.return_value)
            exchange.assert_called_once_with(verify_version=True,owned_membership=(owner,account))

    def test_role_stage_does_not_adopt_other_roles_key_or_login_files(self):
        import json
        from hashlib import sha256
        from pathlib import Path
        from ssl import PEM_cert_to_DER_cert
        from tempfile import TemporaryDirectory
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from portal.peer_pairing import Binding
        from scripts.ltm2_owned_card_fixture import stage_owned_role_capsule
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates

        desk,portal,epoch,account,publisher,group,first,second,cred = (str(uuid4()) for _ in range(9))
        with disposable_certificates() as cert, TemporaryDirectory(prefix="ltm-haos-owned-card-") as work:
            root = Path(work)
            pins = {role:sha256(PEM_cert_to_DER_cert(cert[role+"_cert"].read_text())).hexdigest()
                    for role in ("desktop","portal")}
            scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                VersionPointer("desktop",1,"a"*64),binding=Binding(desk,portal,epoch,pins["desktop"],pins["portal"],"1.0.0"))
            expected = {"peer.json","haos-sync.json","app.key","app.pem","ca.pem","beta-data-version.json"}
            for role,other in (("desktop","portal"),("portal","desktop")):
                latest = root/(role+"-peer")
                latest.mkdir(mode=0o700)
                original = {name:cert[key].read_bytes() for name,key in
                            (("app.key",role+"_key"),("app.pem",role+"_cert"),("ca.pem","peer_ca"))}
                for name,data in original.items():
                    path = latest/name
                    path.touch(mode=0o600)
                    path.write_bytes(data)
                (latest/"login-state.json").write_text("fixture only")
                options = dict(role=role,local_peer=latest,scope=scope,credential=cred,streams=(first,second),
                    receipt_key=b"k"*32,marker_token=("D" if role=="desktop" else "P")*43,
                    portal_admin_public=(None if role=="desktop" else Ed25519PrivateKey.generate().public_key().public_bytes_raw()))
                output = root/(role+"-capsule")
                (latest/"app.key").write_bytes(cert[other+"_key"].read_bytes())
                with self.assertRaises(AccessDenied):
                    stage_owned_role_capsule(output,**options)
                self.assertFalse(output.exists())
                (latest/"app.key").write_bytes(original["app.key"])
                staged = stage_owned_role_capsule(output,**options)
                self.assertEqual(set(x.name for x in staged.iterdir()),expected|({"admin.pub"} if role=="portal" else set()))
                self.assertTrue(all(x.stat().st_mode & 0o077 == 0 for x in staged.iterdir()))
                self.assertEqual((staged/"app.key").read_bytes(),original["app.key"])
                self.assertEqual(json.loads((staged/"beta-data-version.json").read_bytes())["role"],role)
                with self.assertRaises(AccessDenied):
                    stage_owned_role_capsule(output,**options)
                self.assertEqual({name:(latest/name).read_bytes() for name in original},original)

    def test_installed_desktop_signs_only_its_approved_pair(self):
        import os
        from hashlib import sha256
        from types import SimpleNamespace
        from ssl import PEM_cert_to_DER_cert
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from portal.peer_pairing import Binding, pairing_message
        from scripts.ltm2_owned_card_fixture import sign_installed_card_challenge
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates

        desk,portal,epoch,challenge,credential = (str(uuid4()) for _ in range(5))
        with disposable_certificates() as cert, patch.dict(os.environ,{"LTM_PRIVATE_PAIR_CANDIDATE":"1"}):
            dp,pp = (sha256(PEM_cert_to_DER_cert(cert[role+"_cert"].read_text())).hexdigest()
                     for role in ("desktop","portal"))
            binding = Binding(desk,portal,epoch,dp,pp,"2.0.0")
            registry = Mock(root=cert["desktop_key"].parent)
            registry.transport_credential.return_value = credential
            registry.binding.return_value = SimpleNamespace(desktop_id=desk,portal_id=portal,epoch_id=epoch,
                                                            desktop_pin=dp,portal_pin=pp)
            path = cert["desktop_key"].parent/"app.key"
            path.touch(mode=0o600)
            path.write_bytes(cert["desktop_key"].read_bytes())
            code = "X"*43
            with (patch("portal.haos_deployment.isolated_owned_login_image",return_value=False) as flag,
                  patch("distrikt.app.haos_peer_registry.HAOSDesktopPeerRegistry",return_value=registry)):
                with self.assertRaises(AccessDenied):
                    sign_installed_card_challenge("desktop",challenge,code,binding)
                flag.return_value = True
                signature = sign_installed_card_challenge("desktop",challenge,code,binding)
                key = x509.load_pem_x509_certificate(cert["desktop_cert"].read_bytes()).public_key()
                key.verify(signature,pairing_message(challenge,code,binding),ec.ECDSA(hashes.SHA256()))
                registry.binding.return_value.portal_pin = "c"*64
                with self.assertRaises(AccessDenied):
                    sign_installed_card_challenge("desktop",challenge,code,binding)

    def test_desktop_scope_export_releases_admin_data_before_network_lookup(self):
        from contextlib import contextmanager
        import os
        from threading import Lock
        from types import SimpleNamespace
        from portal.peer_pairing import Binding
        from scripts import ltm2_haos_desktop_sync as tx

        desk,portal,epoch,local,account,publisher,group = (str(uuid4()) for _ in range(7))
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
            VersionPointer("desktop",1,"c"*64),binding=Binding(desk,portal,epoch,"a"*64,"b"*64))
        server = SimpleNamespace(store=object(),accounts=object(),portal_probe_lock=Lock())
        in_admin = []
        @contextmanager
        def checked(store,accounts,token,*,publisher_id):
            self.assertEqual((store,accounts,token,publisher_id),(server.store,server.accounts,"admin",local))
            self.assertFalse(server.portal_probe_lock.locked())
            in_admin.append(True)
            try:
                yield account,publisher,group
            finally:
                in_admin.pop()

        def version_lookup(store,identity):
            self.assertEqual((store,identity),(server.store,account))
            self.assertTrue(server.portal_probe_lock.locked())
            self.assertEqual(in_admin,[])
            return scope

        with (patch.dict(os.environ,{"LTM_PRIVATE_PAIR_CANDIDATE":"1"}),
              patch("portal.haos_deployment.isolated_owned_login_image",return_value=True),
              patch("haos_publisher_approvals.DesktopPublisherApprovals",
                    return_value=SimpleNamespace(checked_card_target=checked)),
              patch("portal.haos_peer_transport.read_verified_owned_desktop_scope",side_effect=version_lookup)):
            tx.bind_owned_card_scope_export(server,object())
            exported = server.isolated_owned_card_scope("admin",{"publisher_id":local})
            self.assertEqual(exported["account_id"],account)
            self.assertEqual(exported["binding"]["portal_pin"],scope.binding.portal_pin)
            self.assertNotIn("token",exported)
            with self.assertRaises(AccessDenied):
                server.isolated_owned_card_scope("admin",{"publisher_id":local,"account":account})
