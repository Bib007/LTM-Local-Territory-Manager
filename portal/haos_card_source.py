"""Proof shape for one normal addressed offer before guarded Portal intake."""
from time import monotonic
import json
from hashlib import sha256

from scripts.ltm2_fictional_sync_witness import CommittedSource
from .access_policy import require, uuid
from .card_assignments import _pack
from .card_delivery import FrontApproval, MAX_SYNC
from .haos_card_front import verify_front_only
from .haos_deployment import _unique
from .haos_targeted_reservation import decode_targeted_offer, encode_recipient_binding


class ReviewedCardSource(CommittedSource):
    """The canonical front is necessary, never sufficient for delivery.

    The guarded writer must still match this journal digest to the independent
    marker on the original authenticated connection and verify the prior D66
    commit. No schema field, date, hash or PDF is standalone authority.
    """
    @classmethod
    def from_offer(cls, raw, offer, *, registry, binding, credential_id, slot, scope, witnessed_revision):
        require(type(raw) is bytes and 0 < len(raw) <= MAX_SYNC)
        snapshot = json.loads(raw,object_pairs_hook=_unique)
        require(type(snapshot) is dict and _pack(snapshot) == raw and snapshot.keys() == {
            "state","events","cards","credential_id","desktop_pin","portal_pin",
            "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit"})
        require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
        uuid(snapshot["directory_delivery_commit"])
        target,batch = decode_targeted_offer(offer)
        target.match_current_scope(scope,card_pair=binding,witnessed_card_revision=witnessed_revision)
        require((batch["from_sequence"],batch["to_sequence"]) == (2,4)
                and type(snapshot["events"]) is list and len(snapshot["events"]) == 4
                and snapshot["events"][1:] == batch["events"]
                and snapshot["state"]["targeted_tail_sha256"] == sha256(encode_recipient_binding(target)).hexdigest()
                and snapshot["cards"] == [[target.card_id,"reserved",target.card_revision,target.projection_revision]])
        auth = snapshot["events"][0]
        body = auth["payload"]
        require(auth["event_type"] == "authorization.snapshot" and body["enabled"] is True
                and body["role"] == "publisher" and snapshot["directory_admin"] == [auth["event_id"]]
                and (body["account_id"],body["publisher_id"],body["group_id"],body["auth_revision"])
                    == (scope.account_id,scope.publisher_id,scope.group_id,witnessed_revision))
        projection = batch["events"][1]["payload"]
        require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
        verify_front_only(projection["card"])
        start = registry.clock()
        window = registry.deadlines.capture(start,int(start)+5)
        return cls(snapshot,window,registry=registry,binding=binding,credential_id=credential_id,
                   desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
                   accounts=((scope.account_id,scope.publisher_id),),ib_enabled=False)

    def bind_current_access(self, *, target, read_live_scope, deadline, verify_history):
        """Use an independent, single-operation account proof for an acknowledged prefix."""
        require(not hasattr(self, "_reviewed_live_access") and callable(read_live_scope)
                and callable(verify_history) and monotonic() < deadline)
        original = read_live_scope()
        event = self.snapshot["events"][0]["payload"]

        def current(account):
            require(monotonic() < deadline and read_live_scope() == original and account == event)
            self.check()
            target.match_current_scope(original, card_pair=self.binding,
                                       witnessed_card_revision=event["auth_revision"])

        require(verify_history(current) is True)
        current(event)
        self._reviewed_live_access = current

    def current_account_freshness(self, state, installation, epoch):
        """Never return the original D66 lease as fresh authorization."""
        check = getattr(self, "_reviewed_live_access", None)
        if check is None:
            return None
        event = self.snapshot["events"][0]["payload"]
        check(event)
        if ((installation,epoch) != self.binding.identity()[1:3]
                or (state.account_id,state.publisher_id,state.group_id,state.revision,state.role)
                    != (event["account_id"],event["publisher_id"],event["group_id"],event["auth_revision"],"publisher")
                or not state.enabled or state.local_deny):
            return None
        return self.freshness

    def verify_front(self, raw):
        self.check()
        event = next((e for e in self.events.values() if e["event_type"] == "card.projection.upsert"
                      and _pack(e["payload"]) == raw),None)
        if event is None:
            return None
        asset = verify_front_only(event["payload"]["card"])
        return FrontApproval(sha256(raw).hexdigest(),asset["content_sha256"],True,self.freshness)
