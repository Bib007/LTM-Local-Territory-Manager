"""Normal Portal read adapter for one independently verified addressed card."""
from datetime import datetime, timezone
from time import monotonic

from .access_policy import Session, require
from .card_assignments import _pack
from .card_delivery import ProtectedCardDelivery
from .content_transport import ProtectedResult, VerifiedEnvelope
from .contract_version import V1
from .haos_card_journal import _negotiate_portal_card_journal, read_card_account_revision
from .haos_card_provision import read_card_slot
from .haos_card_source import ReviewedCardSource
from .haos_targeted_reservation import decode_targeted_offer
from .haos_targeted_intake import _CongregationIntake
from .targeted_card_delivery import verified_reservation_recipient

_OPERATIONS = {"cards.available":"available","cards.mine":"mine","cards.detail":"detail","cards.s12":"s12"}


class _ReviewedBrowserRead:
    """Keeps both the original V1 browser envelope and the independent V2 scope."""
    def __init__(self, *, inbox, source, target, connection, read_scope, deadline, initial, front):
        self._inbox,self._source,self._target,self._connection = inbox,source,target,connection
        self._read_scope,self._deadline,self._initial,self._front = read_scope,deadline,initial,front
        self._return_ready = False
        self._retained_cycle_hint = None

    def _publication_check(self):
        require(monotonic() < self._deadline and self._read_scope() == self._initial)
        self._source.check()
        self._inbox._live_transport(self._connection)

    def fence_staged_group_card_admission(self, intent):
        """Private owner worker seam; never exposed as a browser operation."""
        from .haos_peer_transport import VerifiedGroupIntent

        require(type(intent) is VerifiedGroupIntent and intent.scope == self._initial)

        def recheck():
            current = self._read_scope()
            require(monotonic() < self._deadline and current == intent.scope)
            self._source.check()
            return current

        recheck()
        self._inbox._fence_transfer_admission(connection=self._connection,source=self._source,
                                             intent=intent,recheck=recheck)
        recheck()

    def read_fenced_group_card_obligations(self, intent):
        from .haos_peer_transport import VerifiedGroupIntent

        require(type(intent) is VerifiedGroupIntent and intent.scope == self._initial)

        def current():
            require(monotonic() < self._deadline and self._read_scope() == intent.scope)
            self._source.check()
            return intent.scope

        current()
        result = self._inbox._read_fenced_transfer_cards(connection=self._connection,source=self._source,
                                                         intent=intent,recheck=current)
        current()
        return result

    def _authorize_browser(self, session, evidence, *, operations):
        initial,target = self._initial,self._target
        require(type(session) is Session and session.kind == "authenticated" and
                (session.account_id,session.publisher_id,session.installation_id,session.epoch_id,session.auth_revision)
                    == (initial.account_id,initial.publisher_id,initial.installation_id,initial.epoch_id,
                        initial.revision)
                and type(evidence) is VerifiedEnvelope and evidence.contract_version == V1
                and (evidence.installation_id,evidence.epoch_id,evidence.auth_revision)
                    == (session.installation_id,session.epoch_id,session.auth_revision)
                and evidence.operation in operations)
        from hashlib import sha256
        from .haos_deployment import BETA_ORIGIN

        require(evidence.origin == BETA_ORIGIN and sha256(evidence.body).hexdigest() == evidence.payload_sha256)
        # The acknowledged D66 event is provenance, not a renewed grant.
        # Both the new per-operation scope and the original B62 request must
        # stay alive through commit and publication.
        require(hasattr(self._source, "_reviewed_live_access"))
        cutoff = min(self._source.check(),datetime.fromtimestamp(evidence.expires_at,timezone.utc))
        # The card journal has an independently witnessed revision. This
        # binds only the local domain call, not the browser envelope or key.
        paired = Session(session.account_id,session.publisher_id,session.installation_id,session.epoch_id,
                         target.authorization_revision,"authenticated")

        def check_live():
            require(monotonic() < self._deadline and self._read_scope() == initial
                    and datetime.now(timezone.utc) < cutoff)
            return min(cutoff,self._source.check())

        check_live()
        return paired,check_live

    def _claim_or_return(self, session, evidence):
        from .reservations import Reservations

        paired,recheck = self._authorize_browser(session,evidence,operations=("cards.claim","loans.return","loans.retain"))
        if evidence.operation == "cards.claim":
            operation,fields = "claim",Reservations._claim_body(evidence.body)
        elif evidence.operation == "loans.retain":
            operation,(_,fields) = "retain",ProtectedCardDelivery._retain_body(evidence.body,physical=False)
            from .card_delivery import NORMAL_CARD_HISTORY_LIMIT
            # Leave one event slot for final return.
            require(fields["auth_revision"] == session.auth_revision
                    and fields["cycle_revision"] < NORMAL_CARD_HISTORY_LIMIT - 1)
        else:
            operation,(_,fields,_) = "return",ProtectedCardDelivery._return_body(evidence.body)
            require(fields["auth_revision"] == session.auth_revision)
        require(all(fields[k] == getattr(self._target,k) for k in (
            "card_id","generation","card_revision","projection_revision")))
        return operation,fields,paired,recheck

    def _apply_committed_browser_action(self, session, evidence, *, reauthorize):
        """Keep original V1 bytes intact; C64/C18 still validate loan and receipt."""
        from .paired_beta_local_action import PairedBetaLocalAction

        operation,_,paired,check_live = self._claim_or_return(session,evidence)
        require(callable(reauthorize)
                and (getattr(self._source,"opening_account_sequence",1)==1 or operation in ("claim","return")))

        def recheck():
            limit = reauthorize()
            require(type(limit) is datetime and limit.tzinfo is timezone.utc and datetime.now(timezone.utc) < limit)
            return min(limit,check_live())

        binding = self._inbox.binding
        action = PairedBetaLocalAction(evidence,paired,binding.identity()[:3],self._inbox.portal_stream,
            int(recheck().timestamp()),recheck,reviewed_login_revision=session.auth_revision)
        result = self._inbox.publisher_card_action(operation,connection=self._connection,source=self._source,
                                                    session=paired,evidence=action,recheck=recheck)
        self._return_ready = ((operation == "return" and result.get("closed") is True)
                              or (operation == "retain" and result.get("retained") is True))
        return result

    def browser_read(self, session, evidence):
        target = self._target
        paired,check_live = self._authorize_browser(session,evidence,operations=_OPERATIONS)
        browser_action = _OPERATIONS[evidence.operation]
        if browser_action in ("available","mine"):
            require(evidence.body == b"{}")
            requested = None
        else:
            requested = ProtectedCardDelivery._body(evidence.body)

        def read():
            check_live()
            operation = "available" if browser_action == "available" else "mine"
            one = self._inbox.publisher_card_action(operation,connection=self._connection,source=self._source,
                                                   session=paired,evidence=None,recheck=check_live)
            key = "cards" if operation == "available" else "assignments"
            rows = one[key]
            require(len(rows) <= 1 and all((r["card_id"],r["generation"],r["card_revision"],
                    r["projection_revision"])==(target.card_id,target.generation,target.card_revision,
                                                target.projection_revision) for r in rows))
            if operation == "mine":
                require(all(r["loan_type"] == "digital" and r["auth_revision"] == paired.auth_revision for r in rows))
                rows = [dict(r,auth_revision=session.auth_revision) for r in rows]
                # If an earlier retain response was interrupted after commit,
                # a normal reload reoffers its receipt to Desktop.
                if any(r["cycle_revision"] > 1 for r in rows):
                    self._return_ready = True
                    self._retained_cycle_hint = rows[0]["cycle_revision"]
            if requested is None:
                return {key:rows}
            require(len(rows) == 1 and all(rows[0].get(k)==v for k,v in requested.items()))
            # The front-only proof came from the acknowledged Desktop
            # projection, not an arbitrary attached file or another loan.
            material = self._front
            if browser_action == "s12":
                return {**requested,"s12_front":material["s12_front"].copy()}
            base = material["base"]
            return {**requested,**{k:rows[0][k] for k in ("number","name","area","visit_count",
                "last_completed_date","issued_date","cycle_start","loan_type")},
                "boundary_simplified":base["boundary_simplified"],"addresses":[],"street_lines":[]}

        result = read()

        def final():
            require(read() == result)
            return check_live()

        return ProtectedResult(result,final)


class _ReviewedEmptyBrowserRead:
    """A proved empty browser scope, with no card or mutation authority."""
    _return_ready = False

    def __init__(self, *, initial, read_scope, check_empty, deadline):
        self._initial, self._read_scope = initial, read_scope
        self._check_empty, self._deadline = check_empty, deadline

    def _checked_scope(self):
        require(monotonic() < self._deadline and self._read_scope() == self._initial)

    def _publication_check(self):
        self._checked_scope()
        self._check_empty()
        self._checked_scope()

    def browser_read(self, session, evidence):
        from hashlib import sha256
        from .haos_deployment import BETA_ORIGIN

        scope = self._initial
        require(type(session) is Session and session.kind == "authenticated"
                and (session.account_id,session.publisher_id,session.installation_id,
                     session.epoch_id,session.auth_revision)
                    == (scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,scope.revision)
                and type(evidence) is VerifiedEnvelope and evidence.contract_version == V1
                and (evidence.installation_id,evidence.epoch_id,evidence.auth_revision)
                    == (session.installation_id,session.epoch_id,session.auth_revision)
                and evidence.origin == BETA_ORIGIN
                and evidence.operation in ("cards.mine","cards.available")
                and evidence.body == b"{}" and evidence.payload_sha256 == sha256(b"{}").hexdigest())
        cutoff = datetime.fromtimestamp(evidence.expires_at,timezone.utc)

        def final():
            self._checked_scope()
            require(datetime.now(timezone.utc) < cutoff)
            return cutoff

        final()
        return ProtectedResult({"assignments" if evidence.operation == "cards.mine" else "cards":[]},final)


def open_empty_browser_read(marker, *, registry, binding, credential_id, tls, connection,
                            read_live_scope, deadline, first_account=False):
    from .haos_card_activation import _authorize_portal
    from .haos_card_journal import _open_portal_card_snapshot

    initial = read_live_scope()
    require(type(first_account) is bool)
    expected=(3,2,1) if first_account else (1,1,0)
    require(initial.enabled is True and initial.invitation is None
            and (marker._pair["desktop"]["revision"],marker._pair["portal"]["revision"]) == expected[:2]
            and monotonic() < deadline)

    def check_empty():
        require(monotonic() < deadline and read_live_scope() == initial)
        with _open_portal_card_snapshot(registry,binding) as (db,current):
            _authorize_portal(db,connection,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
            observed = current()
            require((observed["state"]["revision"],observed["state"]["watermark"]) == expected[1:])
            if first_account:
                require(initial.role=="publisher")
                matched = db.execute("""SELECT 1 FROM accounts a
                    JOIN account_authorization x USING(account_id) JOIN publishers p USING(publisher_id)
                    WHERE a.account_id=? AND a.publisher_id=? AND a.enabled=1 AND x.local_deny=0
                      AND x.role='publisher' AND x.state='active' AND x.group_id=? AND p.group_id=?""",(
                    initial.account_id,initial.publisher_id,initial.group_id,initial.group_id)).fetchone()
                if matched != (1,):
                    # An already authenticated publisher may not yet be in the
                    # separate card journal. A known conflicting/denied card
                    # identity must still fail; only an absent identity can see
                    # an exactly witnessed, entirely empty card scope.
                    from .peer_pairing import Binding
                    require(db.execute("SELECT 1 FROM accounts WHERE account_id=? OR publisher_id=? LIMIT 1",
                                       (initial.account_id,initial.publisher_id)).fetchone() is None
                            and db.execute("SELECT 1 FROM publishers WHERE publisher_id=? LIMIT 1",
                                           (initial.publisher_id,)).fetchone() is None
                            and type(initial.binding) is Binding and type(binding) is Binding)
                    login_pair = initial.binding.checked()
                    require(login_pair.contract_version == V1
                            and (login_pair.identity()[:3],login_pair.desktop_pin,login_pair.portal_pin)
                                == (binding.identity()[:3],binding.desktop_pin,binding.portal_pin)
                            and (initial.installation_id,initial.epoch_id) == binding.identity()[1:3])
                require(all(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is None
                            for table in ("cards","assignments","c64_reservations")))
            require(marker.participant("portal")("verify",None,observed) is True)
            _authorize_portal(db,connection,tls=tls,registry=registry,binding=binding,credential_id=credential_id)

    # Recheck at publication too, when the account scope and the original
    # request still have to be live. A mismatch fails closed, not as empty.
    check_empty()
    return _ReviewedEmptyBrowserRead(initial=initial,read_scope=read_live_scope,
                                     check_empty=check_empty,deadline=deadline)


def _open_nonrecipient_read(snapshot, target, batch, *, initial, read_scope, deadline, renewed_personal=False, **peer):
    """Prove absence for another publisher in the exact one-addressed-card journal."""
    import json
    from hashlib import sha256

    from scripts.ltm2_fictional_pair_marker import _pointer
    from .haos_card_activation import _authorize_portal
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_deployment import _unique
    from .haos_targeted_reservation import encode_recipient_binding
    from .peer_pairing import Binding

    binding = peer["binding"]
    require(initial.enabled is True and initial.role == "publisher" and initial.invitation is None
            and type(initial.binding) is Binding)
    login_pair = initial.binding.checked()
    require(login_pair.contract_version == V1
            and (login_pair.identity()[:3], login_pair.desktop_pin, login_pair.portal_pin)
                == (binding.identity()[:3], binding.desktop_pin, binding.portal_pin)
            and (initial.installation_id, initial.epoch_id) == binding.identity()[1:3]
            and (target.desktop_id, target.installation_id, target.epoch_id) == binding.identity()[:3])
    raw = json.loads(snapshot, object_pairs_hook=_unique)
    state = raw["state"]
    start,last=(3,5) if renewed_personal else (2,4)
    require((batch["from_sequence"], batch["to_sequence"], state["stream_sequence"]) == (start,last,last)
            and state["targeted_tail_sha256"] == sha256(encode_recipient_binding(target)).hexdigest())
    marker, _ = _negotiate_portal_card_journal(deadline=deadline, **peer)
    require(marker._pair["desktop"] == _pointer("desktop", state))
    recipient = (target.card_id, target.generation, target.account_id, target.publisher_id, target.group_id)
    identity = (initial.account_id, initial.publisher_id)

    def check_empty():
        require(monotonic() < deadline and read_scope() == initial)
        with _open_portal_card_snapshot(peer["registry"], binding) as (db, current):
            _authorize_portal(db, **peer)
            observed = current()
            require(observed["state"]["watermark"] == last
                    and db.execute("SELECT card_id,generation,account_id,publisher_id,group_id "
                                   "FROM c64_reservation_recipients").fetchmany(2) == [recipient]
                    and db.execute("SELECT card_id,generation FROM c64_reservations "
                                   "WHERE state <> 'in_box'").fetchmany(2) in ([], [recipient[:2]])
                    and db.execute("SELECT 1 FROM assignments WHERE closed_at IS NULL "
                                   "AND (account_id=? OR publisher_id=?)", identity).fetchone() is None
                    and db.execute("SELECT 1 FROM c64_loans WHERE active=1 "
                                   "AND (account_id=? OR publisher_id=?)", identity).fetchone() is None
                    and marker.participant("portal")("verify", None, observed) is True)
            _authorize_portal(db, **peer)

    check_empty()
    return _ReviewedEmptyBrowserRead(initial=initial, read_scope=read_scope, check_empty=check_empty, deadline=deadline)


def open_reviewed_browser_read(snapshot, offer, *, registry, binding, credential_id, tls, connection,
                               witness_key, read_live_scope, deadline, renewed_personal=False):
    """Build a bounded read under the original peer transport and current card witness."""
    require(callable(read_live_scope) and type(deadline) in (float,int) and monotonic() < deadline)
    require(type(renewed_personal) is bool)
    initial = read_live_scope()
    target,batch = decode_targeted_offer(offer)
    if target.account_id != initial.account_id and target.publisher_id != initial.publisher_id:
        return _open_nonrecipient_read(snapshot, target, batch, initial=initial, read_scope=read_live_scope,
            deadline=deadline, registry=registry, binding=binding, credential_id=credential_id, tls=tls,
            connection=connection,renewed_personal=renewed_personal)
    revision = read_card_account_revision(connection,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,scope=initial,expected_watermark=5 if renewed_personal else 4,renewed_personal=renewed_personal)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    source = ReviewedCardSource.from_offer(snapshot,offer,registry=registry,binding=binding,
        credential_id=credential_id,slot=slot,scope=initial,witnessed_revision=revision,renewed_personal=renewed_personal)
    target.match_current_scope(initial,card_pair=binding,witnessed_card_revision=revision)
    marker,_ = _negotiate_portal_card_journal(connection,registry=registry,binding=binding,
                                               credential_id=credential_id,tls=tls,deadline=deadline)
    recipient = verified_reservation_recipient(target,grant=batch["events"][-1]["payload"],
        desktop_id=binding.desktop_id,installation_id=binding.portal_id,epoch_id=binding.epoch_id,
        freshness=source.freshness)
    grant = (target.card_id,target.generation,target.handover_id,target.card_revision,target.projection_revision)

    def recipient_for(candidate,*keys):
        require(candidate is source and keys == grant and read_live_scope() == initial and monotonic() < deadline)
        source.check()
        return recipient

    inbox = _CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=marker,trusted_recipient=recipient_for)
    with marker.desktop_offer(source.snapshot["state"]):
        inbox.bind_reviewed_history(source,target=target,connection=connection,
                                    read_live_scope=read_live_scope,deadline=deadline)
    front = batch["events"][1]["payload"]["card"]
    return _ReviewedBrowserRead(inbox=inbox,source=source,target=target,connection=connection,
        read_scope=read_live_scope,deadline=deadline,initial=initial,front=front)
