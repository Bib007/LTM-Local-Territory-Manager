"""D21 genuine D19 TLS, committed D20 witness, and synthetic Portal inbox.

The out-of-band witness exists ONLY in tests. It cannot provide G41 proof
or activate the shipped D19 listener. No real data or network inside a TX.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import replace
import copy
import json
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from pathlib import Path
import socket
import ssl
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import test_portal_d19_desktop as d19
import test_portal_d20_desktop as d20
from scripts.ltm2_fictional_sync_witness import CommittedSource
from desktop_inbox import (prepare_portal_poll, adopt_portal_poll, OutboxQuarantined,
                           reject_ib_note, decide_ib_case, pending_ib_reviews)
from desktop_directory import publish as publish_directory
from profile_accounts import ProfileAccounts
import desktop_outbox as d20_guard
from distrikt.app.assignment_sync import (read_synthetic_batch,
                                           prepare_synthetic_exchange, accept_synthetic_ack)
from portal.access_policy import AccessDenied, AccessPolicy, Session
from portal.account_administration import AccountAdministration, AccountCommand, EmergencyStopCommand
from portal.assignment_inbox import SyntheticInbox, _read_guard
from portal.card_assignments import CardAssignments, DesktopEvidence, _load, _pack
from portal.card_delivery import ProtectedCardDelivery
from portal.ib import IBChanges
from portal.s12_pdf import static_pdf
from portal.content_transport import VerifiedEnvelope
from portal.fixtures import fixture_id, generate
from portal.peer_pairing import Quarantined
from portal.peer_tls import BoundPortalTLS, server_context
from portal.reservations import Reservations
from portal.storage import initialize_fresh, _migrate
from portal.sync_identity import journal_peer


def uid():
    return str(uuid4())


def digest(value):
    return hashlib.sha256(_pack(value)).hexdigest()


_GROUP_DRAIN_TESTS = frozenset(("test_d66_targeted_desktop_joint_group_drain_current_role_journals",
                                "test_d66_targeted_desktop_group_transfer_code_from_reviewed_capture_mail",
                                "test_d66_targeted_desktop_reviewed_mail_replaces_only_an_expired_unused_transfer_code"))


class DurableAssignmentTests(d19.DesktopBindingTests):
    def setUp(self):
        ordinary_group_labels = self._testMethodName == "test_d66_targeted_desktop_group_transfer_code_from_reviewed_capture_mail"
        self.transfer_source_label = "Nord 1" if ordinary_group_labels else "TEST-NORD"
        self.transfer_target_label = "Syd 2 - Øst" if ordinary_group_labels else "TEST-SYD"
        lifecycle = self._testMethodName.startswith(("test_d24_", "test_d66_"))
        self.ib_enabled = self._testMethodName.startswith(("test_d66_c65_", "test_d66_targeted_desktop", "test_d66_paired_v2_passkey_and_card_"))
        ib_updates = self._testMethodName.startswith(
            ("test_d66_c65_r2_", "test_d66_paired_v2_passkey_and_card_synthetic_ib_"))
        self.desktop_invite_fixture = self._testMethodName.startswith(
            ("test_d66_paired_v2_passkey_and_card_desktop_",
             "test_d66_paired_v2_passkey_and_card_synthetic_ib_loopback_"))
        self.directory_enabled = self.desktop_invite_fixture or self._testMethodName.startswith("test_d66_directory_")
        self.CONTRACT_VERSION = "2.0.0" if lifecycle or self._testMethodName.startswith("test_d23_v2_") else "1.0.0"
        if self._testMethodName == "test_d23_v2_service_year_split_return_delayed_sync":
            instant = datetime(date.today().year-1,8,31,21,59,50,tzinfo=timezone.utc)
            self.fixture_now = int(instant.timestamp())
            self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
            self.pins = d19.fixture.material(self.folder,valid_from=instant-timedelta(days=1))
        super().setUp()
        self.credential = self.pair()
        self.dstream,self.pstream = uid(),uid()
        self.witness_key = secrets.token_bytes(32)
        self.listener = self.enterContext(socket.socket(socket.AF_INET,socket.SOCK_STREAM))
        self.listener.bind(("127.0.0.1",0))
        self.listener.listen(1)
        self.listener.settimeout(5)
        local = self.local_binding(self.credential,self.listener.getsockname()[1])
        self.desktop.provision(local,**self.signed_local("pair",local))
        self.tls = self.acceptor("portal")
        self.connect_desktop()
        self.accounts = [(fixture_id("account",i),fixture_id("publisher",i)) for i in (1,2)]
        with closing(sqlite3.connect(self.path,isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            admin = AccountAdministration(db,verify_desktop=lambda c,i,e: (
                (i,e) == (self.binding.portal_id,self.binding.epoch_id) and (c.account_id,c.publisher_id) in self.accounts))
            if self._testMethodName in _GROUP_DRAIN_TESTS:
                self.transfer_target_group_id=uid()
                db.execute("INSERT INTO groups VALUES (?,?)",(self.transfer_target_group_id,self.transfer_target_label))
            for account,publisher in self.accounts:
                group = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()[0]
                admin.apply(AccountCommand("create",account,publisher,0,1))
                admin.apply(AccountCommand("snapshot",account,publisher,1,1,role="publisher",group_id=group,enabled=True))
            db.commit()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="d21-desktop-")))/"data"
        fixture = d20.suite_module
        store = fixture.Store(self.root)
        try:
            self.digital = store.mutate("card.save",{"number":"D21-D","name":"TEST-D21-DIGITAL",
                                                      "temporary":True,"kind":"By"})["id"]
            self.physical = store.mutate("card.save",{"number":"D21-P","name":"TEST-D21-PHYSICAL",
                                                       "temporary":True,"kind":"By"})["id"]
            person = {"name":"TEST-D21-PUBLISHER"}
            directory_groups, publisher_ids, directory_accounts = (), {}, {}
            if self.directory_enabled:
                fixture_data = generate("small")
                directory_groups = [(group["group_id"],group["label"],120) for group in fixture_data["groups"]]
                groups = {group[0]:group[1] for group in directory_groups}
                person.update(group=directory_groups[0][1],contact_phone="+4512345678")
                if not (self.desktop_invite_fixture or self._testMethodName.startswith("test_d66_directory_invitation_")):
                    person["group_role"] = "assistant"
                for publisher in fixture_data["publishers"][1:]:
                    values = dict(name=publisher["label"],group=groups[publisher["group_id"]])
                    if publisher["publisher_id"] == self.accounts[1][1]:
                        values["group_role"] = "overseer"
                    person_id = store.mutate("publisher.save",values)["id"]
                    publisher_ids[person_id] = publisher["publisher_id"]
                    if "group_role" in values:
                        directory_accounts[person_id] = (publisher["publisher_id"],self.accounts[1][0])
            if self._testMethodName in _GROUP_DRAIN_TESTS:
                with closing(sqlite3.connect(self.path)) as db:
                    old,=db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(self.accounts[0][1],)).fetchone()
                directory_groups = [(old,self.transfer_source_label,120),(self.transfer_target_group_id,self.transfer_target_label,120)]
                person.update(group=self.transfer_source_label)
            self.publisher = store.mutate("publisher.save",person)["id"]
            store.mutate("loan.issue",{"card_id":self.physical,"publisher_id":self.publisher,
                                       "date":date.today().isoformat(),"initial":True})
            account,publisher = self.accounts[0]
            self.ib_address = uid() if ib_updates else None
            guarded_cards = [(self.digital,"desktop"),(self.physical,"desktop")]
            self.digital_cards = [self.digital]
            extra_cards = {"test_d24_r1_three_returns_shared_ack_lost_reply_and_restart":(2,3),
                           "test_d66_targeted_desktop_second_witnessed_span":(2,)}
            if self._testMethodName in extra_cards:
                for number in extra_cards[self._testMethodName]:
                    local = store.mutate("card.save",dict(number="D21-D"+str(number),
                        name="TEST-D21-DIGITAL-"+str(number),temporary=True,kind="By"))["id"]
                    self.digital_cards.append(local)
                    guarded_cards.append((local,"desktop"))
            fixture.provision(store,guarded_cards,
                identity=(*self.binding.identity()[:3],self.dstream),
                account_mappings={self.publisher:(publisher,account)} | directory_accounts,
                delivery=(self.pstream,hashlib.sha256(self.witness_key).hexdigest()),
                inbound=lifecycle or self._testMethodName.startswith('test_d23_'),
                contract_version=self.CONTRACT_VERSION,reconciliation=lifecycle,
                targeted=self._testMethodName.startswith("test_d66_targeted_desktop"),
                ib_front=static_pdf(b"BT /F1 14 Tf 30 40 Td (TEST-D66) Tj ET\n") if self.ib_enabled else None,
                directory_groups=directory_groups,publisher_ids=publisher_ids,
                ib_addresses=[(self.digital,self.ib_address,1,"TEST-D66 Address 1")] if ib_updates else (),
                ib_entries=[(self.digital,self.ib_address,date.today().isoformat())]
                if self._testMethodName.startswith("test_d66_paired_v2_passkey_and_card_synthetic_ib_") else ())
        finally:
            store.close()
        self.store = fixture.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)
        self.addCleanup(lambda:self.store.close())
        self.inbox = self.new_inbox()
        self.inbox.provision()

    def acceptor(self, name):
        return BoundPortalTLS(ca_file=self.folder/"ca.pem",cert_file=self.folder/(name+".pem"),
                              key_file=self.folder/(name+".key"))

    def connect_desktop(self):
        def accept():
            raw,_ = self.listener.accept()
            raw.settimeout(5)
            try:
                return self.tls.wrap(raw,binding=self.binding,credential_id=self.credential)
            except BaseException:
                raw.close()
                raise

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(accept)
            self.client = self.enterContext(self.local_connect(self.credential))
            self.server = self.enterContext(future.result(timeout=5))
        self.client.settimeout(5)

    def new_inbox(self, *, binding=None, credential=None, tls=None):
        return SyntheticInbox(self.path,self.registry,binding or self.binding,credential or self.credential,
                              self.dstream,self.pstream,witness_key=self.witness_key,tls=tls or self.tls,
                              synthetic_ib_enabled=self.ib_enabled)

    def extra_socket(self, *, acceptor=None, binding=None, credential=None, client_name="desktop",
                     context=None, return_pair=False):
        raw_client,raw_server = socket.socketpair()
        self.addCleanup(raw_client.close)
        self.addCleanup(raw_server.close)
        raw_client.settimeout(5)
        raw_server.settimeout(5)
        client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client_context.check_hostname = False
        client_context.minimum_version = ssl.TLSVersion.TLSv1_3
        client_context.load_verify_locations(cafile=str(self.folder/"ca.pem"))
        client_context.load_cert_chain(str(self.folder/(client_name+".pem")),
                                       str(self.folder/(client_name+".key")))
        def accept():
            if acceptor is not None:
                return acceptor.wrap(raw_server,binding=binding or self.binding,
                                     credential_id=credential or self.credential)
            return context.wrap_socket(raw_server,server_side=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(accept)
            client = self.enterContext(client_context.wrap_socket(raw_client,server_hostname="localhost"))
            server = self.enterContext(future.result(timeout=5))
        self.assertEqual(hashlib.sha256(client.getpeercert(binary_form=True)).hexdigest(),
                         (binding or self.binding).portal_pin)
        return (client,server) if return_pair else server

    def domain(self,source,operation,*,index=0,evidence=None):
        return self.inbox.domain(operation,connection=self.server,source=source,
                                 session=self.session(index),evidence=evidence)

    def stage(self, local_id, *, digital=False, expected=None, removed=True):
        with self.store.transaction():
            outbox = self.store._desktop_outbox
            revision = self.store.db.execute("SELECT card_revision FROM main.d20_cards WHERE local_id=?",
                                             (local_id,)).fetchone()[0]
            outbox.stage_assignment(local_id,expected_revision=revision if expected is None else expected,
                paper_removed=removed if digital else False,auth_revision=None if digital else 1)

    def witness(self):
        return CommittedSource.capture(store=self.store,desktop=self.desktop,connection=self.client,
            registry=self.registry,binding=self.binding,credential_id=self.credential,
            desktop_stream=self.dstream,portal_stream=self.pstream,accounts=self.accounts,
            ib_enabled=self.ib_enabled)

    def sync_message(self, endpoint, body):
        return dict(contract_version=self.binding.contract_version,installation_id=self.binding.desktop_id,
                    peer_id=self.binding.portal_id,security_epoch_id=self.binding.epoch_id,
                    request_id=uid(),operation_id=uid(),idempotency_key=uid(),
                    occurred_at=datetime.fromtimestamp(self.now,timezone.utc).isoformat().replace("+00:00","Z"),
                    endpoint=endpoint,body=body,payload_sha256=digest(body))

    def exchange(self,source,first,last):
        events = copy.deepcopy(source.snapshot["events"][first-1:last])
        batch = dict(contract_version=self.binding.contract_version,installation_id=self.binding.desktop_id,
                     peer_id=self.binding.portal_id,security_epoch_id=self.binding.epoch_id,
                     stream_id=self.dstream,from_sequence=first,to_sequence=last,events=events)
        return self.sync_message("/v1/sync/exchange",dict(receive_after=dict(stream_id=self.pstream,sequence=0),
                                                         max_events=100,batch=batch))

    @staticmethod
    def read_exact(sock,count):
        raw = bytearray()
        while len(raw) < count:
            chunk = sock.recv(count-len(raw))
            if not chunk:
                raise RuntimeError("Unexpected TLS EOF")
            raw.extend(chunk)
        return bytes(raw)

    def deliver(self,source,message,*,drop=False,adopt=False):
        # Actual TLS exchange; send/receive occurs before/after Portal TX.
        raw = _pack(message)
        attempt = (prepare_synthetic_exchange(self.store,self.desktop,self.client,self.credential,raw,witness_key=self.witness_key)
                   if adopt else None)
        self.client.sendall(raw)
        received = self.read_exact(self.server,len(raw))
        result = self.inbox.receive(received,endpoint=message["endpoint"],connection=self.server,source=source)
        if not drop:
            self.server.sendall(result)
            self.assertEqual(self.read_exact(self.client,len(result)),result)
            if attempt is not None:
                receipt = self.inbox.committed_receipt(raw,result,connection=self.server)
                accept_synthetic_ack(attempt,result,receipt)
        return result

    @contextmanager
    def unguarded_api(self,source,cls=Reservations):
        with closing(sqlite3.connect(self.path,isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            api = cls(db,AccountAdministration(db,freshness_for=source.account_freshness),
                authority=source,**({} if cls is CardAssignments else {"stream_id":self.pstream}),clock=self.inbox.clock)
            try:
                yield api
            finally:
                if db.in_transaction:
                    db.rollback()

    def session(self,index=0):
        account,publisher = self.accounts[index]
        return Session(account,publisher,self.binding.portal_id,self.binding.epoch_id,1,"authenticated")

    def snapshot_portal(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {table:db.execute("SELECT * FROM "+table+" ORDER BY 1").fetchall()
                    for table in ("d21_state","d21_inbox","d21_batches","d21_requests","d21_freezes",
                                  "d21_operations","events","c16_source","c16_receipts","c16_projections",
                                  "cards","assignments","c64_reservations","c64_loans","c64_stream",
                                  "c64_outbox","c18_return_receipts","d22_action_receipts")}

    def claim_evidence(self,source,data):
        body = {k:data[k] for k in ("card_id","generation","card_revision","projection_revision")}
        body["idempotency_key"] = uid()
        return VerifiedEnvelope(operation="cards.claim",body=_pack(body),payload_sha256=digest(body),
            request_id=uid(),operation_id=uid(),client_id=uid(),signing_kid="test",encryption_kid="test",
            installation_id=self.binding.portal_id,epoch_id=self.binding.epoch_id,session_id=uid(),
            auth_revision=1,origin="https://test.invalid",server_signing_kid="test",
            server_encryption_kid="test",nonce_id=uid(),issued_at=self.now,expires_at=self.now+30,
            request_hash="test",contract_version=self.binding.contract_version)

    def material_evidence(self,source,data):
        body = {k:data[k] for k in ("card_id","generation","card_revision","projection_revision")}
        with closing(sqlite3.connect(self.path)) as db:
            loan = db.execute("SELECT loan_id FROM assignments WHERE card_id=? AND closed_at IS NULL",
                              (data["card_id"],)).fetchone()
        body.update(loan_id=loan[0] if loan else uid(),loan_revision=1,cycle_revision=1,auth_revision=1)
        return replace(self.claim_evidence(source,data),operation="cards.detail",body=_pack(body),
                       payload_sha256=digest(body))

    def assert_direct_denied(self,source,data):
        evidence = self.claim_evidence(source,data)
        material = self.material_evidence(source,data)
        for cls in (CardAssignments,Reservations,ProtectedCardDelivery,IBChanges):
            with self.unguarded_api(source,cls) as api:
                policy = AccessPolicy(api._db,api,clock=api._clock)
                operations = [lambda:api.mine(policy,self.session()),
                              lambda:api.card(data["card_id"]),
                              lambda:api.authorization(self.session().account_id),
                              lambda:policy.available(self.session(),data["card_id"]),
                              lambda:api.ingest_desktop(_pack(source.snapshot["events"][0])),
                              lambda:api._accounts.state(self.session().account_id),
                              lambda:api._accounts.apply(AccountCommand("disable",self.session().account_id,
                                  self.session().publisher_id,1,2)),
                              lambda:api._accounts.activate_emergency_stop(EmergencyStopCommand(
                                  uid(),self.session().account_id,1))]
                if isinstance(api,Reservations):
                    operations += [lambda:api.available(policy,self.session()),
                                   lambda:api.claim(policy,self.session(),evidence)]
                if isinstance(api,ProtectedCardDelivery):
                    # Prove denial before even decoding the protected-material
                    # binding; missing placeholder PDF is not the reason.
                    with patch.object(api,"_body",wraps=api._body) as parse:
                        for op in ("cards.detail","cards.s12"):
                            with self.assertRaises(AccessDenied):
                                api.deliver(policy,self.session(),replace(material,operation=op))
                        parse.assert_not_called()
                if isinstance(api,IBChanges):
                    operations += [lambda:api.submit(policy,self.session(),material),
                                   lambda:api.case_status(policy,self.session(),material)]
                for operation in operations:
                    with self.assertRaises(AccessDenied):
                        operation()

    @unittest.skipUnless(os.environ.get("LTM_G41_WORKERD")=="1","requires independent workerd witness")
    def test_d66_targeted_desktop_joint_group_drain_current_role_journals(self):
        self._d66_group_drain_case(mail=False)

    @unittest.skipUnless(os.environ.get("LTM_G41_WORKERD")=="1","requires independent workerd witness")
    def test_d66_targeted_desktop_group_transfer_code_from_reviewed_capture_mail(self):
        self._d66_group_drain_case(mail=True)

    @unittest.skipUnless(os.environ.get("LTM_G41_WORKERD")=="1","requires independent workerd witness")
    def test_d66_targeted_desktop_reviewed_mail_replaces_only_an_expired_unused_transfer_code(self):
        self._d66_group_drain_case(mail=True, expired_mail=True)

    def _d66_group_drain_case(self, *, mail, expired_mail=False):
        """Exact local integrated test; not a mounted Supervisor or release run."""
        from socket import socketpair
        from time import monotonic
        from uuid import UUID
        from distrikt.app.haos_card_workspace import observe_joint_group_drain,retire_jointly_drained_old_scope,stage_reviewed_group_card_remap,read_reviewed_group_card_side_stage,write_reviewed_disabled_target_snapshot
        from distrikt.app.store import Store as CardStore
        from haos_publisher_approvals import DesktopPublisherApprovals
        from haos_publisher_selection import select_publisher
        from profile_accounts import ProfileAccounts
        from store import Store
        from portal import content_profile as p
        from portal.assignment_inbox import _read_guard
        from portal.beta_data_version import BetaDataVersion
        from portal.haos_account_store import HAOSAccountStore
        from portal.haos_account_version import (adopt_verified_group_retirement,portal_account_pointer,
            stage_verified_group_target,transfer_recovery_invitation,complete_staged_transfer_registration,
            read_staged_target_credential,accept_pending_target_remap,read_committed_group_side_plan)
        from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
        from portal.haos_directory_portal import (PortalDirectoryProjectionJournal,
            initial_portal_directory_pointer, prepare_portal_directory)
        from portal.haos_directory_receipts import (DesktopDirectoryReceipts,
            initial_desktop_directory_pointer, prepare_desktop_directory_receipts)
        from portal.haos_peer_registry import HAOSPortalPeerRegistry
        from portal.haos_peer_transport import (GroupIntentQuery, GroupRetirementQuery, WitnessedGroupDrain, checked_group_side_agreement,
            _answer_desktop_scope, _query_desktop_scope)
        from portal.haos_version_gate import HAOSVersionGate, VersionPointer
        from scripts.ltm2_fictional_pair_marker import _open_pair_marker_rpc, _pointer, open_pair_marker

        account,publisher = self.accounts[0]
        target_group_id=self.transfer_target_group_id
        with closing(sqlite3.connect(self.path)) as db:
            group,=db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()
        root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        droot,proot=(root/"desktop",root/"portal")
        for folder in (droot,proot):
            folder.mkdir(mode=0o700)
        settings=HAOSDeployment(self.binding.desktop_id,"desktop",BETA_ORIGIN,"https://version.example.test")
        settings.write_new(droot)
        replace(settings,role="portal").write_new(proot)
        self.enterContext(patch("portal.haos_pair_setup.DESKTOP",droot))
        self.enterContext(patch("portal.haos_pair_setup.PORTAL",proot))
        self.enterContext(patch("portal.haos_peer_registry.DEPLOYMENT_ROOT",proot))
        (proot/"portal-peer").mkdir(mode=0o700)
        registry=HAOSPortalPeerRegistry(admin_public_key=self.key.public_key())
        # Bind this distinct V1 test slot to the IDs of our actual paired V2
        # TLS fixture. Role-domain databases and all witness writes are real.
        self.enterContext(patch.object(HAOSPortalPeerRegistry,"installation_identity",
                                        return_value=(self.binding.portal_id,self.binding.epoch_id)))
        paccount=HAOSAccountStore(registry)
        paccount.initialize()
        with paccount.open() as db:
            create=AccountCommand("create",account,publisher,0,1)
            enable=AccountCommand("snapshot",account,publisher,1,1,role="publisher",group_id=group,enabled=True)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO groups VALUES (?,?)",(group,self.transfer_source_label))
            db.execute("INSERT INTO groups VALUES (?,?)",(target_group_id,self.transfer_target_label))
            db.execute("INSERT INTO publishers VALUES (?,?,?)",(publisher,group,"Helene Fiktiv" if mail else "TEST-HAOS Same"))
            owner=AccountAdministration(db,verify_desktop=lambda c,i,e: c in (create,enable)
                and (i,e)==(self.binding.portal_id,self.binding.epoch_id))
            owner.apply(create)
            owner.apply(enable)
            db.execute("INSERT INTO b12_credentials VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (b"fictional-existing-key",b"fixture-key",0,account,publisher,self.binding.portal_id,
                 self.binding.epoch_id,1,BETA_ORIGIN,"betaportal.localterritorymanager.com","e"*64,0))
            db.commit()
        acct_pointer=portal_account_pointer(paccount)
        journal=DesktopPublisherApprovals(droot)
        journal.initialize()
        ordinary=Store(droot.parent/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(ordinary.close)
        admins=ProfileAccounts(ordinary.root)
        admins.bootstrap("Example","Fictional-admin-12345")
        token=admins.login("Example","Fictional-admin-12345","test")
        local=ordinary.mutate("publisher.save",{"name":"Helene Fiktiv" if mail else "TEST-HAOS Same","group":self.transfer_source_label})["id"]
        target_local=ordinary.mutate("publisher.save",{"name":"Niels Fiktiv" if mail else "TEST-HAOS Target anchor","group":self.transfer_target_label})["id"]
        with ordinary.transaction():
            cfg=ordinary.require("settings","config")
            ordinary.put("settings",dict(cfg,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))
        prepare_desktop_directory_receipts(directory=droot/"directory-journal",binding=self.binding,approve_fictional=True)
        prepare_portal_directory(proot/"directory-journal",self.binding,approve_fictional=True)
        acct,dirs,cards=(root/"acct-witness",root/"dir-witness",root/"cards-witness")
        for folder in (acct,dirs,cards):
            folder.mkdir(mode=0o700)
        independent=(droot,proot,self.root,self.folder)
        acct_rpc=self.enterContext(_open_pair_marker_rpc(acct,independent_of=independent))
        dir_rpc=self.enterContext(_open_pair_marker_rpc(dirs,independent_of=independent))
        marker=self.enterContext(open_pair_marker(cards,independent_of=independent))
        def initial_pair(rpc, desktop, portal):
            self.assertTrue(rpc({"op":"provision","pair":{
                "desktop":desktop.request_value(),"portal":portal.request_value()}}))
        initial_pair(acct_rpc,journal.pointer(),acct_pointer)
        ddir=initial_desktop_directory_pointer(droot/"directory-journal",self.binding)
        pdir=initial_portal_directory_pointer(proot/"directory-journal",self.binding)
        initial_pair(dir_rpc,ddir,pdir)
        transport={"account":acct_rpc,"directory":dir_rpc}
        self.enterContext(patch.object(BetaDataVersion,"__call__",lambda client, msg:transport[client.channel](msg)))
        def gate(role,channel):
            return HAOSVersionGate(replace(settings,role=role),BetaDataVersion(settings.data_version_origin,role,
                                                                               "a"*43,channel=channel))
        def until():
            return monotonic()+18

        acct_gate=gate("desktop","account")
        opts=dict(gate=acct_gate,read_portal=lambda:acct_pointer,deadline=until())
        selection=select_publisher(ordinary,admins,token,settings,{"publisher_id":local})
        self.assertTrue(selection.fictional_workspace)
        with patch("haos_publisher_approvals.uuid4",side_effect=[UUID(account),UUID(publisher),UUID(group)]):
            journal.approve_guarded(ordinary,admins,token,expected=selection,**opts)
        journal.record_portal_access(ordinary,admins,token,expected=selection,enable=True,**opts)
        anchor_selection=select_publisher(ordinary,admins,token,settings,{"publisher_id":target_local})
        with patch("haos_publisher_approvals.uuid4",side_effect=[UUID(uid()),UUID(uid()),UUID(target_group_id)]):
            journal.approve_guarded(ordinary,admins,token,expected=anchor_selection,**opts)
        journal.record_portal_access(ordinary,admins,token,expected=anchor_selection,enable=True,**opts)
        from threading import Lock
        from haos_publisher_selection import guarded_group_intent

        fields=dict(publisher_id=local,target_group=self.transfer_target_label)
        route_lock=Lock()
        with patch.object(HAOSVersionGate,"load",return_value=acct_gate), patch(
            "portal.haos_peer_transport.read_verified_portal_pointer",side_effect=lambda:portal_account_pointer(paccount)):
            with self.assertRaises(PermissionError):
                guarded_group_intent(journal,ordinary,admins,"invalid-profile",fields,lock=route_lock)
            preview=guarded_group_intent(journal,ordinary,admins,token,fields,lock=route_lock)
            self.assertEqual(preview["status"],"review_only")
            review={k:v for k,v in preview.items() if k!="status"}
            self.assertEqual(guarded_group_intent(journal,ordinary,admins,token,dict(fields,review=review),
                                                  lock=route_lock)["status"],"intent_recorded")
        desktop_pointer=journal.pointer()
        pair=replace(self.binding,contract_version="1.0.0")
        query=GroupIntentQuery(publisher,group,1,self.transfer_target_label)

        def paired(inquiry):
            client,desktop=socketpair()
            deadline=until()
            accepted=[]
            def answer():
                with desktop:
                    return _answer_desktop_scope(desktop,authorize=lambda:pair,journal=journal,store=ordinary,
                        binding=pair,gate=acct_gate,current=desktop_pointer,portal=acct_pointer,deadline=deadline)
            with ThreadPoolExecutor(max_workers=1) as pool,client:
                result=pool.submit(answer)
                _query_desktop_scope(client,(account,accepted.append,inquiry),authorize=lambda:pair,
                    portal_pointer=lambda:portal_account_pointer(paccount),current=acct_pointer,peer=desktop_pointer,
                    identity=(pair.portal_id,pair.epoch_id),deadline=deadline)
                received=result.result(timeout=5)
            return accepted[0],received

        from socket import socket, create_connection
        from portal.haos_access_scope_broker import HAOSAccessScopeBroker
        from portal.haos_account_runtime import open_haos_account_runtime
        from portal.haos_login_keys import initialize_keys
        from portal.haos_peer_transport import ReviewedGroupWake,_send_scope_frame,_read_scope_frame

        initialize_keys(paccount)
        broker=HAOSAccessScopeBroker()
        with open_haos_account_runtime(paccount,gate("portal","account"),read_desktop=journal.pointer,
            verify_desktop_decision=lambda *_:False,freshness_for=lambda *_:None,scope_broker=broker,
            _reviewed_transfer_browser=True) as runtime:
            wake=ReviewedGroupWake(account,query,review["desktop_revision"]+1)
            for _ in range(2):  # The exact replay revalidates, never changes account or grant.
                deadline=until()
                with socket() as listener:
                    listener.bind(("127.0.0.1",0));listener.listen(1)
                    with create_connection(listener.getsockname()) as client,listener.accept()[0] as owner:
                        _send_scope_frame(client,wake.body(),deadline)
                        received=ReviewedGroupWake.parse(_read_scope_frame(owner,deadline))
                        with self.assertRaises(AccessDenied):
                            runtime._schedule_group_intent_wake(received,
                                replace(acct_pointer,revision=acct_pointer.revision+1),desktop_pointer,deadline)
                        runtime._schedule_group_intent_wake(received,acct_pointer,desktop_pointer,deadline)
                    with create_connection(listener.getsockname()) as desktop,listener.accept()[0] as portal:
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            answer=pool.submit(_answer_desktop_scope,desktop,authorize=lambda:pair,journal=journal,
                                store=ordinary,binding=pair,gate=acct_gate,current=desktop_pointer,portal=acct_pointer,
                                deadline=deadline,expected_wake=wake)
                            with broker.claim() as task:
                                _query_desktop_scope(portal,task,authorize=lambda:pair,portal_pointer=broker.claimed_pointer,
                                    current=acct_pointer,peer=desktop_pointer,identity=(pair.portal_id,pair.epoch_id),deadline=deadline)
                            answer.result(timeout=4)
                observed=runtime._wake_job.result(timeout=4)
                self.assertEqual(observed.query,query)
                self.assertEqual(observed.committed_revision,wake.intent_revision)
                self.assertEqual(runtime.pointer(),acct_pointer)
        broker.close()

        intent,_=paired(query)
        scope=intent.scope
        # Reopen that exact D20 working slot as the qualified worker Store.
        self.store.close()
        from distrikt.app.haos_card_workspace import desktop_v2_contract_root
        card_store=CardStore.__new__(CardStore)
        card_store._initialize(self.root)
        card_store._open_sealed_d20(desktop_v2_contract_root(),None)
        self.store=card_store
        outbox=card_store._desktop_outbox
        portal_snapshot=_read_guard(self.inbox.guard)
        marker.provision(outbox.verify(),portal_snapshot)
        outbox._fixture_marker=marker.participant("desktop")
        self.inbox=SyntheticInbox(self.path,self.registry,self.binding,self.credential,self.dstream,self.pstream,
            witness_key=self.witness_key,tls=self.tls,synthetic_ib_enabled=self.ib_enabled,
            fixture_marker=marker.participant("portal"))
        def authorize():
            self.assertEqual(self.registry.transport_binding(self.server,local_pin=self.binding.portal_pin,
                                                             binding=self.binding),self.credential)
            return self.binding
        card_store._haos_card_exchange=(self.server,self.desktop,self.credential,authorize,None,marker)
        portal_dir=PortalDirectoryProjectionJournal(gate=gate("portal","directory"),binding=self.binding,
            read_desktop=lambda:ddir,authorize=authorize,deadline=until())
        anchor={"account_id":account,"publisher_id":publisher,"epoch_id":pair.epoch_id,
                "auth_revision":1,"card_number":"TEST-71"}
        case=uid()
        raw=p.canonical(dict(anchor=anchor,case_id=case,request_id=case,operation_id=uid(),
                             payload_sha256="e"*64,new_date="2026-12-02"))
        accepted=portal_dir.fictional_ib_case(anchor,guard=lambda:anchor,submission=raw,prove_commit=lambda value:value==raw)
        self.assertEqual(accepted["status"],"pending_admin")
        fence_broker=HAOSAccessScopeBroker()
        with open_haos_account_runtime(paccount,gate("portal","account"),read_desktop=journal.pointer,
            verify_desktop_decision=lambda *_:False,freshness_for=lambda *_:None,scope_broker=fence_broker,
            _reviewed_transfer_browser=True) as runtime, patch("portal.haos_ib_anchor.normal_ib_journal",return_value=portal_dir):
            deadline=until()
            runtime._schedule_group_ib_fence(wake,acct_pointer,desktop_pointer,deadline)
            with socket() as listener:
                listener.bind(("127.0.0.1",0));listener.listen(1)
                with create_connection(listener.getsockname()) as desktop,listener.accept()[0] as portal:
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        answer=pool.submit(_answer_desktop_scope,desktop,authorize=lambda:pair,journal=journal,
                            store=ordinary,binding=pair,gate=acct_gate,current=desktop_pointer,portal=acct_pointer,
                            deadline=deadline,expected_wake=wake)
                        with fence_broker.claim() as task:
                            _query_desktop_scope(portal,task,authorize=lambda:pair,portal_pointer=fence_broker.claimed_pointer,
                                current=acct_pointer,peer=desktop_pointer,identity=(pair.portal_id,pair.epoch_id),deadline=deadline)
                        answer.result(timeout=4)
                    fence_receipt=runtime._group_ib_fence_receipt(task,acct_pointer,deadline)
                    self.assertEqual(fence_receipt["status"],"pilot_ib_admission_fenced")
                    self.assertEqual(portal_dir.staged_group_ib_obligations(scope,recheck=lambda:scope,intent=intent),
                                     (VersionPointer("portal",**fence_receipt["directory_pointer"]),True))
                    self.assertEqual(runtime.pointer(),acct_pointer)
        fence_broker.close()
        from portal.haos_card_delivery_transport import fence_and_read_reviewed_transfer_cards

        with self.assertRaises(AccessDenied):
            fence_and_read_reviewed_transfer_cards(self.inbox,connection=self.server,intent=intent,
                                                   read_current=lambda:replace(scope,enabled=False),deadline=until())
        pointer,pending=fence_and_read_reviewed_transfer_cards(self.inbox,connection=self.server,intent=intent,
                                                             read_current=lambda:scope,deadline=until())
        self.assertEqual(pending,{"cards_pending":False,"card_ib_pending":False})
        self.assertEqual(VersionPointer("portal",**marker._pair["portal"]),pointer)
        self.assertEqual(fence_and_read_reviewed_transfer_cards(self.inbox,connection=self.server,intent=intent,
                         read_current=lambda:scope,deadline=until()),(pointer,pending))

        def joint(source):
            pp,pending=portal_dir.staged_group_ib_obligations(scope,recheck=lambda:scope,intent=intent)
            mark,status=self.inbox._read_fenced_transfer_cards(connection=self.server,source=source,intent=intent,
                                                              recheck=lambda:scope)
            report=WitnessedGroupDrain(intent,pp,VersionPointer("portal",**_pointer("portal",mark)),
                                       pending or status["card_ib_pending"],status["cards_pending"])
            _, received=paired(report)
            self.assertEqual(received,report)
            desktop_dir=DesktopDirectoryReceipts(gate=gate("desktop","directory"),binding=self.binding,
                read_pair=lambda:pp,recheck=authorize,deadline=until())
            return observe_joint_group_drain(card_store,desktop_dir,ordinary,observation=received),received

        source=self.witness()
        blocked,blocked_receipt=joint(source)
        from distrikt.app.haos_card_workspace import apply_reviewed_joined_group_drain

        def owner_joined(observation, *, retire):
            desktop_dir=DesktopDirectoryReceipts(gate=gate("desktop","directory"),binding=self.binding,
                read_pair=lambda:observation.directory_pointer,recheck=authorize,deadline=until())
            return apply_reviewed_joined_group_drain(card_store,desktop_dir,ordinary,admins,token,
                local_publisher_id=local,observation=observation,account_gate=acct_gate,
                read_portal=lambda:acct_pointer,authorize=authorize,deadline=until(),retire=retire)

        self.assertEqual(owner_joined(blocked_receipt,retire=True),
                         {"status":"old_group_obligations_pending","cards_pending":True,"ib_pending":True})
        self.assertEqual(journal.pointer(),desktop_pointer)
        self.assertTrue(blocked["cards_pending"])
        self.assertTrue(blocked["ib_pending"])
        local_loan,=[row["id"] for row in card_store.all("loans") if row["card_id"]==self.physical]
        # Execute the exact Store loan command in its guarded transaction.
        # Generic UI housekeeping attempts a separate no-op revision first.
        with card_store.transaction():
            card_store._mutate("loan.finish",{"id":local_loan,"date":date.today().isoformat(),"complete":False})

        # Use the existing reviewed result paths for both sides' pending case.
        pp,_=portal_dir.staged_group_ib_obligations(scope,recheck=lambda:scope,intent=intent)
        desktop_dir=DesktopDirectoryReceipts(gate=gate("desktop","directory"),binding=self.binding,
            read_pair=lambda:pp,recheck=authorize,deadline=until())
        receipt=desktop_dir.receive_fictional_ib(raw,verify_active_anchor=lambda value:value==anchor)
        self.assertTrue(desktop_dir.observe_old_group_ib_drain(intent)[2])
        outcome=desktop_dir.receive_fictional_ib(raw,verify_active_anchor=lambda value:value==anchor,
            decision={**receipt,"status":"rejected","actor":"TEST admin"})
        ddir=desktop_dir.observe_old_group_ib_drain(intent)[0]
        # Existing guarded directory projection available to the status adopter.
        group_envelope="{}"
        with portal_dir._open() as (db,observed):
            portal_dir._write(db,observed,lambda:db.execute("INSERT INTO views VALUES (?,?,?,?,?,?)",
                ("group.status.project",scope.group_id,1,group_envelope,ddir.digest,ddir.revision)))
        portal_dir.adopt_fictional_ib_result(raw,outcome,scope,
            reviewed_group_sha256=hashlib.sha256(group_envelope.encode()).hexdigest(),
            verify_active_anchor=lambda value:value==anchor)
        clear,receipt=joint(self.witness())
        self.assertFalse(clear["cards_pending"])
        self.assertFalse(clear["ib_pending"])
        self.assertEqual(owner_joined(receipt,retire=False),
            {"status":"portal_readiness_recorded"})
        self.assertTrue(journal.read_portal_access(ordinary,account_id=account,**opts).enabled)
        with self.assertRaises(AccessDenied):
            owner_joined(receipt,retire=True) # A durable receipt is not a reusable authorization.
        desktop_pointer=journal.pointer()
        intent,_=paired(query)
        scope=intent.scope
        fresh,receipt=joint(self.witness())
        self.assertEqual(owner_joined(receipt,retire=False),
            {"status":"portal_readiness_recorded"})
        self.assertEqual(journal.pointer(),desktop_pointer)
        fences_before=portal_dir.staged_group_ib_obligations(scope,recheck=lambda:scope,intent=intent)
        card_before=_read_guard(self.inbox.guard)
        self.assertFalse(fresh["cards_pending"] or fresh["ib_pending"])
        self.assertEqual(owner_joined(receipt,retire=True),{"status":"old_group_scope_retired"})
        retired=journal.read_portal_access(ordinary,account_id=account,**opts)
        self.assertEqual((retired.enabled,retired.account_id,retired.publisher_id,retired.group_id,retired.revision),
                         (False,account,publisher,group,2))
        self.assertEqual(ordinary.get("publishers",local)["group"],self.transfer_source_label)
        self.assertEqual(portal_account_pointer(paccount),acct_pointer)
        self.assertEqual(_read_guard(self.inbox.guard),card_before)
        self.assertEqual(portal_dir.staged_group_ib_obligations(scope,recheck=lambda:scope,intent=intent),fences_before)
        with self.assertRaises(AccessDenied):
            owner_joined(receipt,retire=True)

        # Fetch an exact paired retirement receipt after the Desktop commit.
        # Neither a guessed target nor stale scope can act as this receipt.
        desktop_pointer=journal.pointer()
        retired_proof,_=paired(GroupRetirementQuery(query))
        wrong=replace(retired_proof,query=replace(query,target_group="TEST-OTHER"))
        # The typed owner routine accepts only evidence from the completed
        # private paired exchange; a wrong target request fails on the wire.
        with self.assertRaises((AccessDenied, OSError)):
            paired(GroupRetirementQuery(wrong.query))
        portal_gate=gate("portal","account")
        def run_post(stage, *, handoff_sink=None, mail_enabled=False):
            broker=HAOSAccessScopeBroker()
            current=portal_account_pointer(paccount)
            deadline=until()
            try:
                with open_haos_account_runtime(paccount,portal_gate,read_desktop=journal.pointer,
                    verify_desktop_decision=lambda *_:False,freshness_for=lambda *_:None,scope_broker=broker,
                    _reviewed_transfer_browser=True,_transfer_handoff_sink=handoff_sink,
                    _transfer_mail_handoff=mail_enabled) as owner:
                    with socket() as listener:
                        listener.bind(("127.0.0.1",0));listener.listen(1)
                        with create_connection(listener.getsockname()) as client,listener.accept()[0] as receiver:
                            _send_scope_frame(client,wake.body(),deadline)
                            exact=ReviewedGroupWake.parse(_read_scope_frame(receiver,deadline))
                            owner._schedule_post_retirement(exact,current,desktop_pointer,deadline,stage=stage)
                        with create_connection(listener.getsockname()) as desktop,listener.accept()[0] as portal:
                            with ThreadPoolExecutor(max_workers=1) as pool:
                                answer=pool.submit(_answer_desktop_scope,desktop,authorize=lambda:pair,journal=journal,
                                    store=ordinary,binding=pair,gate=acct_gate,current=desktop_pointer,portal=current,
                                    deadline=deadline,expected_wake=wake,expected_retirement=stage)
                                with broker.claim() as task:
                                    _query_desktop_scope(portal,task,authorize=lambda:pair,
                                        portal_pointer=broker.claimed_pointer,current=current,peer=desktop_pointer,
                                        identity=(pair.portal_id,pair.epoch_id),deadline=deadline,
                                        staged_provider=owner._staged_provider_for_task(task,current))
                                observed=answer.result(timeout=4)
                            if stage=="side_plan":
                                return owner._wake_job.result(timeout=4)
                            result=owner._post_retirement_receipt(task,current,deadline)
                            if mail_enabled:
                                with self.assertRaises(AccessDenied):
                                    owner._post_retirement_receipt(task,current,deadline)
                            _send_scope_frame(portal,result,deadline)
                            readback=_read_scope_frame(desktop,deadline)
                            if stage=="key_offer":
                                self.assertEqual(journal.record_pending_group_remap(ordinary,staged=observed,
                                    gate=acct_gate,read_portal=lambda:current,deadline=deadline,authorize=lambda:pair),
                                    {"status":"pending_remap_recorded"})
                            return readback
            finally:
                broker.close()

        self.assertEqual(run_post("adopt_retirement")["status"],"old_scope_quarantined")
        from portal.access_policy import AccessPolicy,Freshness,Session
        from portal.passkey_auth import PasskeyAuth
        from types import SimpleNamespace
        from urllib.parse import urlsplit
        with paccount.open() as db:
            db.execute("BEGIN")
            now=datetime.now(timezone.utc)
            authority=AccountAdministration(db,freshness_for=lambda _,i,e:
                Freshness(i,e,now,now+timedelta(minutes=1),True))
            state=authority.state(account)
            self.assertEqual((state.enabled,state.group_id,state.role,state.revision),(False,group,"publisher",2))
            stale=Session(account,publisher,pair.portal_id,pair.epoch_id,1,"authenticated")
            with self.assertRaises(AccessDenied):
                AccessPolicy(db,authority)._actor(stale)
            old_key = db.execute("SELECT revision,revoked FROM b12_credentials WHERE account_id=?",(account,)).fetchall()
            self.assertEqual(old_key,[(1,1)])
            verifier=object.__new__(PasskeyAuth)
            verifier.db,verifier.origin,verifier.rp_id=db,BETA_ORIGIN,urlsplit(BETA_ORIGIN).hostname
            ctx=SimpleNamespace(installation_id=pair.portal_id,epoch_id=pair.epoch_id)
            self.assertEqual(verifier._credentials(ctx,replace(state,revision=1)),[])
            quarantined=db.execute("SELECT publisher_id,old_group_id,target_group,access_revision FROM haos_group_quarantine "
                                   "WHERE account_id=?",(account,)).fetchone()
            self.assertEqual(quarantined,(publisher,group,self.transfer_target_label,2))
            for action in ("snapshot","reactivate"):
                with self.assertRaises(AccessDenied):
                    AccountAdministration(db,verify_desktop=lambda *_:True).apply(AccountCommand(
                        action,account,publisher,2,3,role="publisher",group_id=group,enabled=True))
            db.rollback()
        with self.assertRaises(AccessDenied):
            journal.approve_guarded(ordinary,admins,token,expected=selection,for_mail=True,reset=True,**opts)
        with self.assertRaises(AccessDenied):
            adopt_verified_group_retirement(paccount,portal_gate,witnessed=retired_proof,
                read_desktop=lambda:desktop_pointer,deadline=until())
        self.assertEqual(_read_guard(self.inbox.guard),card_before)

        acct_pointer=portal_account_pointer(paccount)
        params=dict(local_id=local,gate=acct_gate,read_portal=lambda:acct_pointer,deadline=until())
        self.assertEqual(journal.quarantined_target_review_label(ordinary,admins,token,local_id=local),self.transfer_target_label)
        target_request={"publisher_id":local,"target_review":True}
        with patch.object(HAOSVersionGate,"load",return_value=acct_gate), patch(
            "portal.haos_peer_transport.read_verified_portal_pointer",side_effect=lambda:portal_account_pointer(paccount)):
            preview=guarded_group_intent(journal,ordinary,admins,token,target_request,lock=route_lock)
            self.assertEqual(preview["status"],"target_review_only")
            review={k:v for k,v in preview.items() if k!="status"}
            self.assertEqual(review["target_group_id"],target_group_id)
            with self.assertRaises(AccessDenied):
                guarded_group_intent(journal,ordinary,admins,token,
                    dict(target_request,review=dict(review,target_group_id=group)),lock=route_lock)
            self.assertEqual(guarded_group_intent(journal,ordinary,admins,token,
                dict(target_request,review=review),lock=route_lock)["status"],"target_review_recorded")
        self.assertIsNone(journal.quarantined_target_review_label(ordinary,admins,token,local_id=local))
        self.assertEqual(journal.reviewed_target_resume_label(ordinary,admins,token,local_id=local),self.transfer_target_label)
        desktop_pointer=journal.pointer()
        checked,_=paired(GroupRetirementQuery(query,with_reviewed_target=True))
        self.assertEqual(checked.target_group_id,target_group_id)
        for wrong in (replace(checked,target_group_id=group),replace(checked,target_group_id=uid()),
                      replace(checked,query=replace(query,target_group="TEST-VEST"))):
            with self.assertRaises(AccessDenied):
                stage_verified_group_target(paccount,portal_gate,witnessed=wrong,
                    read_desktop=lambda:desktop_pointer,deadline=until())
        self.assertEqual(run_post("prepare_target")["status"],"target_recovery_prepared")
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT target_group_id,target_label FROM haos_group_target_ready WHERE account_id=?",
                                       (account,)).fetchone(),(target_group_id,self.transfer_target_label))
            self.assertEqual(db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone(),(group,))
            self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT revoked FROM b12_credentials WHERE account_id=?",(account,)).fetchall(),[(1,)])
        self.assertEqual(ordinary.get("publishers",local)["group"],self.transfer_source_label)
        self.assertEqual(_read_guard(self.inbox.guard),card_before)

        from portal.content_transport import VerifiedEnvelope
        from portal.session_security import Context,VerifiedBinding
        from portal.invitations import PURPOSE

        def transfer_proof():
            nonlocal acct_pointer
            acct_pointer=portal_account_pointer(paccount)
            result,_=paired(GroupRetirementQuery(query,with_reviewed_target=True))
            return result
        def owner_recovery(proof,redemption=None,**options):
            return transfer_recovery_invitation(paccount,portal_gate,witnessed=proof,
                read_desktop=lambda:desktop_pointer,deadline=until(),redemption=redemption,**options)

        from contextlib import ExitStack
        from time import sleep
        from portal.haos_access_scope_broker import HAOSAccessScopeBroker
        from portal.haos_account_runtime import open_haos_account_runtime
        def run_owned(method="_reviewed_transfer_recovery",**step):
            broker=HAOSAccessScopeBroker()
            deadline=until()
            def peer():
                with ExitStack() as claimed:
                    while True:
                        try:
                            task=claimed.enter_context(broker.claim())
                            break
                        except AccessDenied:
                            if monotonic()>=deadline:
                                raise
                            sleep(.01)
                    current=broker.claimed_pointer()
                    client,desktop=socketpair()
                    with ThreadPoolExecutor(max_workers=1) as pool,client,desktop:
                        result=pool.submit(_answer_desktop_scope,desktop,authorize=lambda:pair,journal=journal,
                            store=ordinary,binding=pair,gate=acct_gate,current=desktop_pointer,portal=current,deadline=deadline)
                        _query_desktop_scope(client,task,authorize=lambda:pair,portal_pointer=broker.claimed_pointer,
                            current=current,peer=desktop_pointer,identity=(pair.portal_id,pair.epoch_id),deadline=deadline)
                        result.result(timeout=4)
            try:
                with open_haos_account_runtime(paccount,portal_gate,read_desktop=journal.pointer,
                    verify_desktop_decision=lambda *_:False,freshness_for=lambda *_:None,scope_broker=broker,
                    _reviewed_transfer_browser=method=="browser") as runtime:
                    def dispatch(action):
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            waiting=pool.submit(peer)
                            try:
                                return action()
                            finally:
                                waiting.result(timeout=4)
                    if method=="browser":
                        from test_portal_content_encryption import Client
                        from types import SimpleNamespace
                        from asyncio import run
                        from portal.haos_browser_login import create_haos_browser_login

                        from urllib.parse import urlsplit
                        from test_portal_haos_smoke import request
                        from portal.content_transport import Reply
                        from portal.session_security import COOKIE

                        mounted=create_haos_browser_login(runtime,bundle=b"export const fixtureOnly=true;")
                        host=[(b"host",urlsplit(BETA_ORIGIN).netloc.encode())]
                        status,_,html=run(request(mounted,None,"/",scheme="https",headers=host))
                        self.assertEqual(status,200)
                        self.assertIn(b"data-reviewed-transfer-recovery",html)

                        def exchange(origin,token,encrypted):
                            headers=host+[(b"origin",origin.encode()),(b"content-type",b"application/jose")]
                            if token is not None:
                                headers.append((b"cookie",(COOKIE+"="+token).encode()))
                            status,headers,payload=run(request(mounted,None,"/v1/content",method="POST",
                                body=encrypted.encode("ascii"),scheme="https",headers=headers))
                            cookie=headers.get(b"set-cookie")
                            return Reply(status,payload.decode(),cookie.decode() if cookie else None,
                                         headers.get(b"content-type")==b"application/jose")

                        client=Client(SimpleNamespace(transport=SimpleNamespace(descriptor=runtime.descriptor,
                            exchange=exchange),clock=lambda:datetime.now(timezone.utc)))
                        from test_portal_passkeys import denied

                        client.begin()
                        original_session=client.session
                        options=dispatch(lambda:client.send("auth.transfer.redeem",{"invitation_token":step["handoff"]}))
                        self.assertEqual(options["kind"],"registration")
                        self.assertEqual(options["publicKey"]["excludeCredentials"],[])
                        staged=dispatch(lambda:client.send("auth.transfer.register",
                                      {"credential":step["authenticator"].respond(options)}))
                        self.assertEqual(staged,{"status":"credential_staged"})
                        self.assertEqual(client.session,original_session)
                        self.assertIsNone(client.rev)
                        self.assertTrue(denied(client.send("auth.transfer.redeem",{"invitation_token":step["handoff"]})))
                        return
                    return dispatch(lambda:getattr(runtime,method)(account,query=query,deadline=deadline,**step))
            finally:
                broker.close()

        if mail:
            from re import search
            from time import time
            from portal.haos_peer_transport import _reviewed_group_mail_handoff, REQUEST, GROUP_TARGET_MAIL
            from portal.haos_invite_mail import BetaInviteMail
            from haos_publisher_selection import ReviewedGroupMailConfirmation
            from test_haos_invite_mail import Connection,KEY,RECIPIENT

            self.assertEqual(len(GROUP_TARGET_MAIL),len(REQUEST))
            with self.assertRaises(AccessDenied):
                run_post("issue_mail_handoff")
            conn=Connection()
            with tempfile.TemporaryDirectory() as capture:
                mailer=BetaInviteMail(Path(capture)/"group-mail",recipients=(RECIPIENT,),key=KEY,connect=lambda _:conn)
                selection=select_publisher(ordinary,admins,token,journal.settings,{"publisher_id":local})
                permits=ReviewedGroupMailConfirmation()
                confirmation=permits.prepare(token,selection,wake,mailer,RECIPIENT)["confirmation"]
                self.assertEqual(permits.consume(token,selection,wake,mailer,RECIPIENT,confirmation),RECIPIENT)
                result=run_post("issue_mail_handoff",mail_enabled=True)
                self.assertEqual(result["status"],"reviewed_transfer_mail_handoff_issued")
                self.assertEqual(result.keys(),{"status","portal","private_handoff"})
                handoff=_reviewed_group_mail_handoff(result["private_handoff"],wake=wake,now=time())
                self.assertEqual(mailer.send(handoff,account,RECIPIENT,group_transfer=True),"mail_accepted")
                self.assertEqual(mailer.send(handoff,account,RECIPIENT,group_transfer=True),"mail_not_sent")
                message,=conn.posts
                self.assertEqual(message["to"],[{"email":RECIPIENT}])
                self.assertIn("Engangskode til gruppeflytning",message["textContent"])
                match=search(r"Kopiér din engangskode: ([a-f0-9]{64})",message["textContent"])
                self.assertIsNotNone(match)
                recovery=match[1]
                self.assertIn(handoff["link"],message["textContent"])
                self.assertNotIn(recovery,handoff["link"])
        else:
            handoffs=[]
            result=run_post("issue_handoff",handoff_sink=lambda account,code:handoffs.append((account,code)))
            self.assertEqual(result["status"],"reviewed_transfer_handoff_issued")
            (recipient,recovery),=handoffs
            self.assertEqual(recipient,account)
            self.assertEqual(result.keys(),{"status","portal"})
        fresh=transfer_proof()
        with self.assertRaises(AccessDenied):
            owner_recovery(fresh)
        ctx=Context(uid(),"pre_auth",pair.portal_id,pair.epoch_id,None,None,None,None)
        if expired_mail:
            with paccount.open() as db:
                original=db.execute("""SELECT sequence,expires FROM haos_group_recovery_ticket
                    WHERE account_id=?""",(account,)).fetchone()
                attempts=db.execute("SELECT count(*) FROM c13_attempts WHERE account_id=?",(account,)).fetchone()
            expiry=original[1]
            def clock_at(stamp):
                return lambda:datetime.fromtimestamp(stamp,timezone.utc)
            def reviewed(proof,stamp):
                return owner_recovery(proof,clock=clock_at(stamp),_include_expiry=True,
                                      _replace_expired_unused=True)
            with self.assertRaises(AccessDenied):
                reviewed(fresh,expiry-1)
            with self.assertRaises(AccessDenied):
                reviewed(replace(fresh,target_group_id=group),expiry)
            self.assertEqual(portal_account_pointer(paccount),fresh.portal_pointer)
            replacement=reviewed(fresh,expiry)
            updated=transfer_proof()
            self.assertNotEqual(replacement.code,recovery)
            self.assertEqual(replacement.expires_at,expiry+60)
            with paccount.open() as db:
                self.assertEqual(db.execute("""SELECT sequence,issued,expires,state FROM haos_group_recovery_ticket
                    WHERE account_id=?""",(account,)).fetchone(),(original[0]+1,expiry,expiry+60,"issued"))
                self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
                self.assertEqual(db.execute("SELECT count(*) FROM c13_attempts WHERE account_id=?",(account,)).fetchone(),attempts)
                self.assertEqual(db.execute("SELECT revoked FROM b12_credentials WHERE account_id=?",(account,)).fetchall(),[(1,)])
            with self.assertRaises(AccessDenied):
                reviewed(updated,expiry+1)
            def evidence_at(code):
                raw=p.canonical({"invitation_token":code})
                return VerifiedEnvelope(PURPOSE,raw,p.digest(p.loads(raw)),uid(),uid(),uid(),
                    "fixture-sign","fixture-encrypt",pair.portal_id,pair.epoch_id,ctx.session_id,None,BETA_ORIGIN,
                    "fixture-server-sign","fixture-server-encrypt",uid(),expiry,expiry+30,"a"*64)
            with self.assertRaises(AccessDenied):
                owner_recovery(updated,(ctx,evidence_at(recovery)),clock=clock_at(expiry+1))
            _,registration=owner_recovery(updated,(ctx,evidence_at(replacement.code)),clock=clock_at(expiry+1))
            self.assertEqual(registration["kind"],"registration")
            with self.assertRaises(AccessDenied):
                reviewed(transfer_proof(),expiry+61)
            return
        stamp=int(datetime.now(timezone.utc).timestamp())
        body=p.canonical({"invitation_token":recovery})
        evidence=VerifiedEnvelope(PURPOSE,body,p.digest(p.loads(body)),uid(),uid(),uid(),"fixture-sign","fixture-encrypt",
            pair.portal_id,pair.epoch_id,ctx.session_id,None,BETA_ORIGIN,"fixture-server-sign","fixture-server-encrypt",
            uid(),stamp,stamp+30,"a"*64)
        with self.assertRaises(AccessDenied):
            owner_recovery(replace(fresh,target_group_id=group),(ctx,evidence))
        with self.assertRaises(AccessDenied):
            owner_recovery(fresh,(replace(ctx,session_id=uid()),evidence))
        bogus=p.canonical({"invitation_token":"f"*64})
        with self.assertRaises(AccessDenied):
            owner_recovery(fresh,(ctx,replace(evidence,body=bogus,payload_sha256=p.digest(p.loads(bogus)))))
        self.assertEqual(portal_account_pointer(paccount),fresh.portal_pointer)
        from test_haos_owned_pair import _FictionalAuthenticator
        authenticator=_FictionalAuthenticator()
        run_owned(method="browser",handoff=recovery,authenticator=authenticator)
        with self.assertRaises(AccessDenied):
            owner_recovery(transfer_proof(),(ctx,evidence))
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT credential_id FROM haos_group_registration WHERE account_id=?",
                                        (account,)).fetchone(),(authenticator.credential_id,))
            self.assertEqual(db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",
                                        (authenticator.credential_id,)).fetchall(),[])
            self.assertEqual(db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",
                                        (publisher,)).fetchone(),(group,))
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT token_hash IS NULL FROM c13_invitations WHERE account_id=?",
                (account,)).fetchone(),(1,))
            self.assertEqual(db.execute("SELECT state,target_group_id FROM haos_group_recovery_ticket WHERE account_id=?",
                (account,)).fetchone(),("redeemed",target_group_id))
            self.assertEqual(db.execute("SELECT revoked FROM b12_credentials WHERE account_id=?",(account,)).fetchall(),[(1,)])

        def pending_proof():
            nonlocal acct_pointer,desktop_pointer
            acct_pointer=portal_account_pointer(paccount)
            desktop_pointer=journal.pointer()
            result,_=paired(GroupRetirementQuery(query,with_reviewed_target=True,with_pending_remap=True))
            return result

        with self.assertRaises((AccessDenied,OSError)):
            pending_proof()
        prospective=read_staged_target_credential(paccount,portal_gate,witnessed=transfer_proof(),
                                                  read_desktop=lambda:desktop_pointer,deadline=until())
        offered=run_post("key_offer")
        self.assertEqual(offered["status"],"reviewed_staged_key_transferred")
        self.assertEqual(offered.keys(),{"status","portal"})
        proof=pending_proof()
        self.assertEqual(proof.pending_credential_digest,prospective.digest)
        with self.assertRaises(AccessDenied):
            read_committed_group_side_plan(paccount,portal_gate,witnessed=proof,
                                          read_desktop=lambda:desktop_pointer,deadline=until())
        with self.assertRaises(AccessDenied):
            accept_pending_target_remap(paccount,portal_gate,witnessed=replace(proof,pending_credential_digest="f"*64),
                                        read_desktop=lambda:desktop_pointer,deadline=until())
        self.assertEqual(run_post("key_ack")["status"],"pending_remap_confirmed")
        first=portal_account_pointer(paccount)
        with self.assertRaises(AccessDenied):
            accept_pending_target_remap(paccount,portal_gate,witnessed=proof,
                                        read_desktop=lambda:desktop_pointer,deadline=until())
        proof=pending_proof()
        self.assertEqual(accept_pending_target_remap(paccount,portal_gate,witnessed=proof,
            read_desktop=lambda:desktop_pointer,deadline=until()),{"status":"pending_remap_confirmed"})
        self.assertEqual(portal_account_pointer(paccount),first)
        replay=read_staged_target_credential(paccount,portal_gate,witnessed=proof,
                                             read_desktop=lambda:desktop_pointer,deadline=until())
        _, received=paired(replay)
        self.assertEqual(journal.record_pending_group_remap(ordinary,staged=received,gate=acct_gate,
            read_portal=lambda:acct_pointer,deadline=until(),authorize=lambda:pair),{"status":"pending_remap_recorded"})
        self.assertEqual(journal.pointer(),desktop_pointer)
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT target_group_id,credential_digest FROM haos_group_pending_remap WHERE account_id=?",
                                        (account,)).fetchone(),(target_group_id,prospective.digest))
            self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",
                                        (authenticator.credential_id,)).fetchall(),[])
        self.assertEqual(ordinary.get("publishers",local)["group"],self.transfer_source_label)
        self.assertEqual(_read_guard(self.inbox.guard),card_before)

        plan=run_post("side_plan")
        self.assertEqual(plan.side_row(self.binding)[4:6],(target_group_id,self.transfer_target_label))
        # Both roles share one witnessed directory pair; each step reuses
        # the newly committed counterpart pointer rather than a stale one.
        portal_dir=PortalDirectoryProjectionJournal(gate=gate("portal","directory"),binding=self.binding,
            read_desktop=lambda:ddir,authorize=authorize,deadline=until())
        from portal.haos_card_delivery_transport import stage_reviewed_transfer_portal_side
        pdir=stage_reviewed_transfer_portal_side(self.inbox,portal_dir,connection=self.server,plan=plan,
                                                 recheck=lambda:plan,deadline=until())
        desktop_dir=DesktopDirectoryReceipts(gate=gate("desktop","directory"),binding=self.binding,
            read_pair=lambda:pdir,recheck=authorize,deadline=until())
        ddir=desktop_dir.stage_reviewed_group_remap(plan,recheck=lambda:plan)
        self.assertEqual(portal_dir.stage_reviewed_group_remap(plan,recheck=lambda:plan),pdir)
        self.assertEqual(desktop_dir.stage_reviewed_group_remap(plan,recheck=lambda:plan),ddir)
        bad=replace(plan,credential_digest="f"*64)
        with self.assertRaises(AccessDenied):
            desktop_dir.stage_reviewed_group_remap(bad,recheck=lambda:bad)
        stage_source=self.witness()
        self.inbox._stage_pending_group_remap(connection=self.server,source=stage_source,plan=plan,recheck=lambda:plan)
        after_cards=_read_guard(self.inbox.guard)
        self.inbox._stage_pending_group_remap(connection=self.server,source=stage_source,plan=plan,recheck=lambda:plan)
        self.assertEqual(_read_guard(self.inbox.guard),after_cards)
        source_before=card_store._desktop_outbox.verify()
        before_card_role=self.inbox._read_reviewed_group_card_side_stage(connection=self.server,
            source=stage_source,plan=plan,recheck=lambda:plan,marker=marker)
        with self.assertRaises((AccessDenied,OutboxQuarantined)):
            read_reviewed_group_card_side_stage(card_store,plan=plan,recheck=lambda:plan)
        result=stage_reviewed_group_card_remap(card_store,plan=plan,recheck=lambda:plan)
        self.assertEqual(result["revision"],source_before["guard_revision"]+1)
        self.assertEqual(card_store._desktop_outbox.verify()["stream_sequence"],source_before["stream_sequence"])
        self.assertEqual(stage_reviewed_group_card_remap(card_store,plan=plan,recheck=lambda:plan),result)
        self.assertEqual([tuple(row) for row in card_store.db.execute("SELECT * FROM main.d20_transfer_side_stage")],
                         [plan.side_row(self.binding)])
        self.assertEqual(_read_guard(self.inbox.guard),after_cards)
        desktop_card=read_reviewed_group_card_side_stage(card_store,plan=plan,recheck=lambda:plan)
        portal_card=self.inbox._read_reviewed_group_card_side_stage(connection=self.server,
            source=self.witness(),plan=plan,recheck=lambda:plan,marker=marker)
        desktop_dir_proof=desktop_dir.read_reviewed_group_side_stage(plan,recheck=lambda:plan)
        portal_dir_proof=portal_dir.read_reviewed_group_side_stage(plan,recheck=lambda:plan)
        with self.assertRaises(AccessDenied):
            checked_group_side_agreement(plan,(desktop_card,before_card_role,desktop_dir_proof,portal_dir_proof))
        with self.assertRaises(AccessDenied):
            checked_group_side_agreement(plan,(desktop_card,portal_card,desktop_dir_proof))
        agreement=checked_group_side_agreement(plan,(desktop_card,portal_card,desktop_dir_proof,portal_dir_proof))
        self.assertEqual(agreement["status"],"side_stages_agree_not_active")
        self.assertEqual(agreement["directory"],(ddir,pdir))
        # The exact old→target event stays disabled on the authentic D21
        # inbound adapter. Its acknowledgement is real, not an authority grant.
        receipts=(desktop_card,portal_card,desktop_dir_proof,portal_dir_proof)

        from distrikt.app.haos_reviewed_card_sender import _deliver_reviewed_disabled_stage
        from portal.haos_card_delivery_transport import receive_owned_disabled_target_frames
        from desktop_outbox import delivery_high

        source_before=outbox.verify()["stream_sequence"]
        with ThreadPoolExecutor(max_workers=1) as pool:
            receiving=pool.submit(receive_owned_disabled_target_frames,self.server,
                inbox_for_marker=lambda _:self.inbox,plan=plan,prior_marker=marker,recheck=lambda:plan,
                authorize=authorize,compare_versions=lambda:marker,deadline=until())
            delivered=_deliver_reviewed_disabled_stage(card_store,ordinary,(admins,token,local),plan,receipts,
                peers=self.desktop,connection=self.client,credential_id=self.credential,witness_key=self.witness_key,
                authorize=lambda:self.desktop.authorize_transport(self.client,self.credential),compare=lambda:marker,
                recheck=lambda:plan,deadline=until())
            receiving.result(timeout=5)
        self.assertEqual(delivered,{"status":"disabled_target_delivered"})
        sequence=source_before+1
        self.assertEqual(delivery_high(outbox.db),sequence)
        event=json.loads(outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",(sequence,)).fetchone()[0])
        self.assertEqual((event["event_type"],event["payload"]["enabled"]),("authorization.snapshot",False))

        from distrikt.app.haos_card_workspace import read_acknowledged_disabled_target
        from portal.haos_peer_transport import checked_disabled_target_agreement

        def read_desktop():
            return read_acknowledged_disabled_target(card_store,plan=plan,event=event,recheck=lambda:plan)

        def read_current():
            return (read_desktop(),self.inbox._read_acknowledged_disabled_target(
                connection=self.server,source=self.witness(),plan=plan,event=event,recheck=lambda:plan,marker=marker),
                (desktop_dir.read_reviewed_group_side_stage(plan,recheck=lambda:plan),
                 portal_dir.read_reviewed_group_side_stage(plan,recheck=lambda:plan)))

        dack,pack,directory=read_current()
        self.assertEqual(checked_disabled_target_agreement(plan,dack,pack,directory,read_current=read_current)["status"],
                         "disabled_target_acknowledged_not_active")
        with self.assertRaises(AccessDenied):
            checked_disabled_target_agreement(plan,dack,pack,directory[:1],read_current=read_current)
        with self.assertRaises(AccessDenied):
            checked_disabled_target_agreement(plan,replace(dack,side=desktop_card),
                replace(pack,side=replace(portal_card,old_card_revision=None)),directory,read_current=read_current)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT enabled,auth_revision FROM accounts WHERE account_id=?",(account,)).fetchone(),
                             (0,portal_card.old_card_revision+1))
            self.assertEqual(db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone(),
                             (target_group_id,))
            self.assertEqual(db.execute("SELECT old_group_id FROM d21_transfer_admission_fence WHERE account_id=?",
                                        (account,)).fetchone(),(group,))
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",
                                        (authenticator.credential_id,)).fetchall(),[])

        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM transfer_group_side_stage").fetchall(),
                             [plan.side_row(self.binding)])
            self.assertEqual(db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",
                                        (publisher,)).fetchone(),(target_group_id,))
            self.assertEqual(db.execute("SELECT account_id FROM d21_transfer_admission_fence").fetchall(),[(account,)])
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",
                                        (authenticator.credential_id,)).fetchall(),[])

        from distrikt.app.haos_reviewed_card_sender import _deliver_reviewed_active_stage
        from portal.haos_card_delivery_transport import receive_owned_active_target_frames
        from distrikt.app.haos_card_workspace import read_acknowledged_active_target
        from portal.haos_peer_transport import checked_active_target_agreement

        with ThreadPoolExecutor(max_workers=1) as pool:
            receiving=pool.submit(receive_owned_active_target_frames,self.server,
                inbox_for_marker=lambda _:self.inbox,plan=plan,prior_marker=marker,directory=portal_dir,
                recheck=lambda:plan,authorize=authorize,compare_versions=lambda:marker,deadline=monotonic()+5)
            try:
                delivered=_deliver_reviewed_active_stage(card_store,ordinary,(admins,token,local),plan,marker=marker,
                    peers=self.desktop,connection=self.client,credential_id=self.credential,witness_key=self.witness_key,
                    authorize=lambda:(self.desktop.authorize_transport(self.client,self.credential),self.binding)[1],
                    compare=lambda:marker,
                    recheck=lambda:plan,deadline=monotonic()+5,directory_gate=gate("desktop","directory"),_terminal=True)
            except TimeoutError:
                receiving.result(timeout=1)
                raise
            activated=receiving.result(timeout=5)
        self.assertEqual(delivery_high(outbox.db),sequence+1)
        successor=json.loads(outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",(sequence+1,)).fetchone()[0])
        self.assertEqual((successor["payload"]["account_id"],successor["payload"]["group_id"],
                          successor["payload"]["auth_revision"],successor["payload"]["enabled"]),
                         (account,target_group_id,event["payload"]["auth_revision"]+1,True))

        def read_directory():
            return (desktop_dir.read_reviewed_group_side_stage(plan,recheck=lambda:plan),
                    portal_dir.read_reviewed_group_side_stage(plan,recheck=lambda:plan))

        def read_desktop_active():
            return read_acknowledged_active_target(card_store,plan=plan,event=successor,recheck=lambda:plan,predecessor=dack)

        def read_active():
            return (read_desktop_active(),self.inbox._read_acknowledged_active_target(connection=self.server,
                source=self.witness(),plan=plan,event=successor,recheck=lambda:plan,marker=marker,predecessor=pack),
                read_directory())

        left,right,final_directory=read_active()
        self.assertEqual(checked_active_target_agreement(plan,left,right,final_directory,read_current=read_active)["status"],
                         "active_target_cards_agree_no_ordinary_credential")
        with self.assertRaises(AccessDenied):
            checked_active_target_agreement(plan,replace(left,predecessor=replace(dack,commit_id=left.commit_id)),
                                            right,final_directory,read_current=read_active)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT enabled,auth_revision FROM accounts WHERE account_id=?",(account,)).fetchone(),
                             (1,successor["payload"]["auth_revision"]))
            self.assertEqual(db.execute("SELECT old_group_id FROM d21_transfer_admission_fence WHERE account_id=?",
                                        (account,)).fetchone(),(group,))
        with paccount.open() as db:
            self.assertEqual(db.execute("SELECT enabled FROM accounts WHERE account_id=?",(account,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",
                                        (authenticator.credential_id,)).fetchall(),[])

        from distrikt.app.haos_reviewed_card_sender import _finish_reviewed_target_account
        from portal.haos_card_delivery_transport import finish_owned_target_account

        terminal_broker=HAOSAccessScopeBroker()
        with open_haos_account_runtime(paccount,portal_gate,read_desktop=journal.pointer,
            verify_desktop_decision=lambda *_:False,freshness_for=lambda *_:None,scope_broker=terminal_broker,
            _reviewed_transfer_browser=True) as owner_runtime:
            deadline=monotonic()+5

            def recheck_old_selection():
                # Match the mounted Desktop callback: the selection and
                # pre-publication witnessed pointer must still be original.
                self.assertEqual(ordinary.get("publishers",local)["group"],self.transfer_source_label)
                self.assertEqual(journal.pointer(),plan.retired.scope.desktop_pointer)
                return plan

            def serve_scope(expected_target):
                current=terminal_broker._pending.pointer
                dcurrent=journal.pointer()
                client,desktop=socketpair()
                with ThreadPoolExecutor(max_workers=1) as pool,client,desktop:
                    response=pool.submit(_answer_desktop_scope,desktop,authorize=lambda:pair,journal=journal,
                        store=ordinary,binding=pair,gate=acct_gate,current=dcurrent,portal=current,
                        deadline=deadline,expected_target=expected_target)
                    with terminal_broker.claim() as task:
                        _query_desktop_scope(client,task,authorize=lambda:pair,portal_pointer=terminal_broker.claimed_pointer,
                            current=current,peer=dcurrent,identity=(pair.portal_id,pair.epoch_id),deadline=deadline)
                    response.result(timeout=4)
                return True

            with ThreadPoolExecutor(max_workers=1) as pool:
                finishing=pool.submit(finish_owned_target_account,self.server,runtime=owner_runtime,
                    inbox_for_marker=lambda _:self.inbox,plan=plan,activated=activated,directory=portal_dir,
                    authorize=authorize,compare_versions=lambda:marker,deadline=deadline)
                try:
                    finished=_finish_reviewed_target_account(card_store,ordinary,(admins,token,local),plan,delivered,
                        connection=self.client,authorize=lambda:(self.desktop.authorize_transport(self.client,self.credential),self.binding)[1],
                        compare=lambda:marker,recheck=recheck_old_selection,deadline=deadline,owner=journal,account_gate=acct_gate,
                        serve_scope=serve_scope)
                except TimeoutError:
                    finishing.result(timeout=1)
                    raise
                finishing.result(timeout=5)
                self.assertEqual(finished,{"status":"reviewed_target_credential_published"})
        terminal_broker.close()
        result=journal.read_portal_access(ordinary,account_id=account,gate=acct_gate,
            read_portal=lambda:portal_account_pointer(paccount),deadline=until())
        self.assertEqual((result.account_id,result.publisher_id,result.group_id,result.revision,result.enabled),
                         (account,publisher,target_group_id,plan.retired.scope.revision+1,True))
        self.assertEqual(ordinary.get("publishers",local)["group"],self.transfer_target_label)
        desktop_pointer=journal.pointer()
        acct_pointer=portal_account_pointer(paccount)
        cold_store=HAOSAccountStore(registry)
        with cold_store.open() as db:
            self.assertEqual(db.execute("SELECT enabled,auth_revision FROM accounts WHERE account_id=?",
                                        (account,)).fetchone(),(1,result.revision))
            self.assertEqual(db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",
                                        (publisher,)).fetchone(),(target_group_id,))
            self.assertEqual(db.execute("SELECT revision,revoked FROM b12_credentials WHERE credential_id=?",
                                        (b"fictional-existing-key",)).fetchone(),(1,1))
            self.assertEqual(db.execute("SELECT revision,revoked FROM b12_credentials WHERE credential_id=?",
                                        (authenticator.credential_id,)).fetchone(),(result.revision,0))

        from time import sleep
        from types import SimpleNamespace
        from portal.haos_access_scope_broker import HAOSAccessScopeBroker
        from portal.haos_login import open_haos_login
        from portal.haos_login_keys import initialize_keys
        from test_portal_content_encryption import Client
        from test_portal_passkeys import denied

        broker=HAOSAccessScopeBroker()
        self.addCleanup(broker.close)
        now=lambda:datetime.now(timezone.utc)
        with open_haos_login(cold_store,verify_desktop_decision=lambda *_:False,freshness_for=lambda *_:None,
            gate=portal_gate,read_desktop=journal.pointer,scope_broker=broker,clock=now) as (login,_):
            browser=Client(SimpleNamespace(transport=login,clock=now))
            browser.begin()

            def peer():
                with ExitStack() as claimed:
                    deadline=monotonic()+3
                    while True:
                        try:
                            task=claimed.enter_context(broker.claim())
                            break
                        except AccessDenied:
                            if monotonic()>=deadline:
                                raise
                            sleep(.01)
                    current=broker.claimed_pointer()
                    observed,accept=task
                    def verify_scope(value):
                        if observed==account:
                            self.assertEqual((value.group_id,value.revision,value.enabled),
                                             (target_group_id,result_access.revision,True))
                        else:
                            self.assertIsNone(value)
                        accept(value)
                    task=(observed,verify_scope)
                    client,desktop=socketpair()
                    with ThreadPoolExecutor(max_workers=1) as pool,client,desktop:
                        result=pool.submit(_answer_desktop_scope,desktop,authorize=lambda:pair,journal=journal,
                            store=ordinary,binding=pair,gate=acct_gate,current=desktop_pointer,portal=current,deadline=deadline)
                        _query_desktop_scope(client,task,authorize=lambda:pair,portal_pointer=broker.claimed_pointer,
                            current=current,peer=desktop_pointer,identity=(pair.portal_id,pair.epoch_id),deadline=deadline)
                        result.result(timeout=4)

            def send(operation,body):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    waiting=pool.submit(peer)
                    response=browser.send(operation,body)
                    waiting.result(timeout=4)
                    return response

            from contextlib import ExitStack
            result_access=result
            options=send("auth.options",{"account_id":account})
            self.assertEqual(options["kind"],"authentication")
            self.assertEqual(options["publicKey"]["allowCredentials"],
                [{"type":"public-key","id":p.b64(authenticator.credential_id)}])
            obsolete=authenticator.respond(options)
            obsolete["id"]=obsolete["rawId"]=p.b64(b"fictional-existing-key")
            self.assertTrue(denied(send("auth.complete",{"credential":obsolete})))
            options=send("auth.options",{"account_id":account})
            self.assertEqual(send("auth.complete",{"credential":authenticator.respond(options)})["kind"],"authenticated")
            self.assertEqual(send("session.logout",{}),{"closed":True})


    def test_d66_targeted_desktop_old_scope_custody_read(self):
        from haos_card_offer import CardOfferCandidate
        account,publisher = self.accounts[0]
        with closing(sqlite3.connect(self.path)) as db:
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()
        from distrikt.app.haos_card_workspace import _old_group_card_rows
        outbox = self.store._desktop_outbox
        with outbox.lock:
            outbox.verify()
            self.assertEqual(_old_group_card_rows(outbox.db,account=account,publisher=publisher),
                             {"cards_pending":True,"card_ib_pending":False})
        local, = [item["id"] for item in self.store.all("loans") if item["card_id"] == self.physical]
        self.store.mutate("loan.finish",{"id":local,"date":date.today().isoformat(),"complete":False})
        with outbox.lock:
            before = outbox.verify()
            self.assertEqual(_old_group_card_rows(outbox.db,account=account,publisher=publisher),
                             {"cards_pending":False,"card_ib_pending":False})
            self.assertEqual(outbox.verify(),before)
        candidate = CardOfferCandidate(self.digital,account,publisher,group,self.store.revision)
        with self.store.transaction():
            outbox.stage_targeted_assignment(self.store,candidate,expected_revision=1,
                                             paper_removed=True,authorization_revision=1)
        with outbox.lock:
            before = outbox.verify()
            self.assertEqual(_old_group_card_rows(outbox.db,account=account,publisher=publisher),
                             {"cards_pending":True,"card_ib_pending":False})
            self.assertEqual(outbox.verify(),before)

    def test_d66_targeted_desktop_persists_recipient_and_blocks_legacy_export(self):
        from distrikt.app.haos_card_workspace import _old_group_card_rows
        from haos_card_offer import CardOfferCandidate
        from distrikt.app.assignment_sync import read_targeted_synthetic_offer
        from portal.haos_peer_transport import _read
        from time import monotonic
        from portal.haos_targeted_reservation import (decode_recipient_binding, encode_targeted_offer,
                                                       decode_targeted_offer)

        account, publisher = self.accounts[0]
        with closing(sqlite3.connect(self.path)) as db:
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?", (publisher,)).fetchone()
        candidate = CardOfferCandidate(self.digital, account, publisher, group, self.store.revision)
        with self.assertRaises((OutboxQuarantined,ValueError)), self.store.transaction():
            self.store._desktop_outbox.stage_targeted_assignment(self.store, candidate,
                expected_revision=1, paper_removed=False, authorization_revision=1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM main.d20_targeted_recipients").fetchone()[0],0)
        with self.store.transaction():
            self.store._desktop_outbox.stage_targeted_assignment(self.store, candidate,
                expected_revision=1, paper_removed=True, authorization_revision=1)
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root, contract_version=self.CONTRACT_VERSION)
        self.assertEqual(self.store.db.execute("SELECT ownership FROM main.d20_cards WHERE local_id=?",
                                              (self.digital,)).fetchone()[0], "reserved")
        outbox = self.store._desktop_outbox
        with outbox.lock:
            outbox.verify()
            self.assertEqual(_old_group_card_rows(outbox.db,account=account,publisher=publisher),
                             {"cards_pending":True,"card_ib_pending":False})
        first, last, raw = self.store.db.execute("""SELECT first_sequence,grant_sequence,binding
            FROM main.d20_targeted_recipients""").fetchone()
        self.assertEqual((first,last), (1,3))
        recipient = decode_recipient_binding(raw)
        self.assertEqual((recipient.account_id,recipient.publisher_id,recipient.group_id),
                         (account,publisher,group))
        message = read_targeted_synthetic_offer(self.store,self.desktop,self.client,self.credential)
        self.client.sendall(message)
        incoming = bytes(_read(self.server, len(message), monotonic()+2))
        received, batch = decode_targeted_offer(incoming)
        self.assertEqual(received, recipient)
        self.assertEqual((batch["from_sequence"],batch["to_sequence"]), (first,last))
        self.assertEqual([event["event_type"] for event in batch["events"]],
                         ["reservation.freeze","card.projection.upsert","reservation.grant"])
        with self.assertRaises((AccessDenied,ValueError)):
            encode_targeted_offer(replace(received,generation=received.generation+1),batch)
        changed = copy.deepcopy(batch)
        changed["events"][1]["payload"]["card_id"] = uid()
        with self.assertRaises(AccessDenied):
            encode_targeted_offer(received,changed)
        self.assertEqual(read_targeted_synthetic_offer(self.store,self.desktop,self.client,self.credential),message)
        self.assertEqual(d20_guard.delivery_high(self.store.db),0)
        for limit in (1,3):
            with self.assertRaises((OutboxQuarantined,ValueError)):
                read_synthetic_batch(self.store,self.desktop,self.client,self.credential,limit=limit)
        with self.assertRaises((OutboxQuarantined,ValueError)):
            self.witness()  # A legacy proof snapshot cannot drop the recipient.
        outbox = self.store._desktop_outbox
        with self.assertRaises((OutboxQuarantined,ValueError)):
            d20_guard.journal_batch(outbox.db,outbox.verify(),3,3)

        from server import Server
        with Server(("127.0.0.1",0),self.store) as desktop_ui:
            self.assertNotIn("portal_card_delivery",desktop_ui.app_state())
            accounts = desktop_ui.accounts
            accounts.bootstrap("TEST Admin","TEST-Password-12345")
            admin = accounts.login("TEST Admin","TEST-Password-12345","test-admin")
            role = accounts.save_role(admin,"TEST Reader",["cards.view","loans.view"])
            accounts.save_user(admin,"TEST Reader",[role],password="TEST-Password-54321")
            reader = accounts.login("TEST Reader","TEST-Password-54321","test-reader")
            self.assertEqual(desktop_ui.app_state(admin)["portal_card_delivery"],
                             {self.digital:"awaiting_receipt"})
            self.assertNotIn("portal_card_delivery",desktop_ui.app_state(reader))

        from distrikt.app.assignment_sync import (accept_synthetic_ack,
            prepare_synthetic_exchange, prepare_targeted_synthetic_exchange)
        from portal.targeted_card_delivery import verified_reservation_recipient

        source = CommittedSource.capture(store=self.store,desktop=self.desktop,connection=self.client,
            registry=self.registry,binding=self.binding,credential_id=self.credential,
            desktop_stream=self.dstream,portal_stream=self.pstream,accounts=self.accounts,
            ib_enabled=self.ib_enabled,targeted=message)
        ids = dict(desktop_id=self.binding.desktop_id,installation_id=self.binding.portal_id,
                   epoch_id=self.binding.epoch_id)
        target = verified_reservation_recipient(recipient,grant=batch["events"][-1]["payload"],
                                                freshness=source.freshness,**ids)
        self.inbox = SyntheticInbox(self.path,self.registry,self.binding,self.credential,self.dstream,
            self.pstream,witness_key=self.witness_key,tls=self.tls,
            synthetic_ib_enabled=self.ib_enabled,trusted_recipient=lambda *_: target)
        self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
        request = _pack(self.exchange(source,1,3))
        with self.assertRaises((OutboxQuarantined,ValueError)):
            prepare_synthetic_exchange(self.store,self.desktop,self.client,self.credential,request,
                                       witness_key=self.witness_key)
        attempt = prepare_targeted_synthetic_exchange(self.store,self.desktop,self.client,self.credential,
                                                       request,message,witness_key=self.witness_key)
        reply = self.inbox.receive_targeted(request,incoming,connection=self.server,source=source)
        self.assertEqual(d20_guard.delivery_high(self.store.db),0)  # Lost response is not a delivery.
        self.assertEqual(self.inbox.receive_targeted(request,incoming,connection=self.server,source=source),reply)
        with self.assertRaises(AccessDenied):
            self.inbox.committed_receipt(request,reply,connection=self.server)
        wrong = encode_targeted_offer(replace(recipient,account_id=uid()),batch)
        with self.assertRaises(AccessDenied):
            self.inbox.committed_targeted_receipt(request,reply,wrong,connection=self.server)
        receipt = self.inbox.committed_targeted_receipt(request,reply,incoming,connection=self.server)
        self.assertEqual(receipt["proof"]["targeted_offer_sha256"],hashlib.sha256(message).hexdigest())
        self.server.sendall(reply)
        response = self.read_exact(self.client,len(reply))
        ack = accept_synthetic_ack(attempt,response,receipt)
        self.assertEqual(ack["contiguous_sequence"],3)
        self.assertEqual(accept_synthetic_ack(attempt,response,receipt),ack)
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)
        self.assertEqual(d20_guard.delivery_high(self.store.db),3)
        with Server(("127.0.0.1",0),self.store) as desktop_ui:
            admin = desktop_ui.accounts.login("TEST Admin","TEST-Password-12345","test-reopened")
            self.assertEqual(desktop_ui.app_state(admin)["portal_card_delivery"],
                             {self.digital:"portal_received"})
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM main.d21_delivery").fetchone()[0],1)
        self.assertEqual(self.store.db.execute("SELECT ownership FROM main.d20_cards WHERE local_id=?",
                                              (self.digital,)).fetchone()[0],"reserved")

    @unittest.skipUnless(os.environ.get("LTM_G41_WORKERD")=="1","requires independent workerd witness")
    def test_d66_targeted_desktop_second_witnessed_span(self):
        from haos_card_offer import CardOfferCandidate
        from distrikt.app.assignment_sync import (read_targeted_synthetic_offer,
             accept_synthetic_ack,prepare_targeted_synthetic_exchange)
        from portal.assignment_inbox import _read_guard
        from portal.haos_targeted_reservation import decode_targeted_offer
        from portal.targeted_card_delivery import verified_reservation_recipient
        from scripts.ltm2_fictional_pair_marker import open_pair_marker
        from scripts.ltm2_fictional_next_card import prepare_fictional_next_receipt,adopt_fictional_next_receipt

        marker_dir = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="second-span-witness-")))
        marker = self.enterContext(open_pair_marker(marker_dir,independent_of=(self.root,self.folder)))
        outbox = self.store._desktop_outbox
        marker.provision(outbox.verify(),_read_guard(self.inbox.guard))
        outbox._fixture_marker = marker.participant("desktop")
        proof_by_scope = {}
        self.inbox = SyntheticInbox(self.path,self.registry,self.binding,self.credential,self.dstream,self.pstream,
            witness_key=self.witness_key,tls=self.tls,synthetic_ib_enabled=self.ib_enabled,
            fixture_marker=marker.participant("portal"),
            trusted_recipient=lambda source,card_id,generation,*rest:proof_by_scope.get((card_id,generation)))

        account,publisher = self.accounts[0]
        with closing(sqlite3.connect(self.path)) as db:
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()
        ids = dict(desktop_id=self.binding.desktop_id,installation_id=self.binding.portal_id,
                   epoch_id=self.binding.epoch_id)

        def prepare(local):
            candidate = CardOfferCandidate(local,account,publisher,group,self.store.revision)
            with self.store.transaction():
                outbox.stage_targeted_assignment(self.store,candidate,
                    expected_revision=1,paper_removed=True,authorization_revision=1)
            raw = read_targeted_synthetic_offer(self.store,self.desktop,self.client,self.credential)
            target,batch = decode_targeted_offer(raw)
            source = CommittedSource.capture(store=self.store,desktop=self.desktop,connection=self.client,
                registry=self.registry,binding=self.binding,credential_id=self.credential,
                desktop_stream=self.dstream,portal_stream=self.pstream,accounts=self.accounts,
                ib_enabled=self.ib_enabled,targeted=raw,next_targeted_span=batch["from_sequence"]>1)
            proof_by_scope[target.card_id,target.generation] = verified_reservation_recipient(
                target,grant=batch["events"][-1]["payload"],freshness=source.freshness,**ids)
            self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
            request = _pack(self.exchange(source,batch["from_sequence"],batch["to_sequence"]))
            attempt = prepare_targeted_synthetic_exchange(self.store,self.desktop,self.client,self.credential,
                request,raw,witness_key=self.witness_key)
            return raw,target,batch,source,request,attempt

        def deliver_offer(raw,source,request):
            self.client.sendall(raw+request)
            wire = self.read_exact(self.server,len(raw))
            observed_request = self.read_exact(self.server,len(request))
            reply = self.inbox.receive_targeted(observed_request,wire,connection=self.server,source=source)
            receipt = self.inbox.committed_targeted_receipt(observed_request,reply,wire,connection=self.server)
            self.server.sendall(reply)
            return self.read_exact(self.client,len(reply)),receipt

        raw,first,batch,source,request,attempt = prepare(self.digital)
        reply,receipt = deliver_offer(raw,source,request)
        first_ack = accept_synthetic_ack(attempt,reply,receipt)
        self.assertEqual(first_ack["contiguous_sequence"],3)
        first_loan = self.domain(source,"claim",evidence=self.claim_evidence(source,batch["events"][1]["payload"]))
        self.assertEqual(adopt_portal_poll(*self.d23_poll(source))["contiguous_sequence"],1)
        first_desktop_loan = self.store.active_loan(self.digital)
        self.assertIsNotNone(first_desktop_loan)
        first_portal_loan = self.snapshot_portal()["c64_loans"]
        first_binding = self.store.db.execute("""SELECT binding FROM main.d20_targeted_recipients
                                               WHERE first_sequence=1""").fetchone()[0]
        old_reply,old_receipt = reply,receipt

        second_raw,second,second_batch,second_source,second_request,second_attempt = prepare(self.digital_cards[1])
        self.assertNotEqual(first.card_id,second.card_id)
        self.assertEqual((second_batch["from_sequence"],second_batch["to_sequence"]),(4,6))
        with self.assertRaises((OutboxQuarantined,ValueError)):
            CommittedSource.capture(store=self.store,desktop=self.desktop,connection=self.client,
                registry=self.registry,binding=self.binding,credential_id=self.credential,
                desktop_stream=self.dstream,portal_stream=self.pstream,accounts=self.accounts,
                ib_enabled=self.ib_enabled,targeted=second_raw)
        prepared = prepare_fictional_next_receipt(self.store,self.desktop,self.client,self.credential,
            second_request,second_raw,witness_key=self.witness_key,inbox=self.inbox,marker=marker,previous_span=1)
        before = self.snapshot_portal()
        with self.assertRaises((OutboxQuarantined,ValueError)):
            accept_synthetic_ack(second_attempt,old_reply,old_receipt)
        self.assertEqual(self.snapshot_portal(),before)
        second_reply,second_receipt = deliver_offer(second_raw,second_source,second_request)
        self.assertEqual(d20_guard.delivery_high(self.store.db),3)
        with self.assertRaises(OutboxQuarantined):
            adopt_fictional_next_receipt(prepared,old_reply,old_receipt)
        self.assertEqual(adopt_fictional_next_receipt(prepared,second_reply,second_receipt)["contiguous_sequence"],6)
        with self.assertRaises(OutboxQuarantined):
            adopt_fictional_next_receipt(prepared,second_reply,second_receipt)
        self.assertEqual(self.snapshot_portal()["c64_loans"],first_portal_loan)
        self.assertEqual(self.store.active_loan(self.digital),first_desktop_loan)
        self.assertEqual(self.store.db.execute("""SELECT binding FROM main.d20_targeted_recipients
             WHERE first_sequence=1""").fetchone()[0],first_binding)
        self.assertEqual([x["card_id"] for x in self.domain(second_source,"mine")["assignments"]],[first.card_id])
        self.assertEqual([x["card_id"] for x in self.domain(second_source,"available")["cards"]],[second.card_id])
        self.assertEqual(self.domain(second_source,"available",index=1),{"cards":[]})
        self.assertEqual(self.domain(second_source,"mine",index=1),{"assignments":[]})
        second_evidence = self.claim_evidence(second_source,second_batch["events"][1]["payload"])
        second_loan = self.domain(second_source,"claim",evidence=second_evidence)
        self.assertNotEqual(second_loan["loan_id"],first_loan["loan_id"])
        self.assertEqual(adopt_portal_poll(*self.d23_poll(second_source))["contiguous_sequence"],2)
        self.assertEqual(self.store.active_loan(self.digital),first_desktop_loan)
        self.assertIsNotNone(self.store.active_loan(self.digital_cards[1]))
        self.assertEqual(marker._pair["desktop"]["revision"],outbox.verify()["guard_revision"])
        self.assertEqual(marker._pair["portal"]["revision"],_read_guard(self.inbox.guard)["state"]["revision"])
        self.assertEqual(first_loan["card_id"],first.card_id)
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root,contract_version="2.0.0",
            fixture_marker=marker.participant("desktop"))
        self.assertEqual(self.store.active_loan(self.digital),first_desktop_loan)
        self.assertIsNotNone(self.store.active_loan(self.digital_cards[1]))
        self.assertEqual(d20_guard.delivery_high(self.store.db),6)
        self.assertEqual(self.store.db.execute("""SELECT count(*) FROM main.d23_inbox
            WHERE json_extract(envelope,'$.event_type')='digital.claim'""").fetchone()[0],2)

    def test_d66_c65_targeted_card_requires_exact_recipient_before_list_and_claim(self):
        from portal.haos_targeted_reservation import (TargetedReservationBinding,
            encode_recipient_binding, decode_recipient_binding, encode_targeted_offer)
        from portal.targeted_card_delivery import verified_reservation_recipient

        self.stage(self.digital, digital=True)
        source = self.witness()
        hello = self.sync_message("/v1/sync/hello", {"state":source.hello_state()})
        self.deliver(source, hello)
        data = source.snapshot["events"][1]["payload"]
        account, publisher = self.accounts[0]
        with closing(sqlite3.connect(self.path)) as db:
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?", (publisher,)).fetchone()
        binding = dict((k, data[k]) for k in ("card_id", "generation", "handover_id",
                                               "card_revision", "projection_revision"))
        ids = dict(desktop_id=self.binding.desktop_id, installation_id=self.binding.portal_id,
                   epoch_id=self.binding.epoch_id)
        frame = TargetedReservationBinding(**ids, **binding, account_id=account, publisher_id=publisher,
                                           group_id=group, authorization_revision=1)
        raw = encode_recipient_binding(frame)
        # Test-only handoff over the authenticated local peer socket. Normal
        # D21 framing is unchanged; production must journal this separately.
        from portal.haos_peer_transport import _read
        from time import monotonic
        self.client.sendall(raw)
        from_peer = bytes(_read(self.server, len(raw), monotonic() + 2))
        self.assertEqual(decode_recipient_binding(from_peer), frame)
        for malformed in (raw + b" ", raw[:-1] + b',"name":"TEST"}',
                          raw[:-1] + b',"generation":1}', raw.replace(b'"generation":1', b'"generation":true')):
            with self.assertRaises((AccessDenied, ValueError)):
                decode_recipient_binding(malformed)
        with self.assertRaises(AccessDenied):
            frame.match_grant(binding, **dict(ids, epoch_id=uid()))
        with self.assertRaises(AccessDenied):
            frame.match_grant(dict(binding, generation=binding["generation"]+1), **ids)
        target = verified_reservation_recipient(decode_recipient_binding(from_peer), grant=binding,
                                                freshness=source.freshness, **ids)
        states = [None]
        def new_receiver():
            return SyntheticInbox(self.path,self.registry,self.binding,self.credential,
                self.dstream,self.pstream,witness_key=self.witness_key,tls=self.tls,
                synthetic_ib_enabled=True, trusted_recipient=lambda *_: states[0])

        self.inbox = new_receiver()
        original = self.snapshot_portal()
        exchange = self.exchange(source, 1, 3)
        request = _pack(exchange)
        offer = encode_targeted_offer(frame,exchange["body"]["batch"])
        with self.assertRaises(AccessDenied):
            self.inbox.receive(request,endpoint=exchange["endpoint"],connection=self.server,source=source)
        with self.assertRaises(AccessDenied):
            self.inbox.receive_targeted(request,offer,connection=self.server,source=source)
        self.assertEqual(self.snapshot_portal(), original)
        states[0] = target
        changed = encode_targeted_offer(replace(frame,account_id=uid()),exchange["body"]["batch"])
        with self.assertRaises(AccessDenied):
            self.inbox.receive_targeted(request,changed,connection=self.server,source=source)
        self.client.sendall(offer)
        wire = bytes(_read(self.server, len(offer), monotonic()+2))
        ack = self.inbox.receive_targeted(request,wire,connection=self.server,source=source)
        self.assertEqual(_load(ack)["result"]["ack"]["contiguous_sequence"],3)
        self.inbox = new_receiver()
        self.assertEqual(self.inbox.receive_targeted(request,wire,connection=self.server,source=source),ack)
        with self.assertRaises(AccessDenied):
            self.inbox.receive_targeted(request,changed,connection=self.server,source=source)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("""SELECT account_id,publisher_id,group_id,authorization_revision
                FROM c64_reservation_recipients""").fetchall(), [(account,publisher,group,1)])
        for invalid in (None, replace(target, generation=target.generation+1),
                        replace(target, handover_id=uid()), replace(target, group_id=uid()),
                        replace(target, authorization_revision=2),
                        replace(target, freshness=replace(source.freshness, expires_at=self.inbox.clock()))):
            states[0] = invalid
            self.assertEqual(self.domain(source, "available"), {"cards":[]})
            with self.assertRaises(AccessDenied):
                self.domain(source, "claim", evidence=self.claim_evidence(source,data))
        other_account, other_publisher = self.accounts[1]
        with closing(sqlite3.connect(self.path)) as db:
            other_group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",
                                      (other_publisher,)).fetchone()
        states[0] = replace(target, account_id=other_account, publisher_id=other_publisher,
                           group_id=other_group)
        self.assertEqual(self.domain(source, "available", index=1), {"cards":[]})
        states[0] = target
        self.assertEqual(self.domain(source, "available", index=1), {"cards":[]})
        with self.assertRaises(AccessDenied):
            self.domain(source, "claim", index=1, evidence=self.claim_evidence(source,data))
        self.assertEqual(len(self.domain(source, "available")["cards"]), 1)
        evidence = self.claim_evidence(source,data)
        claimed = self.domain(source, "claim", evidence=evidence)
        self.assertEqual(self.domain(source, "claim", evidence=evidence), claimed)
        self.assertEqual(self.domain(source, "available"), {"cards":[]})

    def test_d66_c65_targeted_offer_fence_blocks_new_old_recipient_without_blocking_others(self):
        from portal.haos_peer_transport import GroupIntentQuery, VerifiedDesktopScope, VerifiedGroupIntent
        from portal.haos_version_gate import VersionPointer
        from portal.haos_targeted_reservation import TargetedReservationBinding, encode_targeted_offer
        from portal.targeted_card_delivery import verified_reservation_recipient

        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
        exchange = self.exchange(source,1,3)
        data = source.snapshot["events"][1]["payload"]
        definition = {k:data[k] for k in ("card_id","generation","handover_id","card_revision","projection_revision")}
        ids = dict(desktop_id=self.binding.desktop_id,installation_id=self.binding.portal_id,epoch_id=self.binding.epoch_id)
        states=[]
        self.inbox = SyntheticInbox(self.path,self.registry,self.binding,self.credential,
                self.dstream,self.pstream,witness_key=self.witness_key,tls=self.tls,
                synthetic_ib_enabled=True,trusted_recipient=lambda *_:states[-1])
        pair = replace(self.binding,contract_version="1.0.0")

        def record(index):
            account,publisher=self.accounts[index]
            with closing(sqlite3.connect(self.path)) as db:
                group,=db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()
            return TargetedReservationBinding(**ids,**definition,account_id=account,publisher_id=publisher,
                                              group_id=group,authorization_revision=1)

        def fence(frame):
            scope=VerifiedDesktopScope(frame.account_id,frame.publisher_id,frame.group_id,1,True,pair.portal_id,
                                       pair.epoch_id,VersionPointer("desktop",3,"a"*64),binding=pair)
            intent=VerifiedGroupIntent(scope,GroupIntentQuery(scope.publisher_id,scope.group_id,1,"TEST-SYD"),
                                       3,VersionPointer("portal",1,"b"*64))
            self.inbox._fence_transfer_admission(connection=self.server,source=source,intent=intent,recheck=lambda:scope)

        def offer(frame):
            states.append(verified_reservation_recipient(frame,grant=definition,freshness=source.freshness,**ids))
            return self.inbox.receive_targeted(_pack(exchange),encode_targeted_offer(frame,exchange["body"]["batch"]),
                connection=self.server,source=source)

        old=record(0)
        fence(old)
        before=self.snapshot_portal()
        with self.assertRaises(AccessDenied):
            offer(old)
        self.assertEqual(self.snapshot_portal(),before)
        other=record(1)
        accepted=offer(other)
        self.assertEqual(_load(accepted)["result"]["ack"]["contiguous_sequence"],3)
        fence(other)
        self.assertEqual(offer(other),accepted)

    def test_first_sync_physical_update_freeze_projection_grant_and_exclusive_claim(self):
        self.stage(self.physical)
        source = self.witness()
        hello = self.sync_message("/v1/sync/hello",{"state":source.hello_state()})
        self.assertEqual(_load(self.deliver(source,hello))["result"]["outcome"],"ready")
        result = _load(self.deliver(source,self.exchange(source,1,1),adopt=True))
        self.assertEqual(result["result"]["ack"]["contiguous_sequence"],1)
        original = self.domain(source,"mine")["assignments"][0]
        self.assertEqual(original["name"],"TEST-D21-PHYSICAL")
        with self.store.transaction():
            card = self.store.require("cards",self.physical)
            card["name"] = "TEST-D21-UPDATED"
            self.store.put("cards",card)
        self.stage(self.physical)
        source = self.witness()
        result = _load(self.deliver(source,self.exchange(source,2,3),adopt=True))
        self.assertEqual(result["result"]["ack"]["contiguous_sequence"],3)
        current = self.domain(source,"mine")["assignments"][0]
        self.assertEqual(current["name"],"TEST-D21-UPDATED")
        self.assertEqual(current["loan_id"],original["loan_id"])
        self.assertGreater(current["card_revision"],original["card_revision"])
        self.stage(self.digital,digital=True)
        source = self.witness()
        for seq in (4,5):
            self.deliver(source,self.exchange(source,seq,seq),adopt=True)
            self.assertEqual(self.domain(source,"available"),{"cards":[]})
        self.deliver(source,self.exchange(source,6,6),adopt=True)
        self.assertIsNone(read_synthetic_batch(self.store,self.desktop,self.client,self.credential))
        self.assertEqual(self.deliver(source,hello),_pack(_load(self.deliver(source,hello))))
        # Frozen D cannot issue the same physical card.
        with self.assertRaises((sqlite3.Error,d20.suite_module.OutboxQuarantined,ValueError)):
            self.store.mutate("loan.issue",{"card_id":self.digital,"publisher_id":self.publisher,
                                           "date":date.today().isoformat(),"initial":True})
        data = source.snapshot["events"][4]["payload"]
        # No direct adapter or generic caller transaction is authorized.
        self.assertEqual(len(self.domain(source,"available")["cards"]),1)
        self.assert_direct_denied(source,data)
        evidence = self.claim_evidence(source,data)
        first = self.domain(source,"claim",evidence=evidence)
        self.assertEqual(self.domain(source,"claim",evidence=evidence),first)
        with self.assertRaises(AccessDenied):
            self.domain(source,"claim",index=1,evidence=self.claim_evidence(source,data))
        self.assertIn(first["loan_id"],{item["loan_id"] for item in self.domain(source,"mine")["assignments"]})
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM c64_loans WHERE active=1").fetchone(),(1,))
            event = _load(db.execute("SELECT envelope FROM c64_outbox").fetchone()[0])
            self.assertEqual((event["installation_id"],event["peer_id"],event["stream_id"]),
                             (self.binding.portal_id,self.binding.desktop_id,self.pstream))
            self.assertTrue(first["loan_id"])
        self.assert_direct_denied(source,data)
        with self.assertRaises(Quarantined):
            self.registry.authorize_sync(self.server,local_pin=self.binding.portal_pin,binding=self.binding)



    def d22_action_evidence(self, source, data, operation, *, complete=None, **changes):
        evidence = self.material_evidence(source,data)
        body = _load(evidence.body)
        body["idempotency_key"] = uid()
        if complete is not None:
            body["complete"] = complete
        body.update(changes)
        return replace(evidence,operation=operation,body=_pack(body),payload_sha256=digest(body))

    def test_d22_retain_return_and_physical_request_are_distinct(self):
        self.stage(self.physical)
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,4))
        physical = source.snapshot["events"][0]["payload"]
        digital = source.snapshot["events"][2]["payload"]
        self.domain(source,"claim",evidence=self.claim_evidence(source,digital))
        hello = self.sync_message("/v1/sync/hello",{"state":source.hello_state()})
        self.deliver(source,hello)
        self.client.close()
        self.server.close()
        # D's live connection is gone. The local authorization is the exact
        # previously verified window, not a new caller-provided D witness.
        def offline(operation, evidence):
            return self.inbox.offline_domain(operation,session=self.session(),evidence=evidence)
        retain = self.d22_action_evidence(source,digital,"loans.retain")
        result = offline("retain",retain)
        self.assertTrue(result["retained"])
        self.assertEqual((result["loan_revision"],result["cycle_revision"]),(2,2))
        self.assertEqual(offline("retain",retain),result)
        changed = dict(_load(retain.body),completion_date="2000-01-01")
        with self.assertRaises(AccessDenied):
            offline("retain",replace(retain,body=_pack(changed),payload_sha256=digest(changed)))
        # Retain changes the cycle, so an old return binding cannot close it.
        old = self.d22_action_evidence(source,digital,"loans.return",complete=False)
        with self.assertRaises(AccessDenied):
            offline("return",old)
        body = dict(_load(old.body),loan_revision=2,cycle_revision=2)
        returned = replace(old,body=_pack(body),payload_sha256=digest(body))
        closed = offline("return",returned)
        self.assertTrue(closed["closed"])
        self.assertEqual(offline("return",returned),closed)
        physical_data = dict(physical,generation=None)
        request = self.d22_action_evidence(source,physical_data,"loans.physical.retain")
        pending = offline("physical_retain",request)
        self.assertEqual(pending["status"],"pending")
        self.assertEqual(offline("physical_retain",request),pending)
        forbidden = self.d22_action_evidence(source,physical_data,"loans.return",complete=False)
        with self.assertRaises(AccessDenied):
            offline("return",forbidden)
        with closing(sqlite3.connect(self.path)) as db:
            stored = [r[0] for r in db.execute("SELECT o.envelope FROM c64_outbox o "
                                                "JOIN events e ON e.event_id=o.event_id ORDER BY e.stream_sequence")]
            events = [_load(raw) for raw in stored]
            self.assertEqual([e["event_type"] for e in events],
                ["digital.claim","digital.retain","digital.return","physical.retain.request"])
            self.assertEqual([e["stream_sequence"] for e in events],[1,2,3,4])
            self.assertIn("completion_id",events[1]["payload"])
            self.assertFalse(events[2]["payload"]["complete"])
            self.assertNotIn("completion_id",events[2]["payload"])
            self.assertNotIn("completion_id",events[3]["payload"])
            self.assertEqual(db.execute("SELECT loan_revision,cycle_revision,closed_at FROM assignments WHERE loan_id=?",
                (physical["loan_id"],)).fetchone(),(physical["loan_revision"],physical["cycle_revision"],None))
        # A fresh OS process opens the same durable synthetic journal while
        # Desktop TLS is closed; compare immutable bytes, not reconstructed IDs.
        process = subprocess.run([sys.executable,"-c",
            "import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); "
            "print('\\n'.join(sorted(r[0].hex() for r in db.execute('SELECT envelope FROM c64_outbox'))))",
            str(self.path)],check=True,capture_output=True,text=True)
        self.assertEqual(process.stdout.splitlines(),sorted(raw.hex() for raw in stored))
        # Reopen the guarded adapter with a fresh TLS acceptor and handshake.
        # The old process-local offline window is not available after reopen.
        self.tls = self.acceptor("portal")
        self.inbox = self.new_inbox()
        with self.assertRaises(AccessDenied):
            self.inbox.offline_domain("retain",session=self.session(),evidence=retain)
        self.client,self.server = self.extra_socket(acceptor=self.tls,return_pair=True)
        def poll(maximum):
            message = self.sync_message("/v1/sync/exchange",
                dict(receive_after=dict(stream_id=self.pstream,sequence=0),max_events=maximum))
            return _load(self.deliver(source,message))["result"]
        result = poll(2)
        self.assertEqual([_pack(e) for e in result["batch"]["events"]],stored[:2])
        self.assertTrue(result["more_available"])
        self.assertNotIn("ack",result)
        # A fresh poll of the entire unacknowledged prefix MUST include both
        # retained and returned events, with unchanged canonical wire bytes.
        result = poll(100)
        self.assertEqual([_pack(e) for e in result["batch"]["events"]],stored)
        self.assertEqual([e["event_id"] for e in result["batch"]["events"]],
                         [e["event_id"] for e in events])
        self.assertEqual([e["stream_sequence"] for e in result["batch"]["events"]],[1,2,3,4])
        self.assertEqual((result["batch"]["from_sequence"],result["batch"]["to_sequence"]),(1,4))
        self.assertFalse(result["more_available"])
        self.assertNotIn("ack",result)
        # The reopened verified domain still exposes only the active physical
        # assignment. Neither old retain nor return can resurrect a loan.
        active = self.domain(source,"mine")["assignments"]
        self.assertEqual([a["loan_id"] for a in active],[physical["loan_id"]])
        self.assertEqual(self.domain(source,"return",evidence=returned),closed)
        with self.assertRaises(AccessDenied):
            self.domain(source,"retain",evidence=retain)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT active,loan_revision,cycle_revision,return_event_id "
                "FROM c64_loans WHERE loan_id=?",(closed["loan_id"],)).fetchone(),
                (0,3,2,events[2]["event_id"]))
            self.assertEqual(db.execute("SELECT state FROM c64_reservations WHERE card_id=?",
                (digital["card_id"],)).fetchone(),("digital_return_pending",))
            self.assertEqual([r[0] for r in db.execute("SELECT o.envelope FROM c64_outbox o "
                "JOIN events e ON e.event_id=o.event_id ORDER BY e.stream_sequence")],stored)



    def test_d22_r1_same_day_cycles_complete_return_and_stale_receipts(self):
        # Desktop's actual Store allows same-day completion and retains the
        # original loan; D20 tracks the cycle revision even on a same day.
        today = date.today().isoformat()
        self.store.mutate("completion.record",{"card_id":self.digital,"date":today})
        physical_loan = self.store.active_loan(self.physical)
        self.store.mutate("loan.finish",{"id":physical_loan["id"],"date":today,
                                         "complete":True,"retain":True})
        self.stage(self.physical)
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,4))
        physical = source.snapshot["events"][0]["payload"]
        digital = source.snapshot["events"][2]["payload"]
        self.assertEqual(digital["card"]["base"]["last_completed_date"],today)
        self.assertEqual(physical["card"]["base"]["last_completed_date"],today)
        self.domain(source,"claim",evidence=self.claim_evidence(source,digital))
        self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
        self.client.close()
        self.server.close()
        def act(operation,evidence):
            return self.inbox.offline_domain(operation,session=self.session(),evidence=evidence)
        earlier = (date.fromisoformat(today)-timedelta(days=1)).isoformat()
        future = (date.fromisoformat(today)+timedelta(days=1)).isoformat()
        def rejected(operation,evidence):
            before,guard = self.snapshot_portal(),self.inbox.guard.read_bytes()
            with self.assertRaises(AccessDenied):
                act(operation,evidence)
            self.assertEqual(self.snapshot_portal(),before)
            self.assertEqual(self.inbox.guard.read_bytes(),guard)
            self.assertFalse(self.inbox.pending.exists())
        for wrong in (earlier,future):
            rejected("retain",self.d22_action_evidence(source,digital,"loans.retain",
                                                        completion_date=wrong))
        first = self.d22_action_evidence(source,digital,"loans.retain",completion_date=today)
        one = act("retain",first)
        self.assertEqual((one["loan_revision"],one["cycle_revision"]),(2,2))
        self.assertEqual(act("retain",first),one)
        second = self.d22_action_evidence(source,digital,"loans.retain",loan_revision=2,
                                            cycle_revision=2,completion_date=today)
        two = act("retain",second)
        self.assertEqual((two["loan_revision"],two["cycle_revision"]),(3,3))
        self.assertEqual(one["loan_id"],two["loan_id"])
        self.assertNotEqual(one["event_id"],two["event_id"])
        self.assertEqual(act("retain",second),two)
        rejected("retain",first)
        for wrong in (earlier,future):
            rejected("return",self.d22_action_evidence(source,digital,"loans.return",complete=True,
                        loan_revision=3,cycle_revision=3,completion_date=wrong))
        returned = self.d22_action_evidence(source,digital,"loans.return",complete=True,
                        loan_revision=3,cycle_revision=3,completion_date=today)
        closed = act("return",returned)
        self.assertTrue(closed["closed"])
        self.assertEqual((closed["loan_revision"],closed["cycle_revision"]),(4,3))
        self.assertEqual(act("return",returned),closed)
        rejected("retain",first)
        rejected("retain",second)
        physical_data = dict(physical,generation=None)
        revisions = dict(loan_revision=physical["loan_revision"],cycle_revision=physical["cycle_revision"])
        for wrong in (earlier,future):
            rejected("physical_retain",self.d22_action_evidence(source,physical_data,
                        "loans.physical.retain",completion_date=wrong,**revisions))
        request = self.d22_action_evidence(source,physical_data,"loans.physical.retain",
                    completion_date=today,**revisions)
        pending = act("physical_retain",request)
        self.assertEqual(pending["status"],"pending")
        self.assertEqual(act("physical_retain",request),pending)
        with closing(sqlite3.connect(self.path)) as db:
            events = [_load(r[0]) for r in db.execute("SELECT o.envelope FROM c64_outbox o "
                       "JOIN events e ON e.event_id=o.event_id ORDER BY e.stream_sequence")]
            self.assertEqual([e["event_type"] for e in events],
                ["digital.claim","digital.retain","digital.retain","digital.return","physical.retain.request"])
            self.assertEqual([e["payload"]["completion_date"] for e in events[1:]],[today]*4)
            self.assertEqual(len({e["payload"]["completion_id"] for e in events[1:4]}),3)
            self.assertTrue(events[3]["payload"]["complete"])
            self.assertNotIn("completion_id",events[4]["payload"])
            self.assertEqual(db.execute("SELECT loan_revision,cycle_revision,closed_at FROM assignments WHERE loan_id=?",
                (physical["loan_id"],)).fetchone(),(physical["loan_revision"],physical["cycle_revision"],None))
            self.assertEqual(db.execute("SELECT active,loan_revision,cycle_revision,cycle_start FROM c64_loans WHERE loan_id=?",
                (closed["loan_id"],)).fetchone(),(0,4,3,today))

    def test_d22_r1_invalid_a05_event_rolls_back_domain_and_guard(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        data = source.snapshot["events"][1]["payload"]
        claim = self.claim_evidence(source,data)
        original = Reservations._append
        def invalid(kind,field):
            def append(api,event_type,payload,*args,**kwargs):
                self.assertEqual(event_type,kind)
                payload = dict(payload)
                payload.pop(field)
                return original(api,event_type,payload,*args,**kwargs)
            return append
        def reject(operation,evidence,kind,field):
            before,guard = self.snapshot_portal(),self.inbox.guard.read_bytes()
            with patch.object(Reservations,"_append",invalid(kind,field)),self.assertRaises(AccessDenied):
                self.domain(source,operation,evidence=evidence)
            self.assertEqual(self.snapshot_portal(),before)
            self.assertEqual(self.inbox.guard.read_bytes(),guard)
            self.assertFalse(self.inbox.pending.exists())
        # Claim updates the reservation/loan before enqueue: even those
        # writes must roll back when the exact A05 payload is invalid.
        reject("claim",claim,"digital.claim","cycle_date")
        self.domain(source,"claim",evidence=claim)
        retain = self.d22_action_evidence(source,data,"loans.retain")
        reject("retain",retain,"digital.retain","completion_id")
        returned = self.d22_action_evidence(source,data,"loans.return",complete=True)
        reject("return",returned,"digital.return","completion_id")
        self.domain(source,"return",evidence=returned)

    def d22_ready_window(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        data = source.snapshot["events"][1]["payload"]
        self.domain(source,"claim",evidence=self.claim_evidence(source,data))
        self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
        self.assertIsNotNone(self.inbox._local_window)
        return source,data

    def test_d22_offline_crash_before_commit_and_quarantine_after_commit(self):
        source,data = self.d22_ready_window()
        retain = self.d22_action_evidence(source,data,"loans.retain")
        self.client.close()
        self.server.close()
        before,guard = self.snapshot_portal(),self.inbox.guard.read_bytes()
        original = ProtectedCardDelivery.retain_loan
        def crash(api,*args,**kwargs):
            original(api,*args,**kwargs)
            raise sqlite3.OperationalError("injected crash before outer commit")
        with patch.object(ProtectedCardDelivery,"retain_loan",crash),self.assertRaises(sqlite3.OperationalError):
            self.inbox.offline_domain("retain",session=self.session(),evidence=retain)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertEqual(self.inbox.guard.read_bytes(),guard)
        self.assertFalse(self.inbox.pending.exists())
        from portal import assignment_inbox as module
        write = module._write_guard
        def failed_guard(path,value):
            if path == self.inbox.guard and value["status"] == "committed":
                raise OSError("injected fsync failure after SQLite commit")
            write(path,value)
        with patch.object(module,"_write_guard",side_effect=failed_guard),self.assertRaises(OSError):
            self.inbox.offline_domain("retain",session=self.session(),evidence=retain)
        self.assertTrue(self.inbox.pending.exists())
        self.assertEqual(_read_guard(self.inbox.guard)["status"],"pending")
        committed = self.snapshot_portal()
        self.assertEqual(len(committed["c64_outbox"]),2)
        self.assertEqual(len(committed["d22_action_receipts"]),1)
        with self.assertRaises(AccessDenied):
            self.inbox.offline_domain("retain",session=self.session(),evidence=retain)
        self.inbox = self.new_inbox()
        server = self.extra_socket(acceptor=self.tls)
        message = self.sync_message("/v1/sync/exchange",
            dict(receive_after=dict(stream_id=self.pstream,sequence=0),max_events=100))
        with self.assertRaises(AccessDenied):
            self.inbox.receive(_pack(message),endpoint=message["endpoint"],connection=server,source=source)
        self.assertEqual(self.snapshot_portal(),committed)

    def test_d22_mismatched_guard_and_wrong_poll_bindings_deny(self):
        source,data = self.d22_ready_window()
        body = dict(receive_after=dict(stream_id=self.pstream,sequence=0),max_events=100)
        message = self.sync_message("/v1/sync/exchange",body)
        before = self.snapshot_portal()
        for field in ("peer_id","installation_id","security_epoch_id"):
            bad = dict(message,**{field:uid()})
            with self.assertRaises(AccessDenied):
                self.deliver(source,bad)
        bad = self.sync_message("/v1/sync/exchange",
            dict(body,receive_after=dict(stream_id=uid(),sequence=0)))
        with self.assertRaises(AccessDenied):
            self.deliver(source,bad)
        wrong = self.new_inbox(credential=uid())
        with self.assertRaises(AccessDenied):
            wrong.receive(_pack(message),endpoint=message["endpoint"],connection=self.server,source=source)
        unknown = self.extra_socket(context=self.server.context)
        with self.assertRaises(AccessDenied):
            self.inbox.receive(_pack(message),endpoint=message["endpoint"],connection=unknown,source=source)
        from portal.assignment_sync import read_portal_prefix
        with closing(sqlite3.connect(self.path,isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(AccessDenied):
                read_portal_prefix(db,self.binding,self.pstream,maximum=100)
            db.rollback()
        self.assertEqual(self.snapshot_portal(),before)
        from portal.assignment_inbox import _write_guard
        bad_guard = dict(_read_guard(self.inbox.guard),db_sha256="0"*64)
        _write_guard(self.inbox.guard,bad_guard)
        with self.assertRaises(AccessDenied):
            self.deliver(source,message)
        with self.assertRaises(AccessDenied):
            self.inbox.offline_domain("retain",session=self.session(),
                evidence=self.d22_action_evidence(source,data,"loans.retain"))
        self.assertEqual(self.snapshot_portal(),before)

    def test_d22_no_renewal_from_wrong_prefix_or_old_hello(self):
        source,data = self.d22_ready_window()
        hello = self.sync_message("/v1/sync/hello",{"state":source.hello_state()})
        with patch.object(source,"verify_applied_prefix",return_value=False):
            self.deliver(source,hello)
        self.assertIsNone(self.inbox._local_window)
        self.deliver(source,hello)
        self.assertIsNone(self.inbox._local_window)
        self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
        self.assertIsNotNone(self.inbox._local_window)
        self.client.close()
        self.server.close()
        self.ticks += 61
        before = self.snapshot_portal()
        with self.assertRaises((AccessDenied,ValueError)):
            self.inbox.offline_domain("retain",session=self.session(),
                evidence=self.d22_action_evidence(source,data,"loans.retain"))
        self.assertEqual(self.snapshot_portal(),before)

    def test_d22_read_exact_durable_portal_prefix_without_ack(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        data = source.snapshot["events"][1]["payload"]
        self.domain(source,"claim",evidence=self.claim_evidence(source,data))
        with closing(sqlite3.connect(self.path)) as db:
            original = db.execute("SELECT envelope FROM c64_outbox").fetchone()[0]
        self.inbox = self.new_inbox()
        body = dict(receive_after=dict(stream_id=self.pstream,sequence=0),max_events=1)
        message = self.sync_message("/v1/sync/exchange",body)
        raw = self.deliver(source,message)
        result = _load(raw)["result"]
        self.assertEqual(result["state"]["outbound"],dict(stream_id=self.pstream,sequence=1))
        self.assertEqual(result["batch"]["from_sequence"],1)
        self.assertEqual(result["batch"]["to_sequence"],1)
        self.assertEqual(_pack(result["batch"]["events"][0]),original)
        self.assertNotIn("ack",result)
        self.assertFalse(result["more_available"])
        self.assertEqual(self.deliver(source,message),raw)
        # A claimed cursor or syntactically valid ACK is not commit evidence.
        bad = dict(body,receive_after=dict(stream_id=self.pstream,sequence=1))
        with self.assertRaises(AccessDenied):
            self.deliver(source,self.sync_message("/v1/sync/exchange",bad))
        ack = dict(stream_id=self.pstream,security_epoch_id=self.binding.epoch_id,
                   contiguous_sequence=1,committed_watermark=1,commit_id=uid())
        with self.assertRaises(AccessDenied):
            self.deliver(source,self.sync_message("/v1/sync/exchange",dict(body,ack=ack)))
        with self.assertRaises(AccessDenied):
            self.deliver(source,self.sync_message("/v1/sync/ack",dict(ack=ack)))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT envelope FROM c64_outbox").fetchall(),[(original,)])
        with self.assertRaises(Quarantined):
            self.registry.authorize_sync(self.server,local_pin=self.binding.portal_pin,binding=self.binding)

    def test_lost_ack_restart_exact_retry_and_changed_payload(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        message = self.exchange(source,1,3)
        response = self.deliver(source,message,drop=True,adopt=True)
        self.assertEqual(read_synthetic_batch(self.store,self.desktop,self.client,self.credential)["from_sequence"],1)
        before = self.snapshot_portal()
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root)
        self.inbox = self.new_inbox()
        source = self.witness()
        self.assertEqual(self.deliver(source,message,adopt=True),response)
        self.assertEqual(self.snapshot_portal(),before)
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root)
        self.assertIsNone(read_synthetic_batch(self.store,self.desktop,self.client,self.credential))
        new_request = self.exchange(source,1,3)
        old = self.store._desktop_outbox.verify()
        second = _load(self.deliver(source,new_request,adopt=True))
        self.assertEqual(self.store._desktop_outbox.verify(),old)
        self.assertEqual(second["result"]["ack"],_load(response)["result"]["ack"])
        changed = self.exchange(source,1,3)
        event = changed["body"]["batch"]["events"][1]
        event["payload"]["card"]["base"]["name"] = "TEST-D21-ALTERED"
        event["payload_sha256"] = digest(event["payload"])
        changed["payload_sha256"] = digest(changed["body"])
        before = self.snapshot_portal()
        with self.assertRaises(AccessDenied):
            self.deliver(source,changed)
        self.assertEqual(self.snapshot_portal(),before)

    def test_sender_rejects_ack_without_exact_committed_witness(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        message = self.exchange(source,1,3)
        attempt = prepare_synthetic_exchange(self.store,self.desktop,self.client,self.credential,_pack(message),witness_key=self.witness_key)
        response = self.deliver(source,message)
        receipt = self.inbox.committed_receipt(_pack(message),response,connection=self.server)
        before = self.store._desktop_outbox.verify()
        for changed in (dict(receipt,signature="0"*64),
                        dict(receipt,proof=dict(receipt["proof"],credential_id=uid())),
                        dict(receipt,proof=dict(receipt["proof"],response_sha256="0"*64)),
                        dict(receipt,proof=dict(receipt["proof"],ack=dict(receipt["proof"]["ack"],commit_id=uid())))):
            with self.assertRaises(d20.suite_module.OutboxQuarantined):
                accept_synthetic_ack(attempt,response,changed)
            self.assertEqual(self.store._desktop_outbox.verify(),before)
        forged = _load(response)
        forged["result"]["ack"]["commit_id"] = uid()
        with self.assertRaises(d20.suite_module.OutboxQuarantined):
            accept_synthetic_ack(attempt,_pack(forged),receipt)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        accept_synthetic_ack(attempt,response,receipt)
        self.assertIsNone(read_synthetic_batch(self.store,self.desktop,self.client,self.credential))

    def test_partial_batch_gap_and_stale_grant_rollback(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        before = self.snapshot_portal()
        with self.assertRaises(AccessDenied):
            self.deliver(source,self.exchange(source,2,3))
        changed = self.exchange(source,1,3)
        event = changed["body"]["batch"]["events"][2]
        event["payload"]["projection_revision"] += 1
        event["payload_sha256"] = digest(event["payload"])
        changed["payload_sha256"] = digest(changed["body"])
        with self.assertRaises(AccessDenied):
            self.deliver(source,changed)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertFalse(self.inbox.pending.exists())
        self.deliver(source,self.exchange(source,1,3))

    def test_sqlite_failure_before_commit_and_pending_guard_after_commit(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        message = self.exchange(source,1,3)
        before = self.snapshot_portal()
        original = self.inbox._apply_event
        def disk(db,api,event,checks):
            original(db,api,event,checks)
            if event["stream_sequence"] == 2:
                raise sqlite3.OperationalError("database or disk is full")
        with patch.object(self.inbox,"_apply_event",side_effect=disk),self.assertRaises(sqlite3.OperationalError):
            self.deliver(source,message)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertFalse(self.inbox.pending.exists())
        from portal import assignment_inbox as module
        write = module._write_guard
        def failed_guard(path,value):
            if path == self.inbox.guard and value["status"] == "committed":
                raise OSError("injected guard fsync failure")
            write(path,value)
        with patch.object(module,"_write_guard",side_effect=failed_guard),self.assertRaises(OSError):
            self.deliver(source,message)
        self.assertTrue(self.inbox.pending.exists())
        self.assertEqual(_read_guard(self.inbox.guard)["status"],"pending")
        self.assertEqual(len(self.snapshot_portal()["d21_inbox"]),3)
        self.inbox = self.new_inbox()
        before = self.snapshot_portal()
        data = source.snapshot["events"][1]["payload"]
        self.assert_direct_denied(source,data)
        for operation in ("available","mine","claim","detail","s12"):
            with self.assertRaises(AccessDenied):
                self.domain(source,operation,evidence=self.claim_evidence(source,data))
        with self.assertRaises(AccessDenied):
            self.deliver(source,message)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertEqual(before["c64_loans"],[])

    def test_claim_guard_commit_failure_quarantines_all_domain_access(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        data = source.snapshot["events"][1]["payload"]
        self.assertEqual(len(self.domain(source,"available")["cards"]),1)
        from portal import assignment_inbox as module
        write = module._write_guard
        def failed_guard(path,value):
            if path == self.inbox.guard and value["status"] == "committed":
                raise OSError("injected claim guard fsync failure")
            write(path,value)
        evidence = self.claim_evidence(source,data)
        with patch.object(module,"_write_guard",side_effect=failed_guard),self.assertRaises(OSError):
            self.domain(source,"claim",evidence=evidence)
        self.assertTrue(self.inbox.pending.exists())
        before = self.snapshot_portal()
        self.assertEqual(len(before["c64_loans"]),1)
        self.assert_direct_denied(source,data)
        for operation in ("available","mine","claim","detail","s12"):
            with self.assertRaises(AccessDenied):
                self.domain(source,operation,evidence=evidence)
        self.assertEqual(self.snapshot_portal(),before)

    def test_claim_original_final_checks_before_outer_commit(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        data = source.snapshot["events"][1]["payload"]
        evidence = replace(self.claim_evidence(source,data),expires_at=self.now+2)
        original = Reservations.claim
        before = self.snapshot_portal()
        def slow(api,*args,**kwargs):
            result = original(api,*args,**kwargs)
            self.assertTrue(kwargs["final_checks"])
            self.now += 3
            self.ticks += 3
            return result
        with patch.object(Reservations,"claim",slow),self.assertRaises(AccessDenied):
            self.domain(source,"claim",evidence=evidence)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertFalse(self.inbox.pending.exists())
        self.assertEqual(len(self.domain(source,"available")["cards"]),1)

    def test_original_deadline_after_outer_final_checks(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        data = source.snapshot["events"][1]["payload"]
        evidence = replace(self.claim_evidence(source,data),expires_at=self.now+2)
        original = self.inbox._final
        before = self.snapshot_portal()
        def slow(*args,**kwargs):
            deadline = original(*args,**kwargs)
            self.now += 3
            self.ticks += 3
            return deadline
        with patch.object(self.inbox,"_final",side_effect=slow),self.assertRaises(AccessDenied):
            self.domain(source,"claim",evidence=evidence)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertFalse(self.inbox.pending.exists())

    def test_certificate_original_monotone_window_never_revives(self):
        evidence = self.tls._connections[self.server]
        window = evidence[5]
        self.inbox._live_transport(self.server)
        with patch.object(self.tls._deadlines,"_monotonic",return_value=window.mono_until),self.assertRaises(AccessDenied):
            self.inbox._live_transport(self.server)
        with self.assertRaises(AccessDenied):
            self.inbox._live_transport(self.server)

    def test_tls_rechecked_after_final_checks_before_commit(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        message = self.exchange(source,1,3)
        original = self.inbox._final
        before = self.snapshot_portal()
        def expire(*args,**kwargs):
            deadline = original(*args,**kwargs)
            self.tls._now = lambda:self.tls._leaf.not_valid_after_utc.timestamp()
            return deadline
        with patch.object(self.inbox,"_final",side_effect=expire),self.assertRaises(AccessDenied):
            self.deliver(source,message)
        self.assertEqual(self.snapshot_portal(),before)
        self.assertFalse(self.inbox.pending.exists())

    def test_wrong_local_certificate_and_unregistered_socket(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        message = self.exchange(source,1,3)
        before = self.snapshot_portal()
        # Real TLS handshake under a different, CA-valid Portal leaf with
        # the same Desktop client certificate; R1 trusted the expected pin.
        wrong_binding = replace(self.binding,portal_pin=self.pins["portal2"])
        wrong = self.acceptor("portal2")
        wrong_socket = self.extra_socket(acceptor=wrong,binding=wrong_binding)
        wrong_inbox = self.new_inbox(tls=wrong)
        with self.assertRaises(AccessDenied):
            wrong_inbox.receive(_pack(message),endpoint=message["endpoint"],connection=wrong_socket,source=source)
        # Exact same actual certificate and SSLContext, but no registered
        # handshake record: not an authorized socket.
        unknown = self.extra_socket(context=self.server.context)
        with self.assertRaises(AccessDenied):
            self.inbox.receive(_pack(message),endpoint=message["endpoint"],connection=unknown,source=source)
        self.assertEqual(self.snapshot_portal(),before)

    def test_rotation_exact_socket_credential_and_local_expiry(self):
        new_binding = replace(self.binding,portal_pin=self.pins["portal_short"])
        challenge,code = self.issue(new_binding,self.credential)
        new_credential = self.redeem(challenge,code,new_binding)
        tls = self.acceptor("portal_short")
        new_socket = self.extra_socket(acceptor=tls,binding=new_binding,credential=new_credential)
        inbox = self.new_inbox(binding=new_binding,credential=new_credential,tls=tls)
        inbox._live_transport(new_socket)
        with self.assertRaises(AccessDenied):
            inbox._live_transport(self.server)
        with self.assertRaises(AccessDenied):
            self.inbox._live_transport(new_socket)
        # Current old overlap still matches only the old socket/credential.
        self.inbox._live_transport(self.server)
        self.revoke(self.credential)
        with self.assertRaises(AccessDenied):
            self.inbox._live_transport(self.server)
        expiry = tls._leaf.not_valid_after_utc.timestamp()
        self.assertLess(expiry,ssl.cert_time_to_seconds(new_socket.getpeercert()["notAfter"]))
        with patch.object(tls,"_now",return_value=expiry),self.assertRaises(AccessDenied):
            inbox._live_transport(new_socket)
        # Rotation changes guarded registry history; no automatic recovery.
        with self.assertRaises(AccessDenied):
            self.domain(self.witness(),"mine")

    def test_external_certificate_expiry_on_bound_socket(self):
        new_binding = replace(self.binding,desktop_pin=self.pins["desktop_short"])
        challenge,code = self.issue(new_binding,self.credential)
        new_credential = self.redeem(challenge,code,new_binding)
        secure = self.extra_socket(acceptor=self.tls,binding=new_binding,credential=new_credential,
                                   client_name="desktop_short")
        inbox = self.new_inbox(binding=new_binding,credential=new_credential)
        inbox._live_transport(secure)
        expiry = ssl.cert_time_to_seconds(secure.getpeercert()["notAfter"])
        self.assertLess(expiry,self.tls._leaf.not_valid_after_utc.timestamp())
        with patch.object(self.tls,"_now",return_value=expiry),self.assertRaises(AccessDenied):
            inbox._live_transport(secure)

    def test_tls_rechecked_after_guard_commit_before_ack(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        message = self.exchange(source,1,3)
        from portal import assignment_inbox as module
        write = module._write_guard
        def expire(path,value):
            write(path,value)
            if path == self.inbox.guard and value["status"] == "committed":
                self.tls._now = lambda:self.tls._leaf.not_valid_after_utc.timestamp()
        with patch.object(module,"_write_guard",side_effect=expire),self.assertRaises(AccessDenied):
            self.deliver(source,message)
        self.assertEqual(len(self.snapshot_portal()["d21_inbox"]),3)
        self.assertFalse(self.inbox.pending.exists())
        with self.assertRaises(AccessDenied):
            self.deliver(source,message)

    def test_original_monotone_deadline_during_processing(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        before = self.snapshot_portal()
        verify = source.verify_desktop

        def expire_after_verify(raw):
            proof = verify(raw)
            self.ticks += 61
            return proof

        with patch.object(source,"verify_desktop",side_effect=expire_after_verify), \
                self.assertRaises((ValueError,AccessDenied)):
            self.deliver(source,self.exchange(source,1,3))
        self.assertEqual(self.snapshot_portal(),before)
        self.assertFalse(self.inbox.pending.exists())

    def test_freeze_requires_actual_free_card_and_paper_removed(self):
        before = self.store._desktop_outbox.verify()
        for local,removed,expected in ((self.digital,False,None),(self.physical,True,None),(self.digital,True,99)):
            with self.assertRaises(d20.suite_module.OutboxQuarantined):
                self.stage(local,digital=True,removed=removed,expected=expected)
            self.assertEqual(self.store._desktop_outbox.verify(),before)

    def test_wrong_live_socket_and_request_binding(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        before = self.snapshot_portal()
        for key in ("installation_id","peer_id","security_epoch_id"):
            message = self.exchange(source,1,3)
            message[key] = uid()
            with self.assertRaises(AccessDenied):
                self.deliver(source,message)
        with self.assertRaises((ValueError,AccessDenied)):
            self.inbox.receive(_pack(self.exchange(source,1,3)),endpoint="/v1/sync/exchange",
                               connection=self.client,source=source)
        self.assertEqual(self.snapshot_portal(),before)



    def d23_poll(self, source, maximum=100, *, drop=False):
        message = self.sync_message("/v1/sync/exchange",
            dict(receive_after=dict(stream_id=self.pstream,sequence=0),max_events=maximum))
        request = _pack(message)
        poll = prepare_portal_poll(self.store,self.desktop,self.client,self.credential,
                                   request,witness_key=self.witness_key)
        raw = self.deliver(source,message,drop=drop)
        receipt = self.inbox.committed_poll_receipt(request,raw,connection=self.server)
        return poll,raw,receipt

    def d23_claim(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        digital = source.snapshot["events"][1]["payload"]
        self.domain(source,"claim",evidence=self.claim_evidence(source,digital))
        return source,digital

    def test_d23_same_day_digital_and_physical_commit_retry(self):
        self.stage(self.physical)
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,4))
        physical = source.snapshot["events"][0]["payload"]
        digital = source.snapshot["events"][2]["payload"]
        self.domain(source,"claim",evidence=self.claim_evidence(source,digital))
        today = date.today().isoformat()
        for revision in (1,2):
            self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,
                "loans.retain",loan_revision=revision,cycle_revision=revision,completion_date=today))
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,
            "loans.return",complete=True,loan_revision=3,cycle_revision=3,completion_date=today))
        self.domain(source,"physical_retain",evidence=self.d22_action_evidence(source,
            dict(physical,generation=None),"loans.physical.retain",completion_date=today,
            loan_revision=physical["loan_revision"],cycle_revision=physical["cycle_revision"]))
        poll,raw,receipt = self.d23_poll(source)
        events = _load(raw)["result"]["batch"]["events"]
        ack = adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(ack["contiguous_sequence"],5)
        db = self.store.db
        rows = db.execute("SELECT event_id,local_loan_id,completion_id FROM main.d23_inbox ORDER BY sequence").fetchall()
        self.assertEqual([row[0] for row in rows],[e["event_id"] for e in events])
        self.assertEqual(len({row[1] for row in rows[:4]}),1)
        self.assertEqual([row[2] for row in rows[1:4]],
                         [e["payload"]["completion_id"] for e in events[1:4]])
        self.assertEqual(len({row[2] for row in rows[1:]}),4)
        self.assertEqual(self.store.require("loans",rows[0][1])["returned"],today)
        self.assertIsNone(self.store.active_loan(self.digital))
        self.assertEqual(self.store.active_loan(self.physical)["id"],rows[4][1])
        self.assertEqual(tuple(db.execute("SELECT revision,cycle_revision FROM main.d20_objects "
            "WHERE module='loans' AND local_id=?",(rows[0][1],)).fetchone()),(4,3))
        self.assertEqual(db.execute("SELECT ownership FROM main.d20_cards WHERE local_id=?",
            (self.digital,)).fetchone()[0],"reserved")
        from pdf_export import allocation_rows
        service_year = date.today().year + int(date.today().month >= 9)
        report = allocation_rows(self.store.state(),service_year)
        number = self.store.require("cards",self.digital)["number"]
        allocations = [a for row in report if row["number"] == number for a in row["allocations"]]
        self.assertEqual(len(allocations),3)
        self.assertEqual([a["completed"] for a in allocations],[today]*3)
        before = self.store._desktop_outbox.verify()
        self.assertEqual(adopt_portal_poll(poll,raw,receipt),ack)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        # Reconstruct a fresh D-initiated poll after reopening the Store.
        self.assertEqual(adopt_portal_poll(*self.d23_poll(source)),ack)


    def d23_v2_day(self):
        return datetime.fromtimestamp(self.now,ZoneInfo("Europe/Copenhagen")).date().isoformat()

    def d23_v2_advance(self, seconds):
        self.now += seconds
        self.ticks += seconds
        self.desktop_ticks += seconds

    def test_d23_v2_same_day_incomplete_return_retry(self):
        source,digital = self.d23_claim()
        today = self.d23_v2_day()
        for revision in (1,2):
            self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,
                "loans.retain",loan_revision=revision,cycle_revision=revision,completion_date=today))
        evidence = self.d22_action_evidence(source,digital,"loans.return",complete=False,
                                           loan_revision=3,cycle_revision=3)
        result = self.domain(source,"return",evidence=evidence)
        before = self.snapshot_portal()
        self.assertEqual(self.domain(source,"return",evidence=evidence),result)
        self.assertEqual(self.snapshot_portal()["c64_outbox"],before["c64_outbox"])
        self.assertEqual(self.snapshot_portal()["assignments"],before["assignments"])
        poll,raw,receipt = self.d23_poll(source)
        events = _load(raw)["result"]["batch"]["events"]
        payload = events[-1]["payload"]
        self.assertEqual(payload["return_date"],today)
        self.assertIs(payload["complete"],False)
        self.assertNotIn("completion_id",payload)
        self.assertNotIn("completion_date",payload)
        ack = adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(ack["contiguous_sequence"],4)
        rows = self.store.db.execute("SELECT local_loan_id,completion_id FROM main.d23_inbox ORDER BY sequence").fetchall()
        self.assertEqual(len({r[0] for r in rows}),1)
        self.assertIsNone(rows[-1][1])
        self.assertEqual(len({r[1] for r in rows[1:3]}),2)
        loan = self.store.require("loans",rows[0][0])
        self.assertEqual(loan["returned"],today)
        self.assertIsNone(loan["return_completion_id"])
        self.assertEqual(self.store.db.execute("SELECT ownership FROM main.d20_cards WHERE local_id=?",
            (self.digital,)).fetchone()[0],"reserved")
        from pdf_export import allocation_rows
        day = date.fromisoformat(today)
        report = allocation_rows(self.store.state(),day.year+int(day.month>=9))
        number = self.store.require("cards",self.digital)["number"]
        self.assertEqual([a["completed"] for row in report if row["number"]==number
                          for a in row["allocations"]],[today,today,None])
        before_d = self.store._desktop_outbox.verify()
        self.store.close()
        with self.assertRaises(OutboxQuarantined):
            d20.suite_module.open_fixture(self.root)
        self.store = d20.suite_module.open_fixture(self.root,contract_version="2.0.0")
        self.assertEqual(adopt_portal_poll(*self.d23_poll(source)),ack)
        self.assertEqual(self.store._desktop_outbox.verify(),before_d)

    def test_d23_v2_service_year_split_return_delayed_sync(self):
        source,digital = self.d23_claim()
        august = self.d23_v2_day()
        self.assertTrue(august.endswith("-08-31"))
        self.d23_v2_advance(15)
        source = self.witness()
        september = self.d23_v2_day()
        self.assertTrue(september.endswith("-09-01"))
        evidence = self.d22_action_evidence(source,digital,"loans.return",
                                            complete=True,completion_date=august)
        result = self.domain(source,"return",evidence=evidence)
        before = self.snapshot_portal()
        self.assertEqual(self.domain(source,"return",evidence=evidence),result)
        self.assertEqual(self.snapshot_portal()["c64_outbox"],before["c64_outbox"])
        self.d23_v2_advance(86400)
        source = self.witness()
        poll,raw,receipt = self.d23_poll(source)
        events = _load(raw)["result"]["batch"]["events"]
        self.assertEqual(events[-1]["payload"]["return_date"],september)
        self.assertEqual(events[-1]["payload"]["completion_date"],august)
        self.assertEqual(adopt_portal_poll(poll,raw,receipt)["contiguous_sequence"],2)
        local = self.store.db.execute("SELECT local_loan_id FROM main.d23_inbox WHERE sequence=2").fetchone()[0]
        record = self.store.require("loans",local)
        self.assertEqual(record["returned"],september)
        self.assertEqual(self.store.require("completions",record["return_completion_id"])["date"],august)
        from pdf_export import allocation_rows
        number = self.store.require("cards",self.digital)["number"]
        def allocations(year):
            return [a for row in allocation_rows(self.store.state(),year) if row["number"]==number
                    for a in row["allocations"]]
        year = date.fromisoformat(august).year
        self.assertEqual([a["completed"] for a in allocations(year)],[august])
        self.assertEqual(allocations(year+1),[])

    def test_d23_v2_complete_same_day_and_invalid_dates(self):
        source,digital = self.d23_claim()
        adopt_portal_poll(*self.d23_poll(source,1))
        today = self.d23_v2_day()
        before = self.snapshot_portal()
        for fields in ({"complete":True,"completion_date":"2000-01-01"},
                       {"complete":True,"completion_date":"2099-01-01"},
                       {"complete":False,"completion_date":today},
                       {"complete":False,"return_date":today}):
            with self.assertRaises((AccessDenied,ValueError)):
                self.domain(source,"return",evidence=self.d22_action_evidence(
                    source,digital,"loans.return",**fields))
            self.assertEqual(self.snapshot_portal(),before)
        evidence = self.d22_action_evidence(source,digital,"loans.return",
                                            complete=True,completion_date=today)
        self.domain(source,"return",evidence=evidence)
        closed = self.snapshot_portal()
        changed_body = dict(_load(evidence.body),complete=False)
        changed_body.pop("completion_date")
        with self.assertRaises(AccessDenied):
            self.domain(source,"return",evidence=replace(evidence,body=_pack(changed_body),
                payload_sha256=digest(changed_body)))
        self.assertEqual(self.snapshot_portal(),closed)
        poll,raw,receipt = self.d23_poll(source)
        before_d = self.store._desktop_outbox.verify()
        for changes in ({"return_date":"2000-01-01"},{"return_date":"2099-01-01"}):
            response = _load(raw)
            batch = response["result"]["batch"]
            event = batch["events"][-1]
            event["payload"].update(changes)
            event["payload_sha256"] = digest(event["payload"])
            proof = dict(receipt["proof"],response_sha256=digest(response),batch_sha256=digest(batch))
            signed = dict(proof=proof,signature=hmac.digest(self.witness_key,_pack(proof),"sha256").hex())
            with self.assertRaises(OutboxQuarantined):
                adopt_portal_poll(poll,_pack(response),signed)
            self.assertEqual(self.store._desktop_outbox.verify(),before_d)
        self.assertEqual(adopt_portal_poll(poll,raw,receipt)["contiguous_sequence"],2)
        local = self.store.db.execute("SELECT local_loan_id FROM main.d23_inbox WHERE sequence=2").fetchone()[0]
        record = self.store.require("loans",local)
        self.assertEqual(record["returned"],today)
        self.assertEqual(self.store.require("completions",record["return_completion_id"])["date"],today)

    def test_d23_v2_wrong_version_and_return_rollback_lost_response(self):
        source,digital = self.d23_claim()
        adopt_portal_poll(*self.d23_poll(source,1))
        evidence = self.d22_action_evidence(source,digital,"loans.return",complete=False)
        before_p = self.snapshot_portal()
        with self.assertRaises(AccessDenied):
            self.issue(replace(self.binding,contract_version="1.0.0"))
        with self.assertRaises(AccessDenied):
            self.domain(source,"return",evidence=replace(evidence,contract_version="1.0.0"))
        message = self.sync_message("/v1/sync/exchange",
            dict(receive_after=dict(stream_id=self.pstream,sequence=0),max_events=100))
        with self.assertRaises(AccessDenied):
            self.deliver(source,dict(message,contract_version="1.0.0"))
        self.assertEqual(self.snapshot_portal(),before_p)
        self.domain(source,"return",evidence=evidence)
        self.d23_poll(source,drop=True)
        poll,raw,receipt = self.d23_poll(source)
        before_d = self.store._desktop_outbox.verify()
        with patch.object(d20_guard._Ticket,"before_commit",side_effect=RuntimeError("before commit")):
            with self.assertRaises(RuntimeError):
                adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(self.store._desktop_outbox.verify(),before_d)
        self.assertIsNotNone(self.store.active_loan(self.digital))
        self.assertEqual(adopt_portal_poll(poll,raw,receipt)["contiguous_sequence"],2)
        self.assertIsNone(self.store.active_loan(self.digital))

    def test_d23_missing_return_date_blocks_without_ack_or_completion(self):
        source,digital = self.d23_claim()
        adopt_portal_poll(*self.d23_poll(source,1))
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,
            "loans.return",complete=False))
        before = self.store._desktop_outbox.verify()
        original = self.snapshot_portal()
        with self.assertRaises(AccessDenied):
            self.issue(replace(self.binding,contract_version="2.0.0"))
        with closing(sqlite3.connect(self.path,isolation_level=None)) as db:
            with self.assertRaises(ValueError):
                _migrate(db,fresh=False,contract_version="2.0.0",service_timezone="Europe/Copenhagen")
        self.assertEqual(self.snapshot_portal(),original)
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(*self.d23_poll(source))
        self.assertEqual(self.snapshot_portal()["c64_outbox"],original["c64_outbox"])
        self.assertEqual(self.snapshot_portal()["events"],original["events"])
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.assertIsNotNone(self.store.active_loan(self.digital))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM main.d23_inbox").fetchone()[0],1)

    def test_d23_wrong_binding_and_changed_committed_event(self):
        source,digital = self.d23_claim()
        poll,raw,receipt = self.d23_poll(source)
        ack = adopt_portal_poll(poll,raw,receipt)
        before = self.store._desktop_outbox.verify()
        def signed_changed(edit):
            response = _load(raw)
            batch = response["result"]["batch"]
            edit(batch,batch["events"][0])
            proof = dict(receipt["proof"],response_sha256=digest(response),batch_sha256=digest(batch))
            return _pack(response),dict(proof=proof,signature=hmac.digest(self.witness_key,_pack(proof),"sha256").hex())
        for key in ("peer_id","security_epoch_id","stream_id"):
            changed,proof = signed_changed(lambda batch,event: event.update({key:uid()}))
            with self.assertRaises(OutboxQuarantined):
                adopt_portal_poll(poll,changed,proof)
        def changed_payload(batch,event):
            event["payload"]["account_id"] = uid()
            event["payload_sha256"] = digest(event["payload"])
        changed,proof = signed_changed(changed_payload)
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(poll,changed,proof)
        changed,proof = signed_changed(lambda batch,event:event.update(stream_sequence=2))
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(poll,changed,proof)
        with self.assertRaises((ValueError,OutboxQuarantined,d19.PeerDenied)):
            adopt_portal_poll(replace(poll,socket=self.server),raw,receipt)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.assertEqual(adopt_portal_poll(poll,raw,receipt),ack)

    def test_d23_rollback_before_commit_and_lost_response(self):
        source,_ = self.d23_claim()
        # The first response is not received/adopted by D.
        self.d23_poll(source,drop=True)
        poll,raw,receipt = self.d23_poll(source)
        before = self.store._desktop_outbox.verify()
        with patch.object(d20_guard._Ticket,"before_commit",side_effect=RuntimeError("before commit")):
            with self.assertRaises(RuntimeError):
                adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.assertIsNone(self.store.active_loan(self.digital))
        self.assertEqual(adopt_portal_poll(poll,raw,receipt)["contiguous_sequence"],1)

    def test_d23_failure_after_commit_is_quarantined(self):
        source,_ = self.d23_claim()
        poll,raw,receipt = self.d23_poll(source)
        with patch.object(d20_guard._Ticket,"after_commit",side_effect=OSError("after commit")):
            with self.assertRaises((OSError,OutboxQuarantined)):
                adopt_portal_poll(poll,raw,receipt)
        self.store.close()
        with self.assertRaises(OutboxQuarantined):
            d20.suite_module.open_fixture(self.root)



    def test_d23_stale_revision_and_generation_are_not_applied(self):
        source,digital = self.d23_claim()
        adopt_portal_poll(*self.d23_poll(source,1))
        self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,
            "loans.retain",completion_date=date.today().isoformat()))
        poll,raw,receipt = self.d23_poll(source)
        before = self.store._desktop_outbox.verify()
        for key in ("expected_loan_revision","expected_cycle_revision","generation"):
            response = _load(raw)
            batch = response["result"]["batch"]
            event = batch["events"][1]
            event["payload"][key] += 1
            if key == "expected_cycle_revision":
                event["payload"]["next_cycle_revision"] += 1
            if key in event:
                event[key] = event["payload"][key]
            event["payload_sha256"] = digest(event["payload"])
            proof = dict(receipt["proof"],response_sha256=digest(response),batch_sha256=digest(batch))
            signed = dict(proof=proof,signature=hmac.digest(self.witness_key,_pack(proof),"sha256").hex())
            with self.assertRaises(OutboxQuarantined):
                adopt_portal_poll(poll,_pack(response),signed)
            self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.assertEqual(adopt_portal_poll(poll,raw,receipt)["contiguous_sequence"],2)

    def test_d23_guard_mismatch_prevents_ack_on_retry(self):
        source,_ = self.d23_claim()
        poll,raw,receipt = self.d23_poll(source)
        adopt_portal_poll(poll,raw,receipt)
        guard = self.store._desktop_outbox.path
        before = guard.read_bytes()
        try:
            guard.write_bytes(b'{}')
            with self.assertRaises((OutboxQuarantined,ValueError)):
                adopt_portal_poll(poll,raw,receipt)
        finally:
            guard.write_bytes(before)



    def d23_physical_request(self):
        self.stage(self.physical)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,1))
        physical = source.snapshot["events"][0]["payload"]
        self.domain(source,"physical_retain",evidence=self.d22_action_evidence(source,
            dict(physical,generation=None),"loans.physical.retain",
            completion_date=date.today().isoformat(),loan_revision=physical["loan_revision"],
            cycle_revision=physical["cycle_revision"]))
        return source

    def d23_assert_physical_rejected(self,source,reason):
        poll,raw,receipt = self.d23_poll(source)
        event = _load(raw)["result"]["batch"]["events"][0]
        before_domain = d20_guard.domain_hash(self.store.db)
        before_events = self.store._desktop_outbox.verify()["stream_sequence"]
        ack = adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(ack["contiguous_sequence"],1)
        self.assertEqual(d20_guard.domain_hash(self.store.db),before_domain)
        self.assertEqual(self.store.db.execute("SELECT completion_id FROM main.d23_inbox").fetchone()[0],None)
        state = self.store._desktop_outbox.verify()
        self.assertEqual(state["stream_sequence"],before_events+1)
        result = _load(self.store.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",
                       (before_events+1,)).fetchone()[0].encode())
        self.assertEqual(result["event_type"],"physical.retain.result")
        self.assertEqual(result["payload"],dict(source_request_id=event["request_id"],
            source_payload_sha256=event["payload_sha256"],card_id=event["payload"]["card_id"],
            loan_id=event["payload"]["loan_id"],status="rejected",reason_code=reason))
        self.assertEqual(adopt_portal_poll(poll,raw,receipt),ack)
        self.assertEqual(self.store._desktop_outbox.verify(),state)
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root)
        self.assertEqual(adopt_portal_poll(*self.d23_poll(source)),ack)
        self.assertEqual(self.store._desktop_outbox.verify(),state)

    def test_d23_physical_rejection_after_local_return(self):
        source = self.d23_physical_request()
        loan = self.store.active_loan(self.physical)
        self.store.mutate("loan.finish",dict(id=loan["id"],date=date.today().isoformat(),
                                           complete=False,retain=False))
        self.d23_assert_physical_rejected(source,"loan_closed")

    def test_d23_physical_rejection_after_local_retain(self):
        source = self.d23_physical_request()
        loan = self.store.active_loan(self.physical)
        self.store.mutate("loan.finish",dict(id=loan["id"],date=date.today().isoformat(),
                                           complete=True,retain=True))
        self.d23_assert_physical_rejected(source,"loan_changed")

    def test_d23_physical_rejection_after_scope_invalidation(self):
        source = self.d23_physical_request()
        # A local publisher edit invalidates the D20 physical projection;
        # no new projection/auth scope has been established.
        self.store.mutate("publisher.save",dict(id=self.publisher,name="TEST-D21-CHANGED"))
        self.d23_assert_physical_rejected(source,"scope_revoked")

    def test_d23_physical_rejection_commit_failure_is_not_acknowledged(self):
        source = self.d23_physical_request()
        loan = self.store.active_loan(self.physical)
        self.store.mutate("loan.finish",dict(id=loan["id"],date=date.today().isoformat(),
                                           complete=False,retain=False))
        poll,raw,receipt = self.d23_poll(source)
        before = self.store._desktop_outbox.verify()
        with patch.object(d20_guard._Ticket,"before_commit",side_effect=RuntimeError("reject commit")):
            with self.assertRaises(RuntimeError):
                adopt_portal_poll(poll,raw,receipt)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM main.d23_inbox").fetchone()[0],0)
        self.d23_assert_physical_rejected(source,"loan_closed")

    def d24_ack(self, ack, source=None, *, drop=False):
        source = self.witness() if source is None else source
        message = self.sync_message("/v1/sync/ack",dict(ack=ack))
        raw = self.deliver(source,message,drop=drop)
        self.assertEqual(_load(raw)["result"]["accepted_ack"],ack)
        return message,raw

    def d24_poll(self, source, after, maximum=100):
        message = self.sync_message("/v1/sync/exchange",
            dict(receive_after=dict(stream_id=self.pstream,sequence=after),max_events=maximum))
        request = _pack(message)
        poll = prepare_portal_poll(self.store,self.desktop,self.client,self.credential,request,witness_key=self.witness_key)
        raw = self.deliver(source,message)
        return poll,raw,self.inbox.committed_poll_receipt(request,raw,connection=self.server)

    def d24_command(self, kind, payload):
        request,operation = uid(),uid()
        with self.store.transaction():
            self.store._desktop_outbox.stage_reservation_command(kind,payload,request_id=request,operation_id=operation)
        return request,operation

    def d24_deny_paper(self):
        before = self.store._desktop_outbox.verify()
        with self.assertRaises((OutboxQuarantined,sqlite3.DatabaseError,ValueError)):
            self.store.mutate("loan.issue",dict(card_id=self.digital,publisher_id=self.publisher,date=date.today().isoformat(),from_box=True))
        self.assertEqual(self.store._desktop_outbox.verify(),before)

    def test_d24_return_ack_surrender_release_and_new_generation(self):
        source,digital = self.d23_claim()
        self.d24_deny_paper()
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=False))
        ack = adopt_portal_poll(*self.d23_poll(source))
        self.d24_deny_paper()
        message,raw = self.d24_ack(ack,drop=True)
        self.assertEqual(self.deliver(self.witness(),message),raw)
        self.d24_deny_paper()
        source = self.witness()
        proof_ack = adopt_portal_poll(*self.d24_poll(source,ack["contiguous_sequence"]))
        self.assertEqual(proof_ack["contiguous_sequence"],3)
        self.assertEqual(self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",(self.digital,)).fetchone()[0],"desktop")
        # Release is a guarded D outbox event; exact repeat cannot append again.
        events = self.witness().snapshot["events"]
        self.assertEqual([e["event_type"] for e in events][-1],"reservation.release")
        self.assertEqual(adopt_portal_poll(*self.d24_poll(source,ack["contiguous_sequence"])),proof_ack)
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4),adopt=False)
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.assertEqual(source.snapshot["events"][-3]["payload"]["generation"],2)
        self.deliver(source,self.exchange(source,5,7))
        self.d24_deny_paper()

    def test_d24_ack_exact_commit_prefix_and_cursor_rejection(self):
        source,digital = self.d23_claim()
        ack = adopt_portal_poll(*self.d23_poll(source))
        snapshot = self.snapshot_portal()
        for changed in (dict(ack,commit_id=uid()),dict(ack,contiguous_sequence=2,committed_watermark=2),dict(ack,security_epoch_id=uid())):
            with self.assertRaises(AccessDenied):
                self.d24_ack(changed)
            self.assertEqual(self.snapshot_portal(),snapshot)
        with self.assertRaises(AccessDenied):
            self.d24_poll(source,1)
        self.d24_ack(ack)
        self.d24_ack(ack)  # independently enveloped duplicate is a no-op
        self.d24_deny_paper()

    def test_d24_revoke_closure_and_result_share_one_authoritative_return(self):
        source,digital = self.d23_claim()
        first = adopt_portal_poll(*self.d23_poll(source))
        self.d24_ack(first)
        loan = self.store.db.execute("SELECT json_extract(envelope,'$.payload.loan_id') FROM d23_inbox WHERE sequence=1").fetchone()[0]
        payload = dict(card_id=digital["card_id"],generation=1,loan_id=loan,reason="admin")
        request,operation = self.d24_command("digital.revoke",payload)
        source = self.witness()
        message = self.exchange(source,4,4)
        raw = self.deliver(source,message)
        self.assertEqual(self.deliver(source,message),raw)
        self.d24_deny_paper()
        ack = adopt_portal_poll(*self.d24_poll(source,1))
        self.assertEqual(ack["contiguous_sequence"],3)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM d23_inbox WHERE json_extract(envelope,'$.event_type')='digital.return'").fetchone()[0],1)
        self.assertFalse(self.store.all("completions"))
        self.d24_deny_paper()
        self.d24_ack(ack)
        adopt_portal_poll(*self.d24_poll(self.witness(),3))
        self.assertEqual(self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",(self.digital,)).fetchone()[0],"desktop")

    def test_d24_unused_fence_releases_only_exact_durable_tombstone(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        freeze = source.snapshot["events"][0]["payload"]
        self.d24_command("reservation.fence",{k:freeze[k] for k in ("card_id","generation","handover_id")})
        self.d24_deny_paper()
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4))
        poll = self.d23_poll(source)
        # Precommit fault must neither ACK nor release.
        with patch.object(d20_guard._Ticket,"_persist",side_effect=sqlite3.OperationalError("before commit")):
            with self.assertRaises(sqlite3.OperationalError):
                adopt_portal_poll(*poll)
        self.d24_deny_paper()
        adopt_portal_poll(*poll)
        self.assertEqual(self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",(self.digital,)).fetchone()[0],"desktop")

    def test_d24_physical_result_requires_projection_and_current_scope(self):
        self.stage(self.physical)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,1))
        physical = dict(source.snapshot["events"][0]["payload"],generation=None)
        evidence = self.d22_action_evidence(source,physical,"loans.physical.retain")
        self.assertEqual(self.domain(source,"physical_retain",evidence=evidence)["status"],"pending")
        adopt_portal_poll(*self.d23_poll(source))
        self.assertEqual(len(self.store.all("completions")),1)
        source = self.witness()
        self.assertEqual([e["event_type"] for e in source.snapshot["events"]],
                         ["physical.loan.project","projection.invalidate","physical.loan.project","physical.retain.result"])
        # A reordered result cannot skip the missing invalidation/projection.
        before = self.snapshot_portal()
        with self.assertRaises(AccessDenied):
            self.deliver(source,self.exchange(source,4,4))
        self.assertEqual(self.snapshot_portal(),before)
        # The refreshed D witness already invalidates the historical scope.
        # Denial is safe; it must not expose the unimported result as success.
        with self.assertRaises(AccessDenied):
            self.domain(source,"physical_retain",evidence=evidence)
        self.deliver(source,self.exchange(source,2,3))
        with self.assertRaises(AccessDenied):
            self.domain(source,"physical_retain",evidence=evidence)
        self.deliver(source,self.exchange(source,4,4))
        self.assertEqual(self.domain(source,"physical_retain",evidence=evidence)["status"],"committed")
        self.deliver(source,self.exchange(source,4,4))
        self.assertEqual(len(self.store.all("completions")),1)
        loan = self.store.active_loan(self.physical)

        class DesktopDay(date):
            @classmethod
            def today(cls):
                return cls.fromisoformat(loan["cycle_start"])

        # Model the paper return on the already committed cycle day, even
        # when the test worker's local calendar is behind Copenhagen.
        with patch("store.date",DesktopDay):
            self.store.mutate("loan.finish",dict(id=loan["id"],date=loan["cycle_start"],complete=False,retain=False))
        source = self.witness()
        self.deliver(source,self.exchange(source,5,5))
        with self.assertRaises(AccessDenied):
            self.domain(source,"physical_retain",evidence=evidence)

    def test_d24_more_than_one_hundred_events_and_restart_without_cursor_jump(self):
        source,digital = self.d23_claim()
        for revision in range(1,102):
            self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,"loans.retain",
                loan_revision=revision,cycle_revision=revision,completion_date=self.d23_v2_day()))
        poll = self.d23_poll(source)
        first = adopt_portal_poll(*poll)
        self.assertEqual(first["contiguous_sequence"],100)
        self.d24_ack(first)
        # Actual guarded Store reopen, original immutable events and receipts.
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)
        source = self.witness()
        last = adopt_portal_poll(*self.d24_poll(source,100))
        self.assertEqual(last["contiguous_sequence"],102)
        self.assertEqual(len(self.store.all("completions")),101)
        self.d24_ack(last)
        self.d24_ack(first)  # known old ACK cannot lower accepted high-water
        self.assertIsNone(adopt_portal_poll(*self.d24_poll(self.witness(),102)))
        self.d24_deny_paper()

    def test_d24_return_wins_revoke_race_and_changed_command_is_denied(self):
        source,digital = self.d23_claim()
        first = adopt_portal_poll(*self.d23_poll(source))
        self.d24_ack(first)
        loan = self.store.active_loan(self.digital)
        external = self.store.db.execute("SELECT object_id FROM d20_objects WHERE module='loans' AND local_id=?",(loan["id"],)).fetchone()[0]
        payload = dict(card_id=digital["card_id"],generation=1,loan_id=external,reason="admin")
        request,operation = self.d24_command("digital.revoke",payload)
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=True))
        source = self.witness()
        raw = self.deliver(source,self.exchange(source,4,4))
        ack = adopt_portal_poll(*self.d24_poll(source,1))
        self.assertEqual(ack["contiguous_sequence"],3)
        self.assertEqual(len(self.store.all("completions")),1)
        events = [json.loads(r[0]) for r in self.store.db.execute("SELECT envelope FROM d23_inbox")]
        self.assertEqual(events[-1]["payload"]["status"],"already_closed")
        before = self.store._desktop_outbox.verify()
        with self.store.transaction():
            self.store._desktop_outbox.stage_reservation_command("digital.revoke",payload,request_id=request,operation_id=operation)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.store._desktop_outbox.stage_reservation_command("digital.revoke",dict(payload,generation=2),request_id=request,operation_id=operation)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.d24_deny_paper()

    def d24_unused_fence_poll(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        freeze = source.snapshot["events"][0]["payload"]
        self.d24_command("reservation.fence",{k:freeze[k] for k in ("card_id","generation","handover_id")})
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4))
        return self.d23_poll(source)

    def test_d24_fence_wrong_generation_hash_and_event_cannot_release(self):
        poll,raw,receipt = self.d24_unused_fence_poll()
        before = self.store._desktop_outbox.verify()
        for field,value in (("generation",2),("handover_id",uid()),("source_payload_sha256","0"*64),
                            ("source_request_id",uid())):
            response = _load(raw)
            batch = response["result"]["batch"]
            event = batch["events"][0]
            event["payload"][field] = value
            if field == "generation" and "generation" in event:
                event["generation"] = value
            event["payload_sha256"] = digest(event["payload"])
            proof = dict(receipt["proof"],batch_sha256=digest(batch),response_sha256=digest(response))
            forged = dict(proof=proof,signature=hmac.digest(self.witness_key,_pack(proof),"sha256").hex())
            with self.assertRaises(OutboxQuarantined):
                adopt_portal_poll(poll,_pack(response),forged)
            self.assertEqual(self.store._desktop_outbox.verify(),before)
            self.d24_deny_paper()
        adopt_portal_poll(poll,raw,receipt)

    def test_d24_unknown_release_commit_outcome_quarantines_after_restart(self):
        poll = self.d24_unused_fence_poll()
        with patch.object(d20_guard._Ticket,"after_commit",side_effect=OSError("lost guard commit")):
            with self.assertRaises((OSError,OutboxQuarantined)):
                adopt_portal_poll(*poll)
        with self.assertRaises((OutboxQuarantined,sqlite3.ProgrammingError)):
            self.store.mutate("loan.issue",dict(card_id=self.digital,publisher_id=self.publisher,
                                               date=date.today().isoformat(),from_box=True))
        self.store.close()
        with self.assertRaises(OutboxQuarantined):
            d20.suite_module.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)

    def d24_r1_reopen(self):
        self.store.close()
        self.store = d20.suite_module.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)
        self.inbox = self.new_inbox()

    def d24_r1_assert_reserved(self, cards=None):
        for local in cards or [self.digital]:
            self.assertEqual(self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",(local,)).fetchone()[0],"reserved")
        self.d24_deny_paper()

    def d24_r1_revoke_payload(self, digital):
        loan = self.store.active_loan(self.digital)
        external = self.store.db.execute("SELECT object_id FROM d20_objects WHERE module='loans' AND local_id=?",(loan["id"],)).fetchone()[0]
        return dict(card_id=digital["card_id"],generation=1,loan_id=external,reason="admin")

    def test_d66_guarded_action_requires_verified_scope_not_just_writer(self):
        before = self.snapshot_portal()
        guard = self.inbox.guard.read_bytes()
        with self.inbox._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                with self.assertRaises(AccessDenied):
                    self.inbox._evaluate_guarded_action(
                        db, None, "mine", self.session(), evidence=None, group_id=None)
            finally:
                db.rollback()
        self.assertEqual(self.snapshot_portal(), before)
        self.assertEqual(self.inbox.guard.read_bytes(), guard)
        self.assertFalse(self.inbox.pending.exists())

    def test_d66_writer_publishes_only_after_verified_exit(self):
        source,digital = self.d23_claim()
        before = self.snapshot_portal()
        guard = self.inbox.guard.read_bytes()
        with self.assertRaises(AccessDenied):
            with self.inbox._guarded_domain_writer("return",connection=self.server,source=source):
                pass  # An empty writer cannot settle a commit.
        self.assertEqual(self.snapshot_portal(),before)
        self.assertEqual(self.inbox.guard.read_bytes(),guard)
        self.assertFalse(self.inbox.pending.exists())

        evidence = self.d22_action_evidence(source,digital,"loans.return",complete=False)
        with self.inbox._guarded_domain_writer("return",connection=self.server,source=source) as action:
            with self.assertRaises(AccessDenied):
                action.published()
            action.execute(self.session(),evidence=evidence)
            self.assertTrue(self.inbox.pending.exists())
            with self.assertRaises(AccessDenied):
                action.published()
            with self.assertRaises(AccessDenied):
                action.execute(self.session(),evidence=evidence)
        self.assertIsInstance(action.published(),dict)
        self.assertFalse(self.inbox.pending.exists())
        self.assertNotEqual(self.inbox.guard.read_bytes(),guard)
        with self.assertRaises(AccessDenied):
            action.execute(self.session(),evidence=evidence)

    def test_d66_writer_cannot_commit_a_caught_action_failure(self):
        source,digital = self.d23_claim()
        before = self.snapshot_portal()
        guard = self.inbox.guard.read_bytes()
        evidence = self.d22_action_evidence(source,digital,"loans.return",complete=False)
        evaluate = self.inbox._evaluate_guarded_action

        def fail_after_writing(*args, **kwargs):
            evaluate(*args, **kwargs)
            raise AccessDenied()

        with patch.object(self.inbox,"_evaluate_guarded_action",side_effect=fail_after_writing) as evaluator:
            with self.assertRaises(AccessDenied):
                with self.inbox._guarded_domain_writer("return",connection=self.server,source=source) as action:
                    with self.assertRaises(AccessDenied):
                        action.execute(self.session(),evidence=evidence)
                    with self.assertRaises(AccessDenied):
                        action.execute(self.session(),evidence=evidence)
            self.assertEqual(evaluator.call_count,1)
        with self.assertRaises(AccessDenied):
            action.published()
        self.assertEqual(self.snapshot_portal(),before)
        self.assertEqual(self.inbox.guard.read_bytes(),guard)
        self.assertFalse(self.inbox.pending.exists())

    def test_d66_writer_does_not_publish_when_final_guard_fails(self):
        source,digital = self.d23_claim()
        evidence = self.d22_action_evidence(source,digital,"loans.return",complete=False)
        with patch.object(self.inbox,"_publish_check",side_effect=AccessDenied()), self.assertRaises(AccessDenied):
            with self.inbox._guarded_domain_writer("return",connection=self.server,source=source) as action:
                action.execute(self.session(),evidence=evidence)
        with self.assertRaises(AccessDenied):
            action.published()
        with self.assertRaises(AccessDenied):
            action.execute(self.session(),evidence=evidence)
        # A committed but unpublished result must survive exact durable retry;
        # withholding delivery must not cause another event.
        before = self.snapshot_portal()
        self.assertIsInstance(self.domain(source,"return",evidence=evidence),dict)
        self.assertEqual(self.snapshot_portal()["c64_outbox"],before["c64_outbox"])

    def test_d66_fixture_v2_keys_are_fresh_bound_and_guarded(self):
        from portal import content_profile as p, fixture_content_v2 as codec
        from portal.fixture_v2_channel import _open_fixture_v2_channel
        from portal.peer_deadlines import DeadlineError
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        origin = "https://ltm-portal-fixture.test:18443"

        def open_channel(url=origin):
            return _open_fixture_v2_channel(self.inbox, connection=self.server, source=source,
                                            origin=url)

        def rows():
            with closing(sqlite3.connect(self.path)) as db:
                return db.execute("SELECT signing_kid,encryption_kid,state FROM b62_server_keys").fetchall()

        with self.assertRaises(p.Denied):
            with open_channel("https://localhost:18443"):
                pass
        self.assertEqual(rows(), [])
        with open_channel() as first:
            old = first.descriptor()
            self.assertEqual(codec.pinned_descriptor(old,p.digest(old),origin=origin),old)
        with self.assertRaises(AccessDenied):
            first.descriptor()
        with open_channel() as second:
            current = second.descriptor()
            self.assertNotEqual(old["signing_kid"],current["signing_kid"])
            self.assertNotEqual(old["encryption_kid"],current["encryption_kid"])
            self.assertCountEqual(rows(),[(old["signing_kid"],old["encryption_kid"],"revoked"),
                (current["signing_kid"],current["encryption_kid"],"active")])
            self.now += 60
            with self.assertRaises(DeadlineError):
                second.descriptor()
        self.assertFalse(self.inbox.pending.exists())

    def test_d66_paired_v2_passkey_and_card_lifecycle_commits_before_publication(self):
        self._paired_v2_passkey_and_card_lifecycle()

    def test_d66_paired_v2_passkey_and_card_desktop_invitation_lifecycle(self):
        self._paired_v2_passkey_and_card_lifecycle(desktop_invitation=True)

    def test_d66_paired_v2_passkey_and_card_synthetic_ib_display(self):
        self._paired_v2_passkey_and_card_lifecycle(synthetic_ib_display=True)

    def _paired_v2_passkey_and_card_lifecycle(self, *, desktop_invitation=False, synthetic_ib_display=False):
        import asyncio
        import cbor2
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from portal import content_profile as p, fixture_content_v2 as codec
        from portal.fixture_v2_http import create_fixture_v2_trial_app
        from portal.content_transport import Reply
        from test_portal_haos_smoke import request as asgi_request
        from portal.fixture_v2_channel import (_open_fixture_v2_channel,
            _FixtureV2AuthTransport, FIXTURE_V2_COOKIE)
        self.stage(self.digital,digital=True)
        if desktop_invitation:
            from scripts.ltm2_v2_fictional_seed import provision_trial_invitation

            provision_trial_invitation(self.store, self.session().account_id)
            self.now = max(self.now,int(datetime.now(timezone.utc).timestamp())+1)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,len(source.snapshot["events"])),adopt=desktop_invitation)
        origin = "https://ltm-portal-fixture.test:18443"
        sign, enc = (p.ECKey.generate_key("P-256") for _ in range(2))
        signing, encryption = p.public_jwk(sign), p.public_jwk(enc)
        cid = str(uuid4())
        now = int(self.now)

        def rows(table):
            with closing(sqlite3.connect(self.path)) as db:
                return db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]

        with _open_fixture_v2_channel(self.inbox,connection=self.server,source=source,
                                      origin=origin) as channel:
            wire = _FixtureV2AuthTransport(channel,monotonic=lambda:self.ticks,
                                            synthetic_ib_display=synthetic_ib_display)
            self.assertEqual("ib.entries" in wire._routes,synthetic_ib_display)
            self.assertNotIn("ib.address.reports",wire._routes)
            self.assertNotIn("ib.delete.requests",wire._routes)
            descriptor = wire.descriptor()
            app = create_fixture_v2_trial_app(wire,account_id=self.session().account_id,
                                               bundle=b"// fixture ASGI-only test")
            headers = [(b"host", origin.removeprefix("https://").encode()), (b"origin", origin.encode()),
                       (b"content-type", b"application/jose")]
            def post(path=codec.ENDPOINT, *, peer="127.0.0.1", scheme="https", extra=(), raw=b""):
                return asyncio.run(asgi_request(app,peer,path,method="POST",
                    headers=[*headers,*extra],body=raw,scheme=scheme))
            home = asyncio.run(asgi_request(app,"127.0.0.1","/",headers=[headers[0]],scheme="https"))
            self.assertEqual(home[0],200)
            self.assertIn(b"/fixture-v2-start.mjs",home[2])
            metadata = asyncio.run(asgi_request(app,"127.0.0.1","/fixture-v2-sign-in",headers=[headers[0]],scheme="https"))
            self.assertEqual(json.loads(metadata[2]),{"descriptor":descriptor,
                "account_id":self.session().account_id,"synthetic_ib_display":synthetic_ib_display})
            self.assertNotIn(p.digest(descriptor).encode(),metadata[2])
            self.assertEqual(post("/v1/content")[0],404)
            self.assertEqual(post(peer="127.0.0.2")[0],400)
            self.assertEqual(post(scheme="http")[0],400)
            self.assertEqual(post(extra=[(b"x-forwarded-proto",b"https")])[0],400)
            self.assertEqual(rows("b12_rate_tokens"),0)
            base = dict(profile=codec.PROFILE,contract_version=codec.VERSION,endpoint=codec.ENDPOINT,
                origin=origin,installation_id=descriptor["installation_id"],
                security_epoch_id=descriptor["security_epoch_id"],direction=p.B2P,client_id=cid,
                client_signing_kid=p.kid(signing),client_encryption_kid=p.kid(encryption),
                server_signing_kid=descriptor["signing_kid"],server_encryption_kid=descriptor["encryption_kid"],
                sender_id=cid,recipient_id=descriptor["installation_id"],key_id=p.kid(signing),
                auth_revision=None,reply_to=None,issued_at=now,expires_at=now+p.TTL)

            def send(operation,payload,*,cookie=None,sid=None,csrf=None,revision=None,ids=None):
                m = dict(base,operation=operation,payload=payload,payload_sha256=p.digest(payload),
                    nonce_id=str(uuid4()),operation_id=ids[0] if ids else str(uuid4()),
                    request_id=ids[1] if ids else str(uuid4()),
                    session_id=sid,csrf=csrf,auth_revision=revision)
                wrapped = codec.seal(m,sign,descriptor["encryption_jwk"],now,origin=origin,direction=p.B2P)
                extra = [] if cookie is None else [(b"cookie", (FIXTURE_V2_COOKIE+"="+cookie).encode())]
                status, response_headers, raw = post(extra=extra,raw=wrapped.encode())
                self.assertEqual(status,200)
                self.assertEqual(response_headers[b"content-type"],b"application/jose")
                self.assertEqual(response_headers[b"cache-control"],b"no-store")
                header = response_headers.get(b"set-cookie")
                reply = Reply(status,raw.decode("ascii"),header.decode("ascii") if header else None,True)
                out = codec.open_message(reply.body,enc,descriptor["signing_jwk"],now,
                                        origin=origin,direction=p.P2B)
                self.assertEqual(out["reply_to"],p.digest(m))
                return reply,out["payload"]

            def bootstrap():
                reply,start = send("bootstrap.begin",dict(signing_jwk=signing,encryption_jwk=encryption,
                                                client_challenge=p.b64(bytes(32))))
                self.assertEqual(start["kind"],"pre_auth")
                name, token = reply.cookie.split(";",1)[0].split("=",1)
                self.assertEqual(name,FIXTURE_V2_COOKIE)
                _, confirmed = send("bootstrap.confirm",{"server_challenge":start["server_challenge"]},
                                    cookie=token,sid=start["session_id"],csrf=start["csrf"])
                self.assertEqual(confirmed,{"confirmed":True})
                return token, start

            def follow(context, token, operation, payload, *, ids=None):
                return send(operation,payload,cookie=token,sid=context["session_id"],csrf=context["csrf"],
                            revision=context["auth_revision"],ids=ids)

            actor = self.session()
            invitation = (wire._issue_committed_desktop_invitation(_pack(source.snapshot["events"][-1]))
                          if desktop_invitation else wire._issue_fixture_invitation(actor.account_id))
            token, start = bootstrap()
            self.assertEqual(rows("b62_auth_requests"),2)
            self.assertEqual(rows("b62_nonces"),2)
            reply, recovery = follow(start,token,"auth.invitation.verify",{"invitation_token":invitation})
            self.assertEqual(recovery["kind"],"recovery_only")
            token = reply.cookie.split("=",1)[1].split(";",1)[0]
            _, options = follow(recovery,token,"auth.options",{"account_id":actor.account_id})
            self.assertEqual(options["kind"],"registration")

            rp = options["publicKey"]["rp"]["id"]
            authenticator = ec.generate_private_key(ec.SECP256R1())
            xy = authenticator.public_key().public_numbers()
            cred_id = uuid4().bytes
            encoded_id = p.b64(cred_id)
            cose = cbor2.dumps({1:2,3:-7,-1:1,-2:xy.x.to_bytes(32,"big"),-3:xy.y.to_bytes(32,"big")})
            rp_hash = hashlib.sha256(rp.encode()).digest()

            def client_data(kind, challenge):
                return p.canonical({"type":kind,"challenge":challenge,"origin":origin,"crossOrigin":False})

            created = client_data("webauthn.create",options["publicKey"]["challenge"])
            registered = rp_hash + bytes([0x45]) + bytes(4) + bytes(16) + len(cred_id).to_bytes(2,"big") + cred_id + cose
            raw = dict(id=encoded_id,rawId=encoded_id,type="public-key",response={
                "clientDataJSON":p.b64(created),"attestationObject":p.b64(cbor2.dumps(
                    {"fmt":"none","attStmt":{},"authData":registered}))})
            reply, authorized = follow(recovery,token,"auth.complete",{"credential":raw})
            self.assertEqual(authorized["kind"],"authenticated")
            self.assertEqual(rows("b12_credentials"),1)
            token = reply.cookie.split("=",1)[1].split(";",1)[0]
            reply, logout = follow(authorized,token,"session.logout",{})
            self.assertTrue(logout["closed"])
            self.assertIn("Max-Age=0",reply.cookie)

            # A fresh content keypair is needed for a new browser session.
            sign, enc = (p.ECKey.generate_key("P-256") for _ in range(2))
            signing, encryption = p.public_jwk(sign), p.public_jwk(enc)
            cid = str(uuid4())
            base.update(client_id=cid,sender_id=cid,client_signing_kid=p.kid(signing),
                        client_encryption_kid=p.kid(encryption),key_id=p.kid(signing))
            token, start = bootstrap()
            _, options = follow(start,token,"auth.options",{"account_id":actor.account_id})
            self.assertEqual(options["kind"],"authentication")
            asserted = client_data("webauthn.get",options["publicKey"]["challenge"])
            auth_data = rp_hash + bytes([0x05]) + (1).to_bytes(4,"big")
            sig = authenticator.sign(auth_data+hashlib.sha256(asserted).digest(),ec.ECDSA(hashes.SHA256()))
            raw = dict(id=encoded_id,rawId=encoded_id,type="public-key",response={
                "clientDataJSON":p.b64(asserted),"authenticatorData":p.b64(auth_data),"signature":p.b64(sig)})
            reply, authorized = follow(start,token,"auth.complete",{"credential":raw})
            self.assertEqual(authorized["kind"],"authenticated")
            token = reply.cookie.split("=",1)[1].split(";",1)[0]
            self.assertEqual(rows("b12_credentials"),1)
            self.assertEqual(rows("c13_attempts"),1)
            self.assertEqual(rows("c64_outbox"),0)
            _, available = follow(authorized,token,"cards.available",{})
            offered, = available["cards"]
            claim_body = {name:offered[name] for name in
                          ("card_id","generation","card_revision","projection_revision")}
            claim_body["idempotency_key"] = str(uuid4())
            claim_ids = (str(uuid4()),str(uuid4()))
            _, claim = follow(authorized,token,"cards.claim",claim_body,ids=claim_ids)
            _, retry = follow(authorized,token,"cards.claim",claim_body,ids=claim_ids)
            self.assertEqual(retry,claim)
            self.assertEqual(rows("c64_outbox"),1)
            _, mine = follow(authorized,token,"cards.mine",{})
            mine_card, = mine["assignments"]
            self.assertEqual(mine_card["loan_id"],claim["loan_id"])
            detail_keys = ("card_id","loan_id","generation","card_revision","projection_revision",
                           "loan_revision","cycle_revision","auth_revision")
            card_ref = {name:mine_card[name] for name in detail_keys}
            _, detail = follow(authorized,token,"cards.detail",card_ref)
            self.assertEqual(detail["card_id"],offered["card_id"])
            _, pdf = follow(authorized,token,"cards.s12",card_ref)
            self.assertEqual(pdf["card_id"],offered["card_id"])
            self.assertIn("s12_front",pdf)
            self.assertNotIn("s12_back",pdf)
            if synthetic_ib_display:
                _, private = follow(authorized,token,"ib.entries",card_ref)
                self.assertEqual(private["state"],"ready")
                entry, = private["entries"]
                self.assertEqual(set(entry),{"address","date"})
                self.assertEqual(entry["address"],"TEST-D66 Address 1")
            _, retained = follow(authorized,token,"loans.retain",
                                 dict(card_ref,idempotency_key=str(uuid4())))
            self.assertTrue(retained["retained"])
            _, updated = follow(authorized,token,"cards.mine",{})
            current, = updated["assignments"]
            ret_body = {name:current[name] for name in detail_keys}
            ret_body.update(idempotency_key=str(uuid4()),complete=False)
            _, returned = follow(authorized,token,"loans.return",ret_body)
            self.assertTrue(returned["closed"])
            _, mine = follow(authorized,token,"cards.mine",{})
            self.assertEqual(mine["assignments"],[])
            if synthetic_ib_display:
                _, dismissed = follow(authorized,token,"ib.entries",{name:current[name] for name in detail_keys})
                self.assertEqual(dismissed["status"],"rejected")
                self.assertNotIn("TEST-D66 Address 1",json.dumps(dismissed))
            self.assertEqual(rows("c64_outbox"),3)
            self.assertFalse(self.inbox.pending.exists())

        # Independent Desktop transaction adopts the committed Portal stream.
        receipt = adopt_portal_poll(*self.d23_poll(source))
        self.assert_portal_return_saved_in_desktop(receipt)

    def assert_portal_return_saved_in_desktop(self, receipt):
        self.assertEqual(receipt["contiguous_sequence"],3)
        rows = self.store.db.execute(
            "SELECT json_extract(envelope,'$.event_type'), local_loan_id, completion_id"
            " FROM main.d23_inbox ORDER BY sequence").fetchall()
        self.assertEqual([row[0] for row in rows],
                         ["digital.claim","digital.retain","digital.return"])
        loan_id = rows[0][1]
        self.assertIsNotNone(loan_id)
        self.assertEqual([row[1] for row in rows],[loan_id]*3)
        completion_id = rows[1][2]
        self.assertIsNotNone(completion_id)
        self.assertEqual([row[2] for row in rows],[None,completion_id,None])
        loan = self.store.require("loans",loan_id)
        self.assertEqual(loan["returned"],self.d23_v2_day())
        self.assertIsNone(loan["return_completion_id"])
        self.assertIsNone(self.store.active_loan(self.digital))
        # Recording the return is not the subsequent reservation release.
        self.assertEqual(self.store.db.execute(
            "SELECT ownership FROM main.d20_cards WHERE local_id=?",
            (self.digital,)).fetchone()[0],"reserved")

    def _v2_browser_journey(self, origin, descriptor, account, invitation, *, route=None, launch_args=None,
                            synthetic_ib_display=False, real_trial_url=None):
        from playwright.sync_api import sync_playwright
        from portal import content_profile as p
        from portal.fixture_v2_channel import FIXTURE_V2_COOKIE
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"),
                                         **(launch_args or {}))
            try:
                context = browser.new_context(locale="en-US",ignore_https_errors=False,
                                              viewport={"width":390,"height":780},has_touch=True)
                page = context.new_page()
                page.set_default_timeout(10000)
                if real_trial_url is None:
                    page.add_init_script(script=f"Date.now = () => {int(self.now)*1000};")
                if route is not None:
                    page.route("**/*",route)
                page.goto(real_trial_url or (origin if route is not None else origin+"/#fixture-key="+p.digest(descriptor)))
                self.assertTrue(page.evaluate("window.isSecureContext"))
                cdp = context.new_cdp_session(page)
                cdp.send("WebAuthn.enable")
                cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                  "protocol":"ctap2","transport":"internal","hasResidentKey":True,
                  "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True}})
                if route is not None:
                    page.evaluate("""async ([descriptor, pin, account, showFictionalIB]) => {
                      const mod = await import('/crypto.mjs');
                      const login = await import('/login.mjs');
                      let options = {};
                      if (showFictionalIB) {
                        const {renderS12Front} = await import('/s12-front.mjs');
                        const ib = await import('/protected-ib-list.mjs');
                        options = {renderS12:renderS12Front, mountIbList:ib.mountProtectedIbList,
                          readS12Back:(result) => {
                            const checked = ib.readIbDisplay(result);
                            if (checked.state !== 'ready') throw new Error('Unconfirmed fictional IB');
                            return checked.entries;
                          }};
                      }
                      login.mountPortalLogin(document.querySelector('#login'), {
                        accountId: account, showMine:true, showAvailable:true, showMap:true, showActions:true,
                        ...options,
                        createReadyClient: async () => {
                          const c = await mod.createFixtureV2ContentClient(descriptor,pin);
                          await c.bootstrap();
                          window.latestFixtureClient = c;
                          return c;
                        },
                      });
                    }""", [descriptor,p.digest(descriptor),account,synthetic_ib_display])
                page.get_by_role("button",name="I have an invitation").click()
                page.get_by_label("Invitation code").fill(invitation)
                page.get_by_role("button",name="Verify invitation").click()
                page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                page.get_by_role("button",name="Continue on this device").click()
                confirmed = page.get_by_text("Sign-in confirmed.",exact=True)
                confirmed.wait_for()
                page.get_by_role("button",name="Sign out of the test").click()
                page.get_by_text("Test sign-in ended.").wait_for()
                page.get_by_role("button",name="Sign in with a passkey").click()
                page.get_by_role("button",name="Continue on this device").click()
                confirmed.wait_for()
                page.get_by_text("You have no active territories.",exact=True).wait_for()
                page.get_by_role("button",name="Load available territories").click()
                take = page.get_by_role("button",name="Take territory · Territory D21-D")
                take.click()
                page.get_by_role("button",name="Cancel",exact=True).click()
                self.assertTrue(take.is_visible())
                take.click()
                page.get_by_role("button",name="Confirm assignment").click()
                page.get_by_text("The territory is saved in Portal. Desktop syncs separately.",exact=True).wait_for()
                page.get_by_role("button",name="View map · Territory D21-D").click()
                page.get_by_role("heading",name="Territory map · D21-D",exact=True).wait_for()
                page.get_by_text("Loading the territory map…",exact=True).wait_for(state="hidden")
                self.assertFalse(page.get_by_text("The map could not be loaded securely.").is_visible())
                if synthetic_ib_display:
                    page.get_by_role("button",name="Show S-12 front",exact=True).click()
                    page.locator("[data-front-view] canvas").wait_for()
                    page.get_by_role("button",name="Show S-12 back",exact=True).click()
                    page.get_by_text("TEST-D66 Address 1",exact=True).wait_for()
                    self.assertFalse(page.locator("[data-front-view] canvas").is_visible())
                    self.assertFalse(page.get_by_role("button",name="Request date change").is_visible())
                    # Exercise layout and controls in the actual served V2 shell,
                    # not only in the isolated map renderer.
                    page.set_viewport_size({"width":320,"height":700})
                    transform = page.locator("[data-map-transform]")
                    page.get_by_role("button",name="Zoom in",exact=True).click()
                    page.get_by_role("button",name="Rotate 45°",exact=True).click()
                    page.locator("[data-map-viewport]").press("ArrowRight")
                    # Intercept the external handoff; the test never contacts Google.
                    # The fictional geographic bounds are (0,0) to (1,1);
                    # rotating, panning and zooming must not change their midpoint.
                    page.evaluate("""() => {
                        window.fixtureMapHandoffs = [];
                        window.open = (...args) => { window.fixtureMapHandoffs.push(args); };
                    }""")
                    maps = page.get_by_role("button",name="Open in Google Maps",exact=True)
                    def decline_maps(dialog):
                        self.assertEqual(dialog.type,"confirm")
                        dialog.dismiss()
                    page.once("dialog",decline_maps)
                    maps.click()
                    self.assertEqual(page.evaluate("window.fixtureMapHandoffs"),[])
                    page.once("dialog",lambda dialog:dialog.accept())
                    maps.click()
                    self.assertEqual(page.evaluate("window.fixtureMapHandoffs"),[[
                        "https://www.google.com/maps/search/?api=1&query=0.50000%2C0.50000",
                        "_blank","noopener,noreferrer"]])
                    adjusted = transform.get_attribute("transform")
                    self.assertIn("translate(18 0)",adjusted)
                    self.assertIn("scale(1.25)",adjusted)
                    self.assertIn("rotate(45)",adjusted)
                    page.get_by_role("button",name="Lock map",exact=True).click()
                    self.assertTrue(page.get_by_role("button",name="Zoom in",exact=True).is_disabled())
                    self.assertEqual(page.locator("[data-map-viewport]").evaluate(
                        "(el) => getComputedStyle(el).touchAction"),"auto")
                    page.get_by_role("button",name="Large map",exact=True).click()
                    dialog = page.get_by_role("dialog")
                    dialog.wait_for()
                    rotation_hint = dialog.locator("[data-map-rotate]")
                    rotation_hint.wait_for()
                    self.assertEqual(page.get_by_text("TEST-D66 Address 1",exact=True).count(),0)
                    page.set_viewport_size({"width":700,"height":320})
                    rotation_hint.wait_for(state="hidden")
                    self.assertTrue(dialog.evaluate("(el) => el.scrollWidth <= el.clientWidth"))
                    self.assertEqual(transform.get_attribute("transform"),adjusted)
                    page.keyboard.press("Escape")
                    dialog.wait_for(state="hidden")
                    self.assertEqual(transform.get_attribute("transform"),adjusted)
                    self.assertTrue(page.get_by_role("button",name="Unlock map",exact=True).is_visible())
                    page.get_by_role("button",name="Unlock map",exact=True).click()
                    page.get_by_role("button",name="Reset view",exact=True).click()
                    self.assertIn("rotate(0) scale(1)",transform.get_attribute("transform"))
                    page.set_viewport_size({"width":390,"height":780})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
                    page.get_by_role("button",name="Show S-12 back",exact=True).click()
                    page.get_by_text("TEST-D66 Address 1",exact=True).wait_for()
                    card = page.get_by_role("button",name="View map · Territory D21-D")
                    active_map = page.get_by_role("heading",name="Territory map · D21-D",exact=True)
                    # Back returns to the list without ending the authenticated
                    # session. Forward may move history but cannot restore IB.
                    page.go_back(wait_until="commit")
                    active_map.wait_for(state="hidden")
                    card.wait_for()
                    self.assertEqual(page.get_by_text("TEST-D66 Address 1",exact=True).count(),0)
                    page.go_forward(wait_until="commit")
                    self.assertFalse(active_map.is_visible())
                    self.assertEqual(page.get_by_text("TEST-D66 Address 1",exact=True).count(),0)
                    page.set_viewport_size({"width":320,"height":320})
                    card.scroll_into_view_if_needed()
                    previous_scroll = page.evaluate("window.scrollY")
                    card.click()
                    active_map.wait_for()
                    page.wait_for_function("""() => {
                        const heading = document.querySelector('#territory-map-title');
                        const rect = heading.getBoundingClientRect();
                        return document.activeElement === heading &&
                            rect.top >= 0 && rect.bottom <= innerHeight;
                    }""")
                    page.evaluate("""() => {
                        window.fixtureMapBackSettled = false;
                        window.addEventListener('popstate', () => { window.fixtureMapBackSettled = true; },
                                                {once:true});
                    }""")
                    page.get_by_role("button",name="Back to My territories",exact=True).click()
                    page.wait_for_function("() => window.fixtureMapBackSettled === true")
                    active_map.wait_for(state="hidden")
                    page.wait_for_function("(y) => Math.abs(window.scrollY - y) <= 1",
                                           arg=previous_scroll)
                    # Verify focus after any cancelled map read has settled
                    # and the actions have been enabled by the subsequent paint.
                    page.wait_for_function("""() =>
                        document.querySelector('[data-loan-choice="return"]:not([disabled])') !== null
                    """)
                    self.assertTrue(card.evaluate("(el) => document.activeElement === el"))
                    page.set_viewport_size({"width":390,"height":780})
                    card.click()
                    active_map.wait_for()
                    page.get_by_role("button",name="Show S-12 back",exact=True).click()
                    page.get_by_text("TEST-D66 Address 1",exact=True).wait_for()
                # Exercise logout from a populated protected view, not only
                # after enrollment when there is no sensitive UI to remove.
                page.get_by_role("button",name="Sign out of the test").click()
                page.get_by_text("Test sign-in ended.",exact=True).wait_for()
                page.get_by_role("heading",name="Territory map · D21-D",
                                 exact=True).wait_for(state="hidden")
                self.assertFalse(page.get_by_role("button",name="View map · Territory D21-D").is_visible())
                self.assertEqual(page.get_by_text("TEST-D66 Address 1",exact=True).count(),0)
                self.assertFalse(any(cookie["name"] == FIXTURE_V2_COOKIE for cookie in context.cookies()))
                page.get_by_role("button",name="Sign in with a passkey").click()
                page.get_by_role("button",name="Continue on this device").click()
                confirmed.wait_for()
                # The assignment survives logout, but the prior protected view
                # must stay closed until the user expressly opens the card again.
                page.get_by_role("button",name="View map · Territory D21-D").wait_for()
                self.assertFalse(page.get_by_role("heading",name="Territory map · D21-D",
                                                  exact=True).is_visible())
                self.assertEqual(page.get_by_text("TEST-D66 Address 1",exact=True).count(),0)
                page.get_by_role("button",name="Report completed and keep territory · Territory D21-D").click()
                page.get_by_role("button",name="Confirm completion",exact=True).click()
                page.get_by_text("The completion is saved in Portal, and you keep the territory. Desktop sync happens separately.",
                                 exact=True).wait_for()
                page.get_by_role("button",name="Return territory · Territory D21-D").click()
                page.get_by_role("checkbox",name="Mark as completed").uncheck()
                page.get_by_role("button",name="Confirm return",exact=True).click()
                page.get_by_text("The return is saved in Portal. Desktop sync happens separately.",exact=True).wait_for()
                page.get_by_text("You have no active territories.",exact=True).wait_for()
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            finally:
                browser.close()

    @unittest.skipUnless(os.environ.get("PORTAL_PRIVATE_DNS_BROWSER") == "1"
                         and os.environ.get("B62_BROWSER_BUNDLE"), "Dedicated V2 Chromium fixture")
    def test_d66_paired_v2_passkey_and_card_browser_journey(self):
        self._paired_v2_browser()

    def _paired_v2_browser(self, *, desktop_write=nullcontext, portal_write=nullcontext,
                           delivered_source=None, frontend=None):
        from portal.fixture_v2_channel import (_open_fixture_v2_channel,
            _FixtureV2AuthTransport, FIXTURE_V2_COOKIE)
        from portal.fixture_content_v2 import ENDPOINT
        if delivered_source is None:
            with desktop_write():
                self.stage(self.digital,digital=True)
            source = self.witness()
            with portal_write():
                self.deliver(source,self.exchange(source,1,3))
        else:
            source = delivered_source
        origin = "https://ltm-portal-fixture.test:18443"
        frontend = frontend if frontend is not None else Path(__file__).resolve().parents[2] / "portal/frontend"
        modules = {"/login.mjs": frontend/"portal-login.mjs",
                   "/passkey.mjs": frontend/"passkey.mjs",
                   "/portal.css": frontend/"portal.css",
                   "/crypto.mjs": Path(os.environ["B62_BROWSER_BUNDLE"])}
        steps = []

        with ExitStack() as lifetime:
            with portal_write():
                channel = lifetime.enter_context(_open_fixture_v2_channel(
                    self.inbox, connection=self.server, source=source, origin=origin))
                wire = _FixtureV2AuthTransport(channel,monotonic=lambda:self.ticks)
                descriptor = wire.descriptor()
                account = self.session().account_id
                invitation = wire._issue_fixture_invitation(account)
            def route(request_route):
                request = request_route.request
                if request.method == "GET" and request.url == origin + "/":
                    return request_route.fulfill(status=200,content_type="text/html",
                        body='<html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1">'
                             '<link rel="stylesheet" href="/portal.css"><title>Private fictional V2</title>'
                             '<main id="login"></main></html>')
                if request.method == "GET" and request.url.startswith(origin + "/"):
                    module = modules.get(request.url[len(origin):])
                    if module is not None:
                        kind = "text/css" if module.suffix == ".css" else "text/javascript"
                        return request_route.fulfill(status=200,content_type=kind,path=str(module))
                if request.method != "POST" or request.url != origin + ENDPOINT:
                    return request_route.abort()
                cookie = request.header_value("cookie") or ""
                matches = [part.partition("=")[2].strip() for part in cookie.split(";")
                           if part.partition("=")[0].strip() == FIXTURE_V2_COOKIE]
                self.assertLessEqual(len(matches),1)
                self.assertEqual(request.header_value("content-type"),"application/jose")
                with portal_write():
                    reply = wire.exchange(request.header_value("origin"),
                                          matches[0] if matches else None,request.post_data)
                headers = {"content-type": "application/jose" if reply.encrypted else "text/plain",
                           "cache-control": "no-store"}
                if reply.cookie:
                    headers["set-cookie"] = reply.cookie
                steps.append(reply.status)
                return request_route.fulfill(status=reply.status,headers=headers,body=reply.body)

            # Browser HTTP is intercepted only in this test; Desktop mTLS is real.
            self._v2_browser_journey(origin,descriptor,account,invitation,route=route)
            self.assertTrue(steps and all(status == 200 for status in steps))

        with portal_write():
            acknowledgment = self.d23_poll(source)
        with desktop_write():
            receipt = adopt_portal_poll(*acknowledgment)
        self.assertEqual(receipt["contiguous_sequence"],3)
        return receipt


    @unittest.skipUnless(os.environ.get("PORTAL_PRIVATE_DNS_BROWSER") == "1"
                         and os.environ.get("B62_BROWSER_BUNDLE"), "Dedicated V2 Chromium TLS fixture")
    def test_d66_paired_v2_passkey_and_card_loopback_tls(self):
        self._paired_v2_loopback_tls()

    @unittest.skipUnless(os.environ.get("PORTAL_PRIVATE_DNS_BROWSER") == "1"
                         and os.environ.get("B62_BROWSER_BUNDLE"), "Dedicated V2 Chromium TLS fixture")
    def test_d66_paired_v2_passkey_and_card_synthetic_ib_loopback_tls(self):
        self._paired_v2_loopback_tls(synthetic_ib_display=True)

    def _paired_v2_loopback_tls(self, *, synthetic_ib_display=False, delivered_source=None,
                                desktop_write=nullcontext, portal_write=nullcontext):
        import time

        from cryptography.hazmat.primitives import serialization

        from portal.config import PRIVATE_FIXTURE_RP
        from portal.fixture_v2_channel import _open_fixture_v2_channel, _FixtureV2AuthTransport
        from scripts.ltm2_v2_loopback import prepare_listener, trial_server
        from test_portal_private_https_preflight import FixtureCA, issue

        if delivered_source is None:
            self.stage(self.digital,digital=True)
            if synthetic_ib_display:
                from scripts.ltm2_v2_fictional_seed import provision_trial_invitation

                provision_trial_invitation(self.store, self.session().account_id)
                self.now = max(self.now,int(datetime.now(timezone.utc).timestamp())+1)
            source = self.witness()
            self.deliver(source,self.exchange(source,1,len(source.snapshot["events"])),adopt=synthetic_ib_display)
        else:
            self.assertFalse(synthetic_ib_display)
            source = delivered_source
        listener = self.enterContext(socket.socket(socket.AF_INET,socket.SOCK_STREAM))
        listener.bind(("127.0.0.1",0))
        listener.listen(64)
        port = listener.getsockname()[1]
        origin = f"https://{PRIVATE_FIXTURE_RP}:{port}"
        ca = FixtureCA()
        ca.addCleanup = self.addCleanup
        ca.setUp()
        cert = issue(PRIVATE_FIXTURE_RP,ca.key,ca.ca.subject,ca.ca_key,san=PRIVATE_FIXTURE_RP)
        chain = ca.write("CERT.pem",cert.public_bytes(serialization.Encoding.PEM))
        verified = prepare_listener(origin,listener,certificate=chain,key=ca.key_path,ca_bundle=ca.ca_path)

        home = ca.root / "browser-home"
        nss = home / ".pki/nssdb"
        nss.mkdir(parents=True)
        xdg = home / ".local/share/pki/nssdb"
        xdg.parent.mkdir(parents=True)
        xdg.symlink_to(nss,target_is_directory=True)
        db = f"sql:{nss}"
        subprocess.run(["certutil","-N","--empty-password","-d",db],check=True)
        subprocess.run(["certutil","-A","-d",db,"-n","Disposable V2 CA","-t","C,,","-i",ca.ca_path],check=True)
        launch = dict(env={**os.environ,"HOME":str(home),"XDG_DATA_HOME":str(home/".local/share")},
                      args=[f"--host-resolver-rules=MAP {PRIVATE_FIXTURE_RP} 127.0.0.1","--no-proxy-server"])

        with portal_write(), _open_fixture_v2_channel(self.inbox,connection=self.server,source=source,
                                                      origin=origin) as channel:
            wire = _FixtureV2AuthTransport(channel,monotonic=lambda:self.ticks,
                                            synthetic_ib_display=synthetic_ib_display)
            descriptor = wire.descriptor()
            account = self.session().account_id
            invitation = (wire._issue_committed_desktop_invitation(_pack(source.snapshot["events"][-1]))
                          if synthetic_ib_display else wire._issue_fixture_invitation(account))
            server = trial_server(wire,verified=verified,account_id=account,
                                  bundle=Path(os.environ["B62_BROWSER_BUNDLE"]).read_bytes())

            def actor():
                try:
                    deadline = time.monotonic()+8
                    while not server.started and time.monotonic()<deadline:
                        time.sleep(.025)
                    self.assertTrue(server.started)
                    # No browser request interception or TLS error override.
                    self._v2_browser_journey(origin,descriptor,account,invitation,launch_args=launch,
                                             synthetic_ib_display=synthetic_ib_display)
                finally:
                    server.stop()

            with ThreadPoolExecutor(max_workers=1) as pool:
                job = pool.submit(actor)
                # The exact D21 SQLite connection stays with its owning thread.
                server.run()
                job.result(timeout=30)

        with portal_write():
            acknowledgment = self.d23_poll(source)
        with desktop_write():
            receipt = adopt_portal_poll(*acknowledgment)
        self.assert_portal_return_saved_in_desktop(receipt)
        return receipt

    def test_d66_owned_writer_cohorts_ingress_replay_and_domain(self):
        # Rehearse the transaction boundary, not a browser or WebAuthn login.
        from portal.content_replay import ReplayJournal
        from portal.content_profile import Denied
        from portal.passkey_auth import PasskeyAuth
        from portal.session_security import Context

        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        session = self.session()
        evidence = self.claim_evidence(source,source.snapshot["events"][1]["payload"])
        ctx = Context(evidence.session_id,"authenticated",session.installation_id,session.epoch_id,
                      session.account_id,session.publisher_id,session.auth_revision,evidence.client_id)
        message = {key:getattr(evidence,key) for key in ("installation_id","client_id",
            "session_id","nonce_id","expires_at","request_id","operation_id","operation","payload_sha256")}
        message["security_epoch_id"] = evidence.epoch_id
        idem = _load(evidence.body)["idempotency_key"]

        def persisted():
            with closing(sqlite3.connect(self.path)) as db:
                return {table:db.execute("SELECT * FROM "+table).fetchall() for table in
                    ("b12_rate_state","b12_rate_tokens","b62_nonces","b62_domain_requests",
                     "b62_server_keys","b12_credentials","c64_loans","c64_outbox")}

        def write(owner, *, durable=True):
            return self.inbox._guarded_transaction(connection=self.server,source=source,
                                                   owner=owner,write=durable)

        with self.inbox._owned_writer() as owner:
            db = owner.db
            auth = PasskeyAuth(db,origin=evidence.origin,rp_id="test.invalid",
                               clock=lambda:datetime.fromtimestamp(self.now,timezone.utc),
                               monotonic=lambda:self.ticks)
            journal = ReplayJournal(db)
            before = persisted()
            with write(owner) as (active,checks):
                self.assertIs(active,db)
                self.assertTrue(auth.charge("a"*43))
                # Exercise a genuine B12 connection-local row without faking a login.
                auth._deadline(evidence,self.ticks+10,self.now+10)
            charged = persisted()
            self.assertEqual(len(charged["b12_rate_tokens"]),1)
            self.assertEqual(charged["b12_rate_tokens"][0][-1],1)
            for table in before.keys()-{"b12_rate_state","b12_rate_tokens"}:
                self.assertEqual(charged[table],before[table])
            self.assertEqual(db.execute("SELECT count(*) FROM temp.b12_final_deadlines").fetchone(),(1,))

            with self.assertRaises(AccessDenied):
                with write(owner,durable=False):
                    journal.reserve(message)
            self.assertEqual(persisted(),charged)

            def claim(checks):
                journal.reserve(message)
                self.assertFalse(journal.domain(ctx,message,idem))
                result, domain_checks = self.inbox._evaluate_guarded_action(
                    db,source,"claim",session,evidence=evidence,group_id=None)
                checks.extend(domain_checks)
                return result

            guard = self.inbox.guard.read_bytes()
            with self.assertRaisesRegex(RuntimeError,"before mixed commit"):
                with write(owner) as (_,checks):
                    claim(checks)
                    auth.finalize(evidence)
                    raise RuntimeError("before mixed commit")
            self.assertEqual(persisted(),charged)
            self.assertEqual(self.inbox.guard.read_bytes(),guard)
            self.assertEqual(db.execute("SELECT count(*) FROM temp.b12_final_deadlines").fetchone(),(1,))

            with write(owner) as (_,checks):
                result = claim(checks)
                auth.finalize(evidence)
            after = persisted()
            self.assertEqual(result["card_id"],_load(evidence.body)["card_id"])
            for table in ("b62_nonces","b62_domain_requests","c64_loans","c64_outbox"):
                self.assertEqual(len(after[table]),1)
            for table in ("b12_rate_tokens","b62_server_keys","b12_credentials"):
                self.assertEqual(after[table],charged[table])
            self.assertEqual(db.execute("SELECT count(*) FROM temp.b12_final_deadlines").fetchone(),(0,))

            with self.assertRaises(Denied):  # Exact nonce cannot be reused.
                with write(owner):
                    journal.reserve(message)
            self.assertEqual(persisted(),after)
            # Later trusted key operations must also use the verified writer;
            # ordinary B62 constructor is still fenced off a marked slot.
            with self.assertRaises(AccessDenied):
                with write(replace(owner)):
                    pass
            with self.assertRaises(AccessDenied):
                with self.inbox._owned_writer():
                    pass

        with self.assertRaises(AccessDenied):
            with write(owner):
                pass
        with self.inbox._owned_writer() as reopened:
            self.assertIsNot(reopened.db,db)
            self.assertEqual(reopened.db.execute("PRAGMA temp_store").fetchone(),(2,))
            self.assertIsNone(reopened.db.execute(
                "SELECT 1 FROM sqlite_temp_schema WHERE name='b12_final_deadlines'").fetchone())
        self.assertEqual(persisted(),after)
        self.assertFalse(self.inbox.pending.exists())

    def test_d66_witness_capture_requires_current_socket_and_exact_stream(self):
        from distrikt.app.peer_binding import PeerDenied

        self.stage(self.digital,digital=True)
        args = dict(store=self.store,desktop=self.desktop,connection=self.client,
                    registry=self.registry,binding=self.binding,credential_id=self.credential,
                    desktop_stream=self.dstream,portal_stream=self.pstream,accounts=self.accounts)
        proof = CommittedSource.capture(**args)
        self.assertEqual(proof.check(),proof.freshness.expires_at)
        with self.assertRaises(AccessDenied):
            CommittedSource.capture(**(args | {"desktop_stream": uid()}))
        self.client.close()
        with self.assertRaises(PeerDenied):
            CommittedSource.capture(**args)

    def test_d66_c64_offline_return_interrupted_import_and_lost_ack(self):
        # The local CLI runs this same regression with the same isolated fixture.
        self.rehearsal_summary = self.exercise_d66_offline_lifecycle()

    def exercise_d66_offline_lifecycle(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        digital = source.snapshot["events"][1]["payload"]
        self.deliver(source,self.sync_message("/v1/sync/hello",{"state":source.hello_state()}))
        self.client.close()
        self.server.close()
        self.store.close()

        def offline(operation,evidence,actor=0):
            return self.inbox.offline_domain(operation,session=self.session(actor),evidence=evidence)

        claim = self.claim_evidence(source,digital)
        claimed = offline("claim",claim)
        self.assertEqual(offline("claim",claim),claimed)
        with self.assertRaises(AccessDenied):
            offline("claim",self.claim_evidence(source,digital),actor=1)
        day = self.d23_v2_day()
        retain = self.d22_action_evidence(source,digital,"loans.retain",completion_date=day)
        offline("retain",retain)
        with self.assertRaises(AccessDenied):
            offline("return",self.d22_action_evidence(source,digital,"loans.return",complete=True,
                completion_date=day))
        returned = self.d22_action_evidence(source,digital,"loans.return",complete=True,
            loan_revision=2,cycle_revision=2,completion_date=day)
        closed = offline("return",returned)
        self.assertEqual(offline("return",returned),closed)
        loan_id = claimed["loan_id"]
        with closing(sqlite3.connect(self.path)) as db:
            history = db.execute("SELECT o.envelope FROM c64_outbox o JOIN events e ON e.event_id=o.event_id "
                                 "ORDER BY e.stream_sequence").fetchall()
        events = [_load(row[0]) for row in history]
        self.assertEqual([e["event_type"] for e in events],
                         ["digital.claim","digital.retain","digital.return"])

        self.store = d20.suite_module.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)
        self.tls = self.acceptor("portal")
        self.inbox = self.new_inbox()
        self.connect_desktop()
        source = self.witness()
        poll,raw,receipt = self.d24_poll(source,0)
        original = d20_guard._Ticket.before_commit

        def interrupt_return(ticket):
            if ticket.inbound_result[0]["event_type"] == "digital.return":
                raise RuntimeError("interrupted before Desktop return commit")
            original(ticket)

        with patch.object(d20_guard._Ticket,"before_commit",interrupt_return):
            with self.assertRaisesRegex(RuntimeError,"interrupted before Desktop return commit"):
                adopt_portal_poll(poll,raw,receipt)
        prefix = adopt_portal_poll(*self.d24_poll(source,0,maximum=2))
        self.assertEqual(prefix["contiguous_sequence"],2)
        self.assertEqual(len(self.store.all("completions")),1)
        with self.assertRaises(AccessDenied):
            self.d24_ack(dict(prefix,contiguous_sequence=3,committed_watermark=3))
        self.d24_ack(prefix)
        self.assertEqual(self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",
                                               (self.digital,)).fetchone()[0],"reserved")

        self.d24_r1_reopen()
        closure = adopt_portal_poll(*self.d24_poll(self.witness(),2))
        self.assertEqual(closure["contiguous_sequence"],3)
        self.assertNotEqual(closure["commit_id"],prefix["commit_id"])
        message,reply = self.d24_ack(closure,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),message),reply)
        surrender = adopt_portal_poll(*self.d24_poll(self.witness(),3))
        self.assertEqual(surrender["contiguous_sequence"],4)
        self.d24_ack(surrender)
        source = self.witness()
        release = self.exchange(source,4,4)
        reply = self.deliver(source,release,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),release),reply)

        self.assertIsNone(self.store.active_loan(self.digital))
        self.assertEqual(self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",
                                               (self.digital,)).fetchone()[0],"desktop")
        imported = self.store.db.execute("SELECT envelope,completion_id FROM d23_inbox "
                                         "ORDER BY sequence").fetchall()
        self.assertEqual([(row[0].encode(),) for row in imported[:3]],history)
        self.assertEqual([row[1] for row in imported[:3]],
                         [None]+[e["payload"]["completion_id"] for e in events[1:]])
        self.assertEqual(len(self.store.all("completions")),2)
        from pdf_export import allocation_rows
        service_day = date.fromisoformat(day)
        report = allocation_rows(self.store.state(),service_day.year+int(service_day.month>=9))
        number = self.store.require("cards",self.digital)["number"]
        self.assertEqual([a["completed"] for row in report if row["number"]==number
                          for a in row["allocations"]],[day,day])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT active,loan_revision,cycle_revision,return_event_id "
                "FROM c64_loans WHERE loan_id=?",(loan_id,)).fetchall(),[(0,3,2,events[2]["event_id"])])
            self.assertEqual(db.execute("SELECT state FROM c64_reservations WHERE card_id=?",
                (digital["card_id"],)).fetchone(),("in_box",))
            self.assertEqual(db.execute("SELECT envelope FROM c64_outbox o JOIN events e "
                "ON e.event_id=o.event_id WHERE e.stream_sequence<=3 ORDER BY e.stream_sequence").fetchall(),history)
            self.assertEqual(db.execute("SELECT count(*) FROM c64_closures WHERE release_event_id IS NOT NULL"
                ).fetchone(),(1,))

        # Report only verified, non-identifying outcomes. Never export fixture keys,
        # database locations, recorded envelopes, IDs or auth/session data.
        return {
            "desktop_issue": "delivered",
            "portal_actions": [e["event_type"] for e in events],
            "desktop_imported_actions": len(imported[:3]),
            "desktop_completions": len(self.store.all("completions")),
            "reservation": "released_to_desktop",
        }

    def test_d66_c65_mixed_journal_and_admin_rejection_after_return(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3),adopt=True)
        digital = source.snapshot["events"][1]["payload"]
        claim = self.claim_evidence(source,digital)
        accepted_claim = self.domain(source,"claim",evidence=claim)
        from types import SimpleNamespace
        from portal.haos_card_journal import _old_member_card_rows
        from portal.assignment_inbox import _mark

        def old_drain():
            account,publisher = self.accounts[0]
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()
                before = _mark(db)
                rows = _old_member_card_rows(db,SimpleNamespace(account_id=account,publisher_id=publisher,group_id=group))
                self.assertEqual(_mark(db),before)
                return rows

        self.assertEqual(old_drain(),{"cards_pending":True,"card_ib_pending":False})
        material = self.material_evidence(source,digital)
        day = self.d23_v2_day()
        note = dict(_load(material.body),note="TEST-D66 note",ib_date=day,idempotency_key=uid())
        evidence = replace(material,operation="ib.note.requests",body=_pack(note),payload_sha256=digest(note))
        with self.assertRaises(AccessDenied):
            self.domain(source,evidence.operation,evidence=evidence,index=1)
        submitted = self.domain(source,evidence.operation,evidence=evidence)
        self.assertEqual(old_drain(),{"cards_pending":True,"card_ib_pending":True})
        self.assertEqual(self.domain(source,evidence.operation,evidence=evidence),submitted)
        from portal.haos_peer_transport import GroupIntentQuery, VerifiedDesktopScope, VerifiedGroupIntent
        from portal.haos_version_gate import VersionPointer

        with closing(sqlite3.connect(self.path)) as db:
            account,publisher = self.accounts[0]
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()
        pair = replace(self.binding,contract_version="1.0.0")
        scope = VerifiedDesktopScope(account,publisher,group,2,True,pair.portal_id,pair.epoch_id,
                                    VersionPointer("desktop",5,"a"*64),binding=pair)
        intent = VerifiedGroupIntent(scope,GroupIntentQuery(publisher,group,2,"TEST-SYD"),
                                     5,VersionPointer("portal",2,"b"*64))
        self.inbox._fence_transfer_admission(connection=self.server,source=source,intent=intent,recheck=lambda:scope)
        with self.assertRaises(AccessDenied):
            self.inbox._fence_transfer_admission(connection=self.server,source=source,
                intent=replace(intent,query=replace(intent.query,target_group="TEST-VEST")),recheck=lambda:scope)
        self.inbox._fence_transfer_admission(connection=self.server,source=source,intent=intent,recheck=lambda:scope)
        self.assertEqual(self.domain(source,"claim",evidence=claim),accepted_claim)
        self.assertEqual(self.domain(source,evidence.operation,evidence=evidence),submitted)
        with self.assertRaises(AccessDenied):
            self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,"loans.retain"))
        fresh_note = dict(note,note="TEST-D66 second note",idempotency_key=uid())
        with self.assertRaises(AccessDenied):
            self.domain(source,evidence.operation,evidence=replace(evidence,body=_pack(fresh_note),
                payload_sha256=digest(fresh_note),request_id=uid(),operation_id=uid()))

        other = dict(note,note="TEST-D66 conflicting replay")
        with self.assertRaises(AccessDenied):
            self.domain(source,evidence.operation,evidence=replace(evidence,body=_pack(other),payload_sha256=digest(other)))
        for operation, extra in (("ib.delete.requests", {}), ("ib.date.requests", {"new_date":day})):
            body = dict(_load(material.body),ib_id=uid(),expected_ib_revision=1,idempotency_key=uid(),**extra)
            with self.assertRaises(AccessDenied):
                self.domain(source,operation,evidence=replace(material,operation=operation,
                    body=_pack(body),payload_sha256=digest(body),request_id=uid(),operation_id=uid()))

        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=False))
        # A local return alone has not reconciled the old membership's obligations.
        self.assertEqual(old_drain(),{"cards_pending":True,"card_ib_pending":True})
        poll,raw,receipt = self.d24_poll(source,0)
        events = _load(raw)["result"]["batch"]["events"]
        self.assertEqual([e["event_type"] for e in events], ["digital.claim","ib.note.request","digital.return"])
        original = d20_guard._Ticket.before_commit

        def interrupt_case(ticket):
            if ticket.inbound_result[0]["event_type"] == "ib.note.request":
                raise RuntimeError("interrupted before IB intake commit")
            original(ticket)

        with patch.object(d20_guard._Ticket,"before_commit",interrupt_case):
            with self.assertRaisesRegex(RuntimeError,"interrupted before IB intake commit"):
                adopt_portal_poll(poll,raw,receipt)
        prefix = adopt_portal_poll(*self.d24_poll(source,0,maximum=1))
        self.assertEqual(prefix["contiguous_sequence"],1)
        with self.assertRaises(AccessDenied):
            self.d24_ack(dict(prefix,contiguous_sequence=3,committed_watermark=3))
        self.d24_ack(prefix)
        self.d24_r1_reopen()
        closure = adopt_portal_poll(*self.d24_poll(self.witness(),1))
        self.assertEqual(closure["contiguous_sequence"],3)
        self.assertEqual(adopt_portal_poll(*self.d24_poll(self.witness(),1)),closure)
        self.assertEqual([row[0].encode() for row in self.store.db.execute(
            "SELECT envelope FROM d23_inbox ORDER BY sequence")], [_pack(event) for event in events])
        self.assertEqual([tuple(row) for row in self.store.db.execute("SELECT case_id,sequence,result_event_id FROM d66_ib_cases")],
                         [(submitted["case_id"],2,None)])
        self.d24_deny_paper()

        acknowledged, ack_reply = self.d24_ack(closure,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),acknowledged),ack_reply)
        surrender = adopt_portal_poll(*self.d24_poll(self.witness(),3))
        self.assertEqual(surrender["contiguous_sequence"],4)
        self.d24_ack(surrender)
        self.assertIsNone(self.store.active_loan(self.digital))

        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Admin","Fictional test password 20!")
        token = accounts.login("TEST-D66 Admin","Fictional test password 20!","TEST-D66")
        role = accounts.save_role(token,"TEST-D66 Member",["ib.view"])
        accounts.save_user(token,"TEST-D66 Member",[role],password="Another fixture password 20!")
        member = accounts.login("TEST-D66 Member","Another fixture password 20!","TEST-D66-member")
        event = events[1]
        decision = dict(case_id=submitted["case_id"],request_event_id=event["event_id"],
                        request_payload_sha256=event["payload_sha256"])
        with self.assertRaises(OutboxQuarantined):
            reject_ib_note(self.store,accounts,member,**decision)
        with self.assertRaises(OutboxQuarantined):
            reject_ib_note(self.store,accounts,token,**dict(decision,request_event_id=uid()))
        result_id = reject_ib_note(self.store,accounts,token,**decision)
        self.d24_r1_reopen()
        self.assertEqual(reject_ib_note(self.store,accounts,token,**decision),result_id)
        source = self.witness()
        result = self.exchange(source,4,5)
        self.assertEqual([e["event_type"] for e in result["body"]["batch"]["events"]],
                         ["reservation.release","ib.case.result"])
        with patch.object(source,"verify_ib_result",return_value=None):
            with self.assertRaises(AccessDenied):
                self.deliver(source,result)
        reply = self.deliver(source,result,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),result,adopt=True),reply)
        status = dict(_load(material.body),case_id=submitted["case_id"])
        with self.assertRaises(AccessDenied):
            self.domain(self.witness(),"ib.cases",evidence=replace(material,operation="ib.cases",
                body=_pack(status),payload_sha256=digest(status)))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT status,case_revision FROM c65_cases").fetchall(),[("rejected",2)])
            self.assertEqual(db.execute("SELECT event_id FROM c65_inbound_receipts").fetchall(),[(result_id,)])
            self.assertEqual(db.execute("SELECT last_sequence FROM c16_source").fetchone(),(5,))
        self.assertEqual(self.store.all("ib"),[])

    def test_d66_c65_r2_authoritative_updates_and_historical_delete(self):
        from io import StringIO
        from scripts.ltm2_fictional_ib_review import review_fictional_ib_case

        source,digital = self.d23_claim()
        material = self.material_evidence(source,digital)
        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 IB","Fictional test password 20!")
        token = accounts.login("TEST-D66 IB","Fictional test password 20!","TEST-D66")
        today = self.d23_v2_day()
        earlier = (date.fromisoformat(today)-timedelta(days=1)).isoformat()

        def submit(operation, **fields):
            body = dict(_load(material.body),idempotency_key=uid(),**fields)
            evidence = replace(material,operation=operation,request_id=uid(),operation_id=uid(),
                               body=_pack(body),payload_sha256=digest(body))
            return self.domain(self.witness(),operation,evidence=evidence)

        def entries(binding=material):
            listed = self.domain(self.witness(),"ib_list",evidence=_load(binding.body))
            self.assertFalse(listed["requires_refresh"])
            return listed["entries"]

        def decide(event, approve=True):
            return decide_ib_case(self.store,accounts,token,case_id=event["payload"]["case_id"],
                request_event_id=event["event_id"],request_payload_sha256=event["payload_sha256"],approve=approve)

        def last_submission(poll):
            return _load(poll[1])["result"]["batch"]["events"][-1]

        def deliver_next(*, drop=False):
            source = self.witness()
            current = self.snapshot_portal()["c16_source"][0][3]
            message = self.exchange(source,current+1,len(source.snapshot["events"]))
            return message,self.deliver(source,message,drop=drop)

        self.assertEqual(entries(),[])
        address = submit("ib.address.reports",address_id=self.ib_address,address_revision=1,ib_date=today)
        poll = self.d24_poll(self.witness(),0)
        address_event = last_submission(poll)
        bad = copy.deepcopy(poll[2]["proof"])
        bad["ib_submissions"][address_event["event_id"]]["account_id"] = self.accounts[1][0]
        bad_proof = {"proof":bad,"signature":hmac.digest(self.witness_key,_pack(bad),"sha256").hex()}
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(poll[0],poll[1],bad_proof)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM d66_ib_entries").fetchone()[0],0)
        first = adopt_portal_poll(*poll)
        self.assertEqual(first,adopt_portal_poll(*poll))
        self.assertEqual(self.witness().snapshot["events"][-1]["payload"]["case_id"],address["case_id"])
        source = self.witness()
        verify = source.verify_ib_result

        def foreign_snapshot(raw, original):
            proof = verify(raw,original)
            return replace(proof,snapshot=_pack(dict(_load(proof.snapshot),handover_id=uid())))

        message = self.exchange(source,4,4)
        with patch.object(source,"verify_ib_result",side_effect=foreign_snapshot):
            with self.assertRaises(AccessDenied):
                self.deliver(source,message)
        reply = self.deliver(source,message,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),message),reply)
        original_entry, = entries()
        self.assertEqual(original_entry["address_id"],self.ib_address)
        self.assertEqual(original_entry["ib_revision"],1)
        with self.assertRaises(AccessDenied):
            submit("ib.address.reports",address_id=self.ib_address,address_revision=1,ib_date=today)

        note = submit("ib.note.requests",note="TEST-D66 approved note",ib_date=today)
        poll = self.d24_poll(self.witness(),0)
        note_event = last_submission(poll)
        adopt_portal_poll(*poll)
        self.assertEqual(note_event["payload"]["case_id"],note["case_id"])
        view_only = accounts.save_role(token,"TEST-D66 view only",["ib.view"])
        accounts.save_user(token,"TEST-D66 Reader",[view_only],password="Fictional reader password 20!")
        reader = accounts.login("TEST-D66 Reader","Fictional reader password 20!","TEST-D66-reader")
        with self.assertRaises(OutboxQuarantined):
            pending_ib_reviews(self.store,accounts,reader)
        with self.assertRaises(OutboxQuarantined):
            pending_ib_reviews(self.store,accounts,token,limit=51)
        before_review = self.store._desktop_outbox.verify()
        preview, = pending_ib_reviews(self.store,accounts,token,limit=1)
        self.assertEqual(self.store._desktop_outbox.verify(),before_review)
        decision = {key:preview.pop(key) for key in ("case_id","request_event_id","request_payload_sha256")}
        self.assertEqual(preview,{"kind":"ib.note.request","territory_number":"D21-D",
                                  "note":"TEST-D66 approved note","proposed_date":today})
        self.assertEqual(decision,{"case_id":note["case_id"],"request_event_id":note_event["event_id"],
                                   "request_payload_sha256":note_event["payload_sha256"]})
        result = decide_ib_case(self.store,accounts,token,approve=True,**decision)
        self.d24_r1_reopen()
        self.assertEqual(decide(note_event),result)
        with self.assertRaises(OutboxQuarantined):
            decide(note_event,approve=False)
        deliver_next()
        self.assertIn("TEST-D66 approved note",[entry.get("approved_note") for entry in entries()])
        self.assertEqual(pending_ib_reviews(self.store,accounts,token),[])

        target = {"ib_id":original_entry["ib_id"],"expected_ib_revision":1}
        submit("ib.date.requests",new_date=earlier,**target)
        poll = self.d24_poll(self.witness(),0)
        date_event = last_submission(poll)
        self.assertTrue({"card_id","loan_id","account_id"}.isdisjoint(date_event["payload"]))
        bad = copy.deepcopy(poll[2]["proof"])
        bad["ib_submissions"][date_event["event_id"]]["desktop_sequence"] = 3
        rewind = {"proof":bad,"signature":hmac.digest(self.witness_key,_pack(bad),"sha256").hex()}
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(poll[0],poll[1],rewind)
        adopt_portal_poll(*poll)
        review, = pending_ib_reviews(self.store,accounts,token)
        self.assertEqual(review["affected_entry"],{"description":"TEST-D66 Address 1","date":today})
        before = self.snapshot_portal()
        ui = StringIO()
        with self.assertRaises(OutboxQuarantined):
            review_fictional_ib_case(self.store,accounts,reader,stdin=StringIO("1\nGODKEND\n"),stdout=ui)
        self.assertEqual(ui.getvalue(),"")
        self.assertFalse(review_fictional_ib_case(
            self.store,accounts,token,stdin=StringIO("1\n\n"),stdout=ui))
        self.assertEqual(pending_ib_reviews(self.store,accounts,token),[review])
        self.assertTrue(review_fictional_ib_case(
            self.store,accounts,token,stdin=StringIO("1\nGODKEND\n"),stdout=ui))
        self.assertIn(f"TEST-D66 Address 1 · {today} → {earlier}",ui.getvalue())
        self.assertNotIn(target["ib_id"],ui.getvalue())
        self.assertNotIn(date_event["event_id"],ui.getvalue())
        self.assertEqual(self.snapshot_portal(),before)
        deliver_next()
        dated = next(entry for entry in entries() if entry["ib_id"] == target["ib_id"])
        self.assertEqual((dated["ib_revision"],dated["ib_date"]),(2,earlier))
        with self.assertRaises(AccessDenied):
            submit("ib.delete.requests",**target)
        submit("ib.delete.requests",**dict(target,expected_ib_revision=2))
        note_entry = next(entry for entry in entries() if "approved_note" in entry)
        submit("ib.date.requests",new_date=earlier,ib_id=note_entry["ib_id"],expected_ib_revision=note_entry["ib_revision"])
        source = self.witness()
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=False))
        poll = self.d24_poll(self.witness(),0)
        p_events = _load(poll[1])["result"]["batch"]["events"]
        deletion = next(event for event in p_events if event["event_type"] == "ib.delete.request")
        delayed_date = next(event for event in p_events if event["event_type"] == "ib.date.request"
                            and event["payload"]["ib_id"] == note_entry["ib_id"])
        ack = adopt_portal_poll(*poll)
        self.d24_ack(ack)
        self.d24_deny_paper()
        surrender = adopt_portal_poll(*self.d24_poll(self.witness(),ack["contiguous_sequence"]))
        self.d24_ack(surrender)
        deliver_next()
        with self.assertRaises(AccessDenied):
            entries()

        self.stage(self.digital,digital=True)
        deliver_next()
        source = self.witness()
        next_projection = source.snapshot["events"][-2]["payload"]
        self.domain(source,"claim",evidence=self.claim_evidence(source,next_projection))
        active = self.material_evidence(source,next_projection)
        self.assertEqual(next_projection["generation"],2)
        self.assertEqual(len(entries(active)),2)
        self.d24_r1_reopen()
        pending = pending_ib_reviews(self.store,accounts,token)
        self.assertEqual([row["kind"] for row in pending],["ib.delete.request","ib.date.request"])
        self.assertNotIn("ib_id",str(pending))
        self.assertEqual(pending[1]["proposed_date"],earlier)
        self.assertEqual(pending[0]["affected_entry"],{"description":"TEST-D66 Address 1","date":earlier})
        self.assertEqual(pending[1]["affected_entry"],{"description":"TEST-D66 approved note","date":today})
        decide(delayed_date)
        before = self.snapshot_portal()
        ui = StringIO()
        self.assertTrue(review_fictional_ib_case(
            self.store,accounts,token,stdin=StringIO("1\nGODKEND\n"),stdout=ui))
        self.assertIn(f"Slet IB-post · TEST-D66 Address 1 · {earlier}",ui.getvalue())
        self.assertNotIn(target["ib_id"],ui.getvalue())
        self.assertEqual(self.snapshot_portal(),before)
        delete_result = decide(deletion)  # Existing decision is replayed without a new event.
        self.assertEqual(pending_ib_reviews(self.store,accounts,token),[])
        witness = self.witness()
        last = len(witness.snapshot["events"])
        message = self.exchange(witness,last-1,last)
        verify = witness.verify_ib_result

        def omits_unrelated_entry(raw, original):
            proof = verify(raw,original)
            if _load(raw)["event_id"] != delete_result:
                return proof
            update = _load(proof.snapshot)
            return replace(proof,snapshot=_pack(dict(update,ib_entries=[])))

        with patch.object(witness,"verify_ib_result",side_effect=omits_unrelated_entry):
            with self.assertRaises(AccessDenied):
                self.deliver(witness,message)
        self.assertEqual(len(entries(active)),2)
        self.deliver(witness,message)
        kept, = entries(active)
        self.assertEqual((kept["approved_note"],kept["ib_date"],kept["ib_revision"]),
                         ("TEST-D66 approved note",earlier,2))
        with self.assertRaises(AccessDenied):
            entries()
        self.assertEqual([tuple(row) for row in self.store.db.execute(
            "SELECT ib_revision,deleted FROM d66_ib_entries WHERE ib_id=?",(target["ib_id"],))],[(3,1)])
        self.assertEqual(self.store.all("ib"),[])

    def test_d66_directory_congregation_statistics_through_paired_inbox(self):
        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Statistics", "Fictional test password 20!")
        token = accounts.login("TEST-D66 Statistics", "Fictional test password 20!", "TEST-D66")
        kind = "congregation.statistics.project"

        def publish():
            publish_directory(self.store,accounts,token,kind=kind)
            self.now = max(self.now,int(datetime.now(timezone.utc).timestamp()))
            return self.witness()

        def read(source, **kwargs):
            return self.inbox.domain("congregation_statistics",connection=self.server,source=source,
                                     session=self.session(),**kwargs)

        def verify(source,raw):
            event = source.events.get(raw)
            versions = [item for item in source.events.values() if item["event_type"] == kind]
            if versions and event == versions[-1] and event["event_id"] in source.snapshot["directory_admin"]:
                return DesktopEvidence(source.freshness)
            return None

        self.stage(self.physical)
        initial = self.witness()
        self.deliver(initial,self.exchange(initial,1,1),adopt=True)
        source = publish()
        self.deliver(source,self.exchange(source,2,2))
        with self.assertRaises(AccessDenied):
            read(source)
        with patch.object(source,"verify_statistics_projection",side_effect=lambda raw: verify(source,raw),create=True):
            with self.assertRaises(AccessDenied):
                read(source)
            with patch.object(source,"disclosure_safe",return_value=True,create=True):
                first = read(source)
                self.assertEqual(first["statistics_revision"],1)
                self.assertEqual(set(first["periods"]),{"calendar","service","rolling"})
                self.assertNotIn("publisher_id",json.dumps(first))
                with self.assertRaises(AccessDenied):
                    read(source,group_id=self.binding.portal_id)
            with patch.object(source,"disclosure_safe",side_effect=[True,False],create=True):
                with self.assertRaises(AccessDenied):
                    read(source)

        next_source = publish()
        self.deliver(next_source,self.exchange(next_source,3,3))
        self.d24_r1_reopen()
        current = self.witness()
        with patch.object(current,"verify_statistics_projection",side_effect=lambda raw: verify(current,raw),create=True):
            with patch.object(current,"disclosure_safe",return_value=True,create=True):
                self.assertEqual(read(current)["statistics_revision"],2)

    def test_d66_directory_invitation_commits_only_metadata_before_one_local_token(self):
        from portal.fixture_v2_channel import _open_fixture_v2_channel, _FixtureV2AuthTransport

        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Directory","Fictional test password 20!")
        token = accounts.login("TEST-D66 Directory","Fictional test password 20!","TEST-D66")
        account_id = self.accounts[0][0]
        publish_directory(self.store,accounts,token,kind="authorization.snapshot",target_id=account_id)
        publish_directory(self.store,accounts,token,kind="account.invite",target_id=account_id)
        with self.assertRaises(OutboxQuarantined):
            publish_directory(self.store,accounts,token,kind="account.invite",target_id=account_id)
        self.now = max(self.now,int(datetime.now(timezone.utc).timestamp())+1)
        source = self.witness()
        event = source.snapshot["events"][-1]
        self.assertEqual(event["event_type"],"account.invite")
        self.assertEqual(set(event["payload"]),
            {"account_id","publisher_id","auth_revision","invitation_id","expires_at"})
        self.assertEqual(event["payload"]["auth_revision"],2)
        raw = _pack(event)

        def channel():
            return _open_fixture_v2_channel(self.inbox,connection=self.server,source=source,
                                            origin="https://ltm-portal-fixture.test:18443")

        with channel() as before:
            wire = _FixtureV2AuthTransport(before,monotonic=lambda:self.ticks)
            with self.assertRaises(AccessDenied):
                wire._issue_committed_desktop_invitation(raw)
        batch = self.exchange(source,1,2)
        response = self.deliver(source,batch,drop=True)
        self.assertEqual(self.deliver(source,batch,adopt=True),response)
        with channel() as after:
            wire = _FixtureV2AuthTransport(after,monotonic=lambda:self.ticks)
            secret = wire._issue_committed_desktop_invitation(raw)
            self.assertRegex(secret,r"^[0-9a-f]{64}$")
            self.assertNotIn(secret.encode(),response)
            self.assertNotIn(secret.encode(),raw)
            self.assertNotIn(secret.encode(),self.path.read_bytes())
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT account_id,sequence,revision FROM c13_invitations").fetchall(),
                             [(account_id,2,2)])
        with channel() as restarted:
            wire = _FixtureV2AuthTransport(restarted,monotonic=lambda:self.ticks)
            with self.assertRaises(AccessDenied):
                wire._issue_committed_desktop_invitation(raw)
        self.assertFalse(self.inbox.pending.exists())

    def test_d66_directory_invitation_expired_metadata_drains_without_grant(self):
        from portal.fixture_v2_channel import _open_fixture_v2_channel, _FixtureV2AuthTransport

        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Directory","Fictional test password 20!")
        token = accounts.login("TEST-D66 Directory","Fictional test password 20!","TEST-D66")
        account_id = self.accounts[0][0]
        publish_directory(self.store,accounts,token,kind="authorization.snapshot",target_id=account_id)
        publish_directory(self.store,accounts,token,kind="account.invite",target_id=account_id)
        self.now = max(self.now,int(datetime.now(timezone.utc).timestamp())+1)
        self.d23_v2_advance(61)
        source = self.witness()
        raw = _pack(source.snapshot["events"][-1])
        self.deliver(source,self.exchange(source,1,2),adopt=True)
        self.assertEqual(self.snapshot_portal()["c16_source"][0][3],2)
        with _open_fixture_v2_channel(self.inbox,connection=self.server,source=source,
                                      origin="https://ltm-portal-fixture.test:18443") as channel:
            wire = _FixtureV2AuthTransport(channel,monotonic=lambda:self.ticks)
            with self.assertRaises(AccessDenied):
                wire._issue_committed_desktop_invitation(raw)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM c13_invitations").fetchone(),(0,))
        self.assertFalse(self.inbox.pending.exists())

    def test_d66_directory_group_move_disable_and_least_privilege(self):
        fixtures = generate("small")
        first, second = [group["group_id"] for group in fixtures["groups"]]
        count_first = sum(publisher["group_id"] == first for publisher in fixtures["publishers"])
        count_second = sum(publisher["group_id"] == second for publisher in fixtures["publishers"])
        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Directory","Fictional test password 20!")
        token = accounts.login("TEST-D66 Directory","Fictional test password 20!","TEST-D66")
        account_id = self.accounts[0][0]

        from desktop_directory import read_delivered_account_scope

        def desktop_scope(group, revision, now=None):
            return read_delivered_account_scope(self.store,account_id=account_id,
                publisher_id=self.accounts[0][1],group_id=group,role="group_assistant",
                revision=revision,now=now)

        def publish(kind,target):
            publish_directory(self.store,accounts,token,kind=kind,target_id=target)

        def group(source,group_id,session):
            return self.inbox.domain("group_status",connection=self.server,source=source,
                                     session=session,group_id=group_id)

        def mine(source,session,**kwargs):
            return self.inbox.domain("group_mine",connection=self.server,source=source,
                                     session=session,**kwargs)

        self.stage(self.physical)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,1),adopt=True)
        publish("authorization.snapshot",account_id)
        publish("group.status.project",first)
        publish("group.status.project",second)
        self.now = max(self.now,int(datetime.now(timezone.utc).timestamp()))
        source = self.witness()
        initial = self.exchange(source,2,4)
        with self.assertRaises(OutboxQuarantined):
            desktop_scope(first,2)
        with patch.object(source,"verify_account_event",return_value=False):
            with self.assertRaises(AccessDenied):
                self.deliver(source,initial)
        reply = self.deliver(source,initial,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),initial,adopt=True),reply)

        scope = desktop_scope(first,2)
        self.assertEqual(scope.delivered_sequence,4)
        self.assertEqual(_load(scope.event)["payload"]["group_id"],first)
        from scripts.ltm2_haos_peer_bridge import _receive_account_scope, _send_account_scope
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(_receive_account_scope,self.inbox,self.server)
            self.assertTrue(_send_account_scope(self.client,read_scope=lambda:desktop_scope(first,2),
                authorize=lambda:self.desktop.authorize_transport(self.client,self.credential)))
            result.result(timeout=3)
        self.assertTrue(self.inbox.verify_committed_account_scope(scope.event,
            stream_id=scope.stream_id,watermark=scope.delivered_sequence,
            delivery_commit=scope.delivered_commit_id,connection=self.server))
        with self.assertRaises(AccessDenied):
            self.inbox.verify_committed_account_scope(scope.event,stream_id=scope.stream_id,
                watermark=scope.delivered_sequence,delivery_commit=uid(),connection=self.server)
        with self.assertRaises(OutboxQuarantined):
            desktop_scope(first,2,datetime.fromisoformat(_load(scope.event)["payload"]["expires_at"]))

        source = self.witness()
        assistant = replace(self.session(),auth_revision=2)
        with patch.object(source,"verify_group_projection",wraps=source.verify_group_projection) as verify:
            for group_id, session in ((second,assistant),(first,self.session()),(second,self.session(1))):
                with self.assertRaises(AccessDenied):
                    group(source,group_id,session)
            verify.assert_not_called()
        with self.assertRaises(AccessDenied):
            mine(source,assistant,group_id=second)
        with self.assertRaises(AccessDenied):
            mine(source,self.session(1))
        roster = mine(source,assistant)
        self.assertEqual(roster,group(source,first,assistant))
        self.assertEqual(len(roster),count_first)
        own = next(member for member in roster if member["publisher_id"] == assistant.publisher_id)
        self.assertEqual(set(own),{"publisher_id","display_name","group_id","loans"})
        self.assertEqual(len(own["loans"]),1)
        self.assertEqual(set(own["loans"][0]),{"card_id","card_number","issued_date","loan_type","age_days","overdue_boolean"})
        self.assertEqual(own["loans"][0]["loan_type"],"physical")
        self.assertEqual(len([member for member in roster if not member["loans"]]),count_first-1)
        self.assertNotIn(b"4512345678",_pack(source.snapshot["events"]))

        self.store.mutate("publisher.save",dict(id=self.publisher,name="TEST-D21-PUBLISHER",group="TEST-GROUP-02"))
        with self.assertRaises(OutboxQuarantined):
            desktop_scope(first,2)
        publish("authorization.snapshot",account_id)
        publish("group.status.project",first)
        publish("group.status.project",second)
        self.now = max(self.now,int(datetime.now(timezone.utc).timestamp()))
        source = self.witness()
        move = self.exchange(source,5,len(source.snapshot["events"]))
        self.deliver(source,move,adopt=True)
        mover = replace(assistant,auth_revision=3)
        with self.assertRaises(AccessDenied):
            group(source,first,assistant)
        with self.assertRaises(AccessDenied):
            group(source,first,mover)
        with self.assertRaises(AccessDenied):
            mine(source,assistant)
        self.assertEqual(mine(source,mover),group(source,second,mover))
        self.assertEqual(len(mine(source,mover)),count_second+1)

        publish("account.disable",account_id)
        source = self.witness()
        last = len(source.snapshot["events"])
        disable = self.exchange(source,last,last)
        reply = self.deliver(source,disable,drop=True)
        self.d24_r1_reopen()
        source = self.witness()
        self.assertEqual(self.deliver(source,disable,adopt=True),reply)
        for session in (mover,replace(mover,auth_revision=4)):
            with self.assertRaises(AccessDenied):
                group(source,second,session)
            with self.assertRaises(AccessDenied):
                mine(source,session)
        with self.assertRaises(OutboxQuarantined):
            publish("authorization.snapshot",account_id)

    def test_d66_directory_r2_expired_snapshot_drains_through_disable(self):
        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Directory","Fictional test password 20!")
        token = accounts.login("TEST-D66 Directory","Fictional test password 20!","TEST-D66")
        account_id = self.accounts[0][0]
        publish_directory(self.store,accounts,token,kind="authorization.snapshot",target_id=account_id)
        self.now = max(self.now,int(datetime.now(timezone.utc).timestamp()))
        self.d23_v2_advance(61)
        source = self.witness()
        snapshot = self.exchange(source,1,1)
        reply = self.deliver(source,snapshot,drop=True)
        self.d24_r1_reopen()
        source = self.witness()
        self.assertEqual(self.deliver(source,snapshot,adopt=True),reply)
        self.assertEqual(self.snapshot_portal()["c16_source"][0][3],1)
        revised = replace(self.session(),auth_revision=2)
        with patch.object(source,"account_freshness",return_value=source.freshness):
            for session in (self.session(),revised):
                with self.assertRaises(AccessDenied):
                    self.inbox.domain("available",connection=self.server,source=source,session=session)

        publish_directory(self.store,accounts,token,kind="account.disable",target_id=account_id)
        self.d23_v2_advance(90)
        source = self.witness()
        disable = self.exchange(source,2,2)
        reply = self.deliver(source,disable,drop=True)
        self.d24_r1_reopen()
        source = self.witness()
        self.assertEqual(self.deliver(source,disable,adopt=True),reply)
        self.assertEqual(self.snapshot_portal()["c16_source"][0][3],2)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT auth_revision,enabled FROM accounts WHERE account_id=?",
                                        (account_id,)).fetchone(),(3,0))
        with patch.object(source,"account_freshness",return_value=source.freshness):
            with self.assertRaises(AccessDenied):
                self.inbox.domain("available",connection=self.server,source=source,
                                  session=replace(revised,auth_revision=3))

    def test_d66_directory_r2_paper_and_account_rosters_arrive_first(self):
        fixtures = generate("small")
        first, second = [group["group_id"] for group in fixtures["groups"]]
        paper_member = fixtures["publishers"][2]
        accounts = ProfileAccounts(self.root)
        accounts.bootstrap("TEST-D66 Directory","Fictional test password 20!")
        token = accounts.login("TEST-D66 Directory","Fictional test password 20!","TEST-D66")
        account_id = self.accounts[0][0]

        def publish(kind,target):
            publish_directory(self.store,accounts,token,kind=kind,target_id=target)

        def sync_next():
            self.now = max(self.now,int(datetime.now(timezone.utc).timestamp()))
            source = self.witness()
            saved = self.snapshot_portal()["c16_source"]
            current = saved[0][3] if saved else 0
            self.deliver(source,self.exchange(source,current+1,len(source.snapshot["events"])))

        assistant = replace(self.session(),auth_revision=2)
        overseer = replace(self.session(1),auth_revision=2)

        def roster(group,session):
            result = self.inbox.domain("group_status",connection=self.server,source=self.witness(),
                                       session=session,group_id=group)
            return {member["publisher_id"] for member in result}

        self.stage(self.physical)
        sync_next()
        for account, _ in self.accounts:
            publish("authorization.snapshot",account)
        publish("group.status.project",first)
        publish("group.status.project",second)
        sync_next()
        pid = paper_member["publisher_id"]
        self.assertIn(pid,roster(first,assistant))
        self.assertNotIn(pid,roster(second,overseer))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertIsNone(db.execute("SELECT account_id FROM accounts WHERE publisher_id=?",(pid,)).fetchone())
        local = self.store.db.execute("SELECT local_id FROM d20_objects WHERE module='publishers' AND object_id=?",
                                      (pid,)).fetchone()[0]
        self.store.mutate("publisher.save",dict(id=local,name=paper_member["label"],group="TEST-GROUP-02"))
        publish("group.status.project",second)
        sync_next()
        self.d24_r1_reopen()
        for group, session in ((first,assistant),(second,overseer)):
            with self.assertRaises(AccessDenied):
                roster(group,session)
        publish("group.status.project",first)
        sync_next()
        self.assertNotIn(pid,roster(first,assistant))
        self.assertIn(pid,roster(second,overseer))

        # Reverse the paper move and deliver the old group's removal first.
        self.store.mutate("publisher.save",dict(id=local,name=paper_member["label"],group="TEST-GROUP-01"))
        publish("group.status.project",second)
        sync_next()
        self.assertNotIn(pid,roster(first,assistant))
        self.assertNotIn(pid,roster(second,overseer))
        publish("group.status.project",first)
        sync_next()
        self.assertIn(pid,roster(first,assistant))
        self.assertNotIn(pid,roster(second,overseer))

        self.store.mutate("publisher.save",dict(id=self.publisher,name="TEST-D21-PUBLISHER",group="TEST-GROUP-02"))
        publish("group.status.project",first)
        publish("group.status.project",second)
        sync_next()
        for group, session in ((first,assistant),(second,overseer)):
            with self.assertRaises(AccessDenied):
                roster(group,session)
        publish("authorization.snapshot",account_id)
        sync_next()
        mover = replace(assistant,auth_revision=3)
        for group, session in ((first,assistant),(first,mover),(second,assistant)):
            with self.assertRaises(AccessDenied):
                roster(group,session)
        self.assertIn(mover.publisher_id,roster(second,overseer))
        self.assertEqual(roster(second,mover),roster(second,overseer))

        self.store.mutate("publisher.save",dict(id=self.publisher,name="TEST-D21-PUBLISHER",group="TEST-GROUP-01"))
        publish("authorization.snapshot",account_id)
        sync_next()
        returned = replace(mover,auth_revision=4)
        for group, session in ((second,mover),(first,returned),(second,overseer)):
            with self.assertRaises(AccessDenied):
                roster(group,session)
        publish("group.status.project",second)
        publish("group.status.project",first)
        sync_next()
        self.assertIn(returned.publisher_id,roster(first,returned))
        self.assertNotIn(returned.publisher_id,roster(second,overseer))

    def test_d24_r1_three_returns_shared_ack_lost_reply_and_restart(self):
        for card in self.digital_cards:
            self.stage(card,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,9))
        projections = [e["payload"] for e in source.snapshot["events"] if e["event_type"] == "card.projection.upsert"]
        for data in projections:
            self.domain(source,"claim",evidence=self.claim_evidence(source,data))
        for data in projections:
            self.domain(source,"return",evidence=self.d22_action_evidence(source,data,"loans.return",complete=False))
        common = adopt_portal_poll(*self.d23_poll(source))
        self.assertEqual(common["contiguous_sequence"],6)
        self.d24_r1_assert_reserved(self.digital_cards)
        message,reply = self.d24_ack(common,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),message),reply)
        cursor = 6
        for released in range(1,4):
            source = self.witness()
            poll,raw,receipt = self.d24_poll(source,cursor)
            batch = _load(raw)["result"]["batch"]
            self.assertEqual(len(batch["events"]),1)
            self.assertEqual(batch["events"][0]["event_type"],"reservation.surrender")
            ack = adopt_portal_poll(poll,raw,receipt)
            self.assertEqual(ack["contiguous_sequence"],cursor+1)
            owners = [self.store.db.execute("SELECT ownership FROM d20_cards WHERE local_id=?",(c,)).fetchone()[0] for c in self.digital_cards]
            self.assertEqual(owners.count("desktop"),released)
            self.assertEqual(owners.count("reserved"),3-released)
            self.assertEqual(adopt_portal_poll(poll,raw,receipt),ack)
            cursor += 1
            self.d24_ack(ack)
        source = self.witness()
        message = self.exchange(source,10,12)
        reply = self.deliver(source,message,drop=True)
        self.d24_r1_reopen()
        self.assertEqual(self.deliver(self.witness(),message),reply)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM c64_closures WHERE proof_kind='surrender' AND release_event_id IS NOT NULL").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT count(*) FROM c64_reservations WHERE state='in_box'").fetchone()[0],3)
        self.assertEqual(len(self.store.all("loans")),4)  # three digital + fixture physical
        self.assertFalse(self.store.all("completions"))

    def test_d24_r1_late_revoke_result_after_surrender_drains_before_release(self):
        source,digital = self.d23_claim()
        self.deliver(source,self.exchange(source,1,3),adopt=True)
        self.d24_ack(adopt_portal_poll(*self.d23_poll(source)))
        payload = self.d24_r1_revoke_payload(digital)
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=False))
        # D has not imported P's return and can still legitimately issue revoke.
        self.d24_command("digital.revoke",payload)
        source = self.witness()
        returned = adopt_portal_poll(*self.d24_poll(source,1))
        self.d24_ack(returned)
        pending = adopt_portal_poll(*self.d24_poll(self.witness(),2))
        self.assertEqual(pending["contiguous_sequence"],3)
        self.d24_r1_assert_reserved()
        self.d24_r1_reopen()
        self.d24_ack(pending)
        source = self.witness()
        message = self.exchange(source,4,4)
        reply = self.deliver(source,message,drop=True)
        self.assertEqual(self.deliver(source,message,adopt=True),reply)
        self.d24_r1_assert_reserved()
        final = adopt_portal_poll(*self.d24_poll(self.witness(),3))
        self.assertEqual(final["contiguous_sequence"],4)
        events = [json.loads(r[0]) for r in self.store.db.execute("SELECT envelope FROM d23_inbox ORDER BY sequence")]
        self.assertEqual([e["event_type"] for e in events],
            ["digital.claim","digital.return","reservation.surrender","digital.revoke.result"])
        self.assertEqual(events[-1]["payload"]["status"],"already_closed")
        release = self.witness().snapshot["events"][-1]
        self.assertEqual(release["event_type"],"reservation.release")
        self.assertEqual(release["payload"]["proof_event_id"],events[2]["event_id"])
        self.assertEqual((release["payload"]["closing_watermark"],release["payload"]["closing_commit_id"]),
                         (4,final["commit_id"]))
        self.assertFalse(self.store.all("completions"))
        self.d24_r1_reopen()
        source = self.witness()
        self.deliver(source,self.exchange(source,5,5))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state FROM c64_reservations").fetchone()[0],"in_box")

    def test_d24_r1_known_poll_after_both_journals_advance(self):
        source,digital = self.d23_claim()
        historical = self.d23_poll(source)
        original = adopt_portal_poll(*historical)
        self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,"loans.retain"))
        self.d24_ack(original)
        current = adopt_portal_poll(*self.d24_poll(source,1))
        self.assertEqual(current["contiguous_sequence"],2)
        self.d24_ack(current)
        self.assertEqual(adopt_portal_poll(*historical),original)
        self.deliver(self.witness(),self.exchange(self.witness(),1,3),adopt=True)
        self.stage(self.physical)
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4),adopt=True)
        before = self.store._desktop_outbox.verify()
        domain = copy.deepcopy(self.store.all("loans")),copy.deepcopy(self.store.all("completions"))
        self.assertEqual(adopt_portal_poll(*historical),original)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.assertEqual((self.store.all("loans"),self.store.all("completions")),domain)
        self.d24_r1_reopen()
        # Fresh authenticated attempt, exact old durable request/response/receipt.
        poll,raw,receipt = historical
        new = prepare_portal_poll(self.store,self.desktop,self.client,self.credential,
                                  poll.request,witness_key=self.witness_key)
        reply = self.deliver(self.witness(),_load(poll.request))
        self.assertEqual(reply,raw)
        proof = self.inbox.committed_poll_receipt(poll.request,raw,connection=self.server)
        before = self.store._desktop_outbox.verify()
        self.assertEqual(adopt_portal_poll(new,raw,proof),original)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.d24_ack(original)
        self.assertIsNone(adopt_portal_poll(*self.d24_poll(self.witness(),2)))

    def test_d24_r1_competing_commands_and_new_revoke_after_return_deny(self):
        source,digital = self.d23_claim()
        adopt_portal_poll(*self.d23_poll(source))
        payload = self.d24_r1_revoke_payload(digital)
        def command():
            try:
                self.d24_command("digital.revoke",payload)
                return "issued"
            except OutboxQuarantined:
                return "denied"
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:command(),range(2))),["denied","issued"])
        freeze = source.snapshot["events"][0]["payload"]
        with self.assertRaises(OutboxQuarantined):
            self.d24_command("reservation.fence",{k:freeze[k] for k in ("card_id","generation","handover_id")})
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=False))
        adopt_portal_poll(*self.d23_poll(self.witness()))
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4))
        adopt_portal_poll(*self.d23_poll(self.witness()))
        before = self.store._desktop_outbox.verify()
        with self.assertRaises(OutboxQuarantined):
            self.d24_command("digital.revoke",payload)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.d24_r1_assert_reserved()

    def test_d24_r1_legacy_two_revokes_drain_after_surrender(self):
        source,digital = self.d23_claim()
        self.d24_ack(adopt_portal_poll(*self.d23_poll(source)))
        payload = self.d24_r1_revoke_payload(digital)
        # The reviewed D24 candidate allowed several outstanding commands.
        # Disable only the new admission policy to seed that legacy history;
        # normal guarded event/identity/loan validation still runs.
        with patch("reconciliation.command_ready",return_value=True):
            self.d24_command("digital.revoke",payload)
            self.d24_command("digital.revoke",payload)
        self.domain(source,"return",evidence=self.d22_action_evidence(source,digital,"loans.return",complete=False))
        returned = adopt_portal_poll(*self.d24_poll(self.witness(),1))
        self.d24_ack(returned)
        surrendered = adopt_portal_poll(*self.d24_poll(self.witness(),2))
        self.d24_ack(surrendered)
        self.d24_r1_assert_reserved()
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4))
        first = adopt_portal_poll(*self.d24_poll(self.witness(),3))
        self.assertEqual(first["contiguous_sequence"],4)
        self.d24_r1_assert_reserved()
        self.d24_r1_reopen()
        self.d24_ack(first)
        source = self.witness()
        self.deliver(source,self.exchange(source,5,5))
        final = adopt_portal_poll(*self.d24_poll(self.witness(),4))
        self.assertEqual(final["contiguous_sequence"],5)
        releases = [e for e in self.witness().snapshot["events"] if e["event_type"] == "reservation.release"]
        self.assertEqual(len(releases),1)
        self.assertEqual((releases[0]["payload"]["closing_watermark"],releases[0]["payload"]["closing_commit_id"]),(5,final["commit_id"]))
        source = self.witness()
        self.deliver(source,self.exchange(source,6,6))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state FROM c64_reservations").fetchone()[0],"in_box")
        self.assertFalse(self.store.all("completions"))

    def test_d24_r1_legacy_two_fences_wait_for_all_exact_results(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        freeze = source.snapshot["events"][0]["payload"]
        payload = {k:freeze[k] for k in ("card_id","generation","handover_id")}
        with patch("reconciliation.command_ready",return_value=True):
            self.d24_command("reservation.fence",payload)
            self.d24_command("reservation.fence",payload)
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4))
        first = adopt_portal_poll(*self.d23_poll(self.witness()))
        self.d24_ack(first)
        self.d24_r1_assert_reserved()
        before = self.store._desktop_outbox.verify()
        with self.assertRaises(OutboxQuarantined):
            self.d24_command("reservation.fence",payload)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        self.d24_r1_reopen()
        source = self.witness()
        self.deliver(source,self.exchange(source,5,5))
        poll = self.d24_poll(self.witness(),1)
        # A fault before commit must leave the derived release unavailable.
        with patch.object(d20_guard._Ticket,"before_commit",side_effect=RuntimeError("before final result")):
            with self.assertRaises(RuntimeError):
                adopt_portal_poll(*poll)
        self.d24_r1_assert_reserved()
        final = adopt_portal_poll(*poll)
        self.assertEqual(final["contiguous_sequence"],2)
        releases = [e for e in self.witness().snapshot["events"] if e["event_type"] == "reservation.release"]
        self.assertEqual(len(releases),1)
        proof = json.loads(self.store.db.execute("SELECT envelope FROM d23_inbox WHERE sequence=1").fetchone()[0])
        self.assertEqual(releases[0]["payload"]["proof_event_id"],proof["event_id"])
        self.assertEqual((releases[0]["payload"]["closing_watermark"],releases[0]["payload"]["closing_commit_id"]),(2,final["commit_id"]))
        source = self.witness()
        self.deliver(source,self.exchange(source,6,6))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state FROM c64_reservations").fetchone()[0],"in_box")

    def test_d24_r1_old_poll_cannot_import_changed_or_new_events(self):
        source,digital = self.d23_claim()
        old = self.d23_poll(source)
        adopt_portal_poll(*old)
        self.domain(source,"retain",evidence=self.d22_action_evidence(source,digital,"loans.retain"))
        uncommitted = self.d23_poll(source)
        self.deliver(self.witness(),self.exchange(self.witness(),1,3),adopt=True)
        self.stage(self.physical)
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4),adopt=True)
        before = self.store._desktop_outbox.verify()
        # This old response includes an unimported suffix. It cannot inherit
        # the historical no-op exception after D delivery has advanced.
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(*uncommitted)
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        poll,raw,receipt = old
        response = _load(raw)
        batch = response["result"]["batch"]
        batch["events"][0]["payload"]["loan_id"] = uid()
        batch["events"][0]["payload_sha256"] = digest(batch["events"][0]["payload"])
        proof = dict(receipt["proof"],batch_sha256=digest(batch),response_sha256=digest(response))
        signature = hmac.digest(self.witness_key,_pack(proof),"sha256").hex()
        with self.assertRaises(OutboxQuarantined):
            adopt_portal_poll(poll,_pack(response),dict(proof=proof,signature=signature))
        self.assertEqual(self.store._desktop_outbox.verify(),before)
        final = adopt_portal_poll(*self.d23_poll(self.witness()))
        self.assertEqual(final["contiguous_sequence"],2)
        self.assertEqual(len(self.store.all("completions")),1)

    def test_d24_r1_old_premature_release_snapshot_is_quarantined(self):
        self.stage(self.digital,digital=True)
        source = self.witness()
        self.deliver(source,self.exchange(source,1,3))
        freeze = source.snapshot["events"][0]["payload"]
        payload = {k:freeze[k] for k in ("card_id","generation","handover_id")}
        with patch("reconciliation.command_ready",return_value=True):
            self.d24_command("reservation.fence",payload)
            self.d24_command("reservation.fence",payload)
        source = self.witness()
        self.deliver(source,self.exchange(source,4,4))
        # Seed the original candidate's previously possible committed state:
        # the first fence result released despite another issued command.
        import reconciliation
        def original_candidate_ready(db,card,generation):
            return reconciliation.generation_proofs(db,card,generation)[0]
        with patch("reconciliation.ready_proof",side_effect=original_candidate_ready), \
             patch("reconciliation.verify_release_commands",return_value=None):
            adopt_portal_poll(*self.d23_poll(source))
        self.store.close()
        with self.assertRaises(OutboxQuarantined):
            d20.suite_module.open_fixture(self.root,contract_version=self.CONTRACT_VERSION)


# Reuse fixture setup/ceremony, not the inherited D19 test suite.
for name in dir(d19.DesktopBindingTests):
    if name.startswith("test_") and name not in DurableAssignmentTests.__dict__:
        setattr(DurableAssignmentTests,name,None)



class IdentityHistoryTests(unittest.TestCase):
    def test_reversed_history_refused_without_rewrite(self):
        with tempfile.TemporaryDirectory() as folder, closing(sqlite3.connect(
                Path(folder)/"portal.sqlite3",isolation_level=None)) as db:
            initialize_fresh(db,generate("small"),target=18)
            local,epoch = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
            remote,stream,event = uid(),uid(),uid()
            db.execute("INSERT INTO c16_source VALUES(1,?,?,1)",(remote,stream))
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (event,"1.0.0",local,remote,epoch,uid(),uid(),"2026-12-11T12:00:00Z",
                 stream,1,"reservation.freeze","a"*64))
            db.execute("INSERT INTO c16_receipts VALUES(?,?)",(event,"b"*64))
            before = db.execute("SELECT * FROM events").fetchall()
            with self.assertRaises(AccessDenied):
                journal_peer(db)
            with self.assertRaises(ValueError):
                _migrate(db,fresh=False,target=19)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(18,))
            self.assertEqual(db.execute("SELECT * FROM events").fetchall(),before)
