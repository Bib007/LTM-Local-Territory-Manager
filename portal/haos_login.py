"""Private HAOS beta B12 composition. Does not launch a server or expose cards."""
from contextlib import contextmanager
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from .access_policy import require
from .account_administration import AccountAdministration
from .content_transport import ContentTransport, Reply
from .haos_account_version import _pointer
from .haos_version_gate import HAOSVersionGate, VersionPointer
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


class _VersionedLogin(_HAOSLoginTransport):
    """Keep the original B62 transaction. Never publish its cookie before finish."""

    def bind_version(self, gate, read_desktop):
        require(type(gate) is HAOSVersionGate and callable(read_desktop))
        gate.require_role("portal")
        self._gate, self._read_desktop = gate, read_desktop
        self._exchange_lock = Lock()
        self._blocked = False

    def _pair(self):
        peer = self._read_desktop()
        require(type(peer) is VersionPointer and peer.role == "desktop")
        return peer, _pointer(self._db)

    def _dispatch(self, m, *args):
        if m["operation"] in ("bootstrap.confirm", "session.logout"):
            return super()._dispatch(m, *args)
        require(self._db.in_transaction and self._pending_write is None)
        before = self._pair()
        self._gate.verify_current(self._pair, deadline=self._deadline)
        require(before == self._pair())
        result = super()._dispatch(m, *args)
        require(self._db.in_transaction)
        if _pointer(self._db) != before[1]:
            # Invalid codes and failed signatures have already raised. Do not
            # reserve for these denials, rate limiting, or ephemeral sessions.
            require(m["operation"] in ("auth.invitation.verify", "auth.complete", "auth.recover"))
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
                reply = super().exchange(origin, token, compact, peer=peer)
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


@contextmanager
def open_haos_login(account_store, *, keys=None, verify_desktop_decision, freshness_for, clock=None,
                    gate=None, read_desktop=None):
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
        require((gate is None) == (read_desktop is None))
        factory = _HAOSLoginTransport if gate is None else _VersionedLogin
        transport = factory(account_store, db, authority, keys=keys,
                            invitations=invitations, clock=clock)
        if gate is not None:
            transport.bind_version(gate, read_desktop)
        yield transport, invitations
