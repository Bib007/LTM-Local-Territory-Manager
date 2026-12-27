"""One query-only protected browser worker at an isolated catalog boot."""
from contextlib import closing
from datetime import datetime,timezone
import os
import sqlite3

from .access_policy import AccessPolicy,require
from .account_administration import AccountAdministration
from .assignment_inbox import _mark,_read_guard
from .domain_guard import _verified_catalog_reader
from .haos_offer_cutover import _bytes
from .haos_offer_reader_boot import _journal,_reader_checkpoint
from .shared_group_card_delivery import SharedGroupCardDelivery
from .storage import _slot_lock

_SEAL = object()


class _CatalogOwnRead:
    """Process-local pinned handoff. No public factory or writable DB handle."""
    def __init__(self, *, seal, root, transaction, options, source, connection, check_actor, slot, companions=(), checkpoint=None):
        require(seal is _SEAL)
        self.root,self.transaction,self.options = root,transaction,options.copy()
        self.source,self.connection,self.check_actor = source,connection,check_actor
        self.slot = slot.copy()
        self.binding,self.portal_stream = source.binding,slot["portal_stream"]
        self.path = source._registry.path
        self.guard,self.pending = (self.path.with_name(name) for name in (".d21-guard.json",".d21-pending.json"))
        self.marker = options["marker"]
        self.clock = lambda: datetime.fromtimestamp(source._registry.clock(),timezone.utc)
        from .haos_shared_card_source import SharedCardSource

        require(type(companions) is tuple and len(companions)<=1
                and all(type(peer) is SharedCardSource and peer.snapshot==source.snapshot
                        and peer.actor_event==source.actor_event and peer.group.card_id!=source.group.card_id
                        and peer._fixture_followup_commit==source._fixture_followup_commit is not None
                        and peer._fixture_followup[-1] is source._fixture_followup[-1] is True for peer in companions)
                and (checkpoint is None or callable(checkpoint)) and (not companions or checkpoint is not None))
        self.sources = (source,*companions)
        if checkpoint is None:
            journal = _bytes(_journal(root,transaction))
            def checkpoint():
                require(_bytes(_journal(root,transaction))==journal)
                return _reader_checkpoint(root,transaction=transaction,scope=self.options,
                                           opt_in="fictional-readonly-trial")[0]
        self.checkpoint = checkpoint
        self.active = True

    def _checked_db(self, db):
        from .haos_offer_startup_trial import _checked_trial_account

        require(self.active and not os.path.lexists(self.pending) and db.in_transaction
                and db.execute("PRAGMA query_only").fetchone()==(1,))
        require(self.checkpoint()==self.slot and self.options["authorize"]()==self.binding)
        old = _mark(db)
        require(old==_read_guard(self.guard)
                and self.marker.participant("portal")("verify",None,old) is True)
        _checked_trial_account(db,self.source,self.check_actor(),old,
            acknowledged=(self.options["expected"]["watermark"] if len(self.sources)==2 else None))
        for source in self.sources:
            source.audience_under_witness(self.marker)
        return old

    def _live_transport(self, connection):
        require(connection is self.connection and self.active)
        with _slot_lock(self.path.parent):
            require(self.options["authorize"]()==self.binding)

    def publisher_card_action(self, operation, *, connection, source, session, evidence, recheck):
        require(self.active and operation in ("available","mine") and connection is self.connection
                and source is self.source and evidence is None and callable(recheck))
        with _slot_lock(self.path.parent), self.marker.desktop_offer(source.snapshot["state"]), closing(
                sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN")
            try:
                recheck()
                old = self._checked_db(db)
                with _verified_catalog_reader(db,self):
                    def audience(*keys):
                        selected = [peer for peer in self.sources if keys==(peer.group.card_id,
                            peer.group.generation,peer.group.handover_id,peer.group.card_revision,
                            peer.group.projection_revision)]
                        require(len(selected)==1)
                        return selected[0].audience_under_witness(self.marker)

                    accounts = AccountAdministration(db,freshness_for=source.current_account_freshness)
                    api = SharedGroupCardDelivery(db,accounts,authority=source,stream_id=self.portal_stream,
                            clock=self.clock,audience_for=audience)
                    policy = AccessPolicy(db,api,clock=self.clock)
                    checks = []
                    result = (api.mine if operation=="mine" else api.available)(policy,session,final_checks=checks)
                    for check in checks:
                        check()
                    require(self._checked_db(db)==old)
                    recheck()
                    return result
            finally:
                db.rollback()
