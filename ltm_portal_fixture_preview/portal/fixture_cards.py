"""One fictional digital cycle in the disposable localhost fixture, never sync."""
import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID, uuid4, uuid5

from .access_policy import DIGITAL, Freshness, require
from .card_assignments import DesktopEvidence, _pack
from .card_delivery import FrontApproval, ProtectedCardDelivery
from .contract_version import fixture_contract, service_day
from .fixtures import fixture_id
from .s12_pdf import static_pdf


@dataclass(frozen=True)
class LocalCardProof:
    """Closed in-memory witnesses for the exact generated fixture only.

    No endpoint can add evidence. This is not a D21 pairing, a guarded
    restore operation, or approval of actual documents.
    """
    db: object
    raw_projection: bytes
    raw_projection_payload: bytes
    minimal: bytes
    raw_grant: bytes
    asset_hash: str
    fresh: Freshness

    def verify_desktop(self, raw):
        require(self.db.in_transaction)
        if raw == self.raw_projection:
            return DesktopEvidence(self.fresh)
        if raw == self.raw_grant:
            return DesktopEvidence(self.fresh, handover_confirmed=True)
        return None

    def projection_freshness(self, raw):
        require(self.db.in_transaction)
        return self.fresh if raw == self.minimal else None

    def verify_front(self, raw):
        require(self.db.in_transaction)
        if raw == self.raw_projection_payload:
            return FrontApproval(sha256(raw).hexdigest(), self.asset_hash, True, self.fresh)
        return None


def seed_digital_card(db, accounts, *, installation, epoch, started, valid_until,
                      with_ib=False, persistent_beta=False):
    # The display geometry is a deliberately fictitious offshore shape. No
    # address, real assignment, print template, IB, or Desktop data is loaded.
    card_id = fixture_id("card", 1)
    raw_pdf = static_pdf(b"0 0 0 RG\n10 10 m\n80 80 l\nS\n"
                         b"BT /F1 14 Tf 20 60 Td (FIKTIVT TESTKORT) Tj ET\n")
    asset_hash = sha256(raw_pdf).hexdigest()
    require(not (persistent_beta and with_ib))
    def fixture_uuid(label):
        return str(uuid5(UUID(installation), "fictional-beta-v1:" + label) if persistent_beta else uuid4())

    asset = dict(asset_id=fixture_uuid("asset"), asset_revision=1, media_type="application/pdf",
                 content_sha256=asset_hash, content_b64=base64.b64encode(raw_pdf).decode("ascii"),
                 byte_length=len(raw_pdf))
    data = dict(projection_version="1.0.0", card_id=card_id, projection_revision=1, card_revision=1,
                generation=1, handover_id=fixture_uuid("handover"), scope=DIGITAL, card=dict(
                    base=dict(number="TEST-001", name="Fiktivt testkort", area="TEST",
                              boundary_simplified=[[[-17, -5], [-17, -4.9], [-16.9, -4.9], [-17, -5]]],
                              visit_count=0, last_completed_date=None),
                    addresses=[], street_lines=[], s12_front=asset))
    if with_ib:
        first = dict(address_id=str(uuid4()), address_revision=1, label="Fiktiv adresse A")
        second = dict(address_id=str(uuid4()), address_revision=1, label="Fiktiv adresse B")
        third = dict(address_id=str(uuid4()), address_revision=1, label="Fiktiv adresse C")
        data["card"]["addresses"] = [first, second, third]
        day = service_day(db, started)
        data["ib_entries"] = [
            dict(ib_id=str(uuid4()), ib_revision=1, address_id=row["address_id"],
                 ib_date=(day - timedelta(days=offset)).isoformat())
            for row, offset in ((first, 1), (second, 2))
        ]
        data["ib_count"] = len(data["ib_entries"])
    grant = {k: data[k] for k in ("card_id", "generation", "handover_id",
                                  "card_revision", "projection_revision")}
    sender, d_stream, p_stream = map(fixture_uuid, ("sender", "desktop-stream", "portal-stream"))
    version = fixture_contract(db)

    def event(kind, payload, sequence):
        return _pack(dict(contract_version=version, installation_id=sender,
                          peer_id=installation, security_epoch_id=epoch, event_id=str(uuid4()),
                          operation_id=str(uuid4()), request_id=str(uuid4()),
                          occurred_at=started.isoformat().replace("+00:00", "Z"),
                          stream_id=d_stream, stream_sequence=sequence, event_type=kind,
                          payload=payload, payload_sha256=sha256(_pack(payload)).hexdigest()))

    projection = event("card.projection.upsert", data, 1)
    reservation = event("reservation.grant", grant, 2)
    minimal_data = {k: v for k, v in data.items() if k not in ("ib_entries", "ib_count")}
    minimal = _pack({**minimal_data, "card": {"base": data["card"]["base"]}})
    fresh = Freshness(installation, epoch, started, valid_until, True, clock_skew_seconds=0)
    proof = LocalCardProof(db, projection, _pack(data), minimal, reservation, asset_hash, fresh)
    if with_ib:
        from .ib import IBChanges
        service = IBChanges(db, accounts, authority=proof, stream_id=p_stream,
                            synthetic_ib_enabled=True, synthetic_ib_display=True,
                            synthetic_ib_edit=True, synthetic_ib_case_list=True)
    else:
        service = ProtectedCardDelivery(db, accounts, authority=proof, stream_id=p_stream)
    if persistent_beta:
        stored = db.execute("SELECT card_id,payload,grant_payload FROM c16_projections").fetchall()
        if stored:
            require(stored == [(card_id, minimal, _pack(grant))])
            return service
    db.execute("BEGIN IMMEDIATE")
    try:
        # Seed the fictional source once. Only normal guarded Portal actions
        # can mutate the ledger after startup; no simulated ACK is ever sent.
        checks = []
        require(service.ingest_desktop(projection, final_checks=checks))
        require(service.ingest_desktop(reservation, final_checks=checks))
        require(datetime.now(timezone.utc) < min(check() for check in checks))
        db.execute("COMMIT")
    finally:
        if db.in_transaction:
            db.execute("ROLLBACK")
    return service
