import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from haos_publisher_selection import SelectionConfirmation, select_publisher
from haos_publisher_approvals import DesktopPublisherApprovals
from portal.access_policy import AccessDenied
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.beta_data_version import BetaDataVersion
from portal.haos_version_gate import HAOSVersionGate, VersionPointer
from server import Server
from store import Store


class DesktopPublisherSelectionTests(unittest.TestCase):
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
        for action, data in (("portal.setup.enable", {}), ("portal.setup.address", {"origin":BETA_ORIGIN})):
            with urlopen(Request(server.origin + "/api/state", headers=headers), timeout=5) as response:
                snapshot = json.load(response)["profile"]["snapshot"]
            with post("/api/mutate", {"action":action,"data":data,"profile_snapshot":snapshot}):
                pass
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

        confirm = SelectionConfirmation.for_peer(journal, store, server.accounts)
        server.haos_publisher_confirm = confirm.commit
        for outcome in (*EnrollmentDelivery, object()):
            status = (outcome.value if type(outcome) is EnrollmentDelivery
                      else EnrollmentDelivery.RECEIPT_UNKNOWN.value)
            with (patch.object(journal, "approve_peer", return_value=confirmed) as approve,
                  patch.object(journal, "deliver_peer", return_value=outcome) as deliver):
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
