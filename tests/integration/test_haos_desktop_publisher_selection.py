import json
from pathlib import Path
import tempfile
import threading
from dataclasses import replace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from haos_publisher_selection import SelectionConfirmation, bind_haos_publisher_selection, select_publisher
from haos_publisher_approvals import DesktopPublisherApprovals
from portal.access_policy import AccessDenied
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.beta_data_version import BetaDataVersion
from portal.haos_version_gate import HAOSVersionGate, VersionPointer
from server import Server
from store import Store


class DesktopPublisherSelectionTests(unittest.TestCase):
    def test_review_address_while_probe_owned_keeps_send_serialized(self):
        from portal import haos_pair_setup
        from portal.haos_invite_mail import BetaInviteMail

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        deployment = root/"ltm-deployment"
        deployment.mkdir(mode=0o700)
        self.enterContext(patch.object(haos_pair_setup,"DESKTOP",deployment))
        settings = HAOSDeployment(str(uuid4()),"desktop",BETA_ORIGIN,"https://version.example.test")
        settings.write_new(deployment)
        config = deployment/"beta-data-version.json"
        config.write_text(json.dumps({"role":"desktop","origin":settings.data_version_origin,"token":"x"*43}))
        config.chmod(0o600)
        journal = DesktopPublisherApprovals(deployment)
        journal.initialize()
        store = Store(root/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(store.close)
        person = store.mutate("publisher.save",{"name":"Fictional publisher","group":"Nord"})["id"]
        with store.transaction():
            prefs = store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))

        with Server(("127.0.0.1",0),store) as server:
            server.accounts.bootstrap("Example","Fictional-admin-12345")
            do_not_connect = lambda _: self.fail("An address review must never connect to mail")
            server.haos_beta_invitation_mailer = BetaInviteMail(root/"mail",recipients=(),
                key="fictional-local-test-key",reviewed_address=True,connect=do_not_connect)
            bind_haos_publisher_selection(server,deployment)
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                headers = {"Origin":server.origin,"Content-Type":"application/json"}

                def post(path,body):
                    with urlopen(Request(server.origin+path,data=json.dumps(body).encode(),
                                         headers=headers),timeout=5) as response:
                        if path=="/api/login":
                            headers["Cookie"] = response.headers["Set-Cookie"].split(";",1)[0]
                        return json.load(response)

                post("/api/login",{"name":"Example","password":"Fictional-admin-12345"})
                headers["X-Distrikt-Token"] = server.profiles.csrf(headers["Cookie"].split("=",1)[1])
                preview="/api/portal/publisher-preview"
                confirm="/api/portal/publisher-confirm"
                proposal=post(preview,{"publisher_id":person})
                self.assertTrue(proposal["review_mail_address"])
                self.assertTrue(proposal["mail_send_activate"])
                pending=proposal["confirmation"]
                address="reviewed-fictional@example.test"
                before=journal.pointer()
                with server.portal_probe_lock, patch.object(DesktopPublisherApprovals,"approve_peer") as approve:
                    try:
                        reviewed=post(confirm,{"confirmation":pending,"review_recipient":address})
                    except HTTPError as error:
                        # Surface the exact historical diagnostic without any request data.
                        self.fail(("review unexpectedly returned",error.code,json.load(error).get("error")))
                    self.assertEqual((reviewed["status"],reviewed["recipient"]),("recipient_reviewed",address))
                    self.assertNotEqual(reviewed["confirmation"],pending)
                    with self.assertRaises(HTTPError) as stale:
                        post(confirm,{"confirmation":pending,"review_recipient":address})
                    self.assertEqual(stale.exception.code,403)
                    with self.assertRaises(HTTPError) as extra:
                        post(confirm,{"confirmation":reviewed["confirmation"],"review_recipient":address,
                                      "recipient":address})
                    self.assertEqual(extra.exception.code,400)
                    with self.assertRaises(HTTPError) as sending:
                        post(confirm,{"confirmation":reviewed["confirmation"],"recipient":address})
                    self.assertEqual(sending.exception.code,400)
                    self.assertEqual(json.load(sending.exception).get("error"),"En forbindelsestest kører allerede.")
                    approve.assert_not_called()
                self.assertEqual(journal.pointer(),before)
                self.assertFalse((root/"mail"/"send-budget").exists())
            finally:
                server.shutdown()
                thread.join()

    def test_send_and_enable_only_after_positive_provider_receipt(self):
        from contextlib import nullcontext
        from io import BytesIO
        from unittest.mock import Mock
        from haos_publisher_selection import PublisherSelection
        from portal.haos_invite_mail import BetaInviteMail, InviteMailContext
        from test_haos_invite_mail import Connection, KEY, RECIPIENT

        selected = PublisherSelection(str(uuid4()),str(uuid4()),1,"local","TEST-Publisher","TEST-Group",fictional_workspace=True)
        account = str(uuid4())
        handoff = {"code":"a"*64, "expires_at":1300,
                   "link":f"{BETA_ORIGIN}/#account={account}&device-key={'f'*64}"}
        for expected in ("mail_accepted","mail_rejected","mail_unknown","mail_not_sent"):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as folder:
                class FakeProvider(Connection):
                    def getresponse(self):
                        if expected == "mail_rejected":
                            reply = BytesIO(b"{}")
                            reply.status = 422
                            return reply
                        return super().getresponse()
                inbox = FakeProvider(fail=expected == "mail_unknown")
                mailer = BetaInviteMail(Path(folder)/"mail", recipients=(), key=KEY,
                    reviewed_address=True, connect=lambda _:inbox,
                    clock=lambda:1300 if expected == "mail_not_sent" else 1000)
                journal = Mock()
                journal.local_access_stage.return_value = "unapproved"
                journal.deliver_peer.return_value = account, handoff
                confirmations = SelectionConfirmation.for_peer(journal, Mock(), Mock(), mailer=mailer,
                                                               mail_activation=True)
                preview = confirmations.prepare("admin",selected)
                reviewed = confirmations.commit("admin",{"confirmation":preview["confirmation"],
                                                         "review_recipient":RECIPIENT})
                request = {"confirmation":reviewed["confirmation"],"recipient":RECIPIENT,"activate":True}
                def unconfirmed(*args, **kwargs):
                    self.assertEqual(len(inbox.posts),1)
                    self.assertEqual(inbox.posts[0]["to"],[{"email":RECIPIENT}])
                    self.assertIs(kwargs["expected"],selected)
                    self.assertIs(kwargs["enable"],True)
                    raise ValueError("Fictional witness receipt unconfirmed")
                with (patch("haos_publisher_selection.verified_selection",
                            side_effect=lambda *a,**k:nullcontext(selected)),
                      patch("haos_publisher_selection._invite_mail_context",return_value=InviteMailContext()),
                      patch("haos_publisher_selection._record_checked_publisher_access",
                            side_effect=unconfirmed) as activate):
                    result = confirmations.commit("admin",request)
                    self.assertEqual(result["status"],expected)
                    if expected == "mail_accepted":
                        self.assertEqual(result["activation"],"unconfirmed")
                        activate.assert_called_once()
                    else:
                        self.assertNotIn("activation",result)
                        activate.assert_not_called()
                    with self.assertRaises(PermissionError):
                        confirmations.commit("admin",request)
                self.assertEqual(len(inbox.posts),int(expected != "mail_not_sent"))
                journal.approve_peer.assert_called_once()
                journal.deliver_peer.assert_called_once()

    def test_legacy_mail_status_and_adoption_http_contract(self):
        from f32_supervisor_mail import LEGACY_OPTIONS
        from portal import haos_pair_setup
        from portal.haos_invite_mail import BetaInviteMail
        from portal.haos_invite_mail_settings import InviteMailSettings

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        deployment = root/"ltm-deployment"
        deployment.mkdir(mode=0o700)
        self.enterContext(patch.object(haos_pair_setup,"DESKTOP",deployment))
        settings = HAOSDeployment(str(uuid4()),"desktop",BETA_ORIGIN,"https://version.example.test")
        settings.write_new(deployment)
        config = deployment/"beta-data-version.json"
        config.write_text(json.dumps({"role":"desktop","origin":settings.data_version_origin,"token":"x"*43}))
        config.chmod(0o600)
        journal = DesktopPublisherApprovals(deployment)
        journal.initialize()
        store = Store(root/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(store.close)
        with store.transaction():
            prefs = store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))
        with Server(("127.0.0.1",0),store) as server:
            server.accounts.bootstrap("Example","Fictional-admin-12345")
            mail_root = deployment/"invite-mail"
            legacy = BetaInviteMail.from_options(mail_root,LEGACY_OPTIONS)
            self.assertIsNotNone(legacy)
            server.haos_beta_invitation_settings = InviteMailSettings(mail_root,legacy_mailer=legacy)
            bind_haos_publisher_selection(server,deployment)
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                headers = {"Origin":server.origin,"Content-Type":"application/json"}

                def post(path,body):
                    with urlopen(Request(server.origin+path,data=json.dumps(body).encode(),
                                         headers=headers),timeout=5) as response:
                        if path=="/api/login":
                            headers["Cookie"] = response.headers["Set-Cookie"].split(";",1)[0]
                        return json.load(response)

                path = "/api/portal/invite-mail-settings"
                with self.assertRaises(HTTPError) as unauthorized:
                    post(path,{"action":"status"})
                self.assertIn(unauthorized.exception.code,{401,403})
                post("/api/login",{"name":"Example","password":"Fictional-admin-12345"})
                headers["X-Distrikt-Token"] = server.profiles.csrf(headers["Cookie"].split("=",1)[1])
                with patch.object(BetaInviteMail,"send",side_effect=AssertionError("Settings must not send")):
                    with server.portal_probe_lock:
                        for action in ("status","use_existing"):
                            with self.assertRaises(HTTPError) as busy:
                                post(path,{"action":action})
                            self.assertEqual(busy.exception.code,400)
                            self.assertEqual(json.load(busy.exception).get("error"),
                                             "En forbindelsestest kører allerede.")
                    self.assertEqual(post(path,{"action":"status"}),{"mode":"legacy"})
                    self.assertEqual(post(path,{"action":"use_existing"}),{"mode":"reviewed"})
                    self.assertEqual(post(path,{"action":"status"}),{"mode":"reviewed"})
                self.assertFalse((mail_root/"send-budget").exists())
            finally:
                server.shutdown()
                thread.join()

    def test_pairing_status_does_not_depend_on_the_network_probe(self):
        from haos_peer_registry import HAOSDesktopPeerRegistry, desktop_pairing_status

        with patch.object(HAOSDesktopPeerRegistry, "transport_credential", return_value="never-exposed") as credential:
            self.assertEqual(desktop_pairing_status("setup"), "setup")
            self.assertEqual(desktop_pairing_status("failed"), "unconfirmed")
            credential.assert_not_called()
        with patch("haos_peer_registry.HAOSDesktopPeerRegistry") as registry:
            registry.return_value.transport_credential.return_value = "never-exposed"
            self.assertEqual(desktop_pairing_status("existing"), "paired")
            self.assertEqual(desktop_pairing_status("paired"), "paired")
            registry.return_value.transport_credential.side_effect = PermissionError()
            self.assertEqual(desktop_pairing_status("existing"), "unconfirmed")

    def test_portal_card_plan_does_not_publish_or_create_a_paper_hold(self):
        from haos_normal_desktop_issue import _planned_portal_cards, _save_portal_card_plan
        from profile_accounts import ProfileAccounts

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        deployment = root/"ltm-deployment"
        deployment.mkdir(mode=0o700)
        store = Store(root/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(store.close)
        card = store.mutate("card.save", {"number":"PLAN-1","name":"Fictional territory"})["id"]
        accounts = ProfileAccounts(store.root)
        accounts.bootstrap("Example","Fictional-admin-12345")
        token = accounts.login("Example","Fictional-admin-12345","test")
        data = {"card_id":card,"planned":True}
        with self.assertRaises(AccessDenied):
            _save_portal_card_plan(store,accounts,deployment,token,data)
        with store.transaction():
            prefs = store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))
        with self.assertRaises(AccessDenied):
            _save_portal_card_plan(store,accounts,deployment,token,data)
        polygon = [[[9.0,56.0],[9.1,56.0],[9.1,56.1],[9.0,56.0]]]
        with store.transaction():
            store.put("cards",dict(store.require("cards",card),geo_polygon=polygon))
        before = store.require("cards",card)
        self.assertEqual(_save_portal_card_plan(store,accounts,deployment,token,data),{"status":"planned_locally"})
        self.assertEqual(_save_portal_card_plan(store,accounts,deployment,token,data),{"status":"planned_locally"})
        self.assertEqual(_planned_portal_cards(store.require("settings","config")),[card])
        self.assertEqual(store.require("cards",card),before)
        self.assertFalse((deployment/"paper-handoff.json").exists())
        self.assertIsNone(store.active_loan(card))
        with store.transaction():
            store.put("cards",dict(before,in_folder=True))
        with self.assertRaises(AccessDenied):
            _save_portal_card_plan(store,accounts,deployment,token,data)
        self.assertEqual(_save_portal_card_plan(store,accounts,deployment,token,dict(data,planned=False)),{"status":"removed"})
        self.assertEqual(_planned_portal_cards(store.require("settings","config")),[])

    def test_shared_card_requires_two_approved_people_in_same_group_and_a_prepared_card(self):
        from types import SimpleNamespace
        from time import monotonic
        from haos_normal_desktop_issue import bind_fictional_card_issue
        from profile_accounts import ProfileAccounts

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        deployment = root/"ltm-deployment"
        deployment.mkdir(mode=0o700)
        settings = HAOSDeployment(str(uuid4()),"desktop",BETA_ORIGIN,"https://version.example.test")
        settings.write_new(deployment)
        for file in ("beta-card-data-version.json","card-startup-receipt.key"):
            (deployment/file).touch(mode=0o600)
        journal = DesktopPublisherApprovals(deployment)
        journal.initialize()
        store = Store(root/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(store.close)
        accounts = ProfileAccounts(store.root)
        accounts.bootstrap("Example","Fictional-admin-12345")
        token = accounts.login("Example","Fictional-admin-12345","test")
        card = store.mutate("card.save", {"number":"700","name":"Fictional territory"})["id"]
        people = [store.mutate("publisher.save",{"name":f"Fictional person {n}","group":group})["id"]
                  for n,group in enumerate(("Nord","Nord","Syd"))]
        with store.transaction():
            store.put("cards",dict(store.require("cards",card),geo_polygon=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]))
            prefs = store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))
        pointer = VersionPointer("portal",1,"a"*64)
        gate = HAOSVersionGate(settings,BetaDataVersion("https://version.example.test","desktop","v"*43))
        approvals = [select_publisher(store,accounts,token,settings,{"publisher_id":person}) for person in people]
        with patch.object(BetaDataVersion,"__call__",return_value=True):
            for expected in approvals:
                journal.approve_guarded(store,accounts,token,expected=expected,gate=gate,
                                        read_portal=lambda:pointer,deadline=monotonic()+3)
        self.assertEqual(journal.local_access_stage(store,accounts,token,expected=approvals[0]),"ready")
        server = SimpleNamespace(store=store,accounts=accounts,portal_probe_lock=threading.Lock())
        bind_fictional_card_issue(server,deployment)
        data = {"card_id":card,"publisher_id":people[0],"second_publisher_id":people[1]}
        with self.assertRaises(ValueError):
            server.haos_card_offer_preview(token,data)
        server.haos_card_plan_save(token,{"card_id":card,"planned":True})
        with self.assertRaises(ValueError):
            server.haos_card_offer_preview(token,dict(data,second_publisher_id=people[0]))
        with self.assertRaises(ValueError):
            server.haos_card_offer_preview(token,dict(data,second_publisher_id=people[2]))
        from importlib import import_module

        sender = import_module("distrikt.app.haos_reviewed_card_sender")
        with patch.object(sender,"_run_pending_exchange",return_value=False):
            with self.assertRaisesRegex(ValueError,"Behold papirkortet i omløb"):
                server.haos_card_offer_preview(token,data)
        self.assertFalse((deployment/"paper-handoff.json").exists())
        self.assertIsNone(store.active_loan(card))
        from distrikt.app.haos_shared_group_sender import check_empty_shared_group_pair
        with patch.object(sender,"_run_pending_exchange",return_value=True) as ready:
            preview = server.haos_card_offer_preview(token,data)
        self.assertIs(ready.call_args.args[0],check_empty_shared_group_pair)
        self.assertEqual(preview["group"],"Nord")
        self.assertNotIn("publisher",preview)
        from desktop_outbox import OutboxQuarantined
        with self.assertRaises(OutboxQuarantined):
            server.haos_card_offer_issue(token,{"confirmation":preview["confirmation"],"paper_removed":False})
        self.assertFalse((deployment/"paper-handoff.json").exists())
        self.assertIsNone(store.active_loan(card))
        selected = select_publisher(store,accounts,token,settings,{"publisher_id":people[0]})
        before = store.require("publishers",people[0]).copy()
        with patch.object(BetaDataVersion,"__call__",return_value=True):
            for enabled,stage in ((True,"enabled"),(False,"disabled")):
                journal.record_portal_access(store,accounts,token,expected=selected,enable=enabled,
                    gate=gate,read_portal=lambda:pointer,deadline=monotonic()+3)
                self.assertEqual(journal.local_access_stage(store,accounts,token,expected=selected),stage)
        self.assertEqual(store.require("publishers",people[0]),before)

    def test_stock_group_change_closes_reviewed_scope_before_explicit_denial(self):
        from time import monotonic
        from profile_accounts import ProfileAccounts

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        deployment = root/"ltm-deployment"
        deployment.mkdir(mode=0o700)
        settings = HAOSDeployment(str(uuid4()),"desktop",BETA_ORIGIN,"https://version.example.test")
        settings.write_new(deployment)
        journal = DesktopPublisherApprovals(deployment)
        journal.initialize()
        store = Store(root/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(store.close)
        admins = ProfileAccounts(store.root)
        admins.bootstrap("Example","Fictional-admin-12345")
        token = admins.login("Example","Fictional-admin-12345","test")
        with store.transaction():
            prefs = store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))
        local = store.mutate("publisher.save",{"name":"TEST-HAOS Helene","group":"TEST-NORD"})["id"]
        select = lambda:select_publisher(store,admins,token,settings,{"publisher_id":local})
        gate = HAOSVersionGate(settings,BetaDataVersion(settings.data_version_origin,"desktop","a"*43))
        with (patch("portal.haos_pair_setup.DESKTOP",deployment),
              patch.object(BetaDataVersion,"__call__",return_value=True)):
            opts = dict(gate=gate,read_portal=lambda:VersionPointer("portal",1,"b"*64),deadline=monotonic()+5)
            approval = journal.approve_guarded(store,admins,token,expected=select(),**opts)
            journal.record_portal_access(store,admins,token,expected=select(),enable=True,**opts)
            self.assertTrue(journal.read_portal_access(store,account_id=approval.account_id,**opts).enabled)
            store.mutate("publisher.save",{"id":local,"name":"TEST-HAOS Helene","group":"TEST-SYD"})
            self.assertFalse(journal.read_portal_access(store,account_id=approval.account_id,**opts).enabled)
            journal.record_portal_access(store,admins,token,expected=select(),enable=False,**opts)
            durable = journal.pointer()
            recovered = DesktopPublisherApprovals(deployment)
            self.assertEqual((select().group,recovered.local_access_stage(store,admins,token,expected=select())),
                             ("TEST-SYD","disabled"))
            with self.assertRaises(AccessDenied):
                recovered.record_portal_access(store,admins,token,expected=select(),enable=False,**opts)
            denied = recovered.read_portal_access(store,account_id=approval.account_id,**opts)
            self.assertEqual((denied.enabled,denied.group_id),(False,approval.group_id))
            self.assertEqual(recovered.pointer(),durable)

    def test_reviewed_group_intent_reopens_without_changing_membership(self):
        from time import monotonic
        from profile_accounts import ProfileAccounts

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        deployment = root/"ltm-deployment"
        deployment.mkdir(mode=0o700)
        settings = HAOSDeployment(str(uuid4()),"desktop",BETA_ORIGIN,"https://version.example.test")
        settings.write_new(deployment)
        journal = DesktopPublisherApprovals(deployment)
        journal.initialize()
        store = Store(root/"ltm-2.0-beta-fictional"/"workspace")
        self.addCleanup(store.close)
        admins = ProfileAccounts(store.root)
        admins.bootstrap("Example","Fictional-admin-12345")
        token = admins.login("Example","Fictional-admin-12345","test")
        with store.transaction():
            prefs = store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN))
        local = store.mutate("publisher.save",{"name":"Helene Fiktiv","group":"Nord 1"})["id"]
        select = lambda:select_publisher(store,admins,token,settings,{"publisher_id":local})
        gate = HAOSVersionGate(settings,BetaDataVersion(settings.data_version_origin,"desktop","a"*43))
        with (patch("portal.haos_pair_setup.DESKTOP",deployment),
              patch.object(BetaDataVersion,"__call__",return_value=True)):
            opts = dict(gate=gate,read_portal=lambda:VersionPointer("portal",1,"b"*64),deadline=monotonic()+5)
            approval = journal.approve_guarded(store,admins,token,expected=select(),**opts)
            journal.record_portal_access(store,admins,token,expected=select(),enable=True,**opts)
            self.assertTrue(journal.read_portal_access(store,account_id=approval.account_id,**opts).enabled)
            store.mutate("publisher.save",{"name":"Niels Fiktiv","group":"Syd 2 - Øst"})
            gate_params = dict(gate=gate,read_portal=opts["read_portal"],deadline=opts["deadline"])
            fields = dict(local_id=local,target_group="Syd 2 - Øst",**gate_params)
            before = journal.pointer()
            for invalid_group in ("Syd 2 - Øst ", "Syd\n2", "Syd\u202e2", "Ukendt gruppe"):
                with self.assertRaises(AccessDenied):
                    journal.publisher_group_intent(store,admins,token,**dict(fields,target_group=invalid_group))
            preview = journal.publisher_group_intent(store,admins,token,**fields)
            self.assertEqual(preview,{"status":"review_only","publisher_id":local,
                "source_group":"Nord 1","target_group":"Syd 2 - Øst","role":"publisher",
                "desktop_revision":before.revision,"workspace_revision":store.revision})
            self.assertEqual(journal.pointer(),before)
            self.assertIsNone(journal.read_publisher_group_intent(local_id=local,**gate_params))
            review = {k:v for k,v in preview.items() if k!="status"}
            for wrong in (dict(review,desktop_revision=before.revision-1),
                          dict(review,target_group="TEST-VEST"),
                          dict(review,role="group_overseer"),dict(review,workspace_revision="stale")):
                with self.assertRaises(AccessDenied):
                    journal.publisher_group_intent(store,admins,token,review=wrong,**fields)
            self.assertEqual(journal.pointer(),before)
            result = journal.publisher_group_intent(store,admins,token,review=review,**fields)
            self.assertEqual(result,{"status":"intent_recorded",**review})
            reopened = DesktopPublisherApprovals(deployment)
            after = reopened.pointer()
            self.assertEqual(after.revision,before.revision+1)
            evidence = reopened.read_publisher_group_intent(local_id=local,**gate_params)
            self.assertEqual(evidence.owner_receipt(),review)
            self.assertEqual((evidence.account_id,evidence.old_group_id,evidence.access_revision),
                             (approval.account_id,approval.group_id,1))
            self.assertTrue(reopened.read_portal_access(store,account_id=approval.account_id,**opts).enabled)
            self.assertEqual(select().group,"Nord 1")
            with self.assertRaises(AccessDenied):
                reopened.publisher_group_intent(store,admins,token,review=review,**fields)
            self.assertEqual(reopened.pointer(),after)

            from concurrent.futures import ThreadPoolExecutor
            from socket import socketpair
            from portal.haos_peer_transport import (GroupIntentQuery, VerifiedGroupIntent, WitnessedGroupDrain,
                _answer_desktop_scope, _query_desktop_scope)
            from portal.peer_pairing import Binding

            binding = Binding(settings.installation,str(uuid4()),str(uuid4()),"a"*64,"b"*64).checked()
            query = GroupIntentQuery(approval.publisher_id,approval.group_id,1,"Syd 2 - Øst")
            portal = opts["read_portal"]()

            def exchange(inquiry,snapshot,*,read_drain=False):
                accepted = []
                deadline = monotonic()+3
                client, desktop = socketpair()
                def answer():
                    with desktop:
                        return _answer_desktop_scope(desktop,authorize=lambda:binding,journal=reopened,
                            store=store,binding=binding,gate=gate,current=snapshot,portal=portal,deadline=deadline)
                with ThreadPoolExecutor(max_workers=1) as pool, client:
                    task=pool.submit(answer)
                    try:
                        _query_desktop_scope(client,(approval.account_id,accepted.append,inquiry),
                            authorize=lambda:binding,portal_pointer=lambda:portal,current=portal,
                            peer=snapshot,identity=(binding.portal_id,binding.epoch_id),deadline=deadline)
                    finally:
                        client.close()
                        result = task.result(timeout=3)
                return result if read_drain else accepted

            delivered, = exchange(query,after)
            self.assertIs(type(delivered),VerifiedGroupIntent)
            self.assertEqual((delivered.scope.account_id,delivered.scope.group_id,delivered.query.target_group),
                             (approval.account_id,approval.group_id,"Syd 2 - Øst"))
            self.assertEqual(delivered.committed_revision,after.revision)
            for invalid, snapshot in ((GroupIntentQuery(query.publisher_id,query.old_group_id,1,"TEST-VEST"),after),
                    (GroupIntentQuery(query.publisher_id,query.old_group_id,2,"Syd 2 - Øst"),after),
                    (query,before)):
                with self.assertRaises(AccessDenied):
                    exchange(invalid,snapshot)
            self.assertTrue(reopened.read_portal_access(store,account_id=approval.account_id,**opts).enabled)
            self.assertEqual(reopened.pointer(),after)

            wire = WitnessedGroupDrain(delivered,VersionPointer("portal",6,"c"*64),
                                      VersionPointer("portal",7,"d"*64),False,False)
            for blocked in (replace(wire,ib_pending=True),replace(wire,cards_pending=True)):
                self.assertEqual(exchange(blocked,after,read_drain=True),blocked)
                with self.assertRaises(AccessDenied):
                    reopened.record_portal_group_drain_observation(store,observation=blocked,
                                                                  authorize=lambda:binding,**gate_params)
            self.assertEqual(reopened.pointer(),after)
            checked = exchange(wire,after,read_drain=True)
            self.assertEqual(checked,wire)
            self.assertEqual(reopened.record_portal_group_drain_observation(store,observation=checked,
                authorize=lambda:binding,**gate_params),{"status":"portal_readiness_recorded"})
            self.assertEqual(reopened.pointer().revision,after.revision+1)
            with self.assertRaises(AccessDenied):
                reopened.record_portal_group_drain_observation(store,observation=checked,
                                                              authorize=lambda:binding,**gate_params)
            self.assertTrue(reopened.read_portal_access(store,account_id=approval.account_id,**opts).enabled)
            self.assertEqual(select().group,"Nord 1")

    def test_only_a_current_local_admin_can_preview_exact_active_publisher(self):
        def stop():
            server.shutdown()
            server.server_close()
            worker.join()

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = Store(root)
        self.addCleanup(store.close)
        selected = store.mutate("publisher.save", {"name":"TEST Anna", "group":"TEST Nord",
                                                   "contact_phone":"+4512345678"})["id"]
        ungrouped = store.mutate("publisher.save", {"name":"TEST Per"})["id"]
        server = Server(("127.0.0.1", 0), store)
        settings = HAOSDeployment(str(uuid4()), "desktop", BETA_ORIGIN, "https://version.example.test")
        server.haos_publisher_preview = lambda token, data: select_publisher(
            store, server.accounts, token, settings, data).preview()
        server.accounts.bootstrap("TEST Admin", "TEST-Password-12345")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(stop)
        headers = {"Origin":server.origin, "Content-Type":"application/json"}

        def post(path, body):
            return urlopen(Request(server.origin + path, data=json.dumps(body).encode(),
                                   headers=headers), timeout=5)

        route = "/api/portal/publisher-preview"
        with self.assertRaises(HTTPError) as denied:
            post(route, {"publisher_id":selected})
        self.assertIn(denied.exception.code, (401,403))
        with post("/api/login", {"name":"TEST Admin", "password":"TEST-Password-12345"}) as response:
            headers["Cookie"] = response.headers["Set-Cookie"].split(";",1)[0]
        headers["X-Distrikt-Token"] = server.profiles.csrf(headers["Cookie"].split("=",1)[1])

        # Profile admission must reach the CI-only handler, not expose the
        # operation on an ordinary Desktop or bypass the caller's CSRF/rights.
        scope_route = "/api/portal/fixture-owned-card-scope"
        with self.assertRaises(HTTPError) as ordinary:
            post(scope_route, {"publisher_id":selected})
        self.assertEqual(ordinary.exception.code, 404)
        def local_scope(token, data):
            self.assertEqual(token, headers["Cookie"].split("=",1)[1])
            self.assertEqual(data, {"publisher_id":selected})
            return {"scope":"fictitious test fixture"}
        server.isolated_owned_card_scope = local_scope
        with post(scope_route, {"publisher_id":selected}) as response:
            self.assertEqual(json.load(response), {"scope":"fictitious test fixture"})
        csrf = headers.pop("X-Distrikt-Token")
        with self.assertRaises(HTTPError) as denied_scope:
            post(scope_route, {"publisher_id":selected})
        self.assertEqual(denied_scope.exception.code, 403)
        headers["X-Distrikt-Token"] = csrf
        del server.isolated_owned_card_scope
        from profile_policy import route as check_rights
        with self.assertRaises(PermissionError):
            check_rights({"settings.manage","users.manage","roles.manage","publishers.view"},
                         scope_route,post=True)

        # Registering the route never enables a paired operation on ordinary Desktop.
        for endpoint, handler, extra_rights in (
            ("directory-publish", "haos_directory_publish", set()),
            ("directory-proposal", "haos_directory_review", set()),
            ("fictional-ib-review", "haos_fictional_ib_review", {"ib.view", "ib.edit"}),
        ):
            with self.subTest(paired_route=endpoint):
                path = "/api/portal/" + endpoint
                body = {"publisher_id": selected}
                if endpoint == "directory-publish":
                    body["kind"] = "congregation.statistics.project"
                with self.assertRaises(HTTPError) as ordinary:
                    post(path, body)
                self.assertEqual(ordinary.exception.code, 403)

                rights = {"settings.manage", "users.manage", "roles.manage", "publishers.view"} | extra_rights
                check_rights(rights, path, post=True)
                for right in rights:
                    with self.assertRaises(PermissionError):
                        check_rights(rights - {right}, path, post=True)
                with self.assertRaises(PermissionError):
                    check_rights(rights, path, post=False)

                def checked_handler(token, payload):
                    self.assertEqual(token, headers["Cookie"].split("=", 1)[1])
                    self.assertEqual(payload, body)
                    return {"routed": True}

                with patch.object(server, handler, checked_handler):
                    with post(path, body) as response:
                        self.assertEqual(json.load(response), {"routed": True})
                    csrf = headers.pop("X-Distrikt-Token")
                    try:
                        with self.assertRaises(HTTPError) as refused:
                            post(path, body)
                        self.assertEqual(refused.exception.code, 403)
                    finally:
                        headers["X-Distrikt-Token"] = csrf

        for action, data in (("portal.setup.enable", {}), ("portal.setup.address", {"origin":BETA_ORIGIN})):
            with urlopen(Request(server.origin + "/api/state", headers=headers), timeout=5) as response:
                snapshot = json.load(response)["profile"]["snapshot"]
            with post("/api/mutate", {"action":action,"data":data,"profile_snapshot":snapshot}):
                pass
        with urlopen(Request(server.origin + "/api/state", headers=headers), timeout=5) as response:
            self.assertNotIn("haos_deployment_state", json.load(response))
        with patch.object(server, "haos_deployment_state", lambda: "configured"):
            with urlopen(Request(server.origin + "/api/state", headers=headers), timeout=5) as response:
                self.assertEqual(json.load(response)["haos_deployment_state"], "configured")
        with patch.object(server, "haos_deployment_state", lambda: "not-an-enum"):
            with urlopen(Request(server.origin + "/api/state", headers=headers), timeout=5) as response:
                self.assertNotIn("haos_deployment_state", json.load(response))

        for pairing in ("paired", "setup", "unconfirmed", "not-an-enum"):
            with patch.object(server, "haos_pairing_state", pairing):
                with urlopen(Request(server.origin + "/api/state", headers=headers), timeout=5) as response:
                    snapshot = json.load(response)
                if pairing == "not-an-enum":
                    self.assertNotIn("haos_pairing_state", snapshot)
                else:
                    self.assertEqual(snapshot["haos_pairing_state"], pairing)

        rev = store.revision
        with post(route, {"publisher_id":selected}) as response:
            body = json.load(response)
        self.assertEqual(body, {"publisher_id":selected, "name":"TEST Anna", "group":"TEST Nord",
                                "origin":BETA_ORIGIN, "status":"preview_only"})
        for invalid in ({"publisher_id":ungrouped},{"publisher_id":str(uuid4())},
                        {"publisher_id":selected,"role":"administrator"}):
            with self.assertRaises(HTTPError):
                post(route, invalid)
        self.assertEqual(store.revision, rev)

        deployment_root = root / "ltm-deployment"
        deployment_root.mkdir(mode=0o700)
        settings.write_new(deployment_root)
        ticks = [1000]
        journal = DesktopPublisherApprovals(deployment_root, clock=lambda:ticks[0])
        journal.initialize()
        token = headers["Cookie"].split("=",1)[1]
        preview = select_publisher(store, server.accounts, token, settings, {"publisher_id":selected})
        before = journal.pointer()
        approvals = []
        confirm = SelectionConfirmation(
            approve=lambda t,p: approvals.append(journal.approve(store, server.accounts, t, expected=p)),
            monotonic=lambda:ticks[0])
        server.haos_publisher_preview = lambda t,data: confirm.prepare(
            t, select_publisher(store, server.accounts, t, settings, data))
        server.haos_publisher_confirm = confirm.commit
        with post(route, {"publisher_id":selected}) as response:
            permit = json.load(response)["confirmation"]
        with post("/api/portal/publisher-confirm", {"confirmation":permit}) as response:
            self.assertEqual(json.load(response), {"status":"saved_locally"})
        with self.assertRaises(HTTPError):
            post("/api/portal/publisher-confirm", {"confirmation":permit})
        after = journal.pointer()
        approval, = approvals
        self.assertEqual((before.revision,after.revision,approval.sequence,approval.expires), (1,1,1,1060))
        self.assertEqual(before, after)
        self.assertEqual(DesktopPublisherApprovals(deployment_root, clock=lambda:ticks[0]).pointer(),
                         after)
        with self.assertRaises(AccessDenied):
            journal.approve(store, server.accounts, token, expected=preview)
        self.assertEqual(journal.pointer(), after)
        self.assertNotIn(b"+4512345678", journal.path.read_bytes())
        self.assertNotIn(b"TEST Anna", journal.path.read_bytes())

        from haos_card_offer import checked_card_offer_writer, inspect_card_offer
        card_id = store.mutate("card.save", {"number":"F-01", "name":"TEST reservér"})["id"]

        def inspect(selected_card=card_id, publisher_id=selected):
            return inspect_card_offer(store, server.accounts, journal, token, card_id=selected_card,
                                      publisher_id=publisher_id)

        with self.assertRaises(AccessDenied):
            inspect()  # A local draft must never authorize a projected recipient.

        marker = BetaDataVersion(settings.data_version_origin, "desktop", "a" * 43)
        gate = HAOSVersionGate(settings, marker, monotonic=lambda: 1.0)
        read_portal = lambda: VersionPointer("portal", 1, "b" * 64)
        operations = []
        def verify(request):
            operations.append(request)
            return True

        with patch.object(BetaDataVersion, "__call__", side_effect=verify):
            confirmed = journal.approve_guarded(store, server.accounts, token, expected=preview,
                gate=gate, read_portal=read_portal, deadline=2)
            with self.assertRaises(AccessDenied):
                journal.approve_guarded(store, server.accounts, token, expected=preview,
                    gate=gate, read_portal=read_portal, deadline=2)
        with patch.object(BetaDataVersion, "__call__", side_effect=verify):
            with self.assertRaises(AccessDenied):
                journal.current_for_delivery(store, server.accounts, token, expected=preview,
                    approval=approval, gate=gate, read_portal=read_portal, deadline=2)
            observed=journal.current_for_delivery(store, server.accounts, token, expected=preview,
                approval=confirmed, gate=gate, read_portal=read_portal, deadline=2)
            self.assertEqual(observed, confirmed)
        self.assertEqual((confirmed.account_id, confirmed.publisher_id), (approval.account_id, approval.publisher_id))
        self.assertEqual([request["op"] for request in operations], ["verify","prepare","finish","verify"])
        self.assertEqual(operations[-1]["pair"]["desktop"]["revision"], 2)
        self.assertNotIn("TEST", str(operations))
        original_revision = store.revision
        summary = inspect()
        self.assertEqual((summary.card_id, summary.account_id, summary.publisher_id, summary.group_id),
                         (card_id, confirmed.account_id, confirmed.publisher_id, confirmed.group_id))
        self.assertEqual(summary.workspace_revision, original_revision)
        self.assertEqual(store.revision, original_revision)
        for paper_removed in (True, False, None):
            with self.assertRaises(AccessDenied), checked_card_offer_writer(
                    store, server.accounts, journal, token, publisher_id=selected,
                    expected=summary, paper_removed=paper_removed):
                self.fail("A plain Store cannot create a guarded reservation")
        with self.assertRaises(ValueError):
            inspect(publisher_id=ungrouped)
        for flag in ("planned", "archived", "in_folder"):
            flagged = store.mutate("card.save", {"number":"F-" + flag, "name":"TEST kort"})["id"]
            with store.transaction():
                record = store.get("cards", flagged)
                record[flag] = True
                store.put("cards", record)
            with self.assertRaises(AccessDenied):
                inspect(flagged)
        with patch.object(store, "active_loan", return_value={"id":"TEST loan"}):
            with self.assertRaises(AccessDenied):
                inspect()
        # The same HTTP handler can hand the exact reviewed selection to the
        # guarded peer adapter. Only the transport boundaries are stubbed here.
        from portal.haos_peer_transport import EnrollmentDelivery

        local_only = store.mutate("publisher.save", {"name":"TEST Lokal", "group":"TEST Nord"})["id"]
        with patch("haos_publisher_approvals.DesktopPublisherApprovals",return_value=journal):
            bind_haos_publisher_selection(server, deployment_root)
            with post(route, {"publisher_id":selected}) as response:
                local_preview = json.load(response)
            self.assertNotIn("delivery", local_preview)
            with post(route, {"publisher_id":local_only}) as response:
                local_permit = json.load(response)["confirmation"]
            with post("/api/portal/publisher-confirm", {"confirmation":local_permit}) as response:
                self.assertEqual(json.load(response), {"status":"saved_locally"})
        # No downgrade to the old save-only path if the gate is enabled
        # after a form was rendered. An ordinary Portal listener cannot send.
        version_file = deployment_root / "beta-data-version.json"
        version_file.touch(mode=0o600)
        with self.assertRaises(HTTPError) as rejected:
            post("/api/portal/publisher-confirm", {"confirmation":local_preview["confirmation"]})
        self.assertEqual(rejected.exception.code,403)

        bind_haos_publisher_selection(server, deployment_root)
        with post(route, {"publisher_id":selected}) as response:
            self.assertNotIn("confirmation", json.load(response))
        version_file.write_text(json.dumps({"role":"desktop","origin":settings.data_version_origin,
                                            "token":"x"*43}))
        bind_haos_publisher_selection(server, deployment_root)
        for outcome in (*EnrollmentDelivery, object()):
            status = (outcome.value if type(outcome) is EnrollmentDelivery
                      else EnrollmentDelivery.RECEIPT_UNKNOWN.value)
            with (patch.object(DesktopPublisherApprovals, "approve_peer", return_value=confirmed) as approve,
                  patch.object(DesktopPublisherApprovals, "deliver_peer", return_value=outcome) as deliver):
                with post(route, {"publisher_id":selected}) as response:
                    selection = json.load(response)
                self.assertIs(selection["delivery"], True)
                permit = selection["confirmation"]
                with post("/api/portal/publisher-confirm", {"confirmation":permit}) as response:
                    self.assertEqual(json.load(response), {"status":status})
                with self.assertRaises(HTTPError):
                    post("/api/portal/publisher-confirm", {"confirmation":permit})
                approve.assert_called_once_with(store, server.accounts, token, expected=preview)
                deliver.assert_called_once_with(store, server.accounts, token, expected=preview,
                                                approval=confirmed)
        with patch("haos_publisher_approvals.DesktopPublisherApprovals",return_value=journal):
            bind_haos_publisher_selection(server,deployment_root)
        access_route = "/api/portal/publisher-access"
        csrf = headers.pop("X-Distrikt-Token")
        with self.assertRaises(HTTPError) as denied:
            post(access_route,{"publisher_id":selected,"enabled":True})
        self.assertEqual(denied.exception.code,403)
        headers["X-Distrikt-Token"] = csrf
        original = journal.pointer()
        with patch("portal.haos_peer_transport.read_verified_portal_pointer",return_value=None):
            with self.assertRaises(HTTPError):
                post(access_route,{"publisher_id":selected,"enabled":True})
        self.assertEqual(journal.pointer(),original)
        with (patch("portal.haos_peer_transport.read_verified_portal_pointer",side_effect=read_portal),
              patch.object(BetaDataVersion,"__call__",side_effect=verify)):
            for invalid in ({"publisher_id":selected,"enabled":1},
                            {"publisher_id":selected,"enabled":True,"account_id":confirmed.account_id},
                            {"publisher_id":ungrouped,"enabled":True}):
                with self.assertRaises(HTTPError):
                    post(access_route,invalid)
            self.assertEqual(journal.pointer(),original)
            with post(access_route,{"publisher_id":selected,"enabled":True}) as response:
                self.assertEqual(json.load(response),{"status":"enabled"})
            changed = journal.pointer()
            from haos_card_offer import reserve_reviewed_card_offer

            with journal.checked_live_card_target(store,server.accounts,token,publisher_id=selected,
                    gate=gate,portal_pointer=read_portal(),deadline=2) as (recipient,recheck):
                self.assertEqual((recipient.account_id,recipient.publisher_id,recipient.group_id,recipient.revision),
                                 (summary.account_id,summary.publisher_id,summary.group_id,1))
                recheck()
                with patch.object(BetaDataVersion,"__call__",return_value=False):
                    with self.assertRaises(AccessDenied):
                        recheck()
            # Even a live Portal member and a reviewed card cannot reserve
            # from an ordinary workspace without the eligible D20 writer.
            with self.assertRaises(AccessDenied):
                reserve_reviewed_card_offer(store,server.accounts,journal,token,publisher_id=selected,
                    expected=inspect(),paper_removed=True,gate=gate,portal_pointer=read_portal(),deadline=2)
            self.assertEqual(changed.revision,original.revision+1)
            with post(access_route,{"publisher_id":selected,"enabled":False}) as response:
                self.assertEqual(json.load(response),{"status":"disabled"})
            self.assertEqual(journal.pointer().revision,changed.revision+1)
            with self.assertRaises(AccessDenied), journal.checked_live_card_target(
                    store,server.accounts,token,publisher_id=selected,gate=gate,
                    portal_pointer=read_portal(),deadline=2):
                self.fail("A blocked publisher must not reach the card writer")
            with self.assertRaises(HTTPError):
                post(access_route,{"publisher_id":selected,"enabled":True})

        after = journal.pointer()

        ticks[0] += 60
        store.mutate("publisher.save", {"id":selected, "name":"TEST Anna", "group":"TEST Syd"})
        with self.assertRaises(AccessDenied):
            journal.approve(store, server.accounts, token, expected=preview)
        with self.assertRaises(AccessDenied):
            inspect()
        moved = select_publisher(store, server.accounts, token, settings, {"publisher_id":selected})
        with self.assertRaises(AccessDenied):
            journal.approve(store, server.accounts, token, expected=moved)
        self.assertEqual(journal.pointer(), after)


class ReviewedGroupMailConfirmationTests(unittest.TestCase):
    def setUp(self):
        from haos_publisher_selection import PublisherSelection, ReviewedGroupMailConfirmation
        from portal.haos_invite_mail import BetaInviteMail
        from portal.haos_peer_transport import GroupIntentQuery, ReviewedGroupWake

        uid = lambda: str(uuid4())
        self.now = 100
        self.recipient = "person@example.test"
        self.permits = ReviewedGroupMailConfirmation(monotonic=lambda:self.now)
        self.selection = PublisherSelection(uid(),uid(),1,"local-id","Fiktiv person","Nord",
                                            fictional_workspace=True)
        self.wake = ReviewedGroupWake(uid(),GroupIntentQuery(uid(),uid(),1,"TEST-SYD"),2)
        self.mailer = BetaInviteMail(Path("unused"),recipients=(),key="x"*24,reviewed_address=True)
        self.fields = ("session-a",self.selection,self.wake,self.mailer,self.recipient)

    def test_exact_address_actor_session_and_transfer_are_bound(self):
        prepared = self.permits.prepare(*self.fields)
        self.assertEqual(prepared["recipient"],self.recipient)
        self.assertEqual(prepared["status"],"group_transfer_recipient_reviewed")
        token = prepared["confirmation"]
        changes = {0:"session-b",1:replace(self.selection,actor_revision=2),
                   2:replace(self.wake,intent_revision=3),4:"other@example.test"}
        for position,value in changes.items():
            fields = list(self.fields)
            fields[position] = value
            with self.subTest(position=position),self.assertRaises(PermissionError):
                self.permits.consume(*fields,token)
        self.assertEqual(self.permits.consume(*self.fields,token),self.recipient)
        with self.assertRaises(PermissionError):
            self.permits.consume(*self.fields,token)

    def test_expired_permit_ineligible_workspace_and_invalid_address_fail(self):
        token = self.permits.prepare(*self.fields)["confirmation"]
        self.now += 60
        with self.assertRaises(PermissionError):
            self.permits.consume(*self.fields,token)
        for position,value in ((1,replace(self.selection,fictional_workspace=False)),(4,"not an address")):
            fields = list(self.fields)
            fields[position] = value
            with self.subTest(position=position),self.assertRaises(PermissionError):
                self.permits.prepare(*fields)

    def test_group_mail_handoff_is_bound_to_exact_move_time_and_descriptor_link(self):
        from portal.haos_peer_transport import _reviewed_group_mail_handoff

        link = f"{BETA_ORIGIN}/#account={self.wake.account}&device-key=" + "a"*64
        frame = {"move":self.wake.body(),"link":link,"code":"b"*64,"expires_at":155}
        checked = _reviewed_group_mail_handoff(frame,wake=self.wake,now=100)
        self.assertEqual(checked,{"link":link,"code":"b"*64,"expires_at":155})
        for altered in (
            dict(frame,move=replace(self.wake,intent_revision=3).body()),
            dict(frame,move=replace(self.wake,query=replace(self.wake.query,target_group="TEST-VEST")).body()),
            dict(frame,code="a"*64),dict(frame,expires_at=100),dict(frame,expires_at=161),
            dict(frame,link=link.replace(self.wake.account,str(uuid4()))),dict(frame,recipient=self.recipient)):
            with self.assertRaises(PermissionError):
                _reviewed_group_mail_handoff(altered,wake=self.wake,now=100)

    def test_desktop_rechecks_retired_move_and_only_sends_to_reviewed_address(self):
        from time import time
        from types import SimpleNamespace
        from haos_publisher_selection import _handle_reviewed_transfer_mail
        from portal.haos_invite_mail import BetaInviteMail
        from test_haos_invite_mail import Connection,KEY

        desktop=VersionPointer("desktop",7,"d"*64)
        portal=VersionPointer("portal",4,"b"*64)
        after=VersionPointer("portal",5,"c"*64)
        journal=SimpleNamespace(pointer=lambda:desktop)
        provider=Connection()
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        mailer=BetaInviteMail(root/"mail",recipients=(self.recipient,),key=KEY,connect=lambda _:provider)
        store=SimpleNamespace(all=lambda _kind:[],require=lambda *_:{"congregation":"Fiktiv"})
        handoff={"link":f"{BETA_ORIGIN}/#account={self.wake.account}&device-key="+"d"*64,
                 "code":"e"*64,"expires_at":int(time())+60}
        timeline=[]
        def revalidate(local,remote,deadline):
            self.assertEqual(local,desktop)
            self.assertIn(remote,(portal,after))
            timeline.append(remote)
            return True

        def request_handoff(source,wake,*,stage,revalidate):
            self.assertIs(source,store)
            self.assertEqual(wake,self.wake)
            self.assertEqual(stage,"issue_mail_handoff")
            timeline.append("request")
            return {"status":"reviewed_transfer_mail_handoff_issued",
                    "portal":after.request_value(),"private_handoff":handoff}

        args=dict(journal=journal,portal=portal,revalidate=revalidate,permits=self.permits,
                  mailer=mailer,request_handoff=request_handoff)
        review=dict(review_transfer_mail=True,recipient=self.recipient)
        prepared=_handle_reviewed_transfer_mail(store,"session-a",review,self.selection,self.wake,**args)
        self.assertEqual(timeline,[portal])
        self.assertEqual(provider.posts,[])
        send=dict(send_transfer_mail=True,recipient=self.recipient,confirmation=prepared["confirmation"])
        with self.assertRaises(PermissionError):
            _handle_reviewed_transfer_mail(store,"session-a",dict(send,recipient="else@example.test"),
                                           self.selection,self.wake,**args)
        self.assertEqual(provider.posts,[])
        self.assertEqual(_handle_reviewed_transfer_mail(store,"session-a",send,self.selection,self.wake,**args),
                         {"status":"mail_accepted"})
        self.assertEqual(timeline[-3:],[portal,"request",after])
        payload,=provider.posts
        self.assertEqual(payload["to"],[{"email":self.recipient}])
        self.assertIn("e"*64,payload["textContent"])
        with self.assertRaises(PermissionError):
            _handle_reviewed_transfer_mail(store,"session-a",send,self.selection,self.wake,**args)
        self.assertEqual(len(provider.posts),1)
