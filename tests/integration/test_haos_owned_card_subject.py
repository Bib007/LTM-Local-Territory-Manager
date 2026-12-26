"""Portal account-to-card bridge: the current account and pairing never translate."""
from dataclasses import replace
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied, Session
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer
from portal.paired_beta_read import OwnedPairedCardSubject
from portal.peer_pairing import Binding


class OwnedCardSubjectTests(unittest.TestCase):
    def test_only_the_explicit_isolated_lease_mounts_the_read_whitelist(self):
        from portal.haos_browser_lease import HAOSBrowserLease
        from portal.haos_browser_login import _internal
        from portal.haos_login import _VersionedLogin

        login = object.__new__(_VersionedLogin)
        login._routes = {}
        login._owned_card_lease = None
        login._scope_broker = object()
        login._gate = object()
        login._fictional_session = False
        with self.assertRaises(AccessDenied):
            login._bind_isolated_card_reads(HAOSBrowserLease())
        self.assertEqual(login._routes,{})
        login._fictional_session = True
        with self.assertRaises(AccessDenied):
            login._bind_isolated_card_reads(object())
        login._bind_isolated_card_reads(HAOSBrowserLease())
        self.assertIs(_internal(login),login)
        self.assertEqual(set(login._routes),{"cards.available","cards.mine","cards.detail"})
        self.assertTrue(login._routes["cards.mine"].validate(b"{}"))
        self.assertFalse(login._routes["cards.mine"].validate(b'{"account_id":"other"}'))
        with self.assertRaises(AccessDenied):
            login._bind_isolated_card_reads(HAOSBrowserLease())
        login._routes["loans.return"] = login._routes["cards.mine"]
        with self.assertRaises(TypeError):
            _internal(login)

    def test_legacy_producer_cannot_claim_an_owned_card_read(self):
        from concurrent.futures import ThreadPoolExecutor
        from time import monotonic,sleep
        from portal.haos_browser_lease import HAOSBrowserLease

        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        binding = Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0")
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                    VersionPointer("desktop",1,"c"*64),binding=binding)
        lease = HAOSBrowserLease()

        def request():
            with lease.provide("cards.mine",owned_scope=scope):
                self.fail("A connection that supplied no checked view cannot satisfy the browser")

        with ThreadPoolExecutor(max_workers=1) as work:
            pending = work.submit(request)
            until = monotonic()+1
            while lease._pending is None and monotonic() < until:
                sleep(.005)
            self.assertIsNotNone(lease._pending)
            with lease.claim() as wrong:
                self.assertIsNone(wrong)
            with lease.claim(owned=True,include_operation=True) as claimed:
                self.assertIs(claimed[0],scope)
                self.assertTrue(callable(claimed[1]))
                self.assertEqual(claimed[2],"cards.mine")
                with lease.claim(owned=True) as repeated:
                    self.assertIsNone(repeated)
            with self.assertRaises(AccessDenied):
                pending.result(timeout=2)

    def test_requires_same_fresh_account_and_both_paired_certificates(self):
        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        login_pair = Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0")
        card_pair = replace(login_pair,contract_version="2.0.0")
        live = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                    VersionPointer("desktop",1,"c"*64),binding=login_pair)
        session = Session(account,publisher,portal,epoch,1,"authenticated")
        current = [live]
        bridge = OwnedPairedCardSubject(live,lambda:current[0])

        def check(candidate=session, *, pairing=card_pair):
            return bridge.session(candidate,login_instance=portal,login_epoch=epoch,card_binding=pairing)

        self.assertIs(check(),session)
        for candidate in (replace(session,account_id=str(uuid4())),replace(session,auth_revision=2),
                          replace(session,publisher_id=str(uuid4())),replace(session,kind="recovery_only")):
            with self.assertRaises(AccessDenied):
                check(candidate)
        for pair in (login_pair,replace(card_pair,desktop_id=str(uuid4())),
                     replace(card_pair,epoch_id=str(uuid4())),
                     replace(card_pair,desktop_pin="d"*64),replace(card_pair,portal_pin="e"*64)):
            with self.assertRaises(AccessDenied):
                check(pairing=pair)
        for newer in (None,replace(live,enabled=False),replace(live,group_id=str(uuid4())),
                      replace(live,desktop_pointer=VersionPointer("desktop",2,"d"*64))):
            current[0] = newer
            with self.assertRaises(AccessDenied):
                check()

    def test_only_first_fixture_revision_maps_after_matching_the_exact_account_event(self):
        from types import SimpleNamespace
        from portal.paired_beta_read import PairedBetaRead

        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        live = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                    VersionPointer("desktop",1,"c"*64),
                                    binding=Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0"))
        session = Session(account,publisher,portal,epoch,1,"authenticated")
        event = {"event_type":"authorization.snapshot","payload":dict(
            account_id=account,publisher_id=publisher,group_id=group,
            auth_revision=2,enabled=True,role="publisher")}
        view = PairedBetaRead(None,None,SimpleNamespace(snapshot={"events":[event]}),
                              OwnedPairedCardSubject(live,lambda:live))
        self.assertEqual(view._owned_journal_session(session),replace(session,auth_revision=2))
        self.assertEqual(session.auth_revision,1)
        for key,bad in (("account_id",str(uuid4())),("publisher_id",str(uuid4())),
                        ("group_id",str(uuid4())),("auth_revision",1),("enabled",False)):
            candidate = {**event,"payload":{**event["payload"],key:bad}}
            mismatch = replace(view,source=SimpleNamespace(snapshot={"events":[candidate]}))
            with self.assertRaises(AccessDenied):
                mismatch._owned_journal_session(session)
        with self.assertRaises(AccessDenied):
            view._owned_journal_session(replace(session,auth_revision=2))

    def test_write_adapter_requires_exact_isolated_login_and_current_view(self):
        from contextlib import closing
        import sqlite3
        from types import SimpleNamespace
        from unittest.mock import patch

        from portal.haos_browser_lease import HAOSBrowserLease
        from portal.haos_login import _VersionedLogin
        from portal.paired_beta_intent import OwnedCardIntentView, PairedBetaIntentAdmission
        from portal.paired_beta_read import PairedBetaRead
        from portal.haos_deployment import BETA_ORIGIN

        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
             VersionPointer("desktop",1,"c"*64),binding=Binding(desk,portal,epoch,"a"*64,"b"*64))
        subject = OwnedPairedCardSubject(scope,lambda:scope)
        with closing(sqlite3.connect(":memory:")) as db, \
                patch("portal.haos_deployment.isolated_owned_cards_image",return_value=False) as image:
            db.execute("PRAGMA temp_store=MEMORY")
            login = object.__new__(_VersionedLogin)
            login._fictional_session = True
            login._owned_card_lease = HAOSBrowserLease()
            login._db = db
            login._origin = BETA_ORIGIN
            login._owned_card_view = PairedBetaRead(None,None,None,subject)
            login._require_live_scope = lambda:(scope,None,None,None)
            with self.assertRaises(AccessDenied):
                OwnedCardIntentView(login)
            image.return_value = True
            with self.assertRaises(AccessDenied):
                OwnedCardIntentView(SimpleNamespace(__class__=_VersionedLogin))
            adapter = OwnedCardIntentView(login)
            intent = PairedBetaIntentAdmission(adapter,db,login_instance=portal,login_epoch=epoch,
                                              origin=BETA_ORIGIN,clock=None)
            with self.assertRaises(AccessDenied):
                intent._attach(object.__new__(_VersionedLogin))
            self.assertIs(intent._view,login._owned_card_view)
            login._require_live_scope = lambda:(replace(scope,enabled=False),None,None,None)
            with self.assertRaises(AccessDenied):
                adapter.current()
            login._require_live_scope = lambda:(scope,None,None,None)
            intent._attach(login)
            self.assertEqual(set(intent.routes()),{"cards.claim","loans.return"})
            image.return_value = False
            self.assertFalse(intent._valid_transport(login))

    def test_owned_card_write_dispatch_is_narrow_and_carries_current_group(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        from portal.assignment_inbox import SyntheticInbox
        from portal.paired_beta_local_action import PairedBetaLocalAction

        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        original = SimpleNamespace(operation="cards.claim")
        session = Session(account,publisher,portal,epoch,2,"authenticated")
        cmd = PairedBetaLocalAction(original,session,(desk,portal,epoch),str(uuid4()),20,lambda:20)
        inbox = object.__new__(SyntheticInbox)
        inbox._haos_fictional_slot = True
        inbox._synthetic_ib_enabled = False
        inbox._trusted_recipient = lambda: None
        inbox._domain = Mock(return_value={"result":"fictional"})
        values = dict(connection=object(),source=object(),session=session,evidence=cmd,group=group)
        with patch("portal.haos_deployment.isolated_owned_cards_image",return_value=False) as image:
            with self.assertRaises(AccessDenied):
                inbox.owned_card_action("claim",**values)
            image.return_value = True
            with self.assertRaises(AccessDenied):
                inbox.owned_card_action("retain",**values)
            with self.assertRaises(AccessDenied):
                inbox.owned_card_action("claim",**(values|{"session":replace(session,auth_revision=1)}))
            inbox._domain.assert_not_called()
            self.assertEqual(inbox.owned_card_action("claim",**values),{"result":"fictional"})
            self.assertEqual(inbox._domain.call_args.kwargs["group_id"],group)

    def test_only_card_test_image_mounts_the_two_actions_and_exact_browser_routes(self):
        from contextlib import closing
        import sqlite3
        from types import SimpleNamespace
        from unittest.mock import patch

        from portal.haos_browser_lease import HAOSBrowserLease
        from portal.haos_browser_login import _internal
        from portal.haos_login import _VersionedLogin
        from portal.haos_deployment import BETA_ORIGIN

        with closing(sqlite3.connect(":memory:")) as db, \
                patch("portal.haos_deployment.isolated_owned_cards_image",return_value=False) as image:
            db.execute("PRAGMA temp_store=MEMORY")
            login = object.__new__(_VersionedLogin)
            login._routes = {}
            login._owned_card_lease = None
            login._scope_broker = object()
            login._gate = object()
            login._fictional_session = True
            login._db = db
            login._origin = BETA_ORIGIN
            login._b11 = SimpleNamespace(_instance=lambda: (str(uuid4()),str(uuid4())))
            login._bind_isolated_card_reads(HAOSBrowserLease())
            with self.assertRaises(AccessDenied):
                login._bind_isolated_card_intents()
            self.assertFalse(login._uses_owned_card_lease("cards.claim"))
            image.return_value = True
            login._bind_isolated_card_intents()
            self.assertIs(_internal(login),login)
            self.assertTrue(login._uses_owned_card_lease("cards.claim"))
            self.assertTrue(login._uses_owned_card_lease("loans.return"))
            self.assertFalse(login._uses_owned_card_lease("loans.retain"))
            self.assertNotIn("ib.entries",login._routes)
            image.return_value = False
            with self.assertRaises(TypeError):
                _internal(login)
