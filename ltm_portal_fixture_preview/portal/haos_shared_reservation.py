"""Private HAOS group binding for an exact, durably witnessed reservation."""
from dataclasses import dataclass
from hashlib import sha256
import json

from .access_policy import Freshness, positive, require, uuid
from .contract_version import V2
from .haos_deployment import _unique
from .shared_group_card_delivery import GroupReservationAudience

_KIND = "haos-beta-shared-reservation-1"
_PEER = ("desktop_id", "installation_id", "epoch_id")
_GRANT = ("card_id", "generation", "handover_id", "card_revision", "projection_revision")
_KEYS = (*_PEER, *_GRANT, "group_id")
_NUMBERS = ("generation", "card_revision", "projection_revision")
_MAX_BYTES = 640


@dataclass(frozen=True, repr=False)
class SharedReservationBinding:
    desktop_id: str
    installation_id: str
    epoch_id: str
    card_id: str
    generation: int
    handover_id: str
    card_revision: int
    projection_revision: int
    group_id: str

    def checked(self):
        for key in _KEYS:
            value = getattr(self, key)
            if key in _NUMBERS:
                require(positive(value) < 2**53)
            else:
                uuid(value)
        return self

    def match_grant(self, grant, *, card_pair):
        from .peer_pairing import Binding

        self.checked()
        require(type(card_pair) is Binding and card_pair.contract_version == V2
                and card_pair.checked().identity()[:3] == (self.desktop_id, self.installation_id, self.epoch_id)
                and type(grant) is dict and grant.keys() == set(_GRANT)
                and all((positive(grant[k]) if k in _NUMBERS else uuid(grant[k])) ==
                        getattr(self, k) for k in _GRANT))
        return self

    def match_live_group(self, scope, *, card_pair):
        """Exact live membership; never use the group in a browser payload."""
        from .haos_peer_transport import VerifiedDesktopScope
        from .peer_pairing import Binding

        self.checked()
        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.role == "publisher"
                and scope.invitation is None and type(scope.binding) is Binding
                and type(card_pair) is Binding and card_pair.contract_version == V2)
        login = scope.binding.checked()
        card_pair.checked()
        require((card_pair.identity()[:3], card_pair.desktop_pin, card_pair.portal_pin)
                == (login.identity()[:3], login.desktop_pin, login.portal_pin)
                and card_pair.identity()[:3] == (self.desktop_id, self.installation_id, self.epoch_id)
                and (scope.installation_id, scope.epoch_id, scope.group_id)
                    == (self.installation_id, self.epoch_id, self.group_id))
        uuid(scope.account_id)
        uuid(scope.publisher_id)
        positive(scope.revision)
        return self


def encode_shared_reservation(value):
    require(type(value) is SharedReservationBinding)
    value.checked()
    fields = {k: getattr(value, k) for k in _KEYS}
    return json.dumps({"kind": _KIND, **fields}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def decode_shared_reservation(raw):
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_BYTES)
    value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
    require(type(value) is dict and value.keys() == {"kind", *_KEYS} and value["kind"] == _KIND)
    result = SharedReservationBinding(**{k: value[k] for k in _KEYS})
    require(encode_shared_reservation(result) == raw)
    return result


def checked_shared_audience(raw, *, grant, card_pair, witnessed_digest, freshness):
    """The trusted journal adapter supplies the verified original commitment.

    Checking these bytes doesn't turn a caller-chosen hash into a witness.
    Transport, journal validation and fresh account membership stay separate.
    """
    binding = decode_shared_reservation(raw).match_grant(grant, card_pair=card_pair)
    require(sha256(raw).hexdigest() == witnessed_digest
            and type(freshness) is Freshness and freshness.verified is True
            and (freshness.installation_id, freshness.epoch_id) == (binding.installation_id, binding.epoch_id))
    return GroupReservationAudience(*(getattr(binding, k) for k in (*_GRANT, "group_id")), freshness)

_OFFER_KIND = "haos-beta-shared-group-offer-1"
_MAX_OFFER_BYTES = 8 * 1024 * 1024


def encode_shared_group_offer(scope, batch, *, card_pair):
    """Distinguish the group audience from exact-recipient and legacy frames."""
    from .haos_targeted_reservation import _check_reservation_batch

    require(type(scope) is SharedReservationBinding)
    scope.match_grant(_check_reservation_batch(batch), card_pair=card_pair)
    return _restore_shared_group_offer(scope,batch)


def _restore_shared_group_offer(scope, batch):
    """Reconstruct bytes from already protected local journal evidence."""
    import rfc8785

    from .haos_targeted_reservation import _check_reservation_batch

    require(type(scope) is SharedReservationBinding)
    scope.checked()
    grant = _check_reservation_batch(batch)
    require((batch["installation_id"],batch["peer_id"],batch["security_epoch_id"])
            == tuple(getattr(scope,k) for k in _PEER)
            and all(type(value) is type(getattr(scope,k)) and value == getattr(scope,k)
                    for k,value in grant.items()))
    raw = rfc8785.dumps({"kind":_OFFER_KIND, "audience":json.loads(encode_shared_reservation(scope)),
                         "batch":batch})
    require(len(raw) <= _MAX_OFFER_BYTES)
    return raw


def decode_shared_group_offer(raw, *, card_pair):
    """Correlation only: the independently checked Desktop snapshot still is required."""
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_OFFER_BYTES)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError:
        require(False)
    require(type(value) is dict and value.keys() == {"kind", "audience", "batch"}
            and value["kind"] == _OFFER_KIND)
    encoded = json.dumps(value["audience"], sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    scope = decode_shared_reservation(encoded)
    require(encode_shared_group_offer(scope, value["batch"], card_pair=card_pair) == raw)
    return scope, value["batch"]
