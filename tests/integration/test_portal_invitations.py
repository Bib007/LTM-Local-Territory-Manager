"""C13. Synthetic SQLite and real B62 encrypted client exchanges."""
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from portal.access_policy import AccessDenied, Freshness
from portal.account_administration import AccountAdministration, AccountCommand
from portal.fixtures import fixture_id, generate
from portal.invitations import (ATTEMPT_LIMIT, ATTEMPT_WINDOW, Decision, Invitations,
                                PURPOSE, TTL, charge_invitation)
from portal.storage import initialize_fresh


def decision(f):
    now = int(f.clock().timestamp())
    return Decision(f.a, f.pub, f.i, f.e, 1, PURPOSE, 1, now, now+TTL)


def tombstone(f):
    f.db.execute("""INSERT INTO b12_credentials VALUES
        (x'01',x'02',0,?,?,?,?,1,'https://localhost','localhost',?,1)""",
        (f.a, f.pub, f.i, f.e, '0'*64))


class Issuance(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        initialize_fresh(self.db, generate("small"))
        self.i, self.e, _ = self.db.execute("SELECT * FROM instance").fetchone()
        self.a, self.pub, self.g = (fixture_id(k, 1) for k in ("account","publisher","group"))
        now = datetime.now(timezone.utc)
        self.clock = lambda: now
        self.auth = AccountAdministration(self.db, verify_desktop=lambda *args: True,
            freshness_for=lambda s,i,e: Freshness(i,e,now,now+timedelta(days=1),True))
        self.db.execute("BEGIN IMMEDIATE")
        self.auth.apply(AccountCommand("create",self.a,self.pub,0,1))
        self.auth.apply(AccountCommand("snapshot",self.a,self.pub,1,1,
                        role="publisher", group_id=self.g, enabled=True))
        self.db.execute("COMMIT")
        self.d = decision(self)
        self.inv = Invitations(self.db,self.auth,verify_admin=lambda d: True,clock=self.clock)

    def test_normal_haos_redemption_keeps_the_exact_issued_staff_decision(self):
        from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
        from portal.haos_publisher_invitation import HAOSPublisherInvitations

        account, publisher = (fixture_id(k, 2) for k in ("account", "publisher"))
        with self.db:
            self.db.execute("BEGIN")
            self.auth.apply(AccountCommand("create", account, publisher, 0, 1))
            self.auth.apply(AccountCommand("snapshot", account, publisher, 1, 1,
                                           role="group_overseer", group_id=self.g, enabled=True))
        staff = replace(self.d, account_id=account, publisher_id=publisher)
        settings = HAOSDeployment(str(uuid4()), "portal", BETA_ORIGIN, "https://version.example.test")
        live = {staff, self.d}
        normal = HAOSPublisherInvitations(settings, self.auth, clock=self.clock,
            verify_desktop_decision=live.__contains__, _allow_fictional_staff_redemption=True)
        publisher_only = HAOSPublisherInvitations(settings, self.auth, clock=self.clock,
            verify_desktop_decision=live.__contains__)
        with self.assertRaises(AccessDenied):
            normal.issue(staff)
        staff_issuer = HAOSPublisherInvitations(settings, self.auth, clock=self.clock,
            verify_desktop_decision=live.__contains__, _enrollment_role="group_overseer")
        staff_issuer.issue(staff)

        # The public callback registered in PasskeyAuth must use the same
        # redemption verifier, not just configure an unused staff adapter.
        context, envelope, result = object(), object(), object()
        with patch.object(normal._redeemer, "verify_grant", return_value=result) as dispatch:
            self.assertIs(normal.verify_grant(context, envelope), result)
            dispatch.assert_called_once_with(context, envelope)

        self.db.execute("BEGIN")
        try:
            self.assertGreater(normal._redeemer._authorize(staff), self.clock())
            self.assertGreater(normal._redeemer._authorize(self.d), self.clock())
            with self.assertRaises(AccessDenied):
                publisher_only._issuer._authorize(staff)
            live.remove(staff)
            with self.assertRaises(AccessDenied):
                normal._redeemer._authorize(staff)
        finally:
            self.db.rollback()

    def test_denials(self):
        for verifier in (None, lambda d: False, lambda d: 1):
            with self.assertRaises(AccessDenied):
                Invitations(self.db,self.auth,verify_admin=verifier).issue(self.d)
        for override in (dict(account_id=str(uuid4())),dict(publisher_id=str(uuid4())),
                         dict(installation_id=str(uuid4())),dict(epoch_id=str(uuid4())),
                         dict(revision=2),dict(purpose="auth.recover"),dict(expires=self.d.expires+1)):
            with self.assertRaises(AccessDenied):
                self.inv.issue(replace(self.d,**override))
        self.assertEqual(self.db.execute("SELECT count(*) FROM c13_invitations").fetchone(),(0,))
        tombstone(self)
        with self.assertRaises(AccessDenied):
            self.inv.issue(self.d)

    def test_durable_sliding_window(self):
        token = self.inv.issue(self.d)
        body = {"invitation_token": token}
        def charge(number, now):
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                charge_invitation(self.db, body, format(number, "064x"), now)

        start = self.d.issued
        charge(0, start)
        with self.assertRaises(AccessDenied):
            charge(0, start)
        for n in range(1, ATTEMPT_LIMIT):
            charge(n, start+1)
        with self.assertRaises(AccessDenied):
            charge(99, start+ATTEMPT_WINDOW-1)
        # One slot reopens, not an entire fixed-window bucket.
        body["invitation_token"] = self.inv.issue(replace(self.d,sequence=2))
        charge(99, start+ATTEMPT_WINDOW)
        with self.assertRaises(AccessDenied):
            charge(100, start+ATTEMPT_WINDOW)
        self.assertEqual(self.db.execute("SELECT count(*) FROM c13_attempts").fetchone(),
                         (ATTEMPT_LIMIT,))

    def test_rotation_and_decision_replay(self):
        first = self.inv.issue(self.d)
        with self.assertRaises(AccessDenied):
            self.inv.issue(self.d)
        second = self.inv.issue(replace(self.d,sequence=2))
        self.assertTrue(first != second and len(second)==64)
        self.assertFalse(any(t.encode() in self.db.serialize() for t in (first,second)))
        self.assertEqual(self.db.execute("SELECT sequence FROM c13_invitations").fetchall(),[(2,)])


class Redemption(unittest.TestCase):
    def setUp(self):
        from test_portal_passkeys import PasskeyFixture, Client, create_passkey_transport
        class Service(PasskeyFixture):
            allowed = True

            def service(self):
                auth = self.authority()
                self.inv = Invitations(self.db,auth,verify_admin=lambda d: self.allowed and
                                       d == self.approved,clock=self.clock)
                return create_passkey_transport(self.db,auth,origin=self.origin,rp_id="localhost",
                    keys=self.server,verify_grant=self.inv.verify_grant,
                    clock=self.clock,monotonic=self.monotonic)

        self.f = f = Service()
        self.addCleanup(f.close)
        f.approved = decision(f)
        self.body = {"invitation_token": f.inv.issue(f.approved)}
        self.client = lambda: Client(f)

    def begin(self):
        c = self.client()
        c.begin()
        return c

    def reject(self,c,body=None,op=PURPOSE):
        result = c.send(op,self.body if body is None else body)
        self.assertTrue(result is not None and result.get("status")=="rejected")

    def test_scope_and_restart(self):
        f = self.f
        f.restart()
        c = self.begin()
        self.reject(c,op="auth.recover")
        self.reject(c,dict(self.body,account_id=str(uuid4())))
        f.allowed = False
        self.reject(c)
        f.allowed = True
        self.assertEqual(c.send(PURPOSE,self.body)["kind"],"recovery_only")
        self.reject(c,{}, "me")
        self.assertEqual(c.send("auth.options",{"account_id":f.a})["kind"],"registration")
        f.restart()
        self.reject(self.begin())
        self.assertEqual(f.count("b12_credentials"),0)

    def test_expired(self):
        self.f.advance(TTL)
        self.reject(self.begin())

    def test_revision(self):
        f = self.f
        f.change("snapshot",1,2,role="publisher",group_id=f.g,enabled=True)
        self.reject(self.begin())

    def test_prior_registration(self):
        tombstone(self.f)
        self.reject(self.begin())

    def test_race(self):
        clients = [self.begin(),self.begin()]
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda c: c.send(PURPOSE,self.body), clients))
        self.assertEqual(sum(bool(x and x.get("kind")=="recovery_only") for x in outcomes),1)
        self.assertEqual(sum(bool(x and x.get("status")=="rejected") for x in outcomes),1)

    def test_response_failure_rolls_back(self):
        c = self.begin()
        with patch.object(self.f.transport,"_response",side_effect=RuntimeError("test")):
            self.assertIsNone(c.send(PURPOSE,self.body))
        self.assertEqual(self.f.count("c13_attempts"),1)
        self.assertEqual(c.send(PURPOSE,self.body)["kind"],"recovery_only")

    def test_slow_verifier_crosses_expiry(self):
        f = self.f
        f.advance(TTL-1)
        c = self.begin()
        def slow(d):
            f.advance(2)
            return True
        with patch.object(f.inv, "verify_admin", side_effect=slow) as verify:
            self.reject(c)
            verify.assert_called_once()
        self.assertEqual(f.count("c13_attempts"),1)
        self.assertEqual(f.db.execute("SELECT redemption_hash IS NULL FROM c13_invitations").fetchone(),(1,))

    def test_account_budget_survives_clients_restart_rotation_and_rollback(self):
        f = self.f
        f.allowed = False
        for _ in range(ATTEMPT_LIMIT-1):
            self.reject(self.begin())
        f.allowed = True
        c = self.begin()
        with patch.object(f.transport,"_response",side_effect=RuntimeError("test")):
            self.assertIsNone(c.send(PURPOSE,self.body))
        self.assertEqual(f.count("c13_attempts"),ATTEMPT_LIMIT)
        f.restart()
        self.reject(self.begin())
        f.approved = replace(f.approved,sequence=2)
        self.body = {"invitation_token": f.inv.issue(f.approved)}
        with patch.object(f.inv,"verify_admin",return_value=True) as verify:
            self.reject(self.begin())
            verify.assert_not_called()
        self.assertEqual(f.count("c13_attempts"),ATTEMPT_LIMIT)
        f.advance(ATTEMPT_WINDOW+1)
        f.approved = replace(decision(f),sequence=3)
        self.body = {"invitation_token": f.inv.issue(f.approved)}
        self.assertEqual(self.begin().send(PURPOSE,self.body)["kind"],"recovery_only")

    def test_unknown_tokens_are_neutral_and_allocate_nothing(self):
        f = self.f
        for n in range(6):
            result = self.begin().send(PURPOSE,{"invitation_token":format(n,"064x")})
            self.assertEqual((result["status"],result["error"]["code"]),("rejected","DENIED"))
        self.assertEqual(f.count("c13_attempts"),0)
        self.assertEqual(f.count("c13_invitations"),1)
        self.assertEqual(self.begin().send(PURPOSE,self.body)["kind"],"recovery_only")

    def test_guess_budget(self):
        from portal.passkey_auth import TOKEN_LIMIT
        c = self.begin()
        for _ in range(TOKEN_LIMIT):
            c.send(PURPOSE,{"invitation_token":"0"*64})
        self.assertIsNone(c.send(PURPOSE,self.body))
        self.f.restart()
        self.assertEqual(self.f.db.execute("SELECT max(attempts) FROM b12_rate_tokens").fetchone(),
                         (TOKEN_LIMIT,))
