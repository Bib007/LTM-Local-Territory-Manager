"""One private card handoff authorized by the existing paired account runtime.

Live Desktop lookups happen only at the two boundaries of a handoff, never
while a card writer holds SQLite. The callable used inside that writer does
only a local recheck of the same Portal account state and original deadline.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic, time

from .access_policy import emergency_stopped, require, uuid
from .contract_version import V2
from .haos_account_version import _pointer
from .haos_deployment import isolated_owned_login_image
from .haos_peer_transport import VerifiedDesktopScope
from .haos_targeted_reservation import TargetedReservationBinding
from .haos_version_gate import VersionPointer
from .peer_pairing import Binding


@dataclass(frozen=True)
class CardAccountTarget:
    """Identity only, never a grant or a synthetic reservation."""
    desktop_id: str
    installation_id: str
    epoch_id: str
    account_id: str
    publisher_id: str
    group_id: str

    def checked(self):
        for value in vars(self).values():
            uuid(value)
        return self

    def match_current_scope(self, scope, *, card_pair):
        self.checked()
        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.role == "publisher"
                and scope.invitation is None and type(scope.binding) is Binding
                and scope.binding.checked().contract_version == "1.0.0"
                and card_pair.checked().contract_version == V2
                and card_pair.identity()[:3] == scope.binding.identity()[:3]
                    == (self.desktop_id,self.installation_id,self.epoch_id)
                and (card_pair.desktop_pin,card_pair.portal_pin)
                    == (scope.binding.desktop_pin,scope.binding.portal_pin)
                and (scope.installation_id,scope.epoch_id,scope.account_id,scope.publisher_id,scope.group_id)
                    == (self.installation_id,self.epoch_id,self.account_id,self.publisher_id,self.group_id))


def _local_scope(login, target):
    db = login._db
    require(not db.in_transaction and login._storage_profile_allowed(db) and not emergency_stopped(db))
    require(db.execute("SELECT installation_id FROM haos_installation").fetchall() == [(target.desktop_id,)]
            and db.execute("SELECT installation_id,epoch_id FROM instance").fetchall()
                == [(target.installation_id,target.epoch_id)])
    row = db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,p.group_id,
        x.role,x.group_id,x.state,x.local_deny FROM accounts a
        JOIN account_authorization x ON x.account_id=a.account_id
        JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
        (target.account_id,)).fetchone()
    require(row is not None and row[2:] == (1,target.group_id,"publisher",target.group_id,"active",0)
            and row[0] == target.publisher_id)
    return _pointer(db), row[1]


class _PinnedCardScope:
    def __init__(self, runtime, target, card_pair, deadline):
        self._runtime = runtime
        self._target = target
        self._binding = card_pair
        self._started_wall = time()
        self._deadline = deadline
        self._wall_deadline = self._started_wall + (deadline-monotonic())
        self._open = True
        self._initial = None
        self._published_check = False
        self._local = self._read_local()
        self._initial = self._live_lookup()

    def _live(self):
        require(self._open and monotonic() < self._deadline
                and self._started_wall <= time() < self._wall_deadline)

    def _read_local(self):
        self._live()
        result = self._runtime._invoke(_local_scope,self._runtime._login,self._target)
        self._live()
        return result

    def _live_lookup(self):
        self._live()
        pointer, revision = self._local
        result = self._runtime._scope_broker.request(self._target.account_id,
            timeout=min(2.0,self._deadline-monotonic()),portal_pointer=pointer)
        require(type(result) is VerifiedDesktopScope and result.revision == revision
                and type(result.binding) is Binding and result.binding.contract_version == "1.0.0"
                and type(result.desktop_pointer) is VersionPointer and result.desktop_pointer.role == "desktop")
        result.desktop_pointer.request_value()
        if type(self._target) is CardAccountTarget:
            self._target.match_current_scope(result,card_pair=self._binding)
        else:
            self._target.match_current_scope(result,card_pair=self._binding,
                                            witnessed_card_revision=self._target.authorization_revision)
        # The card writer separately proves the D66 revision against its own
        # committed receipt. This lookup never translates a V1 revision to V2.
        require(self._read_local() == self._local)
        return result

    def current(self):
        require(self._initial is not None and self._read_local() == self._local)
        return self._initial

    def before_receipt(self):
        """One new live check outside card locks, on the same original scope."""
        require(not self._published_check)
        self._published_check = True
        try:
            require(self._live_lookup() == self.current())
        except BaseException:
            self._open = False
            raise

    def close(self):
        self._open = False


def pin_reviewed_card_scope(runtime, target, *, card_pair, deadline):
    require(type(target) is TargetedReservationBinding)
    return _pin_scope(runtime,target,card_pair=card_pair,deadline=deadline)


def pin_card_account_scope(runtime, target, *, card_pair, deadline):
    require(type(target) is CardAccountTarget)
    return _pin_scope(runtime,target,card_pair=card_pair,deadline=deadline)


@contextmanager
def _pin_scope(runtime, target, *, card_pair, deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_access_scope_broker import HAOSAccessScopeBroker

    require(type(runtime) is HAOSAccountRuntime and not isolated_owned_login_image()
            and type(runtime._scope_broker) is HAOSAccessScopeBroker
            and target.checked() == target
            and type(card_pair) is Binding and card_pair.checked().contract_version == V2
            and card_pair.identity()[:3] == (target.desktop_id,target.installation_id,target.epoch_id)
            and type(deadline) in (float,int) and monotonic() < deadline)
    scope = _PinnedCardScope(runtime,target,card_pair,min(deadline,monotonic()+6))
    try:
        yield scope
    finally:
        scope.close()
