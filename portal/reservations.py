"""C64 Portal-side reservation authority; opt-in, no Desktop/sync listener.

Only a verified C16 grant can create digital_ready. No timeout or browser
operation can transfer ownership back to Desktop. The closing ACK/release
integration requires a trusted durable common sync ACK lookup; no default exists.
"""
import hashlib
from datetime import datetime, timezone
from uuid import uuid4
from dataclasses import dataclass

from .domain_guard import require_domain

from .access_policy import AccessPolicy, DigitalLoanStatus, DIGITAL, Freshness, require, uuid
from .card_assignments import CardAssignments, GRANT_KEYS, ENVELOPE, TYPES, _load, _pack, _revision
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .sync_identity import journal_peer, bound_stream
from .assignment_sync import validate_portal_event
from . import content_profile as profile
from .contract_version import V2, service_day


def _time_from_evidence(evidence):
    return datetime.fromtimestamp(evidence.expires_at, timezone.utc)


@dataclass(frozen=True)
class ClosingAckEvidence:
    """Trusted adapter result from authenticated durable ACK/restore journal.

    Exact A05 ACK bytes and both installation identities are bound. Merely
    parsing a caller-supplied ACK, or reconstructing it from P's outbox, is
    explicitly not a valid implementation of verify_closing_ack.
    """
    installation_id: str
    peer_id: str
    epoch_id: str
    ack: bytes
    freshness: Freshness


class Reservations(CardAssignments):
    """Use as the common authority of C16/B11/B62 on one SQLite connection.

    stream_id is trusted installation configuration, not browser input. This
    local outbox must not be sent until D/P pairing and the common sync
    transport can verify and adopt its stream. No automatic stream rotation.
    """
    _event_types = TYPES | {"reservation.fence", "digital.revoke", "reservation.release", "physical.retain.result"}
    _claim_keys = {"card_id", "card_revision", "projection_revision",
                   "generation", "idempotency_key"}

    def __init__(self, db, accounts, *, authority, stream_id, clock=None):
        super().__init__(db, accounts, authority=authority, clock=clock)
        self._stream_id = uuid(stream_id)

    def _latest(self, card):
        require_domain(self._db)
        return self._db.execute("""SELECT generation,handover_id,card_revision,
            projection_revision,state FROM c64_reservations
            WHERE card_id=? ORDER BY generation DESC LIMIT 1""", (uuid(card),)).fetchone()

    def _project(self, data, old, *, digital):
        latest = self._latest(data["card_id"])
        require(latest is None or latest[4] == "in_box")
        # A migrated C16-only digital generation is not proved released.
        require(latest is not None or old is None or old[1] != DIGITAL)
        if digital and latest is not None:
            require(_revision(data["generation"]) > latest[0])
        return super()._project(data, old, digital=digital)

    def _allow_physical_projection(self, old, data):
        if super()._allow_physical_projection(old,data):
            return True
        latest = self._latest(data["card_id"])
        return old[2] == 0 and latest is not None and latest[4] == "in_box"

    def _allow_inactive_invalidation(self, old, data):
        latest = self._latest(data["card_id"])
        return (old[1] == DIGITAL and latest is not None and latest[4] == "in_box"
                and old[0] == _load(old[4])["projection_revision"])

    def _grant(self, data, old, evidence):
        latest = self._latest(data["card_id"])
        require(latest is None or (latest[4] == "in_box" and data["generation"] > latest[0]))
        require(old is not None)
        original = self._source.projection_freshness(old[4])
        self._fresh(original)
        accepted = super()._grant(data, old, evidence)
        self._db.execute("INSERT INTO c64_reservations VALUES (?,?,?,?,?,?)",
                         (data["card_id"], data["generation"], data["handover_id"],
                          data["card_revision"], data["projection_revision"], "digital_ready"))
        proofs = (original, *accepted)
        self._fresh_all((evidence.freshness, *proofs))
        return proofs

    def card(self, card_id):
        proof = super().card(card_id)
        if proof.payload["scope"] == DIGITAL:
            data = proof.payload
            self._policy()._grant(proof, data)
            row = self._latest(card_id)
            require(row is not None and row[:4] == (
                data["generation"], data["handover_id"], data["card_revision"],
                data["projection_revision"]) and row[4] in ("digital_ready", "digital_issued"))
        return proof

    def _loan_row(self, loan):
        require_domain(self._db)
        cursor = self._db.execute("SELECT * FROM c64_loans WHERE loan_id=?", (uuid(loan),))
        row = cursor.fetchone()
        return None if row is None else dict(zip((x[0] for x in cursor.description), row))

    def digital_loan_status(self, loan_id):
        require(self._db.in_transaction)
        row = self._loan_row(loan_id)
        if row is None or row["active"] != 1:
            return None
        proof = self.card(row["card_id"])
        data = proof.payload
        require(self._latest(row["card_id"])[4] == "digital_issued"
                and row["generation"] == data["generation"])
        # Authoritative local ledger, NEVER the C16 assignment/read index.
        return DigitalLoanStatus(
            row["loan_id"], row["card_id"], row["publisher_id"], row["account_id"],
            data["card_revision"], row["loan_revision"], row["cycle_revision"],
            row["auth_revision"], row["issued_date"], row["cycle_start"], row["generation"],
            data["projection_revision"], data["handover_id"], True, False, proof.freshness)

    def _outbox_sources(self):
        # Even with C65 disabled or not installed as the authority, C64
        # MUST include its already durable events in the same P stream.
        sources = (("events","c64_outbox"),)
        if len(self._event_tables()) == 2:
            sources += (("c65_events","c65_outbox"),)
        return sources

    def _stream_high(self, identity):
        return max(self._db.execute("SELECT COALESCE(MAX(stream_sequence),0) FROM "+table+
            " WHERE installation_id=? AND peer_id=? AND security_epoch_id=? AND stream_id=?",
            identity).fetchone()[0] for table in self._event_tables())

    def _outgoing_tables(self, kind):
        return "events", "c64_outbox"

    def _append(self, kind, payload, request_id, operation_id, *, desktop_peer=None):
        require_domain(self._db)
        i, epoch = self._instance()
        pinned = journal_peer(self._db)
        stream = bound_stream(self._db,"portal")
        require(stream is None or stream == self._stream_id)
        peer = uuid(desktop_peer) if desktop_peer is not None else pinned
        require(peer is not None and peer != i and (pinned is None or pinned == peer))
        # A05 reverses installation/peer for P -> D.
        identity = (i, peer, epoch, self._stream_id)
        saved = self._db.execute("SELECT installation_id,peer_id,epoch_id,stream_id FROM c64_stream").fetchone()
        if saved is None:
            # Do not silently create a second P stream or adopt legacy history.
            require(not any(self._db.execute("SELECT 1 FROM "+table+" WHERE installation_id=? AND peer_id=?",
                                           (i,peer)).fetchone() for table in self._event_tables()))
            self._db.execute("INSERT INTO c64_stream VALUES (1,?,?,?,?)", identity)
        else:
            require(saved == identity)
        if desktop_peer is None:
            # Browser-originated logical operations must not reuse another
            # P operation/request, even across C64/C65 event types.
            require(not any(self._db.execute("SELECT 1 FROM "+table+
                " WHERE installation_id=? AND peer_id=? AND security_epoch_id=?"
                " AND (request_id=? OR operation_id=?)",(*identity[:3],request_id,operation_id)).fetchone()
                for table in self._event_tables()))
        sequence = self._stream_high(identity)+1
        _revision(sequence)
        event = dict(contract_version=self._contract_version, installation_id=i, peer_id=peer,
                     security_epoch_id=epoch, operation_id=uuid(operation_id),
                     request_id=uuid(request_id), occurred_at=self._clock().isoformat().replace("+00:00","Z"),
                     event_id=str(uuid4()), stream_id=self._stream_id, stream_sequence=sequence,
                     event_type=kind, payload_sha256=hashlib.sha256(_pack(payload)).hexdigest(),
                     payload=payload)
        # Validate the actual generated envelope and its exact A05 payload
        # inside the same savepoint as the caller's domain mutation.
        validate_portal_event(event,installation_id=i,peer_id=peer,
                              epoch_id=epoch,stream_id=self._stream_id,contract_version=self._contract_version)
        require(not self._event_exists(event["event_id"]))
        table, outbox = self._outgoing_tables(kind)
        columns = tuple(k for k in ENVELOPE if k != "payload")
        self._db.execute("INSERT INTO "+table+"("+",".join(columns)+") VALUES ("+
                         ",".join("?" for _ in columns)+")", tuple(event[k] for k in columns))
        self._db.execute("INSERT INTO "+outbox+" VALUES (?,?)", (event["event_id"], _pack(event)))
        return event

    def _require_policy(self, policy):
        require(type(policy) is AccessPolicy and policy._db is self._db and policy._authority is self)

    def _ready(self, policy, instance, card):
        proof, data = policy._card(card, instance)
        policy._grant(proof, data)
        require(self._latest(card)[4] == "digital_ready")
        require(not self._db.execute("SELECT 1 FROM c64_loans WHERE card_id=? AND active=1",
                                     (card,)).fetchone())
        # The index is not authority, but an inconsistent/legacy row is a
        # reason to deny instead of making a second loan.
        require(not self._db.execute("SELECT 1 FROM assignments WHERE card_id=? AND closed_at IS NULL",
                                     (card,)).fetchone())
        return proof, data

    def available(self, policy, session, *, final_checks=None):
        self._require_policy(policy)
        with self._atomic():
            actor, instance = policy._actor(session)
            account = self._accounts._binding(session.account_id)
            proofs = [actor.freshness]
            result, snapshots = [], []
            for (card,) in self._db.execute("""SELECT r.card_id FROM c64_reservations r
                JOIN c16_projections p ON p.card_id=r.card_id
                WHERE r.state='digital_ready' AND p.active=1 ORDER BY r.card_id""").fetchall():
                proof, data = self._ready(policy, instance, card)
                proofs.append(proof.freshness)
                snapshots.append((card,self._record(card),self._latest(card)))
                result.append({**policy._base(data), **{k:data[k] for k in
                    ("card_revision", "projection_revision", "generation")}})
            final, _ = policy._actor(session)
            proofs.append(final.freshness)
            def check():
                require(self._db.in_transaction and self._accounts._binding(session.account_id) == account)
                for card, record, reservation in snapshots:
                    require(self._record(card) == record and self._latest(card) == reservation)
                    self._no_active(card)
                return self._fresh_all(proofs)
            check()
            if final_checks is not None:
                final_checks.append(check)
            return {"cards": result}

    @classmethod
    def _claim_body(cls, raw):
        body = profile.loads(raw)
        require(type(body) is dict and body.keys() == cls._claim_keys)
        uuid(body["card_id"])
        profile.uuid(body["idempotency_key"], random=True)
        for key in ("card_revision", "projection_revision", "generation"):
            _revision(body[key])
        return body

    def _request(self, session, evidence):
        from .paired_beta_local_action import PairedBetaLocalAction
        if type(evidence) is PairedBetaLocalAction:
            require(self._contract_version == V2)
            evidence.verify(session, "cards.claim", peer=(journal_peer(self._db), session.installation_id,
                            session.epoch_id), stream_id=self._stream_id)
        else:
            require(type(evidence) is VerifiedEnvelope and evidence.contract_version == self._contract_version
                    and evidence.operation == "cards.claim"
                    and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                    == (session.installation_id, session.epoch_id, session.auth_revision))
        require(hashlib.sha256(evidence.body).hexdigest() == evidence.payload_sha256)
        uuid(evidence.request_id)
        uuid(evidence.operation_id)
        require(self._clock().timestamp() < evidence.expires_at)
        return self._claim_body(evidence.body)

    def _receipt(self, actor, evidence, data):
        row = self._db.execute("""SELECT request_id,operation_id,idempotency_key,payload_sha256,loan_id
            FROM c64_receipts WHERE account_id=? AND epoch_id=? AND
            (request_id=? OR operation_id=? OR idempotency_key=?)""",
            (actor.account_id, evidence.epoch_id, evidence.request_id, evidence.operation_id,
             data["idempotency_key"])).fetchall()
        if not row:
            return None
        require(len(row) == 1 and row[0][:4] == (evidence.request_id, evidence.operation_id,
                data["idempotency_key"], evidence.payload_sha256))
        return row[0][4]

    @staticmethod
    def _result(row):
        return {k: row[k] for k in ("loan_id", "card_id", "generation", "loan_revision", "cycle_revision")}

    def _retry_locked(self, policy, session, evidence, data, actor, loan, *, final_checks=None):
        status = self.digital_loan_status(loan)
        require(type(status) is DigitalLoanStatus
                and (status.account_id,status.publisher_id,status.auth_revision) ==
                    (actor.account_id,actor.publisher_id,actor.revision)
                and (status.card_id,status.card_revision,status.projection_revision,status.generation) ==
                    tuple(data[k] for k in ("card_id","card_revision","projection_revision","generation"))
                and (status.loan_revision,status.cycle_revision) == (1,1))
        final, _ = policy._actor(session)
        snapshot = self._loan_row(loan)
        account = self._accounts._binding(session.account_id)
        record = self._record(status.card_id)
        reservation = self._latest(status.card_id)
        assignment = self._db.execute("SELECT * FROM assignments WHERE loan_id=?", (loan,)).fetchone()
        def check():
            require(self._db.in_transaction and self._loan_row(loan) == snapshot
                    and self._accounts._binding(session.account_id) == account
                    and self._record(status.card_id) == record
                    and self._latest(status.card_id) == reservation
                    and self._db.execute("SELECT * FROM assignments WHERE loan_id=?", (loan,)).fetchone() == assignment)
            until = self._fresh_all((actor.freshness,status.freshness,final.freshness),
                                    expiry=_time_from_evidence(evidence))
            from .paired_beta_local_action import PairedBetaLocalAction
            if type(evidence) is PairedBetaLocalAction:
                until = min(until, evidence.verify(session, "cards.claim",
                    peer=(journal_peer(self._db), session.installation_id, session.epoch_id),
                    stream_id=self._stream_id))
            return until
        check()
        if final_checks is not None:
            final_checks.append(check)
        return self._result(snapshot)

    def retry(self, policy, session, evidence, *, final_checks=None):
        self._require_policy(policy)
        with self._atomic():
            data = self._request(session,evidence)
            actor, _ = policy._actor(session)
            loan = self._receipt(actor,evidence,data)
            require(loan is not None)
            return self._retry_locked(policy,session,evidence,data,actor,loan,final_checks=final_checks)

    def _claim_readiness(self, policy, session, actor, proof, data, loan, date):
        """Optional C17 readiness guard; C64 alone has no material authority."""
        return None

    def claim(self, policy, session, evidence, *, final_checks=None):
        self._require_policy(policy)
        with self._atomic():
            request = self._request(session,evidence)
            actor, instance = policy._actor(session)
            existing = self._receipt(actor,evidence,request)
            if existing is not None:
                return self._retry_locked(policy,session,evidence,request,actor,existing,final_checks=final_checks)
            from .storage import require_open_d21_admission
            require_open_d21_admission(self._db,session)
            card = request["card_id"]
            proof, data = self._ready(policy,instance,card)
            require(all(request[k] == data[k] for k in
                        ("card_revision","projection_revision","generation")))
            loan = str(uuid4())
            generation = request["generation"]
            # UTC is the synthetic cycle-date policy. Real D calendar policy
            # remains an integration prerequisite, never inferred from browser.
            date = service_day(self._db,self._clock()).isoformat()
            readiness = self._claim_readiness(policy,session,actor,proof,data,loan,date)
            changed = self._db.execute("""UPDATE c64_reservations SET state='digital_issued'
                WHERE card_id=? AND generation=? AND handover_id=? AND card_revision=?
                  AND projection_revision=? AND state='digital_ready'""",
                (card,generation,data["handover_id"],data["card_revision"],
                 data["projection_revision"])).rowcount
            require(changed == 1)
            self._db.execute("""INSERT INTO c64_loans VALUES (?,?,?,?,?,?,1,1,?,?,1,NULL)""",
                             (loan,card,generation,actor.account_id,actor.publisher_id,
                              actor.revision,date,date))
            self._append("digital.claim", dict(card_id=card,generation=generation,loan_id=loan,
                publisher_id=actor.publisher_id,account_id=actor.account_id,
                loan_revision=1,cycle_revision=1,cycle_date=date),
                evidence.request_id,evidence.operation_id)
            self._db.execute("INSERT INTO c64_receipts VALUES (?,?,?,?,?,?,?)",
                (actor.account_id,evidence.epoch_id,evidence.request_id,evidence.operation_id,
                 request["idempotency_key"],evidence.payload_sha256,loan))
            final, _ = policy._actor(session)
            # C16 performs its own original status/projection/account deadline
            # rechecks after its last callback; do not call an adapter afterward.
            indexed = self.index_digital_loan(loan)
            require(type(indexed) is tuple)
            proofs = (actor.freshness,proof.freshness,final.freshness,*indexed)
            snapshot = (self._accounts._binding(session.account_id),self._record(card),
                        self._latest(card),self._loan_row(loan),
                        self._db.execute("SELECT * FROM assignments WHERE loan_id=?", (loan,)).fetchone())
            def check():
                require(self._db.in_transaction and snapshot == (
                    self._accounts._binding(session.account_id),self._record(card),
                    self._latest(card),self._loan_row(loan),
                    self._db.execute("SELECT * FROM assignments WHERE loan_id=?", (loan,)).fetchone()))
                readiness_proofs = readiness(True) if readiness is not None else ()
                until = self._fresh_all((*proofs,*readiness_proofs), expiry=_time_from_evidence(evidence))
                from .paired_beta_local_action import PairedBetaLocalAction
                if type(evidence) is PairedBetaLocalAction:
                    until = min(until, evidence.verify(session, "cards.claim",
                        peer=(journal_peer(self._db), session.installation_id, session.epoch_id),
                        stream_id=self._stream_id))
                return until
            check()
            if final_checks is not None:
                final_checks.append(check)
            return self._result(self._loan_row(loan))

    def _close_loan(self, row, payload, request_id, operation_id, *, desktop_peer=None, closed_at=None):
        require_domain(self._db)
        """One authoritative P closure; never surrender or release ownership."""
        card, generation, loan = row["card_id"], row["generation"], row["loan_id"]
        latest = self._latest(card)
        require(row["active"] == 1 and latest is not None
                and latest[0] == generation and latest[4] == "digital_issued"
                and self._loan_row(loan) == row
                and (payload["card_id"], payload["generation"], payload["loan_id"],
                     payload["expected_loan_revision"], payload["expected_cycle_revision"])
                    == (card, generation, loan, row["loan_revision"], row["cycle_revision"]))
        if self._contract_version == V2:
            # One server instant for the first successful closure, including revoke.
            # The event and assignment timestamp are persisted in the same TX.
            require("return_date" not in payload)
            closed_at = self._clock() if closed_at is None else closed_at
            returned_day = service_day(self._db,closed_at).isoformat()
            require(row["cycle_start"] <= returned_day
                    and (not payload["complete"] or
                         row["cycle_start"] <= payload["completion_date"] <= returned_day))
            payload = dict(payload,return_date=returned_day)
        else:
            require(closed_at is None and "return_date" not in payload)
        revision = _revision(row["loan_revision"] + 1)
        returned = self._append("digital.return", payload, request_id, operation_id,
                                desktop_peer=desktop_peer)
        require(self._db.execute("""UPDATE c64_loans SET active=0,loan_revision=?,return_event_id=?
            WHERE loan_id=? AND active=1 AND generation=? AND loan_revision=? AND cycle_revision=?""",
            (revision,returned["event_id"],loan,generation,row["loan_revision"],row["cycle_revision"])).rowcount == 1)
        require(self._db.execute("""UPDATE assignments SET closed_at=?,loan_revision=?
            WHERE loan_id=? AND card_id=? AND generation=? AND account_id=? AND publisher_id=?
              AND scope=? AND closed_at IS NULL""", ((self._clock() if closed_at is None else closed_at).isoformat(),revision,loan,
              card,generation,row["account_id"],row["publisher_id"],DIGITAL)).rowcount == 1)
        require(self._db.execute("""UPDATE c64_reservations SET state='digital_return_pending'
            WHERE card_id=? AND generation=? AND state='digital_issued'""", (card,generation)).rowcount == 1)
        return returned, revision

    def _extra_event(self, event, evidence):
        require_domain(self._db)
        # C16 has already handled byte-exact event duplicates. A different
        # event reusing a request or operation identity is a conflict, not a
        # second command; the receipt shares the incoming event transaction.
        self._db.execute("INSERT INTO c64_commands VALUES (?,?,?,?)",
                         (event["request_id"],event["operation_id"],event["event_id"],event["payload_sha256"]))
        if event["event_type"] == "physical.retain.result":
            p = event["payload"]
            receipt = self._db.execute("SELECT event_id,loan_id FROM d22_action_receipts "
                "WHERE request_id=? AND kind='physical.retain.request'",(p["source_request_id"],)).fetchone()
            require(receipt is not None and receipt[1] == p["loan_id"])
            original = self._proof_event(receipt[0])
            payload = original["payload"]
            require(original["payload_sha256"] == p["source_payload_sha256"]
                    and payload["card_id"] == p["card_id"])
            if p["status"] == "committed":
                require(p["reason_code"] == "none" and
                        p["committed_loan_revision"] == payload["expected_loan_revision"]+1 and
                        p["committed_cycle_revision"] == payload["expected_cycle_revision"]+1)
            else:
                require(p["status"] == "rejected" and p["reason_code"] != "none")
            self._db.execute("INSERT INTO d24_physical_results VALUES(?,?,?,?)",
                (p["source_request_id"],p["source_payload_sha256"],event["event_id"],_pack(event)))
            self._fresh(evidence.freshness)
            return ()
        data = event["payload"]
        card, generation = uuid(data["card_id"]), _revision(data["generation"])
        latest = self._latest(card)
        source = dict(source_request_id=event["request_id"],source_payload_sha256=event["payload_sha256"],
                      card_id=card,generation=generation)
        def append(kind,payload):
            return self._append(kind,payload,event["request_id"],event["operation_id"],
                                desktop_peer=event["installation_id"])
        proofs = ()
        if event["event_type"] == "reservation.fence":
            require(data.keys() == {"card_id","generation","handover_id"})
            handover = uuid(data["handover_id"])
            source["handover_id"] = handover
            record = self._record(card)
            if latest is None or (latest[4] == "in_box" and generation > latest[0]):
                # Legacy grants cannot be assumed unused. A previously released
                # generation is historical; a new pending projection must match.
                if record is not None and record[1] == DIGITAL:
                    old = _load(record[4])
                    if latest is None or old["generation"] > latest[0]:
                        require(record[5] is None and
                                (old["generation"],old["handover_id"]) == (generation,handover))
                self._db.execute("INSERT INTO c64_reservations VALUES (?,?,?,NULL,NULL,'ownership_unresolved')",
                                 (card,generation,handover))
                result = dict(status="fenced",tombstone=True)
            elif latest[:2] != (generation,handover):
                result = dict(status="rejected",reason="conflict")
            elif latest[4] == "digital_ready":
                self._db.execute("UPDATE c64_reservations SET state='ownership_unresolved' WHERE card_id=? AND generation=?",
                                 (card,generation))
                result = dict(status="fenced",tombstone=True)
            elif latest[4] == "digital_issued":
                active = self._db.execute("SELECT loan_id FROM c64_loans WHERE card_id=? AND generation=? AND active=1",
                                          (card,generation)).fetchone()
                require(active is not None)
                result = dict(status="active_loan",loan_id=active[0])
            else:
                result = dict(status="rejected",reason="conflict" if latest[4] == "digital_return_pending" else "generation_fenced")
            response = append("reservation.fence.result",{**source,**result})
            if result["status"] == "fenced":
                self._db.execute("INSERT INTO c64_closures VALUES (?,?,?,'unused_fence',NULL,NULL)",
                                 (card,generation,response["event_id"]))
        elif event["event_type"] == "reservation.release":
            proofs = self._release(event,evidence)
        elif event["event_type"] == "digital.revoke":
            require(data.keys() == {"card_id","generation","loan_id","reason"})
            loan = uuid(data["loan_id"])
            source["loan_id"] = loan
            row = self._loan_row(loan)
            if latest is None or latest[0] != generation:
                result = dict(status="rejected",reason="generation_fenced")
            elif row is None or (row["card_id"],row["generation"]) != (card,generation):
                result = dict(status="rejected",reason="wrong_loan")
            elif row["active"] == 1:
                returned, revision = self._close_loan(row, dict(card_id=card,generation=generation,loan_id=loan,
                    expected_loan_revision=row["loan_revision"],expected_cycle_revision=row["cycle_revision"],
                    complete=False,revoke_request_id=event["request_id"]),
                    event["request_id"], event["operation_id"], desktop_peer=event["installation_id"])
                result = dict(status="closed",return_event_id=returned["event_id"],
                              return_sequence=returned["stream_sequence"],final_loan_revision=revision)
            else:
                require(latest[4] in ("digital_return_pending","ownership_unresolved","in_box"))
                original = self._db.execute("SELECT envelope FROM c64_outbox WHERE event_id=?",
                                            (row["return_event_id"],)).fetchone()
                require(original is not None)
                returned = _load(original[0])
                result = dict(status="already_closed",return_event_id=returned["event_id"],
                              return_sequence=returned["stream_sequence"],final_loan_revision=row["loan_revision"])
            append("digital.revoke.result",{**source,**result})
        else:
            require(False)
        self._fresh_all((evidence.freshness,*proofs))
        return proofs

    def _verified_ack(self, ack):
        require(type(ack) is dict and ack.keys() == {"stream_id","security_epoch_id",
            "contiguous_sequence","committed_watermark","commit_id"})
        i, epoch = self._instance()
        saved = self._db.execute("SELECT installation_id,peer_id,epoch_id,stream_id FROM c64_stream").fetchone()
        require(saved is not None and saved[0] == i and saved[2:] == (epoch,uuid(ack["stream_id"]))
                and ack["security_epoch_id"] == epoch)
        w = _revision(ack["contiguous_sequence"])
        require(w == _revision(ack["committed_watermark"]))
        uuid(ack["commit_id"])
        # P must actually have a complete durable prefix; an ACK-shaped
        # payload or max(sequence) alone cannot establish D commit.
        sources = self._outbox_sources()
        parts = ["SELECT e.stream_sequence FROM "+table+" e JOIN "+outbox+""" o ON o.event_id=e.event_id
            WHERE e.installation_id=? AND e.peer_id=? AND e.security_epoch_id=? AND e.stream_id=?
            AND e.stream_sequence BETWEEN 1 AND ?""" for table,outbox in sources]
        count, distinct = self._db.execute("SELECT count(*),count(DISTINCT stream_sequence) FROM ("+
            " UNION ALL ".join(parts)+")",(*saved,w)*len(sources)).fetchone()
        require(count == distinct == w)
        raw = _pack(ack)
        verify = getattr(self._source,"verify_closing_ack",None)
        require(callable(verify))
        proof = verify(raw)
        require(type(proof) is ClosingAckEvidence and
                (proof.installation_id,proof.peer_id,proof.epoch_id,proof.ack) == (*saved[:3],raw))
        self._fresh(proof.freshness)
        return proof.freshness

    def _closure(self, card, generation):
        return self._db.execute("""SELECT proof_event_id,proof_kind,surrender_ack,release_event_id
            FROM c64_closures WHERE card_id=? AND generation=?""",(card,generation)).fetchone()

    def _proof_event(self, event_id):
        uuid(event_id)
        rows = [row for _,outbox in self._outbox_sources()
                if (row := self._db.execute("SELECT envelope FROM "+outbox+" WHERE event_id=?",(event_id,)).fetchone()) is not None]
        require(len(rows) == 1)
        event = _load(rows[0][0])
        require(event["event_id"] == event_id)
        return event

    def _no_active(self, card):
        require(not self._db.execute("SELECT 1 FROM c64_loans WHERE card_id=? AND active=1",(card,)).fetchone())
        require(not self._db.execute("SELECT 1 FROM assignments WHERE card_id=? AND closed_at IS NULL",(card,)).fetchone())

    def surrender(self, card, generation, handover, ack):
        """Internal sync seam, never a browser route; outer caller commits.

        Each append advances the shared P stream. Other reservations require
        a subsequent exact ACK covering that new prefix, not this old ACK.
        """
        with self._atomic():
            latest = self._latest(uuid(card))
            require(latest is not None and latest[:2] == (_revision(generation),uuid(handover)))
            self._no_active(card)
            fresh = self._verified_ack(ack)
            existing = self._closure(card,generation)
            if existing is not None:
                require(existing[1] == "surrender" and existing[2] == _pack(ack))
                result = self._proof_event(existing[0])
                self._fresh(fresh)
                return result
            require(latest[4] == "digital_return_pending")
            # Require the complete shared C64/C65 P prefix to be durably
            # acknowledged. Administrative IB decisions need not be complete.
            saved = self._db.execute("SELECT installation_id,peer_id,epoch_id,stream_id FROM c64_stream").fetchone()
            high = self._stream_high(saved)
            require(high == ack["committed_watermark"])
            require(self._db.execute("SELECT 1 FROM c64_loans WHERE card_id=? AND generation=? AND active=0",
                                     (card,generation)).fetchone() is not None)
            event = self._append("reservation.surrender",dict(card_id=card,generation=generation,
                handover_id=handover,closing_stream_id=ack["stream_id"],
                closing_watermark=ack["committed_watermark"],closing_commit_id=ack["commit_id"],
                tombstone=True),str(uuid4()),str(uuid4()))
            self._db.execute("INSERT INTO c64_closures VALUES (?,?,?,'surrender',?,NULL)",
                             (card,generation,event["event_id"],_pack(ack)))
            self._db.execute("UPDATE c64_reservations SET state='ownership_unresolved' WHERE card_id=? AND generation=?",
                             (card,generation))
            self._fresh(fresh)
            return event

    def _release(self, event, evidence):
        data = event["payload"]
        require(data.keys() == {"card_id","generation","handover_id","closing_watermark","target",
                "proof_event_id","proof_kind","closing_stream_id","closing_commit_id"} and data["target"] == "in_box")
        card,generation = data["card_id"],data["generation"]
        latest = self._latest(card)
        require(latest is not None and latest[:2] == (generation,uuid(data["handover_id"]))
                and latest[4] == "ownership_unresolved")
        closure = self._closure(card,generation)
        require(closure is not None and closure[:2] == (uuid(data["proof_event_id"]),data["proof_kind"])
                and closure[3] is None)
        proof = self._proof_event(closure[0])
        require(proof["event_type"] == ("reservation.surrender" if closure[1] == "surrender" else "reservation.fence.result")
                and proof["payload"]["tombstone"] is True)
        require(proof["payload"]["card_id"] == card and proof["payload"]["generation"] == generation
                and proof["payload"]["handover_id"] == data["handover_id"] and
                proof["stream_id"] == data["closing_stream_id"] and
                _revision(data["closing_watermark"]) >= proof["stream_sequence"])
        self._no_active(card)
        fresh = self._verified_ack(dict(stream_id=data["closing_stream_id"],security_epoch_id=event["security_epoch_id"],
            contiguous_sequence=data["closing_watermark"],committed_watermark=data["closing_watermark"],
            commit_id=data["closing_commit_id"]))
        self._fresh(evidence.freshness)
        self._fresh(fresh)
        # This is a projection of D's verified committed box ownership, not
        # a P instruction that releases physical stock. Preserve every tombstone.
        self._db.execute("UPDATE c64_closures SET release_event_id=? WHERE card_id=? AND generation=?",
                         (event["event_id"],card,generation))
        self._db.execute("UPDATE c64_reservations SET state='in_box' WHERE card_id=? AND generation=?",
                         (card,generation))
        old = self._record(card)
        if old is not None and old[1] == DIGITAL and _load(old[4])["generation"] == generation:
            self._db.execute("UPDATE c16_projections SET active=0 WHERE card_id=?",(card,))
        self._fresh_all((evidence.freshness,fresh))
        return (fresh,)

    def routes(self):
        def available_body(raw):
            return profile.loads(raw) == {}
        def guarded(method):
            def call(policy,session,evidence):
                checks = []
                if method == self.available:
                    require(available_body(evidence.body))
                    result = method(policy,session,final_checks=checks)
                else:
                    result = method(policy,session,evidence,final_checks=checks)
                def check():
                    return min(verify() for verify in checks)
                return ProtectedResult(result, check)
            return call
        def claim_body(raw):
            self._claim_body(raw)
            return True
        available = guarded(self.available)
        return {**super().routes(), "cards.available": Route(available_body,available,available),
                "cards.claim": Route(claim_body,guarded(self.claim),guarded(self.retry))}
