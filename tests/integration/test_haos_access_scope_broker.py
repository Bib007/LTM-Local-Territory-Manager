from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from unittest import TestCase
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_access_scope_broker import HAOSAccessScopeBroker
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer


class AccessScopeBrokerTests(TestCase):
    def test_explicit_portal_pause_suppresses_automatic_desktop_probe(self):
        from threading import Event, Lock
        from types import SimpleNamespace
        from scripts.haos_beta10_upgrade.upgrade_entry import (
            background_portal_contact_allowed, start_peer_contact,
        )

        settings = {}
        store = SimpleNamespace(lock=Lock(), get=lambda *_: settings)
        self.assertTrue(background_portal_contact_allowed(store))
        settings["portal_opt_in"] = False
        attempted = []
        checked=Event()
        def allowed():
            value = background_portal_contact_allowed(store)
            checked.set()
            return value
        with start_peer_contact(lambda: attempted.append(True), Lock(), delays=(0,), allowed=allowed):
            self.assertTrue(checked.wait(1))
        self.assertEqual(attempted, [])
        settings["portal_opt_in"] = True
        self.assertTrue(background_portal_contact_allowed(store))

    def test_only_one_completed_query_and_no_reuse(self):
        broker = HAOSAccessScopeBroker()
        self.addCleanup(broker.close)
        account = str(uuid4())
        scope = VerifiedDesktopScope(account,*(str(uuid4()) for _ in range(2)),1,True,
            *(str(uuid4()) for _ in range(2)),VersionPointer("desktop",1,"0"*64))
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(broker.request,account)
            end = monotonic()+1
            while broker._pending is None and monotonic() < end:
                sleep(.005)
            with broker.claim() as (observed,accept):
                self.assertEqual(observed,account)
                with self.assertRaises(AccessDenied), broker.claim():
                    pass
                accept(scope)
                self.assertFalse(result.done())
            self.assertEqual(result.result(timeout=1),scope)
            with self.assertRaises(AccessDenied):
                accept(scope)

    def test_aborted_and_missing_exchanges_fail_closed(self):
        broker = HAOSAccessScopeBroker()
        account = str(uuid4())
        with self.assertRaises(AccessDenied):
            broker.request(account,timeout=.01)
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(broker.request,account)
            end = monotonic()+1
            while broker._pending is None and monotonic() < end:
                sleep(.005)
            with self.assertRaises(RuntimeError), broker.claim() as (_,accept):
                accept(None)
                raise RuntimeError("Interrupted")
            with self.assertRaises(AccessDenied):
                result.result(timeout=1)
        broker.close()
        with self.assertRaises(AccessDenied):
            broker.request(account)


    def test_desktop_worker_waits_for_portal_opt_in_and_does_not_hold_lock_after_shutdown(self):
        from threading import Event,Lock
        from scripts.haos_beta10_upgrade.upgrade_entry import serve_desktop_scope_queries

        eligible,called = Event(),Event()
        socket_lock = Lock()
        with serve_desktop_scope_queries(called.set,eligible.is_set,socket_lock,interval=.01):
            self.assertFalse(called.wait(.05))
            with socket_lock:
                eligible.set()
                self.assertFalse(called.wait(.05))
            self.assertTrue(called.wait(1))
        self.assertTrue(socket_lock.acquire(blocking=False))
        socket_lock.release()

    def test_inflight_card_read_does_not_block_second_live_scope_answer(self):
        from threading import Event,Lock
        from scripts.haos_beta10_upgrade.upgrade_entry import serve_desktop_scope_queries

        card_started, release_card, second_answer = Event(), Event(), Event()
        card_reads = []

        def answer():
            if card_started.is_set():
                second_answer.set()
            return "verified"

        def card_read():
            card_reads.append(True)
            card_started.set()
            release_card.wait(2)
            raise OSError("the other active card channel owns its port")

        with serve_desktop_scope_queries(answer,lambda:True,Lock(),interval=.05,after_answer=card_read):
            try:
                self.assertTrue(card_started.wait(1))
                self.assertTrue(second_answer.wait(1))
                self.assertEqual(card_reads,[True])
            finally:
                release_card.set()

    def test_verified_answer_during_card_work_schedules_one_fresh_read(self):
        from threading import Event, Lock
        from scripts.haos_beta10_upgrade.upgrade_entry import serve_desktop_scope_queries

        started, release, burst_seen, followed = Event(), Event(), Event(), Event()
        replies = iter(("verified", "verified", "idle"))
        calls = []

        first_answer = True

        def answer():
            nonlocal first_answer
            if first_answer:
                first_answer = False
                return "verified"
            if not started.is_set():
                return "idle"
            result = next(replies, "idle")
            if started.is_set() and result == "idle":
                burst_seen.set()
            return result

        def card_read():
            calls.append(True)
            if len(calls) == 1:
                started.set()
                release.wait(2)
            else:
                followed.set()

        with serve_desktop_scope_queries(answer, lambda: True, Lock(), interval=.01, after_answer=card_read):
            try:
                self.assertTrue(started.wait(1))
                self.assertTrue(burst_seen.wait(1))
                self.assertFalse(followed.is_set())
                release.set()
                self.assertTrue(followed.wait(1))
                self.assertEqual(calls, [True, True])
            finally:
                release.set()
        self.assertEqual(calls, [True, True])

    def test_shared_browser_read_does_not_hide_unimported_receipt(self):
        from unittest.mock import patch
        from haos_reviewed_browser_peer import serve_reviewed_shared_catalog_member_work

        deadline = monotonic() + 1
        for winner in (None, {"account_id": str(uuid4()), "step": 3}):
            adopted = {"contiguous_sequence": 3}
            components = [True, winner] + ([adopted] if winner else [])
            with patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange", side_effect=components) as serve:
                self.assertEqual(serve_reviewed_shared_catalog_member_work(deadline=deadline),
                                 adopted if winner else True)
                self.assertEqual([call.args[0].__name__ for call in serve.call_args_list],
                                 ["browser", "discover"] + (["settle"] if winner else []))
