"""Normal empty Portal admits one real D66 commit on the paired card transport."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date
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


class EmptyCardReadSenderTests(unittest.TestCase):
    def test_only_the_witnessed_initial_prefix_can_send_empty(self):
        from threading import RLock
        from unittest.mock import Mock
        import haos_reviewed_browser_peer as peer

        link, peers = Mock(), Mock()
        state = {"guard_revision":1,"commit_watermark":0,"stream_sequence":0}
        outbox = SimpleNamespace(verify=lambda:state.copy(),lock=RLock(),db=object())
        store = SimpleNamespace(_desktop_outbox=outbox,
            _haos_card_exchange=(link,peers,"fictional-credential",Mock(),Mock(),object()))
        args = dict(peers=peers,credential_id="fictional-credential",witness_key=b"x"*32)
        @contextmanager
        def opened(*_,**__):
            yield store

        with (patch("distrikt.app.haos_card_workspace._open_haos_desktop_card_store", opened),
              patch.object(peer,"delivery_high",return_value=0),
              patch.object(peer,"_frame") as frame,
              patch.object(peer,"_read",return_value=b"1")):
            self.assertTrue(peer._answer_reviewed_read(link,deadline=monotonic()+3,**args))
            self.assertEqual(frame.call_args.args[-1],peer._EMPTY_BROWSER_OFFER)
            self.assertEqual(frame.call_count,1)
            for key in ("stream_sequence","commit_watermark","guard_revision"):
                state[key] += 1
                with self.assertRaises(OutboxQuarantined):
                    peer._answer_reviewed_read(link,deadline=monotonic()+3,**args)
                state[key] -= 1
            self.assertEqual(frame.call_count,1)


class SharedReadProgressTests(unittest.TestCase):
    def test_skip_only_already_adopted_retain_read_hints(self):
        from socket import socketpair
        from haos_reviewed_browser_peer import _shared_progress_hint
        from portal.haos_card_delivery_transport import _frame

        account = str(uuid4())
        raw = account.encode("ascii")
        ready = ("shared_return_ready",account)
        cases = [(b"3",raw,2,ready),
                 (b"4",raw+bytes([2]),1,ready),
                 (b"4",raw+bytes([2]),2,True),
                 (b"4",raw+bytes([3]),2,ready),
                 (b"4",raw+bytes([3]),3,True),
                 (b"4",raw+bytes([1]),3,OutboxQuarantined),
                 (b"4",raw,3,OutboxQuarantined)]
        for result,body,adopted,expected in cases:
            with self.subTest(result=result,adopted=adopted,expected=expected):
                left,right = socketpair()
                with closing(left), closing(right):
                    deadline=monotonic()+2
                    _frame(left,b"U",37,deadline,body)
                    if expected is OutboxQuarantined:
                        with self.assertRaises(OutboxQuarantined):
                            _shared_progress_hint(right,result,deadline,adopted=adopted)
                    else:
                        self.assertEqual(_shared_progress_hint(right,result,deadline,adopted=adopted),expected)


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires independent workerd witness")
class CardAccountIntakeTests(unittest.TestCase):
    def _check_empty_browser_baseline(self, marker, registry, binding, credential, tls, link, portal_root):
        from time import time
        from portal.access_policy import Session
        from portal.content_transport import VerifiedEnvelope
        from portal.haos_reviewed_browser_read import open_empty_browser_read

        account,publisher,group = (str(uuid4()) for _ in range(3))
        scope = VerifiedDesktopScope(account,publisher,group,1,True,binding.portal_id,binding.epoch_id,
            VersionPointer("desktop",1,"a"*64),binding=replace(binding,contract_version="1.0.0"))
        current = [scope]
        session = Session(account,publisher,binding.portal_id,binding.epoch_id,1,"authenticated")
        now = int(time())
        marker_id = str(uuid4())
        evidence = VerifiedEnvelope("cards.mine",b"{}",sha256(b"{}").hexdigest(),marker_id,marker_id,
            marker_id,"sign","encrypt",binding.portal_id,binding.epoch_id,marker_id,1,BETA_ORIGIN,
            "server-sign","server-encrypt",marker_id,now,now+25,"request")
        with patch.object(haos_pair_setup,"PORTAL",portal_root):
            reader = open_empty_browser_read(marker,registry=registry,binding=binding,credential_id=credential,
                tls=tls,connection=link,read_live_scope=lambda:current[0],deadline=monotonic()+10)
            mine = reader.browser_read(session,evidence)
            self.assertEqual(mine.result,{"assignments":[]})
            mine.final_check()
            self.assertEqual(reader.browser_read(session,replace(evidence,operation="cards.available")).result,{"cards":[]})
            reader._publication_check()
            for wrong in (replace(evidence,operation="cards.detail"), replace(evidence,auth_revision=2),
                          replace(evidence,expires_at=now-1), replace(evidence,body=b'{"card":true}')):
                with self.assertRaises(AccessDenied):
                    reader.browser_read(session,wrong)
            with self.assertRaises(AccessDenied):
                reader.browser_read(replace(session,account_id=str(uuid4())),evidence)
            current[0] = replace(scope,enabled=False)
            with self.assertRaises(AccessDenied):
                reader._publication_check()

    def test_witnessed_first_account_applies_to_the_empty_journal_once(self):
        self._witnessed_first_account_and_freeze()

    def test_shared_group_digest_survives_reopen_and_blocks_legacy_export(self):
        self._witnessed_first_account_and_freeze(shared=True)

    def test_second_shared_member_stages_only_after_first_ack(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True)

    def _witnessed_first_account_and_freeze(self, *, shared=False, extra_member=False):
        with TemporaryDirectory() as work, TemporaryDirectory() as witness, disposable_certificates() as certs:
            root = Path(work)
            desk_root, portal_root = root/"desk",root/"portal"
            journal = portal_root/"card-journal"
            workspace = desk_root/"card-journal"/"workspace"
            for folder in (desk_root,portal_root,journal,workspace.parent,workspace):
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
                ds,ps = (str(uuid4()) for _ in range(2))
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
                    self._check_empty_browser_baseline(marker,normal,binding,cred,tls,server,portal_root)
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
                          patch.object(BetaDataVersion,"__call__",return_value=True)):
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
                          patch.object(BetaDataVersion,"__call__",lambda adapter,packet:
                                       True if adapter.channel=="account" else marker._send(packet)),
                          ThreadPoolExecutor(max_workers=1) as pool):
                        before = examine()
                        self.assertEqual(before,([],[],[(0,)],[(0,1)]))
                        with self.assertRaises(AccessDenied):
                            _receive_first_card_account(request,snapshot,event,recipient,
                                SimpleNamespace(current=lambda:replace(scope,group_id=str(uuid4()))),
                                **args,deadline=monotonic()+5)
                        self.assertEqual(examine(),before)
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
                            else:
                                self.assertEqual(result,first_receipt)
                                self.assertEqual(delivery_high(store.db),1)
                        self.assertEqual(checked,[recipient,recipient])
                        self.assertEqual(len(compares),5)
                        self.assertEqual(examine(), ([(account,publisher,2,1)],[(publisher,group)],[(0,)],[(1,2)]))

                        from haos_card_offer import inspect_card_offer
                        from haos_normal_desktop_issue import freeze_fictional_desktop_card

                        card = profile.mutate("card.save",{"number":"700","name":"Beta territory"})["id"]
                        with profile.transaction():
                            original = profile.require("cards",card)
                            profile.put("cards",dict(original,geo_polygon=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]))
                        if shared:
                            with profile.transaction():
                                config = profile.require("settings","config")
                                profile.put("settings",dict(config,haos_portal_card_plan=[card]))
                        expected_offer = inspect_card_offer(profile,credentials,journal_writer,operator,
                                                             card_id=card,publisher_id=person)
                        status = freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                            publisher_id=person,expected=expected_offer,paper_removed=True,gate=gate,
                            portal_pointer=pointer,deadline=monotonic()+5,
                            shared_group=expected_offer.group_id if shared else None)
                        self.assertEqual(status,"awaiting_card_receipt")
                        self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],4)
                        if shared:
                            from distrikt.app.haos_shared_group_sender import (adopt_shared_group_receipt,
                                                                                prepare_shared_group_delivery)
                            from portal.haos_card_provision import read_card_slot
                            from portal.haos_shared_card_source import SharedCardSource
                            from portal.haos_targeted_reservation import decode_targeted_offer

                            attempt,offer,wire,group_request = prepare_shared_group_delivery(store,peers=desktop,
                                connection=client,credential_id=cred,witness_key=key)
                            with self.assertRaises(AccessDenied):
                                decode_targeted_offer(offer)
                            slot = read_card_slot(journal,role="portal",binding=binding)
                            receive = lambda value: SharedCardSource.from_shared_offer(value,offer,registry=normal,
                                binding=binding,credential_id=cred,slot=slot,scope=scope)
                            from portal.haos_card_delivery_transport import (read_shared_group_frames,
                                                                               send_shared_group_frames)

                            end = monotonic()+5
                            completed_send = pool.submit(send_shared_group_frames,client,offer=offer,
                                snapshot=wire,authorize=authorize,deadline=end)
                            checked_group = read_shared_group_frames(server,registry=normal,binding=binding,
                                credential_id=cred,tls=tls,slot=slot,scope=scope,deadline=end)
                            completed_send.result(timeout=5)
                            with self.assertRaises(AccessDenied):
                                checked_group.audience_under_witness(marker)
                            with self.assertRaises(AccessDenied):
                                raw = json.loads(wire)
                                raw["state"]["targeted_tail_sha256"] = "0"*64
                                receive(_pack(raw))
                            # Normal prepared bytes are the input to the
                            # same independent gate that witnessed Desktop.
                            from portal.haos_card_journal import _negotiate_portal_card_journal

                            end = monotonic()+5
                            waiting = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                authorize=authorize,deadline=end,local_journal=store._desktop_outbox.verify)
                            current_marker,_ = _negotiate_portal_card_journal(server,registry=normal,
                                binding=binding,credential_id=cred,tls=tls,deadline=end)
                            waiting.result(timeout=5)
                            with current_marker.desktop_offer(checked_group.snapshot["state"]):
                                self.assertEqual(checked_group.audience_under_witness(current_marker).group_id, group)
                            with self.assertRaises(AccessDenied):
                                checked_group.audience_under_witness(current_marker)
                            from portal.haos_card_delivery_transport import (
                                _receive_shared_group_reservation_frames, send_shared_group_reservation_frames)

                            def exchange_group():
                                deadline = monotonic()+5

                                def compare():
                                    marker = negotiate_congregation_card_marker("desktop",client,
                                        authorize=authorize,deadline=deadline,
                                        local_journal=store._desktop_outbox.verify)
                                    store._desktop_outbox._fixture_marker = marker.participant("desktop")
                                    return marker

                                waiting = pool.submit(send_shared_group_reservation_frames,client,offer=offer,
                                    snapshot=wire,request=group_request,authorize=authorize,
                                    compare_versions=compare,deadline=deadline)
                                _receive_shared_group_reservation_frames(server,registry=normal,binding=binding,
                                    credential_id=cred,tls=tls,witness_key=key,pin_scope=pin_for,deadline=deadline)
                                return waiting.result(timeout=5)

                            response,receipt,_ = exchange_group()
                            self.assertEqual(receipt["proof"]["ack"]["contiguous_sequence"],4)
                            self.assertEqual(receipt["proof"]["shared_offer_sha256"],sha256(offer).hexdigest())
                            self.assertNotIn("targeted_offer_sha256",receipt["proof"])
                            again_response,again_receipt,desktop_marker = exchange_group()
                            self.assertEqual((again_response,again_receipt),(response,receipt))
                            with closing(sqlite3.connect(target)) as db:
                                self.assertEqual(db.execute("SELECT group_id FROM c64_shared_groups").fetchall(),
                                                 [(group,)])
                                self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_reservations").fetchone()[0],1)
                                self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_reservation_recipients").fetchone()[0],0)
                            self.assertEqual(delivery_high(store.db),1)  # Lost response does not imply a Desktop ACK.
                            import hmac

                            bad_proof = dict(receipt["proof"],shared_offer_sha256="0"*64)
                            bad = {"proof":bad_proof,"signature":hmac.digest(key,_pack(bad_proof),"sha256").hex()}
                            with self.assertRaises((ValueError, AccessDenied, OutboxQuarantined)):
                                adopt_shared_group_receipt(attempt,response,bad,marker=desktop_marker,recheck=authorize)
                            self.assertEqual(delivery_high(store.db),1)
                            self.assertEqual(adopt_shared_group_receipt(attempt,response,receipt,
                                marker=desktop_marker,recheck=authorize),receipt["proof"]["ack"])
                            self.assertEqual(delivery_high(store.db),4)
                            if extra_member:
                                second = profile.mutate("publisher.save",{"name":"Fictional second publisher",
                                                                          "group":"Example"})["id"]
                                expected = select_publisher(profile,credentials,operator,settings,{"publisher_id":second})
                                stop = monotonic()+5
                                approved = journal_writer.approve_guarded(profile,credentials,operator,expected=expected,
                                    gate=gate,read_portal=lambda:pointer,deadline=stop)
                                with self.assertRaises((ValueError, AccessDenied, OutboxQuarantined)):
                                    stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                        publisher_id=second,gate=gate,portal_pointer=pointer,deadline=stop,shared_member=True)
                                journal_writer.record_portal_access(profile,credentials,operator,expected=expected,
                                    enable=True,gate=gate,read_portal=lambda:pointer,deadline=stop)
                                stage_normal_first_card_account(store,profile,credentials,journal_writer,operator,
                                    publisher_id=second,gate=gate,portal_pointer=pointer,deadline=stop,shared_member=True)
                                self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],5)
                                raw, = store.db.execute("SELECT body FROM d20_events WHERE sequence=5").fetchone()
                                self.assertEqual(json.loads(raw)["payload"]["account_id"],approved.account_id)
                                self.assertEqual(json.loads(raw)["payload"]["group_id"],group)
                                self.assertEqual(delivery_high(store.db),4)
                                from distrikt.app.assignment_sync import _accept_committed_ack
                                from distrikt.app.haos_shared_member_sender import prepare_shared_member_transfer
                                from portal.haos_shared_member_intake import accept_shared_member

                                attempt2,offer2,wire2,request2 = prepare_shared_member_transfer(store,peers=desktop,
                                    connection=client,credential_id=cred,witness_key=key)
                                second_scope = replace(scope,account_id=approved.account_id,publisher_id=approved.publisher_id)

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
                                    accept_shared_member(request2,offer2,wire2,scope=SimpleNamespace(current=lambda:scope),
                                                         **delivery)
                                from portal.haos_card_delivery_transport import _receive_shared_member_frames

                                @contextmanager
                                def pin_second(target):
                                    self.assertEqual((target.account_id,target.publisher_id,target.group_id),
                                                     (second_scope.account_id,second_scope.publisher_id,scope.group_id))
                                    yield SimpleNamespace(current=lambda:second_scope,before_receipt=authorize)

                                end2 = monotonic()+5

                                def compare_second():
                                    return negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                        deadline=end2,local_journal=store._desktop_outbox.verify)

                                waiting = pool.submit(
                                    send_shared_group_reservation_frames,client,offer=offer2,snapshot=wire2,request=request2,
                                    authorize=authorize,compare_versions=compare_second,deadline=end2)
                                _receive_shared_member_frames(server,registry=normal,binding=binding,credential_id=cred,
                                    tls=tls,witness_key=key,deadline=end2,pin_scope=pin_second)
                                accepted2,receipt2,dm = waiting.result(timeout=5)
                                self.assertEqual(receipt2["proof"]["ack"]["contiguous_sequence"],5)
                                self.assertEqual(delivery_high(store.db),4)
                                store._desktop_outbox._fixture_marker = dm.participant("desktop")
                                self.assertEqual(_accept_committed_ack(attempt2,accepted2,receipt2,recheck=authorize),
                                                 receipt2["proof"]["ack"])
                                self.assertEqual(delivery_high(store.db),5)
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertCountEqual(db.execute("SELECT account_id,enabled FROM accounts").fetchall(),
                                                          [(scope.account_id,1),(second_scope.account_id,1)])
                                    self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_reservations").fetchone()[0],1)
                            from distrikt.app.assignment_sync import _capture_snapshot
                            from portal.access_policy import Session
                            from portal.content_transport import VerifiedEnvelope
                            from portal.haos_shared_browser_read import open_shared_browser_read
                            from time import time
                            from datetime import datetime, timedelta, timezone

                            def browser_for(membership):
                                snapshot = _capture_snapshot(store,desktop,client,cred,shared_group=offer,
                                    owned_card_profile=True,terminal_return=True)
                                end = monotonic()+5
                                waiting = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                    authorize=authorize,deadline=end,local_journal=store._desktop_outbox.verify)
                                reader = open_shared_browser_read(_pack(snapshot),offer,registry=normal,
                                    binding=binding,credential_id=cred,tls=tls,connection=server,
                                    witness_key=key,read_live_scope=lambda:membership,deadline=end,allow_return=extra_member)
                                waiting.result(timeout=5)
                                session = Session(membership.account_id,membership.publisher_id,membership.installation_id,
                                                  membership.epoch_id,membership.revision,"authenticated")
                                stamp = int(time())
                                handle = str(uuid4())
                                browser = VerifiedEnvelope("cards.available",b"{}",sha256(b"{}").hexdigest(),
                                    handle,handle,handle,"sign","encrypt",membership.installation_id,membership.epoch_id,
                                    handle,membership.revision,BETA_ORIGIN,"server-sign","server-encrypt",handle,
                                    stamp,stamp+25,"request")
                                return reader,session,browser

                            def claim_for(summary,browser):
                                payload = _pack({**{k:summary[k] for k in ("card_id","generation","card_revision",
                                    "projection_revision")},"idempotency_key":str(uuid4())})
                                return replace(browser,operation="cards.claim",body=payload,
                                    payload_sha256=sha256(payload).hexdigest(),
                                    request_id=str(uuid4()),operation_id=str(uuid4()))

                            first,first_session,first_browser = browser_for(scope)
                            visible = first.browser_read(first_session,first_browser)
                            visible.final_check()
                            summary, = visible.result["cards"]
                            self.assertEqual(summary["number"],"700")
                            self.assertTrue({"addresses","street_lines","s12_front"}.isdisjoint(summary))
                            with self.assertRaises(AccessDenied):
                                first.browser_read(replace(first_session,account_id=str(uuid4())),first_browser)
                            reader,session,browser = browser_for(second_scope) if extra_member else (
                                first,first_session,first_browser)
                            self.assertEqual(reader.browser_read(session,browser).result,visible.result)
                            reauthorize = lambda:datetime.now(timezone.utc)+timedelta(seconds=5)
                            loan = reader._apply_committed_browser_action(session,claim_for(summary,browser),
                                                                          reauthorize=reauthorize)
                            self.assertIn("loan_id",loan)
                            self.assertEqual(reader.browser_read(session,browser).result,{"cards":[]})
                            assigned, = reader.browser_read(session,replace(browser,operation="cards.mine")).result["assignments"]
                            self.assertEqual(assigned["loan_id"],loan["loan_id"])
                            if extra_member:
                                first,first_session,first_browser = browser_for(scope)
                                self.assertEqual(first.browser_read(first_session,first_browser).result,{"cards":[]})
                                self.assertEqual(first.browser_read(first_session,replace(first_browser,
                                                 operation="cards.mine")).result,{"assignments":[]})
                                with self.assertRaises(AccessDenied):
                                    first._apply_committed_browser_action(first_session,claim_for(summary,first_browser),
                                                                          reauthorize=reauthorize)
                                with closing(sqlite3.connect(target)) as db:
                                    self.assertEqual(db.execute("SELECT account_id FROM c64_loans WHERE active=1").fetchall(),
                                                     [(second_scope.account_id,)])
                                from portal.card_delivery import REQUEST_KEYS

                                from distrikt.app.haos_shared_card_return import _exchange_shared_return
                                from haos_normal_desktop_issue import _record_adopted_card_progress, _portal_progress_state
                                from portal.haos_card_delivery_transport import _receive_shared_group_return_frames

                                def import_progress():
                                    stop = monotonic()+6

                                    def compare_return():
                                        observed = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                            deadline=stop,local_journal=store._desktop_outbox.verify)
                                        store._desktop_outbox._fixture_marker = observed.participant("desktop")
                                        return observed

                                    terminal = pool.submit(_exchange_shared_return,store,peers=desktop,connection=client,
                                        credential_id=cred,account_id=second_scope.account_id,authorize=authorize,
                                        compare_versions=compare_return,witness_key=key,deadline=stop,
                                        record_progress=lambda current:_record_adopted_card_progress(current,desk_root))
                                    _receive_shared_group_return_frames(server,registry=normal,binding=binding,
                                        credential_id=cred,tls=tls,witness_key=key,pin_scope=pin_second,deadline=stop)
                                    return terminal.result(timeout=6)

                                def action(operation, row, **fields):
                                    payload = _pack({**{k:row[k] for k in REQUEST_KEYS},
                                                     "idempotency_key":str(uuid4()),**fields})
                                    return replace(browser,operation=operation,body=payload,
                                        payload_sha256=sha256(payload).hexdigest(),
                                        request_id=str(uuid4()),operation_id=str(uuid4()))

                                retain = action("loans.retain",assigned)
                                keep = reader._apply_committed_browser_action(session,retain,reauthorize=reauthorize)
                                self.assertIs(keep["retained"],True)
                                self.assertEqual(keep["loan_id"],loan["loan_id"])
                                self.assertEqual(reader._apply_committed_browser_action(session,retain,
                                    reauthorize=reauthorize),keep)
                                self.assertEqual(import_progress()["contiguous_sequence"],2)
                                self.assertEqual(len(store.all("completions")),1)
                                self.assertIsNotNone(store.active_loan(card))
                                self.assertEqual(_portal_progress_state(desk_root,card)["state"],"retained")
                                self.assertEqual(import_progress()["contiguous_sequence"],2)
                                self.assertEqual(len(store.all("completions")),1)
                                reader,session,browser = browser_for(second_scope)
                                kept, = reader.browser_read(session,replace(browser,operation="cards.mine")).result["assignments"]
                                self.assertEqual(kept["loan_id"],loan["loan_id"])
                                self.assertEqual(kept["cycle_revision"],2)
                                returned = action("loans.return",kept,complete=False)
                                result = reader._apply_committed_browser_action(session,returned,reauthorize=reauthorize)
                                self.assertIs(result["closed"],True)
                                self.assertEqual(reader.browser_read(session,replace(browser,operation="cards.mine")).result,
                                                 {"assignments":[]})
                                self.assertEqual(reader.browser_read(session,browser).result,{"cards":[]})
                                self.assertEqual(import_progress()["contiguous_sequence"],3)
                                self.assertEqual(_portal_progress_state(desk_root,card)["state"],"returned")
                                from haos_normal_desktop_issue import _portal_report_state
                                from pdf_export import allocation_rows

                                paper_view = profile.state()
                                report = _portal_report_state(desk_root,paper_view)
                                self.assertEqual(len(report["loans"]),1)
                                self.assertEqual(len(report["completions"]),1)
                                self.assertTrue(report["loans"][0]["returned"])
                                self.assertFalse(any(row["card_id"] == card for row in paper_view["loans"]))
                                for category in report:
                                    paper_view[category] += report[category]
                                today = date.today()
                                year = today.year + int(today.month >= 9)
                                number = store.require("cards",card)["number"]
                                allocation, = [r for r in allocation_rows(paper_view,year) if r["number"] == number]
                                self.assertEqual(sum(row["completed"] is not None
                                    for row in allocation["allocations"]),1)
                                self.assertIsNone(store.active_loan(card))
                                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM main.d23_inbox").fetchone()[0],3)
                                self.assertEqual(len(store.all("completions")),1)
                        self.assertEqual(tuple(store.db.execute("SELECT ownership FROM d20_cards").fetchone()),
                                         ("reserved",))
                        with self.assertRaisesRegex(ValueError,"spærret for papir"):
                            profile.mutate("loan.issue",{"card_id":card,"publisher_id":person,"from_box":True})
                        self.assertIsNone(profile.active_loan(card))
                        free = profile.mutate("card.save",{"number":"701","name":"Still on paper"})["id"]
                        profile.mutate("loan.issue",{"card_id":free,"publisher_id":person,"from_box":True,
                                                     "date":date.today().isoformat()})
                        self.assertIsNotNone(profile.active_loan(free))
                        # A profile snapshot from before handoff lacks the
                        # marker in its row, but not the independent local fence.
                        restored = root/"restored-fictional-paper"
                        from haos_normal_desktop_issue import _paper_fence
                        with closing(Store(restored)) as earlier:
                            with earlier.transaction():
                                preimage = dict(profile.require("cards",card))
                                preimage.pop("haos_portal_hold")
                                earlier.put("cards",preimage)
                            earlier._haos_paper_fence = lambda card_id:_paper_fence(desk_root,card_id)
                            with self.assertRaisesRegex(ValueError,"spærret for papir"):
                                earlier.mutate("loan.issue",{"card_id":card,"from_box":True})

                    # The exact acknowledged prefix is still held locally after closing.
                    committed = first_receipt["commit_id"]
                with closing(open_fixture(workspace,contract_version="2.0.0")) as reopened:
                    if shared:
                        from desktop_outbox import journal_batch, targeted_offer
                        from portal.haos_shared_reservation import decode_shared_reservation
                        current = reopened._desktop_outbox.verify()
                        raw, = reopened.db.execute("SELECT binding FROM d20_targeted_recipients").fetchone()
                        self.assertEqual(decode_shared_reservation(raw).group_id, expected_offer.group_id)
                        self.assertEqual(current["targeted_tail_sha256"], sha256(raw).hexdigest())
                        self.assertEqual(reopened._desktop_outbox.targeted_delivery_status(), {})
                        with self.assertRaises((ValueError, AccessDenied, OutboxQuarantined)):
                            journal_batch(reopened.db,current,2,4)
                        with self.assertRaises((ValueError, AccessDenied, OutboxQuarantined)):
                            targeted_offer(reopened.db,current,2)
                    self.assertEqual(delivery_high(reopened.db),5 if extra_member else 4 if shared else 1)
                    self.assertEqual(reopened.db.execute("SELECT commit_id FROM d21_delivery WHERE first_sequence=1").fetchone()[0],
                                     committed)
