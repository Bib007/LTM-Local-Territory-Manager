"""Private, request-scoped rendezvous for an authenticated Desktop scope check."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic

from .access_policy import require, uuid
from .haos_peer_transport import GroupIntentQuery, VerifiedDesktopScope, VerifiedGroupIntent, WitnessedGroupDrain, GroupRetirementQuery, VerifiedGroupRetirement, StagedTargetCredential
from .haos_version_gate import VersionPointer
from .invitations import Decision

_UNSET = object()


@dataclass
class _Demand:
    account_id: str
    deadline: float
    pointer: VersionPointer | None = None
    invitation: Decision | GroupIntentQuery | WitnessedGroupDrain | GroupRetirementQuery | StagedTargetCredential | None = None
    ready: Event = field(default_factory=Event)
    claimed: bool = False
    result: object = _UNSET


class HAOSAccessScopeBroker:
    """One bounded lookup. No cached authorization, re-use, or automatic login."""
    def __init__(self):
        self._lock = Lock()
        self._pending = None
        self._closed = False
        self._opened = Event()

    def request(self, account_id, *, timeout=4, portal_pointer=None, invitation=None, group_intent=None, drain_observation=None, retirement=None, staged_credential=None):
        require(uuid(account_id) == account_id and type(timeout) in (float,int) and 0 < timeout <= 5)
        require(portal_pointer is None or type(portal_pointer) is VersionPointer and portal_pointer.role == "portal")
        require(invitation is None or (type(invitation) is Decision and invitation.account_id == account_id))
        require(group_intent is None or (invitation is None and portal_pointer is not None
                and type(group_intent) is GroupIntentQuery and group_intent.checked() == group_intent))
        require(drain_observation is None or (group_intent is None and invitation is None
                and type(drain_observation) is WitnessedGroupDrain
                and drain_observation.intent.scope.account_id == account_id
                and drain_observation.intent.portal_pointer == portal_pointer))
        require(retirement is None or (group_intent is None and invitation is None and drain_observation is None
                and type(retirement) is GroupRetirementQuery and type(retirement.with_reviewed_target) is bool
                and type(retirement.old) is GroupIntentQuery
                and retirement.old.checked() == retirement.old and portal_pointer is not None))
        require(staged_credential is None or (retirement is None and drain_observation is None
                and group_intent is None and invitation is None and type(staged_credential) is StagedTargetCredential
                and staged_credential.checked()==staged_credential and staged_credential.retirement.scope.account_id==account_id
                and staged_credential.retirement.portal_pointer==portal_pointer))
        demand = _Demand(account_id,monotonic()+timeout,portal_pointer,
                         staged_credential or retirement or drain_observation or group_intent or invitation)
        with self._lock:
            require(not self._closed and self._pending is None)
            self._pending = demand
            self._opened.set()
        try:
            require(demand.ready.wait(max(0,demand.deadline-monotonic())))
            with self._lock:
                require(monotonic() < demand.deadline and demand.result is not _UNSET)
                return demand.result
        finally:
            with self._lock:
                if self._pending is demand:
                    self._pending = None
                    self._opened.clear()

    def await_group_intent(self,account,query,pointer,*,deadline):
        """Wait for the exact background worker demand, not just any browser demand."""
        require(self._opened.wait(max(0,deadline-monotonic())))
        with self._lock:
            demand=self._pending
            require(not self._closed and demand is not None and not demand.claimed
                    and monotonic()<deadline and (demand.account_id,demand.invitation,demand.pointer)
                        ==(account,query,pointer))

    def await_group_retirement(self,account,query,pointer,*,deadline):
        require(type(query) is GroupRetirementQuery and self._opened.wait(max(0,deadline-monotonic())))
        with self._lock:
            demand=self._pending
            require(not self._closed and demand is not None and not demand.claimed
                    and monotonic()<deadline and (demand.account_id,demand.invitation,demand.pointer)
                        ==(account,query,pointer))

    def await_target_publication(self,account,pointer,*,deadline):
        """Wait for the matching already authorized account worker, not a new login attempt."""
        require(self._opened.wait(max(0,deadline-monotonic())))
        with self._lock:
            demand=self._pending
            require(not self._closed and demand is not None and not demand.claimed
                    and monotonic()<deadline and (demand.account_id,demand.invitation,demand.pointer)
                        ==(account,None,pointer))

    @contextmanager
    def claim(self):
        with self._lock:
            demand = self._pending
            require(not self._closed and demand is not None and not demand.claimed
                    and monotonic() < demand.deadline)
            demand.claimed = True

        def accept(scope):
            if type(demand.invitation) is GroupIntentQuery:
                require(type(scope) is VerifiedGroupIntent and scope.query == demand.invitation
                        and type(scope.scope) is VerifiedDesktopScope and scope.scope.account_id == demand.account_id)
            elif type(demand.invitation) is GroupRetirementQuery:
                require(type(scope) is VerifiedGroupRetirement and scope.query == demand.invitation.old
                        and scope.scope.account_id == demand.account_id
                        and (scope.target_group_id is not None) == demand.invitation.with_reviewed_target)
            elif type(demand.invitation) is StagedTargetCredential:
                require(type(scope) is VerifiedGroupRetirement and scope==demand.invitation.retirement)
            elif type(demand.invitation) is WitnessedGroupDrain:
                require(type(scope) is VerifiedGroupIntent and scope == demand.invitation.intent)
            else:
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
