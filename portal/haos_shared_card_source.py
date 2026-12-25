"""Receive and check a group-scoped front before private HAOS journal intake."""
from hashlib import sha256
import json

from .access_policy import require, uuid
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .haos_card_front import verify_front_only
from .haos_card_source import ReviewedCardSource
from .haos_deployment import _unique
from .haos_shared_reservation import (checked_shared_audience, decode_shared_group_offer,
                                     encode_shared_reservation)


class SharedCardSource(ReviewedCardSource):
    """The source is not actionable until the independent Desktop lease is held."""

    @classmethod
    def from_shared_offer(cls, raw, offer, *, registry, binding, credential_id, slot, scope):
        require(type(raw) is bytes and 0 < len(raw) <= MAX_SYNC)
        snapshot = json.loads(raw,object_pairs_hook=_unique)
        require(type(snapshot) is dict and _pack(snapshot) == raw and snapshot.keys() == {
            "state","events","cards","credential_id","desktop_pin","portal_pin",
            "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit"})
        require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
        uuid(snapshot["directory_delivery_commit"])
        group,batch = decode_shared_group_offer(offer,card_pair=binding)
        group.match_live_group(scope,card_pair=binding)
        require((batch["from_sequence"],batch["to_sequence"]) == (2,4)
                and type(snapshot["events"]) is list and len(snapshot["events"]) == 4
                and snapshot["events"][1:] == batch["events"]
                and snapshot["cards"] == [[group.card_id,"reserved",group.card_revision,group.projection_revision]])
        auth = snapshot["events"][0]
        body = auth["payload"]
        require(auth["event_type"] == "authorization.snapshot" and body["enabled"] is True
                and body["role"] == "publisher" and snapshot["directory_admin"] == [auth["event_id"]]
                and (body["account_id"],body["publisher_id"],body["group_id"])
                    == (scope.account_id,scope.publisher_id,scope.group_id))
        projection = batch["events"][1]["payload"]
        require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
        verify_front_only(projection["card"])
        start = registry.clock()
        window = registry.deadlines.capture(start,int(start)+5)
        result = cls(snapshot,window,registry=registry,binding=binding,credential_id=credential_id,
                     desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
                     accounts=((scope.account_id,scope.publisher_id),),ib_enabled=False)
        result.group = group
        result.batch = batch
        result._raw_audience = encode_shared_reservation(group)
        require(sha256(result._raw_audience).hexdigest() == result.snapshot["state"]["targeted_tail_sha256"])
        return result

    def audience_under_witness(self, marker):
        from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

        # No network IO here; desktop_offer already verified and holds the
        # exact pointer. Callers must keep that lease through journal commit.
        require(type(marker) is PairMarker and marker._desktop_offer is not None
                and marker._desktop_offer == _pointer("desktop",self.snapshot["state"]))
        self.check()
        return checked_shared_audience(self._raw_audience,grant=self.batch["events"][-1]["payload"],
            card_pair=self.binding,witnessed_digest=self.snapshot["state"]["targeted_tail_sha256"],
            freshness=self.freshness)
