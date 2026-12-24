"""Desktop preflight and reviewed reservation for the private beta card path."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from uuid import UUID

from haos_publisher_approvals import DesktopPublisherApprovals
from portal.access_policy import require


@dataclass(frozen=True)
class CardOfferCandidate:
    card_id: str
    account_id: str
    publisher_id: str
    group_id: str
    workspace_revision: str


def _eligible_card(store, card_id):
    require(type(card_id) is str and len(card_id) in (32, 36))
    try:
        internal_id = UUID(card_id)
    except ValueError:
        require(False)
    require(card_id in (internal_id.hex, str(internal_id)))
    card = store.get("cards", card_id)
    require(card is not None and not card.get("planned") and not card.get("archived")
            and card.get("in_folder") is not True and store.active_loan(card_id) is None)
    outbox = store._desktop_outbox
    if outbox is None:
        return None
    outbox.assert_readable()
    row = outbox.db.execute("SELECT ownership, card_revision FROM main.d20_cards WHERE local_id=?",
                            (card_id,)).fetchone()
    require(row is not None and row[0] == "desktop")
    return row[1]


def inspect_card_offer(store, accounts, journal, token, *, card_id, publisher_id):
    """Refuse invalid cards or unapproved recipients before starting transfer."""
    require(type(journal) is DesktopPublisherApprovals)
    with journal.checked_card_target(store, accounts, token, publisher_id=publisher_id) as target:
        _eligible_card(store, card_id)
        return CardOfferCandidate(card_id, *target, store.revision)


@contextmanager
def checked_card_offer_writer(store, accounts, journal, token, *, publisher_id, expected, paper_removed):
    """Hold the selected card/recipient stable inside the existing D20 writer.

    The caller must implement a recipient-bound reservation under this
    transaction. Do not send the ordinary shared-pool V2 grant for this
    operation; it has no recipient. No reservation or network call here.
    """
    require(type(journal) is DesktopPublisherApprovals and type(expected) is CardOfferCandidate
            and paper_removed is True)
    with journal.checked_card_target(store, accounts, token, publisher_id=publisher_id) as target:
        require(expected == CardOfferCandidate(expected.card_id, *target, store.revision))
        # Perform expected denials before preparing the independent writer.
        require(_eligible_card(store, expected.card_id) is not None)
        with store.transaction():
            card_revision = _eligible_card(store, expected.card_id)
            require(type(card_revision) is int and card_revision > 0)
            yield card_revision


def reserve_reviewed_card_offer(store, accounts, journal, token, *, publisher_id, expected, paper_removed,
                                gate, portal_pointer, deadline, _normal_haos=False):
    """Freeze a current, acknowledged recipient and one explicitly reviewed card.

    This is the local Desktop write, not delivery. It is not a browser route.
    Never accept an authorization revision or peer identity from a UI request.
    """
    from desktop_directory import read_delivered_account_scope
    from desktop_outbox import targeted_enabled

    require(type(journal) is DesktopPublisherApprovals and type(expected) is CardOfferCandidate
            and paper_removed is True)
    with journal.checked_live_card_target(store,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (recipient,recheck):
        target = (recipient.account_id,recipient.publisher_id,recipient.group_id)
        require(expected == CardOfferCandidate(expected.card_id,*target,store.revision))
        outbox = store._desktop_outbox
        require(outbox is not None and targeted_enabled(store.db))
        card_revision = _eligible_card(store,expected.card_id)
        require(type(card_revision) is int and card_revision > 0)
        # Card journal grants have their own revisions; compare the exact
        # acknowledged grant, not the revision counter of Portal login.
        scope = read_delivered_account_scope(store,account_id=target[0],publisher_id=target[1],
            group_id=target[2],role="publisher",revision=None if _normal_haos else recipient.revision,
            _normal_haos=_normal_haos)
        document = json.loads(scope.event)["payload"]
        expires = datetime.fromisoformat(document["expires_at"].replace("Z","+00:00"))
        recheck()
        with store.transaction():
            require(_eligible_card(store,expected.card_id) == card_revision
                    and datetime.now(timezone.utc) < expires)
            reserve = (outbox.stage_reviewed_haos_assignment if _normal_haos
                       else outbox.stage_targeted_assignment)
            reserve(store,expected,expected_revision=card_revision,
                    paper_removed=True,authorization_revision=document["auth_revision"])
            recheck()
            require(datetime.now(timezone.utc) < expires)
    return "awaiting_receipt"


def reserve_normal_haos_card_offer(store, accounts, journal, token, *, publisher_id, expected, paper_removed,
                                   gate, portal_pointer, deadline):
    """Apply the existing reviewed action using actual Desktop card material."""
    return reserve_reviewed_card_offer(store,accounts,journal,token,publisher_id=publisher_id,
        expected=expected,paper_removed=paper_removed,gate=gate,portal_pointer=portal_pointer,
        deadline=deadline,_normal_haos=True)
