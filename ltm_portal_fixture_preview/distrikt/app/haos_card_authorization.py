"""Stage the first card-journal authorization from the real Desktop approval."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic

from desktop_outbox import checked_uuid, require
from haos_publisher_approvals import DesktopPublisherApprovals, PublisherAccess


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
                                     gate, portal_pointer, deadline, shared_member=False, expected_access=None):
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
        with card_store.transaction():
            outbox._stage_first_haos_account(decision,shared_member=shared_member)
            # Only minimum local references, no name, login key, or profile copy.
            card_store.put("publishers",{"id":decision.local_id,"group":decision.group})
        return "awaiting_account_receipt"
