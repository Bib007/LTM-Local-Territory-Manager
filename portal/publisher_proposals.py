"""E69 queue for fictional Portal fixtures.

No live transport, account creation or Desktop review hook.
A paired/restore-guarded DB stays closed until the queue is covered by the
approved sync and restore evidence.
"""
from hashlib import sha256
from uuid import uuid4

from . import content_profile as profile
from .access_policy import AccessPolicy, require
from .domain_guard import marked


class SyntheticPublisherProposalQueue:
    def __init__(self, db, *, synthetic_enabled=False):
        require(type(synthetic_enabled) is bool)
        self._db = db
        self._enabled = synthetic_enabled

    def _require_context(self, policy):
        require(self._enabled and self._db.in_transaction and not marked(self._db)
                and type(policy) is AccessPolicy and policy._db is self._db)

    def enqueue(self, policy, session, data, *, request_id, operation_id, final_checks, retry_only=False):
        self._require_context(policy)
        require(type(final_checks) is list and type(retry_only) is bool)
        profile.uuid(request_id, random=True)
        profile.uuid(operation_id, random=True)
        candidate, instance, proofs = policy._publisher_proposal(session, data)
        digest = sha256(profile.canonical(data)).hexdigest()
        epoch = instance["epoch_id"]
        # Exact retries retain the first receipt. Changing either identity,
        # payload, authorization revision or ownership fails closed.
        identity = (request_id,operation_id,digest,candidate["actor_account_id"],
                    candidate["auth_revision"],candidate["group_id"],candidate["group_revision"],
                    candidate["name"],candidate["reason"])
        query = """SELECT proposal_id,request_id,operation_id,payload_sha256,actor_account_id,
            auth_revision,group_id,group_revision,name,reason FROM e69_publisher_proposals
            WHERE epoch_id=? AND (request_id=? OR operation_id=?)"""
        args = epoch,request_id,operation_id
        existing = self._db.execute(query,args).fetchall()
        if existing:
            require(len(existing)==1 and existing[0][1:]==identity)
            proposal_id=existing[0][0]
        else:
            require(not retry_only)
            require(self._db.execute("SELECT COUNT(*) FROM e69_publisher_proposals").fetchone()[0]<512)
            proposal_id=str(uuid4())
            self._db.execute("""INSERT INTO e69_publisher_proposals
                (proposal_id,epoch_id,request_id,operation_id,payload_sha256,actor_account_id,
                 auth_revision,group_id,group_revision,name,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (proposal_id,epoch,*identity))
        deadline = min(proof.expires_at for proof in proofs)

        # The composer must retain this until response sealing and commit.
        # Revalidation cannot extend the original authority proof's deadline.
        def check():
            self._require_context(policy)
            current, current_instance, _ = policy._publisher_proposal(session,data)
            require(current==candidate and current_instance==instance and policy._clock()<deadline
                    and self._db.execute(query,args).fetchall()==[(proposal_id,*identity)])
            return deadline

        check()
        final_checks.append(check)
        return {"proposal_id":proposal_id,"status":"pending_desktop"}

    def wire_route(self):
        """Return the single closed B62 route for explicit fixture composition."""
        from .content_transport import ProtectedResult, Route, VerifiedEnvelope

        require(self._enabled)

        def body(raw):
            values = profile.loads(raw)
            require(type(values) is dict and values.keys()=={"name","reason","idempotency_key"})
            require(profile.canonical(values)==raw)
            profile.uuid(values["idempotency_key"],random=True)
            return {"name":values["name"],"reason":values["reason"]}

        def validate(raw):
            body(raw)
            return True

        def handle(policy,session,evidence,*,retry_only):
            require(type(evidence) is VerifiedEnvelope and evidence.operation=="groups.publisher.propose"
                    and evidence.epoch_id==session.epoch_id and evidence.auth_revision==session.auth_revision)
            checks=[]
            receipt=self.enqueue(policy,session,body(evidence.body),request_id=evidence.request_id,
                                 operation_id=evidence.operation_id,final_checks=checks,retry_only=retry_only)
            require(len(checks)==1)
            return ProtectedResult(receipt,checks[0])

        return Route(validate,lambda p,s,e:handle(p,s,e,retry_only=False),
                     lambda p,s,e:handle(p,s,e,retry_only=True))
