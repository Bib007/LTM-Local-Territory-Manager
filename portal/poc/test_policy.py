"""Deterministic policy experiment. No production service or real identities."""
import hashlib
import hmac
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Lock


class Recovery:
    def __init__(self, verified_admin, now):
        if not verified_admin:
            raise ValueError("DENIED")
        self.secret = secrets.token_bytes(32)
        self.code = f"{secrets.randbelow(1000000):06d}"
        self.verifier = self.mac(self.code)
        self.deadline = now + 300
        self.attempts = 0
        self.used = False
        self.scope = "none"
        self.lock = Lock()

    def mac(self, code):
        return hmac.digest(self.secret, code.encode(), hashlib.sha256)

    def redeem(self, code, now):
        with self.lock:
            if self.used or self.attempts >= 5 or now >= self.deadline:
                return False
            self.attempts += 1
            if not hmac.compare_digest(self.verifier,self.mac(code)):
                return False
            self.used = True
            self.scope = "recovery"
            self.grant_expires = now+600
            return True

    def access(self, now):
        return self.scope == "normal" and now < self.grant_expires

    def promote(self, now, new_passkey_verified):
        if self.scope != "recovery" or now >= self.grant_expires or not new_passkey_verified:
            return False
        self.scope = "normal"
        return True


class Freshness:
    """Conservative elapsed time, new contact required after every simulated restart."""
    def __init__(self, ttl=86400):
        self.ttl=ttl
        self.deadline=None
        self.denied=False
        self.reserved=True
        self.last=0

    def proof(self, start, now, skew, complete=True):
        if not complete or abs(skew)>60 or now<start or now<self.last:
            self.deadline=None
            return
        self.deadline=start+self.ttl-60
        self.last=now

    def access(self, now):
        if now<self.last:
            self.deadline=None
        self.last=now
        return not self.denied and self.deadline is not None and now<self.deadline

    def restart(self):
        self.deadline=None
        # durable reservation and local deny are modeled, not persisted in this POC.


class PolicyTests(unittest.TestCase):
    def test_recovery(self):
        with self.assertRaises(ValueError):
            Recovery(False,0)
        r=Recovery(True,0)
        code=r.code
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(lambda _:r.redeem(code,1),range(16))),1)
        self.assertFalse(r.access(2))
        self.assertFalse(r.promote(2,False))
        self.assertTrue(r.promote(3,True))
        self.assertTrue(r.access(3))
        self.assertFalse(r.redeem(code,4))

    def test_otp_expiry_attempts_and_grant(self):
        r=Recovery(True,0)
        self.assertFalse(r.redeem(r.code,300))
        r=Recovery(True,0)
        wrong="000000" if r.code!="000000" else "111111"
        for _ in range(5):
            self.assertFalse(r.redeem(wrong,1))
        self.assertFalse(r.redeem(r.code,1))
        r=Recovery(True,0)
        self.assertTrue(r.redeem(r.code,1))
        self.assertFalse(r.promote(601,True))

    def test_freshness_offline_and_restart(self):
        f=Freshness()
        f.proof(0,1,60)
        self.assertTrue(f.access(86339))
        self.assertFalse(f.access(86340))
        self.assertTrue(f.reserved)
        f.restart()
        self.assertFalse(f.access(86341))
        f.proof(86341,86342,61)
        self.assertFalse(f.access(86342))
        f.proof(86343,86344,0)
        self.assertTrue(f.access(86344))
        self.assertFalse(f.access(86343))
        self.assertTrue(f.reserved)

    def test_online_revoke_and_no_release(self):
        f=Freshness()
        f.proof(0,1,0)
        # Worst-case synthetic timing: just missed 30s poll, then <=30s apply.
        self.assertTrue(f.access(59))
        f.denied=True
        self.assertFalse(f.access(60))
        f.restart()
        f.proof(60,61,0)
        self.assertFalse(f.access(61))
        self.assertTrue(f.reserved)

    def test_incomplete_proof(self):
        f=Freshness()
        f.proof(0,1,0,False)
        self.assertFalse(f.access(1))
        self.assertTrue(f.reserved)


if __name__ == "__main__":
    unittest.main()
