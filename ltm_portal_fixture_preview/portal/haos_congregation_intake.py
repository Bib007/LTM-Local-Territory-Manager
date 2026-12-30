"""Private first common-card intake. Not mounted on the normal HAOS listener."""
from contextvars import ContextVar
from datetime import datetime, timedelta
from hashlib import sha256
import json
from time import monotonic

from .access_policy import emergency_stopped, require, uuid
from .assignment_inbox import SyntheticInbox, _digest
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .congregation_card_delivery import CongregationCardDelivery
from .domain_guard import require_domain
from .haos_card_front import verify_front_only
from .haos_card_source import ReviewedCardSource
from .haos_congregation_reservation import (
    checked_congregation_grant, decode_congregation_offer, encode_congregation_reservation,
)
from .haos_deployment import _unique
from .haos_targeted_intake import _CongregationIntake


class CongregationCardSource(ReviewedCardSource):
    @classmethod
    def from_offer(cls, raw, offer, *, registry, binding, credential_id, slot, scope, acknowledged=False):
        require(type(raw) is bytes and 0 < len(raw) <= MAX_SYNC and type(acknowledged) is bool)
        snapshot = json.loads(raw, object_pairs_hook=_unique)
        require(type(snapshot) is dict and _pack(snapshot) == raw)
        fields = {"state", "events", "cards", "credential_id", "desktop_pin", "portal_pin",
            "inbound", "ib_decisions", "ib_updates", "directory_admin", "directory_delivery_commit"}
        from .haos_congregation_member import MAX_COMMON_SEQUENCE

        commits = snapshot.get("common_member_commits",[])
        extended = "common_member_commits" in snapshot
        require(type(commits) is list and len(commits) <= MAX_COMMON_SEQUENCE-4)
        require(not extended or acknowledged)
        previous = snapshot.get("legacy_predecessor")
        if "legacy_predecessor" in snapshot:
            fields.add("legacy_predecessor")
            require(type(previous) is dict and previous.keys() == {"offer","commit_id","claim"}
                    and not extended)
            uuid(previous["commit_id"])
            if acknowledged:
                fields.add("common_delivery_commit")
                uuid(snapshot["common_delivery_commit"])
        if extended:
            fields.add("common_member_commits")
            require(len(commits) > 0)
            for commit in commits:
                uuid(commit)
        require(snapshot.keys() == fields)
        require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
        uuid(snapshot["directory_delivery_commit"])
        audience, batch = decode_congregation_offer(offer)
        audience.match_current_scope(scope, card_pair=binding)
        audience_bytes = encode_congregation_reservation(audience)
        alternate=batch["from_sequence"]==3
        require(not alternate or previous is None)
        first,last = (5,7) if previous is not None else (3,5) if alternate else (2,4)
        legacy = None
        cards = [[audience.card_id,"reserved",audience.card_revision,audience.projection_revision]]
        if previous is not None:
            from .haos_targeted_reservation import decode_targeted_offer

            legacy,old_batch = decode_targeted_offer(_pack(previous["offer"]))
            require((old_batch["from_sequence"],old_batch["to_sequence"]) == (2,4)
                    and (legacy.desktop_id,legacy.installation_id,legacy.epoch_id) == binding.identity()[:3]
                    and old_batch["stream_id"] == slot["desktop_stream"]
                    and legacy.card_id != audience.card_id and legacy.handover_id != audience.handover_id)
            require(snapshot["events"][1:4] == old_batch["events"])
            old_projection = old_batch["events"][1]["payload"]
            require(old_projection.get("ib_count",0) == 0 and not old_projection.get("ib_entries"))
            verify_front_only(old_projection["card"])
            cards.append([legacy.card_id,"reserved",legacy.card_revision,legacy.projection_revision])
        require((batch["from_sequence"],batch["to_sequence"]) == (first,last)
                and type(snapshot["events"]) is list
                and len(snapshot["events"]) == snapshot["state"]["stream_sequence"] == last+len(commits)
                and snapshot["events"][first-1:last] == batch["events"]
                and snapshot["state"]["targeted_tail_sha256"] == sha256(audience_bytes).hexdigest()
                and snapshot["cards"] == sorted(cards))
        auth = snapshot["events"][1 if alternate else 0]
        body = auth["payload"]
        # The sponsoring member is initial receipt evidence, never the audience.
        require(auth["event_type"] == "authorization.snapshot" and body["enabled"] is True
                and body["role"] == "publisher")
        if not acknowledged:
            require((body["account_id"],body["publisher_id"],body["group_id"],body["role"])
                    == (scope.account_id,scope.publisher_id,scope.group_id,scope.role))
        for key in ("account_id","publisher_id","group_id"):
            uuid(body[key])
        members = [(body["account_id"],body["publisher_id"])]
        admins = [auth["event_id"]]
        if alternate:
            original=snapshot["events"][0]
            previous_body=original["payload"]
            require(original["event_type"]=="authorization.snapshot"
                    and original["stream_sequence"]==1 and auth["stream_sequence"]==2
                    and previous_body["auth_revision"]==body["auth_revision"]==2
                    and previous_body["role"]=="publisher" and previous_body["enabled"] is True
                    and all(previous_body[k]!=body[k] for k in ("account_id","publisher_id")))
            members.append((uuid(previous_body["account_id"]),uuid(previous_body["publisher_id"])))
            admins.append(original["event_id"])
        for index,extra in enumerate(snapshot["events"][last:],start=last+1):
            member = extra["payload"]
            require(extra["event_type"] == "authorization.snapshot" and extra["stream_sequence"] == index
                    and member["auth_revision"] == 2 and member["enabled"] is True and member["role"] == "publisher"
                    and all(uuid(member["account_id"]) != a and uuid(member["publisher_id"]) != p for a,p in members))
            uuid(member["group_id"])
            members.append((member["account_id"],member["publisher_id"]))
            admins.append(extra["event_id"])
        require(sorted(snapshot["directory_admin"]) == sorted(admins))
        projection = batch["events"][1]["payload"]
        require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
        verify_front_only(projection["card"])
        start = registry.clock()
        window = registry.deadlines.capture(start,int(start)+5)
        source = cls(snapshot,window,registry=registry,binding=binding,credential_id=credential_id,
                     desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
                     accounts=members,ib_enabled=False)
        source.audience,source.batch,source.offer = audience,batch,offer
        source.scope,source.audience_bytes = scope,audience_bytes
        source.acknowledged = acknowledged
        source.sponsor_sequence=2 if alternate else 1
        source.history_watermark = last+len(commits)
        source.previous_target = legacy
        source.previous_offer = previous
        source.previous_outbound = 1 if legacy is not None else 0
        return source

    def audience_under_witness(self, marker):
        from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

        require(type(marker) is PairMarker and marker._writer_role == "portal"
                and marker._desktop_offer == _pointer("desktop",self.snapshot["state"]))
        self.check()
        return checked_congregation_grant(self.audience_bytes,batch=self.batch,card_pair=self.binding,
            scope=self.scope,witnessed_digest=self.snapshot["state"]["targeted_tail_sha256"],freshness=self.freshness)


def _stored_offer(db, audience):
    from .storage import congregation_offer_table

    if not congregation_offer_table(db):
        return None
    return db.execute("""SELECT offer_sha256 FROM d21_congregation_offers
        WHERE card_id=? AND generation=?""",(audience.card_id,audience.generation)).fetchone()


def _check_preserved_predecessor(db, source):
    """The earlier reservation remains addressed; the new grant is a different card."""
    old = getattr(source,"previous_target",None)
    previous = getattr(source,"previous_offer",None)
    if old is None:
        return
    check_active_addressed_claim(db,old,source.portal_stream,source.snapshot["events"][1:4],
                                 expected_claim=previous["claim"],expected_commit=previous["commit_id"])


def check_active_addressed_claim(db, target, stream, grant_events, *, expected_claim=None, expected_commit=None):
    """Match the original, still-active first addressed loan against the committed ledger."""
    from .haos_congregation_claim_progress import check_common_claim_events

    old = target
    require(len(grant_events)==3)
    receipts = [_CongregationIntake._desktop_receipt(db,event["stream_sequence"]) for event in grant_events]
    require(all(row is not None and row[:2]==(event["event_id"],_digest(event))
                for row,event in zip(receipts,grant_events)))
    require(all(row[2]==receipts[0][2] for row in receipts))
    if expected_commit is not None:
        require(receipts[0][2]==expected_commit)
    raw, = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON e.event_id=o.event_id
        WHERE e.stream_id=? AND e.stream_sequence=1""",(stream,)).fetchone() or (None,)
    require(raw is not None and (expected_claim is None or _pack(expected_claim)==raw))
    claim = check_common_claim_events([json.loads(raw)],audience=old,
                account_id=old.account_id,publisher_id=old.publisher_id,stream=stream)
    data = claim["payload"]
    require(db.execute("""SELECT account_id,publisher_id,group_id,authorization_revision FROM c64_reservation_recipients
        WHERE card_id=? AND generation=?""",(old.card_id,old.generation)).fetchone()
        == (old.account_id,old.publisher_id,old.group_id,old.authorization_revision))
    require(db.execute("""SELECT handover_id,card_revision,projection_revision,state FROM c64_reservations
        WHERE card_id=? AND generation=?""",(old.card_id,old.generation)).fetchone()
        == (old.handover_id,old.card_revision,old.projection_revision,"digital_issued"))
    require(db.execute("""SELECT card_id,generation,account_id,publisher_id,auth_revision,
        loan_revision,cycle_revision,active FROM c64_loans WHERE loan_id=?""",(data["loan_id"],)).fetchone()
        == (old.card_id,old.generation,old.account_id,old.publisher_id,old.authorization_revision,1,1,1))
    require(db.execute("""SELECT card_id,generation,account_id,publisher_id,auth_revision,loan_revision,cycle_revision
        FROM assignments WHERE loan_id=? AND closed_at IS NULL""",(data["loan_id"],)).fetchone()
        == (old.card_id,old.generation,old.account_id,old.publisher_id,old.authorization_revision,1,1))
    require(_stored_offer(db,old) is None)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 26:
        # A verified schema 26 cannot contain group deliveries. The absence
        # must still agree with its sealed schema; do not skip a present table.
        require(db.execute("SELECT 1 FROM sqlite_schema WHERE name='c64_shared_groups'").fetchone() is None)
    else:
        require(db.execute("SELECT 1 FROM c64_shared_groups WHERE card_id=? AND generation=?",
                           (old.card_id,old.generation)).fetchone() is None)
    return claim


def _upgrade_common_card_schema(db):
    """Apply one additive migration inside the already guarded grant write."""
    from .contract_version import V2, fixture_contract
    from .storage import _execute_script, _journal, _scripts, _validate

    require_domain(db)
    require(db.in_transaction)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version >= 27:
        return
    require(version == 26 and fixture_contract(db) == V2)
    scripts = _scripts(V2)
    _validate(db,scripts,26)
    _execute_script(db,scripts[26])
    db.execute("INSERT INTO schema_migrations VALUES (?,?)",_journal(scripts,27)[-1])
    db.execute("PRAGMA user_version=27")
    _validate(db,scripts,27)
    require(db.in_transaction)


class _CongregationReceiptDelivery(CongregationCardDelivery):
    """Persist audience and grant together in the same sealed D21 transaction."""
    def _grant(self, data, old, evidence):
        from .storage import _D21_CONGREGATION_OFFERS, congregation_offer_table

        require_domain(self._db)
        source = self._source
        require(type(source) is CongregationCardSource and _stored_offer(self._db,source.audience) is None)
        _upgrade_common_card_schema(self._db)
        proofs = super()._grant(data,old,evidence)
        if not congregation_offer_table(self._db):
            self._db.execute(_D21_CONGREGATION_OFFERS)
        self._db.execute("INSERT INTO d21_congregation_offers VALUES (?,?,?)",
                         (source.audience.card_id,source.audience.generation,sha256(source.offer).hexdigest()))
        return proofs


class CongregationCardIntake(_CongregationIntake):
    """Separate wire capability; never accept an unscoped or group request."""
    def __init__(self, *, marker, **kwargs):
        self._common_marker = marker
        self._common = ContextVar("ltm_private_congregation_offer",default=None)
        super().__init__(marker=marker,trusted_recipient=lambda *_: None,**kwargs)

    def receive(self, raw, *, endpoint, connection, source):
        context = self._common.get()
        require(endpoint == "/v1/sync/exchange" and context is not None
                and source is context[0] and connection is context[1])
        return SyntheticInbox.receive(self,raw,endpoint=endpoint,connection=connection,source=source)

    def receive_congregation(self, request, offer, *, connection, source, read_live_scope, deadline):
        require(type(source) is CongregationCardSource and not source.acknowledged
                and source._registry is self.registry
                and (source.binding,source.credential_id) == (self.binding,self.credential_id)
                and source.offer == offer and self._common.get() is None and callable(read_live_scope)
                and connection is not None)
        auth = source.snapshot["events"][source.sponsor_sequence-1]["payload"]
        issued,expires = (datetime.fromisoformat(auth[k].replace("Z","+00:00"))
                          for k in ("issued_at","expires_at"))

        def check():
            require(monotonic() < deadline and issued <= self.clock()
                    and timedelta(0) < expires-issued <= timedelta(seconds=60)
                    and read_live_scope() == source.scope)
            # The acknowledged original receipt below establishes identity.
            # Only the current paired account lookup and witness constrain
            # the lifetime of this new atomic operation.
            source.audience_under_witness(self._common_marker)
            return source.check()

        token = self._common.set((source,connection,check))
        try:
            with self._common_marker.desktop_offer(source.snapshot["state"]):
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                check()
                receipt = self._committed_receipt(request,response,connection=connection,offer=offer)
                check()
                return response,receipt
        finally:
            self._common.reset(token)

    def _proof(self, source, window):
        locked,_,check = self._common.get()
        require(source is locked)
        return min(check(),super()._proof(source,window))

    def _check_incoming_context(self, db, message, source):
        locked,_,check = self._common.get()
        version = db.execute("PRAGMA user_version").fetchone()[0]
        require(source is locked and version >= 26 and not emergency_stopped(db) and message["endpoint"] == "/v1/sync/exchange" and message["body"] == {
                    "batch":source.batch,"max_events":1,"receive_after":{"stream_id":self.portal_stream,
                        "sequence":source.previous_outbound}})
        watermark, = db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()
        before,after = source.batch["from_sequence"]-1,source.batch["to_sequence"]
        require(watermark in (before,after) and (version >= 27 or watermark == before))
        _check_preserved_predecessor(db,source)
        auth = source.snapshot["events"][source.sponsor_sequence-1]
        if source.sponsor_sequence==2:
            old=source.snapshot["events"][0]
            history=self._desktop_receipt(db,1)
            require(history is not None and history[:2]==(old["event_id"],_digest(old)))
        require(self._desktop_receipt(db,source.sponsor_sequence) == (auth["event_id"],_digest(auth),
                                                source.snapshot["directory_delivery_commit"]))
        event = auth["payload"]
        require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
            m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
            JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
            (event["account_id"],)).fetchone() ==
            (event["publisher_id"],event["auth_revision"],1,event["role"],event["group_id"],
             "active",0,event["group_id"]))
        expected = (sha256(source.offer).hexdigest(),) if watermark == after else None
        require(_stored_offer(db,source.audience) == expected)
        if watermark == before:
            from .assignment_inbox import portal_outbox_high
            from .storage import require_open_d21_recipient

            if source.previous_target is not None:
                require(portal_outbox_high(db,self.binding,self.portal_stream) == source.previous_outbound)

            require_open_d21_recipient(db,event["account_id"],self.binding.epoch_id)
        check()

    def _api(self, db, accounts, source, *, material=False):
        locked,_,check = self._common.get()
        require(source is locked)

        def grant_for(*key):
            check()
            grant = source.audience_under_witness(self._common_marker)
            require(key == (grant.card_id,grant.generation,grant.handover_id,
                            grant.card_revision,grant.projection_revision))
            return grant

        return _CongregationReceiptDelivery(db,accounts,authority=source,stream_id=self.portal_stream,
                                           clock=self.clock,congregation_grant_for=grant_for)

    def _receipt_scope(self, db, offer, batch):
        source,_,check = self._common.get()
        require(source.offer == offer and source.batch == batch
                and _stored_offer(db,source.audience) == (sha256(offer).hexdigest(),))
        check()
        return "congregation_offer_sha256"
