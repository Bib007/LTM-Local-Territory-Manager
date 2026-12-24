"""Normal paired Portal intake of an explicitly addressed district."""
from hashlib import sha256
from time import monotonic

from .access_policy import require
from .assignment_inbox import SyntheticInbox
from .beta_data_version import BetaDataVersion
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_targeted_reservation import decode_targeted_offer, encode_recipient_binding
from .card_assignments import _pack
from .targeted_card_delivery import verified_reservation_recipient


class _CongregationIntake(SyntheticInbox):
    """Shared D21 transaction only; never mount fixture, browser or offline modes."""
    def __init__(self, *, registry, binding, credential_id, slot, tls, witness_key,
                 marker, trusted_recipient):
        from .haos_deployment import isolated_owned_login_image
        from .haos_pair_setup import PORTAL
        from .storage import DB_NAME
        from scripts.ltm2_fictional_pair_marker import PairMarker

        self.path = PORTAL / "card-journal" / DB_NAME
        require(not isolated_owned_login_image() and registry.path == self.path
                and read_card_slot(self.path.parent, role="portal", binding=binding) == slot
                and type(marker) is PairMarker and marker._writer_role == "portal"
                and type(marker._send) is BetaDataVersion and marker._send.channel == "cards"
                and type(witness_key) is bytes and len(witness_key) == 32
                and sha256(witness_key).hexdigest() == slot["witness_key_sha256"]
                and callable(trusted_recipient))
        self._haos_fictional_slot = False
        self._initialize(registry, binding, credential_id, slot["desktop_stream"], slot["portal_stream"],
                         tls=tls, witness_key=witness_key, synthetic_ib_enabled=False,
                         fixture_marker=marker.participant("portal"), trusted_recipient=trusted_recipient)

    def receive(self, raw, *, endpoint, connection, source):
        require(endpoint == "/v1/sync/exchange" and self._incoming_offer.get() is not None)
        return super().receive(raw, endpoint=endpoint, connection=connection, source=source)

    def provision(self):
        require(False)

    def domain(self, *args, **kwargs):
        require(False)

    def offline_domain(self, *args, **kwargs):
        require(False)


def accept_addressed_card(request, offer, *, registry, binding, credential_id, tls,
                          connection, witness_key, source, desktop_state, witnessed_card_revision,
                          read_live_scope, deadline):
    """Persist one exact offer and return its separate signed durable receipt.

    The private caller must supply the already verified projection source
    and a local recheck of the same live Desktop authorization window.
    The recheck must not perform network I/O under the journal writer lock.
    A matching data-version, TLS connection or received offer is not authority.
    """
    from .haos_peer_transport import VerifiedDesktopScope

    require(callable(read_live_scope) and type(deadline) in (float, int) and monotonic() < deadline)
    target, batch = decode_targeted_offer(offer)
    require(source._registry is registry and source.binding == binding
            and source.credential_id == credential_id)
    scope = read_live_scope()
    require(type(scope) is VerifiedDesktopScope)
    target.match_current_scope(scope, card_pair=binding, witnessed_card_revision=witnessed_card_revision)
    marker, _ = _negotiate_portal_card_journal(connection, registry=registry, binding=binding,
                                               credential_id=credential_id, tls=tls, deadline=deadline)
    slot = read_card_slot(registry.path.parent, role="portal", binding=binding)
    projection = batch["events"][1]["payload"]
    require(projection.get("ib_count", 0) == 0 and not projection.get("ib_entries"))
    recipient = verified_reservation_recipient(target, grant=batch["events"][-1]["payload"],
        desktop_id=binding.desktop_id, installation_id=binding.portal_id, epoch_id=binding.epoch_id,
        freshness=source.freshness)
    grant_keys = (target.card_id,target.generation,target.handover_id,target.card_revision,target.projection_revision)

    def current_recipient(candidate, *keys):
        # The D21 transaction checks this again before write and publication.
        require(candidate is source and keys == grant_keys and read_live_scope() == scope
                and monotonic() < deadline)
        source.check()
        return recipient

    inbox = _CongregationIntake(registry=registry, binding=binding, credential_id=credential_id,
        slot=slot, tls=tls, witness_key=witness_key, marker=marker, trusted_recipient=current_recipient)
    require(desktop_state == source.snapshot["state"]
            and desktop_state["targeted_tail_sha256"] == sha256(encode_recipient_binding(target)).hexdigest()
            and len(source.snapshot["events"]) == 4
            and batch["events"] == source.snapshot["events"][1:]
            and (batch["from_sequence"], batch["to_sequence"]) == (2, 4))
    authority = source.snapshot["events"][0]
    with marker.desktop_offer(desktop_state):
        current_recipient(source, *grant_keys)
        # The account approval must be the one Portal already committed.
        # A fresh-looking account snapshot supplied by the sender never suffices.
        require(inbox.verify_committed_account_scope(_pack(authority), stream_id=slot["desktop_stream"],
            watermark=1, delivery_commit=source.snapshot["directory_delivery_commit"], connection=connection))
        response = inbox.receive_targeted(request, offer, connection=connection, source=source)
        current_recipient(source, *grant_keys)
        receipt = inbox.committed_targeted_receipt(request, response, offer, connection=connection)
        current_recipient(source, *grant_keys)
        return response, receipt
