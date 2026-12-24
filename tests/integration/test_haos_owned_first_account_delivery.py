"""One real signed D66 exchange, committed receipt, and reopening of both stores."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
from ssl import PEM_cert_to_DER_cert
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from distrikt.app.assignment_sync import (accept_synthetic_ack, capture_synthetic_snapshot,
    prepare_synthetic_exchange, prepare_targeted_synthetic_exchange, read_targeted_synthetic_offer)
from distrikt.app.desktop_outbox import delivery_high
from haos_card_offer import CardOfferCandidate
from portal.assignment_inbox import SyntheticInbox, _read_guard
from portal.card_assignments import _pack
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer
from portal.peer_deadlines import DeadlineBook
from portal.peer_pairing import Binding, PairingRegistry, sign_local_proof
from distrikt.app.peer_binding import sign_pairing_proof
from scripts.ltm2_fictional_a05_exchange import (capture_first_owned_account, first_owned_account_request,
    owned_targeted_request, receive_exchange, send_exchange,
    verified_first_owned_account_source, verified_owned_targeted_source)
from portal.targeted_card_delivery import verified_reservation_recipient
from scripts.ltm2_fictional_desktop_store import open_fixture
from scripts.ltm2_fictional_pair_marker import open_pair_marker
from scripts.ltm2_owned_card_fixture import (initialize_owned_card_account, pair_portal_card_store,
    prepare_desktop_card_store, prepare_portal_card_store, seal_portal_card_store,
    stage_owned_role_capsule)
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import paired_fixture_link


@unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires the separate workerd witness")
class OwnedFirstAccountDeliveryTests(unittest.TestCase):
    def test_receive_and_adopt_the_durable_account_and_reserved_card_receipts(self):
        self._exercise(use_private_wiring=False)

    def test_private_modes_use_the_same_durable_receipts(self):
        self._exercise(use_private_wiring=True)

    def test_normal_portal_writer_saves_addressed_card_and_desktop_adopts_receipt(self):
        self._exercise(use_private_wiring=False, normal_targeted=True)

    def test_normal_publisher_opens_map_front_and_returns_with_completed_review(self):
        self._exercise(use_private_wiring=False, normal_targeted=True, normal_review=True)

    def test_normal_reviewed_map_and_s12_cross_the_guarded_journals(self):
        self._exercise(use_private_wiring=False,normal_targeted=True,normal_front=True,normal_review=True)

    def _exercise(self, *, use_private_wiring, normal_targeted=False, normal_review=False, normal_front=False):
        desk, portal, epoch, account, publisher, group, first, second = (str(uuid4()) for _ in range(8))
        with disposable_certificates() as cert, TemporaryDirectory(prefix="ltm-haos-owned-card-") as root, \
                TemporaryDirectory(prefix="ltm-portal-b08-",dir="/tmp") as work, TemporaryDirectory() as witness:
            def der(name):
                return PEM_cert_to_DER_cert(cert[name].read_text(encoding="ascii"))

            dc,pc = der("desktop_cert"),der("portal_cert")
            login_binding = Binding(desk,portal,epoch,sha256(dc).hexdigest(),sha256(pc).hexdigest(),"1.0.0")
            scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                        VersionPointer("desktop",1,"c"*64),binding=login_binding)

            def desktop_sign(challenge,code,binding):
                return sign_pairing_proof(key_file=cert["desktop_key"],challenge_id=challenge,
                    code=code,desktop_id=binding.desktop_id,portal_id=binding.portal_id,
                    epoch_id=binding.epoch_id,desktop_pin=binding.desktop_pin,portal_pin=binding.portal_pin,
                    contract_version=binding.contract_version)

            portal_seed = prepare_portal_card_store(Path(root)/"portal",scope=scope)
            registry,binding,credential = pair_portal_card_store(portal_seed,scope=scope,
                desktop_certificate=dc,portal_certificate=pc,sign_desktop=desktop_sign,
                sign_portal=lambda c,v,b:sign_local_proof(cert["portal_key"],c,v,b))
            initialize_owned_card_account(portal_seed,registry=registry,binding=binding,credential=credential,
                                          scope=scope,read_current_scope=lambda:scope)
            key = os.urandom(32)
            local = Path(root)/"portal-peer"
            local.mkdir(mode=0o700)
            for name,source in (("app.pem","portal_cert"),("app.key","portal_key"),("ca.pem","peer_ca")):
                with (local/name).open("xb") as file:
                    (local/name).chmod(0o600)
                    file.write(cert[source].read_bytes())
            capsule = stage_owned_role_capsule(Path(root)/"portal-capsule",role="portal",local_peer=local,
                scope=scope,credential=credential,streams=(first,second),receipt_key=key,
                marker_token="T"*43,portal_admin_public=registry.admin.public_bytes_raw())
            sealed = Path(root)/"portal-journal"
            guard = seal_portal_card_store(portal_seed,sealed,scope=scope,registry=registry,binding=binding,
                credential=credential,streams=(first,second),receipt_key=key,capsule=capsule)
            for name in (portal_seed.name,".d21-guard.json"):
                with (Path(work)/name).open("xb") as file:
                    (Path(work)/name).chmod(0o600)
                    file.write((sealed/name).read_bytes())
            path = Path(work)/portal_seed.name
            registry = PairingRegistry(path,admin_public_key=registry.admin,deadlines=DeadlineBook())
            desk_slot = Path(root)
            if normal_front:
                desk_slot = desk_slot/"card-journal"
                desk_slot.mkdir(mode=0o700)
            workspace = desk_slot/"workspace"
            _,card,_ = prepare_desktop_card_store(workspace,scope=scope,streams=(first,second),receipt_key=key,
                                                  _test_front=normal_front)
            material = {k:cert[k] for k in ("peer_ca","desktop_cert","desktop_key","portal_cert","portal_key")}
            with paired_fixture_link(binding,credential,**material) as (desktop,tls,client,server), \
                    open_pair_marker(witness,independent_of=(root,work)) as marker:
                scoped = {}

                def trusted_recipient(source,*_):
                    if source is scoped.get("source"):
                        return scoped.get("recipient")

                inbox = SyntheticInbox(path,registry,binding,credential,first,second,witness_key=key,
                    tls=tls,fixture_marker=marker.participant("portal"),trusted_recipient=trusted_recipient)
                self.assertEqual(_read_guard(inbox.guard),guard)
                with closing(open_fixture(workspace,contract_version="2.0.0")) as store:
                    marker.provision(store._desktop_outbox.verify(),_read_guard(inbox.guard))
                    store._desktop_outbox._fixture_marker = marker.participant("desktop")
                    from scripts.ltm2_haos_desktop_sync import _stage_owned_card_mutation

                    local_person, = store.db.execute("SELECT local_publisher_id FROM d20_accounts").fetchone()
                    _stage_owned_card_mutation(store,scope,card=card,person=local_person,targeted=False)
                    start_state = store._desktop_outbox.verify()
                    if use_private_wiring:
                        self._wire_stage(store,inbox,scope,scoped,marker,desktop,client,server,
                                         credential,key,targeted=False)
                        _stage_owned_card_mutation(store,scope,card=card,person=local_person,targeted=True)
                        self._wire_stage(store,inbox,scope,scoped,marker,desktop,client,server,
                                         credential,key,targeted=True)
                        saved = self._wire_return(store,inbox,scope,scoped,marker,desktop,client,server,
                                                  credential,key,card)
                    else:
                        proof = capture_first_owned_account(store,desktop,client,credential,account_scope=scope)
                        request = first_owned_account_request(proof,account_scope=scope,binding=binding,portal_stream=second)
                        prepared = prepare_synthetic_exchange(store,desktop,client,credential,request,witness_key=key)
                        with marker.desktop_offer(start_state):
                            source,event = verified_first_owned_account_source(proof,inbox,account_scope=scope)
                            with ThreadPoolExecutor(max_workers=1) as workpool:
                                received = workpool.submit(receive_exchange,server,inbox,source=source,
                                    authority=b"localhost",first_owned_account=event)
                                try:
                                    response = send_exchange(client,request,authority=b"localhost")
                                except TimeoutError:
                                    received.result(timeout=1)
                                    raise
                                self.assertEqual(received.result(timeout=6),(request,response))
                            receipt = inbox.committed_receipt(request,response,connection=server)
                        accept_synthetic_ack(prepared,response,receipt)
                        self.assertEqual(delivery_high(store.db),1)
                        self.assertTrue(inbox.verify_committed_account_scope(_pack(event),stream_id=first,
                            watermark=1,delivery_commit=receipt["proof"]["ack"]["commit_id"],connection=server))
                        expected = CardOfferCandidate(card,account,publisher,group,store.revision)
                        if normal_front:
                            from unittest.mock import patch
                            with patch("portal.haos_pair_setup.DESKTOP",Path(root)), store.transaction():
                                store._desktop_outbox.stage_reviewed_haos_assignment(store,expected,
                                    expected_revision=1,paper_removed=True,authorization_revision=2)
                        else:
                            with store.transaction():
                                store._desktop_outbox.stage_targeted_assignment(store,expected,expected_revision=1,
                                    paper_removed=True,authorization_revision=2)
                        offer = read_targeted_synthetic_offer(store,desktop,client,credential)
                        snapshot = capture_synthetic_snapshot(store,desktop,client,credential,targeted=offer,
                            owned_card_profile=True,pending_owned_card=True)
                        packed = _pack(snapshot)
                        request = owned_targeted_request(offer,binding=binding,portal_stream=second,snapshot=snapshot)
                        prepared = prepare_targeted_synthetic_exchange(store,desktop,client,credential,
                            request,offer,witness_key=key)
                        if normal_targeted:
                            inbox, response, receipt, marker = self._normal_card_write(
                                inbox, root=Path(root), marker=marker, tls=tls, connection=server,
                                scope=scope, binding=binding, credential=credential, key=key,
                                request=request, offer=offer, snapshot=snapshot, packed=packed, normal_front=normal_front,
                                desktop_link=client, desktop_peers=desktop, store=store)
                            if normal_front:
                                prepared = inbox.desktop_attempt
                            store._desktop_outbox._fixture_marker = marker.participant("desktop")
                        else:
                            with marker.desktop_offer(snapshot["state"]):
                                source,target,grant,authority = verified_owned_targeted_source(
                                    packed,offer,inbox,account_scope=scope,pending_delivery=True)
                                self.assertTrue(inbox.verify_committed_account_scope(_pack(authority),stream_id=first,
                                    watermark=1,delivery_commit=snapshot["directory_delivery_commit"],connection=server))
                                scoped.update(source=source,recipient=verified_reservation_recipient(target,grant=grant,
                                    desktop_id=desk,installation_id=portal,epoch_id=epoch,freshness=source.freshness))
                                with ThreadPoolExecutor(max_workers=1) as workpool:
                                    received = workpool.submit(receive_exchange,server,inbox,source=source,
                                        authority=b"localhost",targeted_offer=offer)
                                    try:
                                        response = send_exchange(client,request,authority=b"localhost")
                                    except TimeoutError:
                                        received.result(timeout=1)
                                        raise
                                    self.assertEqual(received.result(timeout=6),(request,response))
                                receipt = inbox.committed_targeted_receipt(request,response,offer,connection=server)
                                scoped.clear()
                        if normal_front:
                            from assignment_sync import _accept_committed_ack
                            _accept_committed_ack(prepared,response,receipt,recheck=inbox.desktop_recheck)
                        else:
                            accept_synthetic_ack(prepared,response,receipt)
                        self.assertEqual(delivery_high(store.db),4)
                        if normal_review:
                            marker, poll_result = self._normal_card_actions(
                                store,inbox,scope,marker,desktop,client,server,tls,credential,key,
                                receipt["proof"]["ack"]["commit_id"],card=card,normal_front=normal_front)
                if normal_review:
                    from desktop_inbox import adopt_portal_poll, prepare_portal_poll

                    request, raw, receipt, ack, snapshot = poll_result
                    with closing(open_fixture(workspace, contract_version="2.0.0",
                                               fixture_marker=marker.participant("desktop"))) as reopened:
                        self.assertEqual(reopened._desktop_outbox.verify(), snapshot)
                        self.assertIsNone(reopened.active_loan(card))
                        if not normal_front:
                            with paired_fixture_link(binding, credential, **material) as (peers, _, client, _):
                                poll = prepare_portal_poll(reopened,peers,client,credential,request,witness_key=key)
                                self.assertEqual(adopt_portal_poll(poll,raw,receipt),ack)
                        self.assertEqual(reopened._desktop_outbox.verify(),snapshot)
                        self.assertEqual(reopened.db.execute(
                            "SELECT count(DISTINCT local_loan_id),count(completion_id) FROM d23_inbox"
                        ).fetchone()[:],(1,1))
                with closing(open_fixture(workspace,contract_version="2.0.0",
                                          fixture_marker=marker.participant("desktop"))) as reopened:
                    self.assertEqual(delivery_high(reopened.db),4)
                    if use_private_wiring:
                        from scripts.ltm2_haos_desktop_sync import _verified_local_return

                        self.assertEqual(_verified_local_return(reopened,card,scope),saved)
                with inbox._db() as db:
                    self.assertEqual(db.execute("SELECT account_id,publisher_id,auth_revision,enabled FROM accounts")
                                     .fetchall(),[(account,publisher,2,1)])
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM b12_credentials").fetchone()[0],0)
                    self.assertEqual(_read_guard(inbox.guard)["state"]["watermark"],4)
                    self.assertEqual(db.execute("""SELECT account_id,publisher_id,group_id,authorization_revision
                        FROM c64_reservation_recipients""").fetchall(),[(account,publisher,group,2)])


    def _normal_card_write(self, inbox, *, root, marker, tls, connection, scope, binding,
                           credential, key, request, offer, snapshot, packed, normal_front,
                           desktop_link, desktop_peers, store):
        from contextlib import ExitStack, contextmanager
        from time import monotonic
        from types import SimpleNamespace
        from unittest.mock import patch
        from portal import haos_pair_setup
        from portal.access_policy import AccessDenied
        from portal.beta_data_version import BetaDataVersion
        from portal.haos_card_provision import _slot_metadata, _write_slot
        from portal.haos_targeted_intake import accept_addressed_card, receive_reviewed_card
        from scripts.ltm2_fictional_pair_marker import PairMarker, _negotiate_pointers

        deployment = root / "normal-portal"
        deployment.mkdir(mode=0o700)
        journal = deployment / "card-journal"
        journal.mkdir(mode=0o700)
        # The test seeds an already witnessed prior D66 approval. The normal
        # application admission below does not create or adopt this prefix.
        for file in (inbox.path, inbox.guard):
            target = journal / file.name
            target.write_bytes(file.read_bytes())
            target.chmod(0o600)
        registry = PairingRegistry(journal / inbox.path.name, admin_public_key=inbox.registry.admin)
        _write_slot(journal, _slot_metadata("portal", binding, inbox.desktop_stream, inbox.portal_stream, key))
        proof_input = SimpleNamespace(binding=binding, registry=registry, credential_id=credential,
            desktop_stream=inbox.desktop_stream, portal_stream=inbox.portal_stream,
            _synthetic_ib_enabled=False, _haos_fictional_slot=False, _trusted_recipient=lambda *_: None)
        if not normal_front:
            source, _, _, _ = verified_owned_targeted_source(packed, offer, proof_input,
                                                            account_scope=scope, pending_delivery=True)
        client = BetaDataVersion("https://ltm-beta-cards-version.test", "portal", "p"*43, channel="cards")
        normal_marker = PairMarker(client, writer_role="portal")
        attempted = recheck = None
        with ExitStack() as context:
            context.enter_context(patch.object(BetaDataVersion,"__call__",lambda _,packet:marker._send(packet)))
            context.enter_context(patch.object(haos_pair_setup,"PORTAL",deployment))
            if normal_front:
                from portal.haos_deployment import HAOSDeployment, BETA_ORIGIN
                from portal.haos_pair_setup import _save
                HAOSDeployment(binding.desktop_id,"portal",BETA_ORIGIN,client.origin).write_new(deployment)
                _save(deployment/"beta-card-data-version.json",
                      _pack({"role":"portal","origin":client.origin,"token":"p"*43}))
            else:
                context.enter_context(patch("portal.haos_targeted_intake._negotiate_portal_card_journal",
                                            return_value=(normal_marker,2)))
                normal_marker.resume_observed_pointers(marker._pair)
            args = dict(registry=registry,binding=binding,credential_id=credential,tls=tls,
                        connection=connection,witness_key=key,witnessed_card_revision=2,deadline=monotonic()+5)
            if normal_front:
                from base64 import b64decode
                from dataclasses import replace
                from portal.haos_targeted_reservation import decode_targeted_offer
                _, batch = decode_targeted_offer(offer)
                detail = batch["events"][1]["payload"]["card"]
                self.assertEqual(detail["base"]["boundary_simplified"][0][0],[9.75,55.55])
                self.assertNotIn(b"PRIVATE-NOTES",b64decode(detail["s12_front"]["content_b64"]))
                self.assertNotIn(b"PRIVATE-NOTES",packed)
                with self.assertRaises(AccessDenied):
                    receive_reviewed_card(request,offer,packed,read_live_scope=lambda:replace(scope,enabled=False),**args)
                from distrikt.app.haos_reviewed_card_sender import _exchange_reviewed_card
                from portal.haos_card_delivery_transport import _receive_reviewed_card_frames
                from portal.haos_card_journal import _negotiate_portal_card_journal
                from portal.haos_card_startup import _REVIEWED_CARD, _REQUEST
                from portal.haos_peer_transport import _read
                card_channel = BetaDataVersion(client.origin,"desktop","d"*43,channel="cards")
                comparisons = []

                def authorize():
                    desktop_peers.authorize_transport(desktop_link,credential)
                    return binding

                def compare():
                    observed = _negotiate_pointers(card_channel,desktop_link,authorize=authorize,
                        local_journal=store._desktop_outbox.verify,deadline=args["deadline"])
                    comparisons.append(observed)
                    return observed

                def receive():
                    deadline = args["deadline"]
                    self.assertEqual(_read(connection,len(_REQUEST),deadline),_REVIEWED_CARD)
                    _negotiate_portal_card_journal(connection,registry=registry,binding=binding,
                        credential_id=credential,tls=tls,deadline=deadline)
                    return _receive_reviewed_card_frames(connection,pin_scope=test_scope,
                        **{k:v for k,v in args.items() if k not in ("connection","witnessed_card_revision")})

                @contextmanager
                def test_scope(target):
                    self.assertEqual(target.account_id,scope.account_id)
                    yield SimpleNamespace(current=lambda:scope,before_receipt=lambda:None)

                with ThreadPoolExecutor(max_workers=1) as pool:
                    incoming = pool.submit(receive)
                    try:
                        desktop_link.sendall(_REVIEWED_CARD)
                        compare()
                        attempted,response,receipt,recheck = _exchange_reviewed_card(store,peers=desktop_peers,
                            connection=desktop_link,credential_id=credential,authorize=authorize,
                            compare_versions=compare,witness_key=key,deadline=args["deadline"])
                    except BaseException:
                        incoming.result(timeout=2)
                        raise
                    incoming.result(timeout=2)
                self.assertEqual(len(comparisons),3)
                self.assertGreater(comparisons[2]._pair["portal"]["revision"],
                                   comparisons[1]._pair["portal"]["revision"])
            else:
                args.update(source=source,desktop_state=snapshot["state"])
                with self.assertRaises(AccessDenied):
                    from dataclasses import replace
                    accept_addressed_card(request,offer,read_live_scope=lambda:replace(scope,enabled=False),**args)
                response, receipt = accept_addressed_card(request,offer,read_live_scope=lambda:scope,**args)
        from contextlib import closing, contextmanager
        import sqlite3

        @contextmanager
        def readback():
            with closing(sqlite3.connect(registry.path.as_uri()+"?mode=ro",uri=True)) as db:
                yield db

        # After Portal's write, Desktop must compare the new exact version pair
        # rather than try to apply its receipt on the stale pre-delivery view.
        desktop_marker = PairMarker(marker._send, writer_role="desktop")
        desktop_marker.resume_observed_pointers(comparisons[-1]._pair if normal_front else normal_marker._pair)
        return SimpleNamespace(_db=readback, guard=journal / inbox.guard.name, binding=binding, registry=registry,
                               first=inbox.desktop_stream, second=inbox.portal_stream, desktop_attempt=attempted,
                               desktop_recheck=recheck), response, receipt, desktop_marker


    def _normal_card_actions(self, store, view, scope, marker, desktop, client, server, tls,
                             credential, key, delivered_commit, *, card, normal_front=False):
        from datetime import datetime, timezone
        from time import monotonic
        from types import SimpleNamespace
        from unittest.mock import patch
        from distrikt.app.assignment_sync import read_acknowledged_owned_card_fixture
        from portal import haos_pair_setup
        from portal.access_policy import AccessDenied, Session
        from portal.beta_data_version import BetaDataVersion
        from portal.content_transport import VerifiedEnvelope
        from dataclasses import replace
        from desktop_inbox import adopt_portal_poll, prepare_portal_poll
        from portal.haos_targeted_intake import poll_addressed_card_return, use_addressed_card
        from scripts.ltm2_v2_peer_process_probe import _message
        from scripts.ltm2_fictional_pair_marker import PairMarker

        offer = read_acknowledged_owned_card_fixture(store,desktop,client,credential)
        snapshot = capture_synthetic_snapshot(store,desktop,client,credential,targeted=offer,owned_card_profile=True)
        binding, registry = view.binding, view.registry
        evidence_view = SimpleNamespace(binding=binding,registry=registry,credential_id=credential,
            desktop_stream=view.first,portal_stream=view.second,_haos_fictional_slot=True,
            _synthetic_ib_enabled=False,_trusted_recipient=lambda *_:None)
        session = Session(scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,2,"authenticated")
        channel = BetaDataVersion("https://ltm-beta-cards-version.test", "portal", "p"*43, channel="cards")
        normal_marker = PairMarker(channel, writer_role="portal")
        with (patch.object(BetaDataVersion,"__call__",lambda _,packet:marker._send(packet)),
              patch.object(haos_pair_setup,"PORTAL",registry.path.parent.parent),
              patch("portal.haos_reviewed_browser_read._negotiate_portal_card_journal",return_value=(normal_marker,2)),
              patch("portal.haos_targeted_intake._negotiate_portal_card_journal",return_value=(normal_marker,2))):
            normal_marker.resume_observed_pointers(marker._pair)
            for name in ("cards.claim","cards.detail","cards.s12","loans.return"):
                if normal_front:
                    from portal.haos_card_provision import read_card_slot
                    from portal.haos_card_source import ReviewedCardSource
                    from portal.haos_targeted_reservation import decode_targeted_offer

                    target,_ = decode_targeted_offer(offer)
                    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
                    source = ReviewedCardSource.from_offer(_pack(snapshot),offer,registry=registry,binding=binding,
                        credential_id=credential,slot=slot,scope=scope,witnessed_revision=session.auth_revision)
                else:
                    source,target,_,_ = verified_owned_targeted_source(
                        _pack(snapshot),offer,evidence_view,account_scope=scope)
                body = {k:getattr(target,k) for k in ("card_id","generation","card_revision","projection_revision")}
                if name == "cards.claim":
                    body["idempotency_key"] = str(uuid4())
                else:
                    body.update({k:loan[k] for k in ("loan_id","loan_revision","cycle_revision")})
                    body["auth_revision"] = session.auth_revision
                if name == "loans.return":
                    body.update(idempotency_key=str(uuid4()),complete=True)
                payload = _pack(body)
                original = VerifiedEnvelope(name,payload,sha256(payload).hexdigest(),
                    *(str(uuid4()) for _ in range(5)), binding.portal_id,binding.epoch_id,
                    str(uuid4()),session.auth_revision,"https://betaportal.localterritorymanager.com",
                    *(str(uuid4()) for _ in range(3)),int(datetime.now(timezone.utc).timestamp()),
                    int(source.check().timestamp()),"a"*64,"2.0.0")
                args = dict(registry=registry,binding=binding,credential_id=credential,tls=tls,connection=server,
                    witness_key=key,source=source,desktop_state=snapshot["state"],delivered_account=delivered_commit,
                    read_live_scope=lambda:scope,session=session,envelope=original,deadline=monotonic()+3)
                # Reauthorization is explicit and happens before any read or write.
                if name == "cards.detail":
                    with self.assertRaises(AccessDenied):
                        use_addressed_card(offer,reauthorize_browser=lambda *_:None,**args)
                if normal_front and name in ("cards.claim","cards.detail","cards.s12"):
                    from portal.haos_reviewed_browser_read import open_reviewed_browser_read

                    login = replace(session,auth_revision=scope.revision)
                    browser = open_reviewed_browser_read(_pack(snapshot),offer,registry=registry,binding=binding,
                        credential_id=credential,tls=tls,connection=server,witness_key=key,
                        read_live_scope=lambda:scope,deadline=monotonic()+3)
                    chosen = "cards.available" if name == "cards.claim" else name
                    body_read = b"{}" if name == "cards.claim" else _pack(dict(body,auth_revision=scope.revision))
                    read_intent = replace(original,operation=chosen,body=body_read,
                        payload_sha256=sha256(body_read).hexdigest(),contract_version="1.0.0",
                        auth_revision=scope.revision)
                    with self.assertRaises(AccessDenied):
                        browser.browser_read(replace(login,account_id=str(uuid4())),read_intent)
                    from portal.haos_reviewed_browser_lease import HAOSReviewedBrowserLease

                    lease = HAOSReviewedBrowserLease()
                    limit = monotonic()+2

                    def read_through_lease():
                        with lease.provide(scope,limit) as admitted:
                            result = admitted.browser_read(login,read_intent)
                            self.assertTrue(result.final_check())
                            return result

                    with ThreadPoolExecutor(max_workers=1) as jobs:
                        pending = jobs.submit(read_through_lease)
                        with lease.claim(limit) as claim:
                            observed,serve,_ = claim
                            self.assertEqual(observed(),scope)
                            serve(browser)
                        read = pending.result(timeout=2)
                    if chosen == "cards.available":
                        self.assertEqual(read.result["cards"][0]["card_id"],target.card_id)
                    elif chosen == "cards.detail":
                        self.assertTrue(read.result["boundary_simplified"])
                        self.assertEqual(read.result["addresses"],[])
                    else:
                        self.assertTrue(read.result["s12_front"]["content_b64"])

                if normal_front and name in ("cards.claim","loans.return"):
                    from portal.haos_reviewed_browser_read import open_reviewed_browser_read

                    login = replace(session,auth_revision=scope.revision)
                    intent_body = _pack(dict(body,auth_revision=scope.revision)) if name=="loans.return" else payload
                    browser_intent = replace(original,body=intent_body,payload_sha256=sha256(intent_body).hexdigest(),
                                             contract_version="1.0.0",auth_revision=scope.revision)
                    browser = open_reviewed_browser_read(_pack(snapshot),offer,registry=registry,binding=binding,
                        credential_id=credential,tls=tls,connection=server,witness_key=key,
                        read_live_scope=lambda:scope,deadline=monotonic()+3)
                    with self.assertRaises(AccessDenied):
                        browser._apply_committed_browser_action(login,browser_intent,reauthorize=lambda:None)
                    with self.assertRaises(AccessDenied):
                        browser._apply_committed_browser_action(login,replace(browser_intent,payload_sha256="b"*64),
                                                                  reauthorize=source.check)
                    result = browser._apply_committed_browser_action(login,browser_intent,reauthorize=source.check)
                    self.assertEqual(browser._apply_committed_browser_action(login,browser_intent,
                                                                               reauthorize=source.check),result)
                    self.assertEqual(browser_intent.contract_version,"1.0.0")
                    self.assertEqual(browser_intent.body,intent_body)
                else:
                    result = use_addressed_card(offer,reauthorize_browser=lambda *_:source.check(),**args)
                if name == "cards.claim":
                    loan = result
                elif name == "cards.detail":
                    self.assertTrue(result["boundary_simplified"])
                elif name == "cards.s12":
                    self.assertTrue(result["s12_front"]["content_b64"])
                else:
                    self.assertTrue(result["closed"])
            body = {"receive_after":{"stream_id":view.second,"sequence":0},"max_events":2}
            message = _message(binding, snapshot, view.second)
            request = _pack(dict(message, endpoint="/v1/sync/exchange", body=body,
                                 payload_sha256=sha256(_pack(body)).hexdigest()))
            poll = prepare_portal_poll(store,desktop,client,credential,request,witness_key=key)
            kwargs = {k:v for k,v in args.items() if k not in ("session","envelope","deadline")}
            kwargs["witnessed_card_revision"] = session.auth_revision
            with self.assertRaises(AccessDenied):
                poll_addressed_card_return(request,offer,**dict(kwargs,
                    read_live_scope=lambda:replace(scope,enabled=False),deadline=monotonic()+3))
            if normal_front:
                from distrikt.app.haos_reviewed_card_return import _exchange_return
                from portal.haos_card_delivery_transport import _receive_reviewed_card_frames
                from portal.haos_card_journal import _negotiate_portal_card_journal
                from portal.haos_card_startup import _REVIEWED_RETURN, _REQUEST
                from portal.haos_peer_transport import _read
                from scripts.ltm2_fictional_pair_marker import _negotiate_pointers
                from contextlib import contextmanager

                rounds = []
                desktop_channel = BetaDataVersion(channel.origin,"desktop","d"*43,channel="cards")

                def authorize():
                    desktop.authorize_transport(client,credential)
                    return binding

                def compare(deadline):
                    m = _negotiate_pointers(desktop_channel,client,authorize=authorize,
                        local_journal=store._desktop_outbox.verify,deadline=deadline)
                    store._desktop_outbox._fixture_marker = m.participant("desktop")
                    rounds.append(m)
                    return m

                @contextmanager
                def matched(selected):
                    self.assertEqual(selected.account_id,scope.account_id)
                    yield SimpleNamespace(current=lambda:scope,before_receipt=lambda:None)

                def receive(deadline):
                    self.assertEqual(_read(server,len(_REQUEST),deadline),_REVIEWED_RETURN)
                    _negotiate_portal_card_journal(server,registry=registry,binding=binding,
                        credential_id=credential,tls=tls,deadline=deadline)
                    _receive_reviewed_card_frames(server,registry=registry,binding=binding,
                        credential_id=credential,tls=tls,witness_key=key,deadline=deadline,
                        pin_scope=matched,terminal_return=True)

                def exchange(pool):
                    deadline = monotonic()+5
                    worker = pool.submit(receive,deadline)
                    try:
                        client.sendall(_REVIEWED_RETURN)
                        compare(deadline)
                        return _exchange_return(store,peers=desktop,connection=client,credential_id=credential,
                            authorize=authorize,compare_versions=lambda:compare(deadline),
                            witness_key=key,deadline=deadline)
                    finally:
                        worker.result(timeout=5)

                with (patch("portal.haos_targeted_intake._negotiate_portal_card_journal",
                            new=_negotiate_portal_card_journal),ThreadPoolExecutor(max_workers=1) as pool):
                    ack = exchange(pool)
                    saved = store._desktop_outbox.verify()
                    self.assertEqual(exchange(pool),ack)
                    self.assertEqual(store._desktop_outbox.verify(),saved)
                raw = receipt = None
                desktop_marker = PairMarker(marker._send,writer_role="desktop")
                desktop_marker.resume_observed_pointers(rounds[-1]._pair)
                store._desktop_outbox._fixture_marker = desktop_marker.participant("desktop")
            else:
                raw, receipt = poll_addressed_card_return(request,offer,**kwargs,deadline=monotonic()+3)
                # Lose the first response before Desktop adoption. The exact retry
                # recovers the original guarded result without another Portal write.
                self.assertEqual(poll_addressed_card_return(request,offer,**kwargs,deadline=monotonic()+3),
                                 (raw,receipt))
        with view._db() as db:
            returned = [_pack(json.loads(raw)) for (raw,) in db.execute(
                "SELECT envelope FROM c64_outbox ORDER BY event_id")]
            completed = [json.loads(raw)["payload"] for raw in returned
                         if json.loads(raw)["event_type"] == "digital.return"]
            self.assertEqual(len(completed),1)
            self.assertIs(completed[0]["complete"],True)
            self.assertTrue(completed[0]["completion_date"])
        if not normal_front:
            desktop_marker = PairMarker(marker._send, writer_role="desktop")
            desktop_marker.resume_observed_pointers(normal_marker._pair)
            store._desktop_outbox._fixture_marker = desktop_marker.participant("desktop")
            ack = adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(ack["contiguous_sequence"],2)
        self.assertIsNone(store.active_loan(card))
        rows = store.db.execute("SELECT local_loan_id,completion_id FROM d23_inbox ORDER BY sequence").fetchall()
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0][0],rows[1][0])
        self.assertEqual(rows[1][1],completed[0]["completion_id"])
        self.assertEqual(tuple(store.db.execute(
            "SELECT ownership FROM d20_cards WHERE local_id=?",(card,)).fetchone()),("reserved",))
        return desktop_marker, (request, raw, receipt, ack, store._desktop_outbox.verify())

    def _wire_stage(self, store, inbox, account, scoped, marker, desktop, client, server,
                    credential, key, *, targeted):
        # The local harness supplies only network placement and its already
        # negotiated independent marker. Both peers still run the real wire,
        # exact request/receipt validation and deterministic journal writes.
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        from scripts import ltm2_haos_desktop_sync as tx, ltm2_haos_paired_receiver as rx
        from scripts import ltm2_haos_peer_bridge as bridge

        def run():
            self.assertEqual(server.recv(1),b"T" if targeted else b"U")
            def lookup(account_id):
                self.assertEqual(account_id,account.account_id)
                return account
            rx._owned_delivery(inbox,server,scoped,targeted=targeted,read_current_scope=lookup)

        with (patch.dict(os.environ,{"LTM_PRIVATE_PAIR_CANDIDATE":"1"}),
              patch("portal.haos_deployment.isolated_owned_login_image",return_value=True),
              patch.object(tx.BetaDataVersion,"from_haos_file",
                           return_value=SimpleNamespace(origin="https://ltm-beta-cards-version.test")),
              patch.object(inbox,"_haos_fictional_slot",True),
              patch.object(bridge,"_HAOS_OWNED_CARD_DESKTOP",store.root),
              patch.object(bridge,"_metadata",return_value=(inbox.binding,credential)),
              patch.object(tx,"desktop_app_tls",return_value=nullcontext((desktop,client,credential))),
              patch.object(tx,"_desktop_marker_round",return_value=marker),
              patch.object(rx,"_portal_marker_round",return_value=marker),
              ThreadPoolExecutor(max_workers=1) as work):
            receiver = work.submit(run)
            try:
                tx.deliver_owned_card_stage(store,capsule=Path("/fixture"),receipt_key=key,
                                            read_current_scope=lambda:account,targeted=targeted)
            except TimeoutError:
                receiver.result(timeout=1)
                raise
            receiver.result(timeout=6)
        self.assertEqual(delivery_high(store.db),4 if targeted else 1)
        self.assertEqual(scoped,{})

    def _wire_return(self, store, inbox, account, scoped, marker, desktop, client, server, credential, key, card):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        from portal.access_policy import Session
        from portal.paired_beta_local_action import PairedBetaLocalAction
        from distrikt.app.assignment_sync import read_acknowledged_owned_card_fixture
        from scripts import ltm2_haos_desktop_sync as tx, ltm2_haos_paired_receiver as rx
        from scripts import ltm2_haos_peer_bridge as bridge

        offer = read_acknowledged_owned_card_fixture(store,desktop,client,credential)
        snapshot = capture_synthetic_snapshot(store,desktop,client,credential,targeted=offer,owned_card_profile=True)
        session = Session(account.account_id,account.publisher_id,account.installation_id,account.epoch_id,2,"authenticated")
        with (patch.dict(os.environ,{"LTM_PRIVATE_PAIR_CANDIDATE":"1"}),
              patch("portal.haos_deployment.isolated_owned_cards_image",return_value=True),
              patch("portal.haos_deployment.isolated_owned_login_image",return_value=True),
              patch.object(inbox,"_haos_fictional_slot",True),
              patch.object(bridge,"_HAOS_OWNED_CARD_DESKTOP",store.root),
              patch.object(bridge,"_metadata",return_value=(inbox.binding,credential)),
              patch.object(bridge,"desktop_app_tls",return_value=nullcontext((desktop,client,credential))),
              patch.object(bridge,"_desktop_marker_round",return_value=marker),
              patch.object(rx,"_portal_marker_round",return_value=marker)):
            for operation in ("claim","return"):
                source,target,grant,_ = verified_owned_targeted_source(_pack(snapshot),offer,inbox,account_scope=account)
                with marker.desktop_offer(source.snapshot["state"]):
                    scoped.update(source=source,recipient=verified_reservation_recipient(target,grant=grant,
                        desktop_id=inbox.binding.desktop_id,installation_id=inbox.binding.portal_id,
                        epoch_id=inbox.binding.epoch_id,freshness=source.freshness))
                    data = {k:getattr(target,k) for k in ("card_id","card_revision","projection_revision","generation")}
                    data["idempotency_key"] = str(uuid4())
                    if operation == "return":
                        data.update({k:result[k] for k in ("loan_id","loan_revision","cycle_revision")})
                        data.update(auth_revision=1,complete=False)
                    wire = _pack(data)
                    original = SimpleNamespace(operation="cards.claim" if operation == "claim" else "loans.return",
                        body=wire,request_id=str(uuid4()),operation_id=str(uuid4()),payload_sha256=sha256(wire).hexdigest(),
                        auth_revision=1)
                    action = PairedBetaLocalAction(original,session,inbox.binding.identity()[:3],inbox.portal_stream,
                        int(source.check().timestamp()),source.check,owned_login_revision=1)
                    result = inbox.owned_card_action(operation,connection=server,source=source,session=session,
                                                    evidence=action,group=account.group_id)
                    scoped.clear()
            self.assertTrue(result["closed"])

            def run():
                self.assertEqual(server.recv(1),b"R")
                rx._owned_return(inbox,server,scoped,read_current_scope=lambda user:account if user == account.account_id else None)

            with ThreadPoolExecutor(max_workers=1) as work:
                receiver = work.submit(run)
                try:
                    receipt = bridge.desktop_return_poll(store.root,marker=None,receipt_key=key,
                        give_offer=None,read_receipt=None,channel=True,negotiated_version=True,owned_store=store,
                        targeted=True,owned_card_profile=True)
                except (TimeoutError, PermissionError):
                    if receiver.done():
                        receiver.result()
                    raise
                receiver.result(timeout=6)
        saved = tx._verified_local_return(store,card,account)
        self.assertEqual((receipt["contiguous_sequence"],receipt["commit_id"]),(2,saved["commit_id"]))
        return saved
