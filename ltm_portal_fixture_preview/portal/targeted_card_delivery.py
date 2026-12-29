"""Portal authorization for a reservation addressed to one approved publisher."""
from dataclasses import dataclass

from .access_policy import Freshness, positive, require, uuid
from .card_delivery import ProtectedCardDelivery
from .domain_guard import require_domain


@dataclass(frozen=True, repr=False)
class ReservationRecipient:
    card_id: str
    generation: int
    handover_id: str
    card_revision: int
    projection_revision: int
    account_id: str
    publisher_id: str
    group_id: str
    authorization_revision: int
    freshness: Freshness


def verified_reservation_recipient(binding, *, grant, desktop_id, installation_id, epoch_id, freshness):
    """Adapt only trusted restored/checked Desktop evidence, never browser data."""
    from .haos_targeted_reservation import TargetedReservationBinding

    require(type(binding) is TargetedReservationBinding and type(freshness) is Freshness
            and freshness.verified is True
            and (freshness.installation_id, freshness.epoch_id) == (installation_id, epoch_id))
    binding.match_grant(grant, desktop_id=desktop_id, installation_id=installation_id, epoch_id=epoch_id)
    return ReservationRecipient(binding.card_id, binding.generation, binding.handover_id,
        binding.card_revision, binding.projection_revision, binding.account_id, binding.publisher_id,
        binding.group_id, binding.authorization_revision, freshness)


class TargetedRecipientChecks:
    """Explicit, fail-closed targeted mode; no fallback to the shared card pool.

    The provider must supply the independently verified committed Desktop
    binding. An ordinary V2 grant, browser field, or simple TLS probe cannot
    supply the recipient. Existing C64 ownership and C17 material checks
    still run unchanged.
    """

    def __init__(self, *args, recipient_for, **kwargs):
        require(callable(recipient_for))
        self._recipient_for = recipient_for
        super().__init__(*args, **kwargs)

    @staticmethod
    def _keys(data):
        return (uuid(data["card_id"]), positive(data["generation"]), uuid(data["handover_id"]),
                positive(data["card_revision"]), positive(data["projection_revision"]))

    def _binding(self, keys):
        require_domain(self._db)
        target = self._recipient_for(*keys)
        require(type(target) is ReservationRecipient
                and (uuid(target.card_id), positive(target.generation), uuid(target.handover_id),
                     positive(target.card_revision), positive(target.projection_revision)) == keys)
        identity = (uuid(target.account_id), uuid(target.publisher_id), uuid(target.group_id),
                    positive(target.authorization_revision))
        self._fresh(target.freshness)
        return target, identity

    def _grant(self, data, old, evidence):
        keys = self._keys(data)
        target, identity = self._binding(keys)
        actor = self.authorization(target.account_id)
        require(actor is not None and actor.role == "publisher"
                and identity == (actor.account_id, actor.publisher_id, actor.group_id, actor.revision))
        proofs = super()._grant(data, old, evidence)
        self._db.execute("""INSERT INTO c64_reservation_recipients VALUES (?,?,?,?,?,?,?,?,?)""",
                         (*keys, *identity))
        # Never persist freshness. The binding is immutable for its generation,
        # but access still needs live proof on every read/claim.
        return (*proofs, target.freshness, actor.freshness)

    def _checked_recipient(self, actor, data):
        keys = self._keys(data)
        target, identity = self._binding(keys)
        require(identity == (actor.account_id, actor.publisher_id, actor.group_id, actor.revision))
        stored = self._db.execute("""SELECT card_id,generation,handover_id,card_revision,
            projection_revision,account_id,publisher_id,group_id,authorization_revision
            FROM c64_reservation_recipients WHERE card_id=? AND generation=?""", keys[:2]).fetchone()
        require(stored == (*keys, *identity))
        return target

    def _claim_readiness(self, policy, session, actor, proof, data, loan, date):
        # C17 runs this hook both for an available listing and for a new
        # claim. An unaddressed/other-account card is omitted or denied.
        recipient = self._checked_recipient(actor, data)
        existing = super()._claim_readiness(policy, session, actor, proof, data, loan, date)

        def guard(claimed):
            proofs = existing(claimed)
            require(self._checked_recipient(actor, data) == recipient)
            return (*proofs, recipient.freshness)

        guard(False)
        return guard


class TargetedCardDelivery(TargetedRecipientChecks, ProtectedCardDelivery):
    """C17 card delivery with an explicit recipient binding."""
