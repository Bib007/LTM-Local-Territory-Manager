"""Durable review acknowledgements only; never card or account authorization.

Keep this out of the card journal. A stored acknowledgement cannot skip a
fresh authorization lookup, advance the guarded ledger, or release paper.
"""
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

from .access_policy import require, uuid
from .card_assignments import _pack
from .haos_opening_account_recovery import OpeningRenewalIntent
from .storage import _private, _safe_ancestors


@dataclass(frozen=True, repr=False)
class OpeningReviewReceipt:
    operation_id: str
    intent_digest: str
    stage: str


def _receipt(operation_id, intent, stage):
    require(type(intent) is OpeningRenewalIntent and intent.checked() == intent)
    require(stage in ("desktop-prepared","portal-reviewed"))
    return OpeningReviewReceipt(uuid(operation_id),sha256(_pack(asdict(intent))).hexdigest(),stage)


class OpeningReviewStore:
    """One exact intent per operation; retries repeat the same review result."""

    def __init__(self, folder, *, role):
        self.folder = Path(folder)
        require(role in ("desktop","portal"))
        self.role = role

    def _record(self, evidence):
        _safe_ancestors(self.folder)
        _private(self.folder,directory=True)
        path = self.folder/"opening-renewal-review.sqlite3"
        flags = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(path,flags,0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        _private(path)
        with closing(sqlite3.connect(path,timeout=2,isolation_level=None)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("""CREATE TABLE IF NOT EXISTS reviews (
                    operation_id TEXT PRIMARY KEY, digest TEXT NOT NULL,
                    portal_reviewed INTEGER NOT NULL CHECK(portal_reviewed IN (0,1))
                ) STRICT""")
                row = db.execute("SELECT digest,portal_reviewed FROM reviews WHERE operation_id=?",
                                 (evidence.operation_id,)).fetchone()
                complete = int(evidence.stage=="portal-reviewed")
                if row is None:
                    require(not (self.role=="desktop" and complete))
                    db.execute("INSERT INTO reviews VALUES(?,?,?)",
                               (evidence.operation_id,evidence.intent_digest,complete))
                else:
                    require(row[0]==evidence.intent_digest)
                    if complete and not row[1]:
                        db.execute("UPDATE reviews SET portal_reviewed=1 WHERE operation_id=?",
                                   (evidence.operation_id,))
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        # The file can have been created by any prior interrupted attempt.
        fd=os.open(self.folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return evidence

    def prepare(self, operation_id, intent):
        require(self.role=="desktop")
        return self._record(_receipt(operation_id,intent,"desktop-prepared"))

    def review(self, operation_id, intent, *, verify_current):
        """Call inside the paired reader; check real live access again on every retry."""
        require(self.role=="portal" and callable(verify_current))
        evidence=_receipt(operation_id,intent,"portal-reviewed")
        require(verify_current(intent) is True)
        return self._record(evidence)

    def confirmed_peer_review(self, operation_id, intent, peer_receipt):
        require(self.role=="desktop")
        return self.confirmed_local_review(operation_id,intent,peer_receipt)

    def confirmed_local_review(self, operation_id, intent, receipt):
        evidence=_receipt(operation_id,intent,"portal-reviewed")
        require(type(receipt) is OpeningReviewReceipt and receipt==evidence)
        _safe_ancestors(self.folder)
        _private(self.folder,directory=True)
        path=self.folder/"opening-renewal-review.sqlite3"
        _private(path)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
            require(db.execute("SELECT digest,portal_reviewed FROM reviews WHERE operation_id=?",
                               (operation_id,)).fetchone()==(evidence.intent_digest,1))
        return True

    def remember_peer_review(self, operation_id, intent, peer_receipt, *, verify_pair):
        """Caller supplies the existing private transport check, not browser data."""
        require(self.role=="desktop" and callable(verify_pair))
        evidence=_receipt(operation_id,intent,"portal-reviewed")
        require(type(peer_receipt) is OpeningReviewReceipt and peer_receipt==evidence
                and verify_pair() is True)
        return self._record(evidence)


def send_opening_review(link, reviews, operation_id, intent, *, verify_pair, deadline):
    """Send only over a caller-owned paired link; no fallback or grant submission."""
    from .haos_peer_transport import _read_scope_frame, _send_scope_frame

    require(type(reviews) is OpeningReviewStore and reviews.role=="desktop"
            and callable(verify_pair) and verify_pair() is True)
    reviews.prepare(operation_id,intent)
    _send_scope_frame(link,{"type":"opening-review","operation_id":operation_id,
                           "intent":asdict(intent)},deadline,maximum=2048)
    body=_read_scope_frame(link,deadline,maximum=1024)
    require(body.keys()=={"operation_id","intent_digest","stage"})
    return reviews.remember_peer_review(operation_id,intent,OpeningReviewReceipt(**body),
                                         verify_pair=verify_pair)


def decode_opening_review_intent(payload):
    from .haos_opening_account_recovery import OpeningAccountCheckpoint

    require(type(payload) is dict and payload.keys()=={
        "prior","card_id","audience","account_id","publisher_id","group_id","account_revision"})
    prior=payload["prior"]
    require(type(prior) is dict and prior.keys()=={"desktop_stream","event_id","event_digest","commit_id"})
    return OpeningRenewalIntent(**dict(payload,prior=OpeningAccountCheckpoint(**prior))).checked()


def receive_opening_review(link, reviews, *, verify_pair, verify_current, deadline):
    """Acknowledge checked intent, not delivery; not registered as a HAOS capability."""
    from .haos_peer_transport import _read_scope_frame, _send_scope_frame

    require(type(reviews) is OpeningReviewStore and reviews.role=="portal"
            and callable(verify_pair) and verify_pair() is True and callable(verify_current))
    body=_read_scope_frame(link,deadline,maximum=2048)
    require(body.keys()=={"type","operation_id","intent"} and body["type"]=="opening-review")
    intent=decode_opening_review_intent(body["intent"])

    def authorize(reviewed):
        require(verify_pair() is True and verify_current(reviewed) is True and verify_pair() is True)
        return True

    evidence=reviews.review(body["operation_id"],intent,verify_current=authorize)
    require(verify_pair() is True)
    _send_scope_frame(link,asdict(evidence),deadline,maximum=1024)
    return evidence


def receive_paired_opening_review(link, *, runtime, registry, binding, credential_id,
                                  tls, authorize, deadline):
    """Review-only composition for the authenticated private card listener."""
    from .haos_card_activation import _authorize_portal
    from .haos_card_journal import _negotiate_portal_card_journal, _open_portal_card_snapshot
    from .haos_card_scope import CardAccountTarget, pin_card_account_scope
    from .haos_opening_account_recovery import verify_live_opening_renewal

    require(authorize()==binding)
    peer=dict(registry=registry,binding=binding,credential_id=credential_id,tls=tls)
    marker,_=_negotiate_portal_card_journal(link,deadline=deadline,**peer)

    def verify_current(intent):
        target=CardAccountTarget(*binding.identity()[:3],intent.account_id,intent.publisher_id,
                                 intent.group_id).checked()
        with pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline) as scope:
            with _open_portal_card_snapshot(registry,binding) as (db,current):
                _authorize_portal(db,link,**peer)
                before=current()
                require(marker.participant("portal")("verify",None,before) is True)
                require(verify_live_opening_renewal(db,intent,binding=binding,
                    read_live_scope=scope.current,deadline=deadline) and current()==before)
                _authorize_portal(db,link,**peer)
            scope.before_receipt()
        return True

    return receive_opening_review(link,OpeningReviewStore(registry.path.parent.parent,role="portal"),
        verify_pair=lambda:authorize()==binding,verify_current=verify_current,deadline=deadline)
