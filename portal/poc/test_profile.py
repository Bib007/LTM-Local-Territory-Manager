import unittest
from concurrent.futures import ThreadPoolExecutor

from profile import context, message, key, public, seal, Receiver, header


class JoseTests(unittest.TestCase):
    def setUp(self):
        self.b, self.p = key(), key()
        self.ctx = context()
        self.receiver = Receiver(self.p, public(self.b), self.ctx)

    def test_roundtrip(self):
        obj = message(self.ctx)
        self.assertEqual(self.receiver.open(seal(obj,self.b,public(self.p))),obj)

    def test_wrong_recipient_sender_and_payload(self):
        obj = message(self.ctx)
        for token in (seal(obj,self.b,public(key())), seal(obj,key(),public(self.p)),
                      seal(dict(obj,payload={"changed":True}),self.b,public(self.p)),
                      str(obj)):
            with self.subTest(token_type=len(token)), self.assertRaisesRegex(ValueError,"DENIED"):
                self.receiver.open(token)

    def test_mutated_ciphertext_tag_header(self):
        token = seal(message(self.ctx),self.b,public(self.p))
        for i in (0,3,4):
            parts = token.split(".")
            parts[i] = ("A" if parts[i][0] != "A" else "B") + parts[i][1:]
            with self.assertRaisesRegex(ValueError,"DENIED"):
                self.receiver.open(".".join(parts))

    def test_binding_and_expiry(self):
        for field in ("profile","contract_version","installation_id","security_epoch_id",
                      "sender_id","recipient_id","direction","session_id","endpoint","key_id"):
            obj = message(self.ctx)
            obj[field] = "wrong"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,"DENIED"):
                self.receiver.open(seal(obj,self.b,public(self.p)))
        for now in (999,1030,1061):
            with self.assertRaisesRegex(ValueError,"DENIED"):
                self.receiver.open(seal(message(self.ctx),self.b,public(self.p)),now)

    def test_nonce_and_atomic_replay(self):
        obj = message(self.ctx)
        token = seal(obj,self.b,public(self.p))
        def attempt(_):
            try:
                self.receiver.open(token)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt,range(16))),1)
        for changed in (dict(message(self.ctx),nonce_id=obj["nonce_id"]),
                        dict(message(self.ctx),request_id=obj["request_id"])):
            with self.assertRaisesRegex(ValueError,"DENIED"):
                self.receiver.open(seal(changed,self.b,public(self.p)))
        tokens = [seal(message(self.ctx),self.b,public(self.p)) for _ in range(128)]
        self.assertEqual(len({t.split(".")[2] for t in tokens}),128)
        self.assertEqual(len({str(header(t,5)["epk"]) for t in tokens}),128)

    def test_revoke_rotate(self):
        old = seal(message(self.ctx),self.b,public(self.p))
        self.receiver.revoked = True
        with self.assertRaisesRegex(ValueError,"DENIED"):
            self.receiver.open(old)
        new_b,new_p = key(),key()
        ctx = context(session="new-session",kid="sig-2")
        receiver = Receiver(new_p,public(new_b),ctx,"enc-2")
        with self.assertRaisesRegex(ValueError,"DENIED"):
            receiver.open(old)
        obj = message(ctx)
        self.assertEqual(receiver.open(seal(obj,new_b,public(new_p),"enc-2")),obj)


if __name__ == "__main__":
    unittest.main()
