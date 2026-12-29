"""Stage the first card-journal authorization from the real Desktop approval."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic

from desktop_outbox import checked_uuid, require
from haos_publisher_approvals import DesktopPublisherApprovals, PublisherAccess


class ExpiredFirstCardApproval(ValueError):
    """The acknowledged first account is present, but no card was staged."""


def _expired_acknowledged_first_account(db, current, acknowledged, *, now):
    if (current["guard_revision"], current["commit_watermark"], current["stream_sequence"],
            acknowledged) != (3, 2, 1, 1):
        return False
    import json
    from portal.card_assignments import _time

    rows = db.execute("SELECT body FROM main.d20_events ORDER BY sequence LIMIT 2").fetchall()
    if len(rows) != 1:
        return False
    event = json.loads(rows[0][0])
    payload = event.get("payload", {})
    if ((event.get("event_type"), event.get("stream_sequence"), payload.get("role"))
            != ("authorization.snapshot", 1, "publisher") or payload.get("enabled") is not True):
        return False
    expiry = _time(payload.get("expires_at"))
    return expiry <= now


@dataclass(frozen=True)
class _InitialCardAccount:
    """Bound to the one open Desktop card workspace; not a public request."""
    local_id: str
    group: str
    actor: str
    access: PublisherAccess
    issued: datetime
    deadline: float

    def checked(self):
        require(type(self.access) is PublisherAccess and self.access.enabled is True
                and all(checked_uuid(k) == k for k in (
                        self.access.account_id,self.access.publisher_id,self.access.group_id))
                and type(self.local_id) is str and 0 < len(self.local_id) <= 100
                and type(self.group) is str and 0 < len(self.group) <= 160
                and type(self.actor) is str and 0 < len(self.actor) <= 160
                and type(self.issued) is datetime and self.issued.tzinfo is timezone.utc
                and type(self.deadline) in (float,int) and monotonic() < self.deadline)
        require(self.issued <= datetime.now(timezone.utc) < self.issued+timedelta(seconds=60))
        return self

    def payload(self):
        from desktop_directory import _time

        return dict(account_id=self.access.account_id,publisher_id=self.access.publisher_id,
                    group_id=self.access.group_id,auth_revision=2,role="publisher",enabled=True,
                    issued_at=_time(self.issued),expires_at=_time(self.issued+timedelta(seconds=60)))


def stage_normal_first_card_account(card_store, store, accounts, journal, token, *, publisher_id,
                                     gate, portal_pointer, deadline, shared_member=False, expected_access=None, congregation_member=False):
    """Use a separate, live approval; never copy the profile or its credentials.

    Only the explicitly selected, enabled publisher may be staged. V1 and V2
    revisions are distinct; this writes initial V2 revision 2 independently.
    A transport caller must revalidate real-time membership before receipt.
    The separate shared-member mode requires the first shared offer to be
    acknowledged and adds only one previously unknown member of that group.
    """
    from portal.haos_pair_setup import DESKTOP

    exchange = getattr(card_store,"_haos_card_exchange",None)
    require(card_store is not store and card_store.root == DESKTOP/"card-journal"/"workspace"
            and exchange is not None and type(journal) is DesktopPublisherApprovals
            and journal.root == DESKTOP and type(deadline) in (float,int) and monotonic() < deadline)
    authorize = exchange[3]
    binding = authorize()
    require(journal.settings.installation == binding.desktop_id)
    with journal._checked_live_card_selection(store,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,recheck,selection):
        require(expected_access is None or (type(expected_access) is PublisherAccess and access == expected_access))
        row = store.get("publishers",selection.publisher_id)
        require(row is not None and row.get("group_role") not in ("assistant","overseer"))
        decision = _InitialCardAccount(selection.publisher_id,selection.group,selection.actor,access,
            datetime.now(timezone.utc).replace(microsecond=0),deadline).checked()
        recheck()
        outbox = card_store._desktop_outbox
        if not (shared_member or congregation_member):
            from desktop_outbox import delivery_high
            from portal.card_diagnostics import emit_card_event

            with outbox.lock:
                if _expired_acknowledged_first_account(outbox.db, outbox.verify(),
                        delivery_high(outbox.db), now=datetime.now(timezone.utc)):
                    emit_card_event("desktop", "LTM-CARD-313", "first-account-expired")
                    raise ExpiredFirstCardApproval()
        with card_store.transaction():
            outbox._stage_first_haos_account(decision,shared_member=shared_member,congregation_member=congregation_member)
            # Only minimum local references, no name, login key, or profile copy.
            card_store.put("publishers",{"id":decision.local_id,"group":decision.group})
        return "awaiting_account_receipt"
