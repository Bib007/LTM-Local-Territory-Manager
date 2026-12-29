"""Private congregation-wide publication binding, distinct from group offers.

Canonical bytes are neither authorization nor a witness. This adapter can
only be wired to the authenticated Desktop journal after the paired writer
commits this exact audience and the same paper-removal proof.
"""
from dataclasses import dataclass
from hashlib import sha256
import json

from .access_policy import Freshness, positive, require, uuid
from .congregation_card_delivery import CongregationReservationGrant, _PUBLISHER_ROLES
from .contract_version import V1, V2
from .haos_deployment import _unique
from .haos_targeted_reservation import _check_reservation_batch
from .peer_pairing import Binding


_KIND = "haos-beta-congregation-reservation-1"
_OFFER_KIND = "haos-beta-congregation-offer-1"
_MAX_OFFER_BYTES = 8 * 1024 * 1024
_PEER = ("desktop_id", "installation_id", "epoch_id")
_GRANT = ("card_id", "generation", "handover_id", "card_revision", "projection_revision")
_NUMBERS = frozenset(("generation", "card_revision", "projection_revision"))
_KEYS = (*_PEER, *_GRANT)


@dataclass(frozen=True, repr=False)
class CongregationReservationBinding:
    desktop_id: str
    installation_id: str
    epoch_id: str
    card_id: str
    generation: int
    handover_id: str
    card_revision: int
    projection_revision: int

    def checked(self):
        for key in _KEYS:
            value = getattr(self, key)
            if key in _NUMBERS:
                require(positive(value) < 2**53)
            else:
                uuid(value)
        return self

    def match_batch(self, batch):
        self.checked()
        grant = _check_reservation_batch(batch)
        require((batch["installation_id"], batch["peer_id"], batch["security_epoch_id"])
                    == tuple(getattr(self, k) for k in _PEER)
                and all(type(grant[k]) is type(getattr(self, k))
                        and grant[k] == getattr(self, k) for k in _GRANT))
        return self

    def match_current_scope(self, scope, *, card_pair):
        from .haos_peer_transport import VerifiedDesktopScope

        self.checked()
        require(type(card_pair) is Binding and card_pair.contract_version == V2
                and type(scope) is VerifiedDesktopScope and scope.enabled is True
                and scope.invitation is None and scope.role in _PUBLISHER_ROLES
                and type(scope.binding) is Binding and scope.binding.contract_version == V1)
        require(card_pair.checked().identity()[:3] == tuple(getattr(self, k) for k in _PEER)
                and scope.binding.checked().identity()[:3] == card_pair.identity()[:3]
                and (scope.binding.desktop_pin, scope.binding.portal_pin)
                    == (card_pair.desktop_pin, card_pair.portal_pin)
                and (scope.installation_id, scope.epoch_id) == (self.installation_id, self.epoch_id))
        uuid(scope.account_id)
        uuid(scope.publisher_id)
        uuid(scope.group_id)
        positive(scope.revision)
        return self


def encode_congregation_reservation(binding):
    require(type(binding) is CongregationReservationBinding)
    binding.checked()
    return json.dumps({"kind": _KIND, **{k: getattr(binding, k) for k in _KEYS}},
                      ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")


def decode_congregation_reservation(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 640)
    value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
    require(type(value) is dict and value.keys() == {"kind", *_KEYS} and value["kind"] == _KIND)
    result = CongregationReservationBinding(**{k: value[k] for k in _KEYS})
    require(encode_congregation_reservation(result) == raw)
    return result


def encode_congregation_offer(binding, batch):
    """Frame the explicit audience and exact Desktop events as one message."""
    import rfc8785

    require(type(binding) is CongregationReservationBinding)
    binding.match_batch(batch)
    raw = rfc8785.dumps({"kind": _OFFER_KIND,
                         "audience": json.loads(encode_congregation_reservation(binding)),
                         "batch": batch})
    require(len(raw) <= _MAX_OFFER_BYTES)
    return raw


def decode_congregation_offer(raw):
    """Validate message shape only, never the sender or the current witness."""
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_OFFER_BYTES)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError:
        require(False)
    require(type(value) is dict and value.keys() == {"kind", "audience", "batch"}
            and value["kind"] == _OFFER_KIND and type(value["audience"]) is dict)
    binding = decode_congregation_reservation(json.dumps(value["audience"], ensure_ascii=True,
                                     separators=(",", ":"), sort_keys=True).encode("ascii"))
    batch = value["batch"]
    require(encode_congregation_offer(binding, batch) == raw)
    return binding, batch


def checked_congregation_grant(raw, *, batch, card_pair, scope, witnessed_digest, freshness):
    """Match the witnessed audience to the exact freeze/projection/grant.

    The caller must obtain witnessed_digest and freshness from an independently
    checked committed journal, never from this frame or the browser. The
    receiver still owns all transaction, transport and scope rechecks.
    """
    binding = decode_congregation_reservation(raw).match_current_scope(scope, card_pair=card_pair)
    binding.match_batch(batch)
    require(sha256(raw).hexdigest() == witnessed_digest
            and type(freshness) is Freshness and freshness.verified is True
            and (freshness.installation_id, freshness.epoch_id)
                == (binding.installation_id, binding.epoch_id))
    return CongregationReservationGrant(*(getattr(binding, k) for k in _GRANT), freshness)
