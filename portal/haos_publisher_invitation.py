"""One publisher's invitation for the congregation HAOS beta.

This is a local service adapter, not an HTTP endpoint or a mail sender. It
does not create accounts, establish Desktop trust, or invent freshness.
"""
from dataclasses import dataclass, field

from .access_policy import GROUP_ROLES, require
from .haos_deployment import BETA_ORIGIN, HAOSDeployment
from .invitations import Decision, Invitations, PURPOSE


@dataclass(frozen=True)
class PublisherInvitation:
    origin: str
    code: str = field(repr=False)
    account_id: str = field(repr=False)
    expires_at: int | None = field(default=None, repr=False)
    reissued: bool = False
    reset: bool = False


class HAOSPublisherInvitations:
    """Issue only against the existing authority and Desktop's exact decision.

    verify_desktop_decision is an OS-local trusted service dependency. It
    must validate the exact committed Desktop decision in the current write
    transaction; a Portal browser session or transport check is insufficient.
    """

    def __init__(self, settings, authority, *, verify_desktop_decision, clock=None, _enrollment_role="publisher",
                 _allow_fictional_staff_redemption=False, _allow_revoked_replacement=False):
        require(type(settings) is HAOSDeployment and settings.role == "portal"
                and settings.browser_origin == BETA_ORIGIN
                and callable(verify_desktop_decision))
        require(_enrollment_role in (GROUP_ROLES | {"publisher"})
                and type(_allow_fictional_staff_redemption) is bool and type(_allow_revoked_replacement) is bool)
        self._enrollment_role = _enrollment_role
        self._authority = authority
        self._verify_desktop_decision = verify_desktop_decision
        self._issuer = Invitations(authority._db, authority, verify_admin=self._authorize, clock=clock,
                                   allow_revoked_replacement=_allow_revoked_replacement)
        self._redeemer = self._issuer
        if _allow_fictional_staff_redemption:
            # Issuance remains pinned to one approved role. The shared normal
            # login may consume an already-issued staff invitation only after
            # the same exact Desktop decision and current role are rechecked.
            def authorize_redeem(decision):
                return self._authorize_roles(decision, GROUP_ROLES | {"publisher"})

            self._redeemer = Invitations(authority._db, authority, verify_admin=authorize_redeem, clock=clock,
                                         allow_revoked_replacement=_allow_revoked_replacement)

    def _authorize(self, decision):
        return self._authorize_roles(decision, {self._enrollment_role})

    def _authorize_roles(self, decision, roles):
        require(self._authority._db.in_transaction)
        if self._verify_desktop_decision(decision) is not True:
            return False
        state = self._authority.authorization(decision.account_id)
        return (state is not None and state.role in roles
                and state.publisher_id == decision.publisher_id
                and state.revision == decision.revision)

    def issue(self, decision):
        """For an authorized local caller; returns only after C13 commits."""
        require(type(decision) is Decision and decision.purpose == PURPOSE)
        token = self._issuer.issue(decision)
        # Keep the secret out of URLs (browser history, referrers and access logs).
        # The existing Portal invitation prompt accepts a separately entered code.
        return PublisherInvitation(BETA_ORIGIN, token, decision.account_id)

    def verify_grant(self, context, evidence):
        return self._redeemer.verify_grant(context, evidence)


def issue_guarded_publisher_invitation(store, gate, decision, *, read_desktop,
                                     verify_desktop_decision, freshness_for, deadline, clock=None):
    """Issue an invitation only within the independently committed HAOS write.

    Desktop's committed decision and account freshness are verified in the
    same writer context. Callers must provide the real guarded Desktop
    service, not a local/browser decision or a bare mTLS success. Existing
    publisher accounts only; this entry point cannot enroll or change roles.
    """
    from .account_administration import AccountAdministration
    from .haos_account_store import HAOSAccountStore
    from .haos_account_version import guarded_account_change

    require(type(store) is HAOSAccountStore and type(decision) is Decision
            and decision.purpose == PURPOSE and callable(verify_desktop_decision)
            and callable(freshness_for))

    def issuer(db):
        authority = AccountAdministration(db, freshness_for=freshness_for)
        return HAOSPublisherInvitations(store.peers.deployment, authority, clock=clock,
                                        verify_desktop_decision=verify_desktop_decision)._issuer

    def before(db):
        checked = issuer(db)
        checked._authorize(decision)
        prior = db.execute("SELECT sequence,issued,expires,redemption_hash FROM c13_invitations "
                           "WHERE account_id=?", (decision.account_id,)).fetchone()
        require(prior is None or (decision.sequence > prior[0] and decision.issued >= prior[1]
                and (prior[3] is None or decision.issued >= prior[2])))

    def commit(db):
        before(db)
        checked = issuer(db)
        token, cutoff = checked._issue_locked(decision)
        require(checked.clock() < cutoff)
        return token, cutoff

    code, cutoff = guarded_account_change(store, gate, read_desktop=read_desktop, action=commit,
                                           deadline=deadline, preflight=before)
    from datetime import datetime, timezone
    require((clock or (lambda: datetime.now(timezone.utc)))() < cutoff)
    return PublisherInvitation(BETA_ORIGIN, code, decision.account_id)
