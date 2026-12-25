"""One short normal-browser read handoff to the authenticated card peer."""
from contextlib import contextmanager
from threading import Condition, Event
from time import monotonic
from types import SimpleNamespace

from .access_policy import require
from .haos_peer_transport import VerifiedDesktopScope
from .haos_reviewed_browser_read import _ReviewedBrowserRead, _ReviewedEmptyBrowserRead


class HAOSReviewedBrowserLease:
    def __init__(self):
        self._changed = Condition()
        self._pending = None

    @contextmanager
    def provide(self, scope, deadline):
        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
                and monotonic() < deadline)
        job = SimpleNamespace(scope=scope,deadline=deadline,done=Event(),ready=Event(),claimed=False,reader=None)
        with self._changed:
            require(self._pending is None)
            self._pending = job
            self._changed.notify_all()
        try:
            require(job.ready.wait(max(0,deadline-monotonic())))
            with self._changed:
                require(type(job.reader) in (_ReviewedBrowserRead, _ReviewedEmptyBrowserRead) and self._pending is job and not job.done.is_set())
            yield job.reader
        finally:
            with self._changed:
                job.done.set()
                if self._pending is job:
                    self._pending = None
                self._changed.notify_all()

    @contextmanager
    def claim(self, deadline):
        with self._changed:
            self._changed.wait_for(lambda:self._pending is not None,timeout=max(0,min(.4,deadline-monotonic())))
            job = self._pending
            if job is not None and not job.claimed and not job.done.is_set() and monotonic() < job.deadline:
                job.claimed = True
            else:
                job = None

        def scope():
            require(job is not None and self._pending is job and not job.done.is_set()
                    and monotonic() < min(job.deadline,deadline))
            return job.scope

        def serve(reader):
            with self._changed:
                scope()
                require(type(reader) in (_ReviewedBrowserRead, _ReviewedEmptyBrowserRead) and job.reader is None)
                job.reader = reader
                job.ready.set()
            require(job.done.wait(max(0,min(job.deadline,deadline)-monotonic())))

        try:
            yield None if job is None else (scope,serve,min(job.deadline,deadline))
        finally:
            if job is not None:
                with self._changed:
                    job.ready.set()
