"""A05 directional identity checks; never rewrite persisted envelopes."""
from .access_policy import require, uuid
from .contract_version import fixture_contract

D_EVENTS = frozenset(("reservation.freeze","reservation.grant","reservation.fence","reservation.release",
    "digital.revoke","physical.retain.result","authorization.snapshot","authorization.revoke","account.invite",
    "account.disable","ib.case.result","card.projection.upsert","physical.loan.project","projection.invalidate",
    "group.status.project","congregation.statistics.project","account.recovery.authorize"))
P_EVENTS = frozenset(("reservation.surrender","digital.claim","digital.retain","digital.return",
    "physical.retain.request","ib.address.report","ib.note.request","ib.delete.request","ib.date.request",
    "group.proposal","digital.revoke.result","reservation.fence.result"))


def journal_peer(db):
    """Check all classified C16/C64/C65 journal rows against local identity.

    c16_source.peer_id remains the REMOTE Desktop ID (not the wire peer).
    Old reversed histories fail closed, including on migration/startup.
    Older isolated C fixtures have no D19 pair; their explicit authority
    still verifies each exact envelope. A paired database must match D19.
    """
    local, epoch = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
    version = db.execute("PRAGMA user_version").fetchone()[0]
    contract = fixture_contract(db)
    pair = db.execute("SELECT desktop_id,portal_id,epoch_id,contract_version FROM d19_peer").fetchone() if version >= 18 else None
    remote = None
    if pair:
        remote = uuid(pair[0])
        require(remote != local and pair[1:] == (local, epoch, contract))
    if version < 13:
        return remote
    source = db.execute("SELECT peer_id,stream_id,last_sequence FROM c16_source").fetchone()
    if source:
        require(uuid(source[0]) != local and (remote is None or remote == source[0]))
        remote = source[0]
        uuid(source[1])
    outgoing = db.execute("SELECT installation_id,peer_id,epoch_id,stream_id FROM c64_stream").fetchone() if version >= 14 else None
    if outgoing:
        require(outgoing[0] == local and outgoing[2] == epoch and uuid(outgoing[1]) != local
                and (remote is None or remote == outgoing[1]))
        remote = outgoing[1]
        uuid(outgoing[3])
        require(source is None or source[1] != outgoing[3])
    sync = None
    if version >= 19:
        sync = db.execute("SELECT desktop_id,portal_id,epoch_id,desktop_stream,portal_stream FROM d21_state").fetchone()
        if sync:
            require(pair is not None and sync[:3] == (remote,local,epoch)
                    and uuid(sync[3]) != uuid(sync[4])
                    and (source is None or source[1] == sync[3])
                    and (outgoing is None or outgoing[3] == sync[4]))
    inbound = [("events", "c16_receipts")]
    outbound = [("events", "c64_outbox")] if version >= 14 else []
    if version >= 17:
        inbound.append(("c65_events", "c65_inbound_receipts"))
        outbound.append(("c65_events", "c65_outbox"))
    for table, receipt in inbound:
        for i,p,e,v,s,n in db.execute("SELECT e.installation_id,e.peer_id,e.security_epoch_id,"
                "e.contract_version,e.stream_id,e.stream_sequence FROM "+table+" e JOIN "+receipt+
                " r ON r.event_id=e.event_id"):
            require(source is not None and (i,p,e,v,s) ==
                    (remote,local,epoch,contract,source[1]) and 0 < n <= source[2])
    for table, receipt in outbound:
        for i,p,e,v,s in db.execute("SELECT e.installation_id,e.peer_id,e.security_epoch_id,"
                "e.contract_version,e.stream_id FROM "+table+" e JOIN "+receipt+
                " r ON r.event_id=e.event_id"):
            require(outgoing is not None and (i,p,e,s) == outgoing and v == contract)
    # Even rows without receipts must have the right wire orientation.
    # An unpaired bare row does not establish a new authoritative peer.
    observed_peer = remote
    streams = {}
    if source:
        streams["desktop"] = source[1]
    if outgoing:
        streams["portal"] = outgoing[3]
    if sync:
        streams.update(desktop=sync[3],portal=sync[4])
    for table in (("events","c65_events") if version >= 17 else ("events",)):
        for i,p,e,v,s,event in db.execute("SELECT installation_id,peer_id,security_epoch_id,"
                "contract_version,stream_id,event_type FROM "+table):
            require(event in D_EVENTS or event in P_EVENTS)
            direction = "desktop" if event in D_EVENTS else "portal"
            other = i if direction == "desktop" else p
            require((p if direction == "desktop" else i) == local and e == epoch
                    and v == contract and uuid(other) != local
                    and (observed_peer is None or observed_peer == other))
            observed_peer = other
            require(streams.setdefault(direction,uuid(s)) == s)
    require(len(set(streams.values())) == len(streams))
    return remote

def bound_stream(db, direction):
    """A provisioned D21 fixture pins both directions before the first event."""
    if db.execute("PRAGMA user_version").fetchone()[0] < 19:
        return None
    row = db.execute("SELECT desktop_stream,portal_stream FROM d21_state").fetchone()
    if row is None:
        return None
    return row[0 if direction == "desktop" else 1]
