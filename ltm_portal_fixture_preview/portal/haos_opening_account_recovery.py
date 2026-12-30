"""Read-only evidence for a future, separately authorized first-card renewal.

The original acknowledgement is history, never authorization. These readers
must run inside the existing authenticated, witnessed workspace scopes; they
return no write permit and do not change a store or an expiry.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json

from .access_policy import require, uuid
from .assignment_inbox import SyntheticInbox, _digest
from .card_assignments import _time


@dataclass(frozen=True, repr=False)
class OpeningAccountCheckpoint:
    desktop_stream: str
    event_id: str
    event_digest: str
    commit_id: str


def desktop_opening_checkpoint(db, current, *, now, _in_guarded_transaction=False):
    """Recognize only the expired, acknowledged, card-free opening journal."""
    require(type(now) is datetime and now.tzinfo is timezone.utc
            and type(_in_guarded_transaction) is bool and db.in_transaction is _in_guarded_transaction
            and (current["guard_revision"],current["commit_watermark"],current["stream_sequence"]) == (3,2,1))
    rows = db.execute("SELECT sequence,event_id,body FROM d20_events LIMIT 2").fetchall()
    require(len(rows)==1)
    sequence,event_id,raw = rows[0]
    event = json.loads(raw)
    payload = event["payload"]
    require((sequence,event_id,event["stream_sequence"],event["event_id"],event["event_type"],
             event["stream_id"],payload["role"],payload["auth_revision"])
             == (1,uuid(event_id),1,event_id,"authorization.snapshot",uuid(current["stream_id"]),"publisher",2)
            and payload["enabled"] is True)
    issued,expiry = (_time(payload[k]) for k in ("issued_at","expires_at"))
    require(issued < expiry <= now and expiry-issued <= timedelta(seconds=60))
    require([tuple(row) for row in db.execute("SELECT publisher_id,account_id FROM d20_accounts LIMIT 2")]
            == [(uuid(payload["publisher_id"]),uuid(payload["account_id"]))])
    delivered = db.execute("SELECT first_sequence,last_sequence,commit_id FROM d21_delivery LIMIT 2").fetchall()
    require(len(delivered)==1 and delivered[0][:2]==(1,1))
    require(all(db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None
                for table in ("d20_cards","d20_targeted_recipients","d23_inbox")))
    return OpeningAccountCheckpoint(current["stream_id"],event_id,_digest(event),uuid(delivered[0][2]))


def verify_portal_opening_checkpoint(db, expected):
    """Compare with the actual Portal receipt, not a cursor supplied by Desktop."""
    require(type(expected) is OpeningAccountCheckpoint)
    state = db.execute("SELECT desktop_stream,watermark FROM d21_state WHERE singleton=1").fetchone()
    receipt = SyntheticInbox._desktop_receipt(db,1)
    require(state is not None and tuple(state)==(expected.desktop_stream,1)
            and receipt is not None and tuple(receipt)==(expected.event_id,expected.event_digest,expected.commit_id))
    require(all(db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None
                for table in ("d21_freezes","c64_reservations","c64_loans","assignments")))
    return True


@dataclass(frozen=True, repr=False)
class OpeningRenewalIntent:
    """Exact scope of a reviewed request; never usable as a reservation or write grant."""
    prior: OpeningAccountCheckpoint
    card_id: str
    audience: str
    account_id: str
    publisher_id: str
    group_id: str
    account_revision: int

    def checked(self):
        require(type(self.prior) is OpeningAccountCheckpoint
                and self.audience in ("personal","congregation")
                and type(self.account_revision) is int and 0 < self.account_revision < 2**53)
        for value in (self.card_id,self.account_id,self.publisher_id,self.group_id):
            uuid(value)
        return self


def verify_live_opening_renewal(db, intent, *, binding, read_live_scope, deadline):
    """Match a reviewed intent to the existing, authenticated live account lookup."""
    from time import monotonic
    from .haos_peer_transport import VerifiedDesktopScope
    from .haos_version_gate import VersionPointer
    from .peer_pairing import Binding
    from .access_policy import emergency_stopped

    require(type(intent) is OpeningRenewalIntent and intent.checked() == intent
            and type(binding) is Binding and binding.checked().contract_version == "2.0.0"
            and callable(read_live_scope) and type(deadline) in (float,int) and monotonic() < deadline)
    require(not emergency_stopped(db))
    verify_portal_opening_checkpoint(db,intent.prior)
    scope = read_live_scope()
    require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.role == "publisher"
            and scope.invitation is None and type(scope.binding) is Binding
            and scope.binding.checked().contract_version == "1.0.0"
            and type(scope.desktop_pointer) is VersionPointer and scope.desktop_pointer.role == "desktop"
            and (scope.binding.identity()[:3],scope.binding.desktop_pin,scope.binding.portal_pin)
              == (binding.identity()[:3],binding.desktop_pin,binding.portal_pin)
            and (scope.installation_id,scope.epoch_id)==binding.identity()[1:3]
            and (scope.account_id,scope.publisher_id,scope.group_id,scope.revision)
              == (intent.account_id,intent.publisher_id,intent.group_id,intent.account_revision))
    require(monotonic() < deadline and not emergency_stopped(db))
    verify_portal_opening_checkpoint(db,intent.prior)
    return True
