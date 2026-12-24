"""Private, request-scoped rendezvous for an authenticated Desktop scope check."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic

from .access_policy import require, uuid
from .haos_peer_transport import VerifiedDesktopScope
from .haos_version_gate import VersionPointer
from .invitations import Decision

_UNSET = object()


@dataclass
class _Demand:
    account_id: str
    deadline: float
    pointer: VersionPointer | None = None
    invitation: Decision | None = None
    ready: Event = field(default_factory=Event)
    claimed: bool = False
    result: object = _UNSET


class HAOSAccessScopeBroker:
    """One bounded lookup. No cached authorization, re-use, or automatic login."""
    def __init__(self):
        self._lock = Lock()
        self._pending = None
        self._closed = False

    def request(self, account_id, *, timeout=4, portal_pointer=None, invitation=None):
        require(uuid(account_id) == account_id and type(timeout) in (float,int) and 0 < timeout <= 5)
        require(portal_pointer is None or type(portal_pointer) is VersionPointer and portal_pointer.role == "portal")
        require(invitation is None or (type(invitation) is Decision and invitation.account_id == account_id))
        demand = _Demand(account_id,monotonic()+timeout,portal_pointer,invitation)
        with self._lock:
            require(not self._closed and self._pending is None)
            self._pending = demand
        try:
            require(demand.ready.wait(max(0,demand.deadline-monotonic())))
            with self._lock:
                require(monotonic() < demand.deadline and demand.result is not _UNSET)
                return demand.result
        finally:
            with self._lock:
                if self._pending is demand:
                    self._pending = None

    @contextmanager
    def claim(self):
        with self._lock:
            demand = self._pending
            require(not self._closed and demand is not None and not demand.claimed
                    and monotonic() < demand.deadline)
            demand.claimed = True

        def accept(scope):
            require(scope is None or (type(scope) is VerifiedDesktopScope and scope.account_id == demand.account_id
                                      and scope.invitation == demand.invitation))
            with self._lock:
                require(not self._closed and self._pending is demand and demand.result is _UNSET
                        and monotonic() < demand.deadline)
                demand.result = scope

        try:
            task = (demand.account_id,accept)
            yield task if demand.invitation is None else (*task,demand.invitation)
        except BaseException:
            with self._lock:
                demand.result = _UNSET
            raise
        finally:
            demand.ready.set()

    def claimed_pointer(self):
        """Read only the frozen, committed owner pointer during the exact demand."""
        with self._lock:
            demand = self._pending
            require(not self._closed and demand is not None and demand.claimed
                    and demand.pointer is not None and monotonic() < demand.deadline)
            return demand.pointer

    def close(self):
        with self._lock:
            self._closed = True
            if self._pending is not None:
                self._pending.result = _UNSET
                self._pending.ready.set()
