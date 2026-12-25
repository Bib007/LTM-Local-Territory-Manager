"""Existing private browser read route at the explicitly provisioned child slot."""
from contextlib import closing
from dataclasses import dataclass
import sqlite3
from time import monotonic
from types import SimpleNamespace

from .access_policy import require
from .assignment_inbox import SyntheticInbox,_digest,_mark,_read_guard
from .card_delivery import MAX_SYNC
from .content_transport import ProtectedResult
from .haos_card_delivery_transport import _frame
from .haos_offer_child_boot import checked_child_slot,open_child_query_slot,_OPTION
from .haos_offer_own_read import _CatalogOwnRead,_SEAL
from .haos_offer_startup_trial import _checked_trial_account
from .haos_reviewed_browser_read import _ReviewedBrowserRead
from .haos_shared_card_source import SharedCardSource
from .storage import _slot_owned


class _ReviewedChildCatalogRead(_ReviewedBrowserRead):
    """Only an explicitly provisioned one-action callback can enable writes."""
    def _apply_committed_browser_action(self,session,evidence,*,reauthorize):
        write = getattr(self,"_isolated_writer",None)
        require(callable(write))
        return write(session,evidence,reauthorize)

    def browser_read(self, session, evidence):
        keys = ("card_id","generation","card_revision","projection_revision")
        allowed_ops = ("cards.available","cards.mine","cards.detail","cards.s12")
        paired,check = self._authorize_browser(session,evidence,operations=allowed_ops)
        requested = None
        if evidence.operation in ("cards.available","cards.mine"):
            require(evidence.body==b"{}")
        else:
            from .card_delivery import ProtectedCardDelivery

            requested = ProtectedCardDelivery._body(evidence.body)
        op = "available" if evidence.operation=="cards.available" else "mine"
        key = "cards" if op=="available" else "assignments"
        allowed = {tuple(getattr(s.group,k) for k in keys):s for s in self._inbox.sources}
        selected = allowed.get(tuple(requested[k] for k in keys)) if requested else None
        require(requested is None or selected is not None)

        def read():
            rows = self._inbox.publisher_card_action(op,connection=self._connection,source=self._source,
                    session=paired,evidence=None,recheck=check)[key]
            ids = [tuple(row[k] for k in keys) for row in rows]
            require(set(ids)<=allowed.keys() and len(ids)==len(set(ids)))
            if op=="mine":
                require(all(row["auth_revision"]==paired.auth_revision and row["loan_type"]=="digital" for row in rows))
                rows = [dict(row,auth_revision=session.auth_revision) for row in rows]
            if requested is None:
                return {key:rows}
            one = [row for row in rows if all(row.get(k)==v for k,v in requested.items())]
            require(len(one)==1)
            row, = one
            material = selected.batch["events"][1]["payload"]["card"]
            if evidence.operation=="cards.s12":
                return {**requested,"s12_front":material["s12_front"].copy()}
            return {**requested,**{k:row[k] for k in ("number","name","area","visit_count",
                "last_completed_date","issued_date","cycle_start","loan_type")},
                "boundary_simplified":material["base"]["boundary_simplified"],"addresses":[],"street_lines":[]}

        result = read()
        def verify():
            require(read()==result)
            return check()
        return ProtectedResult(result,verify)


@dataclass(frozen=True, repr=False)
class FictionalChildBrowserTrial:
    """Injected only by approved isolated provisioning; normal default absent."""
    scope: object
    reconnect_plan: object = None
    active_action: object = None
    witness_key: bytes | None = None

    def serve(self,link,*,root,runtime,registry,binding,credential_id,tls,authorize,deadline):
        from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease

        require(callable(self.scope) and callable(authorize) and authorize()==binding)
        lease = getattr(getattr(runtime,"_login",None),"_reviewed_card_lease",None)
        require(type(lease) is HAOSReviewedBrowserLease)
        with lease.claim(deadline) as approved:
            require(approved is not None)
            current,serve,deadline = approved
            actor = current()
            require(actor.binding is not None and actor.binding.identity()==(*binding.identity()[:3],"1.0.0"))
            def transport():
                require(monotonic()<deadline and _slot_owned(registry.path.parent))
                with closing(sqlite3.connect(registry.path.as_uri()+"?mode=ro",uri=True)) as db:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("BEGIN")
                    require(registry._transport_binding_locked(db,link,
                        local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
                        binding=binding)==credential_id)
                    db.rollback()
                return binding
            options = self.scope(link,transport,deadline)
            require(type(options) is dict and options["role"]=="portal" and options["binding"]==binding
                    and options["authorize"] is transport and options["deadline"]==deadline
                    and options["account_binding"]()==actor.binding)
            active = None
            if self.active_action is not None:
                from .haos_offer_active_writer import open_active_writer,_OPT_IN

                require(self.reconnect_plan is not None and type(self.witness_key) is bytes
                        and len(self.witness_key)==32)
                with open_active_writer(link,root,scope=options,settled=self.reconnect_plan,
                                        action=self.active_action,opt_in=_OPT_IN) as admitted:
                    active = admitted
            with open_child_query_slot(link,root,scope=options,opt_in=_OPTION,
                                       reconnect_plan=self.reconnect_plan) as (slot,observed,child,recheck):
                first = _frame(link,b"T",MAX_SYNC,deadline)
                second = _frame(link,b"T",MAX_SYNC,deadline)
                snapshot = _frame(link,b"O",MAX_SYNC,deadline)
                sources = tuple(SharedCardSource.from_fixture_followup(snapshot,first,second,registry=registry,
                    binding=binding,credential_id=credential_id,slot=slot,scope=actor,acknowledged_only=True,
                    second_acknowledged=is_second) for is_second in (False,True))
                require({source.group.card_id for source in sources}=={child["selected"],child["other"]})
                primary,*companions = sources
                marker = options["marker"]
                with marker.desktop_offer(primary.snapshot["state"]),closing(
                        sqlite3.connect(registry.path.as_uri()+"?mode=ro",uri=True)) as db:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("BEGIN")
                    mark = _mark(db)
                    require(mark==_read_guard(registry.path.parent/".d21-guard.json"))
                    for source in sources:
                        source.audience_under_witness(marker)
                        _checked_trial_account(db,source,actor,mark,acknowledged=observed["catalog"]["watermark"])
                        followup = source._fixture_followup[3]
                        for event in followup["events"]:
                            require(SyntheticInbox._desktop_receipt(db,event["stream_sequence"])==
                                (event["event_id"],_digest(event),source._fixture_followup_commit))
                    db.rollback()
                recheck()

                def check_actor():
                    require(current()==actor and lease.recheck_browser_owned_scope()==actor
                            and options["account_binding"]()==actor.binding)
                    return actor

                for source in sources:
                    def check_live(account,selected=source):
                        require(check_actor()==actor and account==selected.actor_event["payload"])
                        return selected.check()
                    source._reviewed_live_access = check_live

                from .haos_offer_child_reconnect import checked_reconnect

                def checkpoint():
                    require(checked_child_slot(root,options)==(slot,observed,child))
                    if self.reconnect_plan is not None:
                        checked_reconnect(root,local=observed,child=child,plan=self.reconnect_plan)
                    return slot.copy()

                worker = _CatalogOwnRead(seal=_SEAL,root=root,transaction=child["transaction"],
                    options=options,source=primary,companions=tuple(companions),checkpoint=checkpoint,
                    connection=link,check_actor=check_actor,slot=slot)
                _frame(link,b"A",1,deadline,b"1")
            target = SimpleNamespace(card_id=primary.group.card_id,generation=primary.group.generation,
                card_revision=primary.group.card_revision,projection_revision=primary.group.projection_revision,
                authorization_revision=primary.actor_event["payload"]["auth_revision"])
            reader = _ReviewedChildCatalogRead(inbox=worker,source=primary,target=target,connection=link,
                read_scope=check_actor,deadline=deadline,initial=actor,front=primary.batch["events"][1]["payload"]["card"])
            if active is not None:
                from .haos_offer_action_successor import record_scoped_portal_intent,reserve_scoped_successor
                from .haos_shared_card_intake import SharedCardIntake

                def write_one(session,evidence,reauthorize):
                    permitted = active.plan["scope"]
                    require(callable(reauthorize) and check_actor()==actor
                            and (evidence.operation==active.plan["action"]["operation"] if permitted is None
                                 else evidence.operation in permitted["operations"] and actor.group_id==permitted["group_id"]))
                    inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
                        slot=slot,tls=tls,witness_key=self.witness_key,marker=marker,fixture_followup=True,
                        allow_browser_return=True,active_writer=active)
                    scoped = tuple(_ReviewedBrowserRead(inbox=inbox,source=source,
                        target=SimpleNamespace(card_id=source.group.card_id,generation=source.group.generation,
                            card_revision=source.group.card_revision,projection_revision=source.group.projection_revision,
                            authorization_revision=source.actor_event["payload"]["auth_revision"]),
                        connection=link,read_scope=check_actor,deadline=deadline,initial=actor,
                        front=source.batch["events"][1]["payload"]["card"]) for source in sources)
                    plan,selected = reserve_scoped_successor(session,evidence,readers=scoped)
                    active.reserve((evidence,session.account_id,session.publisher_id),session,link)
                    record_scoped_portal_intent(plan,reader=selected)

                    def recheck_write():
                        require(check_actor()==actor)
                        active.check_reserved(selected._source)
                        return reauthorize()

                    outcome = selected._apply_committed_browser_action(session,evidence,reauthorize=recheck_write)
                    reader._isolated_committed = (inbox,active,plan,selected)
                    return outcome

                reader._isolated_writer = write_one
            try:
                serve(reader)
            finally:
                worker.active = False
