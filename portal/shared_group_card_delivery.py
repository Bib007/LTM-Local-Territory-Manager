"""Group authorization for a shared reservation, separate from addressed cards."""
from dataclasses import dataclass

from .access_policy import Freshness, positive, require, uuid
from .card_delivery import ProtectedCardDelivery
from .domain_guard import require_domain


@dataclass(frozen=True, repr=False)
class GroupReservationAudience:
    card_id: str
    generation: int
    handover_id: str
    card_revision: int
    projection_revision: int
    group_id: str
    freshness: Freshness


class SharedGroupCardDelivery(ProtectedCardDelivery):
    """C17/C64 backed by a trusted, independently checked Desktop audience.

    The provider must bind the audience to the original committed grant (not
    a browser field, current account preference or bare TLS reachability).
    Neither this class nor a bare C64 grant supplies that proof. Normal HAOS
    must explicitly wire a provider for shared grants before using this class.
    """

    def __init__(self, *args, audience_for, **kwargs):
        require(callable(audience_for))
        self._audience_for = audience_for
        super().__init__(*args, **kwargs)

    def _checked_audience(self, data):
        require_domain(self._db)
        keys = (uuid(data["card_id"]), positive(data["generation"]), uuid(data["handover_id"]),
                positive(data["card_revision"]), positive(data["projection_revision"]))
        require(self._db.execute("""SELECT 1 FROM c64_reservation_recipients
            WHERE card_id=? AND generation=?""", keys[:2]).fetchone() is None)
        audience = self._audience_for(*keys)
        require(type(audience) is GroupReservationAudience
                and (uuid(audience.card_id), positive(audience.generation), uuid(audience.handover_id),
                     positive(audience.card_revision), positive(audience.projection_revision)) == keys)
        uuid(audience.group_id)
        self._fresh(audience.freshness)
        return audience

    def _grant(self, data, old, evidence):
        audience = self._checked_audience(data)
        proofs = super()._grant(data, old, evidence)
        require(self._checked_audience(data) == audience)
        self._db.execute("INSERT INTO c64_shared_groups VALUES (?,?,?)",
                         (audience.card_id,audience.generation,audience.group_id))
        return (*proofs, audience.freshness)

    def committed_audience(self, audience):
        require_domain(self._db)
        return self._db.execute("SELECT group_id FROM c64_shared_groups WHERE card_id=? AND generation=?",
                                (audience.card_id,audience.generation)).fetchone() == (audience.group_id,)

    def _claim_readiness(self, policy, session, actor, proof, data, loan, date):
        audience = self._checked_audience(data)
        require(actor.role == "publisher" and actor.group_id == audience.group_id
                and self.committed_audience(audience))
        material = super()._claim_readiness(policy, session, actor, proof, data, loan, date)

        def guard(claimed):
            proofs = material(claimed)
            require(self._checked_audience(data) == audience and self.committed_audience(audience))
            return (*proofs, audience.freshness)

        guard(False)
        return guard
