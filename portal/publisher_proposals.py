"""E69 queue for fictional Portal fixtures.

No browser route, live transport, account creation or Desktop review hook.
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

    def enqueue(self, policy, session, data, *, request_id, operation_id, final_checks):
        self._require_context(policy)
        require(type(final_checks) is list)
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
