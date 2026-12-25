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

    def __init__(self, *, marker, allow_browser_return=False, **kwargs):
        require(type(allow_browser_return) is bool)
        self._shared_marker = marker
        self._allow_browser_return = allow_browser_return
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
        original = read_live_scope()
        source.group.match_live_group(original,card_pair=self.binding)
        require(offer == encode_shared_group_offer(source.group,source.batch,card_pair=self.binding))
        authority = source.snapshot["events"][0]["payload"]
        expires = datetime.fromisoformat(authority["expires_at"].replace("Z","+00:00"))

        def check():
            require(read_live_scope() == original and monotonic() < deadline and self.clock() < expires)
            source.audience_under_witness(self._shared_marker)
            return min(expires,source.check())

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

    def bind_shared_history(self, source, *, connection, read_live_scope, deadline):
        require(type(source) is SharedCardSource and source._registry is self.registry
                and source.binding == self.binding and source.credential_id == self.credential_id
                and callable(read_live_scope) and not hasattr(source,"_reviewed_live_access"))
        from .card_assignments import _pack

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
                check_current=check_live,shared_history=source.history_watermark==5))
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
        check()

    def _api(self, db, accounts, source, *, material=False):
        locked, check = self._shared_context.get()
        require(source is locked and db.execute("PRAGMA user_version").fetchone()[0] >= 27)

        def audience_for(*keys):
            check()
            proof = source.audience_under_witness(self._shared_marker)
            require(keys == (proof.card_id,proof.generation,proof.handover_id,
                             proof.card_revision,proof.projection_revision))
            return proof

        return SharedGroupCardDelivery(db,accounts,authority=source,stream_id=self.portal_stream,
                                       clock=self.clock,audience_for=audience_for)

    def _receipt_scope(self, db, offer, batch):
        source, check = self._shared_context.get()
        group,expected = decode_shared_group_offer(offer,card_pair=self.binding)
        require(group == source.group and batch == expected == source.batch
                and self._stored_group(db,group) == (group.group_id,))
        check()
        return "shared_offer_sha256"
