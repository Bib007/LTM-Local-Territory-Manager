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
    def from_shared_offer(cls, raw, offer, *, registry, binding, credential_id, slot, scope, acknowledged=False):
        require(type(raw) is bytes and 0 < len(raw) <= MAX_SYNC)
        snapshot = json.loads(raw,object_pairs_hook=_unique)
        fields = {"state","events","cards","credential_id","desktop_pin","portal_pin",
                  "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit"}
        require(type(snapshot) is dict and _pack(snapshot) == raw and type(acknowledged) is bool)
        extended = "membership_delivery_commit" in snapshot
        require(not extended or acknowledged)
        if extended:
            fields.add("membership_delivery_commit")
            uuid(snapshot["membership_delivery_commit"])
        require(snapshot.keys() == fields)
        require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
        uuid(snapshot["directory_delivery_commit"])
        group,batch = decode_shared_group_offer(offer,card_pair=binding)
        group.match_live_group(scope,card_pair=binding)
        require((batch["from_sequence"],batch["to_sequence"]) == (2,4)
                and type(snapshot["events"]) is list and len(snapshot["events"]) == (5 if extended else 4)
                and snapshot["events"][1:4] == batch["events"]
                and snapshot["cards"] == [[group.card_id,"reserved",group.card_revision,group.projection_revision]])
        candidates = [snapshot["events"][0]]
        if extended:
            candidates.append(snapshot["events"][4])
        require(sorted(snapshot["directory_admin"]) == sorted(auth["event_id"] for auth in candidates))
        members = []
        actor = None
        for auth in candidates:
            body = auth["payload"]
            require(auth["event_type"] == "authorization.snapshot" and body["enabled"] is True
                    and body["role"] == "publisher" and body["group_id"] == group.group_id)
            pair = (body["account_id"],body["publisher_id"])
            require(all(pair[0] != earlier[0] and pair[1] != earlier[1] for earlier in members))
            members.append(pair)
            if pair == (scope.account_id,scope.publisher_id):
                actor = auth
        require(actor is not None)
        projection = batch["events"][1]["payload"]
        require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
        verify_front_only(projection["card"])
        start = registry.clock()
        window = registry.deadlines.capture(start,int(start)+5)
        result = cls(snapshot,window,registry=registry,binding=binding,credential_id=credential_id,
                     desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
                     accounts=members,ib_enabled=False)
        result.actor_event = actor
        result.history_watermark = 5 if extended else 4
        result.history_commit = snapshot.get("membership_delivery_commit",snapshot["directory_delivery_commit"])
        result.group = group
        result.batch = batch
        result._raw_audience = encode_shared_reservation(group)
        require(sha256(result._raw_audience).hexdigest() == result.snapshot["state"]["targeted_tail_sha256"])
        return result

    def current_account_freshness(self, state, installation, epoch):
        check = getattr(self,"_reviewed_live_access",None)
        if check is None:
            return None
        event = self.actor_event["payload"]
        check(event)
        if ((installation,epoch) != self.binding.identity()[1:3]
                or (state.account_id,state.publisher_id,state.group_id,state.revision,state.role)
                    != (event["account_id"],event["publisher_id"],event["group_id"],event["auth_revision"],"publisher")
                or not state.enabled or state.local_deny):
            return None
        return self.freshness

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
