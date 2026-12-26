"""Versioned private recipient binding for a committed digital reservation.

This is not a new A05 grant and never changes the V2 shared-pool schema.
Only an authenticated, independently checked Desktop record may supply it.
Decoding a message grants no access or freshness by itself.
"""
from dataclasses import dataclass
import json

from .access_policy import positive, require, uuid
from .haos_deployment import _unique

_KIND = "haos-beta-targeted-reservation-1"
_MAX_BYTES = 640
_GRANT = ("card_id", "generation", "handover_id", "card_revision", "projection_revision")
_RECIPIENT = ("account_id", "publisher_id", "group_id", "authorization_revision")
_PEER = ("desktop_id", "installation_id", "epoch_id")
_KEYS = (*_PEER, *_GRANT, *_RECIPIENT)
_COUNTERS = frozenset(("generation", "card_revision", "projection_revision", "authorization_revision"))


@dataclass(frozen=True, repr=False)
class TargetedReservationBinding:
    desktop_id: str
    installation_id: str
    epoch_id: str
    card_id: str
    generation: int
    handover_id: str
    card_revision: int
    projection_revision: int
    account_id: str
    publisher_id: str
    group_id: str
    authorization_revision: int

    def checked(self):
        for key in _KEYS:
            value = getattr(self, key)
            if key in _COUNTERS:
                require(positive(value) < 2**53)
            else:
                uuid(value)
        return self

    def match_grant(self, grant, *, desktop_id, installation_id, epoch_id):
        """Require the exact peer and immutable grant, not just a card ID."""
        self.checked()
        require(type(grant) is dict and grant.keys() == set(_GRANT)
                and (uuid(desktop_id), uuid(installation_id), uuid(epoch_id)) ==
                    (self.desktop_id, self.installation_id, self.epoch_id))
        require(all((positive(grant[k]) if k in _COUNTERS else uuid(grant[k])) ==
                    getattr(self, k) for k in _GRANT))
        return self

    def match_current_scope(self, scope, *, card_pair, witnessed_card_revision):
        """Check exact recipient against the independently verified live account.

        The trusted adapter must obtain the card revision from the witnessed
        journal. This is not a revision translation or a grant; it does not
        replace the operation's own live scope, journal and transport checks.
        """
        from .contract_version import V2
        from .haos_peer_transport import VerifiedDesktopScope
        from .peer_pairing import Binding

        self.checked()
        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.role == "publisher"
                and scope.invitation is None and type(scope.binding) is Binding
                and type(card_pair) is Binding and card_pair.contract_version == V2)
        login_pair = scope.binding.checked()
        card_pair.checked()
        require((card_pair.identity()[:3], card_pair.desktop_pin, card_pair.portal_pin)
                == (login_pair.identity()[:3], login_pair.desktop_pin, login_pair.portal_pin)
                and card_pair.identity()[:3] == (self.desktop_id, self.installation_id, self.epoch_id)
                and (scope.installation_id, scope.epoch_id) == (self.installation_id, self.epoch_id)
                and (scope.account_id, scope.publisher_id, scope.group_id)
                    == (self.account_id, self.publisher_id, self.group_id)
                and positive(witnessed_card_revision) == self.authorization_revision)
        return self


def encode_recipient_binding(value):
    require(type(value) is TargetedReservationBinding)
    value.checked()
    fields = {k: getattr(value, k) for k in _KEYS}
    return json.dumps({"kind": _KIND, **fields}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def decode_recipient_binding(raw):
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_BYTES)
    value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
    require(type(value) is dict and value.keys() == {"kind", *_KEYS} and value["kind"] == _KIND)
    binding = TargetedReservationBinding(**{k:value[k] for k in _KEYS})
    require(encode_recipient_binding(binding) == raw)
    return binding


_OFFER_KIND = "haos-beta-targeted-offer-1"
_MAX_OFFER_BYTES = 8 * 1024 * 1024
_EVENT_ORDER = ("reservation.freeze", "card.projection.upsert", "reservation.grant")
_BATCH_IDENTITY = ("contract_version", "installation_id", "peer_id", "security_epoch_id", "stream_id")


def _check_reservation_batch(batch):
    require(type(batch) is dict
            and batch.keys() == {*_BATCH_IDENTITY, "from_sequence", "to_sequence", "events"})
    first, last = positive(batch["from_sequence"]), positive(batch["to_sequence"])
    require(last == first + 2 and batch["contract_version"] == "2.0.0")
    uuid(batch["stream_id"])
    events = batch["events"]
    require(type(events) is list and len(events) == len(_EVENT_ORDER))
    for index, (event, name) in enumerate(zip(events, _EVENT_ORDER)):
        require(type(event) is dict and event.get("event_type") == name
                and positive(event.get("stream_sequence")) == first + index
                and all(event.get(k) == batch[k] for k in _BATCH_IDENTITY)
                and all(uuid(event.get(k)) == uuid(events[0].get(k)) for k in ("operation_id", "request_id")))
    freeze, project, grant = [event.get("payload") for event in events]
    require(type(freeze) is dict and type(project) is dict
            and freeze.keys() == {"card_id","generation","handover_id","card_revision","paper_removed"}
            and freeze["paper_removed"] is True and project.get("scope") == "digital_reservation")
    require(type(grant) is dict and grant.keys() == set(_GRANT)
            and all(freeze[k] == grant[k] for k in freeze if k != "paper_removed")
            and all(project.get(k) == grant[k] for k in _GRANT))
    return grant


def _check_offer(binding, batch):
    require(type(binding) is TargetedReservationBinding)
    grant = _check_reservation_batch(batch)
    binding.match_grant(grant, desktop_id=batch["installation_id"],
                        installation_id=batch["peer_id"], epoch_id=batch["security_epoch_id"])


def encode_targeted_offer(binding, batch):
    """The recipient and the three committed events are one private message."""
    import rfc8785

    _check_offer(binding, batch)
    raw = rfc8785.dumps({"kind":_OFFER_KIND, "recipient":json.loads(encode_recipient_binding(binding)),
                         "batch":batch})
    require(len(raw) <= _MAX_OFFER_BYTES)
    return raw


def decode_targeted_offer(raw):
    """Check correlation only. Use existing D21 validation and witness before applying."""
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_OFFER_BYTES)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError:
        require(False)
    require(type(value) is dict and value.keys() == {"kind", "recipient", "batch"}
            and value["kind"] == _OFFER_KIND)
    encoded = json.dumps(value["recipient"], sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    binding = decode_recipient_binding(encoded)
    require(encode_targeted_offer(binding, value["batch"]) == raw)
    return binding, value["batch"]
