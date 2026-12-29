"""One reviewed card, one paper confirmation, no named recipient in the request."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from desktop_outbox import OutboxQuarantined
from haos_normal_desktop_issue import bind_fictional_card_issue, _persist_paper_fence, _portal_publication_state
from portal.haos_version_gate import VersionPointer


SENDER = "distrikt.app.haos_congregation_card_sender."


class PublishWithoutRecipientTests(unittest.TestCase):
    def test_preview_has_no_recipient_and_confirm_requires_original_operator_and_paper(self):
        with TemporaryDirectory() as work:
            folder=Path(work)
            for name in ("beta-card-data-version.json","card-startup-receipt.key"):
                (folder/name).touch()
            card,hold=str(uuid4()),str(uuid4())
            settings={"haos_portal_card_plan":[]}
            data={("settings","config"):settings,
                  ("cards",card):{"id":card,"number":"2313"},("publishers","eligible"):{"name":"Fictional","group":"A"}}
            store=SimpleNamespace(lock=RLock(),revision=3,require=lambda *key:data[key],get=lambda *key:data.get(key))
            server=SimpleNamespace(store=store,accounts=object(),portal_probe_lock=RLock())
            target=SimpleNamespace(card_id=card,workspace_revision=3)
            pointer=VersionPointer("portal",1,"a"*64)
            def confirmed(*args,**kw):
                self.assertIs(kw["paper_removed"],True)
                self.assertIs(kw["direct_common"],True)
                self.assertEqual(kw["publisher_id"],"eligible")
                self.assertEqual(kw["expected"],target)
                self.assertEqual(settings["haos_portal_card_plan"],[])
                _persist_paper_fence(folder,card,hold)
                return {"contiguous_sequence":4}

            with (patch("haos_normal_desktop_issue.bind_fictional_paper_fence",return_value=True),
                  patch("haos_publisher_approvals.DesktopPublisherApprovals") as approvals,
                  patch("haos_normal_catalog_issue.bind_provisioned_catalog_issue_arm"),
                  patch("haos_card_offer._eligible_card"),
                  patch("haos_normal_desktop_issue._check_first_card_content"),
                  patch("haos_card_offer.inspect_card_offer",return_value=target) as inspect,
                  patch("portal.haos_version_gate.HAOSVersionGate.load"),
                  patch("portal.haos_peer_transport.read_verified_portal_pointer",return_value=pointer),
                  patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange") as pair,
                  patch(SENDER+"rehearse_first_congregation_offer",side_effect=confirmed) as publish,
                  patch(SENDER+"rehearse_sync_congregation_members",return_value={"up_to_date":True})):
                bind_fictional_card_issue(server,folder,common_rehearsal=True)
                payload={"card_id":card,"publish_common":True}
                with self.assertRaises((OutboxQuarantined,ValueError)):
                    approvals.return_value.approved_common_card_members.return_value=()
                    server.haos_card_offer_preview("tok",payload)
                pair.assert_not_called()
                with self.assertRaises(OutboxQuarantined):
                    server.haos_card_offer_preview("tok",dict(payload,publisher_id="untrusted"))
                approvals.return_value.approved_common_card_members.return_value=("eligible",)
                pair.side_effect=["eligible","empty"]
                preview=server.haos_card_offer_preview("tok",payload)
                self.assertEqual(set(preview),{"card","confirmation","audience"})
                self.assertEqual(preview["audience"],"congregation")
                self.assertEqual(inspect.call_args.kwargs["publisher_id"],"eligible")
                self.assertFalse((folder/"paper-handoff.json").exists())
                for token,paper_removed in (("other",True),("tok",False)):
                    with self.assertRaises(OutboxQuarantined):
                        server.haos_card_offer_issue(token,{"confirmation":preview["confirmation"],
                                                            "paper_removed":paper_removed})
                publish.assert_not_called()
                confirmed_request={"confirmation":preview["confirmation"],"paper_removed":True}
                self.assertEqual(server.haos_card_offer_issue("tok",confirmed_request),
                                 {"status":"received","members_pending":False})
                self.assertEqual(_portal_publication_state(folder),(card,"congregation"))
                with self.assertRaises(OutboxQuarantined):
                    server.haos_card_offer_issue("tok",confirmed_request)
                publish.assert_called_once()

    def test_local_content_rejection_never_contacts_portal_or_holds_paper(self):
        from contextlib import closing, redirect_stdout
        from io import StringIO
        import sqlite3

        with TemporaryDirectory() as work, closing(sqlite3.connect(":memory:")) as db:
            folder=Path(work)
            for name in ("beta-card-data-version.json","card-startup-receipt.key"):
                (folder/name).touch()
            card=str(uuid4())
            row={"id":card,"number":"2313"}
            db.execute("ATTACH DATABASE ':memory:' AS ib")
            db.execute("CREATE TABLE ib.records (payload TEXT, deleted_at TEXT)")
            store=SimpleNamespace(lock=RLock(),db=db,require=lambda *_:row)
            server=SimpleNamespace(store=store,accounts=object())
            with (patch("haos_normal_desktop_issue.bind_fictional_paper_fence",return_value=True),
                  patch("haos_normal_catalog_issue.bind_provisioned_catalog_issue_arm"),
                  patch("haos_card_offer._eligible_card"),
                  patch("haos_publisher_approvals.DesktopPublisherApprovals") as approvals,
                  patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange") as exchange):
                bind_fictional_card_issue(server,folder,common_rehearsal=True)
                payload={"card_id":card,"publish_common":True}
                out=StringIO()
                with redirect_stdout(out), self.assertRaisesRegex(ValueError,"gyldig distriktsgrænse"):
                    server.haos_card_offer_preview("tok",payload)
                row["geo_polygon"]=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]
                db.execute("INSERT INTO ib.records VALUES (json_object('card_id',?),NULL)",(card,))
                with redirect_stdout(out), self.assertRaisesRegex(ValueError,"IB-oplysninger"):
                    server.haos_card_offer_preview("tok",payload)
                self.assertEqual(out.getvalue().count("LTM-CARD-335"),2)
                self.assertNotIn(card,out.getvalue())
                self.assertNotIn("2313",out.getvalue())
                approvals.return_value.approved_common_card_members.assert_not_called()
                exchange.assert_not_called()
                self.assertFalse((folder/"paper-handoff.json").exists())

    def test_from_home_uses_personal_delivery_even_when_common_is_enabled(self):
        with TemporaryDirectory() as work:
            folder=Path(work)
            for name in ("beta-card-data-version.json","card-startup-receipt.key"):
                (folder/name).touch()
            card,hold=str(uuid4()),str(uuid4())
            settings={"haos_portal_card_plan":[]}
            data={("settings","config"):settings,
                  ("cards",card):{"id":card,"number":"2313"},("publishers","picked"):{"name":"Fictional recipient","group":"A"}}
            store=SimpleNamespace(lock=RLock(),revision=3,require=lambda *key:data[key],get=lambda *key:data.get(key))
            server=SimpleNamespace(store=store,accounts=object(),portal_probe_lock=RLock())
            target=SimpleNamespace(card_id=card,workspace_revision=3)
            pointer=VersionPointer("portal",1,"a"*64)
            def confirmed(*args,**kw):
                self.assertIs(kw["paper_removed"],True)
                self.assertEqual(kw["publisher_id"],"picked")
                self.assertEqual(kw["expected"],target)
                _persist_paper_fence(folder,card,hold)
                return {"contiguous_sequence":4}
            with (patch("haos_normal_desktop_issue.bind_fictional_paper_fence",return_value=True),
                  patch("haos_publisher_approvals.DesktopPublisherApprovals"),
                  patch("haos_normal_catalog_issue.bind_provisioned_catalog_issue_arm"),
                  patch("haos_normal_desktop_issue._check_first_card_content"),
                  patch("haos_card_offer.inspect_card_offer",return_value=target) as inspect,
                  patch("portal.haos_version_gate.HAOSVersionGate.load"),
                  patch("portal.haos_peer_transport.read_verified_portal_pointer",return_value=pointer),
                  patch(SENDER+"rehearse_first_congregation_offer") as common,
                  patch("haos_normal_desktop_issue.issue_one_fictional_card",side_effect=confirmed) as personal):
                bind_fictional_card_issue(server,folder,common_rehearsal=True)
                payload={"card_id":card,"publisher_id":"picked"}
                self.assertTrue(server.haos_common_publication_available())
                self.assertTrue(server.haos_card_offer_available())
                preview=server.haos_card_offer_preview("tok",payload)
                self.assertEqual(set(preview),{"card","confirmation","publisher"})
                self.assertEqual(preview["publisher"],"Fictional recipient")
                self.assertEqual(inspect.call_args.kwargs["publisher_id"],"picked")
                self.assertFalse((folder/"paper-handoff.json").exists())
                for token,paper_removed in (("other",True),("tok",False)):
                    with self.assertRaises(OutboxQuarantined):
                        server.haos_card_offer_issue(token,{"confirmation":preview["confirmation"],
                                                            "paper_removed":paper_removed})
                personal.assert_not_called()
                self.assertEqual(server.haos_card_offer_issue("tok",{"confirmation":preview["confirmation"],
                    "paper_removed":True}),{"status":"received"})
                common.assert_not_called()
                personal.assert_called_once()
                self.assertEqual(_portal_publication_state(folder),(card,"personal"))
                self.assertFalse(server.haos_card_offer_available())
                self.assertTrue(server.haos_common_publication_available())
