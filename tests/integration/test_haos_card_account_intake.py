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
    def test_issuance_review_is_role_local_signed_and_immutable(self):
        from hashlib import sha256
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from portal.haos_offer_expand import (_issuance_review_body, _save_local_issuance_review,
                                               review_local_catalog_issuance)
        from portal.peer_pairing import Binding

        first,second,epoch,account,publisher,group = (str(uuid4()) for _ in range(6))
        binding = Binding(first,second,epoch,"a"*64,"b"*64,"2.0.0")
        guard = dict(status="committed",state=dict(revision=9,watermark=8,desktop_id=first,
                                                    portal_id=second,epoch_id=epoch))
        args = dict(account=account,publisher=publisher,group=group,proposal="c"*64,
                    account_revision=2,card_guard=guard)
        body = _issuance_review_body(binding,**args)
        self.assertEqual(body["phase"],"local-review-only")
        for other in (replace(binding,epoch_id=str(uuid4())),replace(binding,contract_version="1.0.0")):
            with self.assertRaises(AccessDenied):
                _issuance_review_body(other,**args)
        with self.assertRaises(AccessDenied):
            review_local_catalog_issuance(SimpleNamespace(),requested_account=account,requested_group=group,
                                          desktop_proposal_sha256="c"*64,confirm_local_review=True)
        with TemporaryDirectory() as folder:
            from pathlib import Path
            path = Path(folder)/"review.json"
            signer, wrong = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
            with self.assertRaises(AccessDenied):
                _save_local_issuance_review(path,body,wrong,signer.public_key())
            self.assertFalse(path.exists())
            digest = _save_local_issuance_review(path,body,signer,signer.public_key())
            self.assertEqual(digest,sha256(path.read_bytes()).hexdigest())
            with self.assertRaises(FileExistsError):
                _save_local_issuance_review(path,dict(body,desktop_proposal_sha256="d"*64),
                                            signer,signer.public_key())
            self.assertEqual(digest,sha256(path.read_bytes()).hexdigest())

    def test_reciprocal_issuance_review_binds_portal_admin_exact_pair_and_scope(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from haos_card_offer import (CardOfferCandidate, PlannedPortalCardObservation,
            _desktop_issuance_proposal, _verify_reciprocal_issuance_review, review_reciprocal_catalog_issuance)
        from portal.haos_offer_expand import _issuance_review_body
        from portal.peer_pairing import Binding
        from scripts.ltm2_fictional_pair_marker import _pointer

        first,second,epoch,account,publisher,group,card = (str(uuid4()) for _ in range(7))
        binding = Binding(first,second,epoch,"a"*64,"b"*64,"2.0.0")
        guard = dict(status="committed",state=dict(revision=9,watermark=8,desktop_id=first,
                                                    portal_id=second,epoch_id=epoch))
        signer, substituted = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        public = signer.public_key().public_bytes_raw()
        observation = PlannedPortalCardObservation(CardOfferCandidate(card,account,publisher,group,"r1"),2)
        proposal = _desktop_issuance_proposal(observation,binding=binding,
                      desktop_floor=dict(revision=9,digest="d"*64),portal_floor=_pointer("portal",guard),
                      reviewed_portal_admin_sha256=sha256(public).hexdigest())
        body = _issuance_review_body(binding,account=account,publisher=publisher,group=group,
                      proposal=sha256(proposal).hexdigest(),account_revision=2,card_guard=guard)
        def signed(value,key=signer):
            return _pack(dict(body=value,signature=key.sign(_pack(value)).hex()))
        agreed = _verify_reciprocal_issuance_review(proposal,signed(body),public)
        self.assertEqual((agreed["role"],agreed["phase"]),("desktop","paired-review-only"))
        with self.assertRaises(AccessDenied):
            _verify_reciprocal_issuance_review(proposal,signed(body,substituted),
                                               substituted.public_key().public_bytes_raw())
        with self.assertRaises(AccessDenied):
            _verify_reciprocal_issuance_review(proposal,signed(body,substituted),public)
        for changed in (dict(body,group_id=str(uuid4())),dict(body,approval_revision=3),
                        dict(body,binding=dict(body["binding"],epoch_id=str(uuid4()))),
                        dict(body,desktop_proposal_sha256="e"*64)):
            with self.assertRaises(AccessDenied):
                _verify_reciprocal_issuance_review(proposal,signed(changed),public)
        with self.assertRaises(AccessDenied):
            review_reciprocal_catalog_issuance(None,None,None,None,card_store=SimpleNamespace(),
                card_id=card,publisher_id=publisher,gate=None,portal_pointer=None,deadline=monotonic()+3,
                reviewed_proposal=proposal,portal_review=signed(body),portal_admin_public=public,
                reviewed_portal_admin_sha256=sha256(public).hexdigest(),confirm_local_review=True)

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

    def test_ordinary_ack8_clean_local_third_handoff_preserves_both_prior_offers(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,followup_group=True,
            same_actor=True,ordinary_both=True,local_fault=False)

    def test_isolated_desktop_v3_writes_and_portal_receives_real_pending_span(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,followup_group=True,
            same_actor=True,ordinary_both=True,local_fault=False,write_v3=True)

    def test_isolated_v3_can_stage_second_without_claiming_first(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True)

    def test_paired_issuance_reviews_reopen_without_issue_authority(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
                                                paired_review_only=True)

    def test_setup_confirmed_by_normal_paired_desktop_without_supervisor_option(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
                                                paired_review_only=True,paired_admin_owner=True)

    def test_normal_paired_desktop_owner_full_member_lifecycle(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
            paired_review_only=True,paired_admin_owner=True,boot_recovery=True)

    def test_genuine_shared_owned_third_two_enrolled_accounts(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
            paired_review_only=True,paired_admin_owner=True,boot_recovery=True,shared_owned=True)

    def test_owner_reviewed_catalog_boot_probe_requires_existing_committed_card(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
                                                paired_review_only=True,boot_recovery=True)

    def test_isolated_v3_worker_adopts_claim_retain_return_incrementally(self):
        from haos_normal_catalog_issue import desktop_v2_contract_root

        with TemporaryDirectory() as root:
            # Supervisor imports this module from /opt/distrikt/app, but
            # loads ordinary contract authority from the qualified package.
            flat = Path(root)/"distrikt"/"app"/"haos_normal_catalog_issue.py"
            self.assertFalse((flat.parents[2]/"shared"/"contracts"/"v2").exists())
            self.assertTrue((desktop_v2_contract_root()/"messages.schema.json").is_file())
            with patch("haos_normal_catalog_issue.__file__",str(flat)):
                self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
                                                        full_worker_v3=True)

    def test_isolated_v3_progress_refuses_interleaved_card(self):
        self._witnessed_first_account_and_freeze(shared=True,extra_member=True,unclaimed_second=True,
                                                interleave_v3_progress=True)

    def _check_desktop_v3_pending_reader(self, store, floor, binding, first_offer, second_offer):
        from desktop_outbox import canonical, state as stored_outbox_state, verify_delivery
        from haos_normal_catalog_issue import (
            _PENDING_SPANS_V3, _STORED_PENDING_FORMAT_V3, IsolatedDesktopPendingV3,
            read_desktop_v3_pending_offers, read_isolated_desktop_pending_v3_snapshot)
        from portal.haos_offer_expand import _OPT
        from portal.haos_shared_reservation import decode_shared_group_offer, encode_shared_reservation

        # Prior bytes and receipt rows are copied from genuinely adopted
        # ACK8. Only the projected future tail is built in isolated memory.
        old, prior = decode_shared_group_offer(second_offer,card_pair=binding)
        new = replace(old,card_id=str(uuid4()),handover_id=str(uuid4()))
        raw_scope = encode_shared_reservation(new)
        digest = sha256(raw_scope).hexdigest()
        descriptor = dict(format=_PENDING_SPANS_V3,stream=floor.stream,acknowledged=8,
                          prior_digest=floor.prior_digest,pending=dict(card_id=new.card_id,
                            generation=new.generation,first_sequence=9,last_sequence=11,binding_sha256=digest))
        raw = canonical(descriptor)
        current = dict(store._desktop_outbox.verify(),stream_sequence=11,targeted_tail_sha256=digest,
                       catalog_span_index_sha256=sha256(raw).hexdigest(),
                       card_offer_catalog=dict(format=_STORED_PENDING_FORMAT_V3,watermark=8,sha256=floor.prior_digest))
        proof = IsolatedDesktopPendingV3(floor,binding,raw,_OPT)
        original = store._desktop_outbox.verify()
        with TemporaryDirectory() as projection_directory, closing(sqlite3.connect(
                Path(projection_directory)/"isolated-v3.sqlite3",isolation_level=None)) as projected:
            for name in ("d20_state","d20_events","d20_targeted_recipients","d20_cards","d21_delivery"):
                cols = store.db.execute(f"SELECT * FROM main.{name}")
                fields = [field[0] for field in cols.description]
                projected.execute(f"CREATE TABLE {name}({','.join(fields)})")
                projected.executemany(f"INSERT INTO {name} VALUES({','.join('?' for _ in fields)})",cols)
            operation,request = str(uuid4()),str(uuid4())
            for index,event in enumerate(prior["events"],9):
                payload = dict(event["payload"],card_id=new.card_id,handover_id=new.handover_id)
                draft = dict(event,stream_sequence=index,event_id=str(uuid4()),operation_id=operation,
                             request_id=request,payload=payload)
                projected.execute("INSERT INTO d20_events VALUES(?,?,?)",
                                  (index,draft["event_id"],canonical(draft).decode()))
            projected.execute("INSERT INTO d20_targeted_recipients VALUES(?,?,?,?,?)",
                              (9,11,new.card_id,new.generation,raw_scope))
            projected.execute("INSERT INTO d20_cards VALUES(?,?,?,?,?,?,?)",
                              ("third-fictional",new.card_id,"reserved",new.card_revision,new.projection_revision,None,None))
            projected.execute("UPDATE d20_state SET body=? WHERE singleton=1",(canonical(current).decode(),))
            args = dict(current=current,floor=floor,binding=binding,opt_in=_OPT)
            with self.assertRaises(OutboxQuarantined):
                read_desktop_v3_pending_offers(projected,raw,**args)
            projected.execute("PRAGMA query_only=ON")
            projected.execute("BEGIN")
            baseline = tuple(projected.iterdump())
            self.assertEqual(read_desktop_v3_pending_offers(projected,raw,**args),(first_offer,second_offer))
            self.assertEqual(tuple(projected.iterdump()),baseline)
            projected.rollback()
            path = Path(projection_directory)/"isolated-v3.sqlite3"
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as reopened:
                reopened.execute("PRAGMA query_only=ON")
                reopened.execute("BEGIN")
                self.assertEqual(read_isolated_desktop_pending_v3_snapshot(reopened,proof=proof),
                                 (current,(first_offer,second_offer)))
                with self.assertRaises(OutboxQuarantined):
                    stored_outbox_state(reopened)
                with self.assertRaises(OutboxQuarantined):
                    verify_delivery(reopened,current)
                with self.assertRaises(OutboxQuarantined):
                    read_isolated_desktop_pending_v3_snapshot(reopened,proof=replace(proof,opt_in="legacy"))
                self.assertEqual(tuple(reopened.iterdump()),baseline)
            projected.execute("BEGIN")
            with self.assertRaises(OutboxQuarantined):
                read_desktop_v3_pending_offers(projected,raw,**dict(args,
                    current=dict(current,catalog_span_index_sha256="0"*64)))
            projected.rollback()
            projected.execute("PRAGMA query_only=OFF")
            from haos_normal_catalog_issue import _desktop_v3_span_material

            projected.execute("BEGIN")
            original_offers,draft = _desktop_v3_span_material(projected,raw,**args)
            self.assertEqual(original_offers,(first_offer,second_offer))
            self.assertEqual((draft["from_sequence"],draft["to_sequence"]),(9,11))
            corrupt = dict(draft["events"][-1],payload=dict(draft["events"][-1]["payload"],handover_id=str(uuid4())))
            projected.execute("UPDATE d20_events SET body=? WHERE sequence=11",(canonical(corrupt).decode(),))
            with self.assertRaises(AccessDenied):
                _desktop_v3_span_material(projected,raw,**args)
            projected.rollback()
            projected.execute("UPDATE d21_delivery SET batch_sha256=? WHERE last_sequence=8",("0"*64,))
            projected.execute("PRAGMA query_only=ON")
            projected.execute("BEGIN")
            with self.assertRaises(OutboxQuarantined):
                read_desktop_v3_pending_offers(projected,raw,**args)
        self.assertEqual(store._desktop_outbox.verify(),original)
        return new,raw

    def _assert_unclaimed_v3_all_available(self, *, store, profile, credentials, operator, journal_writer,
            scope, local_publisher, gate, pointer, binding, credential_id, tls, registry, client, server, desktop_peer,
            authorize, key, pool, guard, old_offers, portal_stream, target, browser_approval=None, interleave_v3_progress=False, full_worker_v3=False,
            paired_review_only=False,boot_recovery=False,other_member=None,paired_admin_owner=False,shared_owned=False):
        from datetime import datetime, timezone
        from desktop_outbox import _journal_batch,read_guard
        from haos_card_offer import inspect_card_offer
        from haos_normal_catalog_issue import (
            DesktopV3ReceiptHandoff,capture_isolated_adopted_v3_catalog,observe_catalog_expansion_floor,
            open_isolated_desktop_v3_receipt,issue_reviewed_v3_catalog_transport,stage_reviewed_v3_card_issue,
            capture_bound_v3_preview)
        from portal.access_policy import Session
        from portal.content_transport import VerifiedEnvelope
        from portal.haos_card_delivery_transport import _frame
        from portal.haos_card_journal import _negotiate_portal_card_journal
        from portal.haos_card_provision import read_card_slot
        from portal.haos_offer_expand import _OPT,V3_CATALOG_ISSUE,V3_CATALOG_PROBE,receive_isolated_catalog_issue
        from portal.haos_shared_card_intake import SharedCardIntake
        from portal.haos_shared_reservation import decode_shared_group_offer

        def compare(read_desktop):
            until = monotonic()+6
            pm = pool.submit(_negotiate_portal_card_journal,server,registry=registry,binding=binding,
                             credential_id=credential_id,tls=tls,deadline=until)
            dm = negotiate_congregation_card_marker("desktop",client,authorize=authorize,
                                                   deadline=until,local_journal=read_desktop)
            return pm.result(timeout=6)[0],dm

        portal_marker,desk_marker = compare(store._desktop_outbox.verify)
        store._desktop_outbox._fixture_marker = desk_marker.participant("desktop")
        portal_before = _read_guard(guard)
        floor = observe_catalog_expansion_floor(store,marker=desk_marker,binding=binding,
            portal_guard=portal_before,authorize=authorize,deadline=monotonic()+6,opt_in=_OPT)
        group,_ = decode_shared_group_offer(old_offers[1],card_pair=binding)
        pending = replace(group,card_id=str(uuid4()),handover_id=str(uuid4()))
        third = profile.mutate("card.save",{"number":"703","name":"Unclaimed third territory"})["id"]
        with profile.transaction():
            profile.put("cards",dict(profile.require("cards",third),geo_polygon=[[9.76,55.55],[9.762,55.55],[9.762,55.553]]))
            cfg = profile.require("settings","config")
            profile.put("settings",dict(cfg,haos_portal_card_plan=[*cfg["haos_portal_card_plan"],third]))
        expected = inspect_card_offer(profile,credentials,journal_writer,operator,card_id=third,publisher_id=local_publisher)
        live = lambda:scope
        base = dict(floor=floor,pending_scope=pending,read_live_scope=live,marker=desk_marker,binding=binding,
                    portal_guard=portal_before,authorize=authorize,deadline=monotonic()+10,opt_in=_OPT)
        stage_args = dict(base,expected=expected,local_publisher_id=local_publisher,gate=gate,portal_pointer=pointer,
                          paper_removed=True,negotiate=lambda *_:desk_marker)
        with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0"}):
            with self.assertRaises(OutboxQuarantined):
                stage_reviewed_v3_card_issue(store,profile,credentials,journal_writer,operator,**stage_args)
        self.assertIsNone(profile.require("cards",third).get("haos_portal_hold"))
        from portal.haos_peer_transport import _read
        from portal.haos_card_startup import _CardCheck, _REQUEST
        from types import SimpleNamespace
        self.assertEqual(len(V3_CATALOG_ISSUE),len(_REQUEST))
        unopened = _CardCheck.__new__(_CardCheck)
        unopened.server = SimpleNamespace(tls=tls,registry=registry,pair=lambda:(binding,credential_id))
        client.sendall(V3_CATALOG_ISSUE)
        with self.assertRaises(AccessDenied):
            unopened._handle_authenticated_link(server,binding,credential_id)
        self.assertEqual(_read_guard(guard),portal_before)
        self.assertIsNone(profile.require("cards",third).get("haos_portal_hold"))
        with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1"}):
            handoff = DesktopV3ReceiptHandoff(store.root.parent.parent)
            if not boot_recovery:
                with self.assertRaises(OutboxQuarantined):
                    stage_reviewed_v3_card_issue(store,profile,credentials,journal_writer,operator,**stage_args)
            self.assertIsNone(profile.require("cards",third).get("haos_portal_hold"))
            self.assertIsNone(handoff.current())
            end = monotonic()+10

            def receive_wire(*,probe,end):
                opcode = V3_CATALOG_PROBE if probe else V3_CATALOG_ISSUE
                self.assertEqual(len(opcode),len(_REQUEST))
                self.assertEqual(_read(server,len(opcode),end),opcode)
                def scope_for(account,deadline):
                    self.assertEqual(account,scope.account_id)
                    return live
                def portal_wire_authorize():
                    from portal.haos_card_startup import _current_portal_binding

                    # Installed _CardCheck.authorize rereads the real card
                    # registry under its slot lock, not just the TLS pin.
                    self.assertEqual(_current_portal_binding(registry),(binding,credential_id))
                    self.assertEqual(tls.local_pin(server,binding=binding,credential_id=credential_id),
                                     binding.portal_pin)
                    return binding
                receive_isolated_catalog_issue(server,scope_for=scope_for,registry=registry,binding=binding,
                    credential_id=credential_id,tls=tls,witness_key=key,authorize=portal_wire_authorize,
                    deadline=end,opt_in=_OPT,probe=probe)

            from distrikt.app.haos_card_workspace import _open_authorized_card_slot

            slot_args = dict(peers=desktop_peer,credential_id=credential_id,binding=binding,
                             authorize=authorize,deadline=end,v3_issue_account=scope.account_id)
            with patch.dict("os.environ",{"LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"0"}):
                with self.assertRaises(AccessDenied):
                    with _open_authorized_card_slot(client,**slot_args):
                        self.fail("Unarmed V3 opener")
            store.close()
            from haos_card_offer import receive_paired_issuance_review_public_pin
            from portal import haos_peer_registry as portal_peers
            from portal.haos_offer_expand import send_local_issuance_review_public_pin

            with (patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0",
                                        "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"0"}),
                  patch.object(portal_peers,"DEPLOYMENT_ROOT",registry.path.parent.parent)):
                owned = portal_peers.HAOSPortalPeerRegistry.from_owned_admin_key()
                until = monotonic()+5
                sent_pin = pool.submit(send_local_issuance_review_public_pin,server,registry=registry,
                         binding=binding,credential_id=credential_id,tls=tls,deadline=until)
                with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,
                                               v3_issue_account=None)) as read_only:
                    public,pin = receive_paired_issuance_review_public_pin(read_only,deadline=until)
                    self.assertEqual(public,owned.admin.public_bytes_raw())
                    self.assertEqual(pin,sha256(public).hexdigest())
                    self.assertEqual(read_only._desktop_outbox.verify()["stream_sequence"],8)
                sent_pin.result(timeout=5)
            self.assertEqual(_read_guard(guard),portal_before)
            self.assertFalse((registry.path.parent.parent/"catalog-issuance-review-v1.json").exists())
            self.assertFalse((store.root.parent.parent/"catalog-issuance-paired-review-v1.json").exists())
            if paired_review_only:
                from time import sleep
                from haos_card_offer import (capture_catalog_setup_operator_preview, observe_reviewed_catalog_stage,
                    review_reciprocal_catalog_issuance,_verify_reciprocal_issuance_review)
                from haos_normal_desktop_issue import _paper_fence, bind_fictional_card_issue
                from portal.haos_offer_expand import (review_local_catalog_issuance,
                    apply_supervisor_catalog_owner_review,supervisor_catalog_owner_review,CATALOG_REVIEW_RECEIPT)
                from portal.haos_account_runtime import open_existing_haos_beta_login

                desktop_root, portal_root = store.root.parent.parent,registry.path.parent.parent
                pfile = portal_root/"catalog-issuance-review-v1.json"
                dfile = desktop_root/"catalog-issuance-paired-review-v1.json"

                def start_read(until):
                    return pool.submit(send_local_issuance_review_public_pin,server,registry=registry,
                        binding=binding,credential_id=credential_id,tls=tls,deadline=until)

                shared_proposal = []

                def exercise(runtime,workers,answer_scope,passkey):
                    snapshot = runtime.pointer()
                    desktop_approval = journal_writer.pointer()
                    profile_revision = profile.revision
                    until = monotonic()+8
                    from portal.haos_card_startup import _current_portal_binding
                    from portal.haos_offer_expand import CATALOG_REVIEW_PUBLIC_PIN

                    dispatcher = _CardCheck.__new__(_CardCheck)
                    dispatcher.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                        pair=lambda:_current_portal_binding(registry))
                    self.assertEqual(len(CATALOG_REVIEW_PUBLIC_PIN),len(_REQUEST))
                    sent = pool.submit(dispatcher._handle_authenticated_link,server,binding,credential_id)
                    client.sendall(CATALOG_REVIEW_PUBLIC_PIN)
                    with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                        desktop_guard = guarded._desktop_outbox.verify()
                        owned_key = desktop_root/"card-startup-receipt.key"
                        owned_key.touch(mode=0o600,exist_ok=False)
                        owned_key.write_bytes(key)
                        from threading import Lock

                        adapter = SimpleNamespace(store=profile,accounts=credentials,portal_probe_lock=Lock())
                        bind_fictional_card_issue(adapter,desktop_root)
                        adapter.haos_catalog_owner_paired_admin = paired_admin_owner
                        request = dict(card_id=third,publisher_id=local_publisher,catalog_review=True)
                        with self.assertRaises(AccessDenied):
                            adapter.haos_card_offer_preview(operator,request)
                        seen = []
                        def setup_probe(token,**selected):
                            later = start_read(until) if seen else None
                            if later is not None:
                                guarded._haos_card_exchange[4]()
                            checked = capture_catalog_setup_operator_preview(guarded,profile,credentials,
                                journal_writer,token,**selected,gate=gate,portal_pointer=snapshot,deadline=until)
                            seen.append(checked)
                            if later is not None:
                                later.result(timeout=5)
                            return checked
                        adapter.haos_catalog_setup_review_probe = setup_probe
                        with self.assertRaises(PermissionError):
                            adapter.haos_card_offer_preview("not-an-operator-session",request)
                        self.assertEqual(seen,[])
                        from threading import Thread
                        from urllib.error import HTTPError
                        from urllib.request import Request, urlopen
                        from server import Server

                        with Server(("127.0.0.1",0),profile) as http:
                            http.accounts = http.profiles.accounts = credentials
                            http.haos_card_offer_preview = adapter.haos_card_offer_preview
                            http.haos_card_offer_issue = adapter.haos_card_offer_issue
                            thread = Thread(target=http.serve_forever,kwargs={"poll_interval":.02},daemon=True)
                            thread.start()
                            try:
                                headers = {"Origin":http.origin,"Content-Type":"application/json"}
                                def post(path,body):
                                    with urlopen(Request(http.origin+path,data=json.dumps(body).encode(),
                                                         headers=headers),timeout=5) as reply:
                                        return json.load(reply),reply.headers

                                with self.assertRaises(HTTPError) as denied:
                                    post("/api/portal/card-preview",request)
                                self.assertIn(denied.exception.code,(401,403))
                                _,signed_in = post("/api/login",dict(name="Example admin",
                                                                  password="Example-test-Only-27!"))
                                headers["Cookie"] = signed_in["Set-Cookie"].split(";",1)[0]
                                with self.assertRaises(HTTPError) as no_csrf:
                                    post("/api/portal/card-preview",request)
                                self.assertEqual(no_csrf.exception.code,403)
                                headers["X-Distrikt-Token"] = http.profiles.csrf(headers["Cookie"].split("=",1)[1])
                                shown,_ = post("/api/portal/card-preview",request)
                                with self.assertRaises(HTTPError) as cannot_issue:
                                    post("/api/portal/card-issue",
                                        dict(confirmation=shown["proposal_sha256"],paper_removed=True))
                                self.assertEqual(cannot_issue.exception.code,409)
                                # Start a separate explicit local review. The
                                # opaque review token never qualifies as issue.
                                prepared,_ = post("/api/portal/card-preview",dict(request,prepare_local_review=True))
                                local_file = desktop_root/"catalog-issuance-local-consent-v1.json"
                                self.assertFalse(local_file.exists())
                                self.assertFalse(pfile.exists())
                                review_token = prepared["review_confirmation"]
                                with self.assertRaises(HTTPError) as not_issue:
                                    post("/api/portal/card-issue",dict(confirmation=review_token,paper_removed=True))
                                self.assertEqual(not_issue.exception.code,409)
                                confirm = dict(confirm_catalog_review=review_token,acknowledge_review_only=True)
                                with self.assertRaises(HTTPError):
                                    post("/api/portal/card-preview",dict(confirm,acknowledge_review_only=False))
                                csrf = headers.pop("X-Distrikt-Token")
                                with self.assertRaises(HTTPError) as no_review_csrf:
                                    post("/api/portal/card-preview",confirm)
                                self.assertEqual(no_review_csrf.exception.code,403)
                                headers["X-Distrikt-Token"] = csrf
                                if paired_admin_owner:
                                    from portal.haos_peer_transport import confirm_paired_catalog_owner

                                    substituted = dict(json.loads(seen[-1].proposal),portal_admin_sha256="0"*64)
                                    self.assertEqual(confirm_paired_catalog_owner(substituted,
                                        revalidate=lambda:self.fail("Mismatched Portal owner pin must be denied first")),
                                        "unverified")
                                    self.assertFalse(pfile.exists())
                                recorded,_ = post("/api/portal/card-preview",confirm)
                                self.assertEqual(recorded,dict(status=("paired_review_recorded" if paired_admin_owner
                                                                         else "desktop_review_recorded"),
                                                               proposal_sha256=shown["proposal_sha256"]))
                                local_review = json.loads(local_file.read_bytes())
                                self.assertEqual(local_review["phase"],"local-review-only")
                                draft = local_review["proposal"]
                                # This packet is only for the existing synthetic
                                # owner-option regression, never an HTTP/UI result.
                                owner_options = {"catalog_issuance_owner_review":json.dumps(dict(
                                    proposal_sha256=recorded["proposal_sha256"],account_id=draft["candidate"]["account_id"],
                                    group_id=draft["candidate"]["group_id"],portal_admin_sha256=draft["portal_admin_sha256"],
                                    portal_ack8_digest=draft["portal_ack8"]["digest"],
                                    portal_ack8_revision=draft["portal_ack8"]["revision"],confirm_review_only=True))}
                                self.assertEqual(pfile.exists(),paired_admin_owner)
                                self.assertFalse(dfile.exists())
                                with self.assertRaises(HTTPError):
                                    post("/api/portal/card-preview",confirm)
                            finally:
                                http.shutdown()
                                thread.join(timeout=2)
                        self.assertEqual(shown,dict(status="review_only",card="703",
                            publisher=profile.require("publishers",local_publisher)["name"],
                            group=profile.require("publishers",local_publisher)["group"],
                            portal_admin_fingerprint=pin,proposal_sha256=sha256(seen[0].proposal).hexdigest()))
                        self.assertEqual(len(seen),3)
                        self.assertEqual([item.proposal for item in seen],[seen[0].proposal]*3)
                        proposal = seen[0].proposal
                        with self.assertRaises(OutboxQuarantined):
                            adapter.haos_card_offer_issue(operator,dict(
                                confirmation=shown["proposal_sha256"],paper_removed=True))
                        adapter.haos_catalog_setup_review_probe = lambda *_args,**_kwargs: replace(
                            seen[0],expires=monotonic()-1)
                        with self.assertRaises(AccessDenied):
                            adapter.haos_card_offer_preview(operator,request)
                        adapter.haos_catalog_setup_review_probe = lambda *_args,**_kwargs: replace(
                            seen[0],candidate=replace(seen[0].candidate,workspace_revision="mismatch"))
                        with self.assertRaises(AccessDenied):
                            adapter.haos_card_offer_preview(operator,request)
                    sent.result(timeout=5)
                    from haos_card_offer import read_confirmed_catalog_review
                    from portal.haos_offer_expand import CATALOG_ADOPT_REVIEW, CATALOG_REVIEW_RECEIPT

                    def start_receipt(opcode=CATALOG_REVIEW_RECEIPT):
                        self.assertEqual(len(opcode),len(_REQUEST))
                        serving = pool.submit(dispatcher._handle_authenticated_link,server,binding,credential_id)
                        client.sendall(opcode)
                        return serving

                    if paired_admin_owner and not boot_recovery:
                        from portal.haos_offer_expand import current_paired_desktop_catalog_owner

                        owner = current_paired_desktop_catalog_owner()
                        self.assertEqual(owner,supervisor_catalog_owner_review(owner_options))
                        self.assertTrue(pfile.is_file())
                        self.assertFalse(dfile.exists())
                        until = monotonic()+5
                        served = start_receipt()  # No synthetic server owner override.
                        answered = workers.submit(self._answer_owned_catalog_fixture_scope,runtime,answer_scope,
                                                  served,until,scope.account_id)
                        with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,
                                                                      v3_issue_account=None)) as guarded:
                            received,received_pin = read_confirmed_catalog_review(guarded,
                                     reviewed_proposal=proposal,reviewed_public_pin=pin,deadline=until)
                            self.assertEqual((received,received_pin),(pfile.read_bytes(),public))
                        self.assertEqual(answered.result(timeout=5),"verified")
                        served.result(timeout=5)
                        return snapshot,proposal,received,None,owner_options,passkey

                    if not paired_admin_owner:
                        until = monotonic()+5
                        absent = start_receipt()
                        with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                            with self.assertRaises(AccessDenied):
                                observe_reviewed_catalog_stage(guarded,profile,credentials,journal_writer,operator,
                                    card_id=third,publisher_id=local_publisher,gate=gate,portal_pointer=snapshot,
                                    deadline=until,paper_removed=True)
                            self.assertIsNone(read_confirmed_catalog_review(guarded,reviewed_proposal=proposal,
                                                         reviewed_public_pin=pin,deadline=until))
                        absent.result(timeout=5)
                        self.assertFalse(pfile.exists())
                        self.assertFalse(dfile.exists())
                        with self.assertRaises(AccessDenied):
                            review_local_catalog_issuance(runtime,requested_account=scope.account_id,
                                requested_group=scope.group_id,desktop_proposal_sha256=sha256(proposal).hexdigest())
                        self.assertFalse(pfile.exists())
                        self.assertIsNone(supervisor_catalog_owner_review({}))
                        self.assertEqual(apply_supervisor_catalog_owner_review(runtime,None),"disabled")
                        with self.assertRaises(AccessDenied):
                            supervisor_catalog_owner_review({"catalog_issuance_owner_review":True})
                        owner = supervisor_catalog_owner_review(owner_options)
                        self.assertEqual((owner.account_id,owner.group_id,owner.proposal_sha256,owner.portal_admin_sha256),
                                         (scope.account_id,scope.group_id,sha256(proposal).hexdigest(),pin))
                        with self.assertRaises(AccessDenied):
                            apply_supervisor_catalog_owner_review(runtime,replace(owner,portal_admin_sha256="0"*64))
                        self.assertFalse(pfile.exists())
                        reviewed = workers.submit(apply_supervisor_catalog_owner_review,runtime,owner)
                        until = monotonic()+5
                        while not reviewed.done() and monotonic()<until:
                            demand = runtime._scope_broker._pending
                            if demand is not None and not demand.claimed:
                                self.assertEqual(answer_scope(),"verified")
                                break
                            sleep(.005)
                        self.assertEqual(reviewed.result(timeout=5),"recorded")
                        dispatcher.server.catalog_owner_review = owner
                    self.assertFalse(dfile.exists())
                    self.assertEqual(_read_guard(guard),portal_before)
                    until = monotonic()+5
                    wrong = start_receipt()
                    with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                        self.assertEqual(receive_paired_issuance_review_public_pin(guarded,deadline=until),(public,pin))
                        _frame(client,b"D",64,until,b"f"*64)
                        with self.assertRaises(AccessDenied):
                            wrong.result(timeout=3)
                    self.assertFalse(dfile.exists())

                    # A fresh, independently approved read recovers without ever
                    # resubmitting either operator's local review.
                    until = monotonic()+8
                    sent = start_receipt(CATALOG_ADOPT_REVIEW)
                    def answer_receipt():
                        while not sent.done() and monotonic()<until:
                            demand = runtime._scope_broker._pending
                            if demand is not None and not demand.claimed:
                                return answer_scope()
                            sleep(.005)
                        self.fail("The signed receipt must revalidate actual live account scope")
                    answering = workers.submit(answer_receipt)
                    with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                        received,received_key = read_confirmed_catalog_review(guarded,reviewed_proposal=proposal,
                                                                  reviewed_public_pin=pin,deadline=until)
                        self.assertEqual(answering.result(timeout=5),"verified")
                        self.assertEqual((received,received_key),(pfile.read_bytes(),public))
                        # The Desktop review independently refreshes its paired marker.
                        digest = review_reciprocal_catalog_issuance(profile,credentials,journal_writer,operator,
                            card_store=guarded,card_id=third,publisher_id=local_publisher,gate=gate,
                            portal_pointer=snapshot,deadline=until,reviewed_proposal=proposal,
                            portal_review=received,portal_admin_public=received_key,
                            reviewed_portal_admin_sha256=pin,confirm_local_review=True)
                        self.assertEqual(digest,sha256(dfile.read_bytes()).hexdigest())
                        self.assertEqual(guarded._desktop_outbox.verify(),desktop_guard)
                    sent.result(timeout=5)

                    from haos_card_offer import inspect_reviewed_catalog_selection

                    until = monotonic()+8
                    sent = start_receipt()
                    answering = workers.submit(answer_receipt)
                    with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                        inputs = dict(card_id=third,publisher_id=local_publisher,gate=gate,
                                      portal_pointer=snapshot,deadline=until)
                        with self.assertRaises(AccessDenied):
                            inspect_reviewed_catalog_selection(guarded,profile,credentials,journal_writer,operator,
                                **dict(inputs,card_id=uuid4().hex))
                        selected = inspect_reviewed_catalog_selection(guarded,profile,credentials,journal_writer,
                                                                   operator,**inputs)
                        self.assertEqual((selected.candidate.card_id,selected.proposal_sha256,
                                          selected.portal_receipt_sha256),
                                         (third,sha256(proposal).hexdigest(),sha256(received).hexdigest()))
                        self.assertEqual(guarded._desktop_outbox.verify(),desktop_guard)
                        self.assertFalse(_paper_fence(desktop_root,third))
                    self.assertEqual(answering.result(timeout=5),"verified")
                    sent.result(timeout=5)

                    until = monotonic()+8
                    sent = start_receipt()
                    answering = workers.submit(answer_receipt)
                    with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                        inputs = dict(card_id=third,publisher_id=local_publisher,gate=gate,
                                      portal_pointer=snapshot,deadline=until)
                        with self.assertRaises(AccessDenied):
                            observe_reviewed_catalog_stage(guarded,profile,credentials,journal_writer,operator,**inputs)
                        with self.assertRaises(AccessDenied):
                            observe_reviewed_catalog_stage(guarded,profile,credentials,journal_writer,operator,
                                **dict(inputs,card_id=uuid4().hex,paper_removed=True))
                        preflight = observe_reviewed_catalog_stage(guarded,profile,credentials,
                                                       journal_writer,operator,**inputs,paper_removed=True)
                        self.assertEqual((preflight.candidate.card_id,preflight.proposal_sha256,
                                          preflight.portal_receipt_sha256),
                                         (third,sha256(proposal).hexdigest(),sha256(received).hexdigest()))
                        self.assertEqual(guarded._desktop_outbox.verify(),desktop_guard)
                        self.assertFalse(_paper_fence(desktop_root,third))
                    self.assertEqual(answering.result(timeout=5),"verified")
                    sent.result(timeout=5)
                    self.assertEqual((runtime.pointer(),journal_writer.pointer(),profile.revision),
                                     (snapshot,desktop_approval,profile_revision))
                    self.assertEqual(json.loads(dfile.read_bytes()),_verify_reciprocal_issuance_review(
                        proposal,pfile.read_bytes(),public))
                    if shared_owned:
                        from haos_card_offer import bind_shared_catalog_group_review,verify_paired_shared_catalog_group_review
                        from haos_normal_desktop_issue import _write_card_sidecar
                        from portal.haos_peer_transport import confirm_paired_catalog_owner

                        previews = []
                        for local in (local_publisher,other_member[1]):
                            until = monotonic()+7
                            staged = start_read(until)
                            with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,
                                                                          v3_issue_account=None)) as guarded:
                                previews.append(capture_catalog_setup_operator_preview(guarded,profile,credentials,
                                     journal_writer,operator,card_id=third,publisher_id=local,
                                     gate=gate,portal_pointer=snapshot,deadline=until))
                            staged.result(timeout=5)
                        proof = bind_shared_catalog_group_review(tuple(previews))
                        with credentials.authorized_session(operator) as user:
                            _write_card_sidecar(desktop_root,"catalog-shared-group-review-v1.json",
                                                dict(proof,role="desktop",operator_id=user["id"]))
                        confirmation = confirm_paired_catalog_owner(proof,revalidate=lambda:True)
                        reviewed = verify_paired_shared_catalog_group_review(proof,confirmation)
                        _write_card_sidecar(desktop_root,"catalog-shared-group-paired-review-v1.json",reviewed)
                        shared_proposal.append(proof)
                    return snapshot,proposal,pfile.read_bytes(),dfile.read_bytes(),owner_options,passkey

                with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0",
                                               "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"0"}):
                    if shared_owned:
                        peer_scope,peer_publisher,peer_approval = other_member
                        other_passkey = self._assert_v3_protected_http(profile=profile,credentials=credentials,
                            operator=operator,local_publisher=peer_publisher,approval=peer_approval,
                            journal_writer=journal_writer,scope=peer_scope,desk_root=desktop_root,
                            portal_root=portal_root,run_card=None,expected_ids=None,claim=None,accept_claim=None,
                            perform_terminal=False,review_after_enrollment=lambda _r,_w,_a,key:key)
                    snapshot,proposal,portal_bytes,desktop_bytes,owner_options,retained_passkey = self._assert_v3_protected_http(
                        profile=profile,credentials=credentials,operator=operator,local_publisher=local_publisher,
                        approval=browser_approval,journal_writer=journal_writer,scope=scope,desk_root=desktop_root,
                        portal_root=portal_root,run_card=None,expected_ids=None,claim=None,accept_claim=None,
                        perform_terminal=False,review_after_enrollment=exercise)
                    from distrikt.app import haos_peer_registry as desk_registry
                    if paired_admin_owner and not boot_recovery:
                        from portal.haos_offer_expand import current_paired_desktop_catalog_owner

                        with (patch.object(portal_peers,"DEPLOYMENT_ROOT",portal_root),
                              patch.object(desk_registry,"DEPLOYMENT_ROOT",desktop_root),
                              open_existing_haos_beta_login(_normal_sink=lambda invitation:None) as restarted):
                            self.assertEqual(restarted.pointer(),snapshot)
                            self.assertEqual(current_paired_desktop_catalog_owner().proposal_sha256,sha256(proposal).hexdigest())
                        self.assertEqual(pfile.read_bytes(),portal_bytes)
                        self.assertFalse(dfile.exists())
                        self.assertEqual(_read_guard(guard),portal_before)
                        self.assertFalse(_paper_fence(desktop_root,third))
                        return
                    if not paired_admin_owner:
                        with (patch.object(portal_peers,"DEPLOYMENT_ROOT",portal_root),
                              patch.object(desk_registry,"DEPLOYMENT_ROOT",desktop_root),
                              open_existing_haos_beta_login(_normal_sink=lambda invitation:None) as reopened):
                            self.assertEqual(reopened.pointer(),snapshot)
                            owner = supervisor_catalog_owner_review(owner_options)
                            self.assertEqual(apply_supervisor_catalog_owner_review(reopened,owner),"already_recorded")
                            with self.assertRaises(AccessDenied):
                                apply_supervisor_catalog_owner_review(reopened,replace(owner,group_id=str(uuid4())))
                            self.assertEqual(apply_supervisor_catalog_owner_review(reopened,
                                                 supervisor_catalog_owner_review({})),"disabled")
                            disabled_peer = _CardCheck.__new__(_CardCheck)
                            from portal.haos_card_startup import _current_portal_binding
                            disabled_peer.server = SimpleNamespace(runtime=reopened,registry=registry,tls=tls,
                                     pair=lambda:_current_portal_binding(registry),catalog_owner_review=None)
                            until = monotonic()+5
                            no_export = pool.submit(disabled_peer._handle_authenticated_link,server,binding,credential_id)
                            client.sendall(CATALOG_REVIEW_RECEIPT)
                            with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,
                                                                         v3_issue_account=None)) as guarded:
                                with self.assertRaises(AccessDenied):
                                    observe_reviewed_catalog_stage(guarded,profile,credentials,journal_writer,operator,
                                        card_id=third,publisher_id=local_publisher,gate=gate,portal_pointer=snapshot,
                                        deadline=until,paper_removed=True)
                            no_export.result(timeout=5)
                            until = monotonic()+5
                            sent = start_read(until)
                            with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,
                                                                         v3_issue_account=None)) as guarded:
                                self.assertEqual(receive_paired_issuance_review_public_pin(guarded,deadline=until),(public,pin))
                                self.assertEqual(guarded._desktop_outbox.verify()["stream_sequence"],8)
                            sent.result(timeout=5)
                            with self.assertRaises(AccessDenied), _open_authorized_card_slot(client,**dict(slot_args,deadline=until)):
                                self.fail("Review files must not arm ordinary V3 issue")
                    self.assertEqual((pfile.read_bytes(),dfile.read_bytes()),(portal_bytes,desktop_bytes))
                    self.assertEqual(json.loads(desktop_bytes),_verify_reciprocal_issuance_review(proposal,portal_bytes,public))
                    self.assertEqual(_read_guard(guard),portal_before)
                    self.assertFalse(_paper_fence(desktop_root,third))
                if not boot_recovery:
                    return
                pointer = snapshot
            if boot_recovery:
                from haos_card_offer import observe_reviewed_catalog_stage
                from haos_normal_catalog_issue import verify_normal_catalog_boot_link
                from haos_normal_desktop_issue import _paper_fence
                from portal.haos_account_runtime import serve_owned_peer_transport
                from portal.haos_offer_expand import (owned_catalog_offer_ids, serve_owned_reviewed_catalog_issue,
                    current_paired_desktop_catalog_owner, OWNED_CATALOG_ISSUE, ReviewedCatalogIssueListener)
                from portal import haos_peer_transport
                from test_portal_d19_pairing import free_port
                from time import sleep

                with self.assertRaises(OutboxQuarantined):
                    verify_normal_catalog_boot_link(client,binding=binding,authorize=authorize,deadline=monotonic()+5,
                        credential_id=credential_id,witness_key=key)
                owner = supervisor_catalog_owner_review(owner_options)
                with (patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0",
                                              "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"0"}),
                      patch.object(portal_peers,"DEPLOYMENT_ROOT",portal_root),
                      patch.object(desk_registry,"DEPLOYMENT_ROOT",desktop_root),
                      patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
                      patch.object(haos_peer_transport,"PORT",free_port()),
                      open_existing_haos_beta_login(_normal_sink=lambda _:None) as runtime,
                      serve_owned_peer_transport(runtime),
                      ThreadPoolExecutor(max_workers=1) as broker):
                    until = monotonic()+10
                    wire = dict(registry=registry,binding=binding,credential_id=credential_id,tls=tls,
                                witness_key=key,authorize=authorize,deadline=until)
                    with self.assertRaises(AccessDenied):
                        serve_owned_reviewed_catalog_issue(server,runtime=runtime,owner_current=lambda:None,**wire)
                    self.assertFalse(_paper_fence(desktop_root,third))
                    owner_getter = current_paired_desktop_catalog_owner if paired_admin_owner else lambda:owner
                    if paired_admin_owner:
                        dispatcher = _CardCheck.__new__(_CardCheck)
                        from portal.haos_card_startup import _current_portal_binding
                        from portal.haos_offer_expand import SHARED_CATALOG_ISSUE,SHARED_CATALOG_PREVIEW
                        from portal.card_assignments import _pack

                        dispatcher.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                            pair=lambda:_current_portal_binding(registry))
                        opcode = SHARED_CATALOG_ISSUE if shared_owned else OWNED_CATALOG_ISSUE
                        self.assertEqual(len(opcode),len(_REQUEST))
                        self.assertEqual(len(SHARED_CATALOG_PREVIEW),len(_REQUEST))
                        denied = pool.submit(dispatcher._handle_authenticated_link,server,binding,credential_id)
                        client.sendall(opcode)
                        with self.assertRaises(AccessDenied):
                            denied.result(timeout=5)
                        self.assertFalse(_paper_fence(desktop_root,third))
                        key_file = registry.path.parent.parent/"card-startup-receipt.key"
                        if not key_file.exists():
                            key_file.touch(mode=0o600)
                            key_file.write_bytes(key)
                        dispatcher.server._reviewed_catalog_issue_listener = ReviewedCatalogIssueListener(runtime,registry)
                        from distrikt.app import haos_reviewed_card_sender as sender
                        from haos_normal_catalog_issue import DesktopReviewedCatalogIssueWorker
                        from threading import Lock, Thread
                        from urllib.error import HTTPError
                        from urllib.request import Request, urlopen
                        from server import Server

                        served_counts = []
                        def relay(exchange,*,deadline):
                            receiving = pool.submit(dispatcher._handle_authenticated_link,server,binding,credential_id)
                            def answer_scopes():
                                served = 0
                                while not receiving.done() and monotonic()<deadline:
                                    demand = runtime._scope_broker._pending
                                    if demand is not None and not demand.claimed:
                                        self.assertEqual(demand.account_id,scope.account_id)
                                        self.assertEqual(haos_peer_transport.answer_portal_access_once(profile),"verified")
                                        served += 1
                                    else:
                                        sleep(.004)
                                return served
                            answering = broker.submit(answer_scopes)
                            try:
                                result = exchange(client,peers=desktop_peer,credential_id=credential_id,
                                                  witness_key=key,deadline=deadline)
                            except Exception:
                                if receiving.done():
                                    receiving.result()
                                raise
                            receiving.result(timeout=5)
                            served_counts.append(answering.result(timeout=5))
                            return result

                        def owned_v2_fixture(link, *, peers, credential_id, deadline):
                            # The fixture opens its exact V2 mTLS card link before
                            # installing the separate V1 account registry.
                            self.assertIs(link,client)
                            self.assertIs(peers,desktop_peer)
                            self.assertEqual(credential_id,wire["credential_id"])
                            self.assertEqual(authorize(),binding)
                            return binding,authorize,deadline

                        with (Server(("127.0.0.1",0),profile) as http,
                              patch.object(sender,"_run_pending_exchange",relay),
                              patch("distrikt.app.haos_card_workspace._authorize_haos_desktop_card_peer",
                                    side_effect=owned_v2_fixture)):
                            http.accounts = http.profiles.accounts = credentials
                            http.portal_probe_lock = Lock()
                            bind_fictional_card_issue(http,desktop_root)
                            thread = Thread(target=http.serve_forever,kwargs={"poll_interval":.02},daemon=True)
                            thread.start()
                            try:
                                headers = {"Origin":http.origin,"Content-Type":"application/json"}
                                def post(path,body):
                                    with urlopen(Request(http.origin+path,data=json.dumps(body).encode(),
                                                         headers=headers),timeout=12) as reply:
                                        return json.load(reply),reply.headers
                                _,signed_in = post("/api/login",dict(name="Example admin",
                                                                  password="Example-test-Only-27!"))
                                headers["Cookie"] = signed_in["Set-Cookie"].split(";",1)[0]
                                headers["X-Distrikt-Token"] = http.profiles.csrf(headers["Cookie"].split("=",1)[1])
                                request = dict(card_id=third,publisher_id=local_publisher)
                                if shared_owned:
                                    request.update(catalog_shared_reviewed_issue=True,second_publisher_id=other_member[1])
                                else:
                                    request["catalog_owned_reviewed_issue"] = True
                                with self.assertRaises(HTTPError):
                                    post("/api/portal/card-preview",request)
                                self.assertFalse(_paper_fence(desktop_root,third))
                                http.haos_reviewed_catalog_issue_worker = DesktopReviewedCatalogIssueWorker(http,desktop_root)
                                shown,_ = post("/api/portal/card-preview",request)
                                permit = shown["confirmation"]
                                with self.assertRaises(HTTPError):
                                    post("/api/portal/card-issue",dict(confirmation=permit,paper_removed=False))
                                self.assertFalse(_paper_fence(desktop_root,third))
                                result,_ = post("/api/portal/card-issue",dict(confirmation=permit,paper_removed=True))
                                self.assertEqual(result,{"status":"received"})
                                source = _pack(shared_proposal[0]) if shared_owned else proposal
                                card,handover = owned_catalog_offer_ids(sha256(source).hexdigest())
                                selected = replace(pending,card_id=card,handover_id=handover)
                                with self.assertRaises(HTTPError):
                                    post("/api/portal/card-issue",dict(confirmation=permit,paper_removed=True))
                                self.assertEqual(served_counts,[0,1] if shared_owned else [1,2])
                            finally:
                                http.shutdown()
                                thread.join(timeout=2)
                    else:
                        receiving = pool.submit(serve_owned_reviewed_catalog_issue,server,runtime=runtime,
                                                 owner_current=owner_getter,**wire)

                        def answer_scopes():
                            served = 0
                            while not receiving.done() and monotonic()<until:
                                demand = runtime._scope_broker._pending
                                if demand is not None and not demand.claimed:
                                    self.assertEqual(demand.account_id,scope.account_id)
                                    self.assertEqual(haos_peer_transport.answer_portal_access_once(profile),"verified")
                                    served += 1
                                else:
                                    sleep(.004)
                            return served
                        answering = broker.submit(answer_scopes)
                        with _open_authorized_card_slot(client,**dict(slot_args,deadline=until,v3_issue_account=None)) as guarded:
                            review_args = dict(card_id=third,publisher_id=local_publisher,gate=gate,portal_pointer=pointer,
                                               deadline=until)
                            with self.assertRaises(AccessDenied):
                                observe_reviewed_catalog_stage(guarded,profile,credentials,journal_writer,operator,**review_args)
                            ticket = observe_reviewed_catalog_stage(guarded,profile,credentials,journal_writer,operator,
                                                                   **review_args,paper_removed=True)
                            card,handover = owned_catalog_offer_ids(ticket.proposal_sha256)
                            selected = replace(pending,card_id=card,handover_id=handover)
                            issue_args = dict(connection=client,credential_id=credential_id,witness_key=key,binding=binding,
                                authorize=authorize,deadline=until,expected=ticket.candidate,local_publisher_id=local_publisher,
                                gate=gate,portal_pointer=pointer,read_live_scope=live,paper_removed=True,
                                handoff=None,opt_in=_OPT,reviewed_stage=ticket)
                            with self.assertRaises(OutboxQuarantined):
                                issue_reviewed_v3_catalog_transport(guarded,profile,credentials,journal_writer,operator,
                                    pending_scope=pending,**issue_args)
                            self.assertFalse(_paper_fence(desktop_root,third))
                            try:
                                self.assertEqual(issue_reviewed_v3_catalog_transport(guarded,profile,credentials,journal_writer,
                                    operator,pending_scope=selected,**issue_args),{"status":"desktop-adopted","acknowledged":11})
                            except Exception:
                                if receiving.done():
                                    receiving.result()
                                raise
                            with self.assertRaises(OutboxQuarantined):
                                issue_reviewed_v3_catalog_transport(guarded,profile,credentials,journal_writer,operator,
                                    pending_scope=selected,**issue_args)
                        receiving.result(timeout=5)
                        self.assertEqual(answering.result(timeout=5),2)
                self.assertTrue(_paper_fence(desktop_root,third))
            else:
                from haos_normal_desktop_issue import bind_fictional_card_issue, _paper_fence

                root = store.root.parent.parent
                desk_key = root/"card-startup-receipt.key"
                if boot_recovery:
                    self.assertEqual(desk_key.read_bytes(),key)
                    from haos_normal_catalog_issue import verify_normal_catalog_boot_link

                    with self.assertRaises(OutboxQuarantined):
                        verify_normal_catalog_boot_link(client,binding=binding,authorize=authorize,deadline=monotonic()+5,
                            credential_id=credential_id,witness_key=key)
                else:
                    desk_key.touch(mode=0o600,exist_ok=False)
                    desk_key.write_bytes(key)
                operator_server = SimpleNamespace(store=profile,accounts=credentials,haos_v3_read_handoff=handoff)
                bind_fictional_card_issue(operator_server,root)
                preview_request = dict(card_id=third,publisher_id=local_publisher,catalog_expansion=True)

                def controlled_transport(owner,root_arg,token,*,publisher_id,expected,
                                         paper_removed,preview=None):
                    self.assertEqual((owner,root_arg,token,publisher_id),(operator_server,root,operator,local_publisher))
                    from desktop_outbox import require as desktop_require

                    desktop_require(inspect_card_offer(profile,credentials,journal_writer,operator,
                        card_id=expected.card_id,publisher_id=publisher_id)==expected)
                    now = monotonic()+8
                    probe = not paper_removed
                    receiving = pool.submit(receive_wire,probe=probe,end=now)
                    with _open_authorized_card_slot(client,**dict(slot_args,deadline=now),v3_probe=probe) as issuing:
                        if probe:
                            result = capture_bound_v3_preview(issuing,connection=client,credential_id=credential_id,
                                                            actor=scope,expected=expected,deadline=now)
                        else:
                            result = issue_reviewed_v3_catalog_transport(issuing,profile,credentials,journal_writer,operator,
                                connection=client,credential_id=credential_id,witness_key=key,binding=binding,
                                authorize=authorize,deadline=now,expected=expected,local_publisher_id=local_publisher,
                                gate=gate,portal_pointer=pointer,read_live_scope=live,pending_scope=pending,
                                paper_removed=True,handoff=handoff,opt_in=_OPT,preview=preview)
                    receiving.result(timeout=5)
                    return result

                def stage_after_marker_window(*args,**kwargs):
                    from time import sleep

                    negotiate = kwargs["negotiate"]
                    def delayed_negotiate(*inputs):
                        result = negotiate(*inputs)
                        sleep(2.15)
                        return result
                    return stage_reviewed_v3_card_issue(*args,**dict(kwargs,negotiate=delayed_negotiate))

                from haos_normal_catalog_issue import persist_v3_ack11_reopen_material, reopen_v3_ack11_from_durable_material

                def persist_wire_before_adoption(pending_view,**material):
                    persist_v3_ack11_reopen_material(pending_view,**material)
                    with self.assertRaises(OutboxQuarantined), reopen_v3_ack11_from_durable_material(
                            binding=binding,marker=pending_view.marker,authorize=authorize,
                            deadline=pending_view.deadline,credential_id=credential_id,witness_key=key):
                        self.fail("Persisted ACK11 wire material alone may not advance a pending D20 journal")

                with (patch.dict("os.environ",{"LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"1"}),
                      patch("haos_normal_catalog_issue.persist_v3_ack11_reopen_material",
                            side_effect=persist_wire_before_adoption),
                      patch("haos_normal_catalog_issue.stage_reviewed_v3_card_issue",side_effect=stage_after_marker_window),
                      patch("haos_normal_catalog_issue.issue_provisioned_v3_catalog",side_effect=controlled_transport)):
                    from desktop_outbox import guard_path as desktop_guard_path, read_guard as saved_guard
                    before_preview = saved_guard(desktop_guard_path(store.root))
                    preview = operator_server.haos_card_offer_preview(operator,preview_request)
                    self.assertEqual(saved_guard(desktop_guard_path(store.root)),before_preview)
                    self.assertFalse(_paper_fence(root,third))
                    self.assertEqual(_read_guard(guard),portal_before)
                    self.assertIsNone(handoff.current())
                    body = dict(confirmation=preview["confirmation"],paper_removed=True)
                    with self.assertRaises(OutboxQuarantined):
                        operator_server.haos_card_offer_issue("wrong-session",body)
                    with patch("haos_normal_desktop_issue.monotonic",return_value=monotonic()+31):
                        with self.assertRaises(OutboxQuarantined):
                            operator_server.haos_card_offer_issue(operator,body)
                    self.assertFalse(_paper_fence(root,third))
                    if not boot_recovery:
                        changed = operator_server.haos_card_offer_preview(operator,preview_request)
                        with profile.transaction():
                            profile.put("cards",dict(profile.require("cards",third),name="Changed after preview"))
                        stale = operator_server.haos_card_offer_issue(operator,
                            dict(confirmation=changed["confirmation"],paper_removed=True))
                        self.assertEqual(stale,{"status":"not_sent"})
                    self.assertFalse(_paper_fence(root,third))
                    self.assertEqual(_read_guard(guard),portal_before)
                    self.assertEqual(saved_guard(desktop_guard_path(store.root)),before_preview)
                    fresh = operator_server.haos_card_offer_preview(operator,preview_request)
                    sent = operator_server.haos_card_offer_issue(operator,
                        dict(confirmation=fresh["confirmation"],paper_removed=True))
                self.assertEqual(sent,{"status":"received"})
        if boot_recovery:
            from portal.haos_card_startup import CATALOG_BOOT_RECOVERY,_current_portal_binding
            from desktop_outbox import guard_path,read_guard

            desk_before = read_guard(guard_path(store.root))
            portal_before = _read_guard(guard)
            self.assertEqual(len(CATALOG_BOOT_RECOVERY),len(_REQUEST))
            # Fresh real role runtime, no issue-only flags or seeded handoff.
            with (patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0",
                                          "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"0"}),
                  patch.object(portal_peers,"DEPLOYMENT_ROOT",portal_root),
                  patch.object(desk_registry,"DEPLOYMENT_ROOT",desktop_root),
                  open_existing_haos_beta_login(_normal_sink=lambda _:None) as runtime):
                boot_peer = _CardCheck.__new__(_CardCheck)
                boot_peer.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                    pair=lambda:_current_portal_binding(registry),catalog_owner_review=None)

                def verify():
                    receiving = pool.submit(boot_peer._handle_authenticated_link,server,binding,credential_id)
                    status = verify_normal_catalog_boot_link(client,binding=binding,authorize=authorize,
                            deadline=monotonic()+6,credential_id=credential_id,witness_key=key,shared=shared_owned)
                    receiving.result(timeout=5)
                    return status

                self.assertEqual(verify(),{"status":"verified_read_only","progress":0})
                owned_consent = desktop_root/("catalog-shared-group-review-v1.json" if shared_owned else
                                               "catalog-issuance-local-consent-v1.json")
                saved = owned_consent.with_suffix(".fixture-withheld")
                owned_consent.rename(saved)
                try:
                    with self.assertRaises(AccessDenied):
                        verify()
                finally:
                    saved.rename(owned_consent)
                self.assertEqual(verify(),{"status":"verified_read_only","progress":0})
            from distrikt.app.haos_reviewed_browser_peer import _answer_owned_catalog_browser_read

            portal_key = portal_root/"card-startup-receipt.key"
            if portal_key.exists():
                self.assertEqual(portal_key.read_bytes(),key)
            else:
                portal_key.touch(mode=0o600,exist_ok=False)
                portal_key.write_bytes(key)

            def protected_read(runtime, *, operation,answer_scope):
                self.assertIn(operation,("cards.available","cards.mine","cards.claim","loans.retain","loans.return"))
                writing = operation in ("cards.claim","loans.retain","loans.return")
                reviewed_actor = runtime._login._reviewed_card_lease._pending.scope.account_id==scope.account_id
                handler = _CardCheck.__new__(_CardCheck)
                handler.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                    pair=lambda:_current_portal_binding(registry),catalog_owner_review=None)
                until = monotonic()+6
                receiving = pool.submit(handler._handle_authenticated_link,server,binding,credential_id)
                with patch("distrikt.app.haos_card_workspace._authorize_haos_desktop_card_peer",
                            side_effect=lambda link,**kw:(binding,authorize,kw["deadline"])):
                    try:
                        reply = _answer_owned_catalog_browser_read(client,peers=desktop_peer,
                            credential_id=credential_id,witness_key=key,deadline=until,allow_member_action=writing,
                            shared=shared_owned)
                        if shared_owned and writing and not reviewed_actor:
                            self.assertIn(reply,(True,"portal-claim-possible"))
                        else:
                            self.assertEqual(reply,"portal-claim-possible" if writing and reviewed_actor else True)
                        # Deliberately do not relay the action hint into any
                        # worker or reuse a live pre-claim store on recovery.
                    except Exception:
                        if receiving.done():
                            receiving.result()
                        raise
                receiving.result(timeout=5)

            def settle_without_hint(runtime,workers,answer_scope,step=1):
                from time import sleep
                from haos_normal_catalog_issue import (settle_owned_first_claim_link,_d23_reopen_filename,
                    _FIRST_D23_PREPARED_RECOVERY,persist_v3_d23_reopen_material,
                    next_owned_catalog_settlement_step)
                from portal.haos_offer_ack_reconcile import owned_claim_poll_guard

                local_before = read_guard(guard_path(store.root))
                self.assertEqual(local_before["state"]["guard_revision"],desk_before["state"]["guard_revision"]+step-1)
                committed_claim = _read_guard(guard)
                self.assertNotEqual(committed_claim,portal_before)
                from haos_normal_catalog_issue import _d23_prepared_recovery_filename

                initial = store.root.parent/_d23_reopen_filename(step)
                recovered = store.root.parent/_d23_prepared_recovery_filename(step)
                self.assertFalse(initial.exists())

                actual_winner = None
                if shared_owned:
                    from haos_normal_catalog_issue import discover_shared_catalog_winner_link
                    from portal.haos_offer_ack_reconcile import SHARED_CATALOG_WINNER_STATUS

                    self.assertEqual(len(SHARED_CATALOG_WINNER_STATUS),len(_REQUEST))
                    probe = _CardCheck.__new__(_CardCheck)
                    probe.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                        pair=lambda:_current_portal_binding(registry))
                    sent = pool.submit(probe._handle_authenticated_link,server,binding,credential_id)
                    observed = discover_shared_catalog_winner_link(client,binding=binding,
                        authorize=authorize,deadline=monotonic()+5)
                    sent.result(timeout=5)
                    self.assertEqual(observed,{"account_id":scope.account_id,"step":step})
                    self.assertEqual(_read_guard(guard),committed_claim)
                    actual_winner = observed["account_id"]

                def selected_checkpoint():
                    return next_owned_catalog_settlement_step(binding=binding,authorize=authorize,witness_key=key)

                def normal_poll():
                    selected_step = selected_checkpoint()
                    self.assertEqual(selected_step,step)
                    until = monotonic()+8
                    before = _read_guard(guard)
                    handler = _CardCheck.__new__(_CardCheck)
                    handler.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                        pair=lambda:_current_portal_binding(registry),catalog_owner_review=None)
                    serving = pool.submit(handler._handle_authenticated_link,server,binding,credential_id)

                    def answer_current():
                        while not serving.done() and monotonic()<until:
                            demand = runtime._scope_broker._pending
                            if demand is not None and not demand.claimed:
                                self.assertEqual(demand.account_id,scope.account_id)
                                return answer_scope()
                            sleep(.004)
                        self.fail("Receipt recovery must check the actual member again")
                    answered = workers.submit(answer_current)
                    try:
                        return settle_owned_first_claim_link(client,binding=binding,authorize=authorize,
                             peers=desktop_peer,credential_id=credential_id,witness_key=key,deadline=until,
                             step=selected_step,shared_account=actual_winner)
                    finally:
                        self.assertEqual(answered.result(timeout=5),"verified")
                        serving.result(timeout=5)
                        self.assertTrue(owned_claim_poll_guard(before,_read_guard(guard)))

                class SimulatedLocalStop(RuntimeError):
                    pass

                def stop_before_prepare(*_args,**_kwargs):
                    raise SimulatedLocalStop("before prepare")

                with patch("haos_normal_catalog_issue.persist_v3_d23_reopen_material",side_effect=stop_before_prepare):
                    with self.assertRaisesRegex(SimulatedLocalStop,"before prepare"):
                        normal_poll()
                self.assertFalse(initial.exists())
                self.assertFalse(recovered.exists())
                self.assertEqual(read_guard(guard_path(store.root)),local_before)

                def stop_after_durable_prepare(*args,**kwargs):
                    persist_v3_d23_reopen_material(*args,**kwargs)
                    raise SimulatedLocalStop("after durable prepare")

                with patch("haos_normal_catalog_issue.persist_v3_d23_reopen_material",side_effect=stop_after_durable_prepare):
                    with self.assertRaisesRegex(SimulatedLocalStop,"after durable prepare"):
                        normal_poll()
                self.assertTrue(initial.is_file())
                self.assertFalse(recovered.exists())
                self.assertEqual(read_guard(guard_path(store.root)),local_before)
                original = initial.read_bytes()
                initial.write_bytes(b'{"invalid":true}')
                try:
                    with self.assertRaises(OutboxQuarantined):
                        selected_checkpoint()
                    with self.assertRaises(OutboxQuarantined):
                        settle_owned_first_claim_link(client,binding=binding,authorize=authorize,peers=desktop_peer,
                            credential_id=credential_id,witness_key=key,deadline=monotonic()+3,step=step,
                            shared_account=actual_winner)
                finally:
                    initial.write_bytes(original)
                self.assertEqual(read_guard(guard_path(store.root)),local_before)
                self.assertTrue(_paper_fence(desktop_root,third))

                # A new authorized receipt read completes the exact prepared
                # D23 event once. Deliberately discard its response.
                result = normal_poll()
                self.assertEqual(result["contiguous_sequence"],step)
                self.assertEqual(initial.read_bytes(),original)
                self.assertTrue(recovered.is_file())
                with closing(sqlite3.connect(target)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM c64_loans").fetchone(),(1,))
                after = read_guard(guard_path(store.root))
                self.assertEqual(after["state"]["guard_revision"],local_before["state"]["guard_revision"]+1)
                self.assertEqual(selected_checkpoint(),step+1 if step<3 else None)
                with self.assertRaises(OutboxQuarantined):
                    settle_owned_first_claim_link(client,binding=binding,authorize=authorize,peers=desktop_peer,
                        credential_id=credential_id,witness_key=key,deadline=monotonic()+3,step=step,
                            shared_account=actual_winner)
                # Do not repoll after a committed response is lost: the cold
                # read-only boot verifies the exact persisted result instead.
                recovery_probe = _CardCheck.__new__(_CardCheck)
                recovery_probe.server = SimpleNamespace(runtime=runtime,registry=registry,tls=tls,
                    pair=lambda:_current_portal_binding(registry),catalog_owner_review=None)
                probed = pool.submit(recovery_probe._handle_authenticated_link,server,binding,credential_id)
                self.assertEqual(verify_normal_catalog_boot_link(client,binding=binding,authorize=authorize,
                    deadline=monotonic()+6,credential_id=credential_id,witness_key=key,shared=shared_owned),
                    {"status":"verified_read_only","progress":step})
                probed.result(timeout=5)
                self.assertEqual(read_guard(guard_path(store.root)),after)
                self.assertTrue(_paper_fence(desktop_root,third))

            prior_ids = {decode_shared_group_offer(offer,card_pair=binding)[0].card_id for offer in old_offers}
            with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0",
                                         "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"0"}):
                peer_scope,peer_publisher,peer_approval = other_member
                self._assert_v3_protected_http(profile=profile,credentials=credentials,operator=operator,
                    local_publisher=peer_publisher,approval=peer_approval,journal_writer=journal_writer,
                    scope=peer_scope,desk_root=desktop_root,portal_root=portal_root,run_card=protected_read,
                    expected_ids=prior_ids|({selected.card_id} if shared_owned else set()),
                    claim=None,accept_claim=None,perform_terminal=False,
                    signing_passkey=other_passkey if shared_owned else None,owned_read_only=True,
                    owned_deny_claim=None if shared_owned else {k:getattr(selected,k) for k in
                        ("card_id","generation","card_revision","projection_revision")})
                self.assertEqual(_read_guard(guard),portal_before)
                self.assertEqual(read_guard(guard_path(store.root)),desk_before)
                self._assert_v3_protected_http(profile=profile,credentials=credentials,operator=operator,
                    local_publisher=local_publisher,approval=browser_approval,journal_writer=journal_writer,
                    scope=scope,desk_root=desktop_root,portal_root=portal_root,run_card=protected_read,
                    expected_ids=prior_ids|{selected.card_id},claim=None,accept_claim=None,
                    perform_terminal=False,signing_passkey=retained_passkey,owned_read_only=True,
                    owned_claim_card=selected.card_id,after_owned_claim=settle_without_hint,
                    owned_full_lifecycle=paired_admin_owner and not shared_owned,
                    shared_race_peer=(peer_scope,other_passkey) if shared_owned else None)
                if shared_owned:
                    desktop_claimed = read_guard(guard_path(store.root))
                    with closing(sqlite3.connect(target)) as db:
                        actual, = db.execute("SELECT account_id,active FROM c64_loans WHERE card_id=?",
                                             (selected.card_id,)).fetchall()
                        self.assertEqual(actual,(scope.account_id,1))
                    self._assert_v3_protected_http(profile=profile,credentials=credentials,operator=operator,
                        local_publisher=peer_publisher,approval=peer_approval,journal_writer=journal_writer,
                        scope=peer_scope,desk_root=desktop_root,portal_root=portal_root,run_card=protected_read,
                        expected_ids=prior_ids,claim=None,accept_claim=None,perform_terminal=False,
                        signing_passkey=other_passkey,owned_read_only=True,
                        owned_deny_claim={k:getattr(selected,k) for k in
                            ("card_id","generation","card_revision","projection_revision")})
                    self.assertEqual(read_guard(guard_path(store.root)),desktop_claimed)
                    with closing(sqlite3.connect(target)) as db:
                        self.assertEqual(db.execute("SELECT account_id,active FROM c64_loans WHERE card_id=?",
                                                   (selected.card_id,)).fetchall(),[(scope.account_id,1)])
                    self._assert_v3_protected_http(profile=profile,credentials=credentials,operator=operator,
                        local_publisher=local_publisher,approval=browser_approval,journal_writer=journal_writer,
                        scope=scope,desk_root=desktop_root,portal_root=portal_root,run_card=protected_read,
                        expected_ids=prior_ids,claim=None,accept_claim=None,perform_terminal=False,
                        signing_passkey=retained_passkey,owned_read_only=True,owned_resume_card=selected.card_id,
                        after_owned_claim=settle_without_hint)
                    with closing(sqlite3.connect(target)) as db:
                        self.assertEqual(db.execute("SELECT account_id,active FROM c64_loans WHERE card_id=?",
                                                   (selected.card_id,)).fetchall(),[(scope.account_id,0)])
                    from haos_publisher_selection import select_publisher
                    from test_portal_d19_pairing import free_port

                    foreign_local = profile.mutate("publisher.save",{"name":"Fictional foreign publisher",
                                                                     "group":"Other fictional group"})["id"]
                    with (patch.object(desk_registry,"DEPLOYMENT_ROOT",desktop_root),
                          patch.object(portal_peers,"DEPLOYMENT_ROOT",portal_root),
                          patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
                          patch.object(haos_peer_transport,"PORT",free_port()),
                          open_existing_haos_beta_login(_normal_sink=lambda _:None) as runtime,
                          serve_owned_peer_transport(runtime)):
                        expected = select_publisher(profile,credentials,operator,journal_writer.settings,
                                                    {"publisher_id":foreign_local})
                        latest = haos_peer_transport.read_verified_portal_pointer()
                        limit = monotonic()+5
                        foreign_invite = journal_writer.approve_guarded(profile,credentials,operator,
                            expected=expected,gate=gate,read_portal=lambda:latest,deadline=limit,for_mail=True)
                        journal_writer.record_portal_access(profile,credentials,operator,expected=expected,
                            enable=True,gate=gate,read_portal=lambda:latest,deadline=limit)
                    self.assertNotEqual(foreign_invite.group_id,scope.group_id)
                    foreign_scope = replace(scope,account_id=foreign_invite.account_id,
                                            publisher_id=foreign_invite.publisher_id,group_id=foreign_invite.group_id)
                    before_foreign = (_read_guard(guard),read_guard(guard_path(store.root)))

                    def foreign_read(runtime,*,operation,answer_scope):
                        try:
                            protected_read(runtime,operation=operation,answer_scope=answer_scope)
                        except AccessDenied:
                            # The real Portal refusal closes a per-request relay.
                            # This fixture reuses its authenticated socket but not
                            # its completed/denied lease or browser intent.
                            return
                    self._assert_v3_protected_http(profile=profile,credentials=credentials,operator=operator,
                        local_publisher=foreign_local,approval=foreign_invite,journal_writer=journal_writer,
                        scope=foreign_scope,desk_root=desktop_root,portal_root=portal_root,run_card=foreign_read,
                        expected_ids=None,claim=None,accept_claim=None,perform_terminal=False,
                        foreign_card={k:getattr(selected,k) for k in
                                      ("card_id","generation","card_revision","projection_revision")})
                    self.assertEqual((_read_guard(guard),read_guard(guard_path(store.root))),before_foreign)
            self.assertTrue(_paper_fence(desktop_root,third))
            return
        view = handoff.current()
        proof = view.proof
        portal_ack = _read_guard(guard)
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        with open_isolated_desktop_v3_receipt(view) as adopted:
            head = adopted._desktop_outbox.verify()
            batch = _journal_batch(adopted.db,head,9,11)
            payload = capture_isolated_adopted_v3_catalog(adopted,view,credential_id=credential_id)

        # A cold role reopen starts from the fixed on-disk guard and a fresh
        # authenticated marker exchange, not the process-local handoff.
        from haos_normal_catalog_issue import _V3_ACK11_REOPEN,reopen_v3_ack11_from_durable_material
        from desktop_outbox import guard_path,read_guard

        role_guard = read_guard(guard_path(store.root))
        portal_marker, cold_marker = compare(lambda:read_guard(guard_path(store.root))["state"])
        args = dict(binding=binding,marker=cold_marker,authorize=authorize,deadline=monotonic()+12,
                    credential_id=credential_id,witness_key=key)
        durable = store.root.parent/_V3_ACK11_REOPEN
        intact = durable.read_bytes()
        missing = durable.with_suffix(".fixture-missing")
        durable.rename(missing)
        try:
            with self.assertRaises(OutboxQuarantined), reopen_v3_ack11_from_durable_material(**args):
                self.fail("An adopted row alone cannot synthesize ACK11 wire authority")
        finally:
            missing.rename(durable)
        changed = json.loads(intact)
        changed["body"]["receipt"]["signature"] = "0"*64
        durable.write_bytes(_pack(changed))
        try:
            with self.assertRaises(OutboxQuarantined), reopen_v3_ack11_from_durable_material(**args):
                self.fail("Tampered wire proof must not reopen")
        finally:
            durable.write_bytes(intact)
        with self.assertRaises(OutboxQuarantined), reopen_v3_ack11_from_durable_material(**dict(args,marker=desk_marker)):
            self.fail("A stale predecessor witness cannot reopen ACK11")
        with self.assertRaises(OutboxQuarantined), reopen_v3_ack11_from_durable_material(
                **dict(args,binding=replace(binding,epoch_id=str(uuid4())))):
            self.fail("Another installation epoch cannot reopen ACK11")

        with reopen_v3_ack11_from_durable_material(**args) as (adopted,cold_view):
            self.assertIsNot(cold_view,view)
            self.assertEqual(adopted._desktop_outbox.verify(),role_guard["state"])
            self.assertEqual(capture_isolated_adopted_v3_catalog(adopted,cold_view,
                                                        credential_id=credential_id),payload)
        with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1"}):
            handoff = DesktopV3ReceiptHandoff(store.root.parent.parent)
        handoff._accept(cold_view)
        view,proof = cold_view,cold_view.proof
        self.assertEqual(read_guard(guard_path(store.root)),role_guard)
        self.assertTrue(_paper_fence(store.root.parent.parent,third))
        deadline = monotonic()+8
        sending = pool.submit(_frame,client,b"O",8*1024*1024,deadline,payload)
        received = _frame(server,b"O",8*1024*1024,deadline)
        sending.result(timeout=5)
        session = Session(scope.account_id,scope.publisher_id,scope.installation_id,
                          scope.epoch_id,scope.revision,"authenticated")
        stamp = int(datetime.now(timezone.utc).timestamp())
        handle = str(uuid4())
        evidence = VerifiedEnvelope("cards.available",b"{}",sha256(b"{}").hexdigest(),handle,handle,handle,"sign",
            "encrypt",scope.installation_id,scope.epoch_id,handle,scope.revision,BETA_ORIGIN,"server-sign",
            "server-encrypt",handle,stamp,stamp+25,"request")
        reader = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,tls=tls,slot=slot,
                                  witness_key=key,marker=portal_marker,fixture_followup=True)
        args = dict(connection=server,session=session,evidence=evidence,read_live_scope=live,deadline=deadline,opt_in=_OPT)
        result = reader.read_isolated_adopted_v3_catalog(received,**args)
        result.final_check()
        expected_ids = {decode_shared_group_offer(frame,card_pair=binding)[0].card_id for frame in old_offers}|{pending.card_id}
        self.assertEqual(len(result.result["cards"]),3)
        self.assertEqual({r["card_id"] for r in result.result["cards"]},expected_ids)
        # Exercise the stock lease owner and actual ACK11 Portal receiver with
        # the witnessed bytes sent on the existing mutually authenticated link.
        from types import SimpleNamespace
        from portal.haos_card_startup import (_BROWSER_READ,_CardCheck,_arm_disposable_v3_browser,
                                              _serve_v3_ack_catalog_reader)
        from distrikt.app.haos_reviewed_browser_peer import _supply_isolated_v3_read
        from portal.haos_peer_transport import _read
        from portal.haos_reviewed_browser_lease import HAOSReviewedBrowserLease

        lease = HAOSReviewedBrowserLease()
        gate = SimpleNamespace(_fictional_catalog_ack_read_only=True,
            runtime=SimpleNamespace(_login=SimpleNamespace(_reviewed_card_lease=lease)),
            pair=lambda:(binding,credential_id),tls=tls,registry=registry)
        key_file = registry.path.parent.parent/"card-startup-receipt.key"
        key_file.touch(mode=0o600,exist_ok=False)
        key_file.write_bytes(key)
        deadline = monotonic()+8
        with self.assertRaises(AccessDenied):
            _serve_v3_ack_catalog_reader(server,server=gate,scope=live,serve=None,deadline=deadline,
                marker=portal_marker,witness_key=key,authorize=None,registry=registry,binding=binding,
                credential_id=credential_id,tls=tls)
        with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"0"}):
            with self.assertRaises(AccessDenied):
                _arm_disposable_v3_browser(gate)
        with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1"}):
            _arm_disposable_v3_browser(gate)
        def receive_for_browser():
            handler = _CardCheck.__new__(_CardCheck)
            handler.server = gate
            handler._handle_authenticated_link(server,binding,credential_id)
        def send_for_browser():
            client.sendall(_BROWSER_READ)
            self.assertEqual(_read(client,1,deadline),b"1")
            return _supply_isolated_v3_read(client,authorization=(binding,authorize,deadline),
                credential_id=credential_id,receipt_view=handoff.current(),opt_in=_OPT)
        with self.assertRaises(OutboxQuarantined):
            _supply_isolated_v3_read(client,authorization=(binding,authorize,deadline),
                                    credential_id=credential_id,receipt_view=view,opt_in=None)
        with ThreadPoolExecutor(max_workers=2) as browser_pool:
            browser_worker = browser_pool.submit(receive_for_browser)
            desktop_worker = browser_pool.submit(send_for_browser)
            with lease.provide(scope,deadline,owner_recheck=live) as browser:
                actual = browser.browser_read(session,evidence)
                self.assertEqual({r["card_id"] for r in actual.result["cards"]},expected_ids)
                browser._publication_check()
            browser_worker.result(timeout=5)
            self.assertIs(desktop_worker.result(timeout=5),True)
        with self.assertRaises(AccessDenied):
            reader.read_isolated_adopted_v3_catalog(received,**dict(args,read_live_scope=lambda:
                replace(scope,group_id=str(uuid4()))))
        with closing(sqlite3.connect(target)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM c64_loans").fetchone(),(0,))
        self.assertEqual(_read_guard(guard),portal_ack)
        from desktop_outbox import guard_path,read_guard
        from portal.card_delivery import REQUEST_KEYS

        desktop_adopted = read_guard(guard_path(store.root))
        def lane_rows():
            with closing(sqlite3.connect(target)) as db:
                args = tuple(sorted(expected_ids-{pending.card_id}))
                return tuple(tuple(db.execute(
                    f"SELECT * FROM {table} WHERE card_id IN (?,?) ORDER BY card_id",args))
                    for table in ("c64_shared_groups","c64_reservations","c16_projections","c64_loans"))
        unaffected = lane_rows()
        third, = [r for r in result.result["cards"] if r["card_id"]==pending.card_id]

        def protected(operation,body,*,foreign=False):
            current_portal,_ = compare(lambda:read_guard(guard_path(store.root))["state"])
            handler = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,tls=tls,slot=slot,
                witness_key=key,marker=current_portal,fixture_followup=True,allow_browser_return=True)
            raw_body = _pack(body)
            stamp = int(datetime.now(timezone.utc).timestamp())
            exact = replace(evidence,operation=operation,body=raw_body,payload_sha256=sha256(raw_body).hexdigest(),
                            request_id=str(uuid4()),operation_id=str(uuid4()),issued_at=stamp,expires_at=stamp+25)
            writes = operation not in ("cards.available","cards.mine")
            return handler.read_isolated_adopted_v3_catalog(received,connection=server,session=session,
                evidence=exact,read_live_scope=(lambda:replace(scope,group_id=str(uuid4()))) if foreign else live,
                deadline=monotonic()+6,opt_in=_OPT,member_reauthorize=(
                    lambda:datetime.now(timezone.utc)+timedelta(seconds=5)) if writes else None)

        from datetime import timedelta
        claim = {k:third[k] for k in ("card_id","generation","card_revision","projection_revision")}
        with self.assertRaises(AccessDenied):
            protected("cards.claim",dict(claim,idempotency_key=str(uuid4())),foreign=True)
        with self.assertRaises(AccessDenied):
            protected("cards.claim",dict(claim,card_revision=third["card_revision"]+1,idempotency_key=str(uuid4())))
        self.assertEqual(_read_guard(guard),portal_ack)
        from desktop_outbox import canonical,digest
        from distrikt.app.desktop_inbox import _prepare_committed_portal_poll,adopt_portal_poll,high
        from haos_normal_catalog_issue import (capture_isolated_progress_v3_catalog,
            open_isolated_desktop_v3_progress,prepare_isolated_v3_next_progress)

        def make_poll(cursor):
            body = {"receive_after":{"stream_id":portal_stream,"sequence":cursor},"max_events":3-cursor}
            return canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
                security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,endpoint="/v1/sync/exchange",
                occurred_at=batch["events"][-1]["occurred_at"],payload_sha256=digest(body),body=body,
                **{name:str(uuid4()) for name in ("request_id","operation_id","idempotency_key")}))

        def wire_progress(request,previous=None):
            from portal.haos_offer_ack_reconcile import V3_CATALOG_PROGRESS,receive_isolated_v3_catalog_progress
            from haos_normal_catalog_issue import fetch_isolated_v3_progress_evidence
            self.assertEqual(len(V3_CATALOG_PROGRESS),len(_REQUEST))
            end = monotonic()+8
            before_wire = _read_guard(guard)
            handler = _CardCheck.__new__(_CardCheck)
            handler.server = gate
            client.sendall(V3_CATALOG_PROGRESS)
            with self.assertRaises(AccessDenied):
                handler._handle_authenticated_link(server,binding,credential_id)
            self.assertEqual(_read_guard(guard),before_wire)

            def receive_current():
                self.assertEqual(_read(server,len(V3_CATALOG_PROGRESS),end),V3_CATALOG_PROGRESS)
                def subject(account,deadline):
                    self.assertEqual(account,scope.account_id)
                    return live
                def portal_authorize():
                    self.assertEqual(tls.local_pin(server,binding=binding,credential_id=credential_id),
                                     binding.portal_pin)
                    return binding
                receive_isolated_v3_catalog_progress(server,scope_for=subject,registry=registry,binding=binding,
                    credential_id=credential_id,tls=tls,witness_key=key,authorize=portal_authorize,
                    deadline=end,opt_in=_OPT)

            with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1",
                                         "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"1"}):
                receiving = pool.submit(receive_current)
                exact = fetch_isolated_v3_progress_evidence(client,view=view,snapshot=received,
                    request=request,account_id=scope.account_id,credential_id=credential_id,
                    authorize=authorize,deadline=end,opt_in=_OPT,previous=previous)
                receiving.result(timeout=5)
                return exact

        def accept_claim():
            nonlocal received, desktop_adopted, claim_progress, claim_guard, handoff, view, proof
            with handoff.flight():
                claim_progress = handoff.progress()
            snapshot = None
            if claim_progress is None:
                claim_progress = wire_progress(make_poll(0))
                from haos_normal_catalog_issue import import_isolated_v3_progress_evidence

                adopted,snapshot = import_isolated_v3_progress_evidence(claim_progress,peers=desktop_peer,
                    connection=client,credential_id=credential_id,witness_key=key)
                self.assertEqual(adopted["contiguous_sequence"],1)
            claim_guard = _read_guard(guard)
            desktop_adopted = read_guard(guard_path(store.root))
            _,reopened_claim_marker = compare(lambda:read_guard(guard_path(store.root))["state"])
            if full_worker_v3:
                from haos_normal_catalog_issue import _d23_reopen_filename,reopen_v3_d23_from_durable_material

                args = dict(binding=binding,marker=reopened_claim_marker,authorize=authorize,
                            deadline=monotonic()+12,credential_id=credential_id,witness_key=key)
                durable_claim = store.root.parent/_d23_reopen_filename(1)
                raw = durable_claim.read_bytes()
                removed = durable_claim.with_suffix(".fixture-missing")
                durable_claim.rename(removed)
                try:
                    with self.assertRaises(OutboxQuarantined), reopen_v3_d23_from_durable_material(**args):
                        self.fail("Cannot infer a signed D23 claim from the journal alone")
                finally:
                    removed.rename(durable_claim)
                altered = json.loads(raw)
                altered["body"]["receipt"]["signature"] = "0"*64
                durable_claim.write_bytes(_pack(altered))
                try:
                    with self.assertRaises(OutboxQuarantined), reopen_v3_d23_from_durable_material(**args):
                        self.fail("Tampered claim evidence cannot be reopened")
                finally:
                    durable_claim.write_bytes(raw)
                with reopen_v3_d23_from_durable_material(**args) as (cold,original,progress):
                    self.assertIsNot(original,view)
                    self.assertIsNot(progress,claim_progress)
                    self.assertEqual(high(cold.db),1)
                    self.assertEqual(cold._desktop_outbox.verify(),desktop_adopted["state"])
                with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1"}):
                    handoff = DesktopV3ReceiptHandoff(store.root.parent.parent)
                handoff._accept(original)
                with handoff.flight():
                    handoff._advance(None,progress)
                view,proof,claim_progress = original,original.proof,progress
            reopened_claim = replace(claim_progress,marker=reopened_claim_marker,deadline=monotonic()+10)
            with open_isolated_desktop_v3_progress(reopened_claim) as ledger:
                self.assertEqual(high(ledger.db),1)
                local, = ledger.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",(pending.card_id,)).fetchone()
                self.assertIsNotNone(ledger.active_loan(local))
                self.assertEqual(tuple(ledger.db.execute("SELECT * FROM d21_delivery WHERE last_sequence=11").fetchone()),
                                 view.row)
                received = capture_isolated_progress_v3_catalog(ledger,reopened_claim,credential_id=credential_id)
                if snapshot is not None:
                    self.assertEqual(received,snapshot)
            self.assertEqual(lane_rows(),unaffected)

        claim_progress = claim_guard = None
        terminal_http = False
        if browser_approval is None:
            claimed = protected("cards.claim",dict(claim,idempotency_key=str(uuid4())))
            accept_claim()
        else:
            from portal.haos_offer_ack_browser import CATALOG_V3_ACK_BROWSER
            bridge_reads,worker_receipts = [],[]
            def run_http_card(runtime, *, operation,answer_scope):
                gate.runtime = runtime
                write = operation in ("cards.claim","loans.retain","loans.return")
                gate._fictional_catalog_v3_member_rehearsal = _OPT if write else None
                handler = _CardCheck.__new__(_CardCheck)
                handler.server = gate
                bridge = (full_worker_v3 or operation in ("cards.available","cards.claim")
                          or (operation=="cards.mine" and not bridge_reads))
                if bridge:
                    if operation=="cards.mine":
                        bridge_reads.append(True)
                    gate._fictional_catalog_v3_member_rehearsal = _OPT
                    from distrikt.app.haos_reviewed_browser_peer import serve_disposable_v3_member_work
                    from time import sleep

                    gate._fictional_catalog_v3_progress_rehearsal = _OPT
                    exchanges = []
                    def run_on_fixture(callback,*,deadline):
                        exchanges.append(True)
                        with ThreadPoolExecutor(max_workers=2) as workers:
                            incoming = workers.submit(handler._handle_authenticated_link,server,binding,credential_id)
                            outgoing = workers.submit(callback,client,peers=desktop_peer,credential_id=credential_id,
                                                      witness_key=key,deadline=deadline)
                            if len(exchanges)==2:
                                while not outgoing.done() and monotonic()<deadline:
                                    demand = runtime._scope_broker._pending
                                    if demand is not None and not demand.claimed:
                                        self.assertEqual(demand.account_id,scope.account_id)
                                        self.assertEqual(answer_scope(),"verified")
                                        break
                                    sleep(.005)
                            value = outgoing.result(timeout=8)
                            incoming.result(timeout=8)
                            return value

                    previous_guard = read_guard(guard_path(store.root))
                    with (patch.dict("os.environ",{"LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"1"}),
                          patch("distrikt.app.haos_card_workspace._authorize_haos_desktop_card_peer",
                                side_effect=lambda link,**kw:(binding,authorize,kw["deadline"])),
                          patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange",
                                side_effect=run_on_fixture)):
                        result = serve_disposable_v3_member_work(handoff,deadline=monotonic()+6)
                    afterward = read_guard(guard_path(store.root))
                    if write:
                        self.assertEqual(len(exchanges),2)
                        sequence = {"cards.claim":1,"loans.retain":2,"loans.return":3}[operation]
                        self.assertEqual(result["contiguous_sequence"],sequence)
                        self.assertEqual(afterward["state"]["guard_revision"],previous_guard["state"]["guard_revision"]+1)
                        self.assertEqual(afterward["state"]["commit_id"],result["commit_id"])
                        worker_receipts.append(result)
                    else:
                        self.assertEqual(len(exchanges),1)
                        self.assertIs(result,True)
                        self.assertEqual(afterward,previous_guard)
                    return
                with ThreadPoolExecutor(max_workers=1) as worker:
                    portal_worker = worker.submit(handler._handle_authenticated_link,server,binding,credential_id)
                    now = monotonic()+5
                    client.sendall(_BROWSER_READ)
                    self.assertEqual(_read(client,1,now),b"1")
                    if operation!="cards.available":
                        from scripts.ltm2_fictional_pair_marker import _pointer
                        fresh = negotiate_congregation_card_marker("desktop",client,
                            local_journal=lambda:read_guard(guard_path(store.root))["state"],
                            authorize=authorize,deadline=now)
                        self.assertEqual(fresh._pair["portal"],_pointer("portal",_read_guard(guard)))
                        if operation=="cards.claim":
                            with open_isolated_desktop_v3_receipt(replace(view,marker=fresh,deadline=now)) as exact:
                                request_snapshot = capture_isolated_adopted_v3_catalog(exact,
                                    exact._desktop_outbox._isolated_v3_receipt,credential_id=credential_id)
                                self.assertEqual(request_snapshot,payload)
                        else:
                            # Bytes captured from the witnessed D23 reopen.
                            # Fresh pointer comparison denies any change of that Desktop state.
                            self.assertEqual(fresh._pair["desktop"],
                                             _pointer("desktop",json.loads(received)["state"]))
                            request_snapshot = received
                        _frame(client,b"T",8*1024*1024,now,CATALOG_V3_ACK_BROWSER)
                        _frame(client,b"O",8*1024*1024,now,request_snapshot)
                        self.assertEqual(_read(client,1,now),b"6" if write else b"1")
                    else:
                        self.assertIs(_supply_isolated_v3_read(client,authorization=(binding,authorize,now),
                            credential_id=credential_id,receipt_view=view,opt_in=_OPT),True)
                    portal_worker.result(timeout=5)
            with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1"}):
                claimed,terminal_http = self._assert_v3_protected_http(profile=profile,credentials=credentials,operator=operator,
                    local_publisher=local_publisher,approval=browser_approval,journal_writer=journal_writer,scope=scope,
                    desk_root=proof.floor.workspace.parent.parent,portal_root=registry.path.parent.parent,
                    run_card=run_http_card,expected_ids=expected_ids,claim=claim,
                    accept_claim=accept_claim,perform_terminal=not interleave_v3_progress)
            if full_worker_v3:
                self.assertTrue(terminal_http)
                self.assertEqual([r["contiguous_sequence"] for r in worker_receipts],[1,2,3])
                self.assertEqual(len({r["commit_id"] for r in worker_receipts}),3)
                with handoff.flight():
                    last = handoff.progress()
                self.assertEqual((len(last.prefix),len(last.events)),(2,1))
                settled_guard = read_guard(guard_path(store.root))
                _,fresh = compare(lambda:read_guard(guard_path(store.root))["state"])
                from haos_normal_catalog_issue import _d23_reopen_filename,reopen_v3_d23_from_durable_material

                recover = dict(binding=binding,marker=fresh,authorize=authorize,deadline=monotonic()+8,
                               credential_id=credential_id,witness_key=key)
                retain_wire = store.root.parent/_d23_reopen_filename(2)
                missing = retain_wire.with_suffix(".fixture-missing")
                retain_wire.rename(missing)
                try:
                    with self.assertRaises(OutboxQuarantined), reopen_v3_d23_from_durable_material(**recover):
                        self.fail("Cannot recover after skipping a missing signed retain")
                finally:
                    missing.rename(retain_wire)
                with reopen_v3_d23_from_durable_material(**recover) as (settled,old_receipt,cold_progress):
                    self.assertEqual(old_receipt.row,view.row)
                    self.assertEqual((cold_progress.prefix,cold_progress.events),(last.prefix,last.events))
                    from haos_normal_catalog_issue import persist_v3_d23_reopen_material
                    durable_return = store.root.parent/_d23_reopen_filename(3)
                    original_return = durable_return.read_bytes()
                    persist_v3_d23_reopen_material(cold_progress,witness_key=key)
                    self.assertEqual(durable_return.read_bytes(),original_return)
                    self.assertEqual(high(settled.db),3)
                    local, = settled.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",
                                                (pending.card_id,)).fetchone()
                    self.assertIsNone(settled.active_loan(local))
                    self.assertEqual([json.loads(raw)["event_type"] for raw, in settled.db.execute(
                        "SELECT envelope FROM d23_inbox ORDER BY sequence")],
                        ["digital.claim","digital.retain","digital.return"])
                    self.assertEqual(tuple(settled.db.execute("SELECT * FROM d21_delivery WHERE last_sequence=11").fetchone()),
                                     view.row)
                from haos_normal_desktop_issue import _paper_fence
                self.assertTrue(_paper_fence(store.root.parent.parent,local))
                self.assertEqual(lane_rows(),unaffected)
                return
            self.assertEqual(lane_rows(),unaffected)
            self.assertEqual(read_guard(guard_path(store.root)),desktop_adopted)

        if not terminal_http:
            active = protected("cards.mine",{})
            active.final_check()
            loan, = active.result["assignments"]
            self.assertEqual((loan["card_id"],loan["loan_id"],loan["cycle_revision"]),
                             (pending.card_id,claimed["loan_id"],1))
            available = protected("cards.available",{})
            available.final_check()
            self.assertEqual({r["card_id"] for r in available.result["cards"]},expected_ids-{pending.card_id})
        if interleave_v3_progress:
            other = available.result["cards"][0]
            unrelated = {k:other[k] for k in ("card_id","generation","card_revision","projection_revision")}
            self.assertEqual(protected("cards.claim",dict(unrelated,idempotency_key=str(uuid4())))["card_id"],
                             other["card_id"])
            observed = _read_guard(guard)
            self.assertGreater(observed["state"]["revision"],claim_guard["state"]["revision"])
            portal_now,_ = compare(lambda:desktop_adopted["state"])
            denied_reader = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,tls=tls,
                slot=slot,witness_key=key,marker=portal_now,fixture_followup=True)
            with self.assertRaises(AccessDenied):
                denied_reader.poll_isolated_adopted_v3_progress(make_poll(0),received,
                    card_key=(pending.card_id,pending.generation),connection=server,read_live_scope=live,
                    deadline=monotonic()+10,opt_in=_OPT)
            self.assertEqual(_read_guard(guard),observed)
            self.assertEqual(read_guard(guard_path(store.root)),desktop_adopted)
            return
        if not terminal_http:
            retained = protected("loans.retain",dict({k:loan[k] for k in REQUEST_KEYS},idempotency_key=str(uuid4())))
            self.assertTrue(retained["retained"])
            active = protected("cards.mine",{})
            active.final_check()
            revised, = active.result["assignments"]
            self.assertEqual((revised["loan_id"],revised["cycle_revision"]),(claimed["loan_id"],2))
            terminal = protected("loans.return",dict({k:revised[k] for k in REQUEST_KEYS},
                                                    idempotency_key=str(uuid4()),complete=False))
            self.assertTrue(terminal["closed"])
        after = protected("cards.mine",{})
        after.final_check()
        self.assertEqual(after.result,{"assignments":[]})
        self.assertEqual(lane_rows(),unaffected)
        self.assertEqual(read_guard(guard_path(store.root)),desktop_adopted)
        progress_guard = _read_guard(guard)
        self.assertEqual(progress_guard["state"]["watermark"],portal_ack["state"]["watermark"])
        self.assertGreater(progress_guard["state"]["revision"],portal_ack["state"]["revision"])
        self.assertNotEqual(progress_guard,portal_ack)
        portal_progress,_ = compare(lambda:desktop_adopted["state"])
        progress_reader = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,tls=tls,slot=slot,
            witness_key=key,marker=portal_progress,fixture_followup=True)
        # The existing receiver requires a separate accepted ACK before
        # advancing the *wire* cursor. Replay byte-exact prefix from zero;
        # the Desktop cursor and old loan history must advance only by 2.
        with self.assertRaises(AccessDenied):
            progress_reader.poll_isolated_adopted_v3_progress(make_poll(1),received,
                card_key=(pending.card_id,pending.generation),connection=server,
                read_live_scope=live,deadline=monotonic()+10,opt_in=_OPT)
        self.assertEqual(_read_guard(guard),progress_guard)
        poll_request = make_poll(0)
        until = monotonic()+10
        with self.assertRaises(AccessDenied):
            progress_reader.poll_isolated_adopted_v3_progress(poll_request,received,
                card_key=(pending.card_id,pending.generation),connection=server,
                read_live_scope=lambda:replace(scope,group_id=str(uuid4())),deadline=until,opt_in=_OPT)
        self.assertEqual(_read_guard(guard),progress_guard)
        evidence_view = wire_progress(poll_request,previous=claim_progress)
        response,progress_receipt = evidence_view.response,json.loads(evidence_view.receipt)
        polled_guard = _read_guard(guard)
        self.assertEqual(polled_guard["state"]["watermark"],11)
        self.assertEqual(progress_receipt["proof"]["guard_db_sha256"],polled_guard["db_sha256"])
        args = dict(prior=desktop_adopted["state"],marker=evidence_view.marker,portal_guard=polled_guard,
            authorize=authorize,deadline=monotonic()+10,account_id=scope.account_id,
            request=poll_request,response=response,receipt=progress_receipt,previous=claim_progress)
        with self.assertRaises(OutboxQuarantined):
            prepare_isolated_v3_next_progress(view,**dict(args,portal_guard=portal_ack))
        with self.assertRaises(OutboxQuarantined):
            prepare_isolated_v3_next_progress(view,**dict(args,account_id=str(uuid4())))
        alternate = json.loads(response)
        alternate["result"]["batch"]["events"][2]["payload"]["card_id"] = group.card_id
        with self.assertRaises(OutboxQuarantined):
            prepare_isolated_v3_next_progress(view,**dict(args,response=canonical(alternate)))
        self.assertEqual(read_guard(guard_path(store.root)),desktop_adopted)
        with open_isolated_desktop_v3_progress(evidence_view) as importing:
            poll = _prepare_committed_portal_poll(importing,desktop_peer,client,credential_id,poll_request,
                                                  witness_key=key,recheck=authorize)
            wrong = dict(progress_receipt,signature="0"*64)
            with self.assertRaises(OutboxQuarantined):
                adopt_portal_poll(poll,response,wrong)
            self.assertEqual(read_guard(guard_path(store.root)),desktop_adopted)
            confirmation = adopt_portal_poll(poll,response,progress_receipt)
            self.assertEqual(confirmation["contiguous_sequence"],3)
            committed_progress = importing._desktop_outbox.verify()
            self.assertEqual(adopt_portal_poll(poll,response,progress_receipt),confirmation)
            self.assertEqual(importing._desktop_outbox.verify(),committed_progress)
        _,fresh_progress = compare(lambda:committed_progress)
        with open_isolated_desktop_v3_progress(replace(evidence_view,marker=fresh_progress,
                deadline=monotonic()+10)) as settled:
            self.assertEqual(high(settled.db),3)
            local_third, = settled.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",
                                              (pending.card_id,)).fetchone()
            self.assertIsNone(settled.active_loan(local_third))
            self.assertEqual(sum(json.loads(r[0])["event_type"]=="digital.return" for r in settled.db.execute(
                "SELECT envelope FROM d23_inbox")),1)
            self.assertEqual(len([row for row in settled.all("completions") if row["card_id"]==local_third]),1)
            self.assertEqual(tuple(settled.db.execute("SELECT * FROM d21_delivery WHERE last_sequence=11").fetchone()),view.row)
            self.assertEqual(settled._desktop_outbox.verify(),committed_progress)
        from haos_normal_desktop_issue import _paper_fence
        self.assertTrue(_paper_fence(store.root.parent.parent,local_third))
        self.assertEqual(lane_rows(),unaffected)

    def _answer_owned_catalog_fixture_scope(self,runtime,answer,serving,deadline,account):
        from time import sleep

        while not serving.done() and monotonic()<deadline:
            pending = runtime._scope_broker._pending
            if pending is not None and not pending.claimed:
                self.assertEqual(pending.account_id,account)
                return answer()
            sleep(.005)
        self.fail("Missing fresh normal paired account decision")

    def _assert_v3_protected_http(self, *, profile, credentials, operator, local_publisher, approval,
                                  journal_writer, scope, desk_root, portal_root, run_card, expected_ids, claim,
                                  accept_claim,perform_terminal,review_after_enrollment=None,
                                  signing_passkey=None,owned_read_only=False,owned_claim_card=None,
                                  after_owned_claim=None,owned_deny_claim=None,owned_full_lifecycle=False,owned_resume_card=None,shared_race_peer=None,foreign_card=None):
        """Exercise original B62 JOSE, B11 session, WebAuthn, and live V1 scope."""
        import asyncio
        from datetime import datetime, timezone
        from time import sleep
        from types import SimpleNamespace
        from urllib.parse import urlsplit
        from distrikt.app import haos_peer_registry as desk_registry
        from portal import haos_peer_registry as portal_registry, haos_peer_transport
        from portal.content_transport import Reply
        from portal.haos_account_runtime import open_existing_haos_beta_login, serve_owned_peer_transport
        from portal.haos_browser_login import create_haos_browser_login, publisher_start_link
        from portal.haos_invitation_handoff import InvitationHandoff
        from portal.session_security import COOKIE
        from test_haos_owned_pair import _FictionalAuthenticator
        from test_portal_content_encryption import Client
        from test_portal_d19_pairing import free_port
        from test_portal_haos_smoke import request
        from test_portal_passkeys import denied

        from haos_publisher_selection import select_publisher
        expected = select_publisher(profile,credentials,operator,journal_writer.settings,
                                    {"publisher_id":local_publisher})
        inbox = InvitationHandoff(portal_root/"publisher-invitations")
        enrolled = []
        def committed(invitation):
            inbox.put(invitation,publisher_start_link(runtime,invitation))
            enrolled.append(invitation)

        with (patch.object(desk_registry,"DEPLOYMENT_ROOT",desk_root),
              patch.object(portal_registry,"DEPLOYMENT_ROOT",portal_root),
              patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
              patch.object(haos_peer_transport,"PORT",free_port()),
              open_existing_haos_beta_login(_normal_sink=committed) as runtime,
              ThreadPoolExecutor(max_workers=2) as workers):
            runtime._invitation_handoff = inbox.read_for_new_enrollment
            with serve_owned_peer_transport(runtime):
                if signing_passkey is None:
                    delivery = journal_writer.deliver_peer(profile,credentials,operator,expected=expected,
                                                            approval=approval,mail_handoff=True)
                    self.assertIsInstance(delivery,tuple)
                    self.assertEqual(delivery[0],scope.account_id)
                    self.assertEqual([inv.account_id for inv in enrolled],[scope.account_id])
                    self.assertEqual(delivery[1]["code"],enrolled[0].code)
                app = create_haos_browser_login(runtime,bundle=b"export {};")
                lease = runtime._login._reviewed_card_lease
                self.assertIsNotNone(lease)
                statuses = []

                def exchange(origin,token,compact):
                    headers = {b"host":urlsplit(origin).netloc.encode("ascii"),b"origin":origin.encode("ascii"),
                               b"content-type":b"application/jose"}
                    if token:
                        headers[b"cookie"] = (COOKIE+"="+token).encode("ascii")
                    status,response,raw = asyncio.run(request(app,None,"/v1/content",method="POST",
                        body=compact.encode("ascii"),scheme="https",headers=list(headers.items())))
                    statuses.append(status)
                    cookie = response.get(b"set-cookie")
                    return Reply(status,raw.decode(),cookie.decode() if cookie else None,
                                 response.get(b"content-type")==b"application/jose")

                def new_browser(send=exchange):
                    return Client(SimpleNamespace(transport=SimpleNamespace(descriptor=runtime.descriptor,
                        exchange=send),clock=lambda:datetime.now(timezone.utc)))

                browser = new_browser()
                browser.begin()
                self.assertTrue(denied(browser.send("cards.available",{})))
                self.assertIsNone(lease._pending)

                def authenticated_http(operation,body, *, cards=False, expected_status=(200,), actor=None, session=None):
                    actor = scope if actor is None else actor
                    session = browser if session is None else session
                    pending = workers.submit(session.send,operation,body)
                    until = monotonic()+4
                    while not pending.done() and monotonic()<until:
                        demand = runtime._scope_broker._pending
                        if demand is not None and not demand.claimed:
                            self.assertEqual(demand.account_id,actor.account_id)
                            self.assertEqual(haos_peer_transport.answer_portal_access_once(profile),"verified")
                            break
                        sleep(.005)
                    if cards:
                        while not pending.done() and lease._pending is None and monotonic()<until:
                            sleep(.005)
                        self.assertIsNotNone(lease._pending)
                        self.assertEqual((lease._pending.scope.account_id,lease._pending.scope.group_id,
                                          lease._pending.scope.binding.identity()[:3]),
                                         (actor.account_id,actor.group_id,actor.binding.identity()[:3]))
                        run_card(runtime,operation=operation,
                            answer_scope=lambda:haos_peer_transport.answer_portal_access_once(profile))
                    result = pending.result(timeout=5)
                    self.assertIn(statuses[-1],expected_status)
                    return result

                if signing_passkey is None:
                    invitation = authenticated_http("auth.invitation.verify",{"invitation_token":enrolled[0].code})
                    self.assertEqual(invitation["kind"],"recovery_only")
                options = authenticated_http("auth.options",{"account_id":scope.account_id})
                self.assertEqual(options["kind"]=="registration",signing_passkey is None)
                passkey = signing_passkey or _FictionalAuthenticator()
                auth = authenticated_http("auth.complete",{"credential":passkey.respond(options)})
                self.assertEqual(auth["kind"],"authenticated")
                if review_after_enrollment is not None:
                    return review_after_enrollment(runtime,workers,
                        lambda:haos_peer_transport.answer_portal_access_once(profile),passkey)
                result = authenticated_http("cards.available",{},cards=True,
                                            expected_status=(200,503) if foreign_card is not None else (200,))
                if foreign_card is not None:
                    self.assertTrue(denied(result) or result=={"cards":[]})
                    refused = authenticated_http("cards.claim",dict(foreign_card,idempotency_key=str(uuid4())),
                                                   cards=True,expected_status=(200,503))
                    self.assertTrue(denied(refused))
                    return result
                if owned_read_only:
                    self.assertEqual(len(result["cards"]),len(expected_ids))
                    self.assertEqual({row["card_id"] for row in result["cards"]},expected_ids)
                    mine = authenticated_http("cards.mine",{},cards=True)
                    self.assertEqual([row["card_id"] for row in mine["assignments"]],
                                     [owned_resume_card] if owned_resume_card is not None else [])
                    if owned_deny_claim is not None:
                        denied_claim = authenticated_http("cards.claim",
                            dict(owned_deny_claim,idempotency_key=str(uuid4())),cards=True,expected_status=(200,503))
                        self.assertTrue(denied(denied_claim))
                    if owned_claim_card is not None:
                        card, = [row for row in result["cards"] if row["card_id"]==owned_claim_card]
                        fields = {k:card[k] for k in ("card_id","generation","card_revision","projection_revision")}
                        if shared_race_peer is None:
                            claimed = authenticated_http("cards.claim",dict(fields,idempotency_key=str(uuid4())),cards=True)
                        else:
                            from threading import Barrier, Event

                            peer_scope,peer_key = shared_race_peer
                            contender = new_browser()
                            contender.begin()
                            options = authenticated_http("auth.options",{"account_id":peer_scope.account_id},
                                                         actor=peer_scope,session=contender)
                            checked = authenticated_http("auth.complete",{"credential":peer_key.respond(options)},
                                                         actor=peer_scope,session=contender)
                            self.assertEqual(checked["kind"],"authenticated")
                            visible = authenticated_http("cards.available",{},cards=True,actor=peer_scope,
                                                         session=contender)
                            copy, = [row for row in visible["cards"] if row["card_id"]==owned_claim_card]
                            self.assertEqual({k:copy[k] for k in fields},fields)
                            start = Barrier(2,timeout=5)
                            first_inside = Event()

                            def submit(session, *, first):
                                start.wait()
                                if not first:
                                    self.assertTrue(first_inside.wait(5))
                                return session.send("cards.claim",dict(fields,idempotency_key=str(uuid4())))

                            winning = workers.submit(submit,browser,first=True)
                            losing = workers.submit(submit,contender,first=False)
                            until = monotonic()+6
                            while not winning.done() and monotonic()<until:
                                demand = runtime._scope_broker._pending
                                if demand is not None and not demand.claimed:
                                    self.assertEqual(demand.account_id,scope.account_id)
                                    first_inside.set()
                                    # Both confirmed exact inputs reached the stock
                                    # app while its first request was still open.
                                    loser = losing.result(timeout=2)
                                    self.assertTrue(denied(loser))
                                    self.assertEqual(haos_peer_transport.answer_portal_access_once(profile),"verified")
                                    break
                                sleep(.004)
                            else:
                                self.fail("Stock shared claim did not reach live admission")
                            while lease._pending is None and not winning.done() and monotonic()<until:
                                sleep(.004)
                            self.assertIsNotNone(lease._pending)
                            run_card(runtime,operation="cards.claim",
                                     answer_scope=lambda:haos_peer_transport.answer_portal_access_once(profile))
                            claimed = winning.result(timeout=5)
                        self.assertEqual(claimed["card_id"],owned_claim_card)
                        after_owned_claim(runtime,workers,
                            lambda:haos_peer_transport.answer_portal_access_once(profile))
                        mine = authenticated_http("cards.mine",{},cards=True)
                        self.assertEqual([row["card_id"] for row in mine["assignments"]],[owned_claim_card])
                        available = authenticated_http("cards.available",{},cards=True)
                        self.assertEqual({row["card_id"] for row in available["cards"]},expected_ids-{owned_claim_card})
                    if owned_full_lifecycle or owned_resume_card is not None:
                        self.assertIn(owned_resume_card or owned_claim_card,[row["card_id"] for row in mine["assignments"]])
                        from portal.card_delivery import REQUEST_KEYS

                        _, = mine["assignments"]
                        loan = mine["assignments"][0]
                        retained = authenticated_http("loans.retain",
                            dict({k:loan[k] for k in REQUEST_KEYS},idempotency_key=str(uuid4())),cards=True)
                        self.assertIs(retained["retained"],True)
                        after_owned_claim(runtime,workers,
                            lambda:haos_peer_transport.answer_portal_access_once(profile),step=2)
                        revised, = authenticated_http("cards.mine",{},cards=True)["assignments"]
                        self.assertEqual((revised["loan_id"],revised["cycle_revision"]),(loan["loan_id"],2))
                        returned = authenticated_http("loans.return",dict({k:revised[k] for k in REQUEST_KEYS},
                            idempotency_key=str(uuid4()),complete=False),cards=True)
                        self.assertIs(returned["closed"],True)
                        after_owned_claim(runtime,workers,
                            lambda:haos_peer_transport.answer_portal_access_once(profile),step=3)
                        self.assertEqual(authenticated_http("cards.mine",{},cards=True),{"assignments":[]})
                        final = authenticated_http("cards.available",{},cards=True)
                        self.assertEqual({row["card_id"] for row in final["cards"]},expected_ids-({owned_claim_card} if owned_claim_card is not None else set()))
                    return result
                self.assertEqual(len(result["cards"]),3)
                self.assertEqual({row["card_id"] for row in result["cards"]},expected_ids)
                claimed = authenticated_http("cards.claim",dict(claim,idempotency_key=str(uuid4())),cards=True)
                self.assertEqual(claimed["card_id"],claim["card_id"])
                self.assertIn("loan_id",claimed)
                accept_claim()
                if perform_terminal:
                    from portal.card_delivery import REQUEST_KEYS
                    mine = authenticated_http("cards.mine",{},cards=True)
                    loan, = mine["assignments"]
                    self.assertEqual((loan["card_id"],loan["loan_id"],loan["cycle_revision"]),
                                     (claim["card_id"],claimed["loan_id"],1))
                    held = authenticated_http("loans.retain",
                        dict({k:loan[k] for k in REQUEST_KEYS},idempotency_key=str(uuid4())),cards=True)
                    self.assertTrue(held["retained"])
                    revised, = authenticated_http("cards.mine",{},cards=True)["assignments"]
                    self.assertEqual((revised["loan_id"],revised["cycle_revision"]),(claimed["loan_id"],2))
                    returned = authenticated_http("loans.return",
                        dict({k:revised[k] for k in REQUEST_KEYS},idempotency_key=str(uuid4()),complete=False),cards=True)
                    self.assertTrue(returned["closed"])
                    self.assertEqual(authenticated_http("cards.mine",{},cards=True),{"assignments":[]})
                return claimed,perform_terminal

    def _provision_genuine_v1_for_v3(self, desk_root, portal_root, material, desktop_id, pins, origin):
        """Provision both official V1 roles first; V2 must inherit this identity."""
        from contextlib import ExitStack
        from shutil import copyfile
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from distrikt.app import haos_peer_registry as desktop_registry
        from portal import haos_peer_registry as portal_registry, haos_peer_transport
        from portal.haos_account_store import HAOSAccountStore
        from portal.haos_account_version import portal_account_pointer
        from portal.haos_login_keys import initialize_keys
        from portal.haos_pair_cli import finish_desktop, pair_portal, prove_desktop
        from portal.peer_pairing import admin_root_message
        from test_portal_d19_pairing import free_port

        HAOSDeployment(desktop_id,"desktop",BETA_ORIGIN,origin).write_new(desk_root)
        HAOSDeployment(desktop_id,"portal",BETA_ORIGIN,origin).write_new(portal_root)
        with ExitStack() as local:
            local.enter_context(patch.object(portal_registry,"DEPLOYMENT_ROOT",portal_root))
            local.enter_context(patch.object(desktop_registry,"DEPLOYMENT_ROOT",desk_root))
            local.enter_context(patch.object(haos_pair_setup,"PORTAL",portal_root))
            local.enter_context(patch.object(haos_pair_setup,"DESKTOP",desk_root))
            (portal_root/"portal-peer").mkdir(mode=0o700)
            desktop_registry.HAOSDesktopPeerRegistry.initialize_local_admin()
            key = Ed25519PrivateKey.generate()
            public = key.public_key()
            registry = portal_registry.HAOSPortalPeerRegistry(admin_public_key=public)
            portal_id, epoch = registry.initialize()
            admin_file = registry.path.parent/"admin.pub"
            admin_file.write_bytes(public.public_bytes(serialization.Encoding.PEM,
                                                       serialization.PublicFormat.SubjectPublicKeyInfo))
            admin_file.chmod(0o600)
            owner_key = admin_file.with_name("operator.pem")
            owner_key.touch(mode=0o600,exist_ok=False)
            owner_key.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            nonce, deadline = registry.prepare_admin()
            registry.provision_admin(portal_id,epoch,nonce=nonce,deadline=deadline,
                signature=key.sign(admin_root_message(portal_id,epoch,nonce,deadline,public)))
            for role, folder in (("desktop",desk_root/"desktop-peer"),("portal",registry.path.parent)):
                for source, target in (("peer_ca","ca.pem"),(role+"_cert","app.pem"),(role+"_key","app.key")):
                    copyfile(material[source],folder/target)
                    (folder/target).chmod(0o600)
            receipt = pair_portal(registry=registry,approval_key=key,
                desktop_certificate=material["desktop_cert"],exchange=lambda packet,_:prove_desktop(packet,**pins),
                **pins)
            finish_desktop(receipt,port=free_port(),**pins)
            account = HAOSAccountStore(registry)
            account.initialize()
            initialize_keys(account,require_empty=True)
            pointer = portal_account_pointer(account)
            for role,folder,token in (("desktop",desk_root,"a"),("portal",portal_root,"b")):
                conf = folder/"beta-data-version.json"
                conf.write_bytes(_pack(dict(origin=origin,role=role,token=token*43)))
                conf.chmod(0o600)
            with account.open() as db:
                self.assertEqual(db.execute("SELECT installation_id,epoch_id FROM instance").fetchone(),
                                 (portal_id,epoch))
                self.assertEqual(db.execute("SELECT count(*) FROM accounts").fetchone(),(0,))
            with (patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
                  patch.object(haos_peer_transport,"PORT",free_port()),
                  haos_peer_transport.portal_transport_service()):
                self.assertEqual(haos_peer_transport.probe_portal_transport(),"verified")
        return Binding(**receipt["binding"]).checked(), receipt["credential"], pointer

    def _witnessed_first_account_and_freeze(self, *, shared=False, extra_member=False, followup_group=False,
                                            same_actor=False,ordinary_both=False,local_fault=True,write_v3=False,
                                            unclaimed_second=False, interleave_v3_progress=False, full_worker_v3=False,
                                            paired_review_only=False,boot_recovery=False,paired_admin_owner=False,shared_owned=False):
        with (TemporaryDirectory() as work, TemporaryDirectory() as witness,
              TemporaryDirectory() as account_witness, disposable_certificates() as certs):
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
            if unclaimed_second:
                v1, v1_credential, v1_pointer = self._provision_genuine_v1_for_v3(desk_root,portal_root,material,
                    str(uuid4()),pins,origin)
                binding = replace(v1,contract_version="2.0.0").checked()
            else:
                binding = Binding(*(str(uuid4()) for _ in range(3)),contract_version="2.0.0",**pins).checked()
            target, guard = journal/DB_NAME,journal/".d21-guard.json"
            _portal_base(journal,binding)

            def sign_desktop(challenge,code,b):
                return sign_pairing_proof(key_file=certs["desktop_key"],challenge_id=challenge,code=code,
                    desktop_id=b.desktop_id,portal_id=b.portal_id,epoch_id=b.epoch_id,
                    desktop_pin=b.desktop_pin,portal_pin=b.portal_pin,contract_version=b.contract_version)

            normal,cred = pair_fresh_fixture_registry(target,binding,desktop_certificate=dc,portal_certificate=pc,
                sign_desktop=sign_desktop,sign_portal=lambda c,v,b:sign_local_proof(certs["portal_key"],c,v,b))
            if paired_review_only:
                from cryptography.hazmat.primitives import serialization

                card_admin = portal_root/"portal-card-admin.pub"
                card_admin.touch(mode=0o600,exist_ok=False)
                card_admin.write_bytes(normal.admin.public_bytes(serialization.Encoding.PEM,
                                                                 serialization.PublicFormat.SubjectPublicKeyInfo))
            if unclaimed_second:
                self.assertNotEqual(v1_credential,cred)
                self.assertEqual(v1.identity()[:3],binding.identity()[:3])
            with paired_fixture_link(binding,cred,**material) as (desktop,tls,client,server):
                ds,ps = (str(uuid4()) for _ in range(2))
                key = b"w"*32
                _write_slot(journal,_slot_metadata("portal",binding,ds,ps,key))
                _write_slot(workspace.parent,_slot_metadata("desktop",binding,ds,ps,key))
                for role,folder,token in (("desktop",desk_root,"d"),("portal",portal_root,"p")):
                    if not unclaimed_second:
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
                pointer = v1_pointer if unclaimed_second else VersionPointer("portal",1,"a"*64)
                gate = HAOSVersionGate(settings,BetaDataVersion(origin,"desktop","v"*43))
                journal_writer = DesktopPublisherApprovals(desk_root)
                journal_writer.initialize()

                with (open_pair_marker(witness,independent_of=(root,)) as marker,
                      (open_pair_marker(account_witness,independent_of=(root,))
                       if unclaimed_second else nullcontext()) as account_marker,
                      closing(open_fixture(workspace,contract_version="2.0.0")) as store,
                      closing(Store(source)) as profile):
                    marker.provision(store._desktop_outbox.verify(),_read_guard(guard))
                    if unclaimed_second:
                        self.assertIs(account_marker._send(dict(op="provision",pair={
                            "desktop":journal_writer.pointer().request_value(),"portal":pointer.request_value()})),True)

                    def witness_rpc(adapter,packet):
                        if adapter.channel == "account":
                            return account_marker._send(packet) if unclaimed_second else True
                        return marker._send(packet)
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
                                    gate=gate,read_portal=lambda:pointer,deadline=stop,for_mail=unclaimed_second)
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
                                if unclaimed_second:
                                    from haos_normal_desktop_issue import _paper_fence
                                    from desktop_outbox import shared_group_offer
                                    from portal.haos_card_delivery_transport import _frame
                                    from haos_offer_catalog_state import CATALOG_V1,migrate_group_offer_catalog
                                    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_mirror_legacy_paper_fence
                                    from portal.haos_offer_expand import _OPT
                                    from portal.haos_offer_publish_trial import (
                                        CATALOG_GROUP_PROBE,CATALOG_GROUP_PUBLISH,FictionalCatalogPublishTrial,
                                        receipt_isolated_available_ack5,serve_catalog_publication_probe)
                                    from scripts.ltm2_fictional_next_group import (
                                        accept_isolated_available_ack5,stage_fictional_next_group)
                                    from distrikt.app.haos_normal_catalog_issue import (
                                        adopt_operator_catalog_receipt,send_operator_catalog_draft)

                                    _,dm = compare_for_member()
                                    store._desktop_outbox._fixture_marker = dm.participant("desktop")
                                    migrate_group_offer_catalog(store,marker=dm,opt_in=CATALOG_V1,deadline=monotonic()+6)
                                    _mirror_legacy_paper_fence(desk_root,opt_in=_PAPER_HOLDS_V1)
                                    pm,dm = compare_for_member()
                                    store._desktop_outbox._fixture_marker = dm.participant("desktop")
                                    prior = store._desktop_outbox.verify()
                                    portal_before = _read_guard(guard)
                                    actual_offer = shared_group_offer(store.db,prior,2)
                                    until = monotonic()+8
                                    @contextmanager
                                    def ready_scope(account,deadline):
                                        self.assertEqual(account,second_scope.account_id)
                                        yield lambda:second_scope
                                    waiting_probe = None
                                    if full_worker_v3:
                                        def paired_no_loan_probe():
                                            self.assertEqual(_read(server,len(CATALOG_GROUP_PROBE),until),CATALOG_GROUP_PROBE)
                                            with patch.dict("os.environ",{"LTM_CATALOG_SUPERVISOR_REHEARSAL":"1",
                                                                         "LTM_CATALOG_V3_SUPERVISOR_REHEARSAL":"1"}):
                                                serve_catalog_publication_probe(server,FictionalCatalogPublishTrial(ready_scope,key),
                                                    registry=normal,binding=binding,credential_id=cred,tls=tls,
                                                    authorize=lambda:binding,deadline=until)
                                        waiting_probe = pool.submit(paired_no_loan_probe)
                                        client.sendall(CATALOG_GROUP_PROBE)
                                        _frame(client,b"M",1,until,b"3")
                                        dm = negotiate_congregation_card_marker("desktop",client,
                                            local_journal=store._desktop_outbox.verify,authorize=authorize,deadline=until)
                                        store._desktop_outbox._fixture_marker = dm.participant("desktop")
                                        self.assertEqual(json.loads(_frame(client,b"P",16384,until)),portal_before)
                                        _frame(client,b"T",8*1024*1024,until,actual_offer)
                                        readback = _frame(client,b"F",4096,until)
                                    else:
                                        signed = receipt_isolated_available_ack5(actual_offer,registry=normal,binding=binding,
                                            credential_id=cred,tls=tls,link=server,marker=pm,witness_key=key,deadline=until,opt_in=_OPT)
                                        ready_reader = pool.submit(_frame,client,b"F",4096,until)
                                        _frame(server,b"F",4096,until,signed)
                                        readback = ready_reader.result(timeout=5)
                                    stage_args = dict(marker=dm,binding=binding,expected=inspect_card_offer(
                                        profile,credentials,journal_writer,operator,card_id=unoffered,publisher_id=second),
                                        publisher_id=second,gate=gate,portal_pointer=pointer,deadline=until)
                                    ready_args = dict(store=store,marker=dm,binding=binding,credential_id=cred,
                                        witness_key=key,authorize=authorize,deadline=until,opt_in=_OPT)
                                    with self.assertRaises(OutboxQuarantined):
                                        stage_fictional_next_group(store,profile,credentials,journal_writer,operator,**stage_args)
                                    changed = json.loads(readback)
                                    changed["proof"]["commit_ids"][0] = str(uuid4())
                                    with self.assertRaises(OutboxQuarantined):
                                        accept_isolated_available_ack5(_pack(changed),**ready_args)
                                    self.assertEqual(store._desktop_outbox.verify(),prior)
                                    self.assertEqual(_read_guard(guard),portal_before)
                                    self.assertFalse(_paper_fence(desk_root,unoffered))
                                    ready = accept_isolated_available_ack5(readback,**ready_args)
                                    next_offer = stage_fictional_next_group(store,profile,credentials,journal_writer,
                                        operator,available_predecessor=ready,**stage_args)
                                    self.assertIsNone(store.active_loan(card))
                                    self.assertTrue(_paper_fence(desk_root,card))
                                    self.assertTrue(_paper_fence(desk_root,unoffered))
                                    self.assertEqual(store._desktop_outbox.verify()["stream_sequence"],8)
                                    self.assertEqual(delivery_high(store.db),5)
                                    if full_worker_v3:
                                        sent,reply,new_guard,proof = send_operator_catalog_draft(store,peers=desktop,
                                            connection=client,credential_id=cred,witness_key=key,marker=dm,
                                            old_offer=actual_offer,offer=next_offer,actor=second_scope,authorize=authorize,
                                            deadline=until,publication_opt_in="isolated-catalog-offer-v2")
                                        dm = negotiate_congregation_card_marker("desktop",client,
                                            local_journal=store._desktop_outbox.verify,authorize=authorize,deadline=until)
                                        waiting_probe.result(timeout=6)
                                    else:
                                        until = monotonic()+8
                                        result = pool.submit(send_operator_catalog_draft,store,peers=desktop,connection=client,
                                            credential_id=cred,witness_key=key,marker=dm,old_offer=actual_offer,offer=next_offer,
                                            actor=second_scope,authorize=authorize,deadline=until,
                                            publication_opt_in="isolated-catalog-offer-v2")
                                        self.assertEqual(bytes(_read(server,len(CATALOG_GROUP_PUBLISH),until)),CATALOG_GROUP_PUBLISH)
                                        FictionalCatalogPublishTrial(ready_scope,key).serve(server,registry=normal,binding=binding,
                                            credential_id=cred,tls=tls,authorize=lambda:binding,deadline=until)
                                        sent,reply,new_guard,proof = result.result(timeout=6)
                                        _,dm = compare_for_member()
                                    store._desktop_outbox._fixture_marker = dm.participant("desktop")
                                    self.assertEqual(adopt_operator_catalog_receipt(store,peers=desktop,connection=client,
                                        credential_id=cred,witness_key=key,portal_guard=new_guard,request=sent,response=reply,
                                        offer=next_offer,receipt=proof,marker=dm,authorize=authorize,
                                        publication_opt_in="isolated-catalog-offer-v2")["contiguous_sequence"],8)
                                    self.assertIsNone(store.active_loan(card))
                                    self.assertIsNone(store.active_loan(unoffered))
                                    with closing(sqlite3.connect(target)) as db:
                                        states = db.execute("SELECT state FROM c64_reservations ORDER BY card_id").fetchall()
                                        self.assertEqual(states,[("digital_ready",),("digital_ready",)])
                                        self.assertEqual(db.execute("SELECT count(*) FROM c64_loans").fetchone(),(0,))
                                    self._assert_unclaimed_v3_all_available(store=store,profile=profile,credentials=credentials,
                                        operator=operator,journal_writer=journal_writer,scope=second_scope,local_publisher=second,browser_approval=approved,
                                        interleave_v3_progress=interleave_v3_progress,full_worker_v3=full_worker_v3,
                                        paired_review_only=paired_review_only,boot_recovery=boot_recovery,gate=gate,pointer=pointer,binding=binding,credential_id=cred,tls=tls,registry=normal,
                                        client=client,server=server,desktop_peer=desktop,authorize=authorize,key=key,pool=pool,guard=guard,
                                        old_offers=(actual_offer,next_offer),portal_stream=ps,target=target,
                                        other_member=(scope,person,approval) if boot_recovery else None,paired_admin_owner=paired_admin_owner,
                                        shared_owned=shared_owned)
                                    return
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
                                            from haos_normal_catalog_issue import observe_catalog_expansion_floor
                                            from portal.haos_offer_expand import _OPT

                                            expansion_inbox,end,expansion_marker = followup_inbox()
                                            store._desktop_outbox._fixture_marker = expansion_marker.participant("desktop")
                                            portal_floor = _read_guard(guard)
                                            floor_args = dict(marker=expansion_marker,binding=binding,authorize=authorize,
                                                              deadline=end,opt_in=_OPT,portal_guard=portal_floor)
                                            floor = observe_catalog_expansion_floor(store,**floor_args)
                                            self.assertEqual(floor.proposed_span,(9,11))
                                            self.assertEqual(tuple(e.card_id for e in floor.entries),
                                                             (first_group.card_id,next_group.card_id))
                                            self.assertEqual(tuple(h.local_card_id for h in floor.holds),(card,unoffered))
                                            self.assertEqual(tuple(r[:2] for r in floor.receipts),((1,1),(2,4),(5,5),(6,8)))
                                            with self.assertRaises(OutboxQuarantined):
                                                observe_catalog_expansion_floor(store,**dict(floor_args,
                                                    portal_guard=dict(portal_floor,db_sha256="0"*64)))
                                            moved = second_hold.with_suffix(".test-missing")
                                            second_hold.rename(moved)
                                            try:
                                                with self.assertRaises((AccessDenied,OutboxQuarantined,ValueError)):
                                                    observe_catalog_expansion_floor(store,**floor_args)
                                            finally:
                                                moved.rename(second_hold)
                                            self.assertEqual((first_hold.read_bytes(),second_hold.read_bytes()),fences)
                                            self.assertEqual(_read_guard(guard),portal_floor)
                                            self.assertEqual(delivery_high(store.db),8)
                                            from haos_normal_catalog_issue import (
                                                _DESKTOP_V3_PREPARED, desktop_v3_prepared_descriptor)

                                            pending_scope,index = self._check_desktop_v3_pending_reader(
                                                store,floor,binding,offer,proposed)
                                            hold_before = (first_hold.read_bytes(),second_hold.read_bytes())
                                            guarded_before = store._desktop_outbox.verify()
                                            prepared_args = dict(floor_args,floor=floor,pending_scope=pending_scope,
                                                                 read_live_scope=lambda:second_scope,deadline=monotonic()+6)
                                            prepared_file = workspace.parent/_DESKTOP_V3_PREPARED
                                            self.assertFalse(prepared_file.exists())
                                            self.assertEqual(desktop_v3_prepared_descriptor(store,**prepared_args,prepare=True),index)
                                            prepared = prepared_file.read_bytes()
                                            from portal.haos_offer_expand import verify_portal_catalog_expansion_predecessor

                                            approval, = [json.loads(row[0]) for row in store.db.execute(
                                                "SELECT body FROM main.d20_events WHERE sequence IN (1,5)")
                                                if json.loads(row[0])["payload"]["account_id"]==second_scope.account_id]
                                            portal_args = dict(authorization_event=approval,registry=normal,binding=binding,
                                                credential_id=cred,tls=tls,
                                                connection=server,marker=expansion_inbox._shared_marker,
                                                read_live_scope=lambda:second_scope,deadline=monotonic()+6,opt_in=_OPT)
                                            local_ack8 = _read_guard(guard)
                                            predecessor = verify_portal_catalog_expansion_predecessor(prepared,
                                                (offer,proposed),pending_scope,**portal_args)
                                            self.assertEqual(predecessor.prior_commit_ids,tuple(row[2] for row in floor.receipts))
                                            self.assertEqual(predecessor.proposed_span,(9,11))
                                            self.assertEqual(predecessor.prepared_index_sha256,sha256(index).hexdigest())
                                            from portal.haos_card_activation import _authorize_portal
                                            from portal.haos_card_journal import _open_portal_card_snapshot
                                            from scripts.ltm2_fictional_pair_marker import negotiate_isolated_catalog_v3_predecessor

                                            def check_reciprocal(desktop_digest):
                                                deadline = monotonic()+6
                                                with _open_portal_card_snapshot(normal,binding) as (portal_db,portal_current):
                                                    def authorize_portal_snapshot():
                                                        _authorize_portal(portal_db,server,tls=tls,registry=normal,
                                                                          binding=binding,credential_id=cred)
                                                        return binding

                                                    desktop_job = pool.submit(negotiate_isolated_catalog_v3_predecessor,
                                                        "desktop",client,binding=binding,verified_floor=floor,
                                                        prepared_index_sha256=desktop_digest,local_journal=store._desktop_outbox.verify,
                                                        authorize=authorize,deadline=deadline,opt_in=_OPT)
                                                    def portal_job():
                                                        return negotiate_isolated_catalog_v3_predecessor("portal",server,
                                                            binding=binding,verified_floor=predecessor,
                                                            prepared_index_sha256=predecessor.prepared_index_sha256,
                                                            local_journal=portal_current,
                                                            authorize=authorize_portal_snapshot,deadline=deadline,opt_in=_OPT)
                                                    if desktop_digest!=predecessor.prepared_index_sha256:
                                                        with self.assertRaises(AccessDenied):
                                                            portal_job()
                                                        with self.assertRaises(AccessDenied):
                                                            desktop_job.result(timeout=6)
                                                    else:
                                                        portal_proof = portal_job()
                                                        desktop_proof = desktop_job.result(timeout=6)
                                                        self.assertEqual(portal_proof._pair,desktop_proof._pair)
                                                        self.assertEqual(tuple((side,pin["revision"],pin["digest"])
                                                            for side,pin in sorted(portal_proof._pair.items())),floor.checkpoint)
                                                        self.assertEqual((desktop_proof._writer_role,portal_proof._writer_role),
                                                                         ("desktop","portal"))
                                                        return desktop_proof
                                            ack8_marker = check_reciprocal(predecessor.prepared_index_sha256)
                                            check_reciprocal("0"*64)
                                            from haos_normal_catalog_issue import (
                                                IsolatedDesktopPendingV3,verify_isolated_desktop_pending_v3_guard)

                                            # A genuine predecessor marker is not a witnessed successor.
                                            # Do not alter its pointer, D20 guard or SQLite to imitate one.
                                            old_desktop = store._desktop_outbox.verify()
                                            guard_before = store._desktop_outbox.path.read_bytes()
                                            main = (workspace/"indstillinger.sqlite3").as_uri()+"?mode=ro"
                                            with closing(sqlite3.connect(main,uri=True,isolation_level=None)) as guarded_read:
                                                from desktop_outbox import RECORD_MODULES, verify_sqlite

                                                for _,alias,path in store.db.execute("PRAGMA database_list"):
                                                    if alias in ("temp","main"):
                                                        continue
                                                    self.assertIn(alias,RECORD_MODULES)
                                                    guarded_read.execute(f"ATTACH DATABASE ? AS {alias}",
                                                                         (Path(path).as_uri()+"?mode=ro",))
                                                guarded_read.execute("PRAGMA query_only=ON")
                                                guarded_read.execute("BEGIN")
                                                verify_sqlite(guarded_read,workspace,read_snapshot=True)
                                                with self.assertRaises(OutboxQuarantined):
                                                    verify_isolated_desktop_pending_v3_guard(guarded_read,
                                                        proof=IsolatedDesktopPendingV3(floor,binding,index,_OPT),
                                                        predecessor=old_desktop,marker=ack8_marker,
                                                        authorize=authorize,deadline=monotonic()+6)
                                            self.assertEqual(store._desktop_outbox.verify(),old_desktop)
                                            self.assertEqual(store._desktop_outbox.path.read_bytes(),guard_before)
                                            from haos_normal_catalog_issue import advance_isolated_desktop_v3_local_handoff
                                            from haos_normal_desktop_issue import _write_card_sidecar
                                            from haos_card_offer import inspect_card_offer

                                            third_local = profile.mutate("card.save",{"number":"703",
                                                "name":"Third fictional territory"})["id"]
                                            with profile.transaction():
                                                third_card = profile.require("cards",third_local)
                                                profile.put("cards",dict(third_card,geo_polygon=[
                                                    [9.760,55.55],[9.762,55.55],[9.762,55.553]]))
                                                config = profile.require("settings","config")
                                                profile.put("settings",dict(config,haos_portal_card_plan=[card,unoffered,third_local]))
                                            target_third = inspect_card_offer(profile,credentials,journal_writer,operator,
                                                card_id=third_local,publisher_id=second)
                                            hold_path = desk_root/_PAPER_HOLDS_V1/_card_hold_name(third_local)
                                            local_args = dict(expected=target_third,local_publisher_id=second,gate=gate,
                                                portal_pointer=pointer,paper_removed=True,floor=floor,pending_scope=pending_scope,
                                                read_live_scope=lambda:second_scope,marker=expansion_marker,binding=binding,
                                                portal_guard=portal_floor,authorize=authorize,deadline=monotonic()+10,opt_in=_OPT)
                                            def local_handoff(action, **overrides):
                                                return advance_isolated_desktop_v3_local_handoff(store,profile,credentials,
                                                    journal_writer,operator,operation=action,**dict(local_args,**overrides))
                                            with self.assertRaises((AccessDenied,OutboxQuarantined)):
                                                local_handoff("prepare",paper_removed=False)
                                            self.assertEqual(local_handoff("prepare").phase,"prepared")
                                            if local_fault:
                                                def lose_profile_after_fence(*args):
                                                    _write_card_sidecar(*args)
                                                    raise OSError("simulated interruption after paper fsync")
                                                with patch("haos_normal_desktop_issue._write_card_sidecar",
                                                           side_effect=lose_profile_after_fence):
                                                    with self.assertRaises(OSError):
                                                        local_handoff("resume-local")
                                                self.assertTrue(_paper_fence(desk_root,third_local))
                                                self.assertIsNone(profile.require("cards",third_local).get("haos_portal_hold"))
                                                self.assertEqual(local_handoff("observe").phase,"fenced-profile-pending")
                                                retained_hold = hold_path.read_bytes()
                                                with self.assertRaises((AccessDenied,OutboxQuarantined)):
                                                    local_handoff("resume-local",portal_guard=dict(portal_floor,db_sha256="0"*64))
                                                self.assertEqual(local_handoff("resume-local").phase,"fenced-profile-pending")
                                                self.assertEqual(local_handoff("resume-local").phase,"fenced-profile-pending")
                                                self.assertIsNone(profile.require("cards",third_local).get("haos_portal_hold"))
                                                self.assertEqual(hold_path.read_bytes(),retained_hold)
                                            else:
                                                self.assertEqual(local_handoff("resume-local").phase,"profile-held")
                                                self.assertEqual(local_handoff("observe").phase,"profile-held")
                                                self.assertTrue(_paper_fence(desk_root,third_local))
                                                held_bytes = hold_path.read_bytes()
                                                self.assertEqual(profile.require("cards",third_local)["haos_portal_hold"],
                                                                 pending_scope.card_id)
                                                self.assertEqual(local_handoff("resume-local").phase,"profile-held")
                                                self.assertEqual(hold_path.read_bytes(),held_bytes)
                                                from desktop_outbox import _Ticket
                                                from haos_normal_catalog_issue import _validate_desktop_v3_draft

                                                # A clean physical hold and genuine preflight marker are not a
                                                # marker-held, in-flight D20 ticket. No writes to test this deny.
                                                idle_ticket = _Ticket(store._desktop_outbox,old_desktop)
                                                draft_args = dict(proof=IsolatedDesktopPendingV3(floor,binding,index,_OPT),
                                                    marker=ack8_marker,authorize=authorize,
                                                    recheck_local=lambda:local_handoff("observe"),deadline=monotonic()+5)
                                                with self.assertRaises(OutboxQuarantined):
                                                    _validate_desktop_v3_draft(idle_ticket,old_desktop,**draft_args)
                                                with self.assertRaises(OutboxQuarantined):
                                                    _validate_desktop_v3_draft(idle_ticket,old_desktop,**dict(draft_args,
                                                        marker=expansion_inbox._shared_marker))
                                                with self.assertRaises(OutboxQuarantined):
                                                    _validate_desktop_v3_draft(idle_ticket,old_desktop,**dict(draft_args,
                                                        deadline=monotonic()-1))
                                            self.assertEqual(store._desktop_outbox.verify(),old_desktop)
                                            self.assertEqual(_read_guard(guard),local_ack8)
                                            with self.assertRaises(AccessDenied):
                                                negotiate_isolated_catalog_v3_predecessor("desktop",client,binding=binding,
                                                    verified_floor=floor,prepared_index_sha256=predecessor.prepared_index_sha256,
                                                    local_journal=lambda:dict(store._desktop_outbox.verify(),stream_sequence=11),
                                                    authorize=authorize,deadline=monotonic()+6,opt_in=_OPT)
                                            self.assertEqual(_read_guard(guard),local_ack8)
                                            portal_args["deadline"] = monotonic()+6
                                            wrong_receipt = json.loads(prepared)
                                            wrong_receipt["prior_receipts"][3][2] = str(uuid4())
                                            with self.assertRaises(AccessDenied):
                                                verify_portal_catalog_expansion_predecessor(_pack(wrong_receipt),
                                                    (offer,proposed),pending_scope,**portal_args)
                                            with self.assertRaises(AccessDenied):
                                                verify_portal_catalog_expansion_predecessor(prepared,
                                                    (offer,proposed),pending_scope,**dict(portal_args,read_live_scope=lambda:
                                                        replace(second_scope,group_id=str(uuid4()))))
                                            self.assertEqual(_read_guard(guard),local_ack8)
                                            with closing(sqlite3.connect(target)) as db:
                                                self.assertIsNone(db.execute("SELECT 1 FROM d21_batches WHERE first_sequence=9").fetchone())
                                                self.assertIsNone(db.execute("SELECT 1 FROM c64_shared_groups WHERE card_id=?",
                                                                            (pending_scope.card_id,)).fetchone())
                                            prepared_args["deadline"] = monotonic()+6
                                            with self.assertRaises(FileExistsError):
                                                desktop_v3_prepared_descriptor(store,**prepared_args,prepare=True)
                                            self.assertEqual(prepared_file.read_bytes(),prepared)
                                            self.assertEqual(store._desktop_outbox.verify(),guarded_before)
                                            store.close()
                                            with closing(open_fixture(workspace,contract_version="2.0.0",
                                                      fixture_marker=expansion_marker.participant("desktop"))) as reopened:
                                                self.assertEqual(high(reopened.db),7)
                                                self.assertIsNone(reopened.active_loan(card))
                                                self.assertIsNone(reopened.active_loan(unoffered))
                                                prepared_args["deadline"] = monotonic()+6
                                                self.assertEqual(desktop_v3_prepared_descriptor(reopened,**prepared_args),index)
                                                with self.assertRaises((AccessDenied,OutboxQuarantined)):
                                                    desktop_v3_prepared_descriptor(reopened,**dict(prepared_args,
                                                        portal_guard=dict(portal_floor,db_sha256="0"*64)))
                                                # Test-only simulation of an interrupted descriptor write. Never turn
                                                # a partial record into authority or automatically replace it.
                                                prepared_file.write_bytes(prepared[:16])
                                                with self.assertRaises((AccessDenied,OutboxQuarantined)):
                                                    desktop_v3_prepared_descriptor(reopened,**prepared_args)
                                                self.assertEqual(prepared_file.read_bytes(),prepared[:16])
                                                current = reopened._desktop_outbox.verify()
                                                self.assertEqual(current,guarded_before)
                                                self.assertEqual(shared_group_offer(reopened.db,current,2),offer)
                                                self.assertEqual(shared_group_offer(reopened.db,current,6,followup=True),proposed)
                                                self.assertEqual((first_hold.read_bytes(),second_hold.read_bytes()),hold_before)
                                                if write_v3:
                                                    from haos_normal_catalog_issue import (
                                                        read_isolated_desktop_pending_v3_snapshot,write_isolated_desktop_v3_pending)

                                                    # Restore the exact bytes after the test-only truncation above.
                                                    prepared_file.write_bytes(prepared)
                                                    reopened._desktop_outbox._fixture_marker = ack8_marker.participant("desktop")
                                                    proof = IsolatedDesktopPendingV3(floor,binding,index,_OPT)
                                                    with self.assertRaises(OutboxQuarantined):
                                                        write_isolated_desktop_v3_pending(reopened,profile,credentials,
                                                            journal_writer,operator,proof=proof,**dict(local_args,
                                                                marker=expansion_marker,deadline=monotonic()+10))
                                                    self.assertEqual(reopened._desktop_outbox.verify(),old_desktop)
                                                    result = write_isolated_desktop_v3_pending(reopened,profile,credentials,
                                                        journal_writer,operator,proof=proof,**dict(local_args,
                                                            marker=ack8_marker,deadline=monotonic()+10))
                                                    self.assertEqual(result,{"status":"desktop-pending",
                                                                             "last_sequence":11,"acknowledged":8})
                                                    aliases = tuple(reopened.db.execute("PRAGMA database_list"))
                                                    reopened.close()
                                                    with self.assertRaises(OutboxQuarantined):
                                                        open_fixture(workspace,contract_version="2.0.0")
                                                    main = (workspace/"indstillinger.sqlite3").as_uri()+"?mode=ro"
                                                    with closing(sqlite3.connect(main,uri=True,isolation_level=None,
                                                                                 check_same_thread=False)) as v3:
                                                        for _,alias,file in aliases:
                                                            if alias not in ("temp","main"):
                                                                v3.execute(f"ATTACH DATABASE ? AS {alias}",
                                                                           (Path(file).as_uri()+"?mode=ro",))
                                                        v3.execute("PRAGMA query_only=ON")
                                                        v3.execute("BEGIN")
                                                        until = monotonic()+6
                                                        def read_pending():
                                                            return read_isolated_desktop_pending_v3_snapshot(v3,proof=proof)[0]

                                                        check = pool.submit(negotiate_congregation_card_marker,"desktop",
                                                            client,local_journal=read_pending,authorize=authorize,deadline=until)
                                                        portal_post,_ = _negotiate_portal_card_journal(server,registry=normal,
                                                            binding=binding,credential_id=cred,tls=tls,deadline=until)
                                                        desktop_post = check.result(timeout=6)
                                                        actual,visible = verify_isolated_desktop_pending_v3_guard(v3,
                                                            proof=proof,predecessor=old_desktop,marker=desktop_post,
                                                            authorize=authorize,deadline=until)
                                                        self.assertEqual(visible,(offer,proposed))
                                                        self.assertEqual(actual["stream_sequence"],11)
                                                        self.assertEqual(delivery_high(v3),8)
                                                        self.assertEqual(desktop_post._pair,portal_post._pair)
                                                        from desktop_outbox import _journal_batch
                                                        from portal.haos_shared_reservation import _restore_shared_group_offer

                                                        third_batch = _journal_batch(v3,actual,9,11)
                                                        third_offer = _restore_shared_group_offer(pending_scope,third_batch)
                                                        third_request = shared_group_request(third_batch,ps)
                                                        snapshot = _pack(dict(state=actual,events=[json.loads(row[0]) for row in
                                                            v3.execute("SELECT body FROM main.d20_events ORDER BY sequence")],
                                                            cards=[list(row) for row in v3.execute(
                                                                "SELECT card_id,ownership,card_revision,projection_revision FROM main.d20_cards")],
                                                            credential_id=cred,desktop_pin=binding.desktop_pin,portal_pin=binding.portal_pin,
                                                            inbound=[],ib_decisions=[],ib_updates={},
                                                            directory_admin=[row[0] for row in v3.execute("SELECT event_id FROM main.d66_directory_admin")],
                                                            directory_delivery_commit=floor.receipts[1][2],
                                                            membership_delivery_commit=floor.receipts[2][2],
                                                            followup_delivery_commit=floor.receipts[3][2]))
                                                    self.assertEqual(_read_guard(guard),local_ack8)
                                                    self.assertEqual((first_hold.read_bytes(),second_hold.read_bytes()),hold_before)
                                                    pending_portal = SharedCardIntake(registry=normal,binding=binding,
                                                        credential_id=cred,slot=slot,tls=tls,witness_key=key,marker=portal_post,
                                                        fixture_followup=True)
                                                    receive_args = dict(authorization_event=approval,desktop_successor=actual,
                                                        connection=server,read_live_scope=lambda:second_scope,
                                                        deadline=monotonic()+10,opt_in=_OPT)
                                                    with self.assertRaises(AccessDenied):
                                                        pending_portal.receive_isolated_v3_pending(third_request,third_offer,
                                                            snapshot,prepared,(offer,proposed),**dict(receive_args,
                                                                read_live_scope=lambda:replace(second_scope,group_id=str(uuid4()))))
                                                    with self.assertRaises(AccessDenied):
                                                        pending_portal.receive_isolated_v3_pending(third_request,third_offer,
                                                            snapshot,prepared,(offer,proposed),**dict(receive_args,deadline=monotonic()-1))
                                                    damaged = json.loads(snapshot)
                                                    damaged["events"][-1]["payload"]["handover_id"] = str(uuid4())
                                                    with self.assertRaises(AccessDenied):
                                                        pending_portal.receive_isolated_v3_pending(third_request,third_offer,
                                                            _pack(damaged),prepared,(offer,proposed),**receive_args)
                                                    self.assertEqual(_read_guard(guard),local_ack8)
                                                    until = monotonic()+8
                                                    def send_isolated_frames():
                                                        for tag,payload in ((b"O",snapshot),(b"G",third_offer),(b"Q",third_request)):
                                                            _frame(client,tag,8*1024*1024,until,payload)
                                                        return json.loads(_frame(client,b"R",16384,until))
                                                    delivery = pool.submit(send_isolated_frames)
                                                    received_snapshot,received_offer,received_request = (
                                                        _frame(server,tag,8*1024*1024,until) for tag in (b"O",b"G",b"Q"))
                                                    response,receipt = pending_portal.receive_isolated_v3_pending(received_request,
                                                        received_offer,received_snapshot,prepared,(offer,proposed),
                                                        **dict(receive_args,deadline=until))
                                                    _frame(server,b"R",16384,until,_pack(receipt))
                                                    self.assertEqual(delivery.result(timeout=5),receipt)
                                                    acknowledged = _read_guard(guard)
                                                    self.assertEqual(acknowledged["state"]["watermark"],11)
                                                    self.assertEqual(receipt["proof"]["ack"]["contiguous_sequence"],11)
                                                    self.assertEqual(receipt["proof"]["guard_db_sha256"],acknowledged["db_sha256"])
                                                    self.assertEqual(receipt["proof"]["shared_offer_sha256"],sha256(third_offer).hexdigest())
                                                    self.assertEqual(json.loads(response)["status"],"committed")
                                                    self.assertEqual(portal_post._pair["desktop"],desktop_post._pair["desktop"])
                                                    self.assertEqual((first_hold.read_bytes(),second_hold.read_bytes()),hold_before)
                                                    from haos_normal_catalog_issue import (
                                                        prepare_isolated_desktop_v3_receipt,open_isolated_desktop_v3_receipt,
                                                        adopt_isolated_desktop_v3_receipt)
                                                    from desktop_outbox import guard_path,read_guard

                                                    until = monotonic()+10
                                                    check = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                                        local_journal=lambda:read_guard(guard_path(workspace))["state"],
                                                        authorize=authorize,deadline=until)
                                                    final_portal,_ = _negotiate_portal_card_journal(server,registry=normal,
                                                        binding=binding,credential_id=cred,tls=tls,deadline=until)
                                                    before_adopt = check.result(timeout=6)
                                                    self.assertEqual(before_adopt._pair,final_portal._pair)
                                                    pending_guard = read_guard(guard_path(workspace))
                                                    args = dict(proof=proof,predecessor=actual,portal_guard=acknowledged,
                                                        marker=before_adopt,authorize=authorize,deadline=until,credential_id=cred,
                                                        witness_key=key,request=third_request,response=response,receipt=receipt,
                                                        offer=third_offer)
                                                    with self.assertRaises(OutboxQuarantined):
                                                        prepare_isolated_desktop_v3_receipt(**dict(args,marker=desktop_post))
                                                    with self.assertRaises(OutboxQuarantined):
                                                        prepare_isolated_desktop_v3_receipt(**dict(args,
                                                            receipt=dict(receipt,signature="0"*64)))
                                                    with self.assertRaises(OutboxQuarantined):
                                                        prepare_isolated_desktop_v3_receipt(**dict(args,
                                                            receipt=dict(receipt,proof=dict(receipt["proof"],portal_pin="0"*64))))
                                                    self.assertEqual(read_guard(guard_path(workspace)),pending_guard)
                                                    view = prepare_isolated_desktop_v3_receipt(**args)
                                                    with open_isolated_desktop_v3_receipt(view) as adopting:
                                                        self.assertEqual(delivery_high(adopting.db),8)
                                                        self.assertEqual(adopt_isolated_desktop_v3_receipt(adopting,view),
                                                                         {"status":"desktop-adopted","acknowledged":11})
                                                        committed_desktop = adopting._desktop_outbox.verify()
                                                        self.assertEqual(delivery_high(adopting.db),11)
                                                        with self.assertRaises(OutboxQuarantined):
                                                            adopt_isolated_desktop_v3_receipt(adopting,view)
                                                        self.assertEqual(adopting._desktop_outbox.verify(),committed_desktop)
                                                    until = monotonic()+10
                                                    check = pool.submit(negotiate_congregation_card_marker,"desktop",client,
                                                        local_journal=lambda:read_guard(guard_path(workspace))["state"],
                                                        authorize=authorize,deadline=until)
                                                    latest_portal,_ = _negotiate_portal_card_journal(server,registry=normal,
                                                        binding=binding,credential_id=cred,tls=tls,deadline=until)
                                                    latest_desktop = check.result(timeout=6)
                                                    self.assertEqual(latest_desktop._pair,latest_portal._pair)
                                                    with open_isolated_desktop_v3_receipt(replace(view,marker=latest_desktop,
                                                            deadline=until)) as adopted:
                                                        self.assertEqual(adopted._desktop_outbox.verify(),committed_desktop)
                                                        self.assertEqual(delivery_high(adopted.db),11)
                                                        self.assertEqual(tuple(adopted.db.execute(
                                                            "SELECT first_sequence,last_sequence FROM main.d21_delivery ORDER BY first_sequence"
                                                            ).fetchall()[-1]),(9,11))
                                                        from haos_normal_catalog_issue import capture_isolated_adopted_v3_catalog

                                                        wire_catalog = capture_isolated_adopted_v3_catalog(
                                                            adopted,adopted._desktop_outbox._isolated_v3_receipt,credential_id=cred)
                                                    self.assertEqual(_read_guard(guard),acknowledged)
                                                    until = monotonic()+8
                                                    sending = pool.submit(_frame,client,b"O",8*1024*1024,until,wire_catalog)
                                                    received_catalog = _frame(server,b"O",8*1024*1024,until)
                                                    sending.result(timeout=4)
                                                    reader = SharedCardIntake(registry=normal,binding=binding,credential_id=cred,
                                                        slot=slot,tls=tls,witness_key=key,marker=latest_portal,fixture_followup=True)
                                                    stamped = int(time())
                                                    available_v3 = replace(browser,operation="cards.available",issued_at=stamped,
                                                                           expires_at=stamped+20)
                                                    read_args = dict(connection=server,session=session,evidence=available_v3,
                                                        read_live_scope=lambda:second_scope,deadline=until,opt_in=_OPT)
                                                    available = reader.read_isolated_adopted_v3_catalog(received_catalog,**read_args)
                                                    available.final_check()
                                                    self.assertEqual([r["card_id"] for r in available.result["cards"]],
                                                                     [pending_scope.card_id])
                                                    catalog = reader.read_isolated_adopted_v3_catalog(received_catalog,
                                                        **dict(read_args,inventory=True))
                                                    catalog.final_check()
                                                    found = {r["card_id"]:r for r in catalog.result["catalog"]}
                                                    self.assertEqual(len(catalog.result["catalog"]),3)
                                                    self.assertEqual(set(found),{first_group.card_id,next_group.card_id,pending_scope.card_id})
                                                    self.assertEqual({k for k,v in found.items() if v["available"]},{pending_scope.card_id})
                                                    self.assertTrue(all(found[g.card_id]["state"]=="digital_return_pending"
                                                                        for g in (first_group,next_group)))
                                                    mine = reader.read_isolated_adopted_v3_catalog(received_catalog,**dict(read_args,
                                                        evidence=replace(available_v3,operation="cards.mine")))
                                                    self.assertEqual(mine.result,{"assignments":[]})
                                                    mine.final_check()
                                                    with self.assertRaises(AccessDenied):
                                                        reader.read_isolated_adopted_v3_catalog(received_catalog,**dict(read_args,
                                                            read_live_scope=lambda:replace(second_scope,group_id=str(uuid4()))))
                                                    without_receipt = json.loads(received_catalog)
                                                    without_receipt["commits"][-1]=str(uuid4())
                                                    with self.assertRaises(AccessDenied):
                                                        reader.read_isolated_adopted_v3_catalog(_pack(without_receipt),**read_args)
                                                    stale_reader = SharedCardIntake(registry=normal,binding=binding,
                                                        credential_id=cred,slot=slot,tls=tls,witness_key=key,
                                                        marker=final_portal,fixture_followup=True)
                                                    with self.assertRaises(AccessDenied):
                                                        stale_reader.read_isolated_adopted_v3_catalog(received_catalog,**read_args)
                                                    self.assertEqual(_read_guard(guard),acknowledged)
                                                elif not local_fault:
                                                    from haos_normal_catalog_issue import (
                                                        _LOCAL_PREPARED_V3, hold_isolated_desktop_v3_local_recheck)

                                                    # Restore the deliberately truncated test descriptor; never
                                                    # perform recovery or repair of an actual interrupted write.
                                                    prepared_file.write_bytes(prepared)
                                                    local_plan = workspace.parent/_LOCAL_PREPARED_V3
                                                    exact_local = local_plan.read_bytes()
                                                    expiry = monotonic()+10
                                                    use = dict(local_args,marker=expansion_marker,deadline=expiry)
                                                    with hold_isolated_desktop_v3_local_recheck(reopened,profile,credentials,
                                                            journal_writer,operator,**use) as lease:
                                                        with self.assertRaisesRegex(RuntimeError,"disposable abort"):
                                                            with reopened.transaction():
                                                                actual_ticket = reopened._desktop_outbox.active
                                                                self.assertEqual(lease.read(actual_ticket,expansion_marker).phase,
                                                                                 "profile-held")
                                                                wrong = _Ticket(reopened._desktop_outbox,current)
                                                                with self.assertRaises(OutboxQuarantined):
                                                                    lease.read(wrong,expansion_marker)
                                                                with self.assertRaises(OutboxQuarantined):
                                                                    lease.read(actual_ticket,expansion_inbox._shared_marker)
                                                                with patch("haos_normal_catalog_issue.monotonic",return_value=expiry+1):
                                                                    with self.assertRaises(OutboxQuarantined):
                                                                        lease.read(actual_ticket,expansion_marker)
                                                                local_plan.write_bytes(exact_local+b" ")
                                                                try:
                                                                    with self.assertRaises(OutboxQuarantined):
                                                                        lease.read(actual_ticket,expansion_marker)
                                                                finally:
                                                                    local_plan.write_bytes(exact_local)
                                                                wrong_fence = json.loads(held_bytes)
                                                                wrong_fence["handoff_id"] = str(uuid4())
                                                                hold_path.write_bytes(_pack(wrong_fence))
                                                                try:
                                                                    with self.assertRaises(OutboxQuarantined):
                                                                        lease.read(actual_ticket,expansion_marker)
                                                                finally:
                                                                    hold_path.write_bytes(held_bytes)
                                                                self.assertEqual(lease.read(actual_ticket,expansion_marker).phase,
                                                                                 "profile-held")
                                                                raise RuntimeError("disposable abort")
                                                    with self.assertRaises(OutboxQuarantined):
                                                        lease.read(actual_ticket,expansion_marker)
                                                    self.assertEqual(reopened._desktop_outbox.verify(),current)
                                                    self.assertEqual(_read_guard(guard),local_ack8)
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
