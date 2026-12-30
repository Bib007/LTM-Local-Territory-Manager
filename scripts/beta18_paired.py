"""Local paired journals over TLS, with an independent fixture witness.

The account scopes are fictional and supplied by the test. This is not a
Supervisor installation or a test of login/passkey enrollment.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import os
import json
import sqlite3
from ssl import PEM_cert_to_DER_cert
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from desktop_outbox import OutboxQuarantined, delivery_high
from haos_card_account_sender import _request_for_committed_account, _send_sealed_account
from profile_accounts import ProfileAccounts
from haos_card_authorization import stage_normal_first_card_account
from haos_publisher_selection import select_publisher
from haos_publisher_approvals import DesktopPublisherApprovals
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
from portal.haos_card_provision import _desktop_base, _portal_base, _slot_metadata, _write_slot
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.haos_peer_transport import VerifiedDesktopScope, _read
from portal.haos_version_gate import HAOSVersionGate, VersionPointer
from portal.peer_pairing import Binding, sign_local_proof
from portal.storage import DB_NAME
from distrikt.app.peer_binding import sign_pairing_proof
from scripts.ltm2_fictional_desktop_store import Store, open_fixture
from scripts.ltm2_fictional_pair_marker import open_pair_marker, negotiate_congregation_card_marker
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import pair_fresh_fixture_registry, paired_fixture_link


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires independent workerd witness")
class PairedCommonCardTest(unittest.TestCase):

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_paired_offer_and_cross_group_enrollment(self):
        self._paired_history(addressed=False)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_active_portal_only_loan_is_acknowledged_before_common_offer(self):
        self._paired_history(addressed=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_lost_first_receipt_resumes_to_one_common_loan(self):
        self._paired_history(addressed=False, check_pending_preview=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_direct_publication_reaches_common_list_and_only_one_borrower(self):
        self._paired_history(addressed=False,check_pending_preview=True,direct_publication=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_existing_v26_pair_upgrades_and_claims_common_card(self):
        self._paired_history(addressed=False, direct_publication=True, legacy_schema=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_existing_v26_pair_keeps_earlier_addressed_loan(self):
        self._paired_history(addressed=True, legacy_schema=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_exact_common_preview_with_existing_pending_account(self):
        self._paired_history(addressed=False, check_pending_preview=True, direct_publication=True,
                             test_common_callback=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1","LTM_CHECK_EXPIRED_STARTER":"1"})
    def test_expired_acknowledged_opening_account(self):
        self._paired_history(addressed=False,direct_publication=True,check_expired_personal=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_opening_recovery_requires_matching_card_free_receipts(self):
        self._paired_history(addressed=False,direct_publication=True,check_checkpoint=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1"})
    def test_opening_renewal_requires_fresh_exact_approved_account(self):
        self._paired_history(addressed=False,direct_publication=True,check_fresh_renewal=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1","LTM_CHECK_EXPIRED_STARTER":"1"})
    def test_renewal_appends_once_without_rewriting_original_receipt(self):
        self._paired_history(addressed=False,direct_publication=True,check_fresh_renewal=True,stage_renewal=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1","LTM_CHECK_EXPIRED_STARTER":"1"})
    def test_expired_history_admits_only_reviewed_alternate_common_sponsor(self):
        self._paired_history(addressed=False,direct_publication=True,check_fresh_renewal=True,
                             stage_renewal=True,alternate_common_sponsor=True)

    @patch.dict(os.environ,{"LTM_CONGREGATION_CARD_REHEARSAL":"1","LTM_CHECK_EXPIRED_STARTER":"1"})
    def test_operator_common_publication_recovers_approved_alternate_after_341(self):
        self._paired_history(addressed=False,direct_publication=True,check_fresh_renewal=True,
                             stage_renewal=True,alternate_common_sponsor=True,common_callback_replacement=True)

    def _paired_history(self, *, addressed, check_pending_preview=False, direct_publication=False,
                        legacy_schema=False, test_common_callback=False, check_expired_personal=False,
                        check_checkpoint=False, check_fresh_renewal=False, stage_renewal=False,
                        alternate_common_sponsor=False,common_callback_replacement=False):
        with (TemporaryDirectory() as work, TemporaryDirectory(dir="/tmp") as witness, disposable_certificates() as certs):
            root = Path(work)
            desk_root, portal_root = root/"desk",root/"portal"
            journal = portal_root/"card-journal"
            workspace = desk_root/"card-journal"/"workspace"
            for folder in (desk_root,portal_root,journal,workspace.parent,workspace):
                folder.mkdir(mode=0o700)
            origin = "https://witness.example.test"
            material = {key:certs[key] for key in ("peer_ca","desktop_cert","desktop_key","portal_cert","portal_key")}
            dc,pc = (PEM_cert_to_DER_cert(certs[role+"_cert"].read_text()) for role in ("desktop","portal"))
            pins = dict(desktop_pin=sha256(dc).hexdigest(),portal_pin=sha256(pc).hexdigest())
            binding = Binding(*(str(uuid4()) for _ in range(3)),contract_version="2.0.0",**pins).checked()
            target, guard = journal/DB_NAME,journal/".d21-guard.json"
            from contextlib import nullcontext
            from portal import haos_card_provision, storage
            def prepare_v26(db,data,**kwargs):
                return storage.initialize_fresh(db,data,target=26,**kwargs)

            # Use the real first 26 migration scripts and ordinary pairing
            # while preparing the synthetic slot. Never edit a sealed DB.
            with (patch.object(storage,"SCHEMA_VERSION",26) if legacy_schema else nullcontext()), (
                    patch.object(haos_card_provision,"initialize_fresh",prepare_v26)
                    if legacy_schema else nullcontext()):
                _portal_base(journal,binding)

            def sign_desktop(challenge,code,b):
                return sign_pairing_proof(key_file=certs["desktop_key"],challenge_id=challenge,code=code,
                    desktop_id=b.desktop_id,portal_id=b.portal_id,epoch_id=b.epoch_id,
                    desktop_pin=b.desktop_pin,portal_pin=b.portal_pin,contract_version=b.contract_version)

            with patch.object(storage,"SCHEMA_VERSION",26) if legacy_schema else nullcontext():
                normal,cred = pair_fresh_fixture_registry(target,binding,desktop_certificate=dc,portal_certificate=pc,
                    sign_desktop=sign_desktop,sign_portal=lambda c,v,b:sign_local_proof(certs["portal_key"],c,v,b))
            with paired_fixture_link(binding,cred,**material) as (desktop,tls,client,server):
                ds,ps = (str(uuid4()) for _ in range(2))
                key = b"w"*32
                _write_slot(journal,_slot_metadata("portal",binding,ds,ps,key))
                _write_slot(workspace.parent,_slot_metadata("desktop",binding,ds,ps,key))
                for role,folder,token in (("desktop",desk_root,"d"),("portal",portal_root,"p")):
                    HAOSDeployment(binding.desktop_id,role,BETA_ORIGIN,origin).write_new(folder)
                    secret = folder/"beta-card-data-version.json"
                    secret.write_bytes(_pack({"origin":origin,"role":role,"token":token*43}))
                    secret.chmod(0o600)
                with patch.object(haos_pair_setup,"PORTAL",portal_root):
                    initialize_portal_card_baseline(server,tls=tls,registry=normal,binding=binding,
                                                    credential_id=cred,receipt_key=key)
                _desktop_base(workspace,binding,ds,ps,key)
                source = desk_root.parent/"ltm-2.0-beta-fictional"/"workspace"
                settings = HAOSDeployment.load(desk_root,role="desktop")
                pointer = VersionPointer("portal",1,"a"*64)
                gate = HAOSVersionGate(settings,BetaDataVersion(origin,"desktop","v"*43))
                journal_writer = DesktopPublisherApprovals(desk_root)
                journal_writer.initialize()

                with (open_pair_marker(witness,independent_of=(root,)) as marker,
                      closing(open_fixture(workspace,contract_version="2.0.0")) as store,
                      closing(Store(source)) as profile):
                    marker.provision(store._desktop_outbox.verify(),_read_guard(guard))
                    def witness_rpc(adapter,packet):
                        return True if adapter.channel == "account" else marker._send(packet)
                    store._desktop_outbox._fixture_marker = marker.participant("desktop")
                    credentials = ProfileAccounts(profile.root)
                    credentials.bootstrap("Example admin","Example-test-Only-27!")
                    operator = credentials.login("Example admin","Example-test-Only-27!","test")
                    with profile.transaction():
                        prefs = dict(profile.get("settings","config"),portal_opt_in=True,portal_browser_origin=BETA_ORIGIN)
                        profile.put("settings",prefs)
                    person = profile.mutate("publisher.save",{"name":"Fictional publisher","group":"Example"})["id"]
                    store._haos_card_exchange = (client,desktop,cred,lambda:binding,None,None)
                    with (patch.object(haos_pair_setup,"DESKTOP",desk_root),
                          patch.object(BetaDataVersion,"__call__",autospec=True,side_effect=witness_rpc)):
                        expected = select_publisher(profile,credentials,operator,settings,{"publisher_id":person})
                        stop = monotonic()+5
                        approval = journal_writer.approve_guarded(profile,credentials,operator,expected=expected,
                            gate=gate,read_portal=lambda:pointer,deadline=stop)
                        with self.assertRaises(AccessDenied):
                            stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                publisher_id=person,gate=gate,portal_pointer=pointer,deadline=stop)
                        journal_writer.record_portal_access(profile,credentials,operator,expected=expected,
                            enable=True,gate=gate,read_portal=lambda:pointer,deadline=stop)
                        from haos_card_authorization import _InitialCardAccount
                        from datetime import timedelta as short_lease_delta
                        from desktop_directory import _time as short_lease_time

                        normal_payload=_InitialCardAccount.payload
                        def short_payload(acc):
                            return dict(normal_payload(acc),expires_at=short_lease_time(acc.issued+short_lease_delta(seconds=10)))
                        with (patch.object(_InitialCardAccount,"payload",short_payload)
                              if alternate_common_sponsor else nullcontext()):
                            self.assertEqual(stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                publisher_id=person,gate=gate,portal_pointer=pointer,deadline=stop),"awaiting_account_receipt")
                    account,publisher,group = approval.account_id,approval.publisher_id,approval.group_id
                    scope = VerifiedDesktopScope(account,publisher,group,1,True,binding.portal_id,binding.epoch_id,
                        VersionPointer("desktop",1,"c"*64),binding=replace(binding,contract_version="1.0.0"))
                    evidence = _pack(capture_synthetic_snapshot(store,desktop,client,cred))
                    snapshot,event,recipient = _account_source(evidence,binding)
                    request = _request_for_committed_account(snapshot,event,ps)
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

                    compares = []

                    def sender(deadline, adopt):
                        def compare():
                            observation = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                deadline=deadline,local_journal=store._desktop_outbox.verify)
                            store._desktop_outbox._fixture_marker = observation.participant("desktop")
                            compares.append(observation)
                            return observation

                        if adopt:
                            client.sendall(_ACCOUNT)
                            compare()
                            return _send_sealed_account(store,peers=desktop,connection=client,credential_id=cred,
                                authorize=authorize,compare_versions=compare,witness_key=key,deadline=deadline)
                        return send_first_account_frames(client,evidence=evidence,request=request,
                            compare_versions=compare,authorize=authorize,deadline=deadline)

                    @contextmanager
                    def pin_for(receiver):
                        self.assertEqual(receiver,recipient)
                        yield SimpleNamespace(current=lambda:scope,before_receipt=lambda:checked.append(receiver))

                    with (patch.object(haos_pair_setup,"DESKTOP",desk_root),
                          patch.object(haos_pair_setup,"PORTAL",portal_root),
                          patch.object(BetaDataVersion,"__call__",autospec=True,side_effect=witness_rpc),
                          ThreadPoolExecutor(max_workers=1) as pool):
                        before = examine()
                        self.assertEqual(before,([],[],[(0,)],[(0,1)]))
                        with self.assertRaises(AccessDenied):
                            _receive_first_card_account(request,snapshot,event,recipient,
                                SimpleNamespace(current=lambda:replace(scope,group_id=str(uuid4()))),
                                **args,deadline=monotonic()+5)
                        self.assertEqual(examine(),before)
                        def probe_pending_receipt():
                            from distrikt.app.haos_congregation_card_sender import (
                                check_congregation_first_offer_pair,choose_congregation_publication_member,CommonPublicationAnchorUnavailable)
                            from distrikt.app.desktop_outbox import OutboxQuarantined as ProbeRejected
                            from portal.haos_card_startup import _CardCheck

                            before = examine()
                            self.assertEqual(delivery_high(store.db),0)
                            self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],1)
                            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM d20_cards").fetchone()[0],0)
                            self.assertFalse((desk_root/"paper-handoff.json").exists())
                            receipt_key = portal_root/"card-startup-receipt.key"
                            receipt_key.write_bytes(key)
                            receipt_key.chmod(0o600)
                            portal_handler = _CardCheck.__new__(_CardCheck)
                            portal_handler.server = SimpleNamespace(tls=tls,registry=normal,pair=lambda:(binding,cred),
                                runtime=object(),_fictional_congregation_card_rehearsal=True)

                            def run_exchange(action, *, deadline):
                                end = min(deadline, monotonic()+6)
                                @contextmanager
                                def open_fixture_link(connection, *, peers, credential_id, deadline):
                                    self.assertIs(connection,client)
                                    self.assertIs(peers,desktop)
                                    self.assertEqual(credential_id,cred)
                                    current = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                        deadline=deadline,local_journal=store._desktop_outbox.verify)
                                    store._desktop_outbox._fixture_marker=current.participant("desktop")
                                    store._haos_card_exchange=(client,desktop,cred,authorize,None,current)
                                    yield store
                                with patch("distrikt.app.haos_card_workspace._open_haos_desktop_card_store",
                                           side_effect=open_fixture_link):
                                    future = pool.submit(action,client,peers=desktop,
                                        credential_id=cred,witness_key=key,deadline=end)
                                    try:
                                        portal_handler._handle_authenticated_link(server,binding,cred)
                                    except TimeoutError:
                                        if future.done(): future.result()
                                        raise
                                    return future.result(timeout=6)

                            def check(candidate, *, choose=False):
                                from functools import partial
                                action = choose_congregation_publication_member if choose else check_congregation_first_offer_pair
                                options = {"approved":candidate,"appending":False} if choose else {"reviewed_actor":candidate}
                                return run_exchange(partial(action,**options),deadline=monotonic()+6)

                            with self.assertRaises(ProbeRejected):
                                check((str(uuid4()),publisher,group,authorize))
                            self.assertEqual(check((account,publisher,group,authorize)),"account_receipt_pending")
                            if direct_publication:
                                self.assertEqual(check((str(uuid4()),person),choose=True),person)
                                with self.assertRaises(CommonPublicationAnchorUnavailable):
                                    check((str(uuid4()),),choose=True)
                            if test_common_callback:
                                from threading import RLock
                                from haos_normal_desktop_issue import bind_fictional_card_issue
                                card = profile.mutate("card.save",{"number":"701","name":"Beta territory"})["id"]
                                with profile.transaction():
                                    row = profile.require("cards",card)
                                    profile.put("cards",dict(row,geo_polygon=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]))
                                key_path = desk_root/"card-startup-receipt.key"
                                key_path.write_bytes(key)
                                key_path.chmod(0o600)
                                callback_server = SimpleNamespace(store=profile,accounts=credentials,portal_probe_lock=RLock())
                                payload = {"card_id":card,"publish_common":True}
                                with (patch.object(HAOSVersionGate,"load",return_value=gate),
                                      patch("portal.haos_peer_transport.read_verified_portal_pointer",return_value=pointer),
                                      patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange",
                                            side_effect=run_exchange)):
                                    bind_fictional_card_issue(callback_server,desk_root,common_rehearsal=True)
                                    before_state = store._desktop_outbox.verify()
                                    with profile.transaction():
                                        original_person = profile.require("publishers",person)
                                        profile.put("publishers",dict(original_person,group="Different fictional group"))
                                    with self.assertRaisesRegex(ValueError,"Ingen eksisterende Portal-adgang"):
                                        callback_server.haos_card_offer_preview(operator,payload)
                                    self.assertEqual(store._desktop_outbox.verify(),before_state)
                                    self.assertFalse((desk_root/"paper-handoff.json").exists())
                                    with profile.transaction():
                                        profile.put("publishers",original_person)
                                    preview = callback_server.haos_card_offer_preview(operator,payload)
                                self.assertEqual(preview["audience"],"congregation")
                                self.assertEqual(preview["card"],"701")
                                self.assertTrue(preview["confirmation"])
                            self.assertEqual(examine(),before)
                            self.assertEqual(delivery_high(store.db),0)
                            self.assertFalse((desk_root/"paper-handoff.json").exists())

                        first_receipt = None
                        for adopt in (False,True):
                            end = monotonic()+5
                            waiting = pool.submit(sender,end,adopt)
                            self.assertEqual(_read(server,len(_REQUEST),end),_ACCOUNT)
                            delargs = {k:v for k,v in args.items() if k != "connection"}
                            if adopt:
                                from portal.haos_card_journal import _negotiate_portal_card_journal
                                _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                                            credential_id=cred,tls=tls,deadline=end)
                            _receive_first_account_frames(server,pin_scope=pin_for,**delargs,deadline=end)
                            result = waiting.result(timeout=5)
                            if not adopt:
                                first_receipt = result[1]["proof"]["ack"]
                                self.assertEqual(delivery_high(store.db),0)
                                if check_pending_preview:
                                    probe_pending_receipt()
                            else:
                                self.assertEqual(result,first_receipt)
                                self.assertEqual(delivery_high(store.db),1)
                        self.assertEqual(checked,[recipient,recipient])
                        self.assertEqual(len(compares),5)
                        self.assertEqual(examine(), ([(account,publisher,2,1)],[(publisher,group)],[(0,)],[(1,2)]))

                        if check_checkpoint:
                            from portal.card_assignments import _time
                            from portal.haos_opening_account_recovery import (
                                desktop_opening_checkpoint,verify_portal_opening_checkpoint)
                            state=store._desktop_outbox.verify()
                            prior=(target.read_bytes(),guard.read_bytes(),examine())
                            with self.assertRaises(AccessDenied):
                                desktop_opening_checkpoint(store.db,state,now=_time(event["payload"]["issued_at"]))
                            proof=desktop_opening_checkpoint(store.db,state,now=_time(event["payload"]["expires_at"]))
                            with closing(sqlite3.connect(target)) as db:
                                self.assertTrue(verify_portal_opening_checkpoint(db,proof))
                                for field,value in (("commit_id",str(uuid4())),("event_digest","0"*64),
                                                  ("desktop_stream",str(uuid4()))):
                                    with self.assertRaises(AccessDenied):
                                        verify_portal_opening_checkpoint(db,replace(proof,**{field:value}))
                            self.assertEqual((target.read_bytes(),guard.read_bytes(),examine()),prior)
                            self.assertEqual(store._desktop_outbox.verify(),state)
                            self.assertFalse((desk_root/"paper-handoff.json").exists())

                        if legacy_schema:
                            from portal.haos_card_startup import _CardCheck
                            from portal.haos_congregation_card_transport import CONGREGATION_CAPABILITY
                            from contextlib import redirect_stdout
                            import io

                            with closing(sqlite3.connect(target)) as db:
                                self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(26,))
                                self.assertEqual(db.execute("SELECT watermark FROM d21_state").fetchone(),(1,))
                            receipt_key = portal_root/"card-startup-receipt.key"
                            receipt_key.write_bytes(key)
                            receipt_key.chmod(0o600)
                            portal_handler = _CardCheck.__new__(_CardCheck)
                            portal_handler.server = SimpleNamespace(tls=tls,registry=normal,pair=lambda:(binding,cred),
                                runtime=object(),_fictional_congregation_card_rehearsal=True)
                            end = monotonic()+6
                            before = target.read_bytes(),guard.read_bytes(),examine()
                            def probe():
                                client.sendall(CONGREGATION_CAPABILITY)
                                negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                    deadline=end,local_journal=store._desktop_outbox.verify)
                                return _read(client,1,end)
                            log = io.StringIO()
                            future=pool.submit(probe)
                            with redirect_stdout(log):
                                portal_handler._handle_authenticated_link(server,binding,cred)
                            self.assertEqual(future.result(timeout=6),b"2")
                            self.assertNotIn("LTM-CARD-326",log.getvalue())
                            self.assertEqual((target.read_bytes(),guard.read_bytes(),examine()),before)
                            self.assertFalse((desk_root/"paper-handoff.json").exists())
                            self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],1)

                        # This prefix is the existing beta 12 first-account flow.
                        # Age its real acknowledged receipt, not the live scope,
                        # before trying the new common offer.
                        if not addressed and os.environ.get("LTM_CHECK_EXPIRED_STARTER") == "1":
                            from datetime import datetime, timezone
                            from time import sleep
                            expiry = datetime.fromisoformat(event["payload"]["expires_at"].replace("Z","+00:00"))
                            sleep(max(0,(expiry-datetime.now(timezone.utc)).total_seconds())+.1)
                            self.assertLess(expiry,datetime.now(timezone.utc))
                        if check_expired_personal:
                            from haos_card_authorization import ExpiredFirstCardApproval
                            from contextlib import redirect_stdout
                            from io import StringIO

                            # Existing acknowledgement on both ends; a newer approval in
                            # the normal directory is not a newer card-journal event.
                            before = store._desktop_outbox.verify()
                            portal_before = (target.read_bytes(),guard.read_bytes(),examine())
                            self.assertEqual((before["guard_revision"],before["commit_watermark"],
                                              before["stream_sequence"],delivery_high(store.db)),(3,2,1,1))
                            out = StringIO()
                            with redirect_stdout(out), self.assertRaises(ExpiredFirstCardApproval):
                                stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                    publisher_id=person,gate=gate,portal_pointer=pointer,deadline=monotonic()+5)
                            self.assertIn("LTM-CARD-313",out.getvalue())
                            self.assertEqual(store._desktop_outbox.verify(),before)
                            self.assertEqual((target.read_bytes(),guard.read_bytes(),examine()),portal_before)
                            self.assertFalse((desk_root/"paper-handoff.json").exists())
                        with closing(sqlite3.connect(target)) as db:
                            before_grant = db.execute("SELECT * FROM d66_authorization_windows").fetchall()

                        from haos_card_offer import inspect_card_offer
                        from haos_normal_desktop_issue import freeze_fictional_desktop_card

                        card = profile.mutate("card.save",{"number":"700","name":"Beta territory"})["id"]
                        with profile.transaction():
                            original = profile.require("cards",card)
                            profile.put("cards",dict(original,geo_polygon=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]))
                        with profile.transaction():
                            config = profile.require("settings","config")
                            profile.put("settings",dict(config,haos_portal_card_plan=[] if direct_publication else [card]))
                        expected_offer = inspect_card_offer(profile,credentials,journal_writer,operator,
                                                             card_id=card,publisher_id=person)
                        if check_fresh_renewal:
                            from portal.card_assignments import _time
                            from haos_opening_renewal_review import review_opening_renewal
                            from portal.haos_opening_account_recovery import verify_live_opening_renewal

                            # Move only the read-only review clock past expiry. The actual
                            # two durable ledgers and their receipt are the paired fixture.
                            before=store._desktop_outbox.verify()
                            prior=(target.read_bytes(),guard.read_bytes(),examine())
                            with patch("haos_opening_renewal_review.datetime") as review_clock:
                                review_clock.now.return_value=_time(event["payload"]["expires_at"])
                                with review_opening_renewal(store,profile,credentials,journal_writer,operator,
                                        expected=expected_offer,publisher_id=person,audience="personal",
                                        gate=gate,portal_pointer=pointer,deadline=monotonic()+6) as reviewed:
                                    live=replace(scope,revision=reviewed.account_revision)
                                    opening_prior=reviewed.prior
                                    with closing(sqlite3.connect(target)) as db:
                                        self.assertTrue(verify_live_opening_renewal(db,reviewed,binding=binding,
                                            read_live_scope=lambda:live,deadline=monotonic()+4))
                                        for invalid in (replace(live,enabled=False),replace(live,role="group_overseer"),
                                                        replace(live,account_id=str(uuid4())),replace(live,revision=live.revision+1)):
                                            with self.assertRaises(AccessDenied):
                                                verify_live_opening_renewal(db,reviewed,binding=binding,
                                                    read_live_scope=lambda:invalid,deadline=monotonic()+4)
                                        with self.assertRaises(AccessDenied):
                                            verify_live_opening_renewal(db,reviewed,binding=binding,
                                                read_live_scope=lambda:live,deadline=monotonic()-1)
                            from haos_opening_renewal_review import exchange_opening_renewal_review
                            from portal.haos_opening_renewal_receipt import receive_paired_opening_review

                            sponsor=person
                            sponsor_offer=expected_offer
                            sponsor_identity=(account,publisher,group)
                            if alternate_common_sponsor:
                                sponsor=profile.mutate("publisher.save",
                                    {"name":"Independent fictional publisher","group":"Other group"})["id"]
                                selected=select_publisher(profile,credentials,operator,settings,{"publisher_id":sponsor})
                                stop=monotonic()+7
                                grant=journal_writer.approve_guarded(profile,credentials,operator,expected=selected,
                                    gate=gate,read_portal=lambda:pointer,deadline=stop)
                                journal_writer.record_portal_access(profile,credentials,operator,expected=selected,
                                    enable=True,gate=gate,read_portal=lambda:pointer,deadline=stop)
                                sponsor_offer=inspect_card_offer(profile,credentials,journal_writer,operator,
                                    card_id=card,publisher_id=sponsor)
                                sponsor_identity=(grant.account_id,grant.publisher_id,grant.group_id)
                                live=replace(live,account_id=grant.account_id,publisher_id=grant.publisher_id,
                                             group_id=grant.group_id,revision=1)
                            if common_callback_replacement:
                                from threading import RLock
                                from haos_normal_desktop_issue import bind_fictional_card_issue
                                from portal.haos_card_startup import _CardCheck
                                from contextlib import redirect_stdout
                                from io import StringIO

                                former=select_publisher(profile,credentials,operator,settings,{"publisher_id":person})
                                journal_writer.record_portal_access(profile,credentials,operator,expected=former,
                                    enable=False,gate=gate,read_portal=lambda:pointer,deadline=monotonic()+7)
                                self.assertEqual(journal_writer.approved_common_card_members(profile,credentials,operator),(sponsor,))
                                for path in (desk_root/"card-startup-receipt.key",portal_root/"card-startup-receipt.key"):
                                    path.write_bytes(key)
                                    path.chmod(0o600)
                                handler=_CardCheck.__new__(_CardCheck)
                                handler.server=SimpleNamespace(tls=tls,registry=normal,pair=lambda:(binding,cred),
                                    runtime=object(),_fictional_congregation_card_rehearsal=True)
                                runtime=SimpleNamespace(store=profile,accounts=credentials,portal_probe_lock=RLock())

                                def run_operator_exchange(action,*,deadline):
                                    end=min(deadline,monotonic()+9)
                                    def compare():
                                        checked=negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                            deadline=end,local_journal=store._desktop_outbox.verify)
                                        store._desktop_outbox._fixture_marker=checked.participant("desktop")
                                        store._desktop_outbox._haos_card_marker_observation=(
                                            checked,store._desktop_outbox._fixture_marker)
                                        return checked
                                    @contextmanager
                                    def opened(connection, *, peers, credential_id,deadline):
                                        self.assertIs(connection,client)
                                        self.assertIs(peers,desktop)
                                        self.assertEqual(credential_id,cred)
                                        initial=compare()
                                        store._haos_card_exchange=(client,desktop,cred,authorize,compare,initial)
                                        yield store
                                    with patch("distrikt.app.haos_card_workspace._open_haos_desktop_card_store",
                                               side_effect=opened):
                                        pending=pool.submit(action,client,peers=desktop,credential_id=cred,
                                                            witness_key=key,deadline=end)
                                        try:
                                            handler._handle_authenticated_link(server,binding,cred)
                                        except TimeoutError:
                                            if pending.done():
                                                pending.result()
                                            raise
                                        return pending.result(timeout=9)

                                def pin_alt(runtime,subject,**kw):
                                    self.assertEqual((subject.account_id,subject.publisher_id,subject.group_id),sponsor_identity)
                                    return nullcontext(SimpleNamespace(current=lambda:live,before_receipt=authorize))
                                log=StringIO()
                                with (patch.dict(os.environ,{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}),
                                      patch.object(HAOSVersionGate,"load",return_value=gate),
                                      patch("portal.haos_peer_transport.read_verified_portal_pointer",return_value=pointer),
                                      patch("portal.haos_card_scope.pin_card_account_scope",side_effect=pin_alt),
                                      patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange",
                                            side_effect=run_operator_exchange),
                                      redirect_stdout(log)):
                                    bind_fictional_card_issue(runtime,desk_root,common_rehearsal=True)
                                    preview=runtime.haos_card_offer_preview(operator,{"card_id":card,"publish_common":True})
                                    self.assertEqual(preview["audience"],"congregation")
                                    self.assertFalse((desk_root/"paper-handoff.json").exists())
                                    result=runtime.haos_card_offer_issue(operator,
                                        {"confirmation":preview["confirmation"],"paper_removed":True})
                                self.assertIn("LTM-CARD-341",log.getvalue())
                                self.assertEqual(result["status"],"received",log.getvalue())
                                self.assertEqual(delivery_high(store.db),5)
                                self.assertEqual(profile._haos_portal_publication_state(),(card,"congregation"))
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertEqual(db.execute("SELECT COUNT(*) FROM d21_congregation_offers").fetchone(),(1,))
                                    self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_reservation_recipients").fetchone(),(0,))
                                return
                            audiences=(("congregation","personal") if stage_renewal and not alternate_common_sponsor
                                       else ("personal","congregation"))
                            for reviewed_audience in audiences:
                                self.assertEqual(store._desktop_outbox.verify(),before)
                                @contextmanager
                                def open_fixture_review(connection, *, peers, credential_id, deadline):
                                    self.assertIs(connection,client)
                                    marker=negotiate_congregation_card_marker("desktop",connection,
                                        authorize=authorize,deadline=deadline,
                                        local_journal=store._desktop_outbox.verify)
                                    store._desktop_outbox._fixture_marker=marker.participant("desktop")
                                    yield store

                                @contextmanager
                                def pin_fixture(runtime,target_account,*,card_pair,deadline):
                                    self.assertEqual((target_account.account_id,target_account.publisher_id,
                                        target_account.group_id),(live.account_id,live.publisher_id,live.group_id))
                                    yield SimpleNamespace(current=lambda:live,before_receipt=authorize)

                                end=monotonic()+7
                                with (patch("haos_opening_renewal_review.datetime") as review_clock,
                                      patch("distrikt.app.haos_card_workspace._open_haos_desktop_card_store",
                                            side_effect=open_fixture_review),
                                      patch("portal.haos_card_scope.pin_card_account_scope",side_effect=pin_fixture)):
                                    review_clock.now.return_value=_time(event["payload"]["expires_at"])
                                    renewal_id=str(uuid4())
                                    future=pool.submit(exchange_opening_renewal_review,client,peers=desktop,
                                        credential_id=cred,deadline=end,operation_id=renewal_id,
                                        workspace=profile,accounts=credentials,journal=journal_writer,token=operator,
                                        expected=sponsor_offer,publisher_id=sponsor,audience=reviewed_audience,
                                        gate=gate,portal_pointer=pointer)
                                    ack=receive_paired_opening_review(server,runtime=object(),deadline=end,
                                        authorize=authorize,registry=normal,binding=binding,credential_id=cred,tls=tls)
                                    self.assertEqual(future.result(timeout=7),ack)
                                    self.assertEqual(ack.stage,"portal-reviewed")
                                if alternate_common_sponsor and reviewed_audience=="personal":
                                    from haos_opening_renewal_review import stage_verified_opening_renewal
                                    with self.assertRaises((PermissionError,RuntimeError)):
                                        stage_verified_opening_renewal(store,profile,credentials,journal_writer,operator,
                                            expected=sponsor_offer,publisher_id=sponsor,audience=reviewed_audience,gate=gate,
                                            portal_pointer=pointer,deadline=monotonic()+7,operation_id=renewal_id,peer_receipt=ack)
                            self.assertEqual(store._desktop_outbox.verify(),before)
                            self.assertEqual((target.read_bytes(),guard.read_bytes(),examine()),prior)
                            self.assertFalse((desk_root/"paper-handoff.json").exists())
                            if stage_renewal:
                                from haos_opening_renewal_review import stage_verified_opening_renewal
                                old_events=tuple(tuple(r) for r in store.db.execute("SELECT * FROM d20_events"))
                                old_delivery=tuple(tuple(r) for r in store.db.execute("SELECT * FROM d21_delivery"))
                                def stage():
                                    return stage_verified_opening_renewal(store,profile,credentials,journal_writer,operator,
                                        expected=sponsor_offer,publisher_id=sponsor,audience=reviewed_audience,gate=gate,
                                        portal_pointer=pointer,deadline=monotonic()+7,operation_id=renewal_id,peer_receipt=ack)
                                self.assertEqual(stage(),"renewal_staged_on_desktop")
                                after=store._desktop_outbox.verify()
                                self.assertEqual((after["stream_sequence"],delivery_high(store.db)),(2,1))
                                saved=tuple(tuple(r) for r in store.db.execute("SELECT * FROM d20_events ORDER BY sequence"))
                                self.assertEqual(saved[:1],old_events)
                                renewed=json.loads(saved[1][2])
                                self.assertEqual(renewed["event_type"],"authorization.snapshot")
                                self.assertEqual(renewed["operation_id"],renewal_id)
                                self.assertEqual(renewed["payload"]["auth_revision"],2 if alternate_common_sponsor else 3)
                                self.assertEqual(tuple(renewed["payload"][k] for k in ("account_id","publisher_id","group_id")),
                                                 sponsor_identity)
                                self.assertEqual(tuple(tuple(r) for r in store.db.execute("SELECT * FROM d21_delivery")),old_delivery)
                                with self.assertRaises(AccessDenied):
                                    stage()
                                self.assertEqual(store._desktop_outbox.verify(),after)
                                self.assertEqual((target.read_bytes(),guard.read_bytes(),examine()),prior)
                                self.assertFalse((desk_root/"paper-handoff.json").exists())
                                review_ack=ack
                                from haos_opening_renewal_review import send_committed_opening_renewal
                                from dataclasses import asdict
                                from portal.haos_card_startup import _CardCheck as RenewalHandler, _RENEW_OPENING_COMMIT, _RENEW_OPENING_CARD
                                from portal.haos_peer_transport import _send_scope_frame
                                from portal.haos_opening_account_recovery import OpeningRenewalIntent

                                # The original intent (not the staged revision) stays bound to
                                # the exact previously reviewed operator authorization.
                                intent=OpeningRenewalIntent(opening_prior,
                                    str(__import__("uuid").UUID(card)),reviewed_audience,*sponsor_identity,
                                    live.revision).checked()
                                end=monotonic()+9
                                def compare_renewal():
                                    compared=negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                        deadline=end,local_journal=store._desktop_outbox.verify)
                                    store._desktop_outbox._fixture_marker=compared.participant("desktop")
                                    return compared
                                def pin_renewal(old_target):
                                    self.assertEqual((old_target.account_id,old_target.publisher_id,old_target.group_id),
                                                     sponsor_identity)
                                    return nullcontext(SimpleNamespace(current=lambda:live,before_receipt=authorize))
                                receipt_key=portal_root/"card-startup-receipt.key"
                                receipt_key.write_bytes(key)
                                receipt_key.chmod(0o600)
                                handler=RenewalHandler.__new__(RenewalHandler)
                                handler.server=SimpleNamespace(tls=tls,registry=normal,pair=lambda:(binding,cred),runtime=object())

                                def send_renewal_on_listener():
                                    client.sendall(_RENEW_OPENING_COMMIT)
                                    compare_renewal()
                                    _send_scope_frame(client,{"operation_id":renewal_id,"intent":asdict(intent)},end,maximum=2048)
                                    return send_committed_opening_renewal(store,peers=desktop,connection=client,
                                        credential_id=cred,authorize=authorize,compare_versions=compare_renewal,
                                        witness_key=key,deadline=end,operation_id=renewal_id,intent=intent)

                                with (patch.dict(os.environ,{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}),
                                      patch("portal.haos_card_scope.pin_card_account_scope",
                                            side_effect=lambda runtime,subject,**kw:pin_renewal(subject))):
                                    waiting=pool.submit(send_renewal_on_listener)
                                    handler._handle_authenticated_link(server,binding,cred)
                                    self.assertEqual(waiting.result(timeout=9)["contiguous_sequence"],2)
                                self.assertEqual(delivery_high(store.db),2)
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertEqual(db.execute("SELECT auth_revision FROM accounts").fetchall(),
                                                     [(2,),(2,)] if alternate_common_sponsor else [(3,)])
                                    self.assertEqual(db.execute("SELECT count(*) FROM c64_reservations").fetchone(),(0,))
                                    self.assertEqual(db.execute("SELECT count(*) FROM c64_loans").fetchone(),(0,))
                                    if alternate_common_sponsor:
                                        self.assertEqual(db.execute("SELECT auth_revision FROM accounts WHERE account_id=?",
                                            (account,)).fetchone(),(2,))
                                        self.assertEqual(db.execute("SELECT auth_revision FROM accounts WHERE account_id=?",
                                            (sponsor_identity[0],)).fetchone(),(2,))
                                if alternate_common_sponsor:
                                    self.assertEqual(tuple(store.db.execute("SELECT local_publisher_id FROM d20_accounts WHERE account_id=?",
                                        (sponsor_identity[0],)).fetchone()),(sponsor,))
                                    self.assertFalse((desk_root/"paper-handoff.json").exists())
                                    from distrikt.app.haos_congregation_card_sender import send_committed_congregation
                                    from portal.haos_congregation_browser_read import open_congregation_browser_read
                                    from distrikt.app.assignment_sync import _capture_snapshot as common_snapshot
                                    from portal.haos_congregation_reservation import decode_congregation_offer
                                    from portal.access_policy import Session as CommonSession
                                    from portal.content_transport import VerifiedEnvelope as CommonEvidence
                                    from time import time as clock_epoch

                                    self.assertEqual(freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                                        publisher_id=sponsor,expected=sponsor_offer,paper_removed=True,gate=gate,
                                        portal_pointer=pointer,deadline=monotonic()+7,congregation=True,direct_common=True,
                                        opening_renewal=(renewal_id,intent,review_ack)),"awaiting_card_receipt")
                                    handler.server._fictional_congregation_card_rehearsal=True
                                    @contextmanager
                                    def open_common_link(connection, *, peers, credential_id,deadline):
                                        self.assertIs(connection,client)
                                        self.assertIs(peers,desktop)
                                        self.assertEqual(credential_id,cred)
                                        def compare_bound():
                                            checked=compare_renewal()
                                            store._desktop_outbox._haos_card_marker_observation=(
                                                checked,store._desktop_outbox._fixture_marker)
                                            return checked
                                        initial=compare_bound()
                                        store._haos_card_exchange=(client,desktop,cred,authorize,compare_bound,initial)
                                        yield store

                                    end=monotonic()+9
                                    with (patch.dict(os.environ,{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}),
                                          patch("portal.haos_card_scope.pin_card_account_scope",
                                                side_effect=lambda runtime,subject,**kw:pin_renewal(subject)),
                                          patch("distrikt.app.haos_card_workspace._open_haos_desktop_card_store",
                                                side_effect=open_common_link)):
                                        future=pool.submit(send_committed_congregation,client,peers=desktop,
                                            credential_id=cred,witness_key=key,deadline=end,renewed_sponsor=True)
                                        handler._handle_authenticated_link(server,binding,cred)
                                        self.assertEqual(future.result(timeout=9)["contiguous_sequence"],5)
                                    from desktop_outbox import _congregation_journal_offer
                                    final=store._desktop_outbox.verify()
                                    offer=_congregation_journal_offer(store.db,final,3,pending=False)
                                    audience,batch=decode_congregation_offer(offer)
                                    self.assertEqual((batch["from_sequence"],batch["to_sequence"]),(3,5))
                                    self.assertTrue((desk_root/"paper-handoff.json").exists())
                                    browser_wire=_pack(common_snapshot(store,desktop,client,cred,
                                        owned_card_profile=True,congregation=offer))
                                    def common_browser_request(viewer,operation,values):
                                        session=CommonSession(viewer.account_id,viewer.publisher_id,viewer.installation_id,
                                            viewer.epoch_id,viewer.revision,"authenticated")
                                        stamp=int(clock_epoch())
                                        body=_pack(values)
                                        proof=CommonEvidence(operation,body,sha256(body).hexdigest(),
                                            str(uuid4()),str(uuid4()),str(uuid4()),"test","test",session.installation_id,
                                            session.epoch_id,str(uuid4()),session.auth_revision,BETA_ORIGIN,"test","test",
                                            str(uuid4()),stamp,stamp+15,"test","1.0.0")
                                        return session,proof

                                    @contextmanager
                                    def opened_common_browser(viewer):
                                        nonlocal end
                                        end=monotonic()+9
                                        future=pool.submit(compare_renewal)
                                        with open_congregation_browser_read(browser_wire,offer,registry=normal,binding=binding,
                                            credential_id=cred,tls=tls,connection=server,read_live_scope=lambda:viewer,
                                            deadline=end,witness_key=key) as reader:
                                            future.result(timeout=9)
                                            yield reader

                                    visible=[]
                                    for viewer in (live,scope,replace(live,account_id=str(uuid4()),publisher_id=str(uuid4()),
                                                                        group_id=str(uuid4()))):
                                        with opened_common_browser(viewer) as reader:
                                            available=reader.browser_read(*common_browser_request(viewer,"cards.available",{}))
                                            available.final_check()
                                            self.assertEqual([x["card_id"] for x in available.result["cards"]],[audience.card_id])
                                            visible=available.result["cards"]
                                    body={k:visible[0][k] for k in ("card_id","generation","card_revision","projection_revision")}
                                    from datetime import timedelta as claim_delta
                                    from datetime import datetime as claim_clock, timezone as claim_zone
                                    renew_claim=lambda:claim_clock.now(claim_zone.utc)+claim_delta(seconds=5)
                                    with opened_common_browser(live) as reader:
                                        result=reader._apply_committed_browser_action(*common_browser_request(live,"cards.claim",
                                            dict(body,idempotency_key=str(uuid4()))),reauthorize=renew_claim)
                                        self.assertTrue(result["loan_id"])
                                    with opened_common_browser(scope) as reader:
                                        available=reader.browser_read(*common_browser_request(scope,"cards.available",{}))
                                        available.final_check()
                                        self.assertEqual(available.result["cards"],[])
                                        with self.assertRaises((PermissionError,RuntimeError)):
                                            reader._apply_committed_browser_action(*common_browser_request(scope,"cards.claim",
                                                dict(body,idempotency_key=str(uuid4()))),reauthorize=renew_claim)
                                    with closing(sqlite3.connect(target)) as db:
                                        self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_loans WHERE active=1").fetchone(),(1,))
                                    return
                                # The preceding test last reviews the common audience.
                                # Review the personal audience before staging the renewal
                                # instead, so it cannot be repurposed as a public card.
                                from desktop_outbox import targeted_offer
                                from portal.haos_targeted_reservation import decode_targeted_offer
                                op_review=(renewal_id,intent,review_ack)
                                send_args=dict(publisher_id=person,expected=expected_offer,paper_removed=True,gate=gate,
                                               portal_pointer=pointer,deadline=monotonic()+9)
                                with self.assertRaises((OutboxQuarantined,AccessDenied)):
                                    freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                                        opening_renewal=(renewal_id,replace(intent,audience="congregation"),review_ack),**send_args)
                                self.assertFalse((desk_root/"paper-handoff.json").exists())
                                self.assertEqual(freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                                    opening_renewal=op_review,**send_args),"awaiting_card_receipt")
                                staged=store._desktop_outbox.verify()
                                self.assertEqual((staged["stream_sequence"],delivery_high(store.db)),(5,2))
                                targeted_offer_bytes=targeted_offer(store.db,staged,3)
                                exact,batch=decode_targeted_offer(targeted_offer_bytes)
                                self.assertEqual((exact.account_id,exact.publisher_id,exact.group_id,exact.authorization_revision),
                                    (account,publisher,group,3))
                                self.assertEqual((batch["from_sequence"],batch["to_sequence"]),(3,5))
                                from distrikt.app.haos_reviewed_card_sender import _exchange_reviewed_card
                                from assignment_sync import _accept_committed_ack as adopt_renewed_card

                                end=monotonic()+9
                                def send_card_on_listener():
                                    client.sendall(_RENEW_OPENING_CARD)
                                    compare_renewal()
                                    return _exchange_reviewed_card(store,peers=desktop,connection=client,credential_id=cred,
                                        authorize=authorize,compare_versions=compare_renewal,witness_key=key,
                                        deadline=end,renewed_personal=True)
                                with (patch.dict(os.environ,{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}),
                                      patch("portal.haos_card_scope.pin_reviewed_card_scope",
                                            side_effect=lambda runtime,subject,**kw:pin_renewal(subject))):
                                    pending=pool.submit(send_card_on_listener)
                                    handler._handle_authenticated_link(server,binding,cred)
                                attempt,response,proof,current=pending.result(timeout=9)
                                committed=adopt_renewed_card(attempt,response,proof,recheck=current)
                                self.assertEqual(committed["contiguous_sequence"],5)
                                self.assertEqual(delivery_high(store.db),5)
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertEqual(db.execute("SELECT account_id,publisher_id FROM c64_reservation_recipients").fetchall(),
                                                     [(account,publisher)])
                                    self.assertEqual(db.execute("SELECT count(*) FROM c64_loans").fetchone(),(0,))

                                from assignment_sync import _capture_snapshot
                                from portal.access_policy import Session as BrowserSession
                                from portal.content_transport import VerifiedEnvelope as BrowserEvidence
                                from portal.haos_reviewed_browser_read import open_reviewed_browser_read
                                from datetime import datetime as test_now,timedelta,timezone as test_zone
                                from time import time as clock_epoch
                                raw=_pack(_capture_snapshot(store,desktop,client,cred,targeted=targeted_offer_bytes,
                                                           renewed_personal_admitted=True))
                                def browser(visible_scope):
                                    boundary=monotonic()+7
                                    future=pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                        authorize=authorize,deadline=boundary,local_journal=store._desktop_outbox.verify)
                                    reader=open_reviewed_browser_read(raw,targeted_offer_bytes,registry=normal,
                                        binding=binding,credential_id=cred,tls=tls,connection=server,
                                        witness_key=key,read_live_scope=lambda:visible_scope,deadline=boundary,
                                        renewed_personal=True)
                                    future.result(timeout=7)
                                    return reader
                                def request(visible_scope,operation,body):
                                    sess=BrowserSession(visible_scope.account_id,visible_scope.publisher_id,
                                        visible_scope.installation_id,visible_scope.epoch_id,
                                        visible_scope.revision,"authenticated")
                                    stamp=int(clock_epoch())
                                    proof=BrowserEvidence(operation,_pack(body),sha256(_pack(body)).hexdigest(),
                                        str(uuid4()),str(uuid4()),str(uuid4()),"test","test",sess.installation_id,
                                        sess.epoch_id,str(uuid4()),sess.auth_revision,BETA_ORIGIN,"test","test",
                                        str(uuid4()),stamp,stamp+15,"test","1.0.0")
                                    return sess,proof
                                unrelated=replace(live,account_id=str(uuid4()),publisher_id=str(uuid4()))
                                empty=browser(unrelated).browser_read(*request(unrelated,"cards.available",{}))
                                empty.final_check()
                                self.assertEqual(empty.result["cards"],[])
                                reader=browser(live)
                                available=reader.browser_read(*request(live,"cards.available",{}))
                                available.final_check()
                                card_entry,=available.result["cards"]
                                body={k:card_entry[k] for k in ("card_id","generation","card_revision","projection_revision")}
                                body["idempotency_key"]=str(uuid4())
                                claim=reader._apply_committed_browser_action(*request(live,"cards.claim",body),
                                    reauthorize=lambda:test_now.now(test_zone.utc)+timedelta(seconds=5))
                                mine=reader.browser_read(*request(live,"cards.mine",{}))
                                mine.final_check()
                                loan,=mine.result["assignments"]
                                self.assertEqual(loan["loan_id"],claim["loan_id"])
                                return_body={k:card_entry[k] for k in ("card_id","generation","card_revision","projection_revision")}
                                return_body.update({k:loan[k] for k in ("loan_id","loan_revision","cycle_revision")})
                                return_body.update(auth_revision=live.revision,idempotency_key=str(uuid4()),complete=True)
                                session,evidence=request(live,"loans.return",return_body)
                                renewal_auth=lambda:test_now.now(test_zone.utc)+timedelta(seconds=5)
                                with self.assertRaises(AccessDenied):
                                    reader._apply_committed_browser_action(session,evidence,reauthorize=lambda:None)
                                returned=reader._apply_committed_browser_action(session,evidence,reauthorize=renewal_auth)
                                self.assertTrue(returned["closed"])
                                self.assertEqual(reader._apply_committed_browser_action(session,evidence,
                                                                                       reauthorize=renewal_auth),returned)
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_loans WHERE active=1").fetchone(),(0,))
                                    self.assertEqual(db.execute("SELECT state FROM c64_reservations").fetchall(),
                                                     [("digital_return_pending",)])
                                    self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_outbox").fetchone(),(2,))
                                self.assertTrue((desk_root/"paper-handoff.json").is_file())
                                self.assertEqual(delivery_high(store.db),5)

                                from distrikt.app.haos_reviewed_card_return import (
                                    _complete_renewed_paper_return,process_renewed_haos_return)
                                from distrikt.app.desktop_inbox import high as adopted_return_high
                                from haos_normal_desktop_issue import _paper_fence, bind_fictional_paper_fence
                                before_paper=(desk_root/"paper-handoff.json").read_bytes()
                                card_id=expected_offer.card_id
                                original=dict(profile.require("cards",card_id))
                                original.pop("haos_portal_hold")
                                self.assertTrue(bind_fictional_paper_fence(profile,desk_root))
                                self.assertTrue(_paper_fence(desk_root,card_id))
                                self.assertEqual(profile._haos_portal_publication_state()[0],card_id)
                                paper_payload=dict(card_id=card_id,publisher_id=person,from_box=True,
                                                   date=test_now.now(test_zone.utc).date().isoformat())
                                phases=[]

                                @contextmanager
                                def open_renewed_fixture_link(connection, *, peers, credential_id,deadline):
                                    self.assertIs(connection,client)
                                    self.assertIs(peers,desktop)
                                    self.assertEqual(credential_id,cred)
                                    initial=compare_renewal()
                                    store._haos_card_exchange=(client,desktop,cred,authorize,compare_renewal,initial)
                                    yield store

                                def run_renewed_listener(action, *, deadline):
                                    nonlocal end
                                    end=min(deadline,monotonic()+9)
                                    future=pool.submit(action,client,peers=desktop,credential_id=cred,
                                                       witness_key=key,deadline=end)
                                    handler._handle_authenticated_link(server,binding,cred)
                                    try:
                                        result=future.result(timeout=9)
                                    except LostReleaseResponse:
                                        self.assertEqual(delivery_high(store.db),5)
                                        self.assertTrue(_paper_fence(desk_root,card_id))
                                        with closing(sqlite3.connect(target)) as db:
                                            self.assertEqual(db.execute("SELECT watermark FROM d21_state").fetchone(),(6,))
                                        raise
                                    phases.append((adopted_return_high(store.db),delivery_high(store.db)))
                                    if len(phases)<4:
                                        with self.assertRaises((PermissionError,RuntimeError)):
                                            _complete_renewed_paper_return(profile,store,desk_root,
                                                authorize=authorize,deadline=monotonic()+5)
                                        with self.assertRaisesRegex(ValueError,"spærret"):
                                            profile.mutate("loan.issue",paper_payload)
                                    return result

                                class LostReleaseResponse(TimeoutError):
                                    pass
                                drops=[]
                                from assignment_sync import _accept_committed_ack as checked_ack

                                def adopt_with_lost_response(*args,**kwargs):
                                    if not drops:
                                        drops.append(True)
                                        raise LostReleaseResponse()
                                    return checked_ack(*args,**kwargs)

                                with (patch.dict(os.environ,{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}),
                                      patch("assignment_sync._accept_committed_ack",side_effect=adopt_with_lost_response),
                                      patch("portal.haos_card_scope.pin_reviewed_card_scope",
                                            side_effect=lambda runtime,subject,**kw:pin_renewal(subject)),
                                      patch("distrikt.app.haos_card_workspace._open_haos_desktop_card_store",
                                            side_effect=open_renewed_fixture_link),
                                      patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange",
                                            side_effect=run_renewed_listener)):
                                    self.assertEqual(process_renewed_haos_return(profile,root=desk_root,
                                                                                deadline=monotonic()+30),card_id)
                                self.assertEqual(phases,[(2,5),(2,5),(3,5),(3,6)])
                                self.assertEqual(drops,[True])
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_loans WHERE active=1").fetchone(),(0,))
                                    self.assertIsNotNone(db.execute("SELECT release_event_id FROM c64_closures").fetchone()[0])
                                for _retry in range(2):
                                    self.assertEqual(_complete_renewed_paper_return(profile,store,desk_root,
                                        authorize=authorize,deadline=monotonic()+5),card_id)
                                    self.assertFalse(_paper_fence(desk_root,card_id))
                                    profile._check_paper_handoff(card_id)
                                    self.assertEqual(profile.require("cards",card_id),original)
                                self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),before_paper)
                                self.assertEqual(len(list(desk_root.glob("paper-return-*.json"))),1)
                                with closing(Store(source)) as restarted_profile:
                                    self.assertTrue(bind_fictional_paper_fence(restarted_profile,desk_root))
                                    restarted_profile._check_paper_handoff(card_id)
                                    self.assertIsNone(restarted_profile._haos_portal_publication_state())
                                    self.assertEqual(restarted_profile.require("cards",card_id),original)
                                    paper_loan=restarted_profile.mutate("loan.issue",paper_payload)["id"]
                                    self.assertEqual(restarted_profile.active_loan(card_id)["id"],paper_loan)
                                    with self.assertRaisesRegex(ValueError,"allerede udleveret"):
                                        restarted_profile.mutate("loan.issue",paper_payload)
                                return
                        status = freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                            publisher_id=person,expected=expected_offer,paper_removed=True,gate=gate,
                            portal_pointer=pointer,deadline=monotonic()+5,
                            congregation=not addressed,direct_common=direct_publication)
                        self.assertEqual(status,"awaiting_card_receipt")
                        self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],4)
                        if check_checkpoint:
                            with self.assertRaises(AccessDenied):
                                desktop_opening_checkpoint(store.db,store._desktop_outbox.verify(),
                                                           now=_time(event["payload"]["expires_at"]))
                        from distrikt.app.assignment_sync import _accept_committed_ack
                        from distrikt.app.haos_congregation_card_sender import prepare_congregation_delivery
                        from portal.haos_congregation_card_transport import send_congregation_frames, _receive_congregation_frames
                        end = monotonic()+10
                        def compare_common():
                            current = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                deadline=end,local_journal=store._desktop_outbox.verify)
                            store._desktop_outbox._fixture_marker = current.participant("desktop")
                            return current

                        from portal.haos_card_journal import _negotiate_portal_card_journal
                        negotiating = pool.submit(compare_common)
                        _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                            credential_id=cred,tls=tls,deadline=end)
                        initial_marker = negotiating.result(timeout=10)
                        store._haos_card_exchange = (client,desktop,cred,authorize,compare_common,initial_marker)
                        if addressed:
                            from distrikt.app.assignment_sync import _capture_snapshot
                            from distrikt.app.desktop_inbox import high
                            from distrikt.app.haos_reviewed_card_return import _exchange_return, _exchange_addressed_ack, _seal_closing_receipt
                            from distrikt.app.haos_reviewed_card_sender import _exchange_reviewed_card
                            from assignment_sync import _accept_committed_ack as accept_addressed_ack
                            from haos_normal_desktop_issue import _record_adopted_card_progress
                            from portal.access_policy import Session
                            from portal.content_transport import VerifiedEnvelope
                            from portal.haos_card_delivery_transport import _receive_reviewed_card_frames, _receive_reviewed_ack_frames
                            from portal.haos_reviewed_browser_read import open_reviewed_browser_read
                            from desktop_outbox import _targeted_journal_offer
                            from datetime import datetime, timedelta, timezone
                            from time import time

                            @contextmanager
                            def pin_addressed(target_scope):
                                self.assertEqual((target_scope.account_id,target_scope.publisher_id,target_scope.group_id),
                                                 (account,publisher,group))
                                yield SimpleNamespace(current=lambda:scope,before_receipt=authorize)

                            peer = dict(registry=normal,binding=binding,credential_id=cred,tls=tls,
                                        witness_key=key,pin_scope=pin_addressed)
                            local = dict(peers=desktop,connection=client,credential_id=cred,authorize=authorize,
                                         compare_versions=compare_common,witness_key=key)
                            pending = pool.submit(_exchange_reviewed_card,store,deadline=end,**local)
                            _receive_reviewed_card_frames(server,deadline=end,**peer)
                            attempt,response,proof,recheck = pending.result(timeout=10)
                            self.assertEqual(accept_addressed_ack(attempt,response,proof,recheck=recheck)
                                             ["contiguous_sequence"],4)
                            old_offer = _targeted_journal_offer(store.db,store._desktop_outbox.verify(),2)
                            browser_wire = _pack(_capture_snapshot(store,desktop,client,cred,targeted=old_offer,
                                                       owned_card_profile=True,terminal_return=True))
                            negotiating = pool.submit(compare_common)
                            reader = open_reviewed_browser_read(browser_wire,old_offer,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,connection=server,read_live_scope=lambda:scope,
                                deadline=end,witness_key=key)
                            negotiating.result(timeout=10)
                            session = Session(account,publisher,scope.installation_id,scope.epoch_id,
                                              scope.revision,"authenticated")
                            def browser_evidence(operation, body):
                                stamp = int(time())
                                return VerifiedEnvelope(operation,_pack(body),sha256(_pack(body)).hexdigest(),
                                    str(uuid4()),str(uuid4()),str(uuid4()),"test","test",session.installation_id,
                                    session.epoch_id,str(uuid4()),session.auth_revision,BETA_ORIGIN,"test",
                                    "test",str(uuid4()),stamp,stamp+15,"test")
                            available = reader.browser_read(session,browser_evidence("cards.available",{}))
                            available.final_check()
                            old_card, = available.result["cards"]
                            body = {k:old_card[k] for k in ("card_id","generation","card_revision","projection_revision")}
                            body["idempotency_key"] = str(uuid4())
                            claim = reader._apply_committed_browser_action(session,browser_evidence("cards.claim",body),
                                reauthorize=lambda:datetime.now(timezone.utc)+timedelta(seconds=5))

                            def portal_loan():
                                with closing(sqlite3.connect(target)) as db:
                                    return db.execute("SELECT * FROM c64_loans WHERE active=1").fetchall()
                            old_loan = portal_loan()
                            self.assertEqual(len(old_loan),1)
                            self.assertEqual(high(store.db),0)
                            from portal.haos_targeted_reservation import decode_targeted_offer
                            from desktop_outbox import OutboxQuarantined as DesktopQuarantined
                            old_target,_ = decode_targeted_offer(old_offer)
                            with self.assertRaises(DesktopQuarantined):
                                _seal_closing_receipt(store,target=old_target,authorize=authorize,witness_key=key,
                                    challenge=str(uuid4()),deadline=monotonic()+5,active_claim=True)
                            paper_bytes = (desk_root/"paper-handoff.json").read_bytes()
                            for _ in range(2):
                                end = monotonic()+10
                                pending = pool.submit(_exchange_return,store,deadline=end,active_claim=True,
                                    record_progress=lambda current:_record_adopted_card_progress(current,desk_root,common_claim=True),
                                    **local)
                                _receive_reviewed_card_frames(server,deadline=end,terminal_return=True,active_claim=True,**peer)
                                self.assertEqual(pending.result(timeout=10)["contiguous_sequence"],1)
                                self.assertEqual(portal_loan(),old_loan)
                            self.assertEqual(store.db.execute("SELECT count(*) FROM d23_inbox").fetchone()[0],1)
                            saved, = store.db.execute("SELECT envelope FROM d23_inbox WHERE sequence=1").fetchone()
                            self.assertEqual(json.loads(saved)["payload"]["loan_id"],claim["loan_id"])
                            self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),paper_bytes)
                            self.assertEqual(delivery_high(store.db),4)

                            from portal.assignment_inbox import SyntheticInbox
                            def accepted_acks():
                                with closing(sqlite3.connect(target)) as db:
                                    return SyntheticInbox._accepted_acks(db)
                            self.assertEqual(accepted_acks(),{})
                            for _ in range(2):
                                end = monotonic()+10
                                pending = pool.submit(compare_common)
                                _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                    credential_id=cred,tls=tls,deadline=end)
                                fresh = pending.result(timeout=10)
                                pending = pool.submit(_exchange_addressed_ack,store,peers=desktop,connection=client,
                                    credential_id=cred,authorize=authorize,compare=compare_common,initial=fresh,witness_key=key,
                                    deadline=end,active_claim=True)
                                _receive_reviewed_ack_frames(server,deadline=end,active_claim=True,**peer)
                                self.assertTrue(pending.result(timeout=10))
                                self.assertEqual(set(accepted_acks()),{1})
                                self.assertEqual(portal_loan(),old_loan)
                            new = profile.mutate("card.save",{"number":"701","name":"Common territory"})["id"]
                            with profile.transaction():
                                profile.put("cards",dict(profile.require("cards",new),
                                    geo_polygon=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]))
                                config = profile.require("settings","config")
                                profile.put("settings",dict(config,haos_portal_card_plan=[new]))
                            expected = inspect_card_offer(profile,credentials,journal_writer,operator,
                                                          card_id=new,publisher_id=person)
                            self.assertEqual(freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                                publisher_id=person,expected=expected,paper_removed=True,gate=gate,
                                portal_pointer=pointer,deadline=monotonic()+5,congregation=True,append_legacy=True),
                                "awaiting_card_receipt")
                            end = monotonic()+10
                            pending = pool.submit(compare_common)
                            _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,deadline=end)
                            fresh = pending.result(timeout=10)
                            store._haos_card_exchange = (client,desktop,cred,authorize,compare_common,fresh)

                        attempt,offer,wire,request = prepare_congregation_delivery(store,peers=desktop,
                            connection=client,credential_id=cred,witness_key=key,deadline=end)

                        @contextmanager
                        def pin_common(target_scope):
                            self.assertEqual((target_scope.account_id,target_scope.publisher_id),(account,publisher))
                            yield SimpleNamespace(current=lambda:scope,before_receipt=authorize)

                        future = pool.submit(send_congregation_frames,client,offer=offer,snapshot=wire,request=request,
                            authorize=authorize,compare_versions=compare_common,deadline=end)
                        _receive_congregation_frames(server,registry=normal,binding=binding,credential_id=cred,
                            tls=tls,witness_key=key,pin_scope=pin_common,deadline=end)
                        response,receipt,_ = future.result(timeout=10)
                        self.assertEqual(_accept_committed_ack(attempt,response,receipt,recheck=authorize)["contiguous_sequence"],
                                         7 if addressed else 4)
                        if addressed:
                            from portal.haos_congregation_browser_read import open_congregation_browser_read
                            browser_wire = _pack(_capture_snapshot(store,desktop,client,cred,owned_card_profile=True,congregation=offer))
                            end = monotonic()+10
                            pending = pool.submit(compare_common)
                            with open_congregation_browser_read(browser_wire,offer,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,connection=server,read_live_scope=lambda:scope,
                                deadline=end,witness_key=key) as reader:
                                pending.result(timeout=10)
                                available = reader.browser_read(session,browser_evidence("cards.available",{}))
                                available.final_check()
                                self.assertEqual(len(available.result["cards"]),1)
                                self.assertNotEqual(available.result["cards"][0]["card_id"],old_card["card_id"])
                                mine = reader.browser_read(session,browser_evidence("cards.mine",{}))
                                mine.final_check()
                                self.assertEqual([x["loan_id"] for x in mine.result["assignments"]],[claim["loan_id"]])
                            self.assertEqual(portal_loan(),old_loan)
                            self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),paper_bytes)
                            self.assertEqual(len(list((desk_root/"paper-holds-v1").glob("*.json"))),1)
                            return
                        with closing(sqlite3.connect(target)) as db:
                            self.assertEqual(db.execute("SELECT * FROM d66_authorization_windows").fetchall(),
                                             before_grant)
                            self.assertEqual(db.execute("SELECT COUNT(*) FROM d21_congregation_offers").fetchone()[0],1)
                            self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_shared_groups").fetchone()[0],0)
                        from distrikt.app.haos_congregation_card_sender import _next_common_member
                        from distrikt.app.desktop_outbox import OutboxQuarantined as CommonOutboxQuarantined
                        deferred = profile.mutate("publisher.save",{"name":"No active Portal access",
                                                                    "group":"Other 0"})["id"]
                        expected = select_publisher(profile,credentials,operator,settings,{"publisher_id":deferred})
                        stop = monotonic()+5
                        journal_writer.approve_guarded(profile,credentials,operator,expected=expected,
                            gate=gate,read_portal=lambda:pointer,deadline=stop)

                        enrolled = [(scope.account_id,1)]
                        for sequence in range(5,8):
                            second = profile.mutate("publisher.save",{"name":f"Fictional publisher {sequence}",
                                                                      "group":f"Other {sequence}"})["id"]
                            expected = select_publisher(profile,credentials,operator,settings,{"publisher_id":second})
                            stop = monotonic()+5
                            approved = journal_writer.approve_guarded(profile,credentials,operator,expected=expected,
                                gate=gate,read_portal=lambda:pointer,deadline=stop)
                            with self.assertRaises((ValueError, AccessDenied, OutboxQuarantined)):
                                stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                    publisher_id=second,gate=gate,portal_pointer=pointer,deadline=stop,congregation_member=True)
                            journal_writer.record_portal_access(profile,credentials,operator,expected=expected,
                                enable=True,gate=gate,read_portal=lambda:pointer,deadline=stop)
                            candidates = journal_writer.approved_common_card_members(profile,credentials,operator)
                            self.assertIn(second,candidates)
                            self.assertNotIn(deferred,candidates)
                            self.assertEqual(_next_common_member(store.db,store._desktop_outbox.verify(),candidates),second)
                            stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                publisher_id=second,gate=gate,portal_pointer=pointer,deadline=stop,congregation_member=True)
                            self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],sequence)
                            raw, = store.db.execute("SELECT body FROM d20_events WHERE sequence=?",(sequence,)).fetchone()
                            self.assertEqual(json.loads(raw)["payload"]["account_id"],approved.account_id)
                            self.assertNotEqual(json.loads(raw)["payload"]["group_id"],group)
                            self.assertEqual(_next_common_member(store.db,store._desktop_outbox.verify(),candidates),second)
                            with self.assertRaises(CommonOutboxQuarantined):
                                _next_common_member(store.db,store._desktop_outbox.verify(),
                                                    tuple(local for local in candidates if local != second))
                            self.assertEqual(delivery_high(store.db),sequence-1)
                            from distrikt.app.assignment_sync import _accept_committed_ack
                            from distrikt.app.haos_congregation_card_sender import prepare_congregation_member_transfer
                            from portal.haos_congregation_member import accept_congregation_member

                            attempt2,offer2,wire2,request2 = prepare_congregation_member_transfer(store,peers=desktop,
                                connection=client,credential_id=cred,witness_key=key,deadline=monotonic()+5)
                            second_scope = replace(scope,account_id=approved.account_id,publisher_id=approved.publisher_id,group_id=approved.group_id)

                            def compare_for_member():
                                dl = monotonic()+5
                                running = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                    authorize=authorize,deadline=dl,local_journal=store._desktop_outbox.verify)
                                pm,_ = _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                    credential_id=cred,tls=tls,deadline=dl)
                                dm = running.result(timeout=5)
                                return pm,dm

                            pm,_ = compare_for_member()
                            delivery = dict(marker=pm,registry=normal,binding=binding,credential_id=cred,
                                tls=tls,connection=server,witness_key=key,deadline=monotonic()+5)
                            with self.assertRaises(AccessDenied):
                                accept_congregation_member(request2,offer2,wire2,scope=SimpleNamespace(current=lambda:scope),
                                                     **delivery)
                            from portal.haos_card_delivery_transport import _receive_shared_member_frames, send_shared_group_reservation_frames

                            @contextmanager
                            def pin_second(target):
                                self.assertEqual((target.account_id,target.publisher_id,target.group_id),
                                                 (second_scope.account_id,second_scope.publisher_id,second_scope.group_id))
                                yield SimpleNamespace(current=lambda:second_scope,before_receipt=authorize)

                            end2 = monotonic()+5

                            def compare_second():
                                return negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                    deadline=end2,local_journal=store._desktop_outbox.verify)

                            # Lose the first response at Desktop and send the same committed event again.
                            def send_member():
                                waiting = pool.submit(
                                    send_shared_group_reservation_frames,client,offer=offer2,snapshot=wire2,request=request2,
                                    authorize=authorize,compare_versions=compare_second,deadline=end2)
                                _receive_shared_member_frames(server,registry=normal,binding=binding,credential_id=cred,
                                    tls=tls,witness_key=key,deadline=end2,pin_scope=pin_second,congregation=True)
                                return waiting.result(timeout=5)

                            first_response,first_receipt,_ = send_member()
                            self.assertEqual(delivery_high(store.db),sequence-1)
                            accepted2,receipt2,dm = send_member()
                            self.assertEqual(accepted2,first_response)
                            self.assertEqual(receipt2,first_receipt)
                            self.assertEqual(receipt2["proof"]["ack"]["contiguous_sequence"],sequence)
                            store._desktop_outbox._fixture_marker = dm.participant("desktop")
                            self.assertEqual(_accept_committed_ack(attempt2,accepted2,receipt2,recheck=authorize),
                                             receipt2["proof"]["ack"])
                            self.assertEqual(delivery_high(store.db),sequence)
                            enrolled.append((second_scope.account_id,1))
                            with closing(sqlite3.connect(target)) as db:
                                self.assertCountEqual(db.execute("SELECT account_id,enabled FROM accounts").fetchall(),
                                                      enrolled)
                                self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_reservations").fetchone()[0],1)

                        self.assertIsNone(_next_common_member(store.db,store._desktop_outbox.verify(),candidates))
                        from datetime import datetime, timedelta, timezone
                        from time import time
                        from distrikt.app.assignment_sync import _capture_snapshot
                        from portal.access_policy import Session
                        from portal.content_transport import VerifiedEnvelope
                        from portal.haos_congregation_browser_read import open_congregation_browser_read

                        # An optional real-clock regression waits for the enrollment
                        # proof to expire. Do not edit the DB or fake a newer receipt.
                        with closing(sqlite3.connect(target)) as db:
                            old_window = db.execute("""SELECT revision,event_id,issued_at,expires_at
                                FROM d66_authorization_windows WHERE account_id=?""",
                                (second_scope.account_id,)).fetchone()
                        if os.environ.get("LTM_CHECK_EXPIRED_COMMON_MEMBER") == "1":
                            from time import sleep
                            expiry = datetime.fromisoformat(old_window[-1].replace("Z","+00:00"))
                            sleep(max(0,(expiry-datetime.now(timezone.utc)).total_seconds())+.1)
                            self.assertLess(expiry,datetime.now(timezone.utc))

                        browser_snapshot = _pack(_capture_snapshot(store,desktop,client,cred,
                            owned_card_profile=True,congregation=offer))
                        outsider = replace(second_scope,account_id=str(uuid4()),publisher_id=str(uuid4()),
                                           group_id=str(uuid4()))

                        def browser_request(lease_scope, operation, body):
                            session = Session(lease_scope.account_id,lease_scope.publisher_id,
                                lease_scope.installation_id,lease_scope.epoch_id,lease_scope.revision,"authenticated")
                            stamp = int(time())
                            evidence = VerifiedEnvelope(operation,_pack(body),sha256(_pack(body)).hexdigest(),
                                str(uuid4()),str(uuid4()),str(uuid4()),"test","test",session.installation_id,
                                session.epoch_id,str(uuid4()),session.auth_revision,BETA_ORIGIN,"test",
                                "test",str(uuid4()),stamp,stamp+15,"test")
                            return session,evidence

                        @contextmanager
                        def browser_lease(lease_scope):
                            end = monotonic()+8
                            negotiating = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                authorize=authorize,deadline=end,local_journal=store._desktop_outbox.verify)
                            with open_congregation_browser_read(browser_snapshot,offer,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,connection=server,read_live_scope=lambda:lease_scope,
                                deadline=end,witness_key=key) as reader:
                                negotiating.result(timeout=8)
                                yield reader

                        def available(lease_scope, reader):
                            read = reader.browser_read(*browser_request(lease_scope,"cards.available",{}))
                            read.final_check()
                            return read.result["cards"]

                        with browser_lease(outsider) as reader:
                            self.assertFalse(reader.can_claim)
                            all_cards = available(outsider,reader)
                            self.assertEqual(len(all_cards),1)
                        with browser_lease(second_scope) as reader:
                            self.assertTrue(reader.can_claim)
                            other_cards = available(second_scope,reader)
                            self.assertEqual(other_cards,all_cards)
                            keys = ("card_id","generation","card_revision","projection_revision")
                            body = {key:other_cards[0][key] for key in keys}
                            body["idempotency_key"] = str(uuid4())
                            session,evidence = browser_request(second_scope,"cards.claim",body)
                            def revoked():
                                raise AccessDenied()
                            with self.assertRaises(AccessDenied):
                                reader._apply_committed_browser_action(session,evidence,reauthorize=revoked)
                            claim = reader._apply_committed_browser_action(session,evidence,
                                reauthorize=lambda:datetime.now(timezone.utc)+timedelta(seconds=5))
                            self.assertTrue(reader._claim_ready)
                            self.assertTrue(claim["loan_id"])
                        with browser_lease(scope) as reader:
                            self.assertEqual(available(scope,reader),[])
                            if direct_publication:
                                contender,retry = browser_request(scope,"cards.claim",
                                    {**body,"idempotency_key":str(uuid4())})
                                with self.assertRaises(AccessDenied):
                                    reader._apply_committed_browser_action(contender,retry,
                                        reauthorize=lambda:datetime.now(timezone.utc)+timedelta(seconds=5))
                        with browser_lease(second_scope) as reader:
                            mine = reader.browser_read(*browser_request(second_scope,"cards.mine",{}))
                            mine.final_check()
                            self.assertEqual([x["loan_id"] for x in mine.result["assignments"]],[claim["loan_id"]])

                        from distrikt.app.desktop_inbox import _prepare_committed_portal_poll
                        from distrikt.app.desktop_outbox import digest
                        from distrikt.app.haos_congregation_claim_adoption import adopt_congregation_claim
                        from portal.haos_card_provision import read_card_slot
                        from portal.haos_congregation_claim_progress import poll_congregation_claim
                        from portal.haos_congregation_intake import CongregationCardSource
                        from portal.haos_targeted_intake import _CongregationIntake
                        from haos_normal_desktop_issue import _portal_progress_state

                        def check_claim_receipt():
                            end = monotonic()+8

                            def compare_claim():
                                current = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                    deadline=end,local_journal=store._desktop_outbox.verify)
                                store._desktop_outbox._fixture_marker = current.participant("desktop")
                                return current

                            waiting = pool.submit(compare_claim)
                            current_marker,_ = _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,deadline=end)
                            waiting.result(timeout=8)
                            fresh_snapshot = _pack(_capture_snapshot(store,desktop,client,cred,
                                owned_card_profile=True,congregation=offer))
                            slot = read_card_slot(journal,role="portal",binding=binding)
                            card_source = CongregationCardSource.from_offer(fresh_snapshot,offer,registry=normal,
                                binding=binding,credential_id=cred,slot=slot,scope=second_scope,acknowledged=True)
                            publisher_inbox = _CongregationIntake(registry=normal,binding=binding,credential_id=cred,
                                slot=slot,tls=tls,witness_key=key,marker=current_marker,trusted_recipient=lambda *_:None)
                            body = {"receive_after":{"stream_id":ps,"sequence":0},"max_events":1}
                            query = _pack(dict(contract_version=binding.contract_version,
                                installation_id=binding.desktop_id,peer_id=binding.portal_id,
                                security_epoch_id=binding.epoch_id,endpoint="/v1/sync/exchange",
                                request_id=str(uuid4()),operation_id=str(uuid4()),idempotency_key=str(uuid4()),
                                occurred_at=datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                                payload_sha256=digest(body),body=body))
                            prepared = _prepare_committed_portal_poll(store,desktop,client,cred,query,
                                witness_key=key,recheck=authorize)
                            result,signed = poll_congregation_claim(publisher_inbox,query,source=card_source,
                                marker=current_marker,connection=server,read_scope=lambda:second_scope,deadline=end)
                            waiting = pool.submit(compare_claim)
                            _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,deadline=end)
                            waiting.result(timeout=8)
                            return adopt_congregation_claim(prepared,result,signed,account_id=second_scope.account_id)

                        self.assertEqual(check_claim_receipt()["contiguous_sequence"],1)
                        self.assertEqual(check_claim_receipt()["contiguous_sequence"],1)
                        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM d23_inbox").fetchone()[0],1)
                        if check_pending_preview or direct_publication:
                            with closing(sqlite3.connect(target)) as db:
                                self.assertEqual(db.execute("SELECT loan_id FROM c64_loans WHERE active=1").fetchall(),
                                                 [(claim["loan_id"],)])
                                self.assertEqual(db.execute("SELECT count(*) FROM d21_congregation_offers").fetchone()[0],1)
                        self.assertEqual(_portal_progress_state(desk_root,card)["state"],"claimed")
                        if legacy_schema:
                            from portal.haos_card_journal import _open_portal_card_snapshot
                            with _open_portal_card_snapshot(normal,binding) as (db,current):
                                self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(27,))
                                self.assertEqual(db.execute("SELECT COUNT(*) FROM d19_credentials").fetchone(),(1,))
                                self.assertIsNotNone(db.execute("SELECT 1 FROM accounts WHERE account_id=?",(account,)).fetchone())
                                self.assertEqual(current(), _read_guard(guard))
                        with closing(sqlite3.connect(target)) as db:
                            self.assertEqual(db.execute("""SELECT revision,event_id,issued_at,expires_at
                                FROM d66_authorization_windows WHERE account_id=?""",
                                (second_scope.account_id,)).fetchone(),old_window)
                        self.assertTrue((desk_root/"paper-handoff.json").is_file())
