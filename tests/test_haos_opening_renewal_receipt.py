from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_opening_account_recovery import OpeningAccountCheckpoint, OpeningRenewalIntent
from portal.haos_opening_renewal_receipt import OpeningReviewStore


def ident():
    return str(uuid4())


def reviewed_intent():
    return OpeningRenewalIntent(OpeningAccountCheckpoint(ident(),ident(),"a"*64,ident()),
                                ident(),"personal",ident(),ident(),ident(),2)


class OpeningReviewReceiptTests(unittest.TestCase):
    def test_interrupted_reply_reopens_without_duplicate(self):
        with TemporaryDirectory() as work:
            desktop_path,portal_path=(Path(work)/name for name in ("desktop","portal"))
            for folder in (desktop_path,portal_path):
                folder.mkdir(mode=0o700)
            desktop=OpeningReviewStore(desktop_path,role="desktop")
            operation,intent=ident(),reviewed_intent()
            desktop.prepare(operation,intent)
            seen=[]
            def current(value):
                seen.append(value)
                return True
            first=OpeningReviewStore(portal_path,role="portal").review(operation,intent,verify_current=current)
            # Original reply was lost. Both apps reopen from their private directories.
            portal=OpeningReviewStore(portal_path,role="portal")
            desktop=OpeningReviewStore(desktop_path,role="desktop")
            with self.assertRaises(AccessDenied):
                portal.review(operation,intent,verify_current=lambda _:False)
            acknowledged=portal.review(operation,intent,verify_current=current)
            self.assertEqual(acknowledged,first)
            self.assertEqual(seen,[intent,intent])
            for _ in range(2):
                self.assertEqual(desktop.remember_peer_review(operation,intent,acknowledged,
                                                            verify_pair=lambda:True),acknowledged)
            for path in (desktop_path,portal_path):
                with closing(sqlite3.connect(path/"opening-renewal-review.sqlite3")) as db:
                    rows=db.execute("SELECT operation_id,portal_reviewed FROM reviews").fetchall()
                    self.assertEqual(rows,[(operation,1)])

    def test_frame_returns_review_only(self):
        from concurrent.futures import ThreadPoolExecutor
        import socket
        from time import monotonic
        from portal.haos_opening_renewal_receipt import receive_opening_review,send_opening_review

        with TemporaryDirectory() as work, ThreadPoolExecutor(max_workers=1) as pool:
            d,p=(Path(work)/name for name in ("desktop","portal"))
            for folder in (d,p):
                folder.mkdir(mode=0o700)
            operation,intent=ident(),reviewed_intent()
            a,b=socket.socketpair()
            with a,b:
                deadline=monotonic()+3
                future=pool.submit(receive_opening_review,b,OpeningReviewStore(p,role="portal"),
                                   verify_pair=lambda:True,verify_current=lambda observed:observed==intent,
                                   deadline=deadline)
                ack=send_opening_review(a,OpeningReviewStore(d,role="desktop"),operation,intent,
                                       verify_pair=lambda:True,deadline=deadline)
                self.assertEqual(ack,future.result(timeout=3))
                self.assertEqual(ack.stage,"portal-reviewed")

    def test_same_operation_cannot_change_card_audience_or_account(self):
        with TemporaryDirectory() as work:
            desktop=OpeningReviewStore(Path(work),role="desktop")
            operation,intent=ident(),reviewed_intent()
            evidence=desktop.prepare(operation,intent)
            for replacement in (replace(intent,card_id=ident()),replace(intent,audience="congregation"),
                                replace(intent,account_id=ident()),replace(intent,account_revision=3)):
                with self.assertRaises(AccessDenied):
                    desktop.prepare(operation,replacement)
            ack=replace(evidence,stage="portal-reviewed")
            with self.assertRaises(AccessDenied):
                desktop.remember_peer_review(operation,intent,ack,verify_pair=lambda:False)
            with self.assertRaises(AccessDenied):
                desktop.remember_peer_review(ident(),intent,ack,verify_pair=lambda:True)
