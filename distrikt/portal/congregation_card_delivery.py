"""Common Portal pool using the existing C64 claim ledger.

This domain adapter is not mounted by the current HAOS runtime. Enabling
it requires paired Desktop evidence of a deliberately congregation-wide
grant. An ordinary grant, a locally saved draft, a per-group grant, and
an invitation are never evidence of that choice.
"""
from dataclasses import dataclass

from .access_policy import Freshness, positive, require, uuid
from .card_delivery import ProtectedCardDelivery
from .domain_guard import require_domain


_PUBLISHER_ROLES = frozenset(("publisher", "group_assistant", "group_overseer"))


@dataclass(frozen=True, repr=False)
class CongregationReservationGrant:
    card_id: str
    generation: int
    handover_id: str
    card_revision: int
    projection_revision: int
    freshness: Freshness


class CongregationCardDelivery(ProtectedCardDelivery):
    """Use one C64 reservation and one claim transaction per card.

    The provider is a trusted paired reader, not a browser or local setting.
    It must authenticate the exact committed Desktop publication and
    validate its current paper fence. Return no grant if unavailable.
    """

    def __init__(self, *args, congregation_grant_for, **kwargs):
        require(callable(congregation_grant_for))
        self._congregation_grant_for = congregation_grant_for
        super().__init__(*args, **kwargs)

    def _checked_congregation_grant(self, data):
        require_domain(self._db)
        key = (uuid(data["card_id"]), positive(data["generation"]), uuid(data["handover_id"]),
               positive(data["card_revision"]), positive(data["projection_revision"]))
        # An existing group or addressed card cannot be widened in-place,
        # even if a provider returns a result for the same identity.
        for table in ("c64_reservation_recipients", "c64_shared_groups"):
            require(self._db.execute(
                f"SELECT 1 FROM {table} WHERE card_id=? AND generation=?", key[:2]
            ).fetchone() is None)
        grant = self._congregation_grant_for(*key)
        require(type(grant) is CongregationReservationGrant
                and (uuid(grant.card_id), positive(grant.generation), uuid(grant.handover_id),
                     positive(grant.card_revision), positive(grant.projection_revision)) == key
                and type(grant.freshness) is Freshness)
        self._fresh(grant.freshness)
        return grant

    def _grant(self, data, old, evidence):
        congregation = self._checked_congregation_grant(data)
        proofs = super()._grant(data, old, evidence)
        require(self._checked_congregation_grant(data) == congregation)
        return (*proofs, congregation.freshness)

    def _claim_readiness(self, policy, session, actor, proof, data, loan, date):
        require(actor.role in _PUBLISHER_ROLES)
        congregation = self._checked_congregation_grant(data)
        material = super()._claim_readiness(policy, session, actor, proof, data, loan, date)

        def guard(claimed):
            proofs = material(claimed)
            require(self._checked_congregation_grant(data) == congregation)
            return (*proofs, congregation.freshness)

        guard(False)
        return guard
