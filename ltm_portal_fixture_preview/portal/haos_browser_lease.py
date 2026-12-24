"""One local, request-scoped lease between the fictional Portal login and HAOS peer."""
from contextlib import contextmanager
from threading import Event, Lock

from .access_policy import AccessDenied, require
from .paired_beta_read import PairedBetaRead


class _Request:
    def __init__(self, owned_scope=None, operation=None):
        self.owned_scope = owned_scope
        self.operation = operation
        self.ready = Event()
        self.closed = Event()
        self.claimed = False
        self.view = None


class HAOSBrowserLease:
    """Pair one authenticated HTTP handler with one existing, live peer link.

    There is no persisted queue, no browser token in the handoff, and no
    ability for an old link to satisfy a second browser operation.
    """
    def __init__(self):
        self._lock = Lock()
        self._pending = None

    @contextmanager
    def provide(self, operation, *, owned_scope=None):
        if owned_scope is not None:
            from .haos_peer_transport import VerifiedDesktopScope

            require(type(owned_scope) is VerifiedDesktopScope and owned_scope.enabled is True
                    and owned_scope.invitation is None and owned_scope.binding is not None)
            require(operation in ("cards.available","cards.mine","cards.detail","cards.claim","loans.return"))
        request = _Request(owned_scope,operation)
        with self._lock:
            require(self._pending is None)
            self._pending = request
        try:
            require(request.ready.wait(3))
            with self._lock:
                view = request.view
                require(self._pending is request and not request.closed.is_set()
                        and type(view) is PairedBetaRead)
            # Do not let a disconnected peer hand back a cached view.
            view._checked_inbox()
            view.source.check()
            yield view
        finally:
            with self._lock:
                request.closed.set()
                request.view = None
                if self._pending is request:
                    self._pending = None

    @contextmanager
    def claim(self, *, owned=False, include_operation=False):
        """Claim once, using the matching paired account path only."""
        require(type(owned) is bool and type(include_operation) is bool and (owned or not include_operation))
        with self._lock:
            request = self._pending
            if (request is not None and not request.claimed and not request.closed.is_set()
                    and (request.owned_scope is not None) == owned):
                request.claimed = True
            else:
                request = None

        def serve(view):
            require(type(view) is PairedBetaRead)
            with self._lock:
                require(self._pending is request and not request.closed.is_set()
                        and not request.ready.is_set())
                request.view = view
                request.ready.set()
            # Bound how long the receiver holds a transport. This never
            # extends the credential, source-proof or TLS deadline.
            if not request.closed.wait(5):
                raise AccessDenied()

        try:
            if request is None:
                yield None
            elif include_operation:
                yield request.owned_scope,serve,request.operation
            else:
                yield (request.owned_scope,serve) if owned else serve
        finally:
            if request is not None:
                with self._lock:
                    request.closed.set()
                    request.view = None
                    request.ready.set()
