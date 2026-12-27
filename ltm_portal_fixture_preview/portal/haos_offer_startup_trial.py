"""Opt-in read-only catalog startup probe for the isolated private launcher.

This probe proves the browser/account/card composition, not browser content
availability. No publisher action or card/database write is dispatched.
"""
from contextlib import closing
from dataclasses import dataclass
from types import SimpleNamespace
from contextlib import contextmanager
import sqlite3
from time import monotonic

from .access_policy import emergency_stopped,require
from .assignment_inbox import SyntheticInbox,_digest,_mark,_read_guard
from .card_delivery import MAX_SYNC
from .haos_card_delivery_transport import _frame
from .haos_offer_reader_boot import open_catalog_readonly_slot
from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease
from .haos_shared_card_source import SharedCardSource
from .storage import _slot_owned


_CATALOG_READER_PROBE = b"LTM-CARD-CATREAD--1"


def _checked_trial_account(db,source,actor,observed,*,acknowledged=None):
    watermark = source.history_watermark if acknowledged is None else acknowledged
    require(observed["state"]["watermark"]==watermark and not emergency_stopped(db))
    event,payload = source.actor_event,source.actor_event["payload"]
    prior = SyntheticInbox._desktop_receipt(db,event["stream_sequence"])
    require(prior is not None and prior[:2]==(event["event_id"],_digest(event))
            and (actor.account_id,actor.publisher_id,actor.group_id)==
                (payload["account_id"],payload["publisher_id"],payload["group_id"])
            and db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
                  m.state,m.local_deny,p.group_id FROM accounts a
                  JOIN account_authorization m USING(account_id)
                  JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
                (actor.account_id,)).fetchone()==(actor.publisher_id,payload["auth_revision"],1,
                 "publisher",actor.group_id,"active",0,actor.group_id))


@contextmanager
def _browser_job(lease,deadline,reads):
    if reads:
        with lease.claim(deadline) as approved:
            require(approved is not None)
            yield approved[:2]
    else:
        with lease.observe_for_catalog_boot(deadline) as read_approval:
            yield read_approval,None


@dataclass(frozen=True, repr=False)
class FictionalCatalogStartupTrial:
    transaction: str
    scope: object
    browser_reads: bool = False

    def serve(self, link, *, root, runtime, registry, binding, credential_id, tls, authorize, deadline):
        require(type(self.browser_reads) is bool and callable(self.scope) and callable(authorize) and authorize()==binding
                and monotonic()<deadline)
        lease = getattr(getattr(runtime,"_login",None),"_reviewed_card_lease",None)
        require(type(lease) is HAOSReviewedBrowserLease)
        with _browser_job(lease,deadline,self.browser_reads) as (read_approval,serve_browser):
            actor = read_approval()
            require(actor.binding is not None and actor.binding.identity()[:3]==binding.identity()[:3])
            def check_transport():
                # Startup's outer pair lookup takes the owner lock itself.
                # Inside boot, verify the same pinned certificate and
                # credential against the locked read-only registry instead.
                require(monotonic()<deadline and _slot_owned(registry.path.parent))
                with closing(sqlite3.connect(registry.path.as_uri()+"?mode=ro",uri=True)) as db:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("BEGIN")
                    require(registry._transport_binding_locked(db,link,
                        local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
                        binding=binding)==credential_id)
                    db.rollback()
                return binding

            options = self.scope(link,check_transport,deadline)
            require(type(options) is dict and options["role"]=="portal" and options["binding"]==binding
                    and options["authorize"] is check_transport and options["deadline"]==deadline
                    and options["account_binding"]()==actor.binding)
            with open_catalog_readonly_slot(link,root,transaction=self.transaction,scope=options,
                                            opt_in="fictional-readonly-trial") as (slot,check):
                offer = _frame(link,b"T",MAX_SYNC,deadline)
                snapshot = _frame(link,b"O",MAX_SYNC,deadline)
                source = SharedCardSource.from_shared_offer(snapshot,offer,registry=registry,binding=binding,
                    credential_id=credential_id,slot=slot,scope=actor,acknowledged=True)
                marker = options["marker"]
                with marker.desktop_offer(source.snapshot["state"]):
                    source.audience_under_witness(marker)
                    with closing(sqlite3.connect(registry.path.as_uri()+"?mode=ro",uri=True)) as db:
                        db.execute("PRAGMA query_only=ON")
                        db.execute("BEGIN")
                        observed = _mark(db)
                        require(observed==_read_guard(registry.path.parent/".d21-guard.json"))
                        _checked_trial_account(db,source,actor,observed)
                        db.rollback()
                    check()
                    require(read_approval()==actor and check_transport()==binding)
                    if serve_browser is not None:
                        from .haos_offer_own_read import _CatalogOwnRead,_SEAL

                        def check_actor():
                            require(read_approval()==actor and lease.recheck_browser_owned_scope()==actor
                                    and options["account_binding"]()==actor.binding)
                            return actor

                        def check_live(account):
                            require(check_actor()==actor and account==source.actor_event["payload"])
                            return source.check()

                        source._reviewed_live_access = check_live
                        worker = _CatalogOwnRead(seal=_SEAL,root=root,transaction=self.transaction,
                            options=options,source=source,connection=link,check_actor=check_actor,slot=slot)
                _frame(link,b"A",1,deadline,b"1")
            if serve_browser is not None:
                from .haos_reviewed_browser_read import _ReviewedBrowserRead

                target = SimpleNamespace(card_id=source.group.card_id,generation=source.group.generation,
                    card_revision=source.group.card_revision,projection_revision=source.group.projection_revision,
                    authorization_revision=source.actor_event["payload"]["auth_revision"])
                reader = _ReviewedBrowserRead(inbox=worker,source=source,target=target,connection=link,
                    read_scope=check_actor,deadline=deadline,initial=actor,
                    front=source.batch["events"][1]["payload"]["card"])
                try:
                    serve_browser(reader)
                finally:
                    worker.active = False
