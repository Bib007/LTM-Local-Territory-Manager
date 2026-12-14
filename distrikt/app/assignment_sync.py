"""D21 local-only snapshot of a committed D20 synthetic outbox prefix.

No network sends, cursor persistence or sync activation. D19's actual
transport binding is required, but is NOT application authorization. This
helper is not called by a shipped transport or browser route.
"""
import json

from desktop_outbox import DesktopOutbox, require

if __package__:
    from .peer_binding import DesktopPeerStore
else:
    from peer_binding import DesktopPeerStore


def read_synthetic_prefix(store, peer_store, connection, credential_id, *, limit=100):
    """Read the initial prefix only until a durable ACK importer exists.

    Do not call authorize_sync with a test replacement: that method must
    remain quarantined. No caller-supplied cursor can skip unsent events.
    """
    require(type(peer_store) is DesktopPeerStore and type(limit) is int and 1 <= limit <= 100)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    binding = peer_store.authorize_transport(connection, credential_id)
    with outbox.lock:
        require(outbox.active is None and not outbox.db.in_transaction)
        current = outbox.verify()
        require((current["installation_id"], current["peer_id"],
                 current["security_epoch_id"], current["contract_version"]) ==
                (binding.desktop_id, binding.portal_id, binding.epoch_id, binding.contract_version))
        count = min(limit, current["stream_sequence"])
        events = [json.loads(row[0]) for row in outbox.db.execute(
            "SELECT body FROM main.d20_events WHERE sequence<=? ORDER BY sequence", (count,))]
        require(len(events) == count and outbox.verify() == current)
        batch = None
        if events:
            batch = {key: current[key] for key in ("contract_version", "installation_id",
                        "peer_id", "security_epoch_id", "stream_id")}
            batch.update(from_sequence=1, to_sequence=count, events=events)
    # D19 re-reads current credential and the original certificate deadline.
    # This is outside the Store lock and never opens a new connection.
    require(peer_store.authorize_transport(connection, credential_id) == binding)
    return batch

def capture_synthetic_snapshot(store, peer_store, connection, credential_id):
    """Out-of-band evidence for a synthetic integration fixture only.

    The caller receives a copy of the exact committed prefix and current
    ownership, never a production restore proof. No Portal imports or I/O.
    """
    require(type(peer_store) is DesktopPeerStore)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    binding = peer_store.authorize_transport(connection, credential_id)
    with outbox.lock:
        require(outbox.active is None and not outbox.db.in_transaction)
        current = outbox.verify()
        require((current["installation_id"],current["peer_id"],current["security_epoch_id"],
                 current["contract_version"]) ==
                (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version))
        # Deliberately bounded synthetic harness, not a bulk export API.
        require(current["stream_sequence"] <= 100)
        events = [json.loads(row[0]) for row in outbox.db.execute(
            "SELECT body FROM main.d20_events ORDER BY sequence")]
        cards = [list(row) for row in outbox.db.execute(
            "SELECT card_id,ownership,card_revision,projection_revision FROM main.d20_cards ORDER BY card_id")]
        require(len(events) == current["stream_sequence"] and outbox.verify() == current)
    require(peer_store.authorize_transport(connection, credential_id) == binding)
    return dict(state=current, events=events, cards=cards, credential_id=credential_id,
                desktop_pin=binding.desktop_pin, portal_pin=binding.portal_pin)
