"""C14: synthetic Desktop decisions and encrypted client exchanges."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.account_recovery import AccountRecovery, RecoveryDecision, TTL
from portal.invitations import ATTEMPT_LIMIT, Invitations, PURPOSE


def decision(f, revision=1):
    now = int(f.clock().timestamp())
    return RecoveryDecision(f.a,f.pub,f.i,f.e,revision,revision+1,str(uuid4()),str(uuid4()),
                            "passkey_recovery",now,now+TTL)


def service(f):
    from portal.passkey_auth import create_passkey_transport
    auth = f.authority()
    f.inv = Invitations(f.db,auth,verify_admin=lambda d: d == f.invite,clock=f.clock)
    f.reset = AccountRecovery(f.db,auth,verify_admin=lambda d: f.allowed and d == f.approved,
                              clock=f.clock,invitations=f.inv)
    return create_passkey_transport(f.db,auth,origin=f.origin,rp_id="localhost",keys=f.server,
        verify_grant=f.reset.verify_grant,clock=f.clock,monotonic=f.monotonic)


def issue(f):
    return {"recovery_token":f.reset.authorize(f.transport,f.approved)}


class Recovery(unittest.TestCase):
    def setUp(self):
        from test_portal_passkeys import PasskeyFixture, Client
        class Fixture(PasskeyFixture):
            allowed = True

            def service(self):
                return service(self)

        self.f = f = Fixture()
        self.addCleanup(f.close)
        f.approved = decision(f)
        self.client = lambda: Client(f)

    def begin(self):
        c = self.client()
        c.begin()
        return c

    def reject(self, body, op="auth.recover"):
        result = self.begin().send(op,body)
        self.assertEqual((result["status"],result["error"]["code"]),("rejected","DENIED"))

    def test_exact_authority_and_binding(self):
        f = self.f
        f.allowed = False
        with self.assertRaises(AccessDenied):
            issue(f)
        f.allowed = True
        for changes in (dict(account_id=str(uuid4())),dict(publisher_id=str(uuid4())),
                        dict(installation_id=str(uuid4())),dict(epoch_id=str(uuid4())),
                        dict(auth_revision=1),dict(expected_revision=2,auth_revision=3),
                        dict(purpose="auth.invitation.verify"),dict(expires_at=f.approved.expires_at+1)):
            f.approved = replace(decision(f),**changes)
            with self.assertRaises(AccessDenied):
                issue(f)
        f.change("disable",1,2)
        f.approved = decision(f,2)
        with self.assertRaises(AccessDenied):
            issue(f)
        self.assertEqual(f.count("c14_decisions"),0)

    def test_supersession_and_decision_replay(self):
        from test_portal_invitations import decision as invite
        f = self.f
        f.invite = invite(f)
        original = {"invitation_token":f.inv.issue(f.invite)}
        first = issue(f)
        self.reject(original,PURPOSE)
        self.assertFalse(first["recovery_token"].encode() in f.path.read_bytes())
        with self.assertRaises(AccessDenied):
            issue(f)
        old = f.approved
        for key in ("recovery_id","admin_verification_id"):
            f.approved = replace(decision(f,2),**{key:getattr(old,key)})
            with self.assertRaises(AccessDenied):
                issue(f)
        f.approved = decision(f,2)
        second = issue(f)
        self.reject(first)
        self.reject(second,PURPOSE)
        self.reject(dict(second,account_id=str(uuid4())))
        self.assertEqual(self.begin().send("auth.recover",second)["kind"],"recovery_only")

    def test_recovery_session_closed_by_next_authorization(self):
        f = self.f
        c = self.begin()
        self.assertEqual(c.send("auth.recover",issue(f))["kind"],"recovery_only")
        c.send("auth.options",{"account_id":f.a})
        f.approved = decision(f,2)
        issue(f)
        for table in ("b11_sessions","b12_challenges","b62_bindings"):
            self.assertEqual(f.count("temp."+table),0)
        self.assertIsNone(c.send("auth.options",{"account_id":f.a}))

    def test_expiry_during_verification(self):
        f = self.f
        body = issue(f)
        f.advance(TTL-1)
        def slow(d):
            f.advance(2)
            return True
        with patch.object(f.reset,"verify_admin",side_effect=slow) as verify:
            self.reject(body)
            verify.assert_called_once()
        self.reject(body)
        self.assertEqual(f.db.execute("SELECT redemption_hash IS NULL FROM c14_grants").fetchone(),(1,))

    def test_revision_and_denied_admin(self):
        f = self.f
        body = issue(f)
        f.allowed = False
        self.reject(body)
        f.allowed = True
        f.change("snapshot",2,3,role="publisher",group_id=f.g,enabled=True)
        self.reject(body)

    def test_race_restart_and_replay(self):
        f = self.f
        body = issue(f)
        f.restart()
        clients = [self.begin(),self.begin()]
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda c:c.send("auth.recover",body),clients))
        self.assertEqual(sum(r.get("kind")=="recovery_only" for r in outcomes),1)
        self.assertEqual(sum(r.get("status")=="rejected" for r in outcomes),1)
        f.restart()
        self.reject(body)

    def test_account_budget_survives_rollback_reissue_restart(self):
        f = self.f
        body = issue(f)
        for n in range(3):
            self.reject({"recovery_token":format(n,"064x")})
        self.assertEqual(f.count("c14_attempts"),0)
        f.allowed = False
        for _ in range(ATTEMPT_LIMIT-1):
            self.reject(body)
        f.allowed = True
        c = self.begin()
        with patch.object(f.transport,"_response",side_effect=RuntimeError("test")):
            self.assertIsNone(c.send("auth.recover",body))
        self.assertEqual(f.db.execute("SELECT redemption_hash IS NULL FROM c14_grants").fetchone(),(1,))
        f.restart()
        self.reject(body)
        f.approved = decision(f,2)
        self.reject(issue(f))
        self.assertEqual(f.count("c14_attempts"),ATTEMPT_LIMIT)

    def test_authorization_race(self):
        f = self.f
        def submit(_):
            try:
                issue(f)
                return True
            except AccessDenied:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(submit,range(2))),1)
        self.assertEqual(f.count("c14_decisions"),1)
