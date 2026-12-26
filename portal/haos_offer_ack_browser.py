"""Existing private browser branch for exact acknowledged ACK8 cards."""
from .access_policy import require
from .haos_reviewed_browser_read import _ReviewedBrowserRead

CATALOG_ACK_BROWSER = b'{"catalog_readonly_ack":2}'


class _ReviewedAckCatalogRead(_ReviewedBrowserRead):
    """Composite read and optional ordinary scoped member writes."""
    def __init__(self, readers, *, writable=False):
        require(type(writable) is bool and type(readers) is tuple and len(readers)==2
                and all(type(reader) is _ReviewedBrowserRead for reader in readers))
        self.readers,self.writable = readers,writable
        self.progress_account = None

    def browser_read(self,session,evidence):
        from scripts.ltm2_fictional_next_group import read_fictional_catalog_list

        return read_fictional_catalog_list(self.readers,session,evidence)

    def _publication_check(self):
        for reader in self.readers:
            reader._publication_check()

    def _claim_or_return(self, session, evidence):
        from .haos_offer_action_successor import reserve_scoped_successor

        require(self.writable is True and self.progress_account is None)
        # Intent staging only checks scope and fields. The durable per-card
        # reservation and domain action remain in committed execution below.
        _, reader = reserve_scoped_successor(session,evidence,readers=self.readers)
        return reader._claim_or_return(session,evidence)

    def _apply_committed_browser_action(self,session,evidence,*,reauthorize):
        from .haos_offer_action_trial import apply_verified_catalog_action

        require(self.writable and self.progress_account is None)
        result = apply_verified_catalog_action(self.readers,session,evidence,reauthorize=reauthorize)
        self.progress_account = session.account_id
        return result


CATALOG_V3_ACK_BROWSER = b'{"catalog_readonly_ack":3}'
CATALOG_V3_PROGRESS_BROWSER = b'{"catalog_scoped_progress":3}'


class _ReviewedV3CatalogRead:
    """Read-only stock lease adapter; no B62 writer admission."""

    def __init__(self, *, inbox, raw, connection, scope, authorize, deadline, owned_read_scope=None):
        self.inbox, self.raw, self.connection = inbox, raw, connection
        self.scope, self.authorize, self.deadline = scope, authorize, deadline
        self.owned_read_scope = owned_read_scope
        self._final = None

    def browser_read(self, session, evidence):
        from .haos_offer_expand import _OPT

        require(self._final is None)
        self.authorize()
        result = self.inbox.read_isolated_adopted_v3_catalog(self.raw, connection=self.connection,
            session=session, evidence=evidence, read_live_scope=self.scope, deadline=self.deadline, opt_in=_OPT,
            owned_read_scope=self.owned_read_scope)
        self._final = result.final_check
        return result

    def _publication_check(self):
        require(self._final is not None)
        self.authorize()
        self._final()
        self.authorize()


class _ReviewedV3MemberRehearsal(_ReviewedV3CatalogRead):
    """Sealed, disposable ACK11 member-action lease. No progress receipt is implied."""

    def __init__(self, *, target_key=None,require_ready_claim=False,**kwargs):
        super().__init__(**kwargs)
        require(type(require_ready_claim) is bool and (not require_ready_claim or target_key is not None))
        self.require_ready_claim = require_ready_claim
        self.attempted = False
        self.target_key, self.attempt_account = target_key, None

    def _claim_or_return(self, session, evidence):
        from .haos_offer_expand import _OPT

        require(not self.attempted and evidence.operation in ("cards.claim","loans.retain","loans.return"))
        self.authorize()
        intent = self.inbox.read_isolated_adopted_v3_catalog(self.raw,connection=self.connection,
            session=session,evidence=evidence,read_live_scope=self.scope,deadline=self.deadline,
            opt_in=_OPT,member_intent_only=True,require_ready_claim=self.require_ready_claim)
        if self.target_key is not None:
            fields = intent[1]
            require((fields["card_id"],fields["generation"])==self.target_key)
        return intent

    def _apply_committed_browser_action(self, session, evidence, *, reauthorize):
        from .haos_offer_expand import _OPT

        _,_,_,check = self._claim_or_return(session,evidence)
        self._final = check
        self.attempt_account = self.scope().account_id
        self.attempted = True
        return self.inbox.read_isolated_adopted_v3_catalog(self.raw,connection=self.connection,
            session=session,evidence=evidence,read_live_scope=self.scope,deadline=self.deadline,
            opt_in=_OPT,member_reauthorize=reauthorize)


class _ReviewedOwnedV3Claim(_ReviewedV3MemberRehearsal):
    """One exact owned third lifecycle action; no generic normal action mount."""

    def _claim_or_return(self, session, evidence):
        _,account,publisher = self.owned_read_scope
        actor = self.scope()
        require(evidence.operation in ("cards.claim","loans.retain","loans.return")
                and (actor.account_id,actor.publisher_id)==(account,publisher))
        return super()._claim_or_return(session,evidence)
