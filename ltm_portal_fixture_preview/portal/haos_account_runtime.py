"""One owner for the HAOS account slot, shared by browser and private peer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from threading import Lock
from time import monotonic

from .access_policy import require
from .content_transport import Reply
from .haos_account_version import _pointer
from .haos_first_publisher import guarded_publisher_receiver
from .haos_login import open_haos_login


class HAOSAccountRuntime:
    """A local runtime handle; its trusted dependencies are not browser inputs."""
    def __init__(self, executor, login, receiver, scope_broker=None):
        self._executor = executor
        self._login = login
        self._receiver = receiver
        self._invitation_handoff = None
        self._scope_broker = scope_broker
        self._descriptor = login.descriptor()
        self._slot = Lock()
        self._closed = False
        self._wake_owner=ThreadPoolExecutor(max_workers=1,thread_name_prefix="ltm-group-wake")
        self._wake_lock=Lock()
        self._wake_job=None
        self._wake_scope=None
        self._wake_offer=None
        self._transfer_handoff_sink=None
        self._transfer_mail_handoff=False

    def _invoke(self, operation, *args, **kwargs):
        require(self._slot.acquire(blocking=False))
        try:
            require(not self._closed)
            return self._executor.submit(operation, *args, **kwargs).result()
        finally:
            self._slot.release()

    def descriptor(self):
        return deepcopy(self._descriptor)

    def pointer(self):
        return self._invoke(_pointer, self._login._db)

    def owned_card_delivery_scope(self, account_id):
        """One fresh scope for the separate private rehearsal, never a browser session."""
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import VerifiedDesktopScope

        require(not self._closed and self._scope_broker is not None and isolated_owned_login_image())
        before = self.pointer()
        result = self._scope_broker.request(account_id,timeout=2,portal_pointer=before)
        require(type(result) is VerifiedDesktopScope and result.account_id == account_id
                and result.enabled is True and result.invitation is None and self.pointer() == before)
        return result

    def normal_directory_subject(self, account_id, *, deadline, publisher_ib=False):
        """One short current group-staff decision, not a browser session."""
        from .access_policy import GROUP_ROLES, uuid
        from .account_administration import AccountAdministration
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import VerifiedDesktopScope
        from .haos_version_gate import VersionPointer

        require(not self._closed and not isolated_owned_login_image() and not self._login._fictional_session
                and self._scope_broker is not None and uuid(account_id) == account_id and monotonic() < deadline)
        before = self.pointer()
        require(type(before) is VersionPointer and before.role == "portal")
        result = self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),portal_pointer=before)
        require(type(publisher_ib) is bool and type(result) is VerifiedDesktopScope and result.account_id == account_id
                and result.enabled is True and result.invitation is None
                and result.role in ({"publisher"} if publisher_ib else GROUP_ROLES))

        def observed():
            db = self._login._db
            require(not db.in_transaction)
            # Read the guarded account state and its pointer in the same
            # snapshot. AccountAdministration refuses reads outside a transaction.
            db.execute("BEGIN")
            try:
                return _pointer(db),AccountAdministration(db).state(account_id)
            finally:
                db.rollback()

        def current():
            require(monotonic() < deadline)
            version,state = self._invoke(observed)
            require(monotonic() < deadline and version == before and state is not None
                    and state.enabled is True and state.local_deny is False
                    and (state.account_id,state.publisher_id,state.group_id,state.revision,state.role)
                        == (result.account_id,result.publisher_id,result.group_id,result.revision,result.role))
            return result

        current()
        return current

    def observe_staged_group_intent(self, account_id, *, query, deadline):
        """Private transfer observation. Never settles obligations or adopts authority."""
        from .access_policy import uuid
        from .account_administration import AccountAdministration
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import GroupIntentQuery, VerifiedGroupIntent

        require(not self._closed and not isolated_owned_login_image() and not self._login._fictional_session
                and self._scope_broker is not None and type(query) is GroupIntentQuery
                and query.checked() == query and uuid(account_id) == account_id and monotonic() < deadline)

        def snapshot_old():
            db = self._login._db
            require(not db.in_transaction)
            db.execute("BEGIN")
            try:
                state = AccountAdministration(db).state(account_id)
                require(state is not None and state.enabled is True and state.local_deny is False
                        and (state.account_id,state.publisher_id,state.group_id,state.revision,state.role)
                            == (account_id,query.publisher_id,query.old_group_id,query.access_revision,"publisher"))
                return _pointer(db)
            finally:
                db.rollback()

        before = self._invoke(snapshot_old)
        result = self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),
                                           portal_pointer=before,group_intent=query)
        require(type(result) is VerifiedGroupIntent and result.query == query and result.scope.account_id == account_id
                and result.scope.enabled is True and monotonic() < deadline
                and self._invoke(snapshot_old) == before and monotonic() < deadline)
        return result

    def _schedule_group_intent_wake(self,wake,current,desktop_pointer,deadline,*,_fence_pilot_ib=False):
        """One bounded scheduled actor, requiring the second exact peer stream."""
        from .haos_peer_transport import ReviewedGroupWake
        from .haos_version_gate import VersionPointer

        require(type(wake) is ReviewedGroupWake and callable(getattr(self._scope_broker,"await_group_intent",None))
                and self._login._transfer_browser is True and not self._closed and monotonic()<deadline
                and type(desktop_pointer) is VersionPointer and desktop_pointer.role=="desktop"
                and self.pointer()==current and type(_fence_pilot_ib) is bool)
        wake.body()

        def observe():
            confirmed=self.observe_staged_group_intent(wake.account,query=wake.query,deadline=deadline)
            require(confirmed.scope.desktop_pointer==desktop_pointer and confirmed.portal_pointer==current
                    and confirmed.committed_revision==wake.intent_revision)
            return self._commit_staged_group_pilot_ib_fence(confirmed,deadline=deadline) if _fence_pilot_ib else confirmed

        with self._wake_lock:
            require(not self._closed and (self._wake_job is None or self._wake_job.done()))
            self._wake_scope=(wake,current,_fence_pilot_ib)
            self._wake_job=self._wake_owner.submit(observe)
            work=self._wake_job
        self._scope_broker.await_group_intent(wake.account,wake.query,current,deadline=deadline)
        return work

    def _schedule_group_ib_fence(self,wake,current,desktop_pointer,deadline):
        return self._schedule_group_intent_wake(wake,current,desktop_pointer,deadline,_fence_pilot_ib=True)

    def _group_ib_fence_receipt(self,task,current,deadline):
        """Read back only the just-completed exact guarded fence."""
        from .haos_version_gate import VersionPointer

        with self._wake_lock:
            require(self._wake_scope is not None and self._wake_scope[1:]==(current,True)
                    and type(task) is tuple and len(task)==3
                    and (task[0],task[2])==(self._wake_scope[0].account,self._wake_scope[0].query))
            work=self._wake_job
        require(monotonic()<deadline)
        value=work.result(timeout=max(0,deadline-monotonic()))
        require(type(value) is dict and value.get("status")=="pilot_ib_admission_fenced"
                and type(value.get("directory_pointer")) is VersionPointer
                and value["directory_pointer"].role=="portal" and self.pointer()==current)
        return {"status":value["status"],"directory_pointer":value["directory_pointer"].request_value()}

    def fence_staged_group_pilot_ib(self, account_id, *, query, deadline):
        """Private owner worker only; no frontend or membership change."""
        intent=self.observe_staged_group_intent(account_id,query=query,deadline=deadline)
        result=self._commit_staged_group_pilot_ib_fence(intent,deadline=deadline)
        require(self.observe_staged_group_intent(account_id,query=query,deadline=deadline)==intent)
        return result

    def _commit_staged_group_pilot_ib_fence(self,intent,*,deadline):
        from .account_administration import AccountAdministration
        from .haos_ib_anchor import normal_ib_journal
        from .haos_peer_transport import VerifiedGroupIntent

        require(type(intent) is VerifiedGroupIntent and monotonic()<deadline)
        scope=intent.scope
        account_id=scope.account_id

        def on_owner():
            def recheck():
                db = self._login._db
                require(not db.in_transaction and monotonic() < deadline)
                db.execute("BEGIN")
                try:
                    state = AccountAdministration(db).state(account_id)
                    require(state is not None and state.enabled is True and state.local_deny is False
                            and _pointer(db) == intent.portal_pointer
                            and (state.account_id,state.publisher_id,state.group_id,state.revision,state.role)
                                == (scope.account_id,scope.publisher_id,scope.group_id,scope.revision,scope.role))
                    return scope
                finally:
                    db.rollback()
            recheck()
            journal = normal_ib_journal(scope,recheck=recheck,deadline=deadline)
            return journal.fence_fictional_ib_admission(intent,recheck=recheck)

        return self._invoke(on_owner)

    def observe_staged_group_drain(self, account_id, *, query, card_registry, deadline):
        """Inspect both journals under current old authority. Never consumed as clearance."""
        from dataclasses import replace
        from .haos_card_journal import staged_group_card_obligations
        from .haos_ib_anchor import normal_ib_journal

        observed = self.observe_staged_group_intent(account_id,query=query,deadline=deadline)
        scope = observed.scope

        def recheck():
            require(monotonic() < deadline)
            # Close over the role-local old account version, never target grants.
            return scope

        # Lock-backed reads cannot safely rendezvous with the account broker
        # from inside the journal locks. Reobserve the exact paired authority
        # after both reads and before returning any preliminary result.
        require(monotonic() < deadline)
        ib = normal_ib_journal(scope,recheck=recheck,deadline=deadline)
        directory_pointer, ib_pending = ib.staged_group_ib_obligations(scope,recheck=recheck)
        card_mark, cards = staged_group_card_obligations(card_registry,
            binding=replace(scope.binding,contract_version="2.0.0"),scope=scope,recheck=recheck)
        require(self.observe_staged_group_intent(account_id,query=query,deadline=deadline) == observed)
        return {"status":"observation_only", "directory_pointer":directory_pointer,
                "card_revision":card_mark["state"]["revision"],"card_digest":card_mark["db_sha256"],
                "ib_pending":ib_pending or cards["card_ib_pending"],"cards_pending":cards["cards_pending"]}

    def _read_current_transfer_directory(self,intent,*,deadline):
        """Read the independent pilot-IB fence under this precise V1 owner."""
        from .haos_ib_anchor import normal_ib_journal
        from .haos_peer_transport import VerifiedGroupIntent

        require(type(intent) is VerifiedGroupIntent and monotonic()<deadline)
        def read():
            def current():
                require(_pointer(self._login._db)==intent.portal_pointer and monotonic()<deadline)
                return intent.scope
            return normal_ib_journal(intent.scope,recheck=current,deadline=deadline).staged_group_ib_obligations(
                intent.scope,recheck=current,intent=intent)

        return self._invoke(read)

    def observe_fenced_group_drain(self, account_id, *, query, card_reader, deadline):
        """Both role-local fences and markers, not remote settlement or activation."""
        from .haos_ib_anchor import normal_ib_journal
        from .haos_reviewed_browser_read import _ReviewedBrowserRead

        require(type(card_reader) is _ReviewedBrowserRead)
        intent = self.observe_staged_group_intent(account_id,query=query,deadline=deadline)
        scope = intent.scope

        def read_directory():
            # Do not submit another account executor task under a directory
            # slot lock. The current owner thread checks its own pointer.
            def account_recheck():
                require(monotonic() < deadline and _pointer(self._login._db) == intent.portal_pointer)
                return scope

            directory = normal_ib_journal(scope,recheck=account_recheck,deadline=deadline)
            return directory.staged_group_ib_obligations(scope,recheck=account_recheck,intent=intent)

        ib = self._invoke(read_directory)
        card_mark, cards = card_reader.read_fenced_group_card_obligations(intent)
        require(self._invoke(read_directory) == ib
                and self.observe_staged_group_intent(account_id,query=query,deadline=deadline) == intent)
        from .haos_peer_transport import WitnessedGroupDrain
        from .haos_version_gate import VersionPointer
        from scripts.ltm2_fictional_pair_marker import _pointer as card_pointer
        return WitnessedGroupDrain(intent,ib[0],VersionPointer("portal",**card_pointer("portal",card_mark)),
            ib[1] or cards["card_ib_pending"],cards["cards_pending"])

    def offer_fenced_group_drain(self, account_id, *, query, card_reader, deadline):
        """Offer one private paired report; receipt is not a group change."""
        report = self.observe_fenced_group_drain(account_id,query=query,card_reader=card_reader,deadline=deadline)
        accepted = self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),
            portal_pointer=report.intent.portal_pointer,drain_observation=report)
        require(accepted == report.intent and monotonic() < deadline)
        return report

    def _schedule_post_retirement(self,wake,current,desktop,deadline,*,stage):
        """One exact phase on the separately brokered, retired old generation."""
        from .haos_account_version import (CommittedGroupRecoveryHandoff,adopt_verified_group_retirement,stage_verified_group_target,
                                           transfer_recovery_invitation,accept_pending_target_remap,read_committed_group_side_plan)
        from .haos_peer_transport import GroupRetirementQuery,ReviewedGroupWake,VerifiedGroupRetirement
        from .haos_version_gate import VersionPointer

        require(type(wake) is ReviewedGroupWake and stage in ("adopt_retirement","prepare_target","issue_handoff","issue_mail_handoff","key_offer","key_ack","side_plan")
                and self._login._transfer_browser is True and self._scope_broker is not None
                and not self._closed and self.pointer()==current and monotonic()<deadline
                and type(desktop) is VersionPointer and desktop.role=="desktop"
                and (stage!="issue_handoff" or callable(self._transfer_handoff_sink))
                and (stage!="issue_mail_handoff" or self._transfer_mail_handoff is True))
        wake.body()
        query=GroupRetirementQuery(wake.query,with_reviewed_target=stage!="adopt_retirement",with_pending_remap=stage in ("key_ack","side_plan"))

        def apply():
            proof=self._scope_broker.request(wake.account,timeout=min(3,deadline-monotonic()),
                                             portal_pointer=current,retirement=query)
            require(type(proof) is VerifiedGroupRetirement and proof.query==wake.query
                    and proof.portal_pointer==current and proof.scope.account_id==wake.account
                    and proof.scope.desktop_pointer==desktop and proof.scope.enabled is False
                    and proof.retired_at_desktop_revision>=wake.intent_revision and self.pointer()==current)
            kwargs=dict(witnessed=proof,read_desktop=lambda:desktop,deadline=deadline,_owned_db=self._login._db)
            if stage=="adopt_retirement":
                return self._invoke(adopt_verified_group_retirement,self._login._account_store,self._login._gate,**kwargs)
            if stage=="prepare_target":
                return self._invoke(stage_verified_group_target,self._login._account_store,self._login._gate,**kwargs)
            if stage=="key_offer":
                with self._wake_lock:
                    require(self._wake_offer is not None and self._wake_offer.retirement==proof)
                return {"status":"reviewed_staged_key_transferred"}
            if stage=="key_ack":
                return self._invoke(accept_pending_target_remap,self._login._account_store,self._login._gate,**kwargs)
            if stage=="side_plan":
                return self._invoke(read_committed_group_side_plan,self._login._account_store,self._login._gate,**kwargs)
            handoff=self._invoke(transfer_recovery_invitation,self._login._account_store,self._login._gate,
                                 _include_expiry=True,_replace_expired_unused=(stage=="issue_mail_handoff"),**kwargs)
            require(type(handoff) is CommittedGroupRecoveryHandoff and monotonic()<deadline)
            if stage=="issue_mail_handoff":
                return handoff
            self._transfer_handoff_sink(wake.account,handoff.code)
            return {"status":"reviewed_transfer_handoff_issued"}

        with self._wake_lock:
            require(not self._closed and (self._wake_job is None or self._wake_job.done()))
            self._wake_scope=(wake,current,stage)
            self._wake_offer=None
            self._wake_job=self._wake_owner.submit(apply)
            work=self._wake_job
        self._scope_broker.await_group_retirement(wake.account,query,current,deadline=deadline)
        return work

    def _staged_provider_for_task(self,task,current):
        with self._wake_lock:
            if self._wake_scope is None or self._wake_scope[1:]!=(current,"key_offer"):
                return None
            wake=self._wake_scope[0]
            from .haos_peer_transport import GroupRetirementQuery
            require(type(task) is tuple and len(task)==3
                    and (task[0],task[2])==(wake.account,GroupRetirementQuery(wake.query,with_reviewed_target=True)))
            return self._read_exact_staged_key_offer

    def _read_exact_staged_key_offer(self,proof,deadline):
        """Called on the original paired scope stream only after its checked reply."""
        from .haos_account_version import read_staged_target_credential
        from .haos_peer_transport import VerifiedGroupRetirement

        with self._wake_lock:
            require(type(proof) is VerifiedGroupRetirement and self._wake_scope is not None
                    and self._wake_scope[1:]==(proof.portal_pointer,"key_offer"))
            wake=self._wake_scope[0]
            require((proof.scope.account_id,proof.query)==(wake.account,wake.query)
                    and proof.scope.enabled is False and proof.retired_at_desktop_revision>=wake.intent_revision)
        require(monotonic()<deadline and self.pointer()==proof.portal_pointer)
        staged=self._invoke(read_staged_target_credential,self._login._account_store,self._login._gate,
            witnessed=proof,read_desktop=lambda:proof.scope.desktop_pointer,deadline=deadline,_owned_db=self._login._db)
        with self._wake_lock:
            require(self._wake_scope[1:]==(proof.portal_pointer,"key_offer") and self._wake_offer is None)
            self._wake_offer=staged
        return staged

    def _post_retirement_receipt(self,task,current,deadline):
        from .haos_account_version import CommittedGroupRecoveryHandoff
        from .haos_browser_login import _account_start_link
        from .haos_peer_transport import GroupRetirementQuery, _GROUP_POST_STATUS, _reviewed_group_mail_handoff
        from time import time

        with self._wake_lock:
            require(self._wake_scope is not None and self._wake_scope[1]==current
                    and type(self._wake_scope[2]) is str and type(task) is tuple and len(task)==3)
            wake,_,stage=self._wake_scope
            expected=GroupRetirementQuery(wake.query,with_reviewed_target=stage!="adopt_retirement",with_pending_remap=stage=="key_ack")
            require((task[0],task[2])==(wake.account,expected))
            work=self._wake_job
        require(monotonic()<deadline)
        receipt=work.result(timeout=max(0,deadline-monotonic()))
        expected_status=_GROUP_POST_STATUS[stage]
        if stage=="issue_mail_handoff":
            require(self._transfer_mail_handoff is True and type(receipt) is CommittedGroupRecoveryHandoff)
        else:
            require(type(receipt) is dict and receipt=={"status":expected_status})
        after=self.pointer()
        if stage=="key_offer":
            require(after==current)
        elif stage=="key_ack":
            require(after==current or after.revision==current.revision+1)
        else:
            require(after.revision==current.revision+1)
        result={"status":expected_status,"portal":after.request_value()}
        if stage=="issue_mail_handoff":
            # Claim the secret once before handing it to the authorized peer's
            # original scope stream, even if the network subsequently fails.
            with self._wake_lock:
                require(self._wake_job is work and self._wake_scope==(wake,current,stage))
                self._wake_job=None
                self._wake_scope=None
            require(monotonic()<deadline and self.pointer()==after)
            frame={"move":wake.body(),"link":_account_start_link(self,wake.account),
                   "code":receipt.code,"expires_at":receipt.expires_at}
            _reviewed_group_mail_handoff(frame,wake=wake,now=time())
            result["private_handoff"]=frame
        return result

    def adopt_staged_group_retirement(self, account_id, *, query, deadline):
        """Private owner worker; does not create credentials or grant target access."""
        from .access_policy import uuid
        from .haos_deployment import isolated_owned_login_image
        from .haos_account_version import adopt_verified_group_retirement
        from .haos_peer_transport import GroupIntentQuery,GroupRetirementQuery,VerifiedGroupRetirement

        require(not self._closed and not self._login._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and type(query) is GroupIntentQuery and query.checked()==query
                and uuid(account_id)==account_id and monotonic()<deadline)
        current=self.pointer()
        proof=self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),
                                        portal_pointer=current,retirement=GroupRetirementQuery(query))
        require(type(proof) is VerifiedGroupRetirement and proof.query==query and proof.scope.account_id==account_id
                and proof.portal_pointer==current and self.pointer()==current)
        return self._invoke(adopt_verified_group_retirement,self._login._account_store,self._login._gate,
            witnessed=proof,read_desktop=lambda:proof.scope.desktop_pointer,deadline=deadline,_owned_db=self._login._db)

    def prepare_reviewed_group_target(self, account_id, *, query, deadline):
        """Private opt-in worker, no browser route or recovery secret distribution."""
        from .access_policy import uuid
        from .haos_deployment import isolated_owned_login_image
        from .haos_account_version import stage_verified_group_target
        from .haos_peer_transport import GroupIntentQuery,GroupRetirementQuery,VerifiedGroupRetirement

        require(not self._closed and not self._login._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and type(query) is GroupIntentQuery and query.checked()==query
                and uuid(account_id)==account_id and monotonic()<deadline)
        current=self.pointer()
        proof=self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),portal_pointer=current,
                                         retirement=GroupRetirementQuery(query,with_reviewed_target=True))
        require(type(proof) is VerifiedGroupRetirement and proof.query==query and proof.scope.account_id==account_id
                and proof.portal_pointer==current and self.pointer()==current)
        return self._invoke(stage_verified_group_target,self._login._account_store,self._login._gate,
            witnessed=proof,read_desktop=lambda:proof.scope.desktop_pointer,deadline=deadline,_owned_db=self._login._db)

    def _reviewed_transfer_recovery(self, account_id, *, query, deadline, redemption=None, registration=None,
                                    deliver=None):
        """Own the exact reviewed transfer's one-use handoff and staged enrollment.

        The handoff sink is a trusted caller, never part of a browser response.
        Redeem and registration accept only already verified B62 material.
        No ordinary B11 session is created by this worker.
        """
        from .access_policy import uuid
        from .content_transport import VerifiedEnvelope
        from .haos_deployment import isolated_owned_login_image
        from .haos_account_version import transfer_recovery_invitation, complete_staged_transfer_registration
        from .haos_peer_transport import GroupIntentQuery, GroupRetirementQuery, VerifiedGroupRetirement
        from .session_security import Context

        require(not self._closed and not self._login._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and type(query) is GroupIntentQuery and query.checked()==query
                and uuid(account_id)==account_id and monotonic()<deadline)
        require(sum(x is not None for x in (redemption,registration,deliver))==1
                and (deliver is None or callable(deliver))
                and (redemption is None or (type(redemption) is tuple and len(redemption)==2
                     and type(redemption[0]) is Context and type(redemption[1]) is VerifiedEnvelope))
                and (registration is None or type(registration) is VerifiedEnvelope))
        current=self.pointer()
        proof=self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),
            portal_pointer=current,retirement=GroupRetirementQuery(query,with_reviewed_target=True))
        require(type(proof) is VerifiedGroupRetirement and proof.query==query and proof.scope.account_id==account_id
                and proof.portal_pointer==current and self.pointer()==current)
        kwargs=dict(witnessed=proof,read_desktop=lambda:proof.scope.desktop_pointer,deadline=deadline,
                    _owned_db=self._login._db)
        if registration is not None:
            return self._invoke(complete_staged_transfer_registration,self._login._account_store,
                                self._login._gate,evidence=registration,**kwargs)
        result=self._invoke(transfer_recovery_invitation,self._login._account_store,self._login._gate,
                            redemption=redemption,**kwargs)
        if deliver is None:
            return result
        # No automatic resend/reissue if this sink fails after the journal commit.
        require(monotonic()<deadline and type(result) is str)
        deliver(result)
        return {"status":"reviewed_transfer_handoff_issued"}

    def _publish_reviewed_transfer(self,account_id,*,query,deadline,plan,active_receipts,read_active):
        """Cross the final V1+B12 boundary only on a current paired target scope."""
        from .haos_account_version import publish_reviewed_transfer_credential
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import CommittedGroupRemap,VerifiedDesktopScope
        from .haos_version_gate import VersionPointer

        require(not self._closed and not self._login._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and type(plan) is CommittedGroupRemap
                and plan.retired.query==query and plan.retired.scope.account_id==account_id
                and monotonic()<deadline)
        before=self.pointer()
        require(before==plan.retired.portal_pointer and type(before) is VersionPointer)
        target=self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),portal_pointer=before)
        require(type(target) is VerifiedDesktopScope and target.enabled is True and self.pointer()==before)
        # Witness verification during the write binds the exact Desktop
        # pointer returned by this fresh paired request, not browser data.
        return self._invoke(publish_reviewed_transfer_credential,self._login._account_store,self._login._gate,
            plan=plan,target_scope=target,active_receipts=active_receipts,read_active=read_active,
            read_desktop=lambda:target.desktop_pointer,deadline=deadline,_owned_db=self._login._db)

    def pending_group_remap(self, account_id, *, query, deadline, phase):
        """Private worker for account-journal agreement only. Never activates."""
        from .access_policy import uuid
        from .haos_deployment import isolated_owned_login_image
        from .haos_account_version import accept_pending_target_remap,read_staged_target_credential
        from .haos_peer_transport import GroupIntentQuery,GroupRetirementQuery,VerifiedGroupRetirement

        require(not self._closed and not self._login._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and type(query) is GroupIntentQuery and query.checked()==query
                and uuid(account_id)==account_id and monotonic()<deadline and phase in ("offer","acknowledge"))
        current=self.pointer()
        proof=self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),portal_pointer=current,
            retirement=GroupRetirementQuery(query,with_reviewed_target=True,with_pending_remap=phase=="acknowledge"))
        require(type(proof) is VerifiedGroupRetirement and proof.query==query and proof.scope.account_id==account_id
                and proof.portal_pointer==current and self.pointer()==current)
        operation=read_staged_target_credential if phase=="offer" else accept_pending_target_remap
        result=self._invoke(operation,self._login._account_store,self._login._gate,witnessed=proof,
            read_desktop=lambda:proof.scope.desktop_pointer,deadline=deadline,_owned_db=self._login._db)
        if phase=="offer":
            receipt=self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),
                                              portal_pointer=current,staged_credential=result)
            require(receipt==proof)
            return {"status":"staged_credential_reported"}
        return result

    def admin_last_sign_in(self, scope, version):
        """One current, peer-requested account generation; never a browser route."""
        from .access_policy import emergency_stopped
        from .account_administration import AccountAdministration
        from .haos_account_version import read_current_sign_in

        def read():
            db = self._login._db
            require(self._scope_broker is not None and not self._login._fictional_session
                    and not db.in_transaction)
            db.execute("BEGIN")
            try:
                require(_pointer(db) == version)
                state = AccountAdministration(db).state(scope["account_id"])
                if (state is None or not state.enabled or state.local_deny or emergency_stopped(db)
                        or (state.publisher_id,state.group_id,state.revision,state.role) != (
                            scope["publisher_id"],scope["group_id"],scope["revision"],scope.get("role","publisher"))):
                    return None
                return read_current_sign_in(db,state.account_id,state.revision)
            finally:
                db.rollback()
        return self._invoke(read)

    def exchange(self, origin, token, body, *, peer=None):
        try:
            return self._invoke(self._login.exchange, origin, token, body, peer=peer)
        except PermissionError:
            return Reply(503, "UNAVAILABLE")

    def receive(self, enrollment, desktop_pointer, recheck, deadline):
        require(self._receiver is not None and monotonic() < deadline)
        return self._invoke(self._receiver, enrollment, desktop_pointer, recheck, deadline)

    def receive_device_enrollment(self,enrollment,desktop_pointer,recheck,deadline):
        """Use the same owned writer as all HAOS account decisions."""
        from .haos_first_publisher import issue_guarded_device_enrollment
        from .haos_version_gate import VersionPointer

        require(self._login._device_invitation_browser is True
                and not self._login._fictional_session and self._login._reviewed_card_lease is not None
                and type(desktop_pointer) is VersionPointer and desktop_pointer.role=="desktop"
                and callable(recheck) and monotonic()<deadline)
        return self._invoke(issue_guarded_device_enrollment,self._login._account_store,self._login._gate,
                            enrollment,read_desktop=lambda:desktop_pointer,
                            verify_enrollment=lambda value:value==enrollment and recheck() is True,
                            deadline=deadline,_owned_db=self._login._db)

    def _device_invitation_link(self,invitation):
        from .haos_browser_login import device_invitation_start_link

        return self._invoke(device_invitation_start_link,self._login,invitation)

    def _close(self, stack):
        self._wake_owner.shutdown(wait=True,cancel_futures=True)
        with self._slot:
            self._closed = True
            self._executor.submit(stack.close).result()


@contextmanager
def open_haos_account_runtime(store, gate, *, read_desktop, verify_desktop_decision,
                              freshness_for,on_committed=None,clock=None,scope_broker=None,fictional_session=False,
                              issuance_scope_only=False,_card_lease=None,_card_actions=False,reviewed_read_lease=None,
                              open_directory=None, reviewed_ib_providers=None, directory_statistics=False,_reviewed_transfer_browser=False,_transfer_handoff_sink=None,
                              _transfer_mail_handoff=False,_reviewed_device_invitation_browser=False):
    """Keep TEMP sessions and durable account writes on the same owned connection.

    Missing authority is not replaced with the enrollment message, the TLS
    connection, or cached credentials. The caller supplies the approved live
    Desktop providers and exclusively owns the publication of local invitations.
    """
    require(callable(on_committed) or (on_committed is None and scope_broker is not None))
    require(_transfer_handoff_sink is None or (_reviewed_transfer_browser is True and callable(_transfer_handoff_sink)))
    require(type(_transfer_mail_handoff) is bool and (not _transfer_mail_handoff
            or (_reviewed_transfer_browser is True and _transfer_handoff_sink is None)))
    stack = ExitStack()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="ltm-haos-accounts") as executor:
        def start():
            login, _ = stack.enter_context(open_haos_login(store, gate=gate, read_desktop=read_desktop,
                verify_desktop_decision=verify_desktop_decision,freshness_for=freshness_for,clock=clock,
                scope_broker=scope_broker,fictional_session=fictional_session,_card_lease=_card_lease,
                _card_actions=_card_actions,reviewed_read_lease=reviewed_read_lease,
                _reviewed_transfer_browser=_reviewed_transfer_browser,
                _reviewed_device_invitation_browser=_reviewed_device_invitation_browser))
            require(type(directory_statistics) is bool and (not directory_statistics or open_directory is None))
            if open_directory is not None:
                login._bind_directory_views(open_directory=open_directory)
            elif directory_statistics:
                login._bind_directory_statistics()
            if reviewed_ib_providers is not None:
                require(type(reviewed_ib_providers) is tuple and len(reviewed_ib_providers) == 2)
                login._bind_reviewed_ib_display(read_current_projection=reviewed_ib_providers[0],
                                                 read_guarded_ib=reviewed_ib_providers[1])
            receiver = None if on_committed is None else guarded_publisher_receiver(
                store,gate,freshness_for=freshness_for,on_committed=on_committed,clock=clock,_owned_db=login._db,
                issuance_scope_only=issuance_scope_only, _allow_fictional_staff=reviewed_read_lease is not None)
            owner=HAOSAccountRuntime(executor,login,receiver,scope_broker)
            owner._transfer_handoff_sink=_transfer_handoff_sink
            owner._transfer_mail_handoff=_transfer_mail_handoff
            return owner

        runtime = None
        try:
            runtime = executor.submit(start).result()
            yield runtime
        finally:
            if runtime is None:
                executor.submit(stack.close).result()
            else:
                runtime._close(stack)


@contextmanager
def serve_owned_peer_transport(runtime, *, scope_broker=None, origin_policy_control=None,
                               device_invitations=None):
    """Mount only the one owned account worker, not a standalone writer."""
    from .haos_peer_transport import portal_transport_service

    require(type(runtime) is HAOSAccountRuntime and
            (device_invitations is None or type(device_invitations) is bool))
    if device_invitations is None:
        device_invitations = runtime._login._device_invitation_browser
    if scope_broker is None:
        scope_broker = runtime._scope_broker
    if scope_broker is not None:
        from .haos_access_scope_broker import HAOSAccessScopeBroker

        require(type(scope_broker) is HAOSAccessScopeBroker)
    # Validate that the worker is live before opening the bound peer port.
    runtime.pointer()
    enrollment = runtime.receive if runtime._receiver is not None else None
    from .haos_deployment import isolated_owned_login_image
    from .haos_offer_expand import record_catalog_review_from_paired_admin

    catalog_owner = None
    if not isolated_owned_login_image() and not runtime._login._fictional_session:
        catalog_owner = lambda body,recheck,current,deadline: record_catalog_review_from_paired_admin(
            runtime,body=body,recheck=recheck,account_pointer=current,deadline=deadline)
    require(device_invitations is runtime._login._device_invitation_browser)
    require(not device_invitations or (scope_broker is not None and not isolated_owned_login_image()
            and not runtime._login._fictional_session and runtime._login._reviewed_card_lease is not None))
    with portal_transport_service(enrollment_rechecked=enrollment,account_pointer=runtime.pointer,
            device_enrollment_rechecked=runtime.receive_device_enrollment if device_invitations else None,
            device_enrollment_handoff=runtime._device_invitation_link if device_invitations else None,
            enrollment_handoff=runtime._invitation_handoff,origin_policy_control=origin_policy_control,
            catalog_owner_control=catalog_owner,
            account_scope_requested=scope_broker.claim if scope_broker is not None else None,
            account_scope_pointer=scope_broker.claimed_pointer if scope_broker is not None else None,
            account_activity=runtime.admin_last_sign_in if scope_broker is not None else None,
            group_intent_wake=runtime._schedule_group_intent_wake if runtime._login._transfer_browser else None,
            group_ib_fence=runtime._schedule_group_ib_fence if runtime._login._transfer_browser else None,
            group_ib_fence_receipt=runtime._group_ib_fence_receipt if runtime._login._transfer_browser else None,
            post_retirement=runtime._schedule_post_retirement if runtime._login._transfer_browser else None,
            post_retirement_receipt=runtime._post_retirement_receipt if runtime._login._transfer_browser else None,
            staged_key_offer=runtime._staged_provider_for_task if runtime._login._transfer_browser else None):
        yield


@contextmanager
def open_existing_haos_beta_login(*, fictional_session=False, _isolated_sink=None,
                                  _isolated_card_lease=None, _isolated_card_actions=False, _normal_sink=None,
                                  _reviewed_transfer_browser=False,_transfer_handoff_sink=None,
                                  _transfer_mail_handoff=False,_reviewed_device_invitation_browser=False,
                                  _normal_device_invitations=False):
    """Own the paired store for existing accounts without an invitation publisher.

    A staged operator or rehearsal can supply its private origin separately.
    The live peer provides all membership and redemption checks. Do not seed,
    initialize, or reset storage at startup or discard newly issued codes.
    """
    from .haos_access_scope_broker import HAOSAccessScopeBroker
    from .haos_account_store import HAOSAccountStore
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .haos_version_gate import HAOSVersionGate

    if _normal_sink is not None:
        from .haos_deployment import isolated_owned_login_image

        require(callable(_normal_sink) and fictional_session is False and not isolated_owned_login_image()
                and _isolated_sink is None and _isolated_card_lease is None and not _isolated_card_actions)
    sink = _normal_sink if _normal_sink is not None else _isolated_sink
    require(type(_isolated_card_actions) is bool and (not _isolated_card_actions or _isolated_card_lease is not None))
    if _isolated_sink is not None or _isolated_card_lease is not None:
        from .haos_deployment import isolated_owned_login_image

        require(fictional_session is True and isolated_owned_login_image()
                and (_isolated_sink is None or callable(_isolated_sink)))
    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    store = HAOSAccountStore(peers)
    gate = HAOSVersionGate.load(store.folder.parent,role="portal")
    broker = HAOSAccessScopeBroker()
    from .haos_card_startup import _card_marker_configured
    from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease

    try:
        use_cards = not fictional_session and _card_marker_configured(store.folder.parent,"portal")
    except (OSError,ValueError,TypeError):
        use_cards = False  # A card configuration error must not break account login.
    reviewed_read_lease = HAOSReviewedBrowserLease() if use_cards else None
    # A missing card configuration must not break established sign-in. Only
    # the normal paired owner can mount the extra-device flow automatically.
    require(type(_normal_device_invitations) is bool
            and (not _normal_device_invitations or _normal_sink is not None))
    allow_device_invitation = (_reviewed_device_invitation_browser if not _normal_device_invitations
                               else reviewed_read_lease is not None)

    from .beta_data_version import BetaDataVersion
    try:
        use_statistics = (use_cards and _normal_sink is not None
                          and (store.folder.parent/"directory-journal"/"inbox.sqlite3").is_file()
                          and BetaDataVersion.from_haos_file(store.folder.parent,role="portal",
                                                            channel="directory") is not None)
    except (OSError,ValueError,TypeError):
        use_statistics = False  # A separate directory fault must not interrupt normal sign-in.


    def unavailable(*_):
        raise PermissionError("The live paired account check is required")

    try:
        with open_haos_account_runtime(store,gate,read_desktop=unavailable,
                verify_desktop_decision=unavailable,freshness_for=unavailable,
                scope_broker=broker,fictional_session=fictional_session,on_committed=sink,
                issuance_scope_only=sink is not None,_card_lease=_isolated_card_lease,
                _card_actions=_isolated_card_actions,reviewed_read_lease=reviewed_read_lease,
                directory_statistics=use_statistics,_reviewed_transfer_browser=_reviewed_transfer_browser,
                _transfer_handoff_sink=_transfer_handoff_sink,_transfer_mail_handoff=_transfer_mail_handoff,
                _reviewed_device_invitation_browser=allow_device_invitation) as runtime:
            yield runtime
    finally:
        broker.close()
