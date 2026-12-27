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

    @classmethod
    def from_fixture_followup(cls, raw, prior_offer, pending_offer, *, registry, binding,
                              credential_id, slot, scope, acknowledged_only, second_acknowledged=False):
        """One selected group proof at the witnessed, isolated next-span frontier."""
        from .haos_offer_catalog import OfferEntry,checked_two_offer_frontier,read_catalog_entry

        require(type(acknowledged_only) is bool and type(second_acknowledged) is bool
                and (not second_acknowledged or acknowledged_only)
                and type(raw) is bytes and 0 < len(raw) <= MAX_SYNC)
        snapshot = json.loads(raw,object_pairs_hook=_unique)
        require(type(snapshot) is dict and _pack(snapshot)==raw and set(snapshot)-{"followup_delivery_commit"}=={
            "state","events","cards","credential_id","desktop_pin","portal_pin",
            "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit",
            "membership_delivery_commit"})
        require(snapshot["inbound"]==snapshot["ib_decisions"]==[] and snapshot["ib_updates"]=={})
        old_commit = uuid(snapshot["directory_delivery_commit"])
        member_commit = uuid(snapshot["membership_delivery_commit"])
        followup_commit = uuid(snapshot["followup_delivery_commit"]) if "followup_delivery_commit" in snapshot else None
        state,events = snapshot["state"],snapshot["events"]
        first,earlier = decode_shared_group_offer(prior_offer,card_pair=binding)
        second,later = decode_shared_group_offer(pending_offer,card_pair=binding)
        begin,tail = later["from_sequence"],later["to_sequence"]
        require(first.card_id != second.card_id and first.group_id == second.group_id
                and (earlier["from_sequence"],earlier["to_sequence"])==(2,4)
                and 6 <= begin <= 24 and tail==begin+2
                and type(events) is list and len(events)==tail==state["stream_sequence"]
                and events[1:4]==earlier["events"] and events[begin-1:]==later["events"]
                and sorted(snapshot["cards"])==sorted([[v.card_id,"reserved",v.card_revision,v.projection_revision]
                                                       for v in (first,second)]))
        first_raw,second_raw = encode_shared_reservation(first),encode_shared_reservation(second)
        old_entry = OfferEntry(first.card_id,first.generation,earlier["from_sequence"],
                               earlier["to_sequence"],sha256(first_raw).hexdigest())
        second_entry = OfferEntry(second.card_id,second.generation,later["from_sequence"],
                                  later["to_sequence"],sha256(second_raw).hexdigest())
        manifest = state["card_offer_catalog"]
        adopted = followup_commit is not None
        watermark = manifest["watermark"]
        entries = checked_two_offer_frontier(old_entry,second_entry,stream_id=state["stream_id"],
            sequence=state["stream_sequence"],watermark=watermark,witnessed_digest=manifest["sha256"])
        version = "haos-card-offer-catalog-fixture-v2" if adopted else "haos-card-offer-catalog-readonly-v1"
        require(manifest["format"]==version and adopted==(second_entry in entries)
                and (acknowledged_only if adopted else not second_acknowledged)
                and state["targeted_tail_sha256"]==second_entry.binding_sha256)
        selected = old_entry if acknowledged_only and not second_acknowledged else second_entry
        if acknowledged_only:
            require(read_catalog_entry(entries,stream_id=state["stream_id"],watermark=watermark,
                witnessed_digest=manifest["sha256"],card_id=selected.card_id,generation=selected.generation)==selected)
        group,batch,raw_audience = ((first,earlier,first_raw) if selected==old_entry else (second,later,second_raw))
        group.match_live_group(scope,card_pair=binding)
        authorizations = (events[0],*events[4:begin-1])
        require(sorted(snapshot["directory_admin"])==sorted(e["event_id"] for e in authorizations))
        members,actor = [],None
        for approval in authorizations:
            data = approval["payload"]
            require(approval["event_type"]=="authorization.snapshot" and data["enabled"] is True
                    and data["role"]=="publisher" and data["group_id"]==first.group_id)
            pair = (data["account_id"],data["publisher_id"])
            require(all(pair[0]!=other[0] and pair[1]!=other[1] for other in members))
            members.append(pair)
            if pair==(scope.account_id,scope.publisher_id):
                actor = approval
        require(actor is not None)
        for offered in (earlier,later):
            projection = offered["events"][1]["payload"]
            require(projection.get("ib_count",0)==0 and not projection.get("ib_entries"))
            verify_front_only(projection["card"])
        start = registry.clock()
        window = registry.deadlines.capture(start,int(start)+5)
        source = cls(snapshot,window,registry=registry,binding=binding,credential_id=credential_id,
                     desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
                     accounts=members,ib_enabled=False)
        source.actor_event = actor
        source.history_watermark = begin-1
        source.history_commit = member_commit
        source.group,source.batch,source._raw_audience = group,batch,raw_audience
        source._fixture_followup_commit = followup_commit
        source._fixture_catalog_entries = entries
        source._fixture_followup = (first,earlier,second,later,old_commit,member_commit,acknowledged_only)
        return source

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

    def isolated_catalog_audience(self, keys, marker):
        from scripts.ltm2_fictional_pair_marker import PairMarker,_pointer

        require(type(marker) is PairMarker and marker._desktop_offer==_pointer("desktop",self.snapshot["state"]))
        self.check()
        record = self._isolated_catalog_visible.get(keys[:2])
        require(record is not None)
        entry,group,batch,_,raw = record
        require(keys==(group.card_id,group.generation,group.handover_id,group.card_revision,group.projection_revision))
        return checked_shared_audience(raw,grant=batch["events"][-1]["payload"],card_pair=self.binding,
                                       witnessed_digest=entry.binding_sha256,freshness=self.freshness)

    def audience_under_witness(self, marker):
        from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

        if hasattr(self,"_isolated_catalog_visible"):
            group = self.group
            return self.isolated_catalog_audience((group.card_id,group.generation,group.handover_id,
                                                    group.card_revision,group.projection_revision),marker)
        # No network IO here; desktop_offer already verified and holds the
        # exact pointer. Callers must keep that lease through journal commit.
        require(type(marker) is PairMarker and marker._desktop_offer is not None
                and marker._desktop_offer == _pointer("desktop",self.snapshot["state"]))
        self.check()
        state = self.snapshot["state"]
        witnessed_digest = state["targeted_tail_sha256"]
        fixture = getattr(self,"_fixture_followup",None)
        if fixture is not None and fixture[-1]:
            from .haos_offer_catalog import read_catalog_entry

            manifest=state["card_offer_catalog"]
            proven = read_catalog_entry(self._fixture_catalog_entries,stream_id=state["stream_id"],
                watermark=manifest["watermark"],witnessed_digest=manifest["sha256"],
                card_id=self.group.card_id,generation=self.group.generation)
            witnessed_digest = proven.binding_sha256
        return checked_shared_audience(self._raw_audience,grant=self.batch["events"][-1]["payload"],
            card_pair=self.binding,witnessed_digest=witnessed_digest,freshness=self.freshness)


def isolated_v3_pending_source(raw, offer, *, snapshot_state, prepared, prior_offers, authorization_event,
                               registry, binding, credential_id, slot, scope):
    """Validate one exact received, independently witnessed Desktop 9–11 span."""
    from .haos_offer_catalog import OfferEntry,catalog_digest

    require(type(raw) is bytes and 0<len(raw)<=MAX_SYNC)
    snapshot = json.loads(raw,object_pairs_hook=_unique)
    require(type(snapshot) is dict and _pack(snapshot)==raw and snapshot.keys()=={
        "state","events","cards","credential_id","desktop_pin","portal_pin","inbound","ib_decisions","ib_updates",
        "directory_admin","directory_delivery_commit","membership_delivery_commit","followup_delivery_commit"}
        and snapshot["state"]==snapshot_state and snapshot["ib_decisions"]==snapshot["inbound"]==[]
        and snapshot["ib_updates"]=={})
    plan = json.loads(prepared)
    group,batch = decode_shared_group_offer(offer,card_pair=binding)
    group.match_live_group(scope,card_pair=binding)
    audience = encode_shared_reservation(group)
    entry = OfferEntry(group.card_id,group.generation,9,11,sha256(audience).hexdigest()).checked()
    require(batch["from_sequence"]==9 and batch["to_sequence"]==11
            and plan["prepared_index"]["pending"]==entry.value()
            and snapshot_state["targeted_tail_sha256"]==entry.binding_sha256
            and snapshot_state["stream_sequence"]==11 and len(snapshot["events"])==11
            and snapshot["events"][8:]==batch["events"])
    scopes = []
    prior_entries = []
    for (first,last),old in zip(((2,4),(6,8)),prior_offers,strict=True):
        previous,history = decode_shared_group_offer(old,card_pair=binding)
        require(previous.group_id==group.group_id and history["from_sequence"]==first
                and history["to_sequence"]==last and snapshot["events"][first-1:last]==history["events"])
        prior_entries.append(OfferEntry(previous.card_id,previous.generation,first,last,
                                       sha256(encode_shared_reservation(previous)).hexdigest()).checked())
        scopes.append(previous)
    require(catalog_digest(tuple(prior_entries),stream_id=snapshot_state["stream_id"],watermark=8)==
            plan["prepared_index"]["prior_digest"] and [e.value() for e in prior_entries]==plan["prior_entries"])
    require(len({item.card_id for item in (*scopes,group)})==3 and sorted(snapshot["cards"])==
            sorted([[item.card_id,"reserved",item.card_revision,item.projection_revision] for item in (*scopes,group)]))
    auth = [snapshot["events"][0],snapshot["events"][4]]
    require(authorization_event in auth and sorted(snapshot["directory_admin"])==sorted(e["event_id"] for e in auth)
            and all(e["event_type"]=="authorization.snapshot" and e["payload"]["role"]=="publisher"
                    and e["payload"]["enabled"] is True and e["payload"]["group_id"]==group.group_id for e in auth))
    require([snapshot[k] for k in ("directory_delivery_commit","membership_delivery_commit","followup_delivery_commit")]==
            [plan["prior_receipts"][i][2] for i in (1,2,3)])
    projection = batch["events"][1]["payload"]
    require(not projection.get("ib_entries") and projection.get("ib_count",0)==0)
    verify_front_only(projection["card"])
    window = registry.clock()
    source = SharedCardSource(snapshot,registry.deadlines.capture(window,int(window)+5),registry=registry,
        binding=binding,credential_id=credential_id,desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
        accounts=[(e["payload"]["account_id"],e["payload"]["publisher_id"]) for e in auth],ib_enabled=False)
    source.actor_event,source.group,source.batch = authorization_event,group,batch
    source._raw_audience = audience
    return source


def isolated_adopted_v3_source(raw, *, marker, registry, binding, credential_id, slot, scope):
    """Read one independently adopted private catalog keyed by card and generation."""
    from .haos_offer_catalog import OfferEntry,catalog_digest
    from scripts.ltm2_fictional_pair_marker import PairMarker,_pointer

    require(type(raw) is bytes and 0<len(raw)<=MAX_SYNC and type(marker) is PairMarker
            and marker._writer_role=="portal" and marker._pair is not None)
    doc = json.loads(raw,object_pairs_hook=_unique)
    require(type(doc) is dict and _pack(doc)==raw and doc.keys()=={
        "state","offers","commits","events","cards","directory_admin","credential_id",
        "desktop_pin","portal_pin","inbound","ib_decisions","ib_updates"}
        and doc["inbound"]==doc["ib_decisions"]==[] and doc["ib_updates"]=={}
        and type(doc["offers"]) is list and type(doc["commits"]) is list and 1<=len(doc["offers"])==len(doc["commits"])<=20)
    state = doc["state"]
    manifest = state["card_offer_catalog"]
    require(marker._pair["desktop"]==_pointer("desktop",state)
            and manifest["format"]=="haos-card-offer-catalog-v3-adopted"
            and manifest["watermark"]==state["stream_sequence"]==len(doc["events"]))
    index = {}
    members = {}
    for event in doc["events"]:
        if event["event_type"]=="authorization.snapshot":
            p=event["payload"]
            require(p["role"]=="publisher" and p["enabled"] is True and p["account_id"] not in members)
            members[p["account_id"]] = event
    require(sorted(doc["directory_admin"])==sorted(event["event_id"] for event in members.values()))
    for offer,commit_id in zip(doc["offers"],doc["commits"],strict=True):
        group,batch = decode_shared_group_offer(offer.encode(),card_pair=binding)
        first,last = batch["from_sequence"],batch["to_sequence"]
        require(batch["stream_id"]==state["stream_id"] and doc["events"][first-1:last]==batch["events"])
        key = (group.card_id,group.generation)
        require(key not in index and all(k[0]!=group.card_id for k in index))
        audience = encode_shared_reservation(group)
        entry = OfferEntry(group.card_id,group.generation,first,last,sha256(audience).hexdigest()).checked()
        projection = batch["events"][1]["payload"]
        require(not projection.get("ib_entries") and projection.get("ib_count",0)==0)
        verify_front_only(projection["card"])
        index[key] = (entry,group,batch,uuid(commit_id),audience)
    require(catalog_digest(tuple(row[0] for row in index.values()),stream_id=state["stream_id"],
        watermark=manifest["watermark"])==manifest["sha256"] and sorted(doc["cards"])==
        sorted([[group.card_id,"reserved",group.card_revision,group.projection_revision] for _,group,*_ in index.values()]))
    actor = members.get(scope.account_id)
    require(actor is not None and (actor["payload"]["publisher_id"],actor["payload"]["group_id"])
            ==(scope.publisher_id,scope.group_id))
    visible = {k:row for k,row in index.items() if row[1].group_id==scope.group_id}
    require(visible)
    _,group,batch,_,audience = next(iter(visible.values()))
    group.match_live_group(scope,card_pair=binding)
    start = registry.clock()
    source = SharedCardSource(doc,registry.deadlines.capture(start,int(start)+5),registry=registry,
        binding=binding,credential_id=credential_id,desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
        accounts=[(e["payload"]["account_id"],e["payload"]["publisher_id"]) for e in members.values()],ib_enabled=False)
    source.actor_event,source.group,source.batch,source._raw_audience = actor,group,batch,audience
    source._isolated_catalog_index = index
    source._isolated_catalog_visible = visible
    return source
