"""Non-authoritative operator evidence for the private paired Desktop trial."""

from desktop_inbox import d24_enabled, high
from desktop_outbox import DesktopOutbox, delivery_config, require

_RECEIPT_KEYS = {"stream_id", "security_epoch_id", "contiguous_sequence",
                 "committed_watermark", "commit_id"}
_ACTIONS = {
    "digital.claim": "claims",
    "digital.retain": "reviews_kept",
    "digital.return": "returns",
}


def summarize_desktop_receipt(store, receipt):
    """Describe the exact verified Desktop journal prefix, never a Portal ACK.

    A finished poll with no receipt supplies no evidence for any user action.
    A nonempty receipt must describe the current committed Desktop tip. Counts
    are cumulative through that tip, not a count of newly imported events.
    No envelopes, case IDs, credentials or other fixture records are returned.
    """
    owner = store._desktop_outbox
    require(type(owner) is DesktopOutbox)
    with owner.lock:
        current = owner.verify()
        require(current["contract_version"] == "2.0.0" and d24_enabled(owner.db))
        actions = dict.fromkeys(_ACTIONS.values(), 0)
        if receipt is None:
            return {"state": "no_receipt", "actions": actions}
        require(type(receipt) is dict and receipt.keys() == _RECEIPT_KEYS)
        sequence = receipt["contiguous_sequence"]
        require(type(sequence) is int and sequence > 0
                and type(receipt["committed_watermark"]) is int
                and sequence == receipt["committed_watermark"] == high(owner.db)
                and receipt["stream_id"] == delivery_config(owner.db)[0]
                and receipt["security_epoch_id"] == current["security_epoch_id"])
        row = owner.db.execute("SELECT commit_id FROM main.d23_inbox WHERE sequence=?",
                               (sequence,)).fetchone()
        require(row is not None and receipt["commit_id"] == row[0])
        for kind, count in owner.db.execute("""
            SELECT json_extract(envelope,'$.event_type') AS kind, count(*)
            FROM main.d23_inbox WHERE sequence <= ?
            GROUP BY kind
        """, (sequence,)):
            if kind in _ACTIONS:
                actions[_ACTIONS[kind]] = count
        return {"state": "committed", "committed_through": sequence, "actions": actions}
