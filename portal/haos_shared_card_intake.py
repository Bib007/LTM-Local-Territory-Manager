"""Private D21 writer and durable receipt for one witnessed shared group offer."""
from contextvars import ContextVar
from datetime import datetime
from time import monotonic

from .access_policy import require
from .assignment_inbox import SyntheticInbox, _digest
from .haos_shared_card_source import SharedCardSource
from .haos_shared_reservation import decode_shared_group_offer, encode_shared_group_offer
from .haos_targeted_intake import _CongregationIntake
from .shared_group_card_delivery import SharedGroupCardDelivery


class SharedCardIntake(_CongregationIntake):
    """Fail closed for all unscoped, addressed, browser and offline routes."""

    def __init__(self, *, marker, allow_browser_return=False, fixture_followup=False, **kwargs):
        require(type(allow_browser_return) is bool and type(fixture_followup) is bool)
        self._fixture_followup = fixture_followup
        self._shared_marker = marker
        self._allow_browser_return = allow_browser_return
        self._fixture_progress = ContextVar("ltm_private_shared_catalog_progress", default=None)
        self._ack_catalog_poll = ContextVar("ltm_private_ack_catalog_poll",default=None)
        self._fixture_partner = ContextVar("ltm_private_shared_catalog_partner", default=None)
        self._isolated_v3_pending = ContextVar("ltm_private_isolated_v3_pending", default=None)
        self._isolated_v3_member_card = ContextVar("ltm_private_isolated_v3_member_card", default=None)
        self._isolated_v3_progress = ContextVar("ltm_private_isolated_v3_progress", default=None)
        self._shared_context = ContextVar("ltm_private_shared_group_offer", default=None)
        super().__init__(marker=marker,trusted_recipient=lambda *_: None,**kwargs)

    def receive(self, raw, *, endpoint, connection, source):
        require(endpoint == "/v1/sync/exchange" and self._shared_context.get() is not None
                and self._incoming_offer.get() is None)
        return SyntheticInbox.receive(self,raw,endpoint=endpoint,connection=connection,source=source)

    def receive_shared_group(self, request, offer, *, connection, source, read_live_scope, deadline):
        require(type(source) is SharedCardSource and source._registry is self.registry
                and source.binding == self.binding and source.credential_id == self.credential_id
                and callable(read_live_scope) and self._shared_context.get() is None
                and monotonic() < deadline)
        fixture = getattr(source,"_fixture_followup",None)
        require(fixture is None or self._fixture_followup and fixture[-1] is False and not self._allow_browser_return)
        original = read_live_scope()
        source.group.match_live_group(original,card_pair=self.binding)
        require(offer == encode_shared_group_offer(source.group,source.batch,card_pair=self.binding))
        # Initial admission consumes the short-lived first-account grant.
        # For an isolated, witnessed follow-up it is immutable history, not
        # renewed authority. The current exact V1 scope and this source's
        # fresh bounded witness window authorize the later exchange.
        expires = None
        if fixture is None:
            authority = source.snapshot["events"][0]["payload"]
            expires = datetime.fromisoformat(authority["expires_at"].replace("Z","+00:00"))

        def check():
            require(read_live_scope() == original and monotonic() < deadline)
            if expires is not None:
                require(self.clock() < expires)
            source.audience_under_witness(self._shared_marker)
            fresh = source.check()
            return fresh if expires is None else min(expires,fresh)

        token = self._shared_context.set((source,check))
        try:
            with self._shared_marker.desktop_offer(source.snapshot["state"]):
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                check()
                receipt = self._committed_receipt(request,response,connection=connection,offer=offer)
                check()
                return response,receipt
        finally:
            self._shared_context.reset(token)

    def receive_isolated_v3_pending(self, request, offer, snapshot, prepared, prior_offers, *,
            authorization_event, desktop_successor, connection, read_live_scope, deadline, opt_in):
        """Adopt one exact prepared 9–11 into the private Portal journal only."""
        from .haos_offer_expand import _OPT,verify_portal_catalog_expansion_predecessor
        from .haos_card_provision import read_card_slot
        from .haos_shared_card_source import isolated_v3_pending_source
        from .haos_shared_reservation import decode_shared_group_offer
        from scripts.ltm2_fictional_pair_marker import _pointer

        require(opt_in==_OPT and self._fixture_followup and not self._allow_browser_return
                and self._shared_context.get() is None and self._isolated_v3_pending.get() is None
                and callable(read_live_scope) and monotonic()<deadline)
        group,_ = decode_shared_group_offer(offer,card_pair=self.binding)
        marker = self._shared_marker
        predecessor = verify_portal_catalog_expansion_predecessor(prepared,prior_offers,group,
            authorization_event=authorization_event,registry=self.registry,binding=self.binding,
            credential_id=self.credential_id,tls=self._tls,connection=connection,
            marker=marker,read_live_scope=read_live_scope,deadline=deadline,opt_in=opt_in,
            desktop_successor=desktop_successor)
        original = read_live_scope()
        source = isolated_v3_pending_source(snapshot,offer,snapshot_state=desktop_successor,prepared=prepared,
            prior_offers=prior_offers,authorization_event=authorization_event,registry=self.registry,binding=self.binding,
            credential_id=self.credential_id,slot=read_card_slot(self.path.parent,role="portal",binding=self.binding),
            scope=original)
        old_groups = tuple(decode_shared_group_offer(raw,card_pair=self.binding)[0] for raw in prior_offers)

        def check():
            require(read_live_scope()==original and monotonic()<deadline
                    and marker._pair["desktop"]==_pointer("desktop",desktop_successor))
            # D21 performs the transport check on its existing SQL lock,
            # not through a second registry transaction inside this callback.
            source.audience_under_witness(marker)
            return source.check()

        saved = []
        token = self._isolated_v3_pending.set((predecessor,old_groups,saved))
        shared = self._shared_context.set((source,check))
        try:
            with marker.desktop_offer(desktop_successor):
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                check()
                receipt = self._committed_receipt(request,response,connection=connection,offer=offer)
                require(receipt["proof"]["ack"]["contiguous_sequence"]==11)
                return response,receipt
        finally:
            self._shared_context.reset(shared)
            self._isolated_v3_pending.reset(token)

    @staticmethod
    def _isolated_v3_preserved_rows(db, groups):
        ids = tuple(group.card_id for group in groups)
        require(len(ids)==2)
        return tuple(tuple(db.execute(statement,args)) for statement,args in (
            ("SELECT * FROM d21_batches WHERE last_sequence<=8 ORDER BY first_sequence",()),
            ("SELECT * FROM d21_inbox WHERE sequence<=8 ORDER BY sequence",()),
            ("SELECT * FROM c64_shared_groups WHERE card_id IN (?,?) ORDER BY card_id,generation",ids),
            ("SELECT * FROM c64_reservations WHERE card_id IN (?,?) ORDER BY card_id,generation",ids),
            ("SELECT * FROM c16_projections WHERE card_id IN (?,?) ORDER BY card_id",ids),
            ("SELECT * FROM c64_loans WHERE card_id IN (?,?) ORDER BY card_id,generation,loan_id",ids),
            ("SELECT * FROM c64_outbox ORDER BY event_id",()),
        ))

    def read_isolated_adopted_v3_catalog(self, raw, *, connection, session, evidence,
                                           read_live_scope, deadline, opt_in, inventory=False,
                                           member_reauthorize=None, member_intent_only=False,
                                           owned_read_scope=None,require_ready_claim=False):
        """Isolated protected collection; writes require the original authorization callback."""
        from types import SimpleNamespace
        from .card_delivery import ProtectedCardDelivery
        from .reservations import Reservations
        from .access_policy import emergency_stopped
        from .content_transport import ProtectedResult
        from .haos_card_activation import _authorize_portal
        from .haos_card_journal import _open_portal_card_snapshot
        from .haos_card_provision import read_card_slot
        from .haos_offer_expand import _OPT
        from .haos_reviewed_browser_read import _ReviewedBrowserRead
        from .haos_shared_card_source import isolated_adopted_v3_source
        from scripts.ltm2_fictional_pair_marker import _pointer

        actions = {"cards.claim","loans.retain","loans.return"}
        write = evidence.operation in actions
        require(opt_in==_OPT and self._fixture_followup and type(inventory) is bool
                and type(member_intent_only) is bool and type(require_ready_claim) is bool
                and (not require_ready_claim or member_intent_only)
                and (not member_intent_only or write and member_reauthorize is None)
                and (write and self._allow_browser_return and (callable(member_reauthorize) or member_intent_only) and not inventory
                     or not write and evidence.operation in ("cards.available","cards.mine") and evidence.body==b"{}"
                     and member_reauthorize is None and (not inventory or evidence.operation=="cards.available"))
                and self._isolated_v3_member_card.get() is None
                and callable(read_live_scope) and monotonic()<deadline)
        initial = read_live_scope()
        marker = self._shared_marker
        source = isolated_adopted_v3_source(raw,marker=marker,registry=self.registry,binding=self.binding,
            credential_id=self.credential_id,slot=read_card_slot(self.path.parent,role="portal",binding=self.binding),
            scope=initial)
        auth = source.actor_event
        member = auth["payload"]
        hidden = None
        if owned_read_scope is not None:
            require(not write and type(owned_read_scope) is tuple and len(owned_read_scope)==3)
            reviewed_key,reviewed_account,reviewed_publisher = owned_read_scope
            if (initial.account_id,initial.publisher_id)!=(reviewed_account,reviewed_publisher):
                hidden = reviewed_key

        def local_scope(payload):
            require(payload==member and read_live_scope()==initial and monotonic()<deadline)
            return source.check()

        with _open_portal_card_snapshot(self.registry,self.binding) as (db,current):
            observed = current()
            require(observed["status"]=="committed" and
                    observed["state"]["watermark"]==source.snapshot["state"]["card_offer_catalog"]["watermark"]
                    and marker._pair["portal"]==_pointer("portal",observed) and not emergency_stopped(db))
            _authorize_portal(db,connection,tls=self._tls,registry=self.registry,binding=self.binding,
                              credential_id=self.credential_id)
            for entry,group,batch,commit_id,_ in source._isolated_catalog_index.values():
                row = db.execute("SELECT batch_sha256,commit_id FROM d21_batches WHERE first_sequence=? AND last_sequence=?",
                                 (entry.first_sequence,entry.last_sequence)).fetchone()
                require(row==(_digest(batch),commit_id) and self._stored_group(db,group)==(group.group_id,))
                for event in batch["events"]:
                    require(self._desktop_receipt(db,event["stream_sequence"])==
                            (event["event_id"],_digest(event),commit_id))
            auth_row = self._desktop_receipt(db,auth["stream_sequence"])
            require(auth_row is not None and auth_row[:2]==(auth["event_id"],_digest(auth)))
            require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
                m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
                JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
                (initial.account_id,)).fetchone()==(initial.publisher_id,member["auth_revision"],1,"publisher",
                                                   initial.group_id,"active",0,initial.group_id))
            if require_ready_claim and evidence.operation=="cards.claim":
                proposed = Reservations._claim_body(evidence.body)
                row = db.execute("SELECT state FROM c64_reservations WHERE card_id=? AND generation=?",
                                 (proposed["card_id"],proposed["generation"])).fetchone()
                require(row is not None and tuple(row)==("digital_ready",))
            catalog_rows = []
            if inventory:
                for entry,group,batch,_,_ in source._isolated_catalog_visible.values():
                    held = db.execute("""SELECT state FROM c64_reservations WHERE card_id=? AND generation=?""",
                        (entry.card_id,entry.generation)).fetchone()
                    require(held is not None)
                    catalog_rows.append(dict(card_id=entry.card_id,generation=entry.generation,
                        number=batch["events"][1]["payload"]["card"]["base"]["number"],state=held[0]))
            require(marker.participant("portal")("verify",None,observed) is True and current()==observed)
            local_scope(member)

        source._reviewed_live_access = local_scope
        if write:
            if evidence.operation=="cards.claim":
                fields = Reservations._claim_body(evidence.body)
            elif evidence.operation=="loans.retain":
                _,fields = ProtectedCardDelivery._retain_body(evidence.body,physical=False)
            else:
                _,fields,_ = ProtectedCardDelivery._return_body(evidence.body)
            card_key = (fields["card_id"],fields["generation"])
            selected = source._isolated_catalog_visible.get(card_key)
            require(selected is not None)
            _,group,batch,_,audience = selected
            require((fields["card_revision"],fields["projection_revision"])==
                    (group.card_revision,group.projection_revision))
            source.group,source.batch,source._raw_audience = group,batch,audience
            target = SimpleNamespace(card_id=group.card_id,generation=group.generation,
                card_revision=group.card_revision,projection_revision=group.projection_revision,
                authorization_revision=member["auth_revision"])
            reader = _ReviewedBrowserRead(inbox=self,source=source,target=target,connection=connection,
                read_scope=read_live_scope,deadline=deadline,initial=initial,front=batch["events"][1]["payload"]["card"])
            if member_intent_only:
                return reader._claim_or_return(session,evidence)
            token = self._isolated_v3_member_card.set(card_key)
            try:
                return reader._apply_committed_browser_action(session,evidence,reauthorize=member_reauthorize)
            finally:
                self._isolated_v3_member_card.reset(token)
        reader = _ReviewedBrowserRead(inbox=self,source=source,target=SimpleNamespace(
            authorization_revision=member["auth_revision"]),connection=connection,read_scope=read_live_scope,
            deadline=deadline,initial=initial,front=None)
        paired,check = reader._authorize_browser(session,evidence,operations=("cards.available","cards.mine"))
        op = "available" if evidence.operation=="cards.available" else "mine"
        key = "cards" if op=="available" else "assignments"

        def read():
            rows = self.publisher_card_action(op,connection=connection,source=source,session=paired,
                                              evidence=None,recheck=check)[key]
            keys = [(r["card_id"],r["generation"]) for r in rows]
            require(len(keys)==len(set(keys)) and set(keys)<=set(source._isolated_catalog_visible))
            for row,row_key in zip(rows,keys,strict=True):
                group = source._isolated_catalog_visible[row_key][1]
                require((row["card_revision"],row["projection_revision"])==(group.card_revision,group.projection_revision))
            if hidden is not None:
                rows = [row for row,row_key in zip(rows,keys,strict=True) if row_key!=hidden]
            if op=="mine":
                require(all(r["loan_type"]=="digital" and r["auth_revision"]==paired.auth_revision for r in rows))
                rows = [dict(r,auth_revision=session.auth_revision) for r in rows]
            return {key:rows}

        result = read()

        def final():
            check()
            require(read()==result)
            check()

        # Keep the existing browser response shape. This separate inventory
        # status is reachable only in the explicitly isolated catalog read.
        if inventory:
            available = {(r["card_id"],r["generation"]) for r in result["cards"]}
            return ProtectedResult({"catalog":[dict(row,available=(row["card_id"],row["generation"]) in available)
                                                for row in catalog_rows]},final)
        return ProtectedResult(result,final)

    def poll_isolated_adopted_v3_progress(self, request, raw, *, card_key, connection, read_live_scope, deadline, opt_in):
        """Export one exact current same-card prefix suffix, never skip a global row."""
        import json
        from .access_policy import emergency_stopped
        from .card_assignments import _pack
        from .haos_card_provision import read_card_slot
        from .haos_offer_expand import _OPT
        from .haos_shared_card_source import isolated_adopted_v3_source

        require(opt_in==_OPT and self._fixture_followup and not self._allow_browser_return
                and self._shared_context.get() is self._isolated_v3_progress.get() is None
                and callable(read_live_scope) and type(card_key) is tuple and len(card_key)==2)
        marker = self._shared_marker
        live = read_live_scope()
        source = isolated_adopted_v3_source(raw,marker=marker,registry=self.registry,binding=self.binding,
            credential_id=self.credential_id,slot=read_card_slot(self.path.parent,role="portal",binding=self.binding),
            scope=live)
        selected = source._isolated_catalog_visible.get(card_key)
        require(selected is not None and selected[0].first_sequence==9 and selected[0].last_sequence==11)
        _,source.group,source.batch,_,source._raw_audience = selected

        def check():
            require(read_live_scope()==live and monotonic()<deadline)
            source.audience_under_witness(marker)
            return source.check()

        snapshots = []
        shared = self._shared_context.set((source,check))
        progress = self._isolated_v3_progress.set((live,card_key,snapshots))
        try:
            with marker.desktop_offer(source.snapshot["state"]):
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                result = json.loads(response)["result"]
                require(result["more_available"] is False and len(snapshots)==1
                        and result["batch"]["events"]==snapshots[0])
                check()
                return response,self.committed_poll_receipt(request,response,connection=connection)
        finally:
            self._isolated_v3_progress.reset(progress)
            self._shared_context.reset(shared)

    def _check_isolated_v3_progress(self, db, message, source, context):
        import json
        from .access_policy import emergency_stopped

        from .haos_offer_expand import bind_shared_catalog_winner

        actor,key,snapshots = context
        body = message["body"]
        cursor = body["receive_after"]["sequence"]
        require(type(cursor) is int and 0<=cursor<3 and message["endpoint"]=="/v1/sync/exchange" and
                body=={"receive_after":{"stream_id":self.portal_stream,"sequence":cursor},"max_events":3-cursor}
                and db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()==(11,)
                and not emergency_stopped(db))
        for entry,group,batch,commit_id,_ in source._isolated_catalog_index.values():
            require(db.execute("SELECT batch_sha256,commit_id FROM d21_batches WHERE first_sequence=? AND last_sequence=?",
                (entry.first_sequence,entry.last_sequence)).fetchone()==(_digest(batch),commit_id)
                and self._stored_group(db,group)==(group.group_id,))
            for item in batch["events"]:
                require(self._desktop_receipt(db,item["stream_sequence"])==(item["event_id"],_digest(item),commit_id))
        member = source.actor_event["payload"]
        require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
            m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
            JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
            (actor.account_id,)).fetchone()==(actor.publisher_id,member["auth_revision"],1,"publisher",
                                           actor.group_id,"active",0,actor.group_id))
        events = [json.loads(row[0]) for row in db.execute("""SELECT o.envelope FROM events e
            JOIN c64_outbox o ON o.event_id=e.event_id WHERE e.stream_id=? ORDER BY e.stream_sequence LIMIT 4""",
            (self.portal_stream,))]
        require(cursor<len(events)<=3)
        entry,audience,_,_,_ = source._isolated_catalog_visible[key]
        require((audience.card_id,audience.generation)==key and (entry.first_sequence,entry.last_sequence)==(9,11))
        winner = bind_shared_catalog_winner(events,audience=audience,card_pair=self.binding,
                         actual_scope=actor,reviewed_group=source.group.group_id,actor_event=source.actor_event)
        disposition = ((1,1,1),(2,2,1),(3,2,0))[len(events)-1]
        require(db.execute("""SELECT account_id,publisher_id,loan_revision,cycle_revision,active
                    FROM c64_loans WHERE loan_id=? AND card_id=? AND generation=?""",
                    (winner.loan_id,*key)).fetchone()==(winner.account_id,winner.publisher_id,*disposition))
        suffix = events[cursor:]
        require(not snapshots or snapshots==[suffix])
        snapshots[:] = [suffix]

    def bind_shared_history(self, source, *, connection, read_live_scope, deadline):
        require(type(source) is SharedCardSource and source._registry is self.registry
                and source.binding == self.binding and source.credential_id == self.credential_id
                and callable(read_live_scope) and not hasattr(source,"_reviewed_live_access"))
        from .card_assignments import _pack

        fixture = getattr(source,"_fixture_followup",None)
        require(fixture is None or self._fixture_followup and fixture[-1] is True
                and (not self._allow_browser_return or source._fixture_followup_commit is not None))
        initial = read_live_scope()
        event = source.actor_event
        authority = event["payload"]

        def check_live(account):
            require(read_live_scope() == initial and monotonic() < deadline and account == authority
                    and (account["account_id"],account["publisher_id"],account["group_id"])
                        == (initial.account_id,initial.publisher_id,initial.group_id))
            source.group.match_live_group(initial,card_pair=self.binding)
            source.check()

        with self._shared_marker.desktop_offer(source.snapshot["state"]):
            source.audience_under_witness(self._shared_marker)
            require(self._verify_committed_account_evidence(_pack(event),stream_id=self.desktop_stream,
                watermark=source.history_watermark,delivery_commit=source.history_commit,connection=connection,
                check_current=check_live,shared_history=fixture is not None or source.history_watermark==5,
                fixture_history_guard=(lambda db,watermark:self._assert_fixture_catalog_history(db,source,watermark))
                        if fixture is not None else None))
            check_live(authority)
        source._reviewed_live_access = check_live

    def _domain_account_freshness(self, db, source, operation):
        context = self._shared_context.get()
        require(type(source) is SharedCardSource and context is not None and context[0] is source
                and self._normal_card_action.get() == operation
                and (operation in ("available","mine","claim") or (operation in ("return","retain") and self._allow_browser_return))
                and hasattr(source,"_reviewed_live_access"))
        return source.current_account_freshness

    def publisher_card_action(self, operation, *, connection, source, session, evidence, recheck):
        require((operation in ("available","mine","claim") or (operation in ("return","retain") and self._allow_browser_return))
                and type(source) is SharedCardSource
                and self._shared_context.get() is None and hasattr(source,"_reviewed_live_access")
                and callable(recheck))

        def check():
            source.audience_under_witness(self._shared_marker)
            source._reviewed_live_access(source.actor_event["payload"])
            return min(recheck(),source.check())

        token = self._shared_context.set((source,check))
        try:
            with self._shared_marker.desktop_offer(source.snapshot["state"]):
                if operation in ("claim","return","retain"):
                    self._check_action_before_writer(operation,connection,source,session,evidence,check)
                return super().publisher_card_action(operation,connection=connection,source=source,
                    session=session,evidence=evidence,recheck=check)
        finally:
            self._shared_context.reset(token)

    def _check_action_before_writer(self, operation, connection, source, session, evidence, check):
        """A losing, stale or foreign operation must not prepare a durable write."""
        from uuid import uuid4

        from .access_policy import AccessPolicy
        from .account_administration import AccountAdministration
        from .contract_version import service_day

        require(self._normal_card_action.get() is None)
        token = self._normal_card_action.set("available")
        try:
            with self._guarded_transaction(connection=connection,source=source,write=False) as (db, checks):
                accounts = AccountAdministration(db,freshness_for=self._domain_account_freshness(db,source,"available"))
                api = self._api(db,accounts,source)
                policy = AccessPolicy(db,api,clock=self.clock)
                if operation == "claim":
                    request = api._request(session,evidence)
                    actor,instance = policy._actor(session)
                    if api._receipt(actor,evidence,request) is not None:
                        api.retry(policy,session,evidence,final_checks=checks)
                    else:
                        proof,data = api._ready(policy,instance,request["card_id"])
                        require(all(request[k] == data[k] for k in ("generation","card_revision","projection_revision")))
                        guard = api._claim_readiness(policy,session,actor,proof,data,str(uuid4()),
                                                     service_day(db,self.clock()).isoformat())
                        checks.append(lambda:api._fresh_all(guard(False)))
                elif operation == "retain":
                    # The preflight uses the same released scope and exact
                    # loan revision as the write, without advancing it.
                    from .card_assignments import DIGITAL
                    binding,data = api._retain_request(session,evidence,physical=False)
                    prior = api._retain_receipt(session,evidence,data,"digital.retain")
                    if prior is not None:
                        api._retain_result(policy,session,evidence,binding,data,prior,
                                           physical=False,final_checks=checks)
                    else:
                        before = api._snapshot(session,binding,material=False)
                        assignment,projection,proofs,expiry = api._authorize(policy,session,binding,before)
                        require(assignment["scope"] == DIGITAL and expiry is None)
                        row = api._loan_row(binding["loan_id"])
                        require(row is not None and row["active"] == 1)
                        api._completion_date(projection,row["cycle_start"],data,today=service_day(db,self.clock()))
                        checks.append(lambda:api._fresh_all(proofs))
                else:
                    from .card_assignments import DIGITAL
                    binding,data,complete = api._return_request(session,evidence)
                    if api._return_receipt(session,evidence,data) is not None:
                        api.retry_return(policy,session,evidence,final_checks=checks)
                    else:
                        before = api._snapshot(session,binding,material=False)
                        assignment,projection,proofs,expiry = api._authorize(policy,session,binding,before)
                        require(assignment["scope"] == DIGITAL and expiry is None)
                        row = api._loan_row(binding["loan_id"])
                        require(row is not None and row["active"] == 1)
                        if complete:
                            api._completion_date(projection,row["cycle_start"],data,today=service_day(db,self.clock()))
                        checks.append(lambda:api._fresh_all(proofs))
                checks.append(check)
        finally:
            self._normal_card_action.reset(token)

    def poll_shared_return(self, request, *, connection, source, scope, recheck):
        require(type(source) is SharedCardSource and callable(recheck)
                and self._shared_context.get() is None and hasattr(source,"_reviewed_live_access"))

        def check():
            source.audience_under_witness(self._shared_marker)
            source._reviewed_live_access(source.actor_event["payload"])
            return min(recheck(),source.check())

        token = self._shared_context.set((source,check))
        try:
            with self._shared_marker.desktop_offer(source.snapshot["state"]):
                return super().returned_card_poll(request,connection=connection,source=source,
                                                 scope=scope,recheck=check)
        finally:
            self._shared_context.reset(token)

    def _poll_fixture_followup_progress(self, request, *, connection, source, recheck, prior, terminal=False):
        """Replay exact fixture prefix plus the selected claim or terminal pair."""
        import json
        from .card_assignments import _pack

        require(self._fixture_followup and callable(recheck) and self._fixture_progress.get() is None
                and self._shared_context.get() is None and self._return_check.get() is None
                and type(source) is SharedCardSource and hasattr(source,"_reviewed_live_access")
                and source._fixture_followup[-1] is True and source._fixture_followup_commit is not None
                and source.group == source._fixture_followup[2]
                and type(terminal) is bool and type(prior) is tuple and len(prior)==(3 if terminal else 2)
                and all(type(raw) is bytes for raw in prior))
        count = 2 if terminal else 1
        history = tuple(json.loads(raw) for raw in prior)
        require(tuple(_pack(event) for event in history) == prior)
        message = json.loads(request)
        require(type(request) is bytes and len(request)<=8192 and _pack(message)==request
                and message["body"] == {"receive_after":{"stream_id":self.portal_stream,"sequence":0},
                                        "max_events":len(history)+count})
        expected = []

        def check():
            source.audience_under_witness(self._shared_marker)
            source._reviewed_live_access(source.actor_event["payload"])
            return min(recheck(),source.check())

        progress = self._fixture_progress.set((history,expected,terminal))
        returning = self._return_check.set(check)
        scoped = self._shared_context.set((source,check))
        try:
            with self._shared_marker.desktop_offer(source.snapshot["state"]):
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                result = json.loads(response)["result"]
                require(result["more_available"] is False and len(expected)==count and result["batch"]["events"]==[*history,*expected])
                check()
                receipt = self.committed_poll_receipt(request,response,connection=connection)
                check()
                return response,receipt
        finally:
            self._shared_context.reset(scoped)
            self._return_check.reset(returning)
            self._fixture_progress.reset(progress)

    def _poll_mounted_action(self,request,*,connection,source,grant,plan,prior):
        """Read only the exact newly mounted action after a fresh actor binding."""
        import json
        from .card_assignments import _pack
        from .haos_offer_active_writer import _ActiveWriterGrant
        from .haos_offer_action_successor import _ScopedSuccessor

        require(self._fixture_followup and type(grant) is _ActiveWriterGrant and grant.consumed
                and type(plan) is _ScopedSuccessor and plan.kind in ("digital.retain","digital.return")
                and plan.card_id==source.group.card_id and source._fixture_followup_commit is not None
                and source._fixture_followup[-1] is True and hasattr(source,"_reviewed_live_access")
                and self._fixture_progress.get() is None and self._shared_context.get() is None
                and self._return_check.get() is None and type(prior) is tuple and len(prior)==(5 if plan.kind=="digital.retain" else 6))
        action = grant.action
        require(all(getattr(plan,key)==action[key] for key in ("account_id","publisher_id","request_id",
                         "operation_id","card_id","generation","loan_id","loan_revision","cycle_revision"))
                and plan.request_sha256==action["body_sha256"]
                and action["operation"]==("loans.retain" if plan.kind=="digital.retain" else "loans.return"))
        history = tuple(json.loads(raw) for raw in prior)
        require(tuple(_pack(event) for event in history)==prior)
        message = json.loads(request)
        require(type(request) is bytes and len(request)<=8192 and _pack(message)==request
                and message["body"]=={"receive_after":{"stream_id":self.portal_stream,"sequence":0},"max_events":len(history)+1})
        events = []

        def check():
            source.audience_under_witness(self._shared_marker)
            source._reviewed_live_access(source.actor_event["payload"])
            return source.check()

        progress = self._fixture_progress.set((history,events,plan))
        returning = self._return_check.set(check)
        scoped = self._shared_context.set((source,check))
        try:
            with self._shared_marker.desktop_offer(source.snapshot["state"]):
                # Before exchange's receipt-only commit, the exact mounted
                # retain must be the one-step child of its active descriptor.
                grant.reserve_poll(request,source)
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                result = json.loads(response)["result"]
                require(result["more_available"] is False and len(events)==1
                        and result["batch"]["events"]==[*history,*events])
                check()
                return response,self.committed_poll_receipt(request,response,connection=connection)
        finally:
            self._shared_context.reset(scoped)
            self._return_check.reset(returning)
            self._fixture_progress.reset(progress)

    def _poll_acknowledged_catalog(self,request,*, connection, sources, recheck):
        """One paired read-only cursor-zero export, covering both exact grants."""
        import json
        from .card_assignments import _pack
        from .card_delivery import NORMAL_CARD_HISTORY_LIMIT

        require(self._fixture_followup and callable(recheck) and type(sources) is tuple and len(sources)==2
                and all(type(s) is SharedCardSource and hasattr(s,"_reviewed_live_access") for s in sources)
                and self._ack_catalog_poll.get() is None and self._shared_context.get() is None
                and self._return_check.get() is None and type(request) is bytes and 0<len(request)<=8192)
        source = sources[0]
        message = json.loads(request)
        require(_pack(message)==request and message["body"]=={
            "receive_after":{"stream_id":self.portal_stream,"sequence":0},"max_events":NORMAL_CARD_HISTORY_LIMIT})

        def check():
            for selected in sources:
                selected.audience_under_witness(self._shared_marker)
                selected._reviewed_live_access(selected.actor_event["payload"])
            return min(recheck(),*(s.check() for s in sources))

        events = []
        scoped = self._shared_context.set((source,check))
        returning = self._return_check.set(check)
        catalog = self._ack_catalog_poll.set((sources,events))
        try:
            with self._shared_marker.desktop_offer(source.snapshot["state"]):
                check()
                response = self.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
                result = json.loads(response)["result"]
                require(events and result["more_available"] is False and result["batch"]["events"]==events)
                check()
                return response,self.committed_poll_receipt(request,response,connection=connection)
        finally:
            self._ack_catalog_poll.reset(catalog)
            self._return_check.reset(returning)
            self._shared_context.reset(scoped)

    def _final(self, db, source, window, connection, checks, original):
        v3 = self._isolated_v3_pending.get()
        if v3 is not None:
            _,old_groups,saved = v3

            def preserve():
                require(saved==[self._isolated_v3_preserved_rows(db,old_groups)]
                        and db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()==(11,)
                        and self._stored_group(db,source.group)==(source.group.group_id,))
                return source.check()

            checks = (*checks,preserve)
        return super()._final(db,source,window,connection,checks,original)

    def _proof(self, source, window):
        locked, check = self._shared_context.get()
        require(source is locked)
        return min(check(),super()._proof(source,window))

    @staticmethod
    def _stored_group(db, group):
        return db.execute("SELECT group_id FROM c64_shared_groups WHERE card_id=? AND generation=?",
                          (group.card_id,group.generation)).fetchone()

    def _check_incoming_context(self, db, message, source):
        locked, check = self._shared_context.get()
        require(source is locked and db.execute("PRAGMA user_version").fetchone()[0] >= 27)
        group, expected = source.group, source.batch
        progress_v3 = self._isolated_v3_progress.get()
        if progress_v3 is not None:
            self._check_isolated_v3_progress(db,message,source,progress_v3)
            check()
            return
        catalog = self._ack_catalog_poll.get()
        if catalog is not None:
            import json
            from .card_delivery import NORMAL_CARD_HISTORY_LIMIT
            from .haos_offer_ack_progress import check_ack_catalog_progress

            require(self._fixture_followup and self._return_check.get() is not None
                    and message["endpoint"]=="/v1/sync/exchange" and message["body"]=={
                        "receive_after":{"stream_id":self.portal_stream,"sequence":0},
                        "max_events":NORMAL_CARD_HISTORY_LIMIT})
            sources,expected_events = catalog
            watermark, = db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()
            for selected in sources:
                require(watermark==selected._fixture_followup[3]["to_sequence"])
                self._assert_fixture_catalog_history(db,selected,watermark)
            rows = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id
                WHERE e.stream_id=? ORDER BY e.stream_sequence LIMIT ?""",
                (self.portal_stream,NORMAL_CARD_HISTORY_LIMIT+1)).fetchall()
            history = [json.loads(row[0]) for row in rows]
            receipts = check_ack_catalog_progress(history,sources,stream=self.portal_stream)
            for (card,generation),(loan,actor,revision,is_open) in receipts.items():
                stored = db.execute("""SELECT account_id,publisher_id,loan_revision,cycle_revision,active
                    FROM c64_loans WHERE card_id=? AND generation=? AND loan_id=?""",(card,generation,loan)).fetchone()
                require(stored==(*actor,revision,revision-int(not is_open),int(is_open)))
            require(not expected_events or expected_events==history)
            expected_events[:] = history
            check()
            return
        fixture_progress = self._fixture_progress.get()
        if fixture_progress is not None:
            import json
            from scripts.ltm2_fictional_a05_exchange import _verify_normal_card_progress

            require(self._fixture_followup and self._return_check.get() is not None
                    and message["endpoint"]=="/v1/sync/exchange")
            watermark, = db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()
            require(watermark==source._fixture_followup[3]["to_sequence"])
            self._assert_fixture_catalog_history(db,source,watermark)
            prior,expected_events,terminal = fixture_progress
            from .haos_offer_action_successor import _ScopedSuccessor,verify_scoped_successor

            if type(terminal) is _ScopedSuccessor:
                require(message["body"]=={"receive_after":{"stream_id":self.portal_stream,"sequence":0},"max_events":len(prior)+1})
                rows = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id
                    WHERE e.stream_id=? ORDER BY e.stream_sequence""",(self.portal_stream,)).fetchall()
                history = [json.loads(row[0]) for row in rows]
                require(len(history)==len(prior)+1 and tuple(history[:-1])==prior)
                event = history[-1]
                verify_scoped_successor(terminal,event,stream=self.portal_stream,sequence=len(history))
                require(not expected_events or expected_events==[event])
                expected_events[:] = [event]
                check()
                return
            count = 2 if terminal else 1
            require(message["body"] == {"receive_after":{"stream_id":self.portal_stream,"sequence":0},
                                        "max_events":len(prior)+count})
            rows = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id
                WHERE e.stream_id=? ORDER BY e.stream_sequence""",(self.portal_stream,)).fetchall()
            history = [json.loads(row[0]) for row in rows]
            require(len(history)==len(prior)+count and tuple(history[:len(prior)])==prior)
            actor = source.actor_event["payload"]
            first = source._fixture_followup[1]
            _verify_normal_card_progress(history[:2],first["events"][1]["payload"],
                actor=(actor["account_id"],actor["publisher_id"]))
            latest = history[2]
            payload = latest["payload"]
            require(latest["event_type"]=="digital.claim" and latest["stream_sequence"]==3
                    and (payload["card_id"],payload["generation"],payload["account_id"],payload["publisher_id"])
                        == (group.card_id,group.generation,actor["account_id"],actor["publisher_id"])
                    and payload["loan_revision"]==payload["cycle_revision"]==1
                    and db.execute("""SELECT active FROM c64_loans WHERE loan_id=? AND card_id=?
                        AND account_id=? AND publisher_id=?""",
                        (payload["loan_id"],group.card_id,actor["account_id"],actor["publisher_id"])).fetchone()
                        == (0 if terminal else 1,))
            if terminal:
                for index,(kind,event) in enumerate(zip(("digital.retain","digital.return"),history[3:],strict=True),1):
                    change = event["payload"]
                    require(event["event_type"]==kind and event["stream_sequence"]==index+3
                            and (change["card_id"],change["generation"],change["loan_id"])==
                                (group.card_id,group.generation,payload["loan_id"])
                            and change["expected_loan_revision"]==change["expected_cycle_revision"]==index
                            and (kind!="digital.retain" or change["next_cycle_revision"]==2))
            suffix = history[len(prior):]
            require(not expected_events or expected_events==suffix)
            expected_events[:] = suffix
            check()
            return
        if self._return_check.get() is not None:
            body = message["body"]
            self._normal_card_poll_cursor(body)
            require(message["endpoint"] == "/v1/sync/exchange"
                    and self._stored_group(db,group) == (group.group_id,)
                    and db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()
                        == (source.history_watermark,))
            check()
            return
        require(message["endpoint"] == "/v1/sync/exchange" and message["body"] == {
            "batch":expected,"max_events":1,"receive_after":{"stream_id":self.portal_stream,"sequence":0}})
        watermark, = db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()
        v3 = self._isolated_v3_pending.get()
        if v3 is not None:
            predecessor,old_groups,saved = v3
            require(self._fixture_followup and not self._allow_browser_return and watermark==8
                    and self._stored_group(db,group) is None
                    and tuple(row[0] for row in db.execute("SELECT commit_id FROM d21_batches ORDER BY first_sequence"))
                        ==predecessor.prior_commit_ids
                    and all(self._stored_group(db,old)==(old.group_id,) for old in old_groups))
            from .access_policy import emergency_stopped

            require(not emergency_stopped(db))
            member = source.actor_event["payload"]
            require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
                m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
                JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
                (member["account_id"],)).fetchone()==(member["publisher_id"],member["auth_revision"],1,
                    "publisher",group.group_id,"active",0,group.group_id))
            before = self._isolated_v3_preserved_rows(db,old_groups)
            require(not saved or saved==[before])
            saved[:] = [before]
            check()
            return
        followup = getattr(source,"_fixture_followup",None)
        if followup is not None:
            require(self._fixture_followup and followup[-1] is False and not self._allow_browser_return)
            self._assert_fixture_catalog_history(db,source,watermark)
            check()
            return
        require(watermark in (1,4))
        auth = source.snapshot["events"][0]
        require(self._desktop_receipt(db,1) == (auth["event_id"],_digest(auth),
                                               source.snapshot["directory_delivery_commit"]))
        event = auth["payload"]
        require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
            m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
            JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
            (event["account_id"],)).fetchone() ==
            (event["publisher_id"],event["auth_revision"],1,"publisher",group.group_id,"active",0,group.group_id))
        from .access_policy import emergency_stopped
        require(not emergency_stopped(db))
        require(self._stored_group(db,group) == ((group.group_id,) if watermark == 4 else None))
        if watermark == 1:
            # This witness is the specific sponsoring member, not the entire
            # group. Other members' still-current witnesses remain eligible.
            from .storage import require_open_d21_recipient
            require_open_d21_recipient(db,event["account_id"],self.binding.epoch_id)
        check()

    def _assert_fixture_catalog_history(self, db, source, watermark):
        from .access_policy import emergency_stopped

        first,earlier,second,later,old_commit,member_commit,_ = source._fixture_followup
        prior_to, next_to = later["from_sequence"]-1,later["to_sequence"]
        require(self._fixture_followup and source.history_watermark==prior_to and watermark in (prior_to,next_to) and not emergency_stopped(db)
                and self._stored_group(db,first)==(first.group_id,)
                and self._stored_group(db,second)==((second.group_id,) if watermark==next_to else None))
        for prior in earlier["events"]:
            require(self._desktop_receipt(db,prior["stream_sequence"])==
                    (prior["event_id"],_digest(prior),old_commit))
        for index in (0,*range(4,prior_to)):
            event = source.snapshot["events"][index]
            prior = self._desktop_receipt(db,index+1)
            require(prior is not None and prior[:2]==(event["event_id"],_digest(event))
                    and (index+1!=prior_to or prior[2]==member_commit))
            member = event["payload"]
            require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
                       m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
                       JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
                (member["account_id"],)).fetchone()==(member["publisher_id"],member["auth_revision"],1,
                                                       "publisher",first.group_id,"active",0,first.group_id))
        followup_commit = source._fixture_followup_commit
        require(followup_commit is None or watermark==next_to)
        if watermark==next_to:
            for event in later["events"]:
                receipt = self._desktop_receipt(db,event["stream_sequence"])
                require(receipt is not None and receipt[:2]==(event["event_id"],_digest(event))
                        and (followup_commit is None or receipt[2]==followup_commit))

    def _api(self, db, accounts, source, *, material=False):
        locked, check = self._shared_context.get()
        require(source is locked and db.execute("PRAGMA user_version").fetchone()[0] >= 27)

        def audience_for(*keys):
            check()
            if hasattr(source,"_isolated_catalog_visible"):
                selected = self._isolated_v3_member_card.get()
                operation = self._normal_card_action.get()
                require(self._fixture_followup and hasattr(source,"_reviewed_live_access")
                        and (selected is None and operation in ("available","mine")
                             or selected==keys[:2] and self._allow_browser_return
                             and operation in ("available","claim","retain","return")))
                source._reviewed_live_access(source.actor_event["payload"])
                return source.isolated_catalog_audience(keys,self._shared_marker)
            partner = self._fixture_partner.get()
            if partner is not None:
                require(self._fixture_followup and self._normal_card_action.get() in ("available","mine")
                        and type(partner) is SharedCardSource
                        and partner.snapshot == source.snapshot and partner.actor_event == source.actor_event
                        and partner.group.card_id != source.group.card_id
                        and partner._fixture_followup_commit == source._fixture_followup_commit is not None
                        and source._fixture_followup[-1] is partner._fixture_followup[-1] is True)
            candidates = (source,) if partner is None else (source,partner)
            scoped = [entry for entry in candidates if (entry.group.card_id,entry.group.generation,
                entry.group.handover_id,entry.group.card_revision,entry.group.projection_revision)==keys]
            require(len(scoped)==1)
            entry, = scoped
            if partner is not None:
                entry._reviewed_live_access(entry.actor_event["payload"])
            return entry.audience_under_witness(self._shared_marker)

        return SharedGroupCardDelivery(db,accounts,authority=source,stream_id=self.portal_stream,
                                       clock=self.clock,audience_for=audience_for)

    def _receipt_scope(self, db, offer, batch):
        source, check = self._shared_context.get()
        group,expected = decode_shared_group_offer(offer,card_pair=self.binding)
        require(group == source.group and batch == expected == source.batch
                and self._stored_group(db,group) == (group.group_id,))
        v3 = self._isolated_v3_pending.get()
        if v3 is not None:
            _,old_groups,saved = v3
            require(saved==[self._isolated_v3_preserved_rows(db,old_groups)])
        check()
        return "shared_offer_sha256"
