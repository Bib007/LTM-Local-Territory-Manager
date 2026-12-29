"""Normal E69 storage under the owned D21 guard; no fixture transport."""
from hashlib import sha256
from time import monotonic
from uuid import uuid4

from . import content_profile as profile
from .access_policy import AccessPolicy, Session, require
from .account_administration import AccountAdministration
from .content_transport import ProtectedResult, VerifiedEnvelope
from .contract_version import V1
from .haos_congregation_views import _live_congregation_subject
from .haos_deployment import BETA_ORIGIN, isolated_owned_login_image
from .haos_targeted_intake import _CongregationIntake
from .sync_directory import _GroupAuthority


PROPOSE = "groups.publisher.propose"
RECEIPT = "groups.publisher.receipt"
_FIELDS = ("actor_account_id", "auth_revision", "group_id", "group_revision", "name", "reason")
_COLUMNS = "proposal_id,request_id,operation_id,payload_sha256," + ",".join(_FIELDS)
_DESKTOP_STATES = frozenset({"stored_in_desktop", "processed_in_desktop", "rejected_in_desktop"})


def proposal_body(raw):
    value = profile.loads(raw)
    require(type(value) is dict and value.keys() == {"name", "reason", "idempotency_key"}
            and profile.canonical(value) == raw)
    profile.uuid(value["idempotency_key"], random=True)
    return {key: value[key] for key in ("name", "reason")}


def receipt_body(raw):
    value = profile.loads(raw)
    require(type(value) is dict and profile.canonical(value) == raw)
    if value.keys() == {"latest"}:
        require(value["latest"] is True)
        return None
    require(value.keys() == {"proposal_id"})
    return profile.uuid(value["proposal_id"], random=True)


def run_publisher_proposal(*, inbox, connection, source, session, evidence, read_live_scope,
                           read_live_authorization, deadline, check_committed_intent=None,
                           read_desktop_receipt=None, retry_only=False):
    """Queue an already-committed B62 intent, or read the current actor's receipt.

    The caller must obtain the verified intent from the normal B62 journal,
    not from the untrusted envelope alone. The receipt reader is private;
    it must verify the observation against authenticated Desktop durable
    storage and return exactly the correlated proposal identity, or None.
    """
    require(type(inbox) is _CongregationIntake and not isolated_owned_login_image()
            and connection is not None and type(deadline) in (float, int) and monotonic() < deadline
            and type(session) is Session and session.kind == "authenticated"
            and type(evidence) is VerifiedEnvelope and evidence.operation in (PROPOSE, RECEIPT)
            and evidence.contract_version == V1 and evidence.origin == BETA_ORIGIN
            and type(evidence.body) is bytes and 0 < len(evidence.body) <= 4096
            and sha256(evidence.body).hexdigest() == evidence.payload_sha256
            and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                == (session.installation_id, session.epoch_id, session.auth_revision)
            and type(retry_only) is bool
            and callable(getattr(source, "verify_group_projection", None)))
    submission = evidence.operation == PROPOSE
    payload = (proposal_body if submission else receipt_body)(evidence.body)
    require(callable(check_committed_intent) if submission else callable(read_desktop_receipt))
    scope, auth, check_live = _live_congregation_subject(inbox, source, session, evidence,
                read_live_scope, read_live_authorization, deadline, group_required=True)
    require(scope.group_id is not None)
    if submission:
        for identity in (evidence.request_id, evidence.operation_id):
            profile.uuid(identity, random=True)

    def verify():
        until = check_live()
        if submission:
            require(check_committed_intent(session, evidence) is True)
        return min(until, check_live())

    def work(*, write):
        verify()
        operation = "publisher_proposal_write" if write else "publisher_proposal_read"
        require(inbox._normal_congregation_view.get() is None)
        token = inbox._normal_congregation_view.set((operation, source))
        try:
            with inbox._guarded_transaction(connection=connection, source=source, write=write) as (db, checks):
                require(db.execute("PRAGMA user_version").fetchone()[0] >= 25)
                accounts = AccountAdministration(db, freshness_for=inbox._domain_account_freshness(
                    db, source, operation))
                local = accounts.state(scope.account_id)
                require(local is not None and local.enabled is True and local.local_deny is False
                        and (local.publisher_id, local.group_id, local.role)
                            == (scope.publisher_id, scope.group_id, auth.role))
                actor = Session(scope.account_id, scope.publisher_id, scope.installation_id,
                                scope.epoch_id, local.revision, "authenticated")
                authority = _GroupAuthority(inbox._api(db, accounts, source))
                policy = AccessPolicy(db, authority, clock=inbox.clock)

                def candidate():
                    authority.proofs.clear()
                    # Even a status query requires the same current own-group authority.
                    checked, instance, proofs = policy._publisher_proposal(
                        actor, payload if submission else {"name": "Status", "reason": "Status"})
                    require(instance["epoch_id"] == scope.epoch_id)
                    return checked, min(p.expires_at for p in (*proofs, *authority.proofs))

                current, policy_until = candidate()
                epoch = scope.epoch_id
                if submission:
                    query = ("SELECT " + _COLUMNS + " FROM e69_publisher_proposals "
                             "WHERE epoch_id=? AND (request_id=? OR operation_id=?)")
                    args = epoch, evidence.request_id, evidence.operation_id
                    identity = (*args[1:], evidence.payload_sha256, *(current[field] for field in _FIELDS))
                    matches = db.execute(query, args).fetchall()
                    if not matches:
                        require(write and not retry_only and db.execute(
                            "SELECT count(*) FROM e69_publisher_proposals").fetchone()[0] < 512)
                        pid = str(uuid4())
                        db.execute("INSERT INTO e69_publisher_proposals (epoch_id," + _COLUMNS
                                   + ") VALUES (?,?,?,?,?,?,?,?,?,?,?)", (epoch, pid, *identity))
                    else:
                        require(len(matches) == 1 and tuple(matches[0][1:]) == identity)
                        pid = matches[0][0]
                    result = {"proposal_id": pid, "status": "pending_desktop"}
                    expected = [(pid, *identity)]
                else:
                    where = (" FROM e69_publisher_proposals WHERE epoch_id=? AND actor_account_id=? "
                             "AND auth_revision=? AND group_id=? AND group_revision=?")
                    args = (epoch, *(current[field] for field in _FIELDS[:4]))
                    if payload is None:
                        query = "SELECT " + _COLUMNS + where + " ORDER BY rowid DESC LIMIT 1"
                    else:
                        query = "SELECT " + _COLUMNS + where + " AND proposal_id=?"
                        args += (payload,)
                    expected = db.execute(query, args).fetchall()
                    require(len(expected) <= 1 and (expected or payload is None))
                    result = {"proposal_id": None, "status": "no_proposal"}
                    if expected:
                        pid = expected[0][0]
                        proposal = dict(zip(("proposal_id","request_id","operation_id","payload_sha256",*_FIELDS),
                                            expected[0]))
                        proposal["epoch_id"] = epoch
                        observation = read_desktop_receipt(proposal)
                        status = "pending_desktop"
                        if observation is not None:
                            require(type(observation) is dict and observation.keys() == {
                                "proposal_id", "payload_sha256", "status"}
                                and observation["proposal_id"] == pid
                                and observation["payload_sha256"] == proposal["payload_sha256"]
                                and observation["status"] in _DESKTOP_STATES)
                            status = observation["status"]
                        result = {"proposal_id": pid, "status": status}

                def same():
                    checked, current_until = candidate()
                    require(checked == current and accounts.state(scope.account_id) == local
                            and list(map(tuple, db.execute(query, args).fetchall()))
                                == list(map(tuple, expected)))
                    return min(policy_until, current_until, verify())

                cutoff = same()
                checks.append(same)
            return result, cutoff
        finally:
            inbox._normal_congregation_view.reset(token)

    # A retry checks the first durable record and never opens a writer.
    result, cutoff = work(write=submission and not retry_only)

    def final():
        current, current_cutoff = work(write=False)
        require(current == result)
        return min(cutoff, current_cutoff)

    return ProtectedResult(result, final)


def _proposal_admission(login, *, preflight, apply_committed, operation=PROPOSE, decode=proposal_body):
    """Build the normal B62 adapter after the reviewed V2 provider is available.

    preflight must return the original UTC bound from checked D66 own-group
    authority. apply_committed receives the fresh B11 actor, exact envelope
    and a verifier valid only in the post-commit B11 transaction. This
    adapter deliberately does not install routes or peer providers.
    """
    from datetime import datetime, timezone

    from .content_transport import Route
    from .haos_login import _VersionedLogin
    from .haos_ib_anchor import IB_MUTATIONS
    from .paired_beta_intent import PairedBetaIntentAdmission
    from .session_security import Request

    require(type(login) is _VersionedLogin and not login._fictional_session
            and operation in ({PROPOSE}|IB_MUTATIONS) and callable(decode)
            and not isolated_owned_login_image() and callable(preflight)
            and callable(apply_committed))

    class NormalProposalAdmission(PairedBetaIntentAdmission):
        def __init__(self):
            self._db, self._clock, self._origin = login._db, login._checked_utc, login._origin
            self._transport = login

        def _candidate(self, session, evidence):
            require(self._db.in_transaction and type(evidence) is VerifiedEnvelope
                    and type(session) is Session and evidence.operation == operation
                    and evidence.origin == self._origin and evidence.contract_version == V1
                    and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                        == (session.installation_id, session.epoch_id, session.auth_revision)
                    and evidence.issued_at <= self._clock().timestamp() < evidence.expires_at
                    and sha256(evidence.body).hexdigest() == evidence.payload_sha256)
            decode(evidence.body)
            expires = preflight(session, evidence)
            require(type(expires) is datetime and expires.tzinfo is timezone.utc and self._clock() < expires)
            return profile.loads(evidence.body)["idempotency_key"], min(
                expires, datetime.fromtimestamp(evidence.expires_at, timezone.utc))

        def routes(self):
            def validate(raw):
                decode(raw)
                return True

            return {operation: Route(validate, lambda _p,s,e: self.stage(s,e),
                                   lambda _p,s,e: self.stage(s,e,retry=True))}

        def execute(self, request):
            from .paired_beta_intent import _TABLE

            require(not self._db.in_transaction and type(request) is Request
                    and request.origin == self._origin)
            evidence = request.evidence
            b11 = login._b11
            with b11._transaction(None, request.origin, request.token) as now:
                _, ctx, _ = b11._load(request, now, ("authenticated",))
                _, actor, _ = b11._policy(ctx)
                binding = login._binding(ctx.session_id)
                idem, current = self._candidate(actor, evidence)
                require(binding.confirmed == 1 and login._verify_client(
                    ctx, evidence.operation, evidence.body, evidence))
                stored = self._db.execute(f"SELECT * FROM {_TABLE} WHERE operation_id=?",
                                           (evidence.operation_id,)).fetchone()
                require(stored is not None and stored[:-2] == (evidence.operation_id,evidence.request_id,
                        idem,evidence.session_id,actor.account_id,evidence.operation,evidence.body,
                        evidence.payload_sha256,evidence.expires_at) and stored[-1] is not None)
                original = min(current, datetime.fromtimestamp(stored[-2],timezone.utc))
                active = True

                def checked(session, offered):
                    require(active and session == actor and offered is evidence)
                    _, _, fresh = b11._policy(ctx)
                    b11._recheck(request, ("authenticated",), ctx, deadlines=(fresh,), caps=(stored[-1],))
                    require(login._binding(ctx.session_id) == binding and self._clock() < original
                            and self._db.execute(f"SELECT * FROM {_TABLE} WHERE operation_id=?",
                                                (evidence.operation_id,)).fetchone() == stored)
                    return True

                try:
                    result = apply_committed(actor, evidence, checked)
                    require(type(result) is ProtectedResult
                            and self._clock() < min(original, result.final_check()))
                    checked(actor, evidence)
                    return result.result
                finally:
                    active = False

    # Extend the same B62 TEMP ledger, whose rows are operation-bound. No
    # collisions across operations are accepted by its exact replay checks.
    existing = getattr(login, "_paired_beta_intent", None)
    if existing is None:
        admission = NormalProposalAdmission()
        admission._prepare()
        return admission
    require(existing._transport is login)
    return NormalProposalAdmission()


class HAOSNormalProposalRoutes:
    """Normal proposal admission, an exact post-B62 commit, and owner's status."""

    def __init__(self, owner):
        from datetime import datetime, timezone

        from .haos_login import _VersionedLogin
        from .content_transport import Route

        require(type(owner) is _VersionedLogin and owner._directory_statistics is not None
                and not owner._fictional_session and not isolated_owned_login_image())
        self.owner = owner

        def preflight(session,evidence):
            _,_,_,cutoff = self.context(session,evidence)
            name = proposal_body(evidence.body)["name"]
            require(name.startswith("TEST-") and name.strip() == name)
            return min(cutoff,datetime.fromtimestamp(evidence.expires_at,timezone.utc))

        def apply(session,evidence,check_committed):
            journal,group,recheck,cutoff = self.context(session,evidence)
            scope = recheck()
            data = proposal_body(evidence.body)
            # RFC 4122 UUIDv4 identifiers are required by the existing proposal
            # surface. The request UUID already meets that contract and is
            # durably reserved by B62 before becoming the proposal identity.
            proposal = {"epoch_id":scope.epoch_id,"proposal_id":evidence.request_id,
                        "request_id":evidence.request_id,"operation_id":evidence.operation_id,
                        "payload_sha256":evidence.payload_sha256,"actor_account_id":scope.account_id,
                        "auth_revision":scope.revision,"group_id":scope.group_id,
                        "group_revision":group["group_revision"],**data}
            raw = profile.canonical(proposal)

            def committed(value):
                return value == raw and check_committed(session,evidence)

            receipt = journal.commit_proposal(raw,read_current_scope=recheck,verify_committed_intent=committed)

            def final():
                require(committed(raw) and journal.observe_proposal(receipt["proposal_id"],
                        read_current_scope=recheck) == receipt)
                return cutoff

            return ProtectedResult(receipt,final)

        self.admission = _proposal_admission(owner,preflight=preflight,apply_committed=apply)
        self.routes = self.admission.routes()

        def validate_status(raw):
            receipt_body(raw)
            return True

        def read_status(policy,session,evidence):
            journal,_,recheck,cutoff = self.context(session,evidence)
            proposal = receipt_body(evidence.body)
            state = journal.observe_proposal(proposal,read_current_scope=recheck)

            def final():
                require(journal.observe_proposal(proposal,read_current_scope=recheck) == state)
                return cutoff

            return ProtectedResult(state,final)

        self.routes[RECEIPT] = Route(validate_status,read_status,read_status)

    def context(self,session,evidence):
        from dataclasses import replace
        from datetime import datetime, timezone
        from .access_policy import GROUP_ROLES
        from .account_administration import AccountAdministration
        from .haos_directory_portal import PortalDirectoryProjectionJournal, _read_witnessed_view
        from .haos_pair_setup import PORTAL
        from .haos_version_gate import HAOSVersionGate

        owner = self.owner
        scope,_,expires,_ = owner._require_live_scope()
        cutoff = min(expires,datetime.fromtimestamp(evidence.expires_at,timezone.utc))
        require(type(session) is Session and session.kind == "authenticated" and scope.role in GROUP_ROLES
                and (scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,scope.revision)
                    == (session.account_id,session.publisher_id,session.installation_id,
                        session.epoch_id,session.auth_revision))
        binding = replace(scope.binding,contract_version="2.0.0").checked()

        def read_current():
            now = owner._checked_utc()
            current = owner._require_live_scope()[0]
            state = AccountAdministration(owner._db).state(scope.account_id)
            require(now < cutoff and current == scope and state is not None and state.enabled is True
                    and state.local_deny is False and (state.account_id,state.publisher_id,
                    state.group_id,state.revision,state.role) == (scope.account_id,scope.publisher_id,
                    scope.group_id,scope.revision,scope.role))
            return current

        group,desktop = _read_witnessed_view("group.status.project",scope.group_id,scope,
            recheck=read_current,deadline=owner._deadline,_with_desktop=True)
        gate = HAOSVersionGate.load(PORTAL,role="portal",channel="directory")

        def authorize():
            require(read_current() == scope)
            return binding

        journal = PortalDirectoryProjectionJournal(gate=gate,binding=binding,read_desktop=lambda:desktop,
                                                   authorize=authorize,deadline=owner._deadline)
        return journal,group,read_current,cutoff

    def execute(self,request):
        require(self.owner._normal_proposals is self)
        return self.admission.execute(request)
