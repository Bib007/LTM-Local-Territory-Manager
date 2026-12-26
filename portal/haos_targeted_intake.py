"""Normal paired Portal intake of an explicitly addressed district."""
from contextvars import ContextVar
from datetime import datetime, timezone
from hashlib import sha256
import json
from time import monotonic

from .access_policy import require
from .assignment_inbox import SyntheticInbox
from .beta_data_version import BetaDataVersion
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_targeted_reservation import decode_targeted_offer, encode_recipient_binding
from .card_assignments import _pack
from .targeted_card_delivery import verified_reservation_recipient


class _CongregationIntake(SyntheticInbox):
    """Shared D21 transaction only; never mount fixture, browser or offline modes."""
    def __init__(self, *, registry, binding, credential_id, slot, tls, witness_key,
                 marker, trusted_recipient, active_writer=None):
        from .haos_deployment import isolated_owned_login_image
        from .haos_pair_setup import PORTAL
        from .storage import DB_NAME
        from scripts.ltm2_fictional_pair_marker import PairMarker

        self.path = PORTAL / "card-journal" / DB_NAME
        if active_writer is None:
            require(read_card_slot(self.path.parent, role="portal", binding=binding) == slot)
        else:
            from .haos_offer_active_writer import _ActiveWriterGrant
            from .haos_shared_card_intake import SharedCardIntake

            require(type(self) is SharedCardIntake and self._fixture_followup and self._allow_browser_return
                    and type(active_writer) is _ActiveWriterGrant)
            active_writer.verify_constructor(slot=slot,binding=binding,marker=marker)
        require(not isolated_owned_login_image() and registry.path == self.path
                and type(marker) is PairMarker and marker._writer_role == "portal"
                and type(marker._send) is BetaDataVersion and marker._send.channel == "cards"
                and type(witness_key) is bytes and len(witness_key) == 32
                and sha256(witness_key).hexdigest() == slot["witness_key_sha256"]
                and callable(trusted_recipient))
        self._haos_fictional_slot = False
        self._normal_card_action = ContextVar("ltm_normal_card_action", default=None)
        self._first_account = ContextVar("ltm_first_card_account", default=None)
        self._return_check = ContextVar("ltm_normal_return_check", default=None)
        self._normal_congregation_view = ContextVar("ltm_normal_congregation_view", default=None)
        self._reviewed_card_action = ContextVar("ltm_reviewed_card_action", default=None)
        self._initialize(registry, binding, credential_id, slot["desktop_stream"], slot["portal_stream"],
                         tls=tls, witness_key=witness_key, synthetic_ib_enabled=False,
                         fixture_marker=marker.participant("portal"), trusted_recipient=trusted_recipient)

    def receive(self, raw, *, endpoint, connection, source):
        require(endpoint == "/v1/sync/exchange" and
                (self._incoming_offer.get() is not None or self._return_check.get() is not None
                 or self._first_account.get() is not None or self._transfer_disabled_snapshot.get() is not None))
        return super().receive(raw, endpoint=endpoint, connection=connection, source=source)

    def _proof(self, source, window):
        account = self._first_account.get()
        if account is not None:
            return min(account[2](),super()._proof(source,window))
        check = self._return_check.get()
        if check is not None:
            check()
        return super()._proof(source, window)

    def _check_incoming_context(self, db, message, source):
        super()._check_incoming_context(db,message,source)
        account = self._first_account.get()
        if account is not None:
            batch = account[0]
            start = batch["from_sequence"]
            require(message["body"] == {"batch":batch,"max_events":1,
                         "receive_after":{"stream_id":self.portal_stream,"sequence":0}}
                    and db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()
                        in ((start-1,),(start,)))
            if db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone() == (start-1,):
                from .storage import require_open_d21_recipient
                event, = batch["events"]
                require_open_d21_recipient(db,event["payload"]["account_id"],self.binding.epoch_id)
            if start == 5:
                source.check_portal_history(db,self)

    def _apply_batch(self, db, api, batch, state, commit_id, checks):
        account = self._first_account.get()
        if account is not None:
            expected, seed, check = account
            start = expected["from_sequence"]
            require(batch == expected and state["watermark"] in (start-1,start))
            checks.append(check)
            if state["watermark"] == start-1:
                seed(db)
        return super()._apply_batch(db,api,batch,state,commit_id,checks)

    def first_card_account(self, request, batch, *, connection, source, seed, recheck):
        require(self._first_account.get() is None and self._incoming_offer.get() is None
                and self._return_check.get() is None and connection is not None)
        from .haos_shared_member_intake import SharedMemberSource

        span = (batch["from_sequence"],batch["to_sequence"])
        require(span == ((5,5) if type(source) is SharedMemberSource else (1,1)))
        token = self._first_account.set((batch,seed,recheck))
        try:
            recheck()
            response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
            recheck()
            receipt = self._committed_receipt(request,response,connection=connection)
            recheck()
            return response,receipt
        finally:
            self._first_account.reset(token)

    def bind_reviewed_history(self, source, *, target, connection, read_live_scope, deadline):
        """Authenticate a fresh actor against the exact previously committed offer."""
        from .haos_card_source import ReviewedCardSource

        require(type(source) is ReviewedCardSource and source._registry is self.registry
                and source.binding == self.binding and source.credential_id == self.credential_id)

        def verify(check):
            return self._verify_committed_account_evidence(_pack(source.snapshot["events"][0]),
                stream_id=self.desktop_stream, watermark=4, connection=connection,
                delivery_commit=source.snapshot["directory_delivery_commit"], check_current=check)

        source.bind_current_access(target=target, read_live_scope=read_live_scope,
                                   deadline=deadline, verify_history=verify)

    def _domain_account_freshness(self, db, source, operation):
        from .haos_card_source import ReviewedCardSource

        if (type(source) is ReviewedCardSource and hasattr(source, "_reviewed_live_access")
                and operation in ("available", "mine", "detail", "s12", "claim", "return", "retain")
                and self._normal_card_action.get() == operation):
            return source.current_account_freshness
        return super()._domain_account_freshness(db, source, operation)

    def _normal_card_poll_cursor(self, body):
        from .card_delivery import NORMAL_CARD_HISTORY_LIMIT

        require(type(body) is dict and body.keys() == {"receive_after","max_events"})
        cursor = body["receive_after"]
        require(type(cursor) is dict and cursor.keys() == {"stream_id","sequence"}
                and cursor["stream_id"] == self.portal_stream and type(cursor["sequence"]) is int
                and cursor["sequence"] == 0
                and type(body["max_events"]) is int
                and 2 <= body["max_events"] <= NORMAL_CARD_HISTORY_LIMIT)
        return cursor["sequence"]

    def returned_card_poll(self, request, *, connection, source, scope, recheck):
        from scripts.ltm2_fictional_a05_exchange import _verify_terminal_return

        require(self._return_check.get() is None and self._incoming_offer.get() is None
                and type(request) is bytes and 0 < len(request) <= 8192)
        message = json.loads(request)
        require(type(message) is dict and _pack(message) == request)
        body = message.get("body")
        require(type(body) is dict and body.keys() == {"receive_after","max_events"})
        after = self._normal_card_poll_cursor(body)
        token = self._return_check.set(recheck)
        try:
            recheck()
            history = _verify_terminal_return(self, source, owned_scope=scope, normal_review_history=True)
            require(after <= len(history) and len(history)-after <= body["max_events"])
            events = history[after:]
            response = self.receive(request, endpoint="/v1/sync/exchange", connection=connection, source=source)
            result = json.loads(response).get("result",{})
            batch = result.get("batch")
            require(result.get("more_available") is False
                    and (batch.get("events") if batch else []) == events)
            recheck()
            receipt = self.committed_poll_receipt(request, response, connection=connection)
            recheck()
            return response, receipt
        finally:
            self._return_check.reset(token)

    def publisher_card_action(self, operation, *, connection, source, session, evidence, recheck):
        require(operation in ("available", "mine", "claim", "detail", "s12", "return", "retain") and callable(recheck)
                and self._normal_card_action.get() is None and connection is not None)
        token = self._normal_card_action.set(operation)
        try:
            recheck()
            write = operation in ("claim", "return", "retain")
            from .assignment_inbox import _GuardedDomainAction

            # Preserve the identical C17 transaction, but add the original
            # browser/account authorization to its final commit checks.
            with self._guarded_transaction(connection=connection,source=source,write=write) as (db, checks):
                action = _GuardedDomainAction(db, self, source, operation)
                try:
                    action.execute(session, evidence=evidence)
                    require(action._checks is not None)
                    checks.extend((*action._checks, recheck))
                finally:
                    action._db = action._source = action._inbox = action._checks = None
            action._published = True
            recheck()
            return action.published()
        finally:
            self._normal_card_action.reset(token)

    def provision(self):
        require(False)

    def domain(self, *args, **kwargs):
        require(False)

    def offline_domain(self, *args, **kwargs):
        require(False)


def accept_addressed_card(request, offer, *, registry, binding, credential_id, tls,
                          connection, witness_key, source, desktop_state, witnessed_card_revision,
                          read_live_scope, deadline):
    """Persist one exact offer and return its separate signed durable receipt.

    The private caller must supply the already verified projection source
    and a local recheck of the same live Desktop authorization window.
    The recheck must not perform network I/O under the journal writer lock.
    A matching data-version, TLS connection or received offer is not authority.
    """
    from .haos_peer_transport import VerifiedDesktopScope

    require(callable(read_live_scope) and type(deadline) in (float, int) and monotonic() < deadline)
    target, batch = decode_targeted_offer(offer)
    require(source._registry is registry and source.binding == binding
            and source.credential_id == credential_id)
    scope = read_live_scope()
    require(type(scope) is VerifiedDesktopScope)
    target.match_current_scope(scope, card_pair=binding, witnessed_card_revision=witnessed_card_revision)
    marker, _ = _negotiate_portal_card_journal(connection, registry=registry, binding=binding,
                                               credential_id=credential_id, tls=tls, deadline=deadline)
    slot = read_card_slot(registry.path.parent, role="portal", binding=binding)
    projection = batch["events"][1]["payload"]
    require(projection.get("ib_count", 0) == 0 and not projection.get("ib_entries"))
    recipient = verified_reservation_recipient(target, grant=batch["events"][-1]["payload"],
        desktop_id=binding.desktop_id, installation_id=binding.portal_id, epoch_id=binding.epoch_id,
        freshness=source.freshness)
    grant_keys = (target.card_id,target.generation,target.handover_id,target.card_revision,target.projection_revision)

    def current_recipient(candidate, *keys):
        # The D21 transaction checks this again before write and publication.
        require(candidate is source and keys == grant_keys and read_live_scope() == scope
                and monotonic() < deadline)
        source.check()
        return recipient

    inbox = _CongregationIntake(registry=registry, binding=binding, credential_id=credential_id,
        slot=slot, tls=tls, witness_key=witness_key, marker=marker, trusted_recipient=current_recipient)
    require(desktop_state == source.snapshot["state"]
            and desktop_state["targeted_tail_sha256"] == sha256(encode_recipient_binding(target)).hexdigest()
            and len(source.snapshot["events"]) == 4
            and batch["events"] == source.snapshot["events"][1:]
            and (batch["from_sequence"], batch["to_sequence"]) == (2, 4))
    authority = source.snapshot["events"][0]
    with marker.desktop_offer(desktop_state):
        current_recipient(source, *grant_keys)
        # The account approval must be the one Portal already committed.
        # A fresh-looking account snapshot supplied by the sender never suffices.
        require(inbox.verify_committed_account_scope(_pack(authority), stream_id=slot["desktop_stream"],
            watermark=1, delivery_commit=source.snapshot["directory_delivery_commit"], connection=connection))
        response = inbox.receive_targeted(request, offer, connection=connection, source=source)
        current_recipient(source, *grant_keys)
        receipt = inbox.committed_targeted_receipt(request, response, offer, connection=connection)
        current_recipient(source, *grant_keys)
        return response, receipt


def use_addressed_card(offer, *, registry, binding, credential_id, tls, connection, witness_key,
                       source, desktop_state, delivered_account, read_live_scope,
                       session, envelope, reauthorize_browser, deadline):
    """Apply one already-verified B62 V2 action on the normal Portal journal.

    The private product adapter supplies the verified session/envelope and a
    local freshness recheck returning its cutoff. Neither may be synthesized
    from a browser form or from a successful card-version comparison. The
    original signed envelope is not translated or replaced.
    """
    from .access_policy import Session
    from .card_delivery import ProtectedCardDelivery
    from .content_transport import VerifiedEnvelope
    from .contract_version import V2
    from .haos_peer_transport import VerifiedDesktopScope
    from .reservations import Reservations

    actions = {"cards.claim":"claim", "cards.detail":"detail", "cards.s12":"s12", "loans.return":"return"}
    require(type(session) is Session and session.kind == "authenticated"
            and type(envelope) is VerifiedEnvelope and envelope.contract_version == V2
            and envelope.operation in actions and callable(reauthorize_browser) and callable(read_live_scope)
            and type(deadline) in (float, int) and monotonic() < deadline)
    scope = read_live_scope()
    target, batch = decode_targeted_offer(offer)
    require(type(scope) is VerifiedDesktopScope and source._registry is registry
            and source.binding == binding and source.credential_id == credential_id
            and (scope.account_id, scope.publisher_id, scope.installation_id, scope.epoch_id)
              == (session.account_id, session.publisher_id, session.installation_id, session.epoch_id)
            and (envelope.installation_id, envelope.epoch_id, envelope.auth_revision)
              == (session.installation_id, session.epoch_id, session.auth_revision))
    target.match_current_scope(scope, card_pair=binding, witnessed_card_revision=session.auth_revision)
    operation = actions[envelope.operation]
    if operation == "claim":
        request = Reservations._claim_body(envelope.body)
    elif operation == "return":
        request, _, _ = ProtectedCardDelivery._return_body(envelope.body)
    else:
        request = ProtectedCardDelivery._body(envelope.body)
    require(all(request[k] == getattr(target,k) for k in ("card_id","generation","card_revision","projection_revision")))
    require(desktop_state == source.snapshot["state"]
            and desktop_state["targeted_tail_sha256"] == sha256(encode_recipient_binding(target)).hexdigest()
            and len(source.snapshot["events"]) == 4 and batch["events"] == source.snapshot["events"][1:]
            and (batch["from_sequence"], batch["to_sequence"]) == (2, 4))
    projection = batch["events"][1]["payload"]
    require(projection.get("ib_count", 0) == 0 and not projection.get("ib_entries"))
    recipient = verified_reservation_recipient(target, grant=batch["events"][-1]["payload"],
        desktop_id=binding.desktop_id, installation_id=binding.portal_id, epoch_id=binding.epoch_id,
        freshness=source.freshness)
    grant_keys = (target.card_id,target.generation,target.handover_id,target.card_revision,target.projection_revision)

    original = min(source.check(), datetime.fromtimestamp(envelope.expires_at, timezone.utc))

    def recheck():
        require(monotonic() < deadline and read_live_scope() == scope)
        fresh = reauthorize_browser(session, envelope)
        require(type(fresh) is datetime and fresh.tzinfo is timezone.utc)
        cutoff = min(original, fresh, source.check())
        require(datetime.now(timezone.utc) < cutoff)
        return cutoff

    def current_recipient(candidate, *keys):
        require(candidate is source and keys == grant_keys)
        recheck()
        return recipient

    recheck()
    marker, _ = _negotiate_portal_card_journal(connection, registry=registry, binding=binding,
                                               credential_id=credential_id, tls=tls, deadline=deadline)
    slot = read_card_slot(registry.path.parent, role="portal", binding=binding)
    inbox = _CongregationIntake(registry=registry, binding=binding, credential_id=credential_id,
        slot=slot, tls=tls, witness_key=witness_key, marker=marker, trusted_recipient=current_recipient)
    with marker.desktop_offer(desktop_state):
        require(inbox.verify_committed_account_scope(_pack(source.snapshot["events"][0]),
            stream_id=slot["desktop_stream"], watermark=4, delivery_commit=delivered_account, connection=connection))
        return inbox.publisher_card_action(operation, connection=connection, source=source,
                                            session=session, evidence=envelope, recheck=recheck)

def poll_addressed_card_return(request, offer, *, registry, binding, credential_id, tls, connection,
                               witness_key, source, desktop_state, delivered_account, read_live_scope,
                               witnessed_card_revision, deadline):
    """Export the exact witnessed claim and return; never release paper ownership."""
    from .haos_card_source import ReviewedCardSource
    from .haos_peer_transport import VerifiedDesktopScope

    require(callable(read_live_scope) and type(deadline) in (float, int) and monotonic() < deadline)
    scope = read_live_scope()
    target, batch = decode_targeted_offer(offer)
    require(type(scope) is VerifiedDesktopScope and source._registry is registry
            and source.binding == binding and source.credential_id == credential_id
            and desktop_state == source.snapshot["state"]
            and desktop_state["targeted_tail_sha256"] == sha256(encode_recipient_binding(target)).hexdigest()
            and len(source.snapshot["events"]) == 4 and batch["events"] == source.snapshot["events"][1:]
            and (batch["from_sequence"], batch["to_sequence"]) == (2, 4))
    target.match_current_scope(scope, card_pair=binding, witnessed_card_revision=witnessed_card_revision)
    recipient = verified_reservation_recipient(target, grant=batch["events"][-1]["payload"],
        desktop_id=binding.desktop_id, installation_id=binding.portal_id, epoch_id=binding.epoch_id,
        freshness=source.freshness)
    grant_keys = (target.card_id,target.generation,target.handover_id,target.card_revision,target.projection_revision)

    def recheck():
        require(monotonic() < deadline and read_live_scope() == scope)
        source.check()

    def current_recipient(candidate, *keys):
        require(candidate is source and keys == grant_keys)
        recheck()
        return recipient

    marker, _ = _negotiate_portal_card_journal(connection, registry=registry, binding=binding,
                                               credential_id=credential_id, tls=tls, deadline=deadline)
    slot = read_card_slot(registry.path.parent, role="portal", binding=binding)
    inbox = _CongregationIntake(registry=registry, binding=binding, credential_id=credential_id,
        slot=slot, tls=tls, witness_key=witness_key, marker=marker, trusted_recipient=current_recipient)
    with marker.desktop_offer(desktop_state):
        require(delivered_account == source.snapshot["directory_delivery_commit"])
        if type(source) is ReviewedCardSource:
            inbox.bind_reviewed_history(source,target=target,connection=connection,
                                        read_live_scope=read_live_scope,deadline=deadline)
        else:
            require(inbox.verify_committed_account_scope(_pack(source.snapshot["events"][0]),
                stream_id=slot["desktop_stream"], watermark=4, delivery_commit=delivered_account,
                connection=connection))
        return inbox.returned_card_poll(request, connection=connection, source=source, scope=scope, recheck=recheck)


def receive_reviewed_card(request, offer, snapshot, *, registry, binding, credential_id, tls,
                          connection, witness_key, witnessed_card_revision, read_live_scope, deadline):
    """Normal private ingress for an exact addressed Desktop front, no IB."""
    from .haos_card_source import ReviewedCardSource

    require(callable(read_live_scope) and type(deadline) in (float,int) and monotonic() < deadline)
    scope = read_live_scope()
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    source = ReviewedCardSource.from_offer(snapshot,offer,registry=registry,binding=binding,
        credential_id=credential_id,slot=slot,scope=scope,witnessed_revision=witnessed_card_revision)

    def recheck():
        require(read_live_scope() == scope)
        return scope

    return accept_addressed_card(request,offer,registry=registry,binding=binding,credential_id=credential_id,tls=tls,
        connection=connection,witness_key=witness_key,source=source,desktop_state=source.snapshot["state"],
        witnessed_card_revision=witnessed_card_revision,read_live_scope=recheck,deadline=deadline)
