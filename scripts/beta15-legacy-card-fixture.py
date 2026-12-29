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

    def _paired_history(self, *, addressed, check_pending_preview=False, direct_publication=False,
                        legacy_schema=False):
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
                                check_congregation_first_offer_pair,choose_congregation_publication_member)
                            from distrikt.app.desktop_outbox import OutboxQuarantined as ProbeRejected
                            from portal.haos_card_startup import _CardCheck
                            from contextlib import contextmanager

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

                            def check(candidate, *, choose=False):
                                end = monotonic()+6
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
                                    action = choose_congregation_publication_member if choose else check_congregation_first_offer_pair
                                    options = {"approved":candidate,"appending":False} if choose else {"reviewed_actor":candidate}
                                    future = pool.submit(action,client,peers=desktop,
                                        credential_id=cred,witness_key=key,deadline=end,**options)
                                    portal_handler._handle_authenticated_link(server,binding,cred)
                                    return future.result(timeout=6)

                            with self.assertRaises(ProbeRejected):
                                check((str(uuid4()),publisher,group,authorize))
                            self.assertEqual(check((account,publisher,group,authorize)),"account_receipt_pending")
                            if direct_publication:
                                self.assertEqual(check((str(uuid4()),person),choose=True),person)
                                with self.assertRaises(ProbeRejected):
                                    check((str(uuid4()),),choose=True)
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
                        status = freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                            publisher_id=person,expected=expected_offer,paper_removed=True,gate=gate,
                            portal_pointer=pointer,deadline=monotonic()+5,
                            congregation=not addressed,direct_common=direct_publication)
                        self.assertEqual(status,"awaiting_card_receipt")
                        self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],4)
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
