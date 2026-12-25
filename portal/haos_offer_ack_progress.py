"""Bounded two-card installed ACK8 progress-proof validation.

No browser write permit. Only the authenticated journal dispatcher can
export the two exact witnessed card generations.
"""
from .access_policy import require,uuid
from .card_delivery import NORMAL_CARD_HISTORY_LIMIT


def check_ack_catalog_progress(events, sources, *, stream):
    """Match interleaved claims and follow-up revisions by exact card/generation."""
    require(type(events) is list and 0<len(events)<=NORMAL_CARD_HISTORY_LIMIT
            and type(sources) is tuple and len(sources)==2)
    first,second = sources
    require(first.snapshot==second.snapshot and first.actor_event==second.actor_event
            and first._fixture_followup_commit==second._fixture_followup_commit is not None
            and first._fixture_followup[-1] is second._fixture_followup[-1] is True
            and first.group.group_id==second.group.group_id
            and first.group.card_id!=second.group.card_id)
    audiences = {(s.group.card_id,s.group.generation):s for s in sources}
    active = {}
    seen = set()
    for seq,event in enumerate(events,1):
        require((event["stream_id"],event["stream_sequence"])==(stream,seq)
                and uuid(event["event_id"]) not in seen)
        seen.add(event["event_id"])
        data,kind = event["payload"],event["event_type"]
        key = (data["card_id"],data["generation"])
        require(key in audiences)
        source = audiences[key]
        if kind=="digital.claim":
            actor = (data["account_id"],data["publisher_id"])
            permitted = {(v["payload"]["account_id"],v["payload"]["publisher_id"])
                for v in source.snapshot["events"] if v["event_type"]=="authorization.snapshot"
                and v["payload"]["group_id"]==source.group.group_id}
            require(key not in active and actor in permitted and uuid(data["loan_id"])==data["loan_id"]
                    and data["loan_revision"]==data["cycle_revision"]==1)
            active[key]=(data["loan_id"],actor,1,True)
            continue
        require(key in active)
        loan,actor,revision,is_open = active[key]
        require(is_open and kind in ("digital.retain","digital.return")
                and data["loan_id"]==loan
                and data["expected_loan_revision"]==data["expected_cycle_revision"]==revision)
        if kind=="digital.retain":
            require(data["next_cycle_revision"]==revision+1)
        active[key]=(loan,actor,revision+1,kind=="digital.retain")
    return active
