"""Normal empty Portal admits one real D66 commit on the paired card transport."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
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


class CatalogAdmissionFreshnessTests(unittest.TestCase):
    def test_expired_legacy_grant_and_changed_followup_scope_are_denied_before_receive(self):
        from contextvars import ContextVar
        from datetime import datetime, timedelta, timezone
        from unittest.mock import Mock
        from portal.haos_shared_card_intake import SharedCardIntake
        from portal.haos_shared_card_source import SharedCardSource

        now = datetime.now(timezone.utc)
        for fixture in (None, (False,)):
            with self.subTest(followup=fixture is not None):
                source = SharedCardSource.__new__(SharedCardSource)
                inbox = SharedCardIntake.__new__(SharedCardIntake)
                source._registry = inbox.registry = object()
                source.binding = inbox.binding = object()
                source.credential_id = inbox.credential_id = "fictional"
                source.group = Mock()
                source.batch = object()
                source.snapshot = {"state": {}, "events": [{"payload": {
                    "expires_at": (now-timedelta(seconds=1)).isoformat()}}]}
                source._fixture_followup = fixture
                inbox._fixture_followup = fixture is not None
                inbox._allow_browser_return = False
                inbox._shared_context = ContextVar("test_catalog_scope", default=None)
                inbox._shared_marker = SimpleNamespace(desktop_offer=lambda _: nullcontext())
                inbox.clock = lambda: now
                inbox.receive = Mock(side_effect=AssertionError("must not reach write"))
                initial = object()
                current = Mock(side_effect=(initial, initial if fixture is None else object()))

                with patch("portal.haos_shared_card_intake.encode_shared_group_offer",return_value=b"offer"):
                    with self.assertRaises(AccessDenied):
                        inbox.receive_shared_group(b"request",b"offer",connection=object(),source=source,
                            read_live_scope=current,deadline=monotonic()+2)
                self.assertEqual(current.call_count,2)
                inbox.receive.assert_not_called()
                self.assertIsNone(inbox._shared_context.get())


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

    def test_followup_group_draft_preserves_first_witness_and_active_loan(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,followup_group=True)

    def test_acknowledged_catalog_lists_same_actor_loans_without_foreign_rows(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,followup_group=True,same_actor=True)

    def test_ordinary_ack8_member_retains_and_returns_both_cards_with_desktop_reconcile(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,followup_group=True,
                                                same_actor=True,ordinary_both=True)

    def _witnessed_first_account_and_freeze(self, *, shared=False, extra_member=False, followup_group=False,
                                            same_actor=False,ordinary_both=False):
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

                            # The ordinary candidate is a one-offer adapter,
                            # not a general digital folder. A genuinely
                            # eligible second card must fail without changing
                            # either committed journal or either paper card.
                            unoffered = profile.mutate("card.save",{
                                "number":"702","name":"Second fictional territory"})["id"]
                            with profile.transaction():
                                second_card = profile.require("cards",unoffered)
                                profile.put("cards",dict(second_card,geo_polygon=[
                                    [9.754,55.55],[9.756,55.55],[9.756,55.553]]))
                                config = profile.require("settings","config")
                                profile.put("settings",dict(config,haos_portal_card_plan=[card,unoffered]))
                            second_offer = inspect_card_offer(profile,credentials,journal_writer,operator,
                                card_id=unoffered,publisher_id=person)
                            desktop_before = store._desktop_outbox.verify()
                            portal_before = examine()
                            original_fence = (desk_root/"paper-handoff.json").read_bytes()
                            source_before = profile.require("cards",unoffered)
                            with self.assertRaises((ValueError,AccessDenied,OutboxQuarantined,FileExistsError)):
                                freeze_fictional_desktop_card(store,profile,credentials,journal_writer,operator,
                                    publisher_id=person,expected=second_offer,paper_removed=True,gate=gate,
                                    portal_pointer=pointer,deadline=monotonic()+5,shared_group=expected_offer.group_id)
                            self.assertEqual(store._desktop_outbox.verify(),desktop_before)
                            self.assertEqual(examine(),portal_before)
                            self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),original_fence)
                            self.assertEqual(profile.require("cards",unoffered),source_before)
                            self.assertIsNone(profile.require("cards",unoffered).get("haos_portal_hold"))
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

                                observed_progress_markers = []

                                def import_progress():
                                    stop = monotonic()+6

                                    def compare_return():
                                        observed = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                            deadline=stop,local_journal=store._desktop_outbox.verify)
                                        store._desktop_outbox._fixture_marker = observed.participant("desktop")
                                        observed_progress_markers.append(observed)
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

                                # A catalog-only migration advances the actual
                                # already paired witness, preserving the active
                                # loan, its retain receipt, and Portal's journal.
                                from haos_offer_catalog_state import (
                                    CATALOG_V1,STATE_FIELD,migrate_group_offer_catalog,read_group_offer_catalog)
                                from scripts.ltm2_fictional_pair_marker import PairMarker
                                from portal.haos_offer_activation import (
                                    PAPER_STAGED_FILE,STAGED_FILE,agree_readonly_catalog,prepare_catalog_slot_floor,
                                    read_prepared_catalog_slot_floor,prepare_legacy_paper_floor,
                                    read_prepared_legacy_paper_floor)
                                from haos_normal_desktop_issue import _mirror_legacy_paper_fence,_paper_fence
                                from portal.haos_card_provision import SLOT_FILE
                                from portal.haos_card_journal import _open_portal_card_snapshot

                                deadline = monotonic()+8
                                pending = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                    authorize=authorize,deadline=deadline,local_journal=store._desktop_outbox.verify)
                                portal_marker,_ = _negotiate_portal_card_journal(server,registry=normal,
                                    binding=binding,credential_id=cred,tls=tls,deadline=deadline)
                                progress_marker = pending.result(timeout=5)
                                store._desktop_outbox._fixture_marker = progress_marker.participant("desktop")

                                def authorize_portal():
                                    self.assertEqual(normal.transport_binding(server,
                                        local_pin=tls.local_pin(server,binding=binding,credential_id=cred),
                                        binding=binding),cred)
                                    return binding

                                def portal_checkpoint():
                                    with _open_portal_card_snapshot(normal,binding) as (_,latest):
                                        return latest()

                                desktop_folder = workspace.parent
                                desktop_scope = dict(role="desktop",binding=binding,marker=progress_marker,
                                    authorize=authorize,current=store._desktop_outbox.verify,deadline=deadline)
                                portal_scope = dict(role="portal",binding=binding,marker=portal_marker,
                                    authorize=authorize_portal,current=portal_checkpoint,deadline=deadline)
                                asked = pool.submit(agree_readonly_catalog,client,
                                    slot=read_card_slot(desktop_folder,role="desktop",binding=binding),**desktop_scope)
                                portal_capability = agree_readonly_catalog(server,
                                    slot=read_card_slot(journal,role="portal",binding=binding),**portal_scope)
                                desktop_capability = asked.result(timeout=7)
                                self.assertEqual(desktop_capability,portal_capability)
                                desktop_scope["capability"] = desktop_capability
                                portal_scope["capability"] = portal_capability
                                for folder,selected in ((desktop_folder,desktop_scope),(journal,portal_scope)):
                                    original_bytes = (folder/SLOT_FILE).read_bytes()
                                    staged = prepare_catalog_slot_floor(folder,**selected)
                                    self.assertEqual(staged["publication"],"disabled")
                                    self.assertEqual((folder/SLOT_FILE).read_bytes(),original_bytes)
                                    self.assertEqual(read_prepared_catalog_slot_floor(folder,**selected),staged)
                                    wrong = dict(selected,capability=replace(selected["capability"],
                                        portal=(selected["capability"].portal[0]+1,selected["capability"].portal[1])))
                                    with self.assertRaises(AccessDenied):
                                        read_prepared_catalog_slot_floor(folder,**wrong)
                                    # Use the actual legacy slot parser on an
                                    # independent copy, not an installed role.
                                    test_slot = root/("test-old-"+selected["role"])
                                    test_slot.mkdir(mode=0o700)
                                    old_path = test_slot/SLOT_FILE
                                    old_path.touch(mode=0o600)
                                    old_path.write_bytes(original_bytes)
                                    self.assertEqual(read_card_slot(test_slot,role=selected["role"],binding=binding),
                                        read_card_slot(folder,role=selected["role"],binding=binding))
                                    old_path.write_bytes((folder/STAGED_FILE).read_bytes())
                                    with self.assertRaises(AccessDenied):
                                        read_card_slot(test_slot,role=selected["role"],binding=binding)
                                self.assertEqual(_mirror_legacy_paper_fence(desk_root,opt_in="paper-holds-v1"),card)
                                floor = prepare_legacy_paper_floor(desk_root,**desktop_scope)
                                self.assertEqual(floor["legacy_hold"]["card_id"],card)
                                self.assertEqual(floor["paper_writes"],"disabled")
                                self.assertEqual(read_prepared_legacy_paper_floor(desk_root,**desktop_scope),floor)
                                self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),original_fence)
                                # The legacy implementation of the actual
                                # paper check must also fail closed offline.
                                old_paper = root/"test-old-paper"
                                old_paper.mkdir(mode=0o700)
                                legacy_path = old_paper/"paper-handoff.json"
                                legacy_path.touch(mode=0o600)
                                legacy_path.write_bytes(original_fence)
                                self.assertTrue(_paper_fence(old_paper,card))
                                self.assertFalse(_paper_fence(old_paper,unoffered))
                                legacy_path.write_bytes((desk_root/PAPER_STAGED_FILE).read_bytes())
                                for checked in (card,unoffered):
                                    with self.assertRaises(OutboxQuarantined):
                                        _paper_fence(old_paper,checked)
                                from portal.haos_card_provision import CATALOG_PAUSE_FILE
                                from portal.haos_offer_cutover import _plan,_replace_exact,catalog_cutover
                                from portal.assignment_inbox import _mark

                                def portal_checkpoint_during_cutover():
                                    # The guarded DB is sampled read-only under
                                    # the migration's owner lock; its installed
                                    # legacy slot must remain unavailable.
                                    with closing(sqlite3.connect(target.as_uri()+"?mode=ro",uri=True)) as db:
                                        db.execute("BEGIN")
                                        value = _mark(db)
                                        self.assertEqual(value,_read_guard(guard))
                                        return value

                                original_portal_checkpoint = _read_guard(guard)
                                original_desktop_checkpoint = store._desktop_outbox.verify()
                                boot_snapshot = _pack(_capture_snapshot(store,desktop,client,cred,
                                    shared_group=offer,owned_card_profile=True,terminal_return=True))
                                deadline = monotonic()+25
                                cutover_desktop = dict(desktop_scope,deadline=deadline,
                                    account_binding=lambda:second_scope.binding,
                                    quiesce=lambda:store._desktop_outbox.lock)
                                cutover_portal = dict(portal_scope,deadline=deadline,
                                    current=portal_checkpoint_during_cutover,
                                    account_binding=lambda:second_scope.binding,quiesce=nullcontext)
                                txn = str(uuid4())
                                self.assertEqual(second_scope.binding.contract_version,"1.0.0")
                                wrong_account = dict(cutover_desktop,account_binding=lambda:replace(
                                    second_scope.binding,epoch_id=str(uuid4())))
                                with self.assertRaises(AccessDenied):
                                    _plan(desk_root,txn,wrong_account,pause=True)
                                self.assertFalse((desktop_folder/CATALOG_PAUSE_FILE).exists())
                                prepared_d = _plan(desk_root,txn,cutover_desktop,pause=True)
                                prepared_p = _plan(portal_root,txn,cutover_portal,pause=True)
                                # Stop just after Desktop's paper barrier is
                                # committed. Neither installed slot was changed.
                                path,before,candidate = prepared_d[3][0]
                                _replace_exact(path,before=before,after=candidate)
                                with self.assertRaises(OutboxQuarantined):
                                    _paper_fence(desk_root,unoffered)
                                for folder,selected in ((desktop_folder,cutover_desktop),(journal,cutover_portal)):
                                    with self.assertRaises(AccessDenied):
                                        read_card_slot(folder,role=selected["role"],binding=binding)
                                self.assertEqual((journal/SLOT_FILE).read_bytes(),prepared_p[3][0][1])
                                self.assertEqual(store._desktop_outbox.verify(),original_desktop_checkpoint)
                                self.assertEqual(_read_guard(guard),original_portal_checkpoint)

                                def cutover_pair(action):
                                    peer = pool.submit(catalog_cutover,client,desk_root,transaction=txn,
                                                      action=action,scope=cutover_desktop)
                                    p = catalog_cutover(server,portal_root,transaction=txn,
                                                        action=action,scope=cutover_portal)
                                    return peer.result(timeout=8),p

                                for result in cutover_pair("install"):
                                    self.assertEqual(result["outcome"],"installed-readonly")
                                    self.assertEqual(result["publication"],"disabled")
                                for folder,selected in ((desktop_folder,cutover_desktop),(journal,cutover_portal)):
                                    self.assertTrue((folder/CATALOG_PAUSE_FILE).is_file())
                                    self.assertEqual((folder/SLOT_FILE).read_bytes(),(folder/STAGED_FILE).read_bytes())
                                    with self.assertRaises(AccessDenied):
                                        read_card_slot(folder,role=selected["role"],binding=binding)
                                from portal.haos_offer_reader_boot import (
                                    _journal,open_catalog_readonly_slot,prepare_catalog_reader_boot)
                                from portal.haos_shared_card_source import SharedCardSource

                                def stage_boot(root_path,link,selected):
                                    return prepare_catalog_reader_boot(link,root_path,transaction=txn,
                                        scope=selected,opt_in="fictional-readonly-trial")

                                def boot(root_path,link,selected):
                                    with open_catalog_readonly_slot(link,root_path,transaction=txn,
                                            scope=selected,opt_in="fictional-readonly-trial") as (opened,verify_lease):
                                        verify_lease()
                                        self.assertEqual(opened["role"],selected["role"])
                                        if selected["role"]=="portal":
                                            from portal.haos_shared_card_intake import SharedCardIntake
                                            with self.assertRaises(AccessDenied):
                                                SharedCardIntake(registry=normal,binding=binding,credential_id=cred,
                                                    slot=opened,tls=tls,witness_key=key,marker=portal_marker)
                                            boot_source = SharedCardSource.from_shared_offer(boot_snapshot,offer,
                                                registry=normal,binding=binding,credential_id=cred,slot=opened,
                                                scope=second_scope,acknowledged=True)
                                            with portal_marker.desktop_offer(boot_source.snapshot["state"]):
                                                self.assertEqual(boot_source.audience_under_witness(portal_marker).card_id,
                                                                 loan["card_id"])
                                        return (opened["desktop_stream"],opened["portal_stream"])

                                with self.assertRaises((OSError,ValueError,AccessDenied)):
                                    boot(portal_root,server,cutover_portal)
                                staged = pool.submit(stage_boot,desk_root,client,cutover_desktop)
                                portal_boot = stage_boot(portal_root,server,cutover_portal)
                                self.assertEqual(staged.result(timeout=8),portal_boot)
                                self.assertEqual(portal_boot["publication"],"disabled")
                                # A missing receipt on one role cannot turn its staged bytes into a lease.
                                receipt_path = _journal(portal_root,txn)
                                backup = receipt_path.with_name(receipt_path.name+".fixture-backup")
                                receipt_path.replace(backup)
                                with self.assertRaises((OSError,ValueError,AccessDenied)):
                                    boot(portal_root,server,cutover_portal)
                                backup.replace(receipt_path)
                                desktop_boot = pool.submit(boot,desk_root,client,cutover_desktop)
                                self.assertEqual(boot(portal_root,server,cutover_portal),desktop_boot.result(timeout=8))

                                from portal.haos_card_startup import _dispatch_catalog_reader_probe
                                from portal.haos_offer_startup_trial import _CATALOG_READER_PROBE,FictionalCatalogStartupTrial
                                from portal.haos_reviewed_browser_lease import HAOSReviewedBrowserLease
                                from portal.haos_card_delivery_transport import _frame as boot_frame
                                from portal.haos_peer_transport import _read as read_boot_opcode

                                trial = FictionalCatalogStartupTrial(txn,lambda link,verify,end:
                                    dict(cutover_portal,authorize=verify,deadline=end))
                                transport_inputs = dict(registry=normal,binding=binding,credential_id=cred,tls=tls)

                                def launch_probe(app, *, end):
                                    client.sendall(_CATALOG_READER_PROBE)
                                    opcode = bytes(read_boot_opcode(server,len(_CATALOG_READER_PROBE),end))
                                    return _dispatch_catalog_reader_probe(opcode,server,server=app,
                                        inputs=transport_inputs,authorize=authorize_portal,deadline=end)

                                with self.assertRaises(AccessDenied):
                                    launch_probe(SimpleNamespace(),end=monotonic()+2)
                                inactive = SimpleNamespace(_login=SimpleNamespace(
                                    _reviewed_card_lease=HAOSReviewedBrowserLease()))
                                with self.assertRaises(AccessDenied):
                                    launch_probe(SimpleNamespace(runtime=inactive,_fictional_catalog_startup_trial=trial),
                                                 end=monotonic()+2)

                                def join_trial(end):
                                    with open_catalog_readonly_slot(client,desk_root,transaction=txn,
                                          scope=dict(cutover_desktop,deadline=end),opt_in="fictional-readonly-trial"):
                                        boot_frame(client,b"T",8*1024*1024,end,offer)
                                        boot_frame(client,b"O",8*1024*1024,end,boot_snapshot)

                                def wait_for_browser(lease,approval,end):
                                    with self.assertRaises(AccessDenied):
                                        with lease.provide(approval,end):
                                            self.fail("Startup probe must not serve browser content")

                                with ThreadPoolExecutor(max_workers=4) as probe_workers:
                                    absent_lease = HAOSReviewedBrowserLease()
                                    absent = SimpleNamespace(runtime=SimpleNamespace(_login=SimpleNamespace(
                                        _reviewed_card_lease=absent_lease)),_fictional_catalog_startup_trial=trial)
                                    browser_jobs = [probe_workers.submit(wait_for_browser,absent_lease,
                                                                         second_scope,monotonic()+1)]
                                    with absent_lease._changed:
                                        self.assertTrue(absent_lease._changed.wait_for(
                                            lambda:absent_lease._pending is not None,timeout=.5))
                                    with self.assertRaises((AccessDenied,OSError,TimeoutError)):
                                        launch_probe(absent,end=monotonic()+.25)
                                    for approval,allowed in ((replace(second_scope,group_id=str(uuid4())),False),
                                                             (second_scope,True)):
                                        end = monotonic()+4
                                        lease = HAOSReviewedBrowserLease()
                                        app = SimpleNamespace(runtime=SimpleNamespace(_login=SimpleNamespace(
                                            _reviewed_card_lease=lease)),_fictional_catalog_startup_trial=trial)
                                        browser_jobs.append(probe_workers.submit(wait_for_browser,lease,approval,end))
                                        with lease._changed:
                                            self.assertTrue(lease._changed.wait_for(lambda:lease._pending is not None,timeout=1))
                                        # The opcode starts the exact normal private startup dispatch.
                                        client.sendall(_CATALOG_READER_PROBE)
                                        opcode = bytes(read_boot_opcode(server,len(_CATALOG_READER_PROBE),end))
                                        peer = probe_workers.submit(join_trial,end)
                                        if allowed:
                                            self.assertTrue(_dispatch_catalog_reader_probe(opcode,server,server=app,
                                                inputs=transport_inputs,authorize=authorize_portal,deadline=end))
                                            self.assertEqual(boot_frame(client,b"A",1,end),b"1")
                                        else:
                                            with self.assertRaises(AccessDenied):
                                                _dispatch_catalog_reader_probe(opcode,server,server=app,
                                                    inputs=transport_inputs,authorize=authorize_portal,deadline=end)
                                        peer.result(timeout=4)
                                    for job in browser_jobs:
                                        job.result(timeout=5)
                                read_lease = HAOSReviewedBrowserLease()
                                browser_app = SimpleNamespace(runtime=SimpleNamespace(_login=SimpleNamespace(
                                    _reviewed_card_lease=read_lease)),_fictional_catalog_startup_trial=replace(
                                    trial,browser_reads=True))
                                browser_end = monotonic()+4

                                def own_worker():
                                    current_scope = [second_scope]
                                    with read_lease.provide(second_scope,browser_end,owner_recheck=lambda:current_scope[0]) as opened:
                                        stamp = int(time())
                                        own_proof = replace(browser,operation="cards.mine",issued_at=stamp,expires_at=stamp+20)
                                        with self.assertRaises(AccessDenied):
                                            opened.browser_read(first_session,own_proof)
                                        own = opened.browser_read(session,own_proof)
                                        own.final_check()
                                        self.assertEqual([row["loan_id"] for row in own.result["assignments"]],[loan["loan_id"]])
                                        with self.assertRaises(AccessDenied):
                                            opened._apply_committed_browser_action(session,claim_for(summary,own_proof),
                                                reauthorize=reauthorize)
                                        current_scope[0] = replace(second_scope,enabled=False)
                                        with self.assertRaises(AccessDenied):
                                            own.final_check()
                                        return own

                                with ThreadPoolExecutor(max_workers=2) as browser_workers:
                                    browser_job = browser_workers.submit(own_worker)
                                    with read_lease._changed:
                                        self.assertTrue(read_lease._changed.wait_for(lambda:read_lease._pending is not None,timeout=1))
                                    client.sendall(_CATALOG_READER_PROBE)
                                    opcode = bytes(read_boot_opcode(server,len(_CATALOG_READER_PROBE),browser_end))
                                    peer = browser_workers.submit(join_trial,browser_end)
                                    self.assertTrue(_dispatch_catalog_reader_probe(opcode,server,server=browser_app,
                                        inputs=transport_inputs,authorize=authorize_portal,deadline=browser_end))
                                    self.assertEqual(boot_frame(client,b"A",1,browser_end),b"1")
                                    peer.result(timeout=4)
                                    late_result = browser_job.result(timeout=4)
                                    with self.assertRaises(AccessDenied):
                                        late_result.final_check()
                                self.assertEqual(store._desktop_outbox.verify(),original_desktop_checkpoint)
                                self.assertEqual(_read_guard(guard),original_portal_checkpoint)
                                with self.assertRaises(OutboxQuarantined):
                                    _paper_fence(desk_root,card)
                                for result in cutover_pair("rollback"):
                                    self.assertEqual(result["outcome"],"legacy-restored")
                                with self.assertRaises(AccessDenied):
                                    boot(portal_root,server,cutover_portal)
                                # Simulate interruption after both restored
                                # bytes/receipts, but before Portal unpaused.
                                from portal.haos_offer_activation import _stage_owned_bytes
                                _stage_owned_bytes(journal,CATALOG_PAUSE_FILE,_pack(prepared_p[2]))
                                with self.assertRaises(AccessDenied):
                                    read_card_slot(journal,role="portal",binding=binding)
                                self.assertFalse((desktop_folder/CATALOG_PAUSE_FILE).exists())
                                for result in cutover_pair("rollback"):
                                    self.assertEqual(result["outcome"],"legacy-restored")
                                self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),original_fence)
                                self.assertTrue(_paper_fence(desk_root,card))
                                self.assertFalse(_paper_fence(desk_root,unoffered))
                                for folder,selected,original in ((desktop_folder,cutover_desktop,prepared_d),
                                                                  (journal,cutover_portal,prepared_p)):
                                    self.assertFalse((folder/CATALOG_PAUSE_FILE).exists())
                                    self.assertEqual((folder/SLOT_FILE).read_bytes(),original[3][-1][1])
                                    read_card_slot(folder,role=selected["role"],binding=binding)
                                with self.assertRaises(AccessDenied):
                                    _plan(desk_root,txn,cutover_desktop,pause=True)
                                self.assertEqual(store._desktop_outbox.verify(),original_desktop_checkpoint)
                                self.assertEqual(_read_guard(guard),original_portal_checkpoint)
                                old_desktop,old_entries = read_group_offer_catalog(store,
                                    marker=progress_marker,deadline=deadline)
                                self.assertNotIn(STATE_FIELD,old_desktop)
                                self.assertEqual(len(old_entries),1)
                                self.assertEqual(old_entries[0].card_id,loan["card_id"])
                                old_pair = {role:pointer.copy() for role,pointer in progress_marker._pair.items()}
                                old_portal = _read_guard(journal/".d21-guard.json")
                                before_loan = store.active_loan(card)
                                with self.assertRaises(OutboxQuarantined):
                                    migrate_group_offer_catalog(store,marker=progress_marker,
                                        opt_in="none",deadline=deadline)
                                if not same_actor:
                                    upgraded = migrate_group_offer_catalog(store,marker=progress_marker,
                                        opt_in=CATALOG_V1,deadline=deadline)
                                    self.assertIn(STATE_FIELD,upgraded)
                                    self.assertEqual(upgraded["stream_sequence"],old_desktop["stream_sequence"])
                                    self.assertEqual(progress_marker._pair["portal"],old_pair["portal"])
                                    self.assertEqual(_read_guard(journal/".d21-guard.json"),old_portal)
                                    self.assertEqual(store.active_loan(card),before_loan)
                                    self.assertEqual(read_group_offer_catalog(store,marker=progress_marker,
                                        deadline=deadline),(upgraded,old_entries))
                                    self.assertEqual(migrate_group_offer_catalog(store,marker=progress_marker,
                                        opt_in=CATALOG_V1,deadline=deadline),upgraded)
                                    # The preparations were exact to the former
                                    # pair; neither can silently admit it again.
                                    for folder,selected in ((desktop_folder,desktop_scope),(journal,portal_scope)):
                                        with self.assertRaises(AccessDenied):
                                            read_prepared_catalog_slot_floor(folder,**selected)
                                if followup_group:
                                    from haos_normal_catalog_issue import stage_operator_catalog_group
                                    from desktop_outbox import shared_group_offer
                                    from portal.haos_shared_reservation import decode_shared_group_offer

                                    before_portal = _read_guard(guard)
                                    before_first = store.active_loan(card)
                                    self.assertIsNotNone(before_first)
                                    lab_marker = PairMarker(marker._send,writer_role="desktop")
                                    lab_marker.resume(store._desktop_outbox.verify(),before_portal)
                                    store._desktop_outbox._fixture_marker = lab_marker.participant("desktop")
                                    expected_next = inspect_card_offer(profile,credentials,journal_writer,operator,
                                        card_id=unoffered,publisher_id=person)
                                    selection = dict(marker=lab_marker,binding=binding,peers=desktop,
                                        connection=client,credential_id=cred,expected=expected_next,publisher_id=person,
                                        gate=gate,portal_pointer=pointer,deadline=monotonic()+7,peer_scope=scope)
                                    with self.assertRaises((AccessDenied,OutboxQuarantined)):
                                        stage_operator_catalog_group(store,profile,credentials,journal_writer,operator,
                                            **selection,paper_removed=True)
                                    with self.assertRaises((AccessDenied,OutboxQuarantined)):
                                        stage_operator_catalog_group(store,profile,credentials,journal_writer,operator,
                                            **selection,paper_removed=False,publication_opt_in="isolated-catalog-offer-v2")
                                    from scripts.ltm2_fictional_next_group import (
                                        capture_fictional_followup_snapshot,open_fictional_acknowledged_group)
                                    from distrikt.app.haos_shared_group_sender import shared_group_request
                                    from portal.haos_shared_card_intake import SharedCardIntake
                                    from portal.haos_shared_card_source import SharedCardSource
                                    from portal.haos_card_delivery_transport import _frame

                                    def followup_inbox(*, allow_return=False):
                                        end = monotonic()+6
                                        hello = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                            authorize=authorize,deadline=end,local_journal=store._desktop_outbox.verify)
                                        other,_ = _negotiate_portal_card_journal(server,registry=normal,binding=binding,
                                            credential_id=cred,tls=tls,deadline=end)
                                        sender_marker = hello.result(timeout=5)
                                        return SharedCardIntake(registry=normal,binding=binding,credential_id=cred,
                                            slot=slot,tls=tls,witness_key=key,marker=other,fixture_followup=True,
                                            allow_browser_return=allow_return),end,sender_marker

                                    from haos_normal_catalog_issue import DesktopCatalogIssueArm,observe_catalog_issue_ready
                                    from haos_normal_desktop_issue import bind_fictional_card_issue
                                    from server import Server
                                    from profile_routes import ProfileRuntime
                                    import http.client
                                    from threading import Thread

                                    issued = {}
                                    def readiness():
                                        return observe_catalog_issue_ready(store,marker=lab_marker,binding=binding,
                                            portal_guard=_read_guard(guard),authorize=authorize,deadline=monotonic()+4)

                                    def publication_entry(ready,*,token,publisher_id,expected):
                                        nonlocal lab_marker
                                        require_exact = dict(selection,expected=expected,publisher_id=publisher_id,deadline=monotonic()+7)
                                        self.assertEqual(expected,expected_next)
                                        proposed = stage_operator_catalog_group(store,profile,credentials,journal_writer,token,
                                            **require_exact,paper_removed=True,publication_opt_in="isolated-catalog-offer-v2")
                                        next_group,next_batch = decode_shared_group_offer(proposed,card_pair=binding)
                                        self.assertEqual(next_group.group_id,group)
                                        first_group,_ = decode_shared_group_offer(offer,card_pair=binding)
                                        self.assertNotEqual(next_group.card_id,first_group.card_id)
                                        self.assertEqual((next_batch["from_sequence"],next_batch["to_sequence"]),(6,8))
                                        current = store._desktop_outbox.verify()
                                        self.assertEqual(shared_group_offer(store.db,current,2),offer)
                                        self.assertEqual(store.active_loan(card),before_first)
                                        self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),original_fence)
                                        self.assertTrue(_paper_fence(desk_root,unoffered))
                                        self.assertEqual(_read_guard(guard),before_portal)
                                        self.assertEqual(delivery_high(store.db),5)
                                        with self.assertRaises(OutboxQuarantined):
                                            shared_group_offer(store.db,current,6,pending=True)

                                        wire = capture_fictional_followup_snapshot(store,desktop,client,cred,marker=lab_marker)
                                        before_portal_loans = None
                                        with closing(sqlite3.connect(target)) as db:
                                            before_portal_loans = db.execute("SELECT * FROM c64_loans").fetchall()

                                        def check_old_card(inbox, end):
                                            _frame(client,b"X",8*1024*1024,end,wire)
                                            remote = _frame(server,b"X",8*1024*1024,end)
                                            with self.assertRaises(AccessDenied):
                                                SharedCardSource.from_shared_offer(remote,offer,registry=normal,binding=binding,
                                                    credential_id=cred,slot=slot,scope=second_scope,acknowledged=True)
                                            old = open_fictional_acknowledged_group(remote,offer,proposed,inbox=inbox,
                                                live_scope=lambda:second_scope,connection=server,deadline=end)
                                            stamp = int(time())
                                            mine_proof = replace(browser,operation="cards.mine",issued_at=stamp,expires_at=stamp+25)
                                            result = old.browser_read(session,mine_proof)
                                            result.final_check()
                                            self.assertEqual(len(result.result["assignments"]),1)
                                            self.assertEqual(result.result["assignments"][0]["loan_id"],loan["loan_id"])
                                            self.assertEqual(old.browser_read(session,replace(mine_proof,
                                                             operation="cards.available")).result,{"cards":[]})
                                            return result.result

                                        pending_inbox,until,_ = followup_inbox()
                                        previously_visible = check_old_card(pending_inbox,until)
                                        from distrikt.app.haos_normal_catalog_issue import (
                                            adopt_operator_catalog_receipt,send_operator_catalog_draft)
                                        from portal.haos_card_startup import _dispatch_catalog_publication
                                        from portal.haos_offer_publish_trial import CATALOG_GROUP_PUBLISH,FictionalCatalogPublishTrial

                                        @contextmanager
                                        def publish_scope(account,deadline):
                                            self.assertEqual(account,second_scope.account_id)
                                            yield lambda:second_scope

                                        app = SimpleNamespace(_fictional_catalog_publish_trial=FictionalCatalogPublishTrial(
                                            publish_scope,key))
                                        publish_opt = "isolated-catalog-offer-v2"
                                        with self.assertRaises(AccessDenied):
                                            _dispatch_catalog_publication(CATALOG_GROUP_PUBLISH,server,server=SimpleNamespace(),
                                                inputs=transport_inputs,authorize=authorize_portal,deadline=monotonic()+1)

                                        def send_catalog():
                                            end = monotonic()+6
                                            sender = pool.submit(send_operator_catalog_draft,store,peers=desktop,connection=client,
                                                credential_id=cred,witness_key=key,marker=lab_marker,old_offer=offer,offer=proposed,
                                                actor=second_scope,authorize=authorize,deadline=end,publication_opt_in=publish_opt)
                                            opcode = bytes(read_boot_opcode(server,len(CATALOG_GROUP_PUBLISH),end))
                                            self.assertTrue(_dispatch_catalog_publication(opcode,server,server=app,
                                                inputs=transport_inputs,authorize=authorize_portal,deadline=end))
                                            return sender.result(timeout=6)

                                        request_next,response,saved_guard,proof = send_catalog()
                                        self.assertEqual(request_next,shared_group_request(next_batch,ps))
                                        self.assertEqual(proof["proof"]["ack"]["contiguous_sequence"],8)
                                        self.assertEqual(proof["proof"]["shared_offer_sha256"],sha256(proposed).hexdigest())
                                        _,_,lab_marker = followup_inbox()
                                        store._desktop_outbox._fixture_marker = lab_marker.participant("desktop")
                                        self.assertEqual(send_catalog(),(request_next,response,saved_guard,proof))
                                        self.assertEqual(delivery_high(store.db),5)  # Lost response does not imply adoption.
                                        lost_inbox,until,sender_marker = followup_inbox()
                                        self.assertEqual(sender_marker._pair["portal"]["revision"],proof["proof"]["guard_revision"])
                                        self.assertEqual(check_old_card(lost_inbox,until),previously_visible)
                                        with closing(sqlite3.connect(target)) as db:
                                            self.assertEqual(db.execute("SELECT * FROM c64_loans").fetchall(),before_portal_loans)
                                            self.assertEqual(set(db.execute(
                                                "SELECT card_id,group_id FROM c64_shared_groups").fetchall()),
                                                {(first_group.card_id,group),(next_group.card_id,group)})
                                        def adopt(candidate):
                                            return adopt_operator_catalog_receipt(store,peers=desktop,connection=client,
                                                credential_id=cred,request=request_next,response=response,offer=proposed,
                                                receipt=candidate,witness_key=key,portal_guard=saved_guard,
                                                marker=sender_marker,authorize=authorize,publication_opt_in=publish_opt)
                                        with self.assertRaises((ValueError,AccessDenied,OutboxQuarantined)):
                                            adopt(dict(proof=dict(proof["proof"],guard_db_sha256="0"*64),
                                                       signature=proof["signature"]))
                                        self.assertEqual(delivery_high(store.db),5)
                                        self.assertEqual(adopt(proof),proof["proof"]["ack"])
                                        self.assertEqual(delivery_high(store.db),8)
                                        self.assertEqual(store.active_loan(card),before_first)
                                        issued.update(proposed=proposed,first_group=first_group,next_group=next_group,next_batch=next_batch,
                                                      sender_marker=sender_marker,previously_visible=previously_visible)
                                        return proof["proof"]["ack"]

                                    receipt_key = desk_root/"card-startup-receipt.key"
                                    if not receipt_key.exists():
                                        receipt_key.write_bytes(key)
                                        receipt_key.chmod(0o600)
                                    with Server(("127.0.0.1",0),profile) as operator_server:
                                        operator_server.accounts=credentials
                                        operator_server.profiles=ProfileRuntime(operator_server,credentials)
                                        from haos_publisher_selection import bind_haos_publisher_selection
                                        bind_haos_publisher_selection(operator_server,desk_root)
                                        bind_fictional_card_issue(operator_server,desk_root)
                                        browser_http = Thread(target=operator_server.serve_forever,
                                            kwargs={"poll_interval":0.1},daemon=True)
                                        browser_http.start()

                                        def http_post(path,body,*,csrf=True,method="POST"):
                                            browser_conn = http.client.HTTPConnection(*operator_server.server_address,timeout=22)
                                            headers={"Content-Type":"application/json","Cookie":
                                                f"{operator_server.profiles.cookie}={operator}"}
                                            if csrf:
                                                headers["X-Distrikt-Token"]=operator_server.profiles.csrf(operator)
                                            try:
                                                browser_conn.request(method,path,body=_pack(body) if method=="POST" else None,headers=headers)
                                                reply=browser_conn.getresponse()
                                                return reply.status,json.loads(reply.read())
                                            finally:
                                                browser_conn.close()

                                        from contextlib import ExitStack
                                        from importlib import import_module

                                        desktop_sender = import_module("distrikt.app.haos_reviewed_card_sender")
                                        desktop_workspace = import_module("distrikt.app.haos_card_workspace")
                                        desktop_registry = import_module("distrikt.app.haos_peer_registry")
                                        version_module = import_module("portal.haos_version_gate")
                                        peer_module = import_module("portal.haos_peer_transport")
                                        from portal.haos_offer_publish_config import catalog_followup_requested
                                        from portal.haos_card_startup import _dispatch_catalog_publication
                                        from portal.haos_offer_publish_trial import FictionalCatalogPublishTrial,CATALOG_GROUP_PROBE

                                        @contextmanager
                                        def owned_profile_scope(account,deadline):
                                            self.assertEqual(account,scope.account_id)
                                            yield lambda:scope

                                        publish_app = SimpleNamespace(_fictional_catalog_publish_trial=
                                            FictionalCatalogPublishTrial(owned_profile_scope,key))

                                        @contextmanager
                                        def owned_workspace(connection,*,peers,credential_id,deadline):
                                            def compare():
                                                compared = negotiate_congregation_card_marker("desktop",connection,
                                                    local_journal=store._desktop_outbox.verify,authorize=authorize,deadline=deadline)
                                                store._desktop_outbox._fixture_marker = compared.participant("desktop")
                                                issued["sender_marker"] = compared
                                                return compared
                                            initial = compare()
                                            store._haos_card_exchange = (connection,peers,credential_id,authorize,compare,initial)
                                            yield store

                                        def dispatch_peer(exchange,*,deadline):
                                            def portal_side():
                                                self.assertEqual(bytes(_read(server,len(CATALOG_GROUP_PROBE),deadline)),
                                                                 CATALOG_GROUP_PROBE)
                                                return _dispatch_catalog_publication(CATALOG_GROUP_PROBE,server,
                                                    server=publish_app,inputs=dict(registry=normal,binding=binding,
                                                    credential_id=cred,tls=tls),authorize=authorize_portal,deadline=deadline)
                                            reading = pool.submit(portal_side)
                                            try:
                                                result = exchange(client,peers=desktop,credential_id=cred,
                                                                  witness_key=key,deadline=deadline)
                                            finally:
                                                self.assertTrue(reading.result(timeout=7))
                                            if delivery_high(store.db)==8:
                                                current = store._desktop_outbox.verify()
                                                proposed = shared_group_offer(store.db,current,6,followup=True)
                                                next_group,next_batch = decode_shared_group_offer(proposed,card_pair=binding)
                                                first_group,_ = decode_shared_group_offer(offer,card_pair=binding)
                                                issued.update(proposed=proposed,next_group=next_group,next_batch=next_batch,
                                                              first_group=first_group)
                                            return result

                                        stack = ExitStack()
                                        if same_actor:
                                            stack.enter_context(patch.object(desktop_sender,"_run_pending_exchange",dispatch_peer))
                                            stack.enter_context(patch.object(desktop_workspace,"_open_haos_desktop_card_store",owned_workspace))
                                            stack.enter_context(patch.object(desktop_registry,"HAOSDesktopPeerRegistry",lambda:
                                                SimpleNamespace(transport_credential=lambda:cred,binding=lambda _:scope.binding)))
                                            stack.enter_context(patch.object(version_module.HAOSVersionGate,"load",return_value=gate))
                                            stack.enter_context(patch.object(peer_module,"read_verified_portal_pointer",return_value=pointer))
                                        try:
                                            selection_payload={"card_id":unoffered,"publisher_id":person,
                                                               "catalog_followup":True}
                                            self.assertFalse(operator_server.haos_catalog_issue_available())
                                            status,before_state = http_post("/api/state",None,method="GET")
                                            self.assertEqual(status,200)
                                            self.assertNotIn("can_issue_catalog_followup",before_state["settings"]["portal_setup"])
                                            self.assertNotEqual(http_post("/api/portal/card-preview",selection_payload)[0],200)
                                            if same_actor:
                                                enable = catalog_followup_requested({"fictional_catalog_followup":True,
                                                    "congregation_peer_transport":True},paired_fictional=True)
                                                self.assertTrue(enable)
                                                bind_fictional_card_issue(operator_server,desk_root,catalog_followup_opt_in=enable)
                                                self.assertFalse(operator_server.haos_catalog_issue_available())
                                                self.assertIsNotNone(operator_server.haos_catalog_prepare())
                                                self.assertEqual(store._desktop_outbox.verify()[STATE_FIELD]["watermark"],5)
                                                self.assertEqual(_read_guard(guard),before_portal)
                                                self.assertEqual(store.active_loan(card),before_first)
                                            else:
                                                operator_server.haos_catalog_issue_arm = DesktopCatalogIssueArm(
                                                    readiness,publication_entry)
                                            status,armed_state = http_post("/api/state",None,method="GET")
                                            self.assertEqual(status,200)
                                            self.assertIs(armed_state["settings"]["portal_setup"]["can_issue_catalog_followup"],True)
                                            self.assertEqual(http_post("/api/portal/card-preview",selection_payload,csrf=False)[0],403)
                                            status,preview=http_post("/api/portal/card-preview",selection_payload)
                                            self.assertEqual(status,200,preview)
                                            self.assertEqual(preview["group"],"Example")
                                            self.assertNotEqual(http_post("/api/portal/card-issue",dict(
                                                confirmation=preview["confirmation"],paper_removed=False))[0],200)
                                            self.assertFalse(_paper_fence(desk_root,unoffered))
                                            if same_actor and os.environ.get("LTM_G41_EXPIRED_CATALOG_PROOF")=="1":
                                                from time import sleep

                                                first_event = json.loads(store.db.execute(
                                                    "SELECT body FROM main.d20_events WHERE sequence=1").fetchone()[0])
                                                expires = datetime.fromisoformat(
                                                    first_event["payload"]["expires_at"].replace("Z","+00:00"))
                                                seconds = (expires-datetime.now(timezone.utc)).total_seconds()
                                                self.assertLessEqual(seconds,60)
                                                self.assertFalse(_paper_fence(desk_root,unoffered))
                                                sleep(max(0,seconds)+.1)
                                                self.assertGreater(datetime.now(timezone.utc),expires)
                                                # Preview again, after expiry: never reuse or retry a write.
                                                status,preview=http_post("/api/portal/card-preview",selection_payload)
                                                self.assertEqual(status,200,preview)
                                            self.assertEqual(http_post("/api/portal/card-issue",dict(
                                                confirmation=preview["confirmation"],paper_removed=True)),
                                                (200,{"status":"received"}))
                                            status,after_state = http_post("/api/state",None,method="GET")
                                            self.assertEqual(status,200)
                                            self.assertNotIn("can_issue_catalog_followup",after_state["settings"]["portal_setup"])
                                            displayed = {row["id"]:row for row in after_state["cards"]}
                                            self.assertEqual(displayed[unoffered]["haos_portal_publication"],"group")
                                            self.assertIs(displayed[unoffered]["haos_paper_blocked"],True)
                                            self.assertIs(displayed[card]["haos_paper_blocked"],True)
                                            self.assertNotEqual(http_post("/api/portal/card-issue",dict(
                                                confirmation=preview["confirmation"],paper_removed=True))[0],200)
                                        finally:
                                            operator_server.shutdown()
                                            browser_http.join(3)
                                            stack.close()
                                    proposed,first_group,next_group,next_batch,sender_marker = (
                                        issued[k] for k in ("proposed","first_group","next_group","next_batch","sender_marker"))
                                    acknowledged = capture_fictional_followup_snapshot(store,desktop,client,cred,marker=sender_marker)
                                    def selected(membership,second):
                                        fresh,end,_ = followup_inbox()
                                        _frame(client,b"X",8*1024*1024,end,acknowledged)
                                        return open_fictional_acknowledged_group(_frame(server,b"X",8*1024*1024,end),
                                            offer,proposed,inbox=fresh,live_scope=lambda:membership,connection=server,
                                            deadline=end,second=second)
                                    if same_actor:
                                        from scripts.ltm2_fictional_next_group import read_fictional_catalog_list
                                        from portal.haos_offer_action_trial import apply_verified_catalog_action
                                        from portal.haos_offer_action_successor import (reserve_scoped_successor,
                                            settle_scoped_portal_intent,verify_scoped_successor)
                                        def actor_pair(membership):
                                            fresh,end,_ = followup_inbox()
                                            return tuple(open_fictional_acknowledged_group(acknowledged,offer,proposed,
                                                inbox=fresh,live_scope=lambda:membership,connection=server,
                                                deadline=end,second=second) for second in (False,True))
                                        readers = actor_pair(second_scope)
                                        stamp = int(time())
                                        actor_evidence = replace(browser,issued_at=stamp,expires_at=stamp+25)
                                        ready = read_fictional_catalog_list(readers,session,actor_evidence)
                                        second_summary, = ready.result["cards"]
                                        self.assertEqual(second_summary["card_id"],next_group.card_id)
                                        ready.final_check()
                                        claim_evidence = claim_for(second_summary,actor_evidence)
                                        claim_plan,_ = reserve_scoped_successor(session,claim_evidence,readers=readers)
                                        from distrikt.app.haos_reviewed_browser_peer import _answer_reviewed_read
                                        from portal.haos_card_startup import _BROWSER_READ,_serve_ack_catalog_reader
                                        from portal.haos_offer_ack_browser import CATALOG_ACK_BROWSER

                                        mine_evidence = replace(actor_evidence,operation="cards.mine")
                                        def acknowledged_browser(action_evidence=None):
                                            ack_lease = HAOSReviewedBrowserLease()
                                            ack_end = monotonic()+6
                                            def worker():
                                                with ack_lease.provide(second_scope,ack_end) as opened:
                                                    if action_evidence is not None:
                                                        from portal.haos_reviewed_browser_intent import ReviewedHAOSIntentAdmission

                                                        admission = ReviewedHAOSIntentAdmission.__new__(ReviewedHAOSIntentAdmission)
                                                        admission._owner = SimpleNamespace(_reviewed_card_reader=opened)
                                                        admission._db = SimpleNamespace(in_transaction=True)
                                                        admission._clock = lambda:datetime.now(timezone.utc)
                                                        idem,_ = admission._candidate(session,action_evidence)
                                                        self.assertEqual(idem,json.loads(action_evidence.body)["idempotency_key"])
                                                        with self.assertRaises(AccessDenied):
                                                            admission._candidate(first_session,action_evidence)
                                                        self.assertIsNone(opened.progress_account)
                                                        return opened._apply_committed_browser_action(session,action_evidence,
                                                                                                     reauthorize=reauthorize)
                                                    issued_at = int(time())
                                                    fresh_read = replace(mine_evidence,issued_at=issued_at,expires_at=issued_at+20)
                                                    result = opened.browser_read(session,fresh_read)
                                                    result.final_check()
                                                    with self.assertRaises(AccessDenied):
                                                        opened._apply_committed_browser_action(session,claim_evidence,
                                                                                               reauthorize=reauthorize)
                                                    return result

                                            with ThreadPoolExecutor(max_workers=2) as workers:
                                                browser_reply = workers.submit(worker)
                                                with ack_lease._changed:
                                                    self.assertTrue(ack_lease._changed.wait_for(
                                                        lambda:ack_lease._pending is not None,timeout=1))
                                                with patch.object(desktop_workspace,"_open_haos_desktop_card_store",owned_workspace):
                                                    sender = workers.submit(_answer_reviewed_read,client,peers=desktop,
                                                        credential_id=cred,witness_key=key,deadline=ack_end)
                                                    self.assertEqual(bytes(_read(server,len(_BROWSER_READ),ack_end)),_BROWSER_READ)
                                                    with ack_lease.claim(ack_end) as approved:
                                                        accepted,serve,until = approved
                                                        server.sendall(b"1")
                                                        read_marker,_ = _negotiate_portal_card_journal(server,
                                                            registry=normal,binding=binding,credential_id=cred,tls=tls,deadline=until)
                                                        self.assertEqual(_frame(server,b"T",8*1024*1024,until),CATALOG_ACK_BROWSER)
                                                        _serve_ack_catalog_reader(server,scope=accepted,serve=serve,marker=read_marker,
                                                            witness_key=key,authorize=authorize_portal,deadline=until,
                                                            writable=action_evidence is not None,**transport_inputs)
                                                    self.assertEqual(sender.result(timeout=6),True if action_evidence is None
                                                        else ("catalog_progress_ready",second_scope.account_id))
                                                return browser_reply.result(timeout=6)

                                        claimed = acknowledged_browser(claim_evidence)
                                        self.assertEqual(acknowledged_browser(claim_evidence),claimed)
                                        own = acknowledged_browser()
                                        self.assertEqual({row["loan_id"] for row in own.result["assignments"]},
                                                         {loan["loan_id"],claimed["loan_id"]})
                                        with self.assertRaises(AccessDenied):
                                            read_fictional_catalog_list(readers,first_session,mine_evidence)
                                        other = read_fictional_catalog_list(actor_pair(scope),first_session,
                                            replace(first_browser,operation="cards.mine",issued_at=stamp,expires_at=stamp+25))
                                        other.final_check()
                                        self.assertEqual(other.result,{"assignments":[]})
                                        from distrikt.app.desktop_inbox import _prepare_committed_portal_poll,adopt_portal_poll,high
                                        from desktop_outbox import canonical,digest
                                        cursor = high(store.db)
                                        self.assertEqual(cursor,2)
                                        prior = tuple(raw.encode() for raw, in store.db.execute(
                                            "SELECT envelope FROM main.d23_inbox ORDER BY sequence"))
                                        fresh,end,_ = followup_inbox()
                                        second_source = open_fictional_acknowledged_group(acknowledged,offer,proposed,
                                            inbox=fresh,live_scope=lambda:second_scope,connection=server,
                                            deadline=end,second=True)._source
                                        body = {"receive_after":{"stream_id":ps,"sequence":0},"max_events":cursor+1}
                                        poll_request = canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
                                            security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,
                                            endpoint="/v1/sync/exchange",occurred_at=next_batch["events"][-1]["occurred_at"],
                                            payload_sha256=digest(body),body=body,
                                            **{k:str(uuid4()) for k in ("request_id","operation_id","idempotency_key")}))
                                        poll = _prepare_committed_portal_poll(store,desktop,client,cred,poll_request,
                                            witness_key=key,recheck=authorize)
                                        _frame(client,b"Q",8192,end,poll_request)
                                        received_poll = _frame(server,b"Q",8192,end)
                                        bad_prefix = tuple([canonical(dict(json.loads(prior[0]),event_id=str(uuid4()))),prior[1]])
                                        before_poll = _read_guard(guard)
                                        with self.assertRaises(AccessDenied):
                                            fresh._poll_fixture_followup_progress(received_poll,connection=server,
                                                source=second_source,recheck=second_source.check,prior=bad_prefix)
                                        self.assertEqual(_read_guard(guard),before_poll)
                                        response,suffix = fresh._poll_fixture_followup_progress(received_poll,
                                            connection=server,source=second_source,recheck=second_source.check,prior=prior)
                                        _frame(server,b"E",8*1024*1024,end,response)
                                        _frame(server,b"R",16384,end,_pack(suffix))
                                        imported_response = _frame(client,b"E",8*1024*1024,end)
                                        imported_receipt = json.loads(_frame(client,b"R",16384,end))
                                        _,_,desktop_progress_marker = followup_inbox()
                                        from scripts.ltm2_fictional_pair_marker import _pointer
                                        committed_poll = _read_guard(guard)
                                        self.assertEqual(desktop_progress_marker._pair["portal"],_pointer("portal",committed_poll))
                                        self.assertEqual(committed_poll["db_sha256"],imported_receipt["proof"]["guard_db_sha256"])
                                        self.assertEqual(committed_poll["state"]["revision"],imported_receipt["proof"]["guard_revision"])
                                        store._desktop_outbox._fixture_marker = desktop_progress_marker.participant("desktop")
                                        self.assertEqual(adopt_portal_poll(poll,imported_response,imported_receipt)["contiguous_sequence"],3)
                                        self.assertEqual(store.active_loan(card),before_first)
                                        adopted_second = store.active_loan(unoffered)
                                        self.assertIsNotNone(adopted_second)
                                        envelope, = store.db.execute("SELECT envelope FROM main.d23_inbox WHERE sequence=3").fetchone()
                                        claim_event = json.loads(envelope)
                                        self.assertEqual(claim_event["payload"]["loan_id"],claimed["loan_id"])
                                        self.assertEqual(verify_scoped_successor(claim_plan,claim_event,stream=ps,sequence=3),
                                                         claim_event["event_id"])
                                        with self.assertRaises(AccessDenied):
                                            verify_scoped_successor(claim_plan,dict(claim_event,request_id=str(uuid4())),
                                                                    stream=ps,sequence=3)
                                        self.assertEqual(high(store.db),3)
                                        self.assertEqual(adopt_portal_poll(poll,imported_response,imported_receipt)["contiguous_sequence"],3)
                                        if ordinary_both:
                                            from distrikt.app.haos_ack_catalog_reconcile import fetch_ack_catalog_progress
                                            from portal.haos_offer_ack_reconcile import (
                                                ACK_CATALOG_PROGRESS,receive_ack_catalog_progress)
                                            from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name

                                            first_hold,second_hold = (desk_root/"paper-handoff.json",
                                                desk_root/_PAPER_HOLDS_V1/_card_hold_name(unoffered))
                                            fences = (first_hold.read_bytes(),second_hold.read_bytes())
                                            id_first,id_second = loan["loan_id"],claimed["loan_id"]

                                            def exact_operation(operation,loan_id,**fields):
                                                current = acknowledged_browser().result["assignments"]
                                                own_row, = [row for row in current if row["loan_id"]==loan_id]
                                                request = action(operation,own_row,**fields)
                                                now = int(time())
                                                return replace(request,issued_at=now,expires_at=now+25)

                                            first_keep = exact_operation("loans.retain",id_first)
                                            keep_first = acknowledged_browser(first_keep)
                                            self.assertTrue(keep_first["retained"])
                                            self.assertEqual(acknowledged_browser(first_keep),keep_first)
                                            self.assertTrue(acknowledged_browser(exact_operation(
                                                "loans.retain",id_second))["retained"])
                                            self.assertTrue(acknowledged_browser(exact_operation(
                                                "loans.return",id_first,complete=False))["closed"])
                                            self.assertEqual([row["loan_id"] for row in
                                                acknowledged_browser().result["assignments"]],[id_second])
                                            self.assertTrue(acknowledged_browser(exact_operation(
                                                "loans.return",id_second,complete=False))["closed"])
                                            self.assertEqual(acknowledged_browser().result["assignments"],[])

                                            def both_progress(exchange,*,deadline):
                                                def portal_progress():
                                                    self.assertEqual(bytes(_read(server,len(ACK_CATALOG_PROGRESS),deadline)),
                                                                     ACK_CATALOG_PROGRESS)
                                                    receive_ack_catalog_progress(server,scope_for=lambda account,deadline:
                                                        lambda:second_scope,registry=normal,binding=binding,credential_id=cred,
                                                        tls=tls,witness_key=key,authorize=authorize_portal,deadline=deadline)
                                                pending = pool.submit(portal_progress)
                                                result = exchange(client,peers=desktop,credential_id=cred,
                                                                  witness_key=key,deadline=deadline)
                                                pending.result(timeout=6)
                                                return result

                                            with (patch.object(desktop_sender,"_run_pending_exchange",both_progress),
                                                  patch.object(desktop_workspace,"_open_haos_desktop_card_store",owned_workspace)):
                                                self.assertEqual(fetch_ack_catalog_progress(second_scope.account_id,
                                                    deadline=monotonic()+7)["contiguous_sequence"],7)
                                                self.assertEqual(fetch_ack_catalog_progress(second_scope.account_id,
                                                    deadline=monotonic()+7)["contiguous_sequence"],7)
                                            self.assertEqual((first_hold.read_bytes(),second_hold.read_bytes()),fences)
                                            self.assertTrue(_paper_fence(desk_root,card))
                                            self.assertTrue(_paper_fence(desk_root,unoffered))
                                            self.assertIsNone(store.active_loan(card))
                                            self.assertIsNone(store.active_loan(unoffered))
                                            store.close()
                                            with closing(open_fixture(workspace,contract_version="2.0.0",
                                                      fixture_marker=issued["sender_marker"].participant("desktop"))) as reopened:
                                                self.assertEqual(high(reopened.db),7)
                                                self.assertIsNone(reopened.active_loan(card))
                                                self.assertIsNone(reopened.active_loan(unoffered))
                                            return
                                        from portal.haos_offer_activation_floor import (
                                            FLOOR,_PREPARED,record_catalog_activation_floor,verify_live_catalog_floor)
                                        floor_inbox,_,desktop_progress_marker = followup_inbox()
                                        floor_manifest = store._desktop_outbox.verify()["card_offer_catalog"]
                                        expected_floor = dict(desktop_stream=ds,portal_stream=ps,
                                            watermark=floor_manifest["watermark"],catalog_sha256=floor_manifest["sha256"])
                                        floor_txn = str(uuid4())
                                        floor_common = dict(binding=binding,account_binding=lambda:second_scope.binding,
                                            expected=expected_floor)
                                        stop = monotonic()+13
                                        desk_floor = dict(floor_common,role="desktop",marker=desktop_progress_marker,
                                            authorize=authorize,current=store._desktop_outbox.verify,
                                            quiesce=lambda:store._desktop_outbox.lock,deadline=stop)
                                        portal_floor = dict(floor_common,role="portal",marker=floor_inbox._shared_marker,
                                            authorize=authorize_portal,current=portal_checkpoint_during_cutover,
                                            quiesce=nullcontext,deadline=stop)
                                        opt = "fictional-catalog-floor-v2"
                                        with self.assertRaises((AccessDenied,OSError,TimeoutError)):
                                            record_catalog_activation_floor(server,portal_root,transaction=floor_txn,
                                                scope=dict(portal_floor,deadline=monotonic()+1),opt_in=opt)
                                        self.assertTrue((journal/_PREPARED).is_file())
                                        self.assertFalse((journal/FLOOR).exists())
                                        self.assertFalse((workspace.parent/FLOOR).exists())
                                        def establish_floor():
                                            other = pool.submit(record_catalog_activation_floor,client,desk_root,
                                                transaction=floor_txn,scope=desk_floor,opt_in=opt)
                                            proof = record_catalog_activation_floor(server,portal_root,
                                                transaction=floor_txn,scope=portal_floor,opt_in=opt)
                                            self.assertEqual(other.result(timeout=5),proof)
                                            return proof
                                        floor_digest = establish_floor()
                                        self.assertEqual(floor_digest,establish_floor())
                                        other = pool.submit(verify_live_catalog_floor,client,desk_root,
                                            transaction=floor_txn,scope=desk_floor,opt_in=opt)
                                        self.assertEqual(verify_live_catalog_floor(server,portal_root,transaction=floor_txn,
                                            scope=portal_floor,opt_in=opt),floor_digest)
                                        self.assertEqual(other.result(timeout=5),floor_digest)
                                        with self.assertRaises(AccessDenied):
                                            verify_live_catalog_floor(server,portal_root,transaction=floor_txn,
                                                scope=dict(portal_floor,expected=dict(expected_floor,catalog_sha256="0"*64)),
                                                opt_in=opt)
                                        self.assertEqual((journal/FLOOR).read_bytes(),(workspace.parent/FLOOR).read_bytes())
                                        with self.assertRaises(AccessDenied):
                                            record_catalog_activation_floor(server,portal_root,transaction=str(uuid4()),
                                                scope=portal_floor,opt_in=opt)
                                        self.assertEqual(_read_guard(guard),committed_poll)
                                        from portal.haos_offer_forward_trial import catalog_forward_receipt,_RECEIPT

                                        def exchange_forward(desk_scope,portal_scope,portal_owner,*,advance):
                                            options = dict(transaction=floor_txn,selected=next_group.card_id,
                                                other=first_group.card_id,sequence=3,advance=advance)
                                            desktop_result = pool.submit(catalog_forward_receipt,client,desk_root,
                                                owner=store,scope=desk_scope,**options)
                                            portal_result = catalog_forward_receipt(server,portal_root,owner=portal_owner,
                                                scope=portal_scope,**options)
                                            self.assertEqual(desktop_result.result(timeout=5),portal_result)
                                            return portal_result

                                        exchange_forward(desk_floor,portal_floor,floor_inbox,advance=False)
                                        store._desktop_outbox._fixture_marker = desktop_progress_marker.participant("desktop")
                                        action_wire = capture_fictional_followup_snapshot(store,desktop,client,cred,
                                            marker=desktop_progress_marker)
                                        def action_pair():
                                            writable,end,_ = followup_inbox(allow_return=True)
                                            return tuple(open_fictional_acknowledged_group(action_wire,offer,proposed,
                                                inbox=writable,live_scope=lambda:second_scope,connection=server,
                                                deadline=end,second=second) for second in (False,True))

                                        def fresh_evidence(evidence):
                                            # A new fictional browser envelope for this check, not an
                                            # extension of the earlier browser's expired grant. Keep
                                            # the original intent and idempotency key for replay tests.
                                            stamp = int(time())
                                            return replace(evidence,issued_at=stamp,expires_at=stamp+25)

                                        scoped = action_pair()
                                        old_row, = [row for row in own.result["assignments"] if row["loan_id"]==loan["loan_id"]]
                                        new_row, = [row for row in own.result["assignments"] if row["loan_id"]==claimed["loan_id"]]
                                        with self.assertRaises(AccessDenied):
                                            scoped[1]._apply_committed_browser_action(session,fresh_evidence(action("loans.retain",old_row)),
                                                reauthorize=reauthorize)
                                        second_keep = fresh_evidence(action("loans.retain",new_row))
                                        with self.assertRaises(AccessDenied):
                                            apply_verified_catalog_action(scoped,first_session,second_keep,reauthorize=reauthorize)
                                        scoped = action_pair()
                                        keep_plan,_ = reserve_scoped_successor(session,second_keep,readers=scoped)
                                        kept_second = acknowledged_browser(second_keep)
                                        self.assertIs(kept_second["retained"],True)
                                        self.assertEqual(kept_second["loan_id"],claimed["loan_id"])
                                        scoped = action_pair()
                                        advanced = read_fictional_catalog_list(scoped,session,fresh_evidence(mine_evidence))
                                        second_row, = [row for row in advanced.result["assignments"] if row["loan_id"]==claimed["loan_id"]]
                                        self.assertEqual(second_row["cycle_revision"],2)
                                        self.assertEqual([row for row in advanced.result["assignments"]
                                                          if row["loan_id"]==loan["loan_id"]],[old_row])
                                        second_return = fresh_evidence(action("loans.return",second_row,complete=False))
                                        scoped = action_pair()
                                        return_plan,_ = reserve_scoped_successor(session,second_return,readers=scoped)
                                        self.assertIs(acknowledged_browser(second_return)["closed"],True)
                                        self.assertIs(acknowledged_browser(second_return)["closed"],True)
                                        scoped = action_pair()
                                        self.assertEqual(apply_verified_catalog_action(tuple(reversed(scoped)),session,fresh_evidence(retain),
                                            reauthorize=reauthorize),keep)
                                        wrong_card_revision = dict(old_row,card_revision=old_row["card_revision"]+1)
                                        with self.assertRaises(AccessDenied):
                                            apply_verified_catalog_action(scoped,session,
                                                fresh_evidence(action("loans.return",wrong_card_revision,complete=False)),reauthorize=reauthorize)
                                        final_live = read_fictional_catalog_list(scoped,session,fresh_evidence(mine_evidence))
                                        final_live.final_check()
                                        self.assertEqual(final_live.result["assignments"],[old_row])
                                        self.assertEqual(store.active_loan(card),before_first)
                                        closing_inbox,end,_ = followup_inbox()
                                        ordinary_sources = tuple(open_fictional_acknowledged_group(action_wire,offer,
                                            proposed,inbox=closing_inbox,live_scope=lambda:second_scope,connection=server,
                                            deadline=end,second=second)._source for second in (False,True))
                                        from portal.haos_offer_ack_progress import check_ack_catalog_progress

                                        from distrikt.app.haos_ack_catalog_reconcile import fetch_ack_catalog_progress
                                        from portal.haos_offer_ack_reconcile import ACK_CATALOG_PROGRESS,receive_ack_catalog_progress

                                        def progress_exchange(exchange,*,deadline):
                                            def portal_progress():
                                                self.assertEqual(bytes(_read(server,len(ACK_CATALOG_PROGRESS),deadline)),
                                                                 ACK_CATALOG_PROGRESS)
                                                receive_ack_catalog_progress(server,scope_for=lambda account,deadline:
                                                    lambda:second_scope,registry=normal,binding=binding,credential_id=cred,
                                                    tls=tls,witness_key=key,authorize=authorize_portal,deadline=deadline)
                                            waiting = pool.submit(portal_progress)
                                            result = exchange(client,peers=desktop,credential_id=cred,witness_key=key,deadline=deadline)
                                            waiting.result(timeout=6)
                                            return result

                                        with (patch.object(desktop_sender,"_run_pending_exchange",progress_exchange),
                                              patch.object(desktop_workspace,"_open_haos_desktop_card_store",owned_workspace)):
                                            self.assertEqual(fetch_ack_catalog_progress(second_scope.account_id,
                                                deadline=monotonic()+7)["contiguous_sequence"],5)
                                            self.assertEqual(fetch_ack_catalog_progress(second_scope.account_id,
                                                deadline=monotonic()+7)["contiguous_sequence"],5)
                                        lifecycle = [json.loads(raw) for raw, in store.db.execute(
                                            "SELECT envelope FROM main.d23_inbox ORDER BY sequence")]
                                        self.assertEqual(len(lifecycle),5)
                                        wrong = lifecycle[:]
                                        wrong[-1] = dict(wrong[-1],payload=dict(wrong[-1]["payload"],generation=99))
                                        with self.assertRaises(AccessDenied):
                                            check_ack_catalog_progress(wrong,ordinary_sources,stream=ps)
                                        desktop_progress_marker = issued["sender_marker"]
                                        committed_terminal = _read_guard(guard)
                                        self.assertEqual(desktop_progress_marker._pair["portal"],_pointer("portal",committed_terminal))
                                        self.assertEqual(store.active_loan(card),before_first)
                                        self.assertIsNone(store.active_loan(unoffered))
                                        terminal_events = store.db.execute("SELECT sequence,envelope FROM main.d23_inbox WHERE sequence>3 ORDER BY sequence").fetchall()
                                        for plan,(seq,raw) in zip((keep_plan,return_plan),terminal_events,strict=True):
                                            event = json.loads(raw)
                                            self.assertEqual(verify_scoped_successor(plan,event,stream=ps,sequence=seq),event["event_id"])
                                            with self.assertRaises(AccessDenied):
                                                verify_scoped_successor(plan,event,stream=ps,sequence=seq+1)
                                        action_wire = capture_fictional_followup_snapshot(store,desktop,client,cred,
                                            marker=desktop_progress_marker)
                                        landed = action_pair()[1]
                                        for plan,event,seq in ((claim_plan,claim_event,3),*
                                                ((plan,json.loads(raw),seq) for plan,(seq,raw) in
                                                 zip((keep_plan,return_plan),terminal_events,strict=True))):
                                            durable_action = settle_scoped_portal_intent(plan,reader=landed,event=event,
                                                                                         sequence=seq)
                                            self.assertEqual(settle_scoped_portal_intent(plan,reader=landed,event=event,
                                                                                       sequence=seq),durable_action)
                                        successor_inbox,_,desktop_progress_marker = followup_inbox()
                                        child_stop = monotonic()+16
                                        desk_child = dict(desk_floor,marker=desktop_progress_marker,deadline=child_stop)
                                        portal_child = dict(portal_floor,marker=successor_inbox._shared_marker,deadline=child_stop)
                                        from portal.haos_offer_paired_action_receipt import action_pair_receipt,confirm_paired_action
                                        def finish_action(plan,seq):
                                            remote = pool.submit(confirm_paired_action,client,desk_root,scope=desk_child,
                                                plan=plan,sequence=seq,desktop_store=store)
                                            local = confirm_paired_action(server,portal_root,scope=portal_child,plan=plan,
                                                sequence=seq)
                                            self.assertEqual(remote.result(timeout=5),local)
                                            return local
                                        action_ids = [finish_action(plan,seq) for seq,plan in
                                                      enumerate((claim_plan,keep_plan,return_plan),3)]
                                        action_pair_receipt(desk_root,return_plan).unlink()
                                        self.assertTrue(action_pair_receipt(portal_root,return_plan).is_file())
                                        self.assertEqual(finish_action(return_plan,5),action_ids[-1])
                                        self.assertEqual(action_pair_receipt(desk_root,return_plan).read_bytes(),
                                                         action_pair_receipt(portal_root,return_plan).read_bytes())
                                        with self.assertRaises(AccessDenied):
                                            verify_live_catalog_floor(server,portal_root,transaction=floor_txn,
                                                scope=portal_child,opt_in=opt)
                                        # Re-observe committed child pointers; the first role's receipt alone
                                        # cannot advance the trial and exact retry must restore its peer.
                                        child = exchange_forward(desk_child,portal_child,successor_inbox,advance=True)
                                        with self.assertRaises(AccessDenied):
                                            catalog_forward_receipt(server,portal_root,owner=successor_inbox,
                                                scope=portal_child,transaction=floor_txn,selected=first_group.card_id,
                                                other=next_group.card_id,sequence=3,advance=True)
                                        (workspace.parent/_RECEIPT).unlink()
                                        self.assertTrue((journal/_RECEIPT).is_file())
                                        self.assertEqual(exchange_forward(desk_child,portal_child,successor_inbox,advance=True),child)
                                        self.assertEqual((journal/_RECEIPT).read_bytes(),(workspace.parent/_RECEIPT).read_bytes())
                                        self.assertEqual(_read_guard(guard),committed_terminal)
                                        self.assertTrue(_paper_fence(desk_root,unoffered))
                                        store._desktop_outbox._fixture_marker = desktop_progress_marker.participant("desktop")
                                        child_wire = capture_fictional_followup_snapshot(store,desktop,client,cred,
                                            marker=desktop_progress_marker)
                                        from portal.haos_offer_lineage_barrier import install_catalog_lineage_barrier
                                        from portal.haos_card_provision import _decode_legacy_slot
                                        from haos_normal_desktop_issue import _read_card_sidecar
                                        old_slot = (journal/SLOT_FILE).read_bytes()
                                        old_paper = (desk_root/"paper-handoff.json").read_bytes()
                                        barrier_opt = "fictional-catalog-child-barrier"
                                        with self.assertRaises((AccessDenied,OSError,TimeoutError)):
                                            install_catalog_lineage_barrier(server,portal_root,
                                                scope=dict(portal_child,deadline=monotonic()+1),opt_in=barrier_opt)
                                        self.assertEqual((journal/SLOT_FILE).read_bytes(),old_slot)
                                        self.assertTrue((journal/CATALOG_PAUSE_FILE).is_file())
                                        with self.assertRaises(AccessDenied):
                                            read_card_slot(journal,role="portal",binding=binding)
                                        def install_barrier():
                                            final_deadline = monotonic()+6
                                            pending = pool.submit(install_catalog_lineage_barrier,client,desk_root,
                                                scope=dict(desk_child,deadline=final_deadline),opt_in=barrier_opt,desktop_store=store)
                                            p = install_catalog_lineage_barrier(server,portal_root,
                                                scope=dict(portal_child,deadline=final_deadline),opt_in=barrier_opt)
                                            return pending.result(timeout=5),p
                                        self.assertEqual(install_barrier(),install_barrier())
                                        for role,folder in (("desktop",workspace.parent),("portal",journal)):
                                            with self.assertRaises(AccessDenied):
                                                read_card_slot(folder,role=role,binding=binding)
                                            with self.assertRaises(AccessDenied):
                                                _decode_legacy_slot((folder/SLOT_FILE).read_bytes(),role=role,binding=binding)
                                        with self.assertRaises(OutboxQuarantined):
                                            _read_card_sidecar(desk_root,"paper-handoff.json",{"card_id","handoff_id"})
                                        self.assertEqual((desk_root/".catalog-child-legacy-paper.json").read_bytes(),old_paper)
                                        from portal.haos_card_startup import _BROWSER_READ,_dispatch_child_browser_read
                                        from portal.haos_offer_child_boot import open_child_query_slot,_OPTION
                                        from portal.haos_offer_child_browser import FictionalChildBrowserTrial
                                        from portal.haos_offer_child_reconnect import install_child_reconnect,_RECONNECT
                                        reconnect_opt = "fictional-child-reconnect-v2"
                                        def install_reconnect():
                                            stop = monotonic()+6
                                            waiting = pool.submit(install_child_reconnect,client,desk_root,
                                                scope=dict(desk_child,deadline=stop),plan=return_plan,opt_in=reconnect_opt)
                                            recovered = install_child_reconnect(server,portal_root,
                                                scope=dict(portal_child,deadline=stop),plan=return_plan,opt_in=reconnect_opt)
                                            self.assertEqual(waiting.result(timeout=5),recovered)
                                            return recovered
                                        saved_reconnect = install_reconnect()
                                        (journal/_RECONNECT).unlink()
                                        with self.assertRaises((AccessDenied,OSError,ValueError)):
                                            with open_child_query_slot(server,portal_root,
                                                scope=dict(portal_child,deadline=monotonic()+1),opt_in=_OPTION,
                                                reconnect_plan=return_plan):
                                                self.fail("Incomplete reconnect may not yield browser admission")
                                        self.assertEqual(install_reconnect(),saved_reconnect)
                                        with self.assertRaises(AccessDenied):
                                            install_child_reconnect(server,portal_root,
                                                scope=dict(portal_child,deadline=monotonic()+1),
                                                plan=claim_plan,opt_in=reconnect_opt)
                                        end = monotonic()+6
                                        child_lease = HAOSReviewedBrowserLease()
                                        child_app = SimpleNamespace(runtime=SimpleNamespace(_login=SimpleNamespace(
                                            _reviewed_card_lease=child_lease)))
                                        self.assertFalse(_dispatch_child_browser_read(server,server=child_app,
                                            inputs=transport_inputs,authorize=authorize_portal,deadline=end))
                                        child_app._fictional_child_browser_trial = FictionalChildBrowserTrial(
                                            lambda link,verify,limit:dict(portal_child,authorize=verify,deadline=limit),
                                            reconnect_plan=return_plan)
                                        def child_browser():
                                            with child_lease.provide(second_scope,end,owner_recheck=lambda:second_scope) as opened:
                                                stamp = int(time())
                                                mine = replace(browser,operation="cards.mine",issued_at=stamp,expires_at=stamp+20)
                                                proof = opened.browser_read(session,mine)
                                                proof.final_check()
                                                self.assertEqual(proof.result["assignments"],[old_row])
                                                detail_bytes = _pack({k:old_row[k] for k in REQUEST_KEYS})
                                                detail = replace(mine,operation="cards.detail",body=detail_bytes,
                                                    payload_sha256=sha256(detail_bytes).hexdigest())
                                                detail_result = opened.browser_read(session,detail)
                                                detail_result.final_check()
                                                self.assertEqual(detail_result.result["card_id"],first_group.card_id)
                                                self.assertEqual(detail_result.result["addresses"],[])
                                                closed_bytes = _pack({k:second_row[k] for k in REQUEST_KEYS})
                                                with self.assertRaises(AccessDenied):
                                                    opened.browser_read(session,replace(detail,body=closed_bytes,
                                                        payload_sha256=sha256(closed_bytes).hexdigest()))
                                                with self.assertRaises(AccessDenied):
                                                    opened.browser_read(first_session,mine)
                                                with self.assertRaises(AccessDenied):
                                                    opened._apply_committed_browser_action(session,second_return,
                                                        reauthorize=reauthorize)
                                                return proof

                                        def child_desktop():
                                            with open_child_query_slot(client,desk_root,scope=dict(desk_child,deadline=end),
                                                                       opt_in=_OPTION,reconnect_plan=return_plan):
                                                _frame(client,b"T",8*1024*1024,end,offer)
                                                _frame(client,b"T",8*1024*1024,end,proposed)
                                                _frame(client,b"O",8*1024*1024,end,child_wire)

                                        with ThreadPoolExecutor(max_workers=2) as child_workers:
                                            browser_job = child_workers.submit(child_browser)
                                            with child_lease._changed:
                                                self.assertTrue(child_lease._changed.wait_for(
                                                    lambda:child_lease._pending is not None,timeout=1))
                                            client.sendall(_BROWSER_READ)
                                            self.assertEqual(bytes(read_boot_opcode(server,len(_BROWSER_READ),end)),_BROWSER_READ)
                                            remote = child_workers.submit(child_desktop)
                                            self.assertTrue(_dispatch_child_browser_read(server,server=child_app,
                                                inputs=transport_inputs,authorize=authorize_portal,deadline=end))
                                            self.assertEqual(_frame(client,b"A",1,end),b"1")
                                            remote.result(timeout=6)
                                            child_result = browser_job.result(timeout=6)
                                            with self.assertRaises(AccessDenied):
                                                child_result.final_check()
                                        self.assertEqual(_read_guard(guard),committed_terminal)
                                        from portal.haos_offer_active_writer import (
                                            install_active_writer,open_active_writer,_ACTIVE,_PREPARED as ACTIVE_PREPARED,
                                            _USED,_OPT_IN as ACTIVE_OPT)
                                        from portal.haos_offer_operator_scope import (
                                            approve_operator_writer_scope,pair_operator_writer_scope)
                                        stop = monotonic()+6
                                        operator_options = dict(card_store=store,profile=profile,accounts=credentials,
                                            approvals=journal_writer,publisher_id=second,gate=gate,portal_pointer=pointer,
                                            card_id=first_group.card_id,operations=("loans.retain","loans.return"),
                                            scope=dict(desk_child,deadline=stop))
                                        with self.assertRaises((AccessDenied,PermissionError)):
                                            approve_operator_writer_scope(desk_root,token="unknown",**operator_options)
                                        authorized = approve_operator_writer_scope(desk_root,token=operator,**operator_options)
                                        paired_setup = pool.submit(pair_operator_writer_scope,client,desk_root,
                                            scope=dict(desk_child,deadline=stop),approval=authorized)
                                        first_portal_setup = pair_operator_writer_scope(server,portal_root,
                                            scope=dict(portal_child,deadline=stop))
                                        first_desk_setup = paired_setup.result(timeout=5)
                                        self.assertEqual(first_portal_setup,first_desk_setup)
                                        self.assertTrue({"request_id","body_sha256","idempotency_key"}.isdisjoint(
                                            first_portal_setup.value()))
                                        stamp = int(time())
                                        approved_retain = replace(action("loans.retain",old_row),issued_at=stamp,expires_at=stamp+25)
                                        def writer_scope(which,end):
                                            return dict(which,deadline=end)
                                        with self.assertRaises((AccessDenied,OSError,TimeoutError)):
                                            install_active_writer(server,portal_root,scope=writer_scope(portal_child,monotonic()+1),
                                                settled=return_plan,action=first_portal_setup,opt_in=ACTIVE_OPT)
                                        self.assertTrue((journal/ACTIVE_PREPARED).is_file())
                                        self.assertFalse((journal/_ACTIVE).exists())
                                        end = monotonic()+6
                                        pending = pool.submit(install_active_writer,client,desk_root,
                                            scope=writer_scope(desk_child,end),settled=return_plan,
                                            action=first_desk_setup,opt_in=ACTIVE_OPT)
                                        installed_writer = install_active_writer(server,portal_root,
                                            scope=writer_scope(portal_child,end),settled=return_plan,
                                            action=first_portal_setup,opt_in=ACTIVE_OPT)
                                        self.assertEqual(pending.result(timeout=5),installed_writer)
                                        with self.assertRaises(AccessDenied):
                                            read_card_slot(journal,role="portal",binding=binding)
                                        self.assertEqual(_read_guard(guard),committed_terminal)
                                        self.assertFalse((journal/_USED).exists())

                                        end = monotonic()+6
                                        child_lease = HAOSReviewedBrowserLease()
                                        child_app.runtime._login._reviewed_card_lease = child_lease
                                        child_app._fictional_child_browser_trial = replace(child_app._fictional_child_browser_trial,
                                            active_action=first_portal_setup,witness_key=key)

                                        def active_browser():
                                            with child_lease.provide(second_scope,end,owner_recheck=lambda:second_scope) as opened:
                                                bad = replace(action("loans.retain",dict(old_row,card_revision=old_row["card_revision"]+1)),
                                                    issued_at=stamp,expires_at=stamp+25)
                                                with self.assertRaises(AccessDenied):
                                                    opened._apply_committed_browser_action(session,bad,reauthorize=reauthorize)
                                                self.assertFalse((journal/_USED).exists())
                                                result = opened._apply_committed_browser_action(session,approved_retain,
                                                                                                reauthorize=reauthorize)
                                                self.assertTrue(result["retained"])
                                                self.assertEqual(result["loan_id"],loan["loan_id"])
                                                with self.assertRaises(AccessDenied):
                                                    opened._apply_committed_browser_action(session,approved_retain,
                                                                                            reauthorize=reauthorize)
                                                return result,opened._isolated_committed

                                        def active_desktop():
                                            with open_active_writer(client,desk_root,scope=writer_scope(desk_child,end),
                                                                    settled=return_plan,action=first_desk_setup,opt_in=ACTIVE_OPT):
                                                pass
                                            child_desktop()

                                        with ThreadPoolExecutor(max_workers=2) as active_workers:
                                            browser_job = active_workers.submit(active_browser)
                                            with child_lease._changed:
                                                self.assertTrue(child_lease._changed.wait_for(
                                                    lambda:child_lease._pending is not None,timeout=1))
                                            client.sendall(_BROWSER_READ)
                                            self.assertEqual(bytes(read_boot_opcode(server,len(_BROWSER_READ),end)),_BROWSER_READ)
                                            remote = active_workers.submit(active_desktop)
                                            self.assertTrue(_dispatch_child_browser_read(server,server=child_app,
                                                inputs=transport_inputs,authorize=authorize_portal,deadline=end))
                                            self.assertEqual(_frame(client,b"A",1,end),b"1")
                                            remote.result(timeout=6)
                                            _,(mounted_inbox,mounted_grant,mounted_plan,mounted_reader) = browser_job.result(timeout=6)
                                        self.assertTrue((journal/_USED).is_file())
                                        with self.assertRaises((AccessDenied,OSError)):
                                            with open_active_writer(server,portal_root,
                                                scope=writer_scope(portal_child,monotonic()+1),settled=return_plan,
                                                action=first_portal_setup,opt_in=ACTIVE_OPT):
                                                self.fail("An approved retain must not reopen an active writer grant")
                                        activated_portal = _read_guard(guard)
                                        self.assertEqual(activated_portal["state"]["revision"],committed_terminal["state"]["revision"]+1)
                                        desktop_progress_marker = PairMarker(marker._send,writer_role="desktop")
                                        desktop_progress_marker.resume(store._desktop_outbox.verify(),activated_portal)
                                        mounted_end = monotonic()+6
                                        mounted_source = SharedCardSource.from_fixture_followup(child_wire,offer,proposed,
                                            registry=normal,binding=binding,credential_id=cred,slot=mounted_grant.slot,
                                            scope=second_scope,acknowledged_only=True)
                                        mounted_inbox.bind_shared_history(mounted_source,connection=server,
                                            read_live_scope=lambda:second_scope,deadline=mounted_end)
                                        existing = tuple(raw.encode() for raw, in store.db.execute(
                                            "SELECT envelope FROM main.d23_inbox ORDER BY sequence"))
                                        mounted_body = {"receive_after":{"stream_id":ps,"sequence":0},"max_events":6}
                                        mounted_request = canonical(dict(json.loads(poll_request),body=mounted_body,
                                            payload_sha256=digest(mounted_body),
                                            **{k:str(uuid4()) for k in ("request_id","operation_id","idempotency_key")}))
                                        mounted_poll = _prepare_committed_portal_poll(store,desktop,client,cred,mounted_request,
                                            witness_key=key,recheck=authorize)
                                        _frame(client,b"Q",8192,mounted_end,mounted_request)
                                        exact_mounted_poll = _frame(server,b"Q",8192,mounted_end)
                                        response,suffix = mounted_inbox._poll_mounted_action(exact_mounted_poll,
                                            connection=server,source=mounted_source,grant=mounted_grant,plan=mounted_plan,prior=existing)
                                        self.assertEqual(mounted_inbox._poll_mounted_action(exact_mounted_poll,connection=server,
                                            source=mounted_source,grant=mounted_grant,plan=mounted_plan,prior=existing),(response,suffix))
                                        _frame(server,b"E",8*1024*1024,mounted_end,response)
                                        _frame(server,b"R",16384,mounted_end,_pack(suffix))
                                        mounted_response = _frame(client,b"E",8*1024*1024,mounted_end)
                                        mounted_receipt = json.loads(_frame(client,b"R",16384,mounted_end))
                                        mounted_mark = _read_guard(guard)
                                        self.assertEqual(mounted_mark["db_sha256"],mounted_receipt["proof"]["guard_db_sha256"])
                                        mounted_event = json.loads(mounted_response)["result"]["batch"]["events"][-1]
                                        settle_scoped_portal_intent(mounted_plan,reader=mounted_reader,
                                                                    event=mounted_event,sequence=6)
                                        desktop_progress_marker = PairMarker(marker._send,writer_role="desktop")
                                        desktop_progress_marker.resume(store._desktop_outbox.verify(),mounted_mark)
                                        store._desktop_outbox._fixture_marker = desktop_progress_marker.participant("desktop")
                                        self.assertEqual(adopt_portal_poll(mounted_poll,mounted_response,mounted_receipt)["contiguous_sequence"],6)
                                        self.assertEqual(adopt_portal_poll(mounted_poll,mounted_response,mounted_receipt)["contiguous_sequence"],6)
                                        new_desktop_loan = store.active_loan(card)
                                        self.assertIsNotNone(new_desktop_loan)
                                        self.assertIsNone(store.active_loan(unoffered))
                                        from portal.haos_offer_child_advance import install_mounted_successor
                                        prior_paper = (desk_root/"paper-handoff.json").read_bytes()
                                        post_portal_marker = PairMarker(mounted_inbox._shared_marker._send,writer_role="portal")
                                        post_portal_marker.resume(store._desktop_outbox.verify(),mounted_mark)
                                        successor_desk = dict(desk_child,marker=desktop_progress_marker)
                                        successor_portal = dict(portal_child,marker=post_portal_marker)
                                        def successor_pair(operation,**kwargs):
                                            limit = monotonic()+6
                                            waiting = pool.submit(operation,client,desk_root,
                                                scope=dict(successor_desk,deadline=limit),**kwargs)
                                            local = operation(server,portal_root,scope=dict(successor_portal,deadline=limit),**kwargs)
                                            self.assertEqual(waiting.result(timeout=5),local)
                                            return local
                                        limit = monotonic()+6
                                        waiting = pool.submit(confirm_paired_action,client,desk_root,
                                            scope=dict(successor_desk,deadline=limit),plan=mounted_plan,sequence=6,desktop_store=store)
                                        settled_retain = confirm_paired_action(server,portal_root,
                                            scope=dict(successor_portal,deadline=limit),plan=mounted_plan,sequence=6)
                                        self.assertEqual(waiting.result(timeout=5),settled_retain)
                                        successor_pair(install_mounted_successor,plan=mounted_plan,sequence=6,
                                                       opt_in="fictional-mounted-successor-v3")
                                        successor_pair(install_child_reconnect,plan=mounted_plan,opt_in=reconnect_opt)
                                        successor_wire = capture_fictional_followup_snapshot(store,desktop,client,cred,
                                            marker=desktop_progress_marker)
                                        wanted_row = dict(old_row,cycle_revision=old_row["cycle_revision"]+1,
                                                          loan_revision=old_row["loan_revision"]+1)
                                        stop = monotonic()+6
                                        operator_options = dict(operator_options,scope=dict(successor_desk,deadline=stop))
                                        with self.assertRaises(AccessDenied):
                                            approve_operator_writer_scope(desk_root,token=operator,**operator_options)
                                        authorized = approve_operator_writer_scope(desk_root,token=operator,
                                            previous=first_desk_setup,**operator_options)
                                        self.assertEqual(authorized.value()["expires"],first_desk_setup.value()["expires"])
                                        self.assertEqual(authorized.value()["operations"],first_desk_setup.value()["operations"])
                                        paired_setup = pool.submit(pair_operator_writer_scope,client,desk_root,
                                            scope=dict(successor_desk,deadline=stop),approval=authorized)
                                        portal_setup = pair_operator_writer_scope(server,portal_root,
                                            scope=dict(successor_portal,deadline=stop))
                                        desk_setup = paired_setup.result(timeout=5)
                                        self.assertEqual(portal_setup,desk_setup)
                                        self.assertTrue({"request_id","body_sha256","idempotency_key"}.isdisjoint(portal_setup.value()))
                                        successor_pair(install_active_writer,settled=mounted_plan,
                                                       action=portal_setup,opt_in=ACTIVE_OPT)
                                        stamp = int(time())
                                        approved_close = replace(action("loans.return",wanted_row,complete=False),
                                            issued_at=stamp,expires_at=stamp+25)
                                        end = monotonic()+6
                                        child_lease = HAOSReviewedBrowserLease()
                                        child_app.runtime._login._reviewed_card_lease = child_lease
                                        child_app._fictional_child_browser_trial = FictionalChildBrowserTrial(
                                            lambda link,verify,limit:dict(successor_portal,authorize=verify,deadline=limit),
                                            reconnect_plan=mounted_plan,active_action=portal_setup,witness_key=key)

                                        def successor_browser():
                                            with child_lease.provide(second_scope,end,owner_recheck=lambda:second_scope) as opened:
                                                evidence = replace(browser,operation="cards.mine",issued_at=stamp,expires_at=stamp+25)
                                                visible = opened.browser_read(session,evidence)
                                                self.assertEqual(visible.result["assignments"],[wanted_row])
                                                visible.final_check()
                                                with self.assertRaises(AccessDenied):
                                                    opened._apply_committed_browser_action(session,approved_retain,
                                                        reauthorize=reauthorize)
                                                result = opened._apply_committed_browser_action(session,approved_close,
                                                                                                reauthorize=reauthorize)
                                                self.assertTrue(result["closed"])
                                                self.assertEqual(result["loan_id"],loan["loan_id"])
                                                with self.assertRaises(AccessDenied):
                                                    opened._apply_committed_browser_action(session,approved_close,
                                                                                            reauthorize=reauthorize)
                                                return result,opened._isolated_committed

                                        def successor_desktop():
                                            with open_active_writer(client,desk_root,scope=dict(successor_desk,deadline=end),
                                                settled=mounted_plan,action=desk_setup,opt_in=ACTIVE_OPT):
                                                pass
                                            with open_child_query_slot(client,desk_root,scope=dict(successor_desk,deadline=end),
                                                                       opt_in=_OPTION,reconnect_plan=mounted_plan):
                                                _frame(client,b"T",8*1024*1024,end,offer)
                                                _frame(client,b"T",8*1024*1024,end,proposed)
                                                _frame(client,b"O",8*1024*1024,end,successor_wire)

                                        with ThreadPoolExecutor(max_workers=2) as successor_workers:
                                            browser_job = successor_workers.submit(successor_browser)
                                            with child_lease._changed:
                                                self.assertTrue(child_lease._changed.wait_for(
                                                    lambda:child_lease._pending is not None,timeout=1))
                                            client.sendall(_BROWSER_READ)
                                            self.assertEqual(bytes(read_boot_opcode(server,len(_BROWSER_READ),end)),_BROWSER_READ)
                                            remote = successor_workers.submit(successor_desktop)
                                            self.assertTrue(_dispatch_child_browser_read(server,server=child_app,
                                                inputs=transport_inputs,authorize=authorize_portal,deadline=end))
                                            self.assertEqual(_frame(client,b"A",1,end),b"1")
                                            remote.result(timeout=6)
                                            _,(closing_mounted,closing_grant,closing_plan,closing_reader) = browser_job.result(timeout=6)
                                        self.assertEqual((desk_root/"paper-handoff.json").read_bytes(),prior_paper)
                                        resulting_portal = _read_guard(guard)
                                        self.assertEqual(resulting_portal["state"]["revision"],mounted_mark["state"]["revision"]+1)
                                        end = monotonic()+6
                                        closing_source = SharedCardSource.from_fixture_followup(successor_wire,offer,proposed,
                                            registry=normal,binding=binding,credential_id=cred,slot=closing_grant.slot,
                                            scope=second_scope,acknowledged_only=True)
                                        closing_mounted.bind_shared_history(closing_source,connection=server,
                                            read_live_scope=lambda:second_scope,deadline=end)
                                        imported_prefix = tuple(raw.encode() for raw, in store.db.execute(
                                            "SELECT envelope FROM main.d23_inbox ORDER BY sequence"))
                                        closing_body = {"receive_after":{"stream_id":ps,"sequence":0},"max_events":7}
                                        closing_request = canonical(dict(json.loads(poll_request),body=closing_body,
                                            payload_sha256=digest(closing_body),
                                            **{k:str(uuid4()) for k in ("request_id","operation_id","idempotency_key")}))
                                        closing_poll = _prepare_committed_portal_poll(store,desktop,client,cred,closing_request,
                                            witness_key=key,recheck=authorize)
                                        _frame(client,b"Q",8192,end,closing_request)
                                        closing_response,closing_receipt = closing_mounted._poll_mounted_action(
                                            _frame(server,b"Q",8192,end),connection=server,source=closing_source,
                                            grant=closing_grant,plan=closing_plan,prior=imported_prefix)
                                        _frame(server,b"E",8*1024*1024,end,closing_response)
                                        _frame(server,b"R",16384,end,_pack(closing_receipt))
                                        last_response = _frame(client,b"E",8*1024*1024,end)
                                        last_receipt = json.loads(_frame(client,b"R",16384,end))
                                        last_mark = _read_guard(guard)
                                        self.assertEqual(last_mark["db_sha256"],last_receipt["proof"]["guard_db_sha256"])
                                        settle_scoped_portal_intent(closing_plan,reader=closing_reader,
                                            event=json.loads(last_response)["result"]["batch"]["events"][-1],sequence=7)
                                        desktop_progress_marker = PairMarker(marker._send,writer_role="desktop")
                                        desktop_progress_marker.resume(store._desktop_outbox.verify(),last_mark)
                                        store._desktop_outbox._fixture_marker = desktop_progress_marker.participant("desktop")
                                        self.assertEqual(adopt_portal_poll(closing_poll,last_response,last_receipt)["contiguous_sequence"],7)
                                        self.assertEqual(adopt_portal_poll(closing_poll,last_response,last_receipt)["contiguous_sequence"],7)
                                        store.close()
                                        with closing(open_fixture(workspace,contract_version="2.0.0",
                                                     fixture_marker=desktop_progress_marker.participant("desktop"))) as reopened:
                                            self.assertEqual(high(reopened.db),7)
                                            self.assertIsNone(reopened.active_loan(card))
                                            self.assertIsNone(reopened.active_loan(unoffered))
                                            with self.assertRaises(OutboxQuarantined):
                                                _paper_fence(desk_root,unoffered)
                                        return
                                    second_reader = selected(scope,True)
                                    stamp = int(time())
                                    new_evidence = replace(first_browser,issued_at=stamp,expires_at=stamp+25)
                                    available = second_reader.browser_read(first_session,new_evidence)
                                    available.final_check()
                                    second_summary, = available.result["cards"]
                                    self.assertEqual(second_summary["card_id"],next_group.card_id)
                                    with self.assertRaises(AccessDenied):
                                        second_reader._apply_committed_browser_action(session,claim_for(second_summary,new_evidence),
                                            reauthorize=reauthorize)
                                    second_loan = second_reader._apply_committed_browser_action(first_session,
                                        claim_for(second_summary,new_evidence),reauthorize=reauthorize)
                                    self.assertNotEqual(second_loan["loan_id"],loan["loan_id"])
                                    fresh_second = selected(scope,True)
                                    mine = fresh_second.browser_read(first_session,replace(new_evidence,operation="cards.mine"))
                                    mine.final_check()
                                    self.assertEqual([x["loan_id"] for x in mine.result["assignments"]],[second_loan["loan_id"]])
                                    fresh_first = selected(second_scope,False)
                                    old_mine = fresh_first.browser_read(session,replace(browser,operation="cards.mine",
                                        issued_at=stamp,expires_at=stamp+25))
                                    old_mine.final_check()
                                    self.assertEqual(old_mine.result,issued["previously_visible"])
                                    _,_,reopen_marker = followup_inbox()
                                    before_reopen = store._desktop_outbox.verify()
                                    store.close()
                                    with closing(open_fixture(workspace,contract_version="2.0.0",
                                                 fixture_marker=reopen_marker.participant("desktop"))) as reopened:
                                        self.assertEqual(delivery_high(reopened.db),8)
                                        self.assertEqual(reopened.active_loan(card),before_first)
                                        self.assertEqual(reopened._desktop_outbox.verify(),before_reopen)
                                    return
                                with self.assertRaises(AccessDenied):
                                    PairMarker(progress_marker._send,writer_role="desktop").resume_observed_pointers(old_pair)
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
                        if extra_member:
                            self.assertEqual(current["card_offer_catalog"]["format"],"haos-card-offer-catalog-readonly-v1")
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
