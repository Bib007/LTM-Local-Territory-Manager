"""Private HAOS beta B12 composition. Does not launch a server or expose cards."""
from contextlib import contextmanager
from urllib.parse import urlsplit

from .access_policy import require
from .account_administration import AccountAdministration
from .content_transport import ContentTransport
from .haos_account_store import APPLICATION_ID, SCHEMA_VERSION, HAOSAccountStore
from .haos_deployment import BETA_ORIGIN
from .haos_publisher_invitation import HAOSPublisherInvitations
from .passkey_auth import PasskeyAuth
from .storage import _slot_owned

BETA_RP = urlsplit(BETA_ORIGIN).hostname


class _PublisherAuthority(AccountAdministration):
    def authorization(self, account_id):
        current = super().authorization(account_id)
        return current if current is not None and current.role == "publisher" else None


class _HAOSLoginTransport(ContentTransport):
    def __init__(self, account_store, db, authority, *, keys, invitations, clock):
        self._account_store = account_store
        auth = PasskeyAuth(db, origin=BETA_ORIGIN, rp_id=BETA_RP,
                           verify_grant=invitations.verify_grant, clock=clock)
        super().__init__(db, authority, origin=BETA_ORIGIN, keys=keys, clock=clock,
                         verify_passkey=auth.complete, verify_recovery=auth.recover,
                         challenge=auth.options, auth_rate=auth.charge,
                         auth_finalize=auth.finalize, auth_revoke=auth.revoke_locked)

    def _storage_profile_allowed(self, db):
        return (_slot_owned(self._account_store.folder)
                and db.execute("PRAGMA database_list").fetchone()[2] == str(self._account_store.path)
                and db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                and db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)


@contextmanager
def open_haos_login(account_store, *, keys=None, verify_desktop_decision, freshness_for, clock=None):
    """Use the beta RP and fixed account slot with trusted live authority.

    Dependencies are local service interfaces, never browser inputs. A
    loaded credential, an accepted TLS probe or an invitation cannot invent
    a current Desktop authorization. No content/IB/synchronization routes.
    """
    require(type(account_store) is HAOSAccountStore and callable(verify_desktop_decision)
            and callable(freshness_for))
    with account_store.open() as db:
        if keys is None:
            from .haos_login_keys import load_keys
            keys = load_keys(account_store)
        authority = _PublisherAuthority(db, freshness_for=freshness_for)
        invitations = HAOSPublisherInvitations(account_store.peers.deployment, authority,
                                               verify_desktop_decision=verify_desktop_decision,
                                               clock=clock)
        transport = _HAOSLoginTransport(account_store, db, authority, keys=keys,
                                        invitations=invitations, clock=clock)
        yield transport, invitations
