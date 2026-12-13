"""C17 protected delivery, opt-in C16/C64 authority on the B11 writer DB.

No new listener, public file route, browser cache, new A05 event, or transport
profile. The source must authenticate the front-only approval for the exact
original D projection; never infer approval from a PDF's syntax or a hash.
"""
import hashlib
from dataclasses import dataclass

from . import content_profile as profile
from .access_policy import (
    AccessPolicy, DIGITAL, PHYSICAL, DigitalLoanStatus, Freshness, require,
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
        self._fresh(approval.freshness)
        return approval.freshness

    def _project(self, data, old, *, digital):
        _, _, _, asset = _details(data)
        raw = _pack(data)
        require(len(raw) <= MAX_SYNC)
        approval = self._approve(raw, asset)
        super()._project(data, old, digital=digital)
        self._db.execute("""INSERT INTO c17_material
            (card_id,projection_revision,card_revision,payload_sha256,detail)
            VALUES (?,?,?,?,?) ON CONFLICT(card_id) DO UPDATE SET
            projection_revision=excluded.projection_revision,card_revision=excluded.card_revision,
            payload_sha256=excluded.payload_sha256,detail=excluded.detail""",
            (data["card_id"], data["projection_revision"], data["card_revision"],
             _digest(raw), _pack(data["card"])))
        self._fresh(approval)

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

    def _snapshot(self, session, data):
        """Current persisted evidence, no source callbacks; same writer lock."""
        card, loan = data["card_id"], data["loan_id"]
        record = self._record(card)
        material = self._db.execute("""SELECT projection_revision,card_revision,payload_sha256,detail
                FROM c17_material WHERE card_id=?""", (card,)).fetchone()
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
            base, addresses, streets, asset = _details(full)
            result = dict(request)
            if evidence.operation == "cards.detail":
                result.update(base, addresses=addresses, street_lines=streets,
                              issued_date=row["issued_date"], cycle_start=row["cycle_start"],
                              loan_type="digital" if row["scope"] == DIGITAL else "physical")
            else:
                fresh.append(self._approve(raw, asset))
                result["s12_front"] = asset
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
                require(all(proof.issued_at <= now < proof.expires_at for proof in fresh)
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
        return {**super().routes(),
                "cards.detail": Route(validate, self.deliver, self.deliver),
                "cards.s12": Route(validate, self.deliver, self.deliver)}
