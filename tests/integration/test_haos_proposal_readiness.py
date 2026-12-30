"""Both peers start the final short witness exchange after receipt adoption."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from socket import socketpair
from threading import Barrier
from time import monotonic, sleep
import unittest
from uuid import uuid4

from portal.content_profile import canonical
from portal.haos_directory_portal import PortalDirectoryProjectionJournal
from portal.haos_directory_receipts import DesktopDirectoryReceipts, DirectoryIssuer
from portal.haos_directory_transport import desktop_proposal_poll, portal_proposal_poll
from portal.peer_pairing import Binding


class HAOSProposalReadinessTests(unittest.TestCase):
    def test_slow_portal_adoption_precedes_the_next_marker_window(self):
        desk, portal, epoch, account, group, proposal, request, operation = (
            str(uuid4()) for _ in range(8))
        binding = Binding(desk, portal, epoch, "1"*64, "2"*64, "2.0.0").checked()
        issuer = DirectoryIssuer(account, 1, group, 1, "group_overseer")
        raw = canonical(dict(epoch_id=epoch, proposal_id=proposal, request_id=request,
            operation_id=operation, payload_sha256="b"*64, actor_account_id=account,
            auth_revision=1, group_id=group, group_revision=1,
            name="TEST-Forslag", reason="Fiktiv begrundelse"))
        roster = {"test": "exact historical roster"}
        roster_sha = sha256(canonical(roster)).hexdigest()
        receipt = {"proposal_id":proposal,"payload_sha256":"b"*64,"status":"stored_in_desktop"}
        result = {"proposal_id":proposal,"status":"stored_in_desktop"}
        d = DesktopDirectoryReceipts.__new__(DesktopDirectoryReceipts)
        p = PortalDirectoryProjectionJournal.__new__(PortalDirectoryProjectionJournal)
        d._binding = p._binding = binding
        d.read_projection = lambda *_args, **_kw: roster
        d.receive = lambda actual, **_kw: receipt if actual == raw else None
        p.export_for_desktop = lambda **_kw: (raw, roster_sha)
        def delayed_adoption(actual, offered, **_kw):
            self.assertEqual((actual, offered), (raw, receipt))
            sleep(2.2)
            return result
        p.adopt_desktop_receipt = delayed_adoption
        barrier = Barrier(2, timeout=2)
        def compare():
            barrier.wait()
            return {"desktop":{"revision":1,"digest":"3"*64},
                    "portal":{"revision":1,"digest":"4"*64}}
        deadline = monotonic()+8
        a,b = socketpair()
        with a,b,ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(portal_proposal_poll,a,compare=compare,open_journal=lambda _:p,
                read_current_scope=lambda:issuer,authorize=lambda:binding,deadline=deadline)
            try:
                stored=desktop_proposal_poll(b,compare=compare,open_journal=lambda _:d,
                    read_current_issuer=lambda:issuer,authorize=lambda:binding,deadline=deadline)
            except BaseException:
                b.close()
                raise
            self.assertEqual(future.result(),result)
        self.assertEqual(stored["status"],"stored_in_desktop")
