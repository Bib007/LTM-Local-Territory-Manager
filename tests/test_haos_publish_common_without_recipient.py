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
