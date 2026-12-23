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
