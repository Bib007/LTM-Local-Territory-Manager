"""C17 protected delivery, opt-in C16/C64 authority on the B11 writer DB.

No new listener, public file route, browser cache, new A05 event, or transport
profile. The source must authenticate the front-only approval for the exact
original D projection; never infer approval from a PDF's syntax or a hash.
"""
import hashlib
from dataclasses import dataclass
from uuid import uuid4

from .domain_guard import require_domain

from . import content_profile as profile
from .contract_version import V2, service_day
from .access_policy import (
    AccessDenied, AccessPolicy, DIGITAL, PHYSICAL, DigitalLoanStatus, Freshness, require,
    uuid, positive, day, position, sequence, string,
)
from .card_assignments import _load, _pack, _revision, _time
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .reservations import Reservations, _time_from_evidence
from .s12_pdf import validate_asset
from .sync_identity import journal_peer

MAX_SYNC = 8 * 1024 * 1024
NORMAL_CARD_HISTORY_LIMIT = 32
REQUEST_KEYS = frozenset(("card_id", "loan_id", "card_revision", "loan_revision",
                         "cycle_revision", "projection_revision", "auth_revision", "generation"))
REVISION_KEYS = REQUEST_KEYS - {"card_id", "loan_id", "generation"}
LOAN_FIELDS = ("loan_id", "card_id", "account_id", "publisher_id", "card_revision",
               "loan_revision", "cycle_revision", "auth_revision", "issued_date", "cycle_start")
DETAIL_KEYS = frozenset(("base", "addresses", "street_lines", "s12_front"))


@dataclass(frozen=True, repr=False)
class FrontApproval:
    """Trusted, authenticated D front-only approval, bound to exact bytes.

    The production adapter must prove sanitization and source provenance,
    current installation/epoch and restoreguard. It is not implemented here.
    """
    projection_sha256: str
    asset_sha256: str
    front_only: bool
    freshness: Freshness


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _text(value, limit):
    value = string(value, limit)
    require(not any(ord(c) < 32 or ord(c) == 127 for c in value))
    return value


def _details(data):
    card = data["card"]
    require(type(card) is dict and card.keys() == DETAIL_KEYS)
    base = AccessPolicy._base(data)
    require(card["base"].keys() == set(base) - {"card_id"})
    addresses = []
    ids = set()
    for entry in sequence(card["addresses"], 10000):
        require(type(entry) is dict and entry.keys() in (
            {"address_id", "address_revision", "label"},
            {"address_id", "address_revision", "label", "position"}))
        aid = uuid(entry["address_id"])
        require(aid not in ids)
        ids.add(aid)
        item = {"address_id": aid, "address_revision": _revision(entry["address_revision"]),
                "label": _text(entry["label"], 300)}
        if "position" in entry:
            item["position"] = position(entry["position"])
        addresses.append(item)
    streets = [_text(line, 300) for line in sequence(card["street_lines"], 10000)]
    asset = validate_asset(card["s12_front"])
    return base, addresses, streets, asset


class ProtectedCardDelivery(Reservations):
    """Use only with explicit C17-capable trusted D adapter.

    C16 remains minimal; C17 retains one current validated material record
    per projection in the same commit as the C16/C64 event. No adoption of
    pre-015 materials or fallback from the C16 summary/read index.
    """

    def ingest_desktop(self, raw, *, final_checks=None):
        require(type(raw) is bytes and 0 < len(raw) <= MAX_SYNC)
        return super().ingest_desktop(raw, final_checks=final_checks)

    def _approve(self, raw, asset):
        verify = getattr(self._source, "verify_front", None)
        require(callable(verify))
        approval = verify(raw)
        require(type(approval) is FrontApproval and approval.front_only is True
                and approval.projection_sha256 == _digest(raw)
                and approval.asset_sha256 == asset["content_sha256"])
        return self._fresh(approval.freshness)

    def _project(self, data, old, *, digital):
        _, _, _, asset = _details(data)
        raw = _pack(data)
        require(len(raw) <= MAX_SYNC)
        approval = self._approve(raw, asset)
        proofs = super()._project(data, old, digital=digital)
        self._db.execute("""INSERT INTO c17_material
            (card_id,projection_revision,card_revision,payload_sha256,detail)
            VALUES (?,?,?,?,?) ON CONFLICT(card_id) DO UPDATE SET
            projection_revision=excluded.projection_revision,card_revision=excluded.card_revision,
            payload_sha256=excluded.payload_sha256,detail=excluded.detail""",
            (data["card_id"], data["projection_revision"], data["card_revision"],
             _digest(raw), _pack(data["card"])))
        proofs = (approval, *proofs)
        self._fresh_all(proofs, expiry=None if digital else _time(data["expires_at"]))
        return proofs

    def _invalidate(self, data, old):
        super()._invalidate(data, old)
        self._db.execute("DELETE FROM c17_material WHERE card_id=?", (data["card_id"],))

    def _extra_event(self, event, evidence):
        proofs = super()._extra_event(event, evidence)
        card = event["payload"]["card_id"]
        old = self._record(card)
        latest = self._latest(card)
        # A fence rejected with active_loan is not an actual fence (C64).
        # Only purge for the matching digital generation that lost access.
        if (old is not None and old[1] == DIGITAL and latest is not None
                and _load(old[4])["generation"] == latest[0]
                and latest[4] not in ("digital_ready", "digital_issued")):
            self._db.execute("DELETE FROM c17_material WHERE card_id=?", (card,))
        return proofs

    @staticmethod
    def _body(raw):
        data = profile.loads(raw)
        require(type(data) is dict and data.keys() == REQUEST_KEYS)
        uuid(data["card_id"])
        uuid(data["loan_id"])
        for key in REVISION_KEYS:
            _revision(data[key])
        if data["generation"] is not None:
            _revision(data["generation"])
        return data

    def _material_receipt(self, digest, scope):
        require_domain(self._db)
        if digest is None or scope not in (DIGITAL, PHYSICAL):
            return None
        kind = "card.projection.upsert" if scope == DIGITAL else "physical.loan.project"
        return self._db.execute("""SELECT e.event_id,e.payload_sha256,r.envelope_sha256,s.peer_id,s.stream_id
            FROM events e JOIN c16_receipts r ON r.event_id=e.event_id
            JOIN c16_source s ON e.installation_id=s.peer_id AND e.stream_id=s.stream_id
            WHERE e.peer_id=? AND e.security_epoch_id=? AND e.event_type=?
            AND e.payload_sha256=? ORDER BY e.event_id""",
            (*self._instance(), kind, digest)).fetchall()

    def _snapshot(self, session, data, *, material=True):
        """Current persisted evidence, no source callbacks; same writer lock."""
        card, loan = data["card_id"], data["loan_id"]
        record = self._record(card)
        material = self._db.execute("""SELECT projection_revision,card_revision,payload_sha256,detail
                FROM c17_material WHERE card_id=?""", (card,)).fetchone() if material else None
        return (
            self._instance(), self._accounts._binding(session.account_id),
            self._db.execute("SELECT * FROM assignments WHERE loan_id=?", (loan,)).fetchone(),
            self._db.execute("SELECT card_revision FROM cards WHERE card_id=?", (card,)).fetchone(),
            record, self._latest(card), self._loan_row(loan),
            self._db.execute("SELECT loan_id FROM c64_loans WHERE card_id=? AND active=1",
                             (card,)).fetchall(),
            material, self._material_receipt(material[2], record[1]) if record and material else None,
        )

    def _material(self, data, material):
        require_domain(self._db)
        require(material is not None and material[:2] ==
                (data["projection_revision"], data["card_revision"]))
        full = dict(data, card=_load(material[3]))
        require(_pack(full["card"]["base"]) == _pack(data["card"]["base"]))
        raw = _pack(full)
        require(len(raw) <= MAX_SYNC and _digest(raw) == material[2])
        # Exact material is bound to the C16 verified incoming event, not
        # merely an asset hash or a stale separately uploaded file.
        require(bool(self._material_receipt(material[2], data["scope"])))
        return full, raw

    def _authorize(self, policy, session, request, before):
        actor, instance = policy._actor(session)
        row = policy._one("SELECT * FROM assignments WHERE loan_id=? AND closed_at IS NULL",
                          (request["loan_id"],))
        require(row["account_id"] == actor.account_id and row["publisher_id"] == actor.publisher_id
                and row["auth_revision"] == actor.revision == session.auth_revision
                and all(row[k] == request[k] for k in REQUEST_KEYS - {"projection_revision"}))
        proof, data = policy._card(request["card_id"], instance)
        require(row["scope"] == data["scope"] and row["card_revision"] == data["card_revision"]
                and request["projection_revision"] == data["projection_revision"])
        fresh = [actor.freshness, proof.freshness]
        expiry = None
        if row["scope"] == DIGITAL:
            policy._grant(proof, data)
            require(row["generation"] == data["generation"] and request["generation"] is not None)
            # This is C64's independent ledger, never a C16 assignment-only proof.
            status = self.digital_loan_status(row["loan_id"])
            require(type(status) is DigitalLoanStatus and status.active is True and status.fenced is False
                    and all(getattr(status, k) == row[k] for k in LOAN_FIELDS + ("generation",))
                    and status.projection_revision == data["projection_revision"]
                    and status.handover_id == data["handover_id"])
            policy._fresh(status.freshness, instance)
            fresh.append(status.freshness)
        else:
            require(row["scope"] == PHYSICAL and row["generation"] is None and proof.grant is None
                    and (before[5] is None or before[5][4] == "in_box"))
            require(not before[7])
            require(all(data[k] == row[k] for k in LOAN_FIELDS))
            expiry = _time(data["expires_at"])
            require(self._clock() < expiry)
        require(day(row["issued_date"]) <= day(row["cycle_start"]))
        return row, data, fresh, expiry

    @staticmethod
    def _results(request, row, detail):
        # Shared actual response construction: readiness must size exactly the
        # fields delivered, not a smaller estimate or only the PDF bytes.
        base, addresses, streets, asset = detail
        return (
            dict(request, **{k:v for k,v in base.items() if k != "card_id"},
                 addresses=addresses, street_lines=streets, issued_date=row["issued_date"],
                 cycle_start=row["cycle_start"],
                 loan_type="digital" if row["scope"] == DIGITAL else "physical"),
            dict(request, s12_front=asset),
        )

    def _claim_readiness(self, policy, session, actor, proof, data, loan, date):
        """One shared check for a ready candidate and a NEW atomic claim.

        Called under C64's writer lock after its grant/no-loan checks.
        Capture the exact material/receipt and original approvals. No state
        changes here; the guard tolerates only C64's expected ready->issued
        transition and the one exact newly created loan/index.
        """
        request = {k:data[k] for k in ("card_id","card_revision","projection_revision","generation")}
        request.update(loan_id=loan, loan_revision=1, cycle_revision=1, auth_revision=actor.revision)
        row = dict(request, scope=DIGITAL, issued_date=date, cycle_start=date,
                   account_id=actor.account_id, publisher_id=actor.publisher_id)
        before = self._snapshot(session, request)
        require(before[2] is None and before[6] is None and not before[7]
                and before[5] == (data["generation"], data["handover_id"], data["card_revision"],
                                  data["projection_revision"], "digital_ready")
                and before[4] is not None and _load(before[4][4]) == data)
        full, raw = self._material(data, before[8])
        detail = _details(full)
        approval = self._approve(raw, detail[3])
        payload, pdf = self._results(request, row, detail)
        require(profile.response_fits("cards.detail", payload)
                and profile.response_fits("cards.s12", pdf))
        proofs = (actor.freshness, proof.freshness, approval)

        def guard(claimed):
            current = self._snapshot(session, request)
            # All immutable material/account/projection bindings must match.
            require(all(current[i] == before[i] for i in (0,1,3,4,8,9))
                    and current[5] == (*before[5][:4], "digital_issued" if claimed else "digital_ready"))
            if claimed:
                ledger = current[6]
                require(ledger is not None and ledger["active"] == 1
                        and ledger["return_event_id"] is None
                        and all(ledger[k] == row[k] for k in (
                            "loan_id","card_id","generation","account_id","publisher_id",
                            "auth_revision","loan_revision","cycle_revision","issued_date","cycle_start"))
                        and current[7] == [(loan,)])
                assignment = policy._one("SELECT * FROM assignments WHERE loan_id=? AND closed_at IS NULL",
                                         (loan,))
                require(all(assignment[k] == row[k] for k in LOAN_FIELDS + ("generation","scope")))
            else:
                require(current[2] is None and current[6] is None and not current[7]
                        and not self._db.execute("SELECT 1 FROM assignments WHERE card_id=? AND closed_at IS NULL",
                                                 (data["card_id"],)).fetchone())
            self._fresh_all(proofs)
            return proofs

        guard(False)
        return guard

    def available(self, policy, session, *, final_checks=None):
        self._require_policy(policy)
        with self._atomic():
            actor, instance = policy._actor(session)
            account = self._accounts._binding(session.account_id)
            candidates = []
            for (card,) in self._db.execute("""SELECT r.card_id FROM c64_reservations r
                JOIN c16_projections p ON p.card_id=r.card_id
                WHERE r.state='digital_ready' AND p.active=1 ORDER BY r.card_id""").fetchall():
                try:
                    # Isolate a malformed/unavailable card. Unexpected DB or
                    # infrastructure failure still fails the whole request.
                    with self._atomic():
                        proof, data = self._ready(policy, instance, card)
                        guard = self._claim_readiness(policy, session, actor, proof, data,
                                                      str(uuid4()), service_day(self._db,self._clock()).isoformat())
                        summary = {**policy._base(data), **{k:data[k] for k in
                                   ("card_revision","projection_revision","generation")}}
                    candidates.append((summary, guard))
                except (AccessDenied, profile.Denied):
                    continue
            final, _ = policy._actor(session)
            accepted = []
            for summary, guard in candidates:
                try:
                    guard(False)
                    accepted.append((summary, guard))
                except (AccessDenied, profile.Denied):
                    continue
            def check():
                require(self._accounts._binding(session.account_id) == account
                        and final.revision == actor.revision)
                # Earlier cards may expire during the last candidate's
                # checks. Preserve their original proofs, not new approvals.
                proofs = [actor.freshness, final.freshness]
                for _, guard in accepted:
                    proofs.extend(guard(False))
                return self._fresh_all(proofs)
            check()
            if final_checks is not None:
                final_checks.append(check)
            return {"cards": [summary for summary, _ in accepted]}

    def mine(self, policy, session, *, loan_id=None, final_checks=None):
        """Minimal own-loan summaries with complete C17 request bindings.

        No material access is necessary: an existing loan remains visible
        even if its PDF/geometry is temporarily unavailable. The assignment
        index supplies lookup IDs only; _authorize checks C64/C16 ownership.
        """
        self._require_policy(policy)
        with self._atomic():
            actor, instance = policy._actor(session)
            account = self._accounts._binding(session.account_id)
            ids = [row[0] for row in self._db.execute("""SELECT loan_id FROM assignments
                    WHERE account_id=? AND publisher_id=? AND closed_at IS NULL ORDER BY loan_id""",
                    (actor.account_id, actor.publisher_id))] if loan_id is None else [uuid(loan_id)]
            result, checks = [], []
            proofs = [actor.freshness]
            for lid in ids:
                row = policy._one("SELECT * FROM assignments WHERE loan_id=? AND closed_at IS NULL", (lid,))
                require(row["account_id"] == actor.account_id and row["publisher_id"] == actor.publisher_id)
                record = self._record(row["card_id"])
                require(record is not None)
                request = {k:row[k] for k in REQUEST_KEYS - {"projection_revision"}}
                request["projection_revision"] = record[0]
                before = self._snapshot(session, request, material=False)
                row, data, fresh, expiry = self._authorize(policy, session, request, before)
                base = policy._base(data)
                result.append({**{k:base[k] for k in ("number","name","area","visit_count","last_completed_date")},
                               **request, "issued_date":row["issued_date"], "cycle_start":row["cycle_start"],
                               "status":"active", "loan_type":"digital" if row["scope"] == DIGITAL else "physical"})
                proofs.extend(fresh)
                checks.append((request, before, expiry))
            final, _ = policy._actor(session)
            proofs.append(final.freshness)

            def check():
                require(self._accounts._binding(session.account_id) == account and final.revision == actor.revision)
                for request, before, expiry in checks:
                    require(self._snapshot(session, request, material=False) == before)
                    require(expiry is None or self._clock() < expiry)
                physical = [expiry for _, _, expiry in checks if expiry is not None]
                return self._fresh_all(proofs, expiry=min(physical) if physical else None)

            check()
            if final_checks is not None:
                final_checks.append(check)
            return {"assignments": result}

    def deliver(self, policy, session, evidence):
        require_domain(self._db)
        require(type(policy) is AccessPolicy and policy._db is self._db and policy._authority is self
                and type(evidence) is VerifiedEnvelope
                and evidence.contract_version == self._contract_version
                and evidence.operation in ("cards.detail", "cards.s12"))
        request = self._body(evidence.body)
        require(_digest(evidence.body) == evidence.payload_sha256
                and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                == (session.installation_id, session.epoch_id, session.auth_revision)
                and request["auth_revision"] == session.auth_revision
                and self._clock().timestamp() < evidence.expires_at)
        with self._atomic():
            # Cheap deny-only lookup BEFORE loading any sensitive material.
            # A foreign or mismatched ID cannot force the private BLOB to
            # be loaded (or probe its size). This index is never authority.
            require(self._db.execute("""SELECT 1 FROM assignments WHERE loan_id=? AND card_id=?
                AND account_id=? AND publisher_id=? AND auth_revision=? AND closed_at IS NULL
                AND card_revision=? AND loan_revision=? AND cycle_revision=? AND generation IS ?""",
                (request["loan_id"], request["card_id"], session.account_id, session.publisher_id,
                 session.auth_revision, request["card_revision"], request["loan_revision"],
                 request["cycle_revision"], request["generation"])).fetchone() is not None)
            before = self._snapshot(session, request)
            row, data, fresh, expiry = self._authorize(policy, session, request, before)
            full, raw = self._material(data, before[8])
            detail = _details(full)
            result, pdf = self._results(request, row, detail)
            if evidence.operation == "cards.s12":
                fresh.append(self._approve(raw, detail[3]))
                result = pdf
            # Reauthorize once after material validation/approval. Preserve the
            # ORIGINAL proofs and physical expiry, not just refreshed proofs.
            _, _, final_fresh, final_expiry = self._authorize(policy, session, request, before)
            fresh.extend(final_fresh)
            require(final_expiry == expiry)
            require(len(profile.canonical(result)) <= profile.PAYLOAD_LIMIT)

            def final_check():
                # No authority callback after this check. B62 invokes it again
                # after response encryption/cleanup, still BEFORE commit.
                require(self._db.in_transaction and self._snapshot(session, request) == before)
                envelope = _time_from_evidence(evidence)
                return self._fresh_all(fresh, expiry=min(expiry,envelope) if expiry is not None else envelope)

            final_check()
            return ProtectedResult(result, final_check)

    @classmethod
    def _return_body(cls, raw):
        data = profile.loads(raw)
        require(type(data) is dict and REQUEST_KEYS | {"idempotency_key"} <= data.keys()
                and data.keys() <= REQUEST_KEYS | {"idempotency_key", "complete", "completion_date"})
        binding = cls._body(profile.canonical({k:data[k] for k in REQUEST_KEYS}))
        profile.uuid(data["idempotency_key"], random=True)
        complete = data.get("complete", True)
        require(type(complete) is bool and (complete or "completion_date" not in data))
        if "completion_date" in data:
            day(data["completion_date"])
        return binding, data, complete

    def _return_request(self, session, evidence):
        from .paired_beta_local_action import PairedBetaLocalAction
        if type(evidence) is PairedBetaLocalAction:
            require(self._contract_version == V2)
            evidence.verify(session, "loans.return", peer=(journal_peer(self._db), session.installation_id,
                            session.epoch_id), stream_id=self._stream_id)
        else:
            require(type(evidence) is VerifiedEnvelope and evidence.contract_version == self._contract_version
                    and evidence.operation == "loans.return"
                    and (evidence.installation_id,evidence.epoch_id,evidence.auth_revision)
                    == (session.installation_id,session.epoch_id,session.auth_revision))
        require(_digest(evidence.body) == evidence.payload_sha256
                and self._clock().timestamp() < evidence.expires_at)
        uuid(evidence.request_id)
        uuid(evidence.operation_id)
        binding, data, complete = self._return_body(evidence.body)
        if type(evidence) is PairedBetaLocalAction and evidence.owned_login_revision is not None:
            from .haos_deployment import isolated_owned_cards_image
            from .haos_owned_card_revision import first_card_authorization_revision

            login_revision = evidence.owned_login_revision
            require(isolated_owned_cards_image() and not complete
                    and binding["auth_revision"] == evidence.original.auth_revision == login_revision
                    and session.auth_revision == first_card_authorization_revision(login_revision))
            # The signed B62 body and its digest remain unchanged for receipts.
            binding = dict(binding,auth_revision=session.auth_revision)
        if type(evidence) is PairedBetaLocalAction and evidence.reviewed_login_revision is not None:
            from .haos_deployment import isolated_owned_login_image
            from .contract_version import V1

            require(not isolated_owned_login_image() and evidence.owned_login_revision is None
                    and type(evidence.reviewed_login_revision) is int
                    and binding["auth_revision"] == evidence.original.auth_revision == evidence.reviewed_login_revision
                    and evidence.original.contract_version == V1)
            binding = dict(binding,auth_revision=session.auth_revision)
        require(binding["auth_revision"] == session.auth_revision and binding["generation"] is not None)
        return binding, data, complete

    def _return_receipt(self, session, evidence, data):
        rows = self._db.execute("""SELECT request_id,operation_id,idempotency_key,payload_sha256,
            loan_id,return_event_id FROM c18_return_receipts WHERE account_id=? AND epoch_id=?
            AND (request_id=? OR operation_id=? OR idempotency_key=?)""",
            (session.account_id,session.epoch_id,evidence.request_id,evidence.operation_id,
             data["idempotency_key"])).fetchall()
        if not rows:
            return None
        require(len(rows) == 1 and rows[0][:5] == (evidence.request_id,evidence.operation_id,
                data["idempotency_key"],evidence.payload_sha256,data["loan_id"]))
        return rows[0]

    def _closed_result(self, session, binding, receipt):
        row = self._loan_row(binding["loan_id"])
        require(row is not None and row["active"] == 0
                and row["return_event_id"] == receipt[5]
                and (row["account_id"],row["publisher_id"],row["auth_revision"])
                    == (session.account_id,session.publisher_id,session.auth_revision)
                and all(row[k] == binding[k] for k in ("card_id","generation","cycle_revision"))
                and row["loan_revision"] == binding["loan_revision"]+1)
        latest = self._latest(row["card_id"])
        require(latest is not None and latest[0] == row["generation"]
                and latest[2:4] == (binding["card_revision"],binding["projection_revision"])
                and latest[4] in ("digital_return_pending","ownership_unresolved","in_box"))
        event = self._proof_event(receipt[5])
        payload = event["payload"]
        require(event["event_type"] == "digital.return"
                and (event["request_id"],event["operation_id"]) == receipt[:2]
                and "revoke_request_id" not in payload
                and all(payload[k] == binding[k] for k in ("card_id","loan_id","generation"))
                and (payload["expected_loan_revision"],payload["expected_cycle_revision"])
                    == (binding["loan_revision"],binding["cycle_revision"]))
        return dict(self._result(row), closed=True)

    def _return_guard(self, session, evidence, binding, data, receipt, proofs, *, final_checks):
        before = self._snapshot(session, binding, material=False)
        result = self._closed_result(session, binding, receipt)
        def check():
            require(self._db.in_transaction and self._snapshot(session, binding, material=False) == before
                    and self._return_receipt(session,evidence,data) == receipt
                    and self._closed_result(session,binding,receipt) == result
                    and not self._db.execute("SELECT 1 FROM c17_material WHERE card_id=?",
                                             (binding["card_id"],)).fetchone())
            until = self._fresh_all(proofs, expiry=_time_from_evidence(evidence))
            from .paired_beta_local_action import PairedBetaLocalAction
            if type(evidence) is PairedBetaLocalAction:
                until = min(until, evidence.verify(session, "loans.return",
                    peer=(journal_peer(self._db), session.installation_id, session.epoch_id),
                    stream_id=self._stream_id))
            return until
        check()
        if final_checks is not None:
            final_checks.append(check)
        return result

    def retry_return(self, policy, session, evidence, *, final_checks=None):
        self._require_policy(policy)
        with self._atomic():
            binding, data, _ = self._return_request(session,evidence)
            actor, _ = policy._actor(session)
            receipt = self._return_receipt(session,evidence,data)
            require(receipt is not None)
            # Only a minimal historical closure receipt, never old material or
            # a new claim. Current auth and the original generation must match.
            return self._return_guard(session,evidence,binding,data,receipt,
                                      (actor.freshness,),final_checks=final_checks)

    def return_loan(self, policy, session, evidence, *, final_checks=None):
        self._require_policy(policy)
        with self._atomic():
            binding, data, complete = self._return_request(session,evidence)
            existing = self._return_receipt(session,evidence,data)
            if existing is not None:
                return self.retry_return(policy,session,evidence,final_checks=final_checks)
            before = self._snapshot(session,binding,material=False)
            assignment, projection, proofs, expiry = self._authorize(policy,session,binding,before)
            require(assignment["scope"] == DIGITAL and expiry is None)
            row = self._loan_row(binding["loan_id"])
            require(row is not None and row["active"] == 1
                    and self._snapshot(session,binding,material=False) == before)
            payload = dict(card_id=row["card_id"],generation=row["generation"],loan_id=row["loan_id"],
                           expected_loan_revision=row["loan_revision"],expected_cycle_revision=row["cycle_revision"],
                           complete=complete)
            closed_at = self._clock() if self._contract_version == V2 else None
            if complete:
                completion = self._completion_date(projection,row["cycle_start"],data,
                    today=None if closed_at is None else service_day(self._db,closed_at))
                payload.update(completion_id=str(uuid4()),completion_date=completion)
            event, _ = self._close_loan(row,payload,evidence.request_id,evidence.operation_id,closed_at=closed_at)
            self._db.execute("DELETE FROM c17_material WHERE card_id=?", (row["card_id"],))
            self._db.execute("INSERT INTO c18_return_receipts VALUES (?,?,?,?,?,?,?,?)",
                (session.account_id,session.epoch_id,evidence.request_id,evidence.operation_id,
                 data["idempotency_key"],evidence.payload_sha256,row["loan_id"],event["event_id"]))
            final, _ = policy._actor(session)
            require(self._accounts._binding(session.account_id) == before[1])
            receipt = self._return_receipt(session,evidence,data)
            require(receipt is not None)
            return self._return_guard(session,evidence,binding,data,receipt,
                                      (*proofs,final.freshness),final_checks=final_checks)


    @classmethod
    def _retain_body(cls, raw, *, physical):
        data = profile.loads(raw)
        require(type(data) is dict and REQUEST_KEYS | {"idempotency_key"} <= data.keys()
                and data.keys() <= REQUEST_KEYS | {"idempotency_key","completion_date"})
        binding = cls._body(profile.canonical({k:data[k] for k in REQUEST_KEYS}))
        profile.uuid(data["idempotency_key"],random=True)
        require((binding["generation"] is None) == physical)
        if "completion_date" in data:
            day(data["completion_date"])
        return binding,data

    def _retain_request(self, session, evidence, *, physical):
        operation = "loans.physical.retain" if physical else "loans.retain"
        from .paired_beta_local_action import PairedBetaLocalAction
        local = type(evidence) is PairedBetaLocalAction
        if local:
            from .haos_deployment import isolated_owned_login_image
            from .contract_version import V1
            require(not physical and self._contract_version == V2 and not isolated_owned_login_image()
                    and evidence.owned_login_revision is None
                    and type(evidence.reviewed_login_revision) is int
                    and evidence.original.contract_version == V1)
            evidence.verify(session,operation,peer=(journal_peer(self._db),session.installation_id,
                            session.epoch_id),stream_id=self._stream_id)
        else:
            require(type(evidence) is VerifiedEnvelope and evidence.contract_version == self._contract_version
                    and evidence.operation == operation
                    and (evidence.installation_id,evidence.epoch_id,evidence.auth_revision)
                        == (session.installation_id,session.epoch_id,session.auth_revision))
        require(_digest(evidence.body) == evidence.payload_sha256
                and self._clock().timestamp() < evidence.expires_at)
        uuid(evidence.request_id)
        uuid(evidence.operation_id)
        binding,data = self._retain_body(evidence.body,physical=physical)
        if local:
            # Keep original signed bytes unchanged, using only the witnessed
            # journal authorization revision for domain checks.
            require(binding["auth_revision"] == evidence.original.auth_revision == evidence.reviewed_login_revision)
            binding = dict(binding,auth_revision=session.auth_revision)
        require(binding["auth_revision"] == session.auth_revision)
        return binding,data

    def _retain_receipt(self, session, evidence, data, kind):
        rows = self._db.execute("""SELECT request_id,operation_id,account_id,epoch_id,
            idempotency_key,payload_sha256,loan_id,kind,event_id,loan_revision,cycle_revision
            FROM d22_action_receipts WHERE request_id=? OR operation_id=?
            OR (account_id=? AND epoch_id=? AND idempotency_key=?)""",
            (evidence.request_id,evidence.operation_id,session.account_id,session.epoch_id,
             data["idempotency_key"])).fetchall()
        if not rows:
            return None
        require(len(rows) == 1 and rows[0][:8] == (evidence.request_id,evidence.operation_id,
                session.account_id,session.epoch_id,data["idempotency_key"],
                evidence.payload_sha256,data["loan_id"],kind)
                and rows[0][9:] == (data["loan_revision"],data["cycle_revision"]))
        return rows[0]

    def _completion_date(self, projection, cycle_start, data, *, today=None):
        # Store loan.finish allows equality with cycle_start, and D20
        # explicitly increments revisions for same-day retains. Distinct
        # cycles are fenced by revisions/IDs, never by a strict day increase.
        today = service_day(self._db,self._clock()) if today is None else today
        completion = day(data["completion_date"]) if "completion_date" in data else today
        previous = projection["card"]["base"]["last_completed_date"]
        # A05 also calls for checking previous completion. Preserve the
        # existing fail-closed historical floor (now inclusive); a Desktop
        # backdate before a later historical completion needs D2 review.
        require(day(cycle_start) <= completion <= today
                and (previous is None or day(previous) <= completion))
        return completion.isoformat()

    def _retain_result(self, policy, session, evidence, binding, data, receipt, *,
                       physical, proofs=(), expiry=None, final_checks=None):
        kind = "physical.retain.request" if physical else "digital.retain"
        event = self._proof_event(receipt[8])
        payload = event["payload"]
        require(event["event_type"] == kind
                and (event["request_id"],event["operation_id"]) == receipt[:2]
                and (payload["card_id"],payload["loan_id"],payload["expected_loan_revision"],
                     payload["expected_cycle_revision"]) ==
                    (binding["card_id"],binding["loan_id"],binding["loan_revision"],binding["cycle_revision"])
                and ("completion_date" not in data or payload["completion_date"] == data["completion_date"]))
        current = dict(binding)
        if physical:
            require((payload["account_id"],payload["publisher_id"],payload["actor_account_id"],
                     payload["auth_revision"],payload["expected_card_revision"]) ==
                    (session.account_id,session.publisher_id,session.account_id,
                     session.auth_revision,binding["card_revision"]))
        else:
            require(payload["generation"] == binding["generation"]
                    and payload["next_cycle_revision"] == binding["cycle_revision"]+1)
            current.update(loan_revision=_revision(binding["loan_revision"]+1),
                           cycle_revision=_revision(binding["cycle_revision"]+1))
        physical_status = "pending"
        if physical and self._db.execute("SELECT 1 FROM sqlite_master WHERE name='d24_physical_results'").fetchone():
            saved = self._db.execute("SELECT envelope FROM d24_physical_results WHERE source_request_id=?",
                                     (event["request_id"],)).fetchone()
            if saved is not None:
                result_event = _load(saved[0])
                result_payload = result_event["payload"]
                require(result_payload["source_payload_sha256"] == event["payload_sha256"])
                if result_payload["status"] == "rejected":
                    physical_status = "rejected"
                else:
                    projection = self._record(binding["card_id"])
                    require(projection is not None and projection[1] == PHYSICAL and projection[2] == 1)
                    updated = _load(projection[4])
                    if (updated["loan_id"],updated["account_id"],updated["publisher_id"],updated["auth_revision"],
                        updated["loan_revision"],updated["cycle_revision"]) == (
                        binding["loan_id"],session.account_id,session.publisher_id,binding["auth_revision"],
                        result_payload["committed_loan_revision"],result_payload["committed_cycle_revision"]):
                        require(updated["cycle_start"] == payload["completion_date"])
                        current.update({k:updated[k] for k in ("card_revision","projection_revision","loan_revision","cycle_revision")})
                        physical_status = "committed"
        # A receipt is not a capability. Reauthorize the exact resulting
        # active cycle (or unchanged physical projection). A later cycle or
        # closed loan denies rather than returning stale active-state success
        # or creating another event. D24 owns historical reconciliation.
        before = self._snapshot(session,current,material=False)
        row,_,current_proofs,current_expiry = self._authorize(policy,session,current,before)
        require(row["scope"] == (PHYSICAL if physical else DIGITAL))
        if physical:
            result = dict(loan_id=row["loan_id"],status=physical_status,event_id=event["event_id"])
        else:
            require(row["cycle_start"] == payload["completion_date"])
            ledger = self._loan_row(row["loan_id"])
            require(ledger is not None and ledger["active"] == 1)
            result = dict(self._result(ledger),retained=True,event_id=event["event_id"])
        expiry = min(x for x in (_time_from_evidence(evidence),expiry,current_expiry) if x is not None)
        def check():
            require(self._db.in_transaction and self._snapshot(session,current,material=False) == before
                    and self._retain_receipt(session,evidence,data,kind) == receipt
                    and self._proof_event(receipt[8]) == event)
            return self._fresh_all((*proofs,*current_proofs),expiry=expiry)
        check()
        if final_checks is not None:
            final_checks.append(check)
        return result

    def retain_loan(self, policy, session, evidence, *, physical=False, final_checks=None):
        """One completion with retained digital loan, or a pending physical request.

        Physical retain is never a local completion or a change to the loan.
        The only authoritative completion evidence is the existing P event.
        """
        self._require_policy(policy)
        require(type(physical) is bool)
        kind = "physical.retain.request" if physical else "digital.retain"
        with self._atomic():
            binding,data = self._retain_request(session,evidence,physical=physical)
            receipt = self._retain_receipt(session,evidence,data,kind)
            if receipt is not None:
                return self._retain_result(policy,session,evidence,binding,data,receipt,
                                           physical=physical,final_checks=final_checks)
            from .storage import require_open_d21_admission
            require_open_d21_admission(self._db,session)
            before = self._snapshot(session,binding,material=False)
            row,projection,proofs,expiry = self._authorize(policy,session,binding,before)
            require(row["scope"] == (PHYSICAL if physical else DIGITAL)
                    and self._snapshot(session,binding,material=False) == before)
            completion = self._completion_date(projection,row["cycle_start"],data)
            payload = dict(card_id=row["card_id"],loan_id=row["loan_id"],
                           expected_loan_revision=row["loan_revision"],
                           expected_cycle_revision=row["cycle_revision"],completion_date=completion)
            if physical:
                payload.update(account_id=row["account_id"],publisher_id=row["publisher_id"],
                               actor_account_id=session.account_id,auth_revision=row["auth_revision"],
                               expected_card_revision=row["card_revision"])
            else:
                next_loan,next_cycle = (_revision(row["loan_revision"]+1),
                                        _revision(row["cycle_revision"]+1))
                payload.update(generation=row["generation"],next_cycle_revision=next_cycle,
                               completion_id=str(uuid4()))
            event = self._append(kind,payload,evidence.request_id,evidence.operation_id)
            if not physical:
                args = (next_loan,next_cycle,completion,row["loan_id"],row["card_id"],row["generation"],
                        row["loan_revision"],row["cycle_revision"],row["account_id"],row["auth_revision"])
                require(self._db.execute("""UPDATE c64_loans SET loan_revision=?,cycle_revision=?,cycle_start=?
                    WHERE loan_id=? AND card_id=? AND generation=? AND loan_revision=? AND cycle_revision=?
                    AND account_id=? AND auth_revision=? AND active=1""",args).rowcount == 1)
                require(self._db.execute("""UPDATE assignments SET loan_revision=?,cycle_revision=?,cycle_start=?
                    WHERE loan_id=? AND card_id=? AND generation=? AND loan_revision=? AND cycle_revision=?
                    AND account_id=? AND auth_revision=? AND closed_at IS NULL
                    AND scope='digital_reservation'""",args).rowcount == 1)
            self._db.execute("INSERT INTO d22_action_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (evidence.request_id,evidence.operation_id,session.account_id,session.epoch_id,
                 data["idempotency_key"],evidence.payload_sha256,row["loan_id"],kind,event["event_id"],
                 row["loan_revision"],row["cycle_revision"]))
            receipt = self._retain_receipt(session,evidence,data,kind)
            require(receipt is not None)
            return self._retain_result(policy,session,evidence,binding,data,receipt,
                physical=physical,proofs=proofs,expiry=expiry,final_checks=final_checks)

    def routes(self):
        def validate(body):
            self._body(body)
            return True

        # Exact read retries reauthorize and reread the same current material;
        # no sensitive result or ciphertext is cached in the replay journal.
        def guarded(method):
            def call(policy, session, evidence):
                checks = []
                if method in (self.claim, self.retry, self.return_loan, self.retry_return):
                    result = method(policy, session, evidence, final_checks=checks)
                else:
                    require(profile.loads(evidence.body) == {})
                    result = method(policy, session, final_checks=checks)
                def check():
                    return min(verify() for verify in checks)
                return ProtectedResult(result, check)
            return call

        routes = super().routes()
        for op, method in (("cards.available", self.available), ("cards.mine", self.mine)):
            read = guarded(method)
            routes[op] = Route(routes[op].validate, read, read)
        routes["cards.claim"] = Route(routes["cards.claim"].validate, guarded(self.claim), guarded(self.retry))
        def validate_return(body):
            self._return_body(body)
            return True
        routes["loans.return"] = Route(validate_return, guarded(self.return_loan), guarded(self.retry_return))
        def validate_retain(body):
            self._retain_body(body,physical=False)
            return True
        def retain_digital(policy, session, evidence):
            checks = []
            result = self.retain_loan(policy,session,evidence,physical=False,final_checks=checks)
            return ProtectedResult(result,lambda: min(verify() for verify in checks))
        routes["loans.retain"] = Route(validate_retain, retain_digital, retain_digital)
        return {**routes, "cards.detail": Route(validate, self.deliver, self.deliver),
                "cards.s12": Route(validate, self.deliver, self.deliver)}
