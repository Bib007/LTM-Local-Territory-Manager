"""Opt-in normal browser lease for minimal summaries of acknowledged common offers.

A V1 member can read the common summary without having a V2 sponsorship
row, but claiming or reading material requires existing V2 custody.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from hashlib import sha256
from time import monotonic
from types import SimpleNamespace

from .access_policy import AccessPolicy, Session, emergency_stopped, require
from .assignment_inbox import _digest
from .card_assignments import _pack
from .content_transport import ProtectedResult, VerifiedEnvelope
from .contract_version import V1
from .haos_card_activation import _authorize_portal
from .haos_card_journal import _negotiate_portal_card_journal, _open_portal_card_snapshot
from .haos_card_provision import read_card_slot
from .haos_congregation_intake import CongregationCardSource, _check_preserved_predecessor, _stored_offer
from .haos_deployment import BETA_ORIGIN
from .storage import require_open_d21_recipient
from .congregation_card_delivery import CongregationCardDelivery
from .haos_reviewed_browser_read import _ReviewedBrowserRead
from .haos_targeted_intake import _CongregationIntake
from .reservations import Reservations


def _member_revision(db, scope):
    require(db.in_transaction and not emergency_stopped(db))
    require_open_d21_recipient(db,scope.account_id,scope.epoch_id)
    rows = db.execute("""SELECT a.account_id,a.publisher_id,a.enabled,m.role,m.group_id,m.state,
        m.local_deny,p.group_id,a.auth_revision FROM accounts a
        LEFT JOIN account_authorization m USING(account_id)
        LEFT JOIN publishers p ON p.publisher_id=a.publisher_id
        WHERE a.account_id=? OR a.publisher_id=?""",(scope.account_id,scope.publisher_id)).fetchall()
    if not rows:
        return None
    require(len(rows) == 1 and rows[0][:8] == (scope.account_id,scope.publisher_id,1,scope.role,
                                              scope.group_id,"active",0,scope.group_id)
            and type(rows[0][8]) is int and rows[0][8] > 0)
    return rows[0][8]


def _member_summary(db, source, scope, operation):
    require(db.in_transaction and type(source) is CongregationCardSource and source.acknowledged
            and source.scope == scope and not emergency_stopped(db))
    audience = source.audience.match_current_scope(scope,card_pair=source.binding)
    # An absent V2 row is accepted for summaries only. Claim requires
    # a real, active card-journal member, independently rechecked below.
    _member_revision(db,scope)
    require(_stored_offer(db,audience) == (sha256(source.offer).hexdigest(),))
    batch = source.batch
    _check_preserved_predecessor(db,source)
    first,last = batch.get("from_sequence",2),batch.get("to_sequence",4)
    commit = source.snapshot.get("common_delivery_commit",source.snapshot["directory_delivery_commit"])
    require(db.execute("""SELECT batch_sha256,commit_id FROM d21_batches
        WHERE first_sequence=? AND last_sequence=?""",(first,last)).fetchone() == (_digest(batch),commit))
    for event in batch["events"]:
        require(db.execute("""SELECT event_id,envelope_sha256,commit_id FROM d21_inbox
            WHERE sequence=?""",(event["stream_sequence"],)).fetchone() ==
            (event["event_id"],_digest(event),commit))
    for seq,commit_id in enumerate(source.snapshot.get("common_member_commits",()),start=last+1):
        member = source.snapshot["events"][seq-1]
        require(db.execute("""SELECT event_id,envelope_sha256,commit_id FROM d21_inbox
            WHERE sequence=?""",(seq,)).fetchone() == (member["event_id"],_digest(member),commit_id))
    cid,gen = audience.card_id,audience.generation
    for table in ("c64_reservation_recipients","c64_shared_groups"):
        require(db.execute(f"SELECT 1 FROM {table} WHERE card_id=? AND generation=?",(cid,gen)).fetchone() is None)
    if operation == "cards.mine":
        # Deliberately never mask an existing loan in the narrow rehearsal.
        require(db.execute("""SELECT 1 FROM assignments
                              WHERE account_id=? AND closed_at IS NULL LIMIT 1""",(scope.account_id,)).fetchone() is None
                and db.execute("""SELECT 1 FROM c64_loans WHERE account_id=? AND active=1 LIMIT 1""",
                               (scope.account_id,)).fetchone() is None)
        return {"assignments":[]}
    require(operation == "cards.available")
    reservation = db.execute("""SELECT handover_id,card_revision,projection_revision,state
        FROM c64_reservations WHERE card_id=? AND generation=?""",(cid,gen)).fetchone()
    require(reservation is not None and reservation[:3] ==
            (audience.handover_id,audience.card_revision,audience.projection_revision))
    if reservation[3] != "digital_ready":
        return {"cards":[]}
    require(db.execute("SELECT 1 FROM assignments WHERE card_id=? AND closed_at IS NULL",(cid,)).fetchone() is None
            and db.execute("SELECT 1 FROM c64_loans WHERE card_id=? AND active=1",(cid,)).fetchone() is None)
    data = batch["events"][1]["payload"]
    minimal = {k:v for k,v in data.items() if k not in ("card","ib_count","ib_entries")}
    minimal["card"] = {"base":data["card"]["base"]}
    require(db.execute("""SELECT projection_revision,scope,active,generation_high_water,payload,grant_payload
        FROM c16_projections WHERE card_id=?""",(cid,)).fetchone() ==
        (audience.projection_revision,"digital_reservation",1,gen,_pack(minimal),_pack(batch["events"][2]["payload"])))
    stored = db.execute("""SELECT projection_revision,card_revision,payload_sha256,detail
        FROM c17_material WHERE card_id=?""",(cid,)).fetchone()
    require(stored == (audience.projection_revision,audience.card_revision,_digest(data),_pack(data["card"])))
    return {"cards":[dict(AccessPolicy._base(minimal),generation=gen,
                          card_revision=audience.card_revision,projection_revision=audience.projection_revision)]}



def _common_member_origin(db,source,scope,revision):
    """Match the actor's original enrollment to the independently witnessed card history."""
    from .card_assignments import _time
    from datetime import timedelta
    from .haos_card_scope import CardAccountTarget
    from .haos_version_gate import VersionPointer

    require(type(scope.desktop_pointer) is VersionPointer and scope.desktop_pointer.role == "desktop")
    scope.desktop_pointer.request_value()
    CardAccountTarget(*source.binding.identity()[:3],scope.account_id,scope.publisher_id,
                      scope.group_id).match_current_scope(scope,card_pair=source.binding)
    events = [event for event in source.snapshot["events"] if event["event_type"] == "authorization.snapshot"
              and event["payload"]["account_id"] == scope.account_id]
    require(len(events) == 1)
    event, = events
    data = event["payload"]
    seq = event["stream_sequence"]
    first_member=source.batch["to_sequence"]+1
    original=1<=seq<=source.sponsor_sequence
    require((event["installation_id"],event["peer_id"],event["security_epoch_id"],event["contract_version"],
             event["stream_id"]) == (*source.binding.identity(),source.desktop_stream)
            and (data["publisher_id"],data["group_id"],data["role"],data["auth_revision"],data["enabled"])
                == (scope.publisher_id,scope.group_id,scope.role,revision,True)
            and (original or first_member <= seq <= source.history_watermark))
    receipt = _CongregationIntake._desktop_receipt(db,seq)
    require(receipt is not None and receipt[:2] == (event["event_id"],_digest(event))
            and (original or receipt[2] == source.snapshot["common_member_commits"][seq-first_member]))
    expected = (revision,event["event_id"],data["issued_at"],data["expires_at"])
    require(db.execute("""SELECT revision,event_id,issued_at,expires_at FROM d66_authorization_windows
        WHERE account_id=?""",(scope.account_id,)).fetchone() == expected)
    issued,expiry = _time(data["issued_at"]),_time(data["expires_at"])
    require(issued <= datetime.now(timezone.utc) and timedelta(0) < expiry-issued <= timedelta(seconds=60))
    return event

class _CongregationClaimInbox(_CongregationIntake):
    """Reuse the guarded C64 claim and own-loan indexing, never a parallel ledger."""
    def __init__(self, *, marker, **kwargs):
        self._marker = marker
        self._member = ContextVar("ltm_common_browser_member",default=None)
        self._claim_evidence = ContextVar("ltm_common_claim_evidence",default=None)
        super().__init__(marker=marker,trusted_recipient=lambda *_:None,**kwargs)

    def receive(self,*args,**kwargs):
        require(False)

    def publisher_card_action(self, operation, *, connection, source, session, evidence, recheck):
        from .assignment_inbox import _GuardedDomainAction

        require(operation in ("claim","mine") and self._member.get() is None
                and type(source) is CongregationCardSource and source.acknowledged
                and source._registry is self.registry
                and (source.binding,source.credential_id) == (self.binding,self.credential_id)
                and callable(recheck) and connection is not None)
        scope = source.scope
        require(type(session) is Session and session.kind == "authenticated"
                and (session.account_id,session.publisher_id,session.installation_id,session.epoch_id)
                    == (scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id))
        token = self._member.set((source,session,recheck,connection,operation))
        evidence_token = self._claim_evidence.set(evidence if operation=="claim" else None)
        try:
            recheck()
            with self._guarded_transaction(connection=connection,source=source,write=operation=="claim") as (db,checks):
                def checked_member():
                    self._check_member(db,source,session)
                    _common_member_origin(db,source,scope,session.auth_revision)
                    return min(recheck(),source.check())

                checked_member()
                action = _GuardedDomainAction(db,self,source,operation)
                try:
                    action.execute(session,evidence=evidence)
                    require(action._checks is not None)
                    checks.extend((*action._checks,checked_member))
                finally:
                    action._db = action._source = action._inbox = action._checks = None
            action._published = True
            recheck()
            return action.published()
        finally:
            self._claim_evidence.reset(evidence_token)
            self._member.reset(token)

    def _before_guarded_domain_write(self, db, source):
        """Reject a stale second borrower before opening a witnessed write."""
        from .paired_beta_local_action import PairedBetaLocalAction

        scoped,session,recheck,_,operation = self._member.get()
        evidence = self._claim_evidence.get()
        require(source is scoped and operation=="claim" and type(evidence) is PairedBetaLocalAction)
        fields = Reservations._claim_body(evidence.body)
        active = source.audience
        require(tuple(fields[k] for k in ("card_id","generation","card_revision","projection_revision")) ==
                (active.card_id,active.generation,active.card_revision,active.projection_revision))
        recheck()
        row = db.execute("""SELECT state FROM c64_reservations
            WHERE card_id=? AND generation=? AND handover_id=? AND card_revision=? AND projection_revision=?""",
            (active.card_id,active.generation,active.handover_id,active.card_revision,active.projection_revision)).fetchone()
        if row == ("digital_ready",):
            return
        # The winning account can still repeat its exact original request.
        # The ordinary locked C64 claim will check all receipt and loan details.
        require(row==("digital_issued",) and db.execute("""SELECT 1 FROM c64_receipts
            WHERE account_id=? AND epoch_id=? AND request_id=? AND operation_id=?
              AND idempotency_key=? AND payload_sha256=?""",
            (session.account_id,session.epoch_id,evidence.request_id,evidence.operation_id,
             fields["idempotency_key"],evidence.payload_sha256)).fetchone()==(1,))

    def _check_member(self,db,source,session):
        require(_member_revision(db,source.scope) == session.auth_revision)
        # Reuses the independently acknowledged offer proof, including after
        # a claim when the listed card is no longer available.
        _member_summary(db,source,source.scope,"cards.available")
        return source.audience_under_witness(self._marker)

    def _domain_account_freshness(self, db, source, operation):
        from .sync_directory import account_freshness

        scoped,session,recheck,_,intended = self._member.get()
        require(source is scoped and intended == operation)
        scope = source.scope

        require(db.execute("""SELECT revision FROM d66_authorization_windows
            WHERE account_id=?""",(scope.account_id,)).fetchone() == (session.auth_revision,))

        def current(state,installation,epoch):
            recheck()
            if ((installation,epoch,state.account_id,state.publisher_id,state.group_id,state.role,state.revision)
                    != (scope.installation_id,scope.epoch_id,scope.account_id,scope.publisher_id,
                        scope.group_id,scope.role,session.auth_revision)
                    or not state.enabled or state.local_deny):
                return None
            return source.freshness

        # The original D66 lease remains immutable. Only the live, paired reader
        # can attest a fresh operation for the exact previously enrolled actor.
        # The guard verifies the committed enrollment, not only its revision.
        if getattr(source,"_common_live_binding",None) is None:
            return account_freshness(db,SimpleNamespace(account_freshness=current),self.clock)

        def freshly_witnessed(state,installation,epoch):
            source._common_live_binding()
            self._check_member(db,source,session)
            _common_member_origin(db,source,scope,session.auth_revision)
            return current(state,installation,epoch)

        return freshly_witnessed

    def _api(self,db,accounts,source,*,material=False):
        scoped,session,_,_,_ = self._member.get()
        require(source is scoped)

        def grant_for(*key):
            grant = self._check_member(db,source,session)
            require(key == (grant.card_id,grant.generation,grant.handover_id,
                            grant.card_revision,grant.projection_revision))
            return grant

        return CongregationCardDelivery(db,accounts,authority=source,stream_id=self.portal_stream,
                                        clock=self.clock,congregation_grant_for=grant_for)


class _CongregationBrowserRead:
    _return_ready = False

    def __init__(self, *, scope, read_scope, read, deadline, inbox=None, source=None,
                 target=None, connection=None):
        self._scope,self._read_scope,self._read,self._deadline = scope,read_scope,read,deadline
        self._inbox,self._source,self._target,self._connection = inbox,source,target,connection
        self._initial = scope
        self._front = source.batch["events"][1]["payload"]["card"] if source is not None else None
        self._return_ready = self._claim_ready = False
        self._retained_cycle_hint = None

    @property
    def can_claim(self):
        return type(self._inbox) is _CongregationClaimInbox and self._target.authorization_revision is not None

    def _checked_scope(self):
        require(monotonic() < self._deadline and self._read_scope() == self._scope)

    def _publication_check(self):
        self._checked_scope()

    def _authorize_browser(self,session,evidence,*,operations):
        scope = self._scope
        require(type(session) is Session and session.kind == "authenticated"
                and (session.account_id,session.publisher_id,session.installation_id,
                     session.epoch_id,session.auth_revision)
                    == (scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,scope.revision)
                and type(evidence) is VerifiedEnvelope and evidence.contract_version == V1
                and (evidence.installation_id,evidence.epoch_id,evidence.auth_revision)
                    == (session.installation_id,session.epoch_id,session.auth_revision)
                and evidence.origin == BETA_ORIGIN and evidence.operation in operations
                and evidence.payload_sha256 == sha256(evidence.body).hexdigest())
        cutoff = datetime.fromtimestamp(evidence.expires_at,timezone.utc)

        def recheck():
            self._checked_scope()
            expires = min(cutoff,self._source.check()) if self._source is not None else cutoff
            require(datetime.now(timezone.utc) < expires)
            return expires

        paired = (Session(session.account_id,session.publisher_id,session.installation_id,session.epoch_id,
                         self._target.authorization_revision,"authenticated") if self.can_claim else None)
        recheck()
        return paired,recheck

    def _claim_or_return(self, session, evidence):
        require(self.can_claim)
        paired,check = self._authorize_browser(session,evidence,operations=("cards.claim",))
        fields = Reservations._claim_body(evidence.body)
        require(all(fields[k] == getattr(self._target,k) for k in (
            "card_id","generation","card_revision","projection_revision")))
        return "claim",fields,paired,check

    def _apply_committed_browser_action(self,session,evidence,*,reauthorize):
        result = _ReviewedBrowserRead._apply_committed_browser_action(self,session,evidence,reauthorize=reauthorize)
        self._claim_ready = bool(result.get("loan_id"))
        return result

    def browser_read(self, session, evidence):
        require(type(evidence) is VerifiedEnvelope)
        if self.can_claim and evidence.operation in ("cards.mine","cards.detail","cards.s12"):
            return self._owned_common_read(session,evidence)
        require(evidence.body == b"{}")
        _,check_live = self._authorize_browser(session,evidence,operations=("cards.available","cards.mine"))
        cutoff = check_live()

        def read():
            self._checked_scope()
            require(datetime.now(timezone.utc) < cutoff)
            result,expires = self._read(evidence.operation)
            self._checked_scope()
            require(datetime.now(timezone.utc) < min(cutoff,expires))
            return result,min(cutoff,expires)

        result,expires = read()

        def final():
            require(read()[0] == result)
            return expires

        return ProtectedResult(result,final)


    def _owned_common_read(self,session,evidence):
        """Keep older owned loans in the list without widening material access."""
        from .card_delivery import ProtectedCardDelivery

        paired,recheck = self._authorize_browser(session,evidence,
                                                  operations=("cards.mine","cards.detail","cards.s12"))
        is_list = evidence.operation == "cards.mine"
        if is_list:
            require(evidence.body == b"{}")
            requested = None
        else:
            requested = ProtectedCardDelivery._body(evidence.body)
        target = self._target
        old = getattr(self._source,"previous_target",None)
        keys = ("card_id","generation","card_revision","projection_revision")
        common_key = tuple(getattr(target,k) for k in keys)
        accepted_keys = {common_key}
        if old is not None and (old.account_id,old.publisher_id)==(paired.account_id,paired.publisher_id):
            accepted_keys.add(tuple(getattr(old,k) for k in keys))

        def read():
            recheck()
            data = self._inbox.publisher_card_action("mine",connection=self._connection,source=self._source,
                                        session=paired,evidence=None,recheck=recheck)
            rows = data["assignments"]
            found = [tuple(row[k] for k in keys) for row in rows]
            require(len(found) == len(set(found)) and set(found) <= accepted_keys
                    and all(row["loan_type"] == "digital" and row["auth_revision"] == paired.auth_revision
                            for row in rows))
            rows = [dict(row,auth_revision=session.auth_revision) for row in rows]
            if is_list:
                # A legacy loan must not trigger polling for a new common claim.
                if common_key in found:
                    self._claim_ready = True
                return {"assignments":rows}
            selected = tuple(requested[k] for k in keys)
            require(selected in accepted_keys)
            front = (self._front if selected == common_key else
                     self._source.previous_offer["offer"]["batch"]["events"][1]["payload"]["card"])
            matched = [row for row in rows if all(row.get(k)==v for k,v in requested.items())]
            require(len(matched)==1)
            row, = matched
            if evidence.operation == "cards.s12":
                return {**requested,"s12_front":front["s12_front"].copy()}
            return {**requested,**{k:row[k] for k in ("number","name","area","visit_count",
                 "last_completed_date","issued_date","cycle_start","loan_type")},
                 "boundary_simplified":front["base"]["boundary_simplified"],"addresses":[],"street_lines":[]}

        result = read()

        def final():
            require(read()==result)
            return recheck()

        return ProtectedResult(result,final)


@contextmanager
def open_congregation_browser_read(snapshot, offer, *, registry, binding, credential_id, tls,
                                   connection, read_live_scope, deadline, witness_key):
    initial = read_live_scope()
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    source = CongregationCardSource.from_offer(snapshot,offer,registry=registry,binding=binding,
                credential_id=credential_id,slot=slot,scope=initial,acknowledged=True)
    marker,_ = _negotiate_portal_card_journal(connection,registry=registry,binding=binding,
                  credential_id=credential_id,tls=tls,deadline=deadline)
    auth = dict(tls=tls,registry=registry,binding=binding,credential_id=credential_id)

    def read(operation):
        require(monotonic() < deadline and read_live_scope() == initial)
        source.audience_under_witness(marker)
        with _open_portal_card_snapshot(registry,binding) as (db,current):
            observed = current()
            _authorize_portal(db,connection,**auth)
            require(observed["state"]["watermark"] == source.history_watermark
                    and marker.participant("portal")("verify",None,observed) is True)
            result = _member_summary(db,source,initial,operation)
            require(current() == observed and read_live_scope() == initial)
            _authorize_portal(db,connection,**auth)
        return result,source.check()

    with marker.desktop_offer(source.snapshot["state"]):
        with _open_portal_card_snapshot(registry,binding) as (db,current):
            observed = current()
            _authorize_portal(db,connection,**auth)
            require(observed["state"]["watermark"] == source.history_watermark
                    and marker.participant("portal")("verify",None,observed) is True)
            revision = _member_revision(db,initial)
            if revision is not None:
                _common_member_origin(db,source,initial,revision)
            require(current() == observed and read_live_scope() == initial)
            _authorize_portal(db,connection,**auth)
        def check_live_binding():
            require(monotonic() < deadline and read_live_scope() == initial)
            source.audience_under_witness(marker)

        if revision is not None:
            source._common_live_binding = check_live_binding
        target = SimpleNamespace(card_id=source.audience.card_id,generation=source.audience.generation,
                    card_revision=source.audience.card_revision,projection_revision=source.audience.projection_revision,
                    authorization_revision=revision)
        inbox = _CongregationClaimInbox(registry=registry,binding=binding,credential_id=credential_id,
                    slot=slot,tls=tls,witness_key=witness_key,marker=marker) if revision is not None else None
        yield _CongregationBrowserRead(scope=initial,read_scope=read_live_scope,read=read,deadline=deadline,
                                       inbox=inbox,source=source,target=target,connection=connection)
