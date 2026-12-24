"""Fresh cards cannot overwrite or silently authorize an existing fixture."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding
from scripts.ltm2_fictional_desktop_store import open_fixture
from scripts.ltm2_owned_card_fixture import prepare_desktop_card_store, prepare_portal_card_store


class OwnedCardFixtureTests(unittest.TestCase):
    def test_exact_fictional_account_without_reservation_or_receipt(self):
        desk, portal, epoch, account, publisher, group, first, second = (str(uuid4()) for _ in range(8))
        binding = Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0")
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                    VersionPointer("desktop",1,"c"*64),binding=binding)
        with TemporaryDirectory(prefix="ltm-haos-owned-card-") as folder:
            root = Path(folder) / "workspace"
            options = {"streams":(first,second),"receipt_key":b"r"*32}
            for denied in (replace(scope,enabled=False),replace(scope,epoch_id=str(uuid4()))):
                with self.assertRaises(AccessDenied):
                    prepare_desktop_card_store(root,scope=denied,**options)
                self.assertFalse(root.exists())
            state,card,person = prepare_desktop_card_store(root,scope=scope,**options)
            with self.assertRaises(FileExistsError):
                prepare_desktop_card_store(root,scope=scope,**options)
            with closing(open_fixture(root,contract_version="2.0.0")) as store:
                self.assertEqual(store._desktop_outbox.verify(),state)
                self.assertEqual((state["installation_id"],state["peer_id"],state["security_epoch_id"],
                                  state["stream_id"],state["stream_sequence"]),(desk,portal,epoch,first,0))
                row, = store.db.execute("SELECT * FROM d20_accounts")
                self.assertEqual(tuple(row),(person,publisher,account))
                self.assertEqual(store.get("cards",card)["name"],"TEST-D21-OWNED")
                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM d21_delivery").fetchone()[0],0)

            portal_root = Path(folder) / "portal"
            path = prepare_portal_card_store(portal_root,scope=scope)
            with self.assertRaises(FileExistsError):
                prepare_portal_card_store(portal_root,scope=scope)
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                self.assertEqual(db.execute("SELECT * FROM instance").fetchall(),[(portal,epoch,0)])
                self.assertEqual(db.execute("SELECT publisher_id,group_id FROM publishers").fetchall(),
                                 [(publisher,group)])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],0)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_existing_admin_writer_generates_the_separate_first_d66_revision(self):
        import json
        from desktop_directory import publish
        from profile_accounts import ProfileAccounts
        from portal.haos_owned_card_revision import first_card_authorization_revision

        desk, portal, epoch, account, publisher, group, first, second = (str(uuid4()) for _ in range(8))
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
            VersionPointer("desktop",1,"c"*64),binding=Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0"))
        with TemporaryDirectory(prefix="ltm-haos-owned-card-") as folder:
            root = Path(folder)/"workspace"
            prepare_desktop_card_store(root,scope=scope,streams=(first,second),receipt_key=b"r"*32)
            with closing(open_fixture(root,contract_version="2.0.0")) as store:
                accounts = ProfileAccounts(root)
                accounts.bootstrap("TEST-D66 Owned","Fictitious password 821!")
                token = accounts.login("TEST-D66 Owned","Fictitious password 821!","TEST-D66")
                publish(store,accounts,token,kind="authorization.snapshot",target_id=account)
                raw, = store.db.execute("SELECT body FROM d20_events WHERE sequence=1").fetchone()
                event = json.loads(raw)
                body = event["payload"]
                self.assertEqual(event["stream_sequence"],1)
                self.assertEqual((body["account_id"],body["publisher_id"],body["group_id"]),
                                 (account,publisher,group))
                self.assertEqual(body["auth_revision"],first_card_authorization_revision(scope.revision))
                self.assertTrue(body["enabled"])
                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM d21_delivery").fetchone()[0],0)

    def test_pairing_reuses_the_exact_signed_fixture_pins_without_adopting_login(self):
        from hashlib import sha256
        from ssl import PEM_cert_to_DER_cert

        from distrikt.app.peer_binding import sign_pairing_proof
        from portal.peer_pairing import sign_local_proof
        from scripts.ltm2_fictional_exporter_hello import _paired_registry
        from scripts.ltm2_owned_card_fixture import initialize_owned_card_account, pair_portal_card_store
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates

        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        with disposable_certificates(alternate_desktop=True) as creds, TemporaryDirectory(
                prefix="ltm-haos-owned-card-",dir="/tmp") as folder:
            def der(name):
                return PEM_cert_to_DER_cert(creds[name].read_text(encoding="ascii"))

            dc,pc = der("desktop_cert"),der("portal_cert")
            login_binding = Binding(desk,portal,epoch,sha256(dc).hexdigest(),
                                    sha256(pc).hexdigest(),"1.0.0")
            scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                          VersionPointer("desktop",1,"c"*64),binding=login_binding)
            path = prepare_portal_card_store(Path(folder)/"portal",scope=scope)
            def desktop_sign(challenge,code,binding):
                return sign_pairing_proof(key_file=creds["desktop_key"],challenge_id=challenge,
                    code=code,desktop_id=binding.desktop_id,portal_id=binding.portal_id,
                    epoch_id=binding.epoch_id,desktop_pin=binding.desktop_pin,
                    portal_pin=binding.portal_pin,contract_version=binding.contract_version)

            def portal_sign(challenge,code,binding):
                return sign_local_proof(creds["portal_key"],challenge,code,binding)

            inputs = dict(scope=scope,desktop_certificate=dc,portal_certificate=pc,
                          sign_desktop=desktop_sign,sign_portal=portal_sign)
            fresh = path.read_bytes()
            with self.assertRaises(AccessDenied):
                pair_portal_card_store(path,**(inputs|{"desktop_certificate":der("alternate_cert")}))
            self.assertEqual(path.read_bytes(),fresh)
            registry,binding,credential = pair_portal_card_store(path,**inputs)
            self.assertEqual(binding,replace(login_binding,contract_version="2.0.0"))
            _paired_registry(registry,binding,credential)
            with self.assertRaises(ValueError):
                pair_portal_card_store(path,**inputs)
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM d19_credentials").fetchone()[0],1)

            baseline = dict(registry=registry,binding=binding,credential=credential,scope=scope)
            checks = iter((scope,scope,replace(scope,enabled=False)))
            with self.assertRaises(AccessDenied):
                initialize_owned_card_account(path,**baseline,read_current_scope=lambda:next(checks))
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],0)
            result = initialize_owned_card_account(path,**baseline,read_current_scope=lambda:scope)
            self.assertEqual((result.account_id,result.publisher_id,result.revision,
                              result.enabled,result.state),(account,publisher,1,False,"pending"))
            with self.assertRaises(AccessDenied):
                initialize_owned_card_account(path,**baseline,read_current_scope=lambda:scope)
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM b12_credentials").fetchone()[0],0)

    def test_export_of_first_account_uses_live_pair_and_exact_committed_event(self):
        import json
        from desktop_directory import publish
        from profile_accounts import ProfileAccounts
        from portal.card_assignments import _pack
        from scripts.ltm2_fictional_a05_exchange import (
            _check_first_owned_account_request, _first_owned_account_snapshot,
            capture_first_owned_account, first_owned_account_request,
        )
        from types import SimpleNamespace
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates
        from scripts.ltm2_v2_fictional_pair import pair_trial_link

        account,publisher,group,first,second = (str(uuid4()) for _ in range(5))
        with disposable_certificates() as cert, TemporaryDirectory(prefix="ltm-haos-owned-card-") as folder:
            tls_material = {k:cert[k] for k in ("peer_ca","desktop_cert","desktop_key","portal_cert","portal_key")}
            with pair_trial_link(**tls_material) as (_,_,binding,cred,desktop,_,client,_):
                scope = VerifiedDesktopScope(account,publisher,group,1,True,binding.portal_id,binding.epoch_id,
                    VersionPointer("desktop",1,"c"*64),binding=replace(binding,contract_version="1.0.0"))
                root = Path(folder)/"workspace"
                prepare_desktop_card_store(root,scope=scope,streams=(first,second),receipt_key=b"r"*32)
                with closing(open_fixture(root,contract_version="2.0.0")) as store:
                    accounts = ProfileAccounts(root)
                    accounts.bootstrap("TEST-D66 Owned","Fictitious password 821!")
                    token = accounts.login("TEST-D66 Owned","Fictitious password 821!","TEST-D66")
                    publish(store,accounts,token,kind="authorization.snapshot",target_id=account)
                    raw = capture_first_owned_account(store,desktop,client,cred,account_scope=scope)
                    snapshot,event = _first_owned_account_snapshot(raw,scope)
                    saved, = store.db.execute("SELECT body FROM d20_events WHERE sequence=1").fetchone()
                    self.assertEqual(event,json.loads(saved))
                    self.assertEqual(snapshot["state"],store._desktop_outbox.verify())
                    packet = json.loads(first_owned_account_request(
                        raw,account_scope=scope,binding=binding,portal_stream=second))
                    source = SimpleNamespace(snapshot=snapshot,portal_stream=second)
                    _check_first_owned_account_request(packet,source,event)
                    packet["body"]["max_events"] = 2
                    with self.assertRaises(AccessDenied):
                        _check_first_owned_account_request(packet,source,event)
                    with self.assertRaises(AccessDenied):
                        _first_owned_account_snapshot(raw,replace(scope,group_id=str(uuid4())))
                    snapshot["directory_admin"] = []
                    with self.assertRaises(AccessDenied):
                        _first_owned_account_snapshot(_pack(snapshot),scope)
