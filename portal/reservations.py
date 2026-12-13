"""C64 Portal-side reservation authority; opt-in, no Desktop/sync listener.

Only a verified C16 grant can create digital_ready. No timeout or browser
operation can transfer ownership back to Desktop. The closing ACK/release
integration is intentionally absent until a durable common sync journal exists.
"""
import hashlib
from uuid import uuid4

from .access_policy import AccessPolicy, DigitalLoanStatus, DIGITAL, require, uuid
from .card_assignments import CardAssignments, GRANT_KEYS, ENVELOPE, TYPES, _load, _pack, _revision
from .content_transport import Route, VerifiedEnvelope
from . import content_profile as profile


class Reservations(CardAssignments):
    """Use as the common authority of C16/B11/B62 on one SQLite connection.

    stream_id is trusted installation configuration, not browser input. This
    local outbox must not be sent until D/P pairing and the common sync
    transport can verify and adopt its stream. No automatic stream rotation.
    """
    _event_types = TYPES | {"reservation.fence", "digital.revoke"}
    _claim_keys = {"card_id", "card_revision", "projection_revision",
                   "generation", "idempotency_key"}

    def __init__(self, db, accounts, *, authority, stream_id, clock=None):
        super().__init__(db, accounts, authority=authority, clock=clock)
        self._stream_id = uuid(stream_id)

    def _latest(self, card):
        return self._db.execute("""SELECT generation,handover_id,card_revision,
            projection_revision,state FROM c64_reservations
            WHERE card_id=? ORDER BY generation DESC LIMIT 1""", (uuid(card),)).fetchone()

    def _project(self, data, old, *, digital):
        # Until a verified release exists, neither another generation nor a
        # physical replacement may adopt this card. No implicit D ownership.
        require(self._latest(data["card_id"]) is None)
        super()._project(data, old, digital=digital)

    def _grant(self, data, old, evidence):
        require(self._latest(data["card_id"]) is None)
        require(old is not None)
        original = self._source.projection_freshness(old[4])
        self._fresh(original)
        super()._grant(data, old, evidence)
        self._db.execute("INSERT INTO c64_reservations VALUES (?,?,?,?,?,?)",
                         (data["card_id"], data["generation"], data["handover_id"],
                          data["card_revision"], data["projection_revision"], "digital_ready"))
        self._fresh(original)
        self._fresh(evidence.freshness)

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

    def _append(self, kind, payload, request_id, operation_id, *, desktop_peer=None):
        i, epoch = self._instance()
        pinned = self._db.execute("SELECT peer_id FROM c16_source").fetchone()
        peer = uuid(desktop_peer) if desktop_peer is not None else (pinned[0] if pinned else None)
        require(peer is not None and peer != i and (pinned is None or pinned == (peer,)))
        # A05 reverses installation/peer for P -> D.
        identity = (peer, i, epoch, self._stream_id)
        saved = self._db.execute("SELECT installation_id,peer_id,epoch_id,stream_id FROM c64_stream").fetchone()
        if saved is None:
            # Do not silently create a second P stream or adopt legacy history.
            require(not self._db.execute("SELECT 1 FROM events WHERE installation_id=? AND peer_id=?",
                                         (peer, i)).fetchone())
            self._db.execute("INSERT INTO c64_stream VALUES (1,?,?,?,?)", identity)
        else:
            require(saved == identity)
        sequence = self._db.execute("""SELECT COALESCE(MAX(stream_sequence),0)+1 FROM events
            WHERE installation_id=? AND peer_id=? AND security_epoch_id=? AND stream_id=?""",
            identity).fetchone()[0]
        _revision(sequence)
        event = dict(contract_version="1.0.0", installation_id=peer, peer_id=i,
                     security_epoch_id=epoch, operation_id=uuid(operation_id),
                     request_id=uuid(request_id), occurred_at=self._clock().isoformat().replace("+00:00","Z"),
                     event_id=str(uuid4()), stream_id=self._stream_id, stream_sequence=sequence,
                     event_type=kind, payload_sha256=hashlib.sha256(_pack(payload)).hexdigest(),
                     payload=payload)
        columns = tuple(k for k in ENVELOPE if k != "payload")
        self._db.execute("INSERT INTO events("+",".join(columns)+") VALUES ("+
                         ",".join("?" for _ in columns)+")", tuple(event[k] for k in columns))
        self._db.execute("INSERT INTO c64_outbox VALUES (?,?)", (event["event_id"], _pack(event)))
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

    def available(self, policy, session):
        self._require_policy(policy)
        with self._atomic():
            actor, instance = policy._actor(session)
            proofs = [actor.freshness]
            result = []
            for (card,) in self._db.execute("""SELECT r.card_id FROM c64_reservations r
                JOIN c16_projections p ON p.card_id=r.card_id
                WHERE r.state='digital_ready' AND p.active=1 ORDER BY r.card_id""").fetchall():
                proof, data = self._ready(policy, instance, card)
                proofs.append(proof.freshness)
                result.append({**policy._base(data), **{k:data[k] for k in
                    ("card_revision", "projection_revision", "generation")}})
            final, _ = policy._actor(session)
            for fresh in (*proofs, final.freshness):
                self._fresh(fresh)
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
        require(type(evidence) is VerifiedEnvelope and evidence.operation == "cards.claim"
                and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                    == (session.installation_id, session.epoch_id, session.auth_revision)
                and hashlib.sha256(evidence.body).hexdigest() == evidence.payload_sha256)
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

    def _retry_locked(self, policy, session, evidence, data, actor, loan):
        status = self.digital_loan_status(loan)
        require(type(status) is DigitalLoanStatus
                and (status.account_id,status.publisher_id,status.auth_revision) ==
                    (actor.account_id,actor.publisher_id,actor.revision)
                and (status.card_id,status.card_revision,status.projection_revision,status.generation) ==
                    tuple(data[k] for k in ("card_id","card_revision","projection_revision","generation"))
                and (status.loan_revision,status.cycle_revision) == (1,1))
        final, _ = policy._actor(session)
        for fresh in (actor.freshness,status.freshness,final.freshness):
            self._fresh(fresh)
        require(self._clock().timestamp() < evidence.expires_at)
        return self._result(self._loan_row(loan))

    def retry(self, policy, session, evidence):
        self._require_policy(policy)
        with self._atomic():
            data = self._request(session,evidence)
            actor, _ = policy._actor(session)
            loan = self._receipt(actor,evidence,data)
            require(loan is not None)
            return self._retry_locked(policy,session,evidence,data,actor,loan)

    def claim(self, policy, session, evidence):
        self._require_policy(policy)
        with self._atomic():
            request = self._request(session,evidence)
            actor, instance = policy._actor(session)
            existing = self._receipt(actor,evidence,request)
            if existing is not None:
                return self._retry_locked(policy,session,evidence,request,actor,existing)
            card = request["card_id"]
            proof, data = self._ready(policy,instance,card)
            require(all(request[k] == data[k] for k in
                        ("card_revision","projection_revision","generation")))
            loan = str(uuid4())
            generation = request["generation"]
            # UTC is the synthetic cycle-date policy. Real D calendar policy
            # remains an integration prerequisite, never inferred from browser.
            date = self._clock().date().isoformat()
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
            self.index_digital_loan(loan)
            for fresh in (actor.freshness,proof.freshness,final.freshness):
                self._fresh(fresh)
            require(self._clock().timestamp() < evidence.expires_at)
            return self._result(self._loan_row(loan))

    def _extra_event(self, event, evidence):
        # C16 has already handled byte-exact event duplicates. A different
        # event reusing a request or operation identity is a conflict, not a
        # second command; the receipt shares the incoming event transaction.
        self._db.execute("INSERT INTO c64_commands VALUES (?,?,?,?)",
                         (event["request_id"],event["operation_id"],event["event_id"],event["payload_sha256"]))
        data = event["payload"]
        card, generation = uuid(data["card_id"]), _revision(data["generation"])
        latest = self._latest(card)
        source = dict(source_request_id=event["request_id"],source_payload_sha256=event["payload_sha256"],
                      card_id=card,generation=generation)
        def append(kind,payload):
            return self._append(kind,payload,event["request_id"],event["operation_id"],
                                desktop_peer=event["peer_id"])
        if event["event_type"] == "reservation.fence":
            require(data.keys() == {"card_id","generation","handover_id"})
            handover = uuid(data["handover_id"])
            source["handover_id"] = handover
            record = self._record(card)
            if latest is None:
                # A legacy grant is not proven unused. A projection alone is
                # safe to fence, only if its generation and handover match.
                require(record is None or record[5] is None)
                if record is not None and record[1] == DIGITAL:
                    old = _load(record[4])
                    require((old["generation"],old["handover_id"]) == (generation,handover))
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
                result = dict(status="rejected",reason="generation_fenced")
            append("reservation.fence.result",{**source,**result})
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
                require(latest[4] == "digital_issued")
                returned = append("digital.return", dict(card_id=card,generation=generation,loan_id=loan,
                    expected_loan_revision=row["loan_revision"],expected_cycle_revision=row["cycle_revision"],
                    complete=False,revoke_request_id=event["request_id"]))
                revision = _revision(row["loan_revision"]+1)
                self._db.execute("UPDATE c64_loans SET active=0,loan_revision=?,return_event_id=? WHERE loan_id=?",
                                 (revision,returned["event_id"],loan))
                require(self._db.execute("""UPDATE assignments SET closed_at=?,loan_revision=?
                    WHERE loan_id=? AND card_id=? AND generation=? AND account_id=? AND publisher_id=?
                      AND scope=? AND closed_at IS NULL""", (self._clock().isoformat(),revision,loan,
                      card,generation,row["account_id"],row["publisher_id"],DIGITAL)).rowcount == 1)
                self._db.execute("UPDATE c64_reservations SET state='digital_return_pending' WHERE card_id=? AND generation=?",
                                 (card,generation))
                result = dict(status="closed",return_event_id=returned["event_id"],
                              return_sequence=returned["stream_sequence"],final_loan_revision=revision)
            else:
                require(latest[4] == "digital_return_pending")
                original = self._db.execute("SELECT envelope FROM c64_outbox WHERE event_id=?",
                                            (row["return_event_id"],)).fetchone()
                require(original is not None)
                returned = _load(original[0])
                result = dict(status="already_closed",return_event_id=returned["event_id"],
                              return_sequence=returned["stream_sequence"],final_loan_revision=row["loan_revision"])
            append("digital.revoke.result",{**source,**result})
        else:
            require(False)
        self._fresh(evidence.freshness)

    def routes(self):
        def available_body(raw):
            return profile.loads(raw) == {}
        def available(policy,session,evidence):
            require(available_body(evidence.body))
            return self.available(policy,session)
        def claim_body(raw):
            self._claim_body(raw)
            return True
        return {**super().routes(), "cards.available": Route(available_body,available,available),
                "cards.claim": Route(claim_body,self.claim,self.retry)}
