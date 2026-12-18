"""Signed/encrypted E69 submission in an explicitly enabled fictional fixture."""
from datetime import timedelta
import unittest
from uuid import uuid4

from portal.access_policy import Freshness, Projection
from portal.publisher_proposals import SyntheticPublisherProposalQueue
from test_portal_content_encryption import Client, Fixture

OP = "groups.publisher.propose"
NAME = "E69 fictional person"


class ProposalFixture(Fixture):
    def __init__(self, *, role="group_assistant", enabled=True):
        self.role, self.enabled = role, enabled
        super().__init__()

    def change(self, action, previous, rev, **kw):
        if action=="snapshot" and previous==rev==1:
            kw["role"]=self.role
        return super().change(action,previous,rev,**kw)

    def authority(self):
        accounts=super().authority()
        def group(group_id):
            if group_id!=self.g:
                return None
            fresh=Freshness(self.i,self.e,self.clock()-timedelta(seconds=1),self.fresh,True)
            return Projection(dict(projection_version="1.0.0",group_revision=1,group_id=self.g,
                                   as_of=self.clock().date().isoformat(),overdue_days=31),1,fresh,True)
        accounts.group=group
        return accounts

    def publisher_proposals(self):
        return SyntheticPublisherProposalQueue(self.db,synthetic_enabled=True) if self.enabled else None


class ProposalTransportTests(unittest.TestCase):
    def client(self, **kw):
        fixture=ProposalFixture(**kw)
        self.addCleanup(fixture.close)
        return fixture, Client(fixture).login()

    def body(self):
        return {"name":NAME,"reason":"Short fictional rationale","idempotency_key":str(uuid4())}

    def denied(self, out):
        self.assertTrue(out is None or out.get("status")=="rejected")

    def test_encrypted_exact_retry_rejects_scope_injection_and_no_creation(self):
        f,client=self.client()
        body=self.body()
        before=(f.count("publishers"),f.count("accounts"))
        msg=client.prepare(OP,body)
        wire=client.wire(msg)
        self.assertTrue(wire.encrypted)
        self.assertNotIn(NAME,wire.body)
        receipt=client.open(wire,msg)
        self.assertEqual(receipt["status"],"pending_desktop",receipt)
        self.assertEqual(set(receipt),{"status","proposal_id"})
        ids={k:msg[k] for k in ("request_id","operation_id")}
        self.assertEqual(client.send(OP,body,**ids),receipt)
        self.denied(client.send(OP,dict(body,reason="Different"),**ids))
        self.denied(client.send(OP,dict(self.body(),group_id=str(uuid4()))))
        self.assertEqual(f.count("e69_publisher_proposals"),1)
        self.assertEqual((f.count("publishers"),f.count("accounts")),before)
        f.db.execute("DELETE FROM e69_publisher_proposals")
        self.denied(client.send(OP,body,**ids))
        self.assertEqual(f.count("e69_publisher_proposals"),0)

    def test_name_must_fit_desktop_without_truncation(self):
        f,client=self.client()
        self.denied(client.send(OP,dict(self.body(),name="ø"*101)))
        self.assertEqual(f.count("e69_publisher_proposals"),0)
        receipt=client.send(OP,dict(self.body(),name="ø"*100))
        self.assertEqual(receipt["status"],"pending_desktop")
        self.assertEqual(f.db.execute("SELECT name FROM e69_publisher_proposals").fetchone()[0],"ø"*100)

    def test_off_and_non_group_roles_cannot_submit(self):
        for restriction in ({"enabled":False},{"role":"publisher"},{"role":"administrator"}):
            with self.subTest(restriction=restriction):
                f,client=self.client(**restriction)
                self.denied(client.send(OP,self.body()))
                self.assertEqual(f.count("e69_publisher_proposals"),0)
