"""C17 protected delivery, opt-in C16/C64 authority on the B11 writer DB.

No new listener, public file route, browser cache, new A05 event, or transport
profile. The source must authenticate the front-only approval for the exact
original D projection; never infer approval from a PDF's syntax or a hash.
"""
import hashlib
from dataclasses import dataclass
from uuid import uuid4

from . import content_profile as profile
from .access_policy import (
    AccessDenied, AccessPolicy, DIGITAL, PHYSICAL, DigitalLoanStatus, Freshness, require,
    uuid, positive, day, position, sequence, string,
)
from .card_assignments import _load, _pack, _revision, _time
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .reservations import Reservations
from .s12_pdf import validate_asset

MAX_SYNC = 8 * 1024 * 1024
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

    def ingest_desktop(self, raw):
        require(type(raw) is bytes and 0 < len(raw) <= MAX_SYNC)
        return super().ingest_desktop(raw)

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
        self._fresh_all((approval, *proofs))

    def _invalidate(self, data, old):
        super()._invalidate(data, old)
        self._db.execute("DELETE FROM c17_material WHERE card_id=?", (data["card_id"],))

    def _extra_event(self, event, evidence):
        super()._extra_event(event, evidence)
        card = event["payload"]["card_id"]
        old = self._record(card)
        latest = self._latest(card)
        # A fence rejected with active_loan is not an actual fence (C64).
        # Only purge for the matching digital generation that lost access.
        if (old is not None and old[1] == DIGITAL and latest is not None
                and _load(old[4])["generation"] == latest[0]
                and latest[4] not in ("digital_ready", "digital_issued")):
            self._db.execute("DELETE FROM c17_material WHERE card_id=?", (card,))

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
        if digest is None or scope not in (DIGITAL, PHYSICAL):
            return None
        kind = "card.projection.upsert" if scope == DIGITAL else "physical.loan.project"
        return self._db.execute("""SELECT e.event_id,e.payload_sha256,r.envelope_sha256,s.peer_id,s.stream_id
            FROM events e JOIN c16_receipts r ON r.event_id=e.event_id
            JOIN c16_source s ON e.peer_id=s.peer_id AND e.stream_id=s.stream_id
            WHERE e.installation_id=? AND e.security_epoch_id=? AND e.event_type=?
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

    def _fresh_all(self, proofs, *, expiry=None):
        for proof in proofs:
            self._fresh(proof)
        now = self._clock()
        require(all(p.issued_at <= now < self._deadline(p) for p in proofs)
                and (expiry is None or now < expiry))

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
                                                      str(uuid4()), self._clock().date().isoformat())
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
                for _, guard in accepted:
                    guard(False)
                self._fresh_all((actor.freshness, final.freshness))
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
                self._fresh_all(proofs)
                now = self._clock()
                require(all(expiry is None or now < expiry for _, _, expiry in checks))

            check()
            if final_checks is not None:
                final_checks.append(check)
            return {"assignments": result}

    def deliver(self, policy, session, evidence):
        require(type(policy) is AccessPolicy and policy._db is self._db and policy._authority is self
                and type(evidence) is VerifiedEnvelope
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
                for proof in fresh:
                    self._fresh(proof)
                now = self._clock()
                require(all(proof.issued_at <= now < self._deadline(proof) for proof in fresh)
                        and (expiry is None or now < expiry)
                        and now.timestamp() < evidence.expires_at)

            final_check()
            return ProtectedResult(result, final_check)

    def routes(self):
        def validate(body):
            self._body(body)
            return True

        # Exact read retries reauthorize and reread the same current material;
        # no sensitive result or ciphertext is cached in the replay journal.
        def guarded(method):
            def call(policy, session, evidence):
                checks = []
                if method in (self.claim, self.retry):
                    result = method(policy, session, evidence, final_checks=checks)
                else:
                    require(profile.loads(evidence.body) == {})
                    result = method(policy, session, final_checks=checks)
                def check():
                    for verify in checks:
                        verify()
                return ProtectedResult(result, check)
            return call

        routes = super().routes()
        for op, method in (("cards.available", self.available), ("cards.mine", self.mine)):
            read = guarded(method)
            routes[op] = Route(routes[op].validate, read, read)
        routes["cards.claim"] = Route(routes["cards.claim"].validate, guarded(self.claim), guarded(self.retry))
        return {**routes, "cards.detail": Route(validate, self.deliver, self.deliver),
                "cards.s12": Route(validate, self.deliver, self.deliver)}
