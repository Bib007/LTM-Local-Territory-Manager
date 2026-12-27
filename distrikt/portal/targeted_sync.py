"""Private, explicitly provisioned D21 receiver for a targeted reservation."""
from contextvars import ContextVar

from .access_policy import Freshness, require
from .contract_version import V2
from .haos_targeted_reservation import decode_targeted_offer
from .ib import IBChanges
from .targeted_card_delivery import (ReservationRecipient, TargetedCardDelivery,
                                      TargetedRecipientChecks)


class _TargetedIBFixture(TargetedRecipientChecks, IBChanges):
    pass


class TargetedInboxMixin:
    """Reuse the guarded D21 transaction and its post-commit ACK.

    The caller must supply independently verified, current Desktop recipient
    evidence. The offer is compared to it, never trusted as the evidence
    itself. This is not a public route or normal HAOS-start adapter.
    """

    def _init_targeted_intake(self, trusted_recipient):
        require(trusted_recipient is None or
                (callable(trusted_recipient) and self.binding.contract_version == V2))
        self._trusted_recipient = trusted_recipient
        self._incoming_offer = ContextVar("ltm_private_targeted_offer", default=None)

    def receive_targeted(self, request, raw_offer, *, connection, source):
        require(callable(self._trusted_recipient) and self._incoming_offer.get() is None)
        binding, batch = decode_targeted_offer(raw_offer)
        require((binding.desktop_id, binding.installation_id, binding.epoch_id)
                == self.binding.identity()[:3])
        token = self._incoming_offer.set((binding,batch))
        try:
            return self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
        finally:
            self._incoming_offer.reset(token)

    def _check_incoming_context(self, db, message, source):
        if self._trusted_recipient is None:
            return
        context = self._incoming_offer.get()
        batch = message["body"].get("batch")
        has_grant = batch is not None and any(e["event_type"] == "reservation.grant" for e in batch["events"])
        if context is None:
            require(not has_grant)  # No shared-pool fallback at this receiver.
            return
        binding, expected = context
        require(message["endpoint"] == "/v1/sync/exchange" and batch == expected)
        wanted = self._match_source(source,binding)
        if db.execute("SELECT 1 FROM c64_reservations WHERE card_id=? AND generation=?",
                      (binding.card_id,binding.generation)).fetchone():
            # The replay fast path must not acknowledge a different recipient.
            stored = db.execute("""SELECT account_id,publisher_id,group_id,authorization_revision
                FROM c64_reservation_recipients WHERE card_id=? AND generation=?""",
                (binding.card_id,binding.generation)).fetchone()
            require(stored == (wanted.account_id,wanted.publisher_id,wanted.group_id,
                               wanted.authorization_revision))
        else:
            from .storage import require_open_d21_recipient
            require_open_d21_recipient(db,wanted.account_id,binding.epoch_id)

    def _match_source(self, source, binding):
        found = self._trusted_recipient(source,binding.card_id,binding.generation,binding.handover_id,
                                        binding.card_revision,binding.projection_revision)
        require(type(found) is ReservationRecipient
                and all(getattr(found,k) == getattr(binding,k) for k in (
                    "card_id","generation","handover_id","card_revision","projection_revision",
                    "account_id","publisher_id","group_id","authorization_revision"))
                and type(found.freshness) is Freshness and found.freshness.verified is True
                and (found.freshness.installation_id,found.freshness.epoch_id)
                    == (binding.installation_id,binding.epoch_id)
                and found.freshness.issued_at <= self.clock() < found.freshness.expires_at)
        return found

    def _targeted_api(self, db, accounts, source):
        context = self._incoming_offer.get()

        def recipient_for(*keys):
            if context is not None:
                binding, _ = context
                require(keys == (binding.card_id,binding.generation,binding.handover_id,
                                 binding.card_revision,binding.projection_revision))
                return self._match_source(source,binding)
            return self._trusted_recipient(source,*keys)

        kwargs = dict(authority=source,stream_id=self.portal_stream,clock=self.clock,recipient_for=recipient_for)
        if self._synthetic_ib_enabled:
            return _TargetedIBFixture(db,accounts,synthetic_ib_enabled=True,authoritative_snapshots=True,**kwargs)
        return TargetedCardDelivery(db,accounts,**kwargs)
