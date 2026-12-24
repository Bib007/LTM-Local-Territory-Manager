"""Normal empty Portal admits one real D66 commit on the paired card transport."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import os
import sqlite3
from ssl import PEM_cert_to_DER_cert
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from desktop_directory import publish
from profile_accounts import ProfileAccounts
from distrikt.app.assignment_sync import capture_synthetic_snapshot
from portal import haos_pair_setup
from portal.access_policy import AccessDenied
from portal.assignment_inbox import _read_guard
from portal.haos_card_activation import initialize_portal_card_baseline
from portal.beta_data_version import BetaDataVersion
from portal.card_assignments import _pack
from portal.haos_card_account_intake import _account_source, _receive_first_card_account
from portal.haos_card_delivery_transport import _receive_first_account_frames, send_first_account_frames
from portal.haos_card_startup import _ACCOUNT, _REQUEST
from portal.haos_card_provision import _portal_base, _slot_metadata, _write_slot
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.haos_peer_transport import VerifiedDesktopScope, _read
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding, sign_local_proof
from portal.storage import DB_NAME
from distrikt.app.peer_binding import sign_pairing_proof
from scripts.ltm2_fictional_a05_exchange import first_owned_account_request
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_fictional_pair_marker import open_pair_marker, negotiate_congregation_card_marker
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import pair_fresh_fixture_registry, paired_fixture_link


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires independent workerd witness")
class CardAccountIntakeTests(unittest.TestCase):
    def test_witnessed_first_account_applies_to_the_empty_journal_once(self):
        with TemporaryDirectory() as work, TemporaryDirectory() as witness, disposable_certificates() as certs:
            root = Path(work)
            desk_root, portal_root = root/"desk",root/"portal"
            journal = portal_root/"card-journal"
            workspace = desk_root/"workspace"
            for folder in (desk_root,portal_root,journal):
                folder.mkdir(mode=0o700)
            origin = "https://witness.example.test"
            material = {key:certs[key] for key in ("peer_ca","desktop_cert","desktop_key","portal_cert","portal_key")}
            dc,pc = (PEM_cert_to_DER_cert(certs[role+"_cert"].read_text()) for role in ("desktop","portal"))
            binding = Binding(*(str(uuid4()) for _ in range(3)),sha256(dc).hexdigest(),
                              sha256(pc).hexdigest(),"2.0.0").checked()
            target, guard = journal/DB_NAME,journal/".d21-guard.json"
            _portal_base(journal,binding)

            def sign_desktop(challenge,code,b):
                return sign_pairing_proof(key_file=certs["desktop_key"],challenge_id=challenge,code=code,
                    desktop_id=b.desktop_id,portal_id=b.portal_id,epoch_id=b.epoch_id,
                    desktop_pin=b.desktop_pin,portal_pin=b.portal_pin,contract_version=b.contract_version)

            normal,cred = pair_fresh_fixture_registry(target,binding,desktop_certificate=dc,portal_certificate=pc,
                sign_desktop=sign_desktop,sign_portal=lambda c,v,b:sign_local_proof(certs["portal_key"],c,v,b))
            with paired_fixture_link(binding,cred,**material) as (desktop,tls,client,server):
                account,publisher,group,ds,ps = (str(uuid4()) for _ in range(5))
                scope = VerifiedDesktopScope(account,publisher,group,1,True,binding.portal_id,binding.epoch_id,
                    VersionPointer("desktop",1,"c"*64),binding=replace(binding,contract_version="1.0.0"))
                key = b"w"*32
                _write_slot(journal,_slot_metadata("portal",binding,ds,ps,key))
                for role,folder,token in (("desktop",desk_root,"d"),("portal",portal_root,"p")):
                    HAOSDeployment(binding.desktop_id,role,BETA_ORIGIN,origin).write_new(folder)
                    secret = folder/"beta-card-data-version.json"
                    secret.write_bytes(_pack({"origin":origin,"role":role,"token":token*43}))
                    secret.chmod(0o600)
                with patch.object(haos_pair_setup,"PORTAL",portal_root):
                    initialize_portal_card_baseline(server,tls=tls,registry=normal,binding=binding,
                                                    credential_id=cred,receipt_key=key)
                with closing(Store(workspace)) as store:
                    person = store.mutate("publisher.save",{"name":"TEST-Fictional publisher","group":"Example"})["id"]
                    provision(store,[],identity=(*binding.identity()[:3],ds),
                        account_mappings={person:(publisher,account)},delivery=(ps,sha256(key).hexdigest()),
                        targeted=True,inbound=True,reconciliation=True,contract_version="2.0.0",
                        directory_groups=((group,"Example",365),))
                with open_pair_marker(witness,independent_of=(root,)) as marker,                         closing(open_fixture(workspace,contract_version="2.0.0",
                            fixture_marker=None)) as store:
                    marker.provision(store._desktop_outbox.verify(),_read_guard(guard))
                    store._desktop_outbox._fixture_marker = marker.participant("desktop")
                    credentials = ProfileAccounts(store.root)
                    credentials.bootstrap("Example admin","Example-test-Only-27!")
                    operator = credentials.login("Example admin","Example-test-Only-27!","test")
                    publish(store,credentials,operator,kind="authorization.snapshot",target_id=account)
                    evidence = _pack(capture_synthetic_snapshot(store,desktop,client,cred))
                    request = first_owned_account_request(evidence,account_scope=scope,binding=binding,portal_stream=ps)
                    snapshot,event,recipient = _account_source(evidence,binding)
                    with self.assertRaises(AccessDenied):
                        _account_source(_pack({**snapshot,"cards":[["unexpected"]]}),binding)
                    args = dict(registry=normal,binding=binding,credential_id=cred,tls=tls,
                                connection=server,witness_key=key)

                    def examine():
                        with closing(sqlite3.connect(target)) as db:
                            return tuple(db.execute(query).fetchall() for query in (
                                "SELECT account_id,publisher_id,auth_revision,enabled FROM accounts",
                                "SELECT publisher_id,group_id FROM publishers",
                                "SELECT count(*) FROM b12_credentials",
                                "SELECT watermark,revision FROM d21_state"))

                    checked = []

                    def authorize():
                        self.assertEqual(desktop.authorize_transport(client,cred).identity()[:4],binding.identity())
                        return binding

                    def sender(deadline):
                        def compare():
                            return negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                deadline=deadline,local_journal=store._desktop_outbox.verify)
                        return send_first_account_frames(client,evidence=evidence,request=request,
                            compare_versions=compare,authorize=authorize,deadline=deadline)

                    @contextmanager
                    def pin_for(receiver):
                        self.assertEqual(receiver,recipient)
                        yield SimpleNamespace(current=lambda:scope,before_receipt=lambda:checked.append(receiver))

                    with patch.object(haos_pair_setup,"DESKTOP",desk_root),                             patch.object(haos_pair_setup,"PORTAL",portal_root),                             patch.object(BetaDataVersion,"__call__",lambda _,packet:marker._send(packet)),                             ThreadPoolExecutor(max_workers=1) as pool:
                        before = examine()
                        self.assertEqual(before,([],[],[(0,)],[(0,1)]))
                        with self.assertRaises(AccessDenied):
                            _receive_first_card_account(request,snapshot,event,recipient,
                                SimpleNamespace(current=lambda:replace(scope,group_id=str(uuid4()))),
                                **args,deadline=monotonic()+5)
                        self.assertEqual(examine(),before)
                        receipts = []
                        for _ in range(2):
                            end = monotonic()+5
                            waiting = pool.submit(sender,end)
                            self.assertEqual(_read(server,len(_REQUEST),end),_ACCOUNT)
                            delargs = {k:v for k,v in args.items() if k != "connection"}
                            _receive_first_account_frames(server,pin_scope=pin_for,**delargs,deadline=end)
                            receipts.append(waiting.result(timeout=5))
                        self.assertEqual(checked,[recipient,recipient])
                        self.assertEqual(receipts[0],receipts[1])
                        self.assertEqual(examine(), ([(account,publisher,2,1)],[(publisher,group)],[(0,)],[(1,2)]))
