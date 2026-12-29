"""Private HAOS beta B12 composition. Does not launch a server or expose cards."""
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from .access_policy import AccessDenied, Freshness, require, uuid
from .account_administration import AccountAdministration
from .content_transport import DEVICE_AUTH, ContentTransport, Reply, Route
from .haos_account_version import _pointer, record_committed_sign_in
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .haos_account_store import APPLICATION_ID, SCHEMA_VERSION, HAOSAccountStore
from .haos_deployment import BETA_ORIGIN
from .haos_publisher_invitation import HAOSPublisherInvitations
from .invitations import (DEVICE_INVITATION, Decision, DeviceInvitations, _token_digest,
                          lookup_device_invitation)
from .passkey_auth import PasskeyAuth
from .session_security import CommitBounds
from .storage import _slot_owned

BETA_RP = urlsplit(BETA_ORIGIN).hostname
# A04 §6: explicit synthetic test parameter, not a deployment default.
_FICTIONAL_SESSION_CEILING = timedelta(hours=24)
# A parked browser context carries no Desktop authority. It is rechecked over
# the private peer connection for every operation and never survives restart.
_HAOS_BROWSER_CONTEXT_CEILING = timedelta(minutes=10)
_OWNED_CARD_READS = frozenset(("cards.available","cards.mine","cards.detail"))
_OWNED_CARD_ACTIONS = frozenset(("cards.claim","loans.return"))
_OWN_PASSKEYS = frozenset(("passkeys.mine","passkeys.rename","passkeys.remove"))
_TRANSFER_PREAUTH = frozenset(("auth.transfer.redeem","auth.transfer.register"))


class _PublisherAuthority(AccountAdministration):
    def __init__(self, db, *, freshness_for, fictional_staff=False):
        super().__init__(db, freshness_for=freshness_for)
        from .access_policy import GROUP_ROLES

        self._roles = (GROUP_ROLES | {"publisher"}) if fictional_staff else {"publisher"}

    def authorization(self, account_id):
        current = super().authorization(account_id)
        return current if current is not None and current.role in self._roles else None


class _HAOSLoginTransport(ContentTransport):
    def __init__(self, account_store, db, authority, *, keys, invitations, clock, allow_reviewed_invitation_reset=False):
        self._account_store = account_store
        auth = PasskeyAuth(db, origin=BETA_ORIGIN, rp_id=BETA_RP,
                           verify_grant=invitations.verify_grant, clock=clock,
                           allow_reviewed_invitation_reset=allow_reviewed_invitation_reset)
        self._passkeys=auth
        super().__init__(db, authority, origin=BETA_ORIGIN, keys=keys, clock=clock,
                         verify_passkey=auth.complete, verify_recovery=auth.recover,
                         challenge=auth.options, auth_rate=auth.charge,
                         auth_finalize=auth.finalize, auth_revoke=auth.revoke_locked)

    def _storage_profile_allowed(self, db):
        return (_slot_owned(self._account_store.folder)
                and db.execute("PRAGMA database_list").fetchone()[2] == str(self._account_store.path)
                and db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                and db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)


class _VersionedLogin(_HAOSLoginTransport):
    """Keep the original B62 transaction. Never publish its cookie before finish."""

    def bind_version(self,gate,read_desktop,scope_broker=None,*,fictional_session=False):
        require(type(gate) is HAOSVersionGate and callable(read_desktop))
        gate.require_role("portal")
        self._gate, self._read_desktop = gate, read_desktop
        self._exchange_lock = Lock()
        self._blocked = False
        require(type(fictional_session) is bool and (not fictional_session or scope_broker is not None))
        self._scope_broker = scope_broker
        self._fictional_session = fictional_session
        self._live_scope = None
        self._transfer_browser = False
        self._device_invitation_browser = False
        self._transfer_pointer = None
        self._owned_card_lease = None
        self._owned_card_view = None
        self._reviewed_card_lease = None
        self._reviewed_card_reader = None
        self._reviewed_ib_display = None
        self._directory_views = None
        self._directory_statistics = None
        self._normal_proposals = None
        self._normal_fictional_ib = None

    def _bind_reviewed_card_reads(self, lease):
        from .haos_deployment import isolated_owned_login_image
        from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease
        from .haos_reviewed_browser_read import _OPERATIONS
        from .card_delivery import ProtectedCardDelivery

        require(not self._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and self._reviewed_card_lease is None
                and not self._routes and type(lease) is HAOSReviewedBrowserLease)
        self._reviewed_card_lease = lease

        def route(operation):
            def validate(raw):
                if operation in ("cards.available","cards.mine"):
                    return raw == b"{}"
                ProtectedCardDelivery._body(raw)
                return True

            def read(policy,session,evidence):
                require(self._reviewed_card_reader is not None)
                return self._reviewed_card_reader.browser_read(session,evidence)

            return Route(validate,read,read)

        self._routes.update({operation:route(operation) for operation in _OPERATIONS})
        from .haos_reviewed_browser_intent import ReviewedHAOSIntentAdmission

        self._paired_beta_intent = ReviewedHAOSIntentAdmission(self)
        self._routes.update(self._paired_beta_intent.routes())

    def _bind_directory_statistics(self):
        from .haos_congregation_views import HAOSDirectoryStoredViews

        require(self._directory_statistics is None)
        statistics = HAOSDirectoryStoredViews(self)
        require(not self._routes.keys() & statistics.routes.keys())
        self._directory_statistics = statistics
        self._routes.update(statistics.routes)
        from .haos_publisher_proposals import HAOSNormalProposalRoutes
        proposals = HAOSNormalProposalRoutes(self)
        require(not self._routes.keys() & proposals.routes.keys())
        self._normal_proposals = proposals
        self._routes.update(proposals.routes)
        from .haos_ib_anchor import HAOSFictionalIBRoutes
        fictional_ib = HAOSFictionalIBRoutes(self)
        require(not self._routes.keys() & fictional_ib.routes.keys())
        self._normal_fictional_ib = fictional_ib
        self._routes.update(fictional_ib.routes)

    def _bind_directory_views(self, *, open_directory):
        from .haos_congregation_views import HAOSDirectoryViews

        require(self._directory_views is None)
        views = HAOSDirectoryViews(self,open_directory=open_directory)
        require(not self._routes.keys() & views.routes.keys())
        self._directory_views = views
        self._routes.update(views.routes)

    def _bind_reviewed_ib_display(self, *, read_current_projection, read_guarded_ib):
        from .haos_reviewed_ib import ReviewedIBDisplay

        require(self._reviewed_ib_display is None and "ib.entries" not in self._routes)
        display = ReviewedIBDisplay(self,read_current_projection=read_current_projection,
                                    read_guarded_ib=read_guarded_ib)
        self._reviewed_ib_display = display
        self._routes["ib.entries"] = display.route

    def _uses_reviewed_reads(self, operation):
        return self._reviewed_card_lease is not None and (operation in (
            "cards.available","cards.mine","cards.detail","cards.s12","cards.claim","loans.return","loans.retain")
            or operation == "ib.entries" and self._reviewed_ib_display is not None
            or self._normal_fictional_ib is not None and operation in self._normal_fictional_ib.routes)

    def _bind_isolated_card_reads(self, lease):
        """Install the closed three-operation read whitelist, never card writes."""
        from .card_delivery import ProtectedCardDelivery
        from .haos_browser_lease import HAOSBrowserLease

        require(self._fictional_session and self._scope_broker is not None
                and self._owned_card_lease is None and not self._routes
                and type(lease) is HAOSBrowserLease)
        self._owned_card_lease = lease

        def route(name):
            def validate(raw):
                if name != "cards.detail":
                    return raw == b"{}"
                ProtectedCardDelivery._body(raw)
                return True

            def read(policy,session,evidence):
                view = self._owned_card_view
                require(view is not None)
                instance,epoch = self._b11._instance()
                return view.routes(login_instance=instance,login_epoch=epoch,include_mine=True)[name].handler(
                    policy,session,evidence)

            return Route(validate,read,read)

        self._routes.update({name:route(name) for name in _OWNED_CARD_READS})

    def _bind_isolated_card_intents(self):
        from .haos_deployment import isolated_owned_cards_image
        from .paired_beta_intent import OwnedCardIntentView, PairedBetaIntentAdmission

        require(isolated_owned_cards_image() and self._owned_card_lease is not None
                and self._fictional_session and frozenset(self._routes) == _OWNED_CARD_READS
                and not hasattr(self,"_paired_beta_intent"))
        instance,epoch = self._b11._instance()
        intent = PairedBetaIntentAdmission(OwnedCardIntentView(self),self._db,login_instance=instance,
            login_epoch=epoch,origin=BETA_ORIGIN,clock=self._checked_utc)
        intent._attach(self)
        self._routes.update(intent.routes())
        self._paired_beta_intent = intent

    def _uses_owned_card_lease(self, operation):
        return operation in _OWNED_CARD_READS or (operation in _OWNED_CARD_ACTIONS
                    and getattr(self,"_paired_beta_intent",None) is not None)

    def _pair(self):
        if self._transfer_pointer is not None:
            peer = self._transfer_pointer
        elif self._scope_broker is not None:
            decision,_,_,_ = self._require_live_scope()
            peer = decision.desktop_pointer
        else:
            peer = self._read_desktop()
        require(type(peer) is VersionPointer and peer.role == "desktop")
        return peer, _pointer(self._db)

    def _require_live_scope(self):
        require(self._live_scope is not None)
        decision,issued,utc_until,mono_until = self._live_scope
        require(monotonic() < mono_until and issued <= self._checked_utc() < utc_until)
        return self._live_scope

    def _owned_card_subject(self):
        """For the internal card adapter; never return it as a browser response."""
        from .paired_beta_read import OwnedPairedCardSubject

        current = self._require_live_scope()[0]
        require(current.enabled and current.invitation is None)
        return OwnedPairedCardSubject(current,lambda:self._require_live_scope()[0])

    def _verify_live_invitation(self, invitation):
        scope,_,_,_ = self._require_live_scope()
        return scope.invitation == invitation

    def _scope_freshness(self, state, installation, epoch):
        decision,issued,_,_ = self._require_live_scope()
        if (state.account_id,state.publisher_id,state.group_id,state.revision,state.role,
                installation,epoch,state.enabled,state.local_deny) != (
                    decision.account_id,decision.publisher_id,decision.group_id,decision.revision,
                    decision.role,decision.installation_id,decision.epoch_id,True,False):
            return None
        # B11 stores this bound on the browser context, not on the current
        # Desktop decision. Using the transport deadline here consumes an
        # invitation but expires the browser before a person can use a
        # passkey. Do not retain, renew or extend the peer proof: _open_live_scope
        # requires a new one for each operation, and its original deadline
        # still caps domain work, commit and reply publication.
        ceiling = (_FICTIONAL_SESSION_CEILING if self._fictional_session
                   else _HAOS_BROWSER_CONTEXT_CEILING)
        context_until = issued + ceiling
        if decision.invitation is not None:
            # Never outlive the exact expiry carried in the original Desktop
            # invitation. B11 also retains this bound across later steps.
            context_until = min(context_until, datetime.fromtimestamp(decision.invitation.expires, timezone.utc))
        return Freshness(installation,epoch,issued,context_until,True)

    def _select_scope_account(self, m, ctx):
        if m["operation"] == "auth.options":
            return uuid(m["payload"].get("account_id"))
        if m["operation"] == "auth.complete":
            row = self._db.execute("SELECT account_id FROM temp.b12_challenges WHERE session_id=?",
                                   (ctx.session_id,)).fetchone()
        elif m["operation"] in _OWN_PASSKEYS:
            require(ctx.kind=="authenticated" and self._allows_device_invitation())
            return uuid(ctx.account_id)
        elif m["operation"] in ("session.rotate","session.logout"):
            return uuid(ctx.account_id)
        elif (self._uses_reviewed_reads(m["operation"])
                or (self._directory_views is not None and m["operation"] in self._directory_views.routes)
                or (self._directory_statistics is not None and m["operation"] in self._directory_statistics.routes)
                or (self._normal_proposals is not None and m["operation"] in self._normal_proposals.routes)
                or (self._owned_card_lease is not None and self._uses_owned_card_lease(m["operation"]))):
            require(ctx.kind == "authenticated")
            return uuid(ctx.account_id)
        else:
            require(False)  # Account-only composition. No card or recovery route.
        require(row is not None)
        return uuid(row[0])

    def _allows_device_invitation(self):
        return self._device_invitation_browser

    def _open_live_scope(self, m, ctx, binding, request, final_checks, *, evidence=None):
        require(binding.confirmed == 1)
        self._b11._recheck(request,(ctx.kind,),ctx)
        invitation = None
        if m["operation"] == "auth.invitation.verify":
            row = self._db.execute("""SELECT account_id,publisher_id,installation_id,epoch_id,
                revision,purpose,sequence,issued,expires FROM c13_invitations
                WHERE token_hash=? AND redemption_hash IS NULL""",(_token_digest(m["payload"]),)).fetchone()
            require(row is not None)
            invitation = Decision(*row)
        elif m["operation"] in DEVICE_AUTH:
            require(self._allows_device_invitation() and not self._fictional_session and ctx.kind=="pre_auth")
            payload=self._passkeys._context(ctx,evidence,m["operation"],kinds=("pre_auth",))
            if m["operation"]==DEVICE_INVITATION:
                invitation=lookup_device_invitation(self._db,payload=payload)
            else:
                claim=self._passkeys._device_invitation_binding(ctx,evidence)
                invitation=lookup_device_invitation(self._db,binding=claim)
        account = uuid(invitation.account_id) if invitation else self._select_scope_account(m,ctx)
        require(ctx.account_id is None or account == ctx.account_id)
        issued = self._checked_utc()
        limit = min(issued+timedelta(seconds=max(0,self._deadline-monotonic())),
                    datetime.fromtimestamp(m["expires_at"],timezone.utc))
        if invitation is not None:
            limit = min(limit,datetime.fromtimestamp(invitation.expires,timezone.utc))
        require(issued < limit)
        before = _pointer(self._db)
        decision = self._scope_broker.request(account,timeout=min(4,self._deadline-monotonic()),portal_pointer=before,invitation=invitation)
        require(decision is not None and decision.enabled is True and decision.invitation == invitation
                and (decision.account_id,decision.installation_id,decision.epoch_id)
                    == (account,ctx.installation_id,ctx.epoch_id)
                and _pointer(self._db) == before)
        self._b11._recheck(request,(ctx.kind,),ctx)
        self._live_scope = (decision,issued,limit,self._deadline)

        def finish_scope():
            _,_,utc_until,mono_until = self._require_live_scope()
            return CommitBounds(utc_until=utc_until,monotonic_until=mono_until)

        final_checks.append(finish_scope)

    def _dispatch_transfer(self,m,ctx,binding,request,evidence,final_checks):
        """Verified pre-auth transfer only. Never create or rotate a B11 session."""
        from .haos_account_store import group_quarantine_table, group_recovery_ticket_table, group_registration_table
        from .haos_account_version import (_registration_context, transfer_recovery_invitation,
                                           complete_staged_transfer_registration)
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import GroupIntentQuery, GroupRetirementQuery, VerifiedGroupRetirement

        require(self._transfer_browser and not self._fictional_session and not isolated_owned_login_image()
                and self._scope_broker is not None and self._db.in_transaction and self._pending_write is None
                and ctx.kind=="pre_auth" and binding.confirmed==1
                and self._verify_client(replace(ctx,client_id=binding.client_id),evidence.operation,evidence.body,evidence)
                and group_quarantine_table(self._db) and group_recovery_ticket_table(self._db))
        self._b11._recheck(request,("pre_auth",),ctx)
        redeem=m["operation"]=="auth.transfer.redeem"
        if redeem:
            key="SELECT account_id FROM c13_invitations WHERE token_hash=? AND redemption_hash IS NULL"
            match=_token_digest(m["payload"])
        else:
            require(group_registration_table(self._db))
            key="SELECT account_id FROM haos_group_registration WHERE client_context=? AND credential_id IS NULL"
            match=_registration_context(evidence)
        rows=self._db.execute("""SELECT q.account_id,q.publisher_id,q.old_group_id,q.access_revision,
            q.target_group,r.expires FROM haos_group_quarantine q JOIN haos_group_recovery_ticket r USING(account_id)
            WHERE q.account_id IN ("""+key+") AND r.state=?",(match,"issued" if redeem else "redeemed")).fetchall()
        require(len(rows)==1)
        account,publisher,old,revision,label,expiry=rows[0]
        if not redeem:
            expiry=min(expiry,self._db.execute("SELECT expiry FROM haos_group_registration WHERE account_id=?",
                                               (account,)).fetchone()[0])
        utc_until=datetime.fromtimestamp(min(expiry,evidence.expires_at),timezone.utc)
        require(self._checked_utc()<utc_until)
        query=GroupIntentQuery(publisher,old,revision-1,label).checked()
        current=_pointer(self._db)
        proof=self._scope_broker.request(account,timeout=min(3,self._deadline-monotonic()),portal_pointer=current,
            retirement=GroupRetirementQuery(query,with_reviewed_target=True))
        require(type(proof) is VerifiedGroupRetirement and proof.query==query and proof.scope.account_id==account
                and proof.portal_pointer==current and proof.scope.enabled is False and _pointer(self._db)==current)
        self._transfer_pointer=proof.scope.desktop_pointer
        before=self._pair()
        self._gate.verify_current(self._pair,deadline=self._deadline)
        self._b11._recheck(request,("pre_auth",),ctx)
        self._journal.reserve(m)
        self._journal.bootstrap(m)
        kwargs=dict(witnessed=proof,read_desktop=lambda:proof.scope.desktop_pointer,
                    deadline=self._deadline,clock=self._checked_utc,_browser_db=self._db)
        # Retype only after B62 verified the exact wire operation, binding,
        # canonical body and original request IDs. The closed C13/B12 core
        # uses its own existing operation labels internally.
        semantic=replace(evidence,operation="auth.invitation.verify" if redeem else "auth.complete")
        if redeem:
            _,result=transfer_recovery_invitation(self._account_store,self._gate,redemption=(ctx,semantic),**kwargs)
        else:
            result=complete_staged_transfer_registration(self._account_store,self._gate,evidence=semantic,**kwargs)
        require(_pointer(self._db)!=current)
        self._blocked=True
        ticket=self._gate.begin_write(before,deadline=self._deadline)
        self._db.execute("UPDATE haos_account_version SET revision=revision+1 WHERE singleton=1")
        after=self._pair()
        require(after[0]==before[0] and after[1].revision==current.revision+1)
        self._pending_write=ticket,after
        final_checks.append(lambda:CommitBounds(utc_until=utc_until,monotonic_until=self._deadline))
        return result,None

    def _dispatch(self, m, ctx, binding, request, evidence, now, final_checks):
        if m["operation"] in _TRANSFER_PREAUTH:
            return self._dispatch_transfer(m,ctx,binding,request,evidence,final_checks)
        args = (ctx,binding,request,evidence,now,final_checks)
        if m["operation"] == "bootstrap.confirm" or (m["operation"] == "session.logout"
                and (self._scope_broker is None or ctx.kind != "authenticated")):
            return super()._dispatch(m, *args)
        require(self._db.in_transaction and self._pending_write is None)
        if m["operation"] in DEVICE_AUTH | _OWN_PASSKEYS:
            require(self._allows_device_invitation() and self._scope_broker is not None and not self._fictional_session)
        if self._scope_broker is not None:
            self._open_live_scope(m,ctx,binding,request,final_checks,evidence=evidence)
        before = self._pair()
        self._gate.verify_current(self._pair, deadline=self._deadline)
        require(before == self._pair())
        if self._uses_reviewed_reads(m["operation"]):
            require(ctx.kind == "authenticated")
            decision = self._require_live_scope()[0]

            def browser_owned_scope():
                # This callback is private to the original browser worker;
                # the card peer's socket worker must never borrow this DB.
                require(self._db.in_transaction and self._pair()==before
                        and self._require_live_scope()[0]==decision)
                self._b11._recheck(request,(ctx.kind,),ctx)
                self._gate.verify_current(self._pair,deadline=self._deadline)
                require(self._pair()==before and self._require_live_scope()[0]==decision)
                return decision

            self._reviewed_card_reader = self._request_lifetime.enter_context(
                self._reviewed_card_lease.provide(decision,self._deadline,owner_recheck=browser_owned_scope))
        elif self._uses_owned_card_lease(m["operation"]):
            require(self._owned_card_lease is not None and ctx.kind == "authenticated")
            subject = self._owned_card_subject()
            leased = self._request_lifetime.enter_context(
                self._owned_card_lease.provide(m["operation"],owned_scope=subject.scope))
            require(leased.owned_subject is None)
            self._owned_card_view = replace(leased,owned_subject=subject)
            self._owned_card_view._checked_inbox()
        if m["operation"] in DEVICE_AUTH:
            self._journal.reserve(m)
            self._journal.bootstrap(m)
            ledger=DeviceInvitations(self._db,self._b11._authority,
                verify_decision=self._verify_live_invitation,clock=self._checked_utc)
            action=(self._passkeys.start_invited_device if m["operation"]==DEVICE_INVITATION
                    else self._passkeys.complete_invited_device)
            result=action(ctx,evidence,ledger),None
        elif m["operation"] in _OWN_PASSKEYS:
            self._journal.reserve(m)
            if m["operation"] != "passkeys.mine":
                self._journal.bootstrap(m)
            decision = self._require_live_scope()[0]
            require((ctx.account_id,ctx.publisher_id,ctx.revision)
                    == (decision.account_id,decision.publisher_id,decision.revision))
            view = self._passkeys.manage_own_passkeys(ctx,evidence,m["operation"])
            result = view,self._clear_session_cookie() if m["operation"]=="passkeys.remove" else None
        else:
            result = super()._dispatch(m, *args)
        require(self._db.in_transaction)
        if (self._scope_broker is not None and not self._fictional_session
                and m["operation"] == "auth.complete" and result[0].get("kind") == "authenticated"):
            scope = self._require_live_scope()[0]
            record_committed_sign_in(self._db,scope.account_id,scope.revision,int(self._checked_utc().timestamp()))
        if _pointer(self._db) != before[1]:
            # Invalid codes and failed signatures have already raised. Do not
            # reserve for these denials, rate limiting, or ephemeral sessions.
            require(m["operation"] in DEVICE_AUTH | {"auth.invitation.verify", "auth.complete", "auth.recover","passkeys.rename","passkeys.remove"})
            self._blocked = True
            ticket = self._gate.begin_write(before, deadline=self._deadline)
            self._db.execute("UPDATE haos_account_version SET revision=revision+1 WHERE singleton=1")
            after = self._pair()
            require(after[0] == before[0] and after[1].revision == before[1].revision + 1)
            self._pending_write = ticket, after
        return result

    def exchange(self, origin, token, compact, *, peer=None):
        with self._exchange_lock:
            if self._blocked:
                return Reply(503, "UNAVAILABLE")
            self._pending_write = None
            self._deadline = monotonic() + 5
            try:
                with ExitStack() as lifetime:
                    self._request_lifetime = lifetime
                    reply = super().exchange(origin,token,compact,peer=peer)
                    # Keep both the account proof and the card lease live
                    # through the original response sealing and checks.
                    if self._reviewed_card_reader is not None and reply.status == 200:
                        try:
                            self._gate.verify_current(self._pair,deadline=self._deadline)
                            self._reviewed_card_reader._publication_check()
                            self._require_live_scope()
                        except (AccessDenied,OSError,ValueError):
                            return Reply(503,"UNAVAILABLE")
                    if self._owned_card_view is not None and reply.status == 200:
                        try:
                            self._gate.verify_current(self._pair,deadline=self._deadline)
                            self._owned_card_view._checked_inbox()
                            self._owned_card_view.source.check()
                            self._require_live_scope()
                        except (AccessDenied,OSError,ValueError):
                            # Nothing in the card journal was written. Refuse
                            # this response; a fresh operation can try again.
                            return Reply(503,"UNAVAILABLE")
                if self._pending_write is not None:
                    ticket, after = self._pending_write
                    require(not self._db.in_transaction and self._pair() == after)
                    self._gate.finish_write(ticket, after, deadline=self._deadline)
                    require(self._pair() == after)
                    self._blocked = False
                return reply if not self._blocked else Reply(503, "UNAVAILABLE")
            except Exception:
                # A local commit may have succeeded. Neither reset nor retry.
                self._blocked = True
                return Reply(503, "UNAVAILABLE")
            finally:
                self._live_scope = None
                self._transfer_pointer = None
                self._owned_card_view = None
                self._reviewed_card_reader = None
                self._request_lifetime = None


@contextmanager
def open_haos_login(account_store, *, keys=None, verify_desktop_decision, freshness_for, clock=None,
                    gate=None,read_desktop=None,scope_broker=None,fictional_session=False,_card_lease=None,_card_actions=False,reviewed_read_lease=None,_reviewed_transfer_browser=False,_reviewed_device_invitation_browser=False):
    """Use the beta RP and fixed account slot with trusted live authority.

    Dependencies are local service interfaces, never browser inputs. A
    loaded credential, an accepted TLS probe or an invitation cannot invent
    a current Desktop authorization. No content/IB/synchronization routes.
    """
    require(type(account_store) is HAOSAccountStore and callable(verify_desktop_decision)
            and callable(freshness_for))
    require(type(fictional_session) is bool and (not fictional_session or scope_broker is not None))
    require(type(_reviewed_transfer_browser) is bool and (not _reviewed_transfer_browser
            or (gate is not None and scope_broker is not None and not fictional_session)))
    require(type(_reviewed_device_invitation_browser) is bool and (not _reviewed_device_invitation_browser
            or (gate is not None and scope_broker is not None and not fictional_session)))
    require(_card_lease is None or (gate is not None and fictional_session))
    require(reviewed_read_lease is None or (not fictional_session and scope_broker is not None and gate is not None))
    require(type(_card_actions) is bool and (not _card_actions or _card_lease is not None))
    if scope_broker is not None:
        from .haos_access_scope_broker import HAOSAccessScopeBroker

        require(gate is not None and type(scope_broker) is HAOSAccessScopeBroker)
    with account_store.open() as db:
        if keys is None:
            from .haos_login_keys import load_keys
            keys = load_keys(account_store)
        authority = _PublisherAuthority(db, freshness_for=freshness_for,
                                        fictional_staff=reviewed_read_lease is not None)
        allow_reviewed_reset = scope_broker is not None and not fictional_session
        invitations = HAOSPublisherInvitations(account_store.peers.deployment, authority,
                                               verify_desktop_decision=verify_desktop_decision,
                                               clock=clock,
                                               _allow_fictional_staff_redemption=reviewed_read_lease is not None,
                                               _allow_revoked_replacement=allow_reviewed_reset)
        require((gate is None) == (read_desktop is None))
        factory = _HAOSLoginTransport if gate is None else _VersionedLogin
        transport = factory(account_store, db, authority, keys=keys,
                            invitations=invitations, clock=clock, allow_reviewed_invitation_reset=allow_reviewed_reset)
        if gate is not None:
            transport.bind_version(gate,read_desktop,scope_broker,fictional_session=fictional_session)
            transport._transfer_browser=_reviewed_transfer_browser
            transport._device_invitation_browser=_reviewed_device_invitation_browser
            if reviewed_read_lease is not None:
                transport._bind_reviewed_card_reads(reviewed_read_lease)
            if _card_lease is not None:
                transport._bind_isolated_card_reads(_card_lease)
                if _card_actions:
                    transport._bind_isolated_card_intents()
            if scope_broker is not None:
                authority._freshness_for = transport._scope_freshness
                invitations._verify_desktop_decision = transport._verify_live_invitation
        yield transport, invitations
