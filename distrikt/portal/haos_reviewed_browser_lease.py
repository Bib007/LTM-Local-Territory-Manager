"""One short normal-browser read handoff to the authenticated card peer."""
from contextlib import contextmanager
from threading import Condition, Event, get_ident
from time import monotonic
from types import SimpleNamespace

from .access_policy import require
from .haos_peer_transport import VerifiedDesktopScope
from .haos_reviewed_browser_read import _ReviewedBrowserRead, _ReviewedEmptyBrowserRead



def _approved_reader(reader):
    from .haos_congregation_browser_read import _CongregationBrowserRead
    from .haos_offer_child_browser import _ReviewedChildCatalogRead
    from .haos_offer_ack_browser import _ReviewedAckCatalogRead, _ReviewedV3CatalogRead, _ReviewedV3MemberRehearsal, _ReviewedOwnedV3Claim

    return type(reader) in (_CongregationBrowserRead,_ReviewedBrowserRead,_ReviewedEmptyBrowserRead,_ReviewedChildCatalogRead,_ReviewedAckCatalogRead,_ReviewedV3CatalogRead,_ReviewedV3MemberRehearsal,_ReviewedOwnedV3Claim)


class HAOSReviewedBrowserLease:
    def __init__(self):
        self._changed = Condition()
        self._pending = None

    @contextmanager
    def provide(self, scope, deadline, *, owner_recheck=None):
        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
                and (owner_recheck is None or callable(owner_recheck)) and monotonic() < deadline)
        job = SimpleNamespace(scope=scope,deadline=deadline,done=Event(),ready=Event(),claimed=False,reader=None,
                             owner=get_ident(),owner_recheck=owner_recheck)
        with self._changed:
            require(self._pending is None)
            self._pending = job
            self._changed.notify_all()
        try:
            signalled = job.ready.wait(max(0,deadline-monotonic()))
            with self._changed:
                if not signalled or job.reader is None:
                    # Only fixed codes; this does not change the generic
                    # browser denial or disclose the account or card.
                    phase = ("peer-ended-without-reader" if signalled else
                             "peer-reader-timeout" if job.claimed else "peer-not-claimed")
                    print(f"LTM-CARD-HANDOFF {phase}",flush=True)
                require(signalled and _approved_reader(job.reader)
                        and self._pending is job and not job.done.is_set())
            yield job.reader
        finally:
            with self._changed:
                job.done.set()
                if self._pending is job:
                    self._pending = None
                self._changed.notify_all()

    def recheck_browser_owned_scope(self):
        """Run the V1 check only on the browser account transaction's worker."""
        with self._changed:
            job = self._pending
            require(job is not None and job.claimed and not job.done.is_set() and job.owner==get_ident()
                    and callable(job.owner_recheck) and monotonic()<job.deadline)
        current = job.owner_recheck()
        with self._changed:
            require(self._pending is job and not job.done.is_set() and monotonic()<job.deadline
                    and current==job.scope)
        return current

    @contextmanager
    def observe_for_catalog_boot(self, deadline):
        """Observe the active pending browser scope; never claim or serve it."""
        with self._changed:
            self._changed.wait_for(lambda:self._pending is not None,
                                   timeout=max(0,min(.4,deadline-monotonic())))
            job = self._pending

        def current():
            with self._changed:
                require(job is not None and self._pending is job and not job.done.is_set() and not job.claimed
                        and monotonic()<min(job.deadline,deadline))
                return job.scope

        current()
        yield current

    @contextmanager
    def claim(self, deadline):
        with self._changed:
            # Desktop is notified after answering account scope; Portal still
            # has to finish its version check before it can enqueue a read.
            # Keep both absolute deadlines and the single-consumer rule.
            self._changed.wait_for(lambda:self._pending is not None,
                                   timeout=max(0,min(1.25,deadline-monotonic())))
            job = self._pending
            if (job is not None and not job.claimed and not job.done.is_set()
                    and monotonic() < min(deadline,job.deadline)):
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
                require(_approved_reader(reader) and job.reader is None)
                job.reader = reader
                job.ready.set()
            require(job.done.wait(max(0,min(job.deadline,deadline)-monotonic())))

        try:
            yield None if job is None else (scope,serve,min(job.deadline,deadline))
        finally:
            if job is not None:
                with self._changed:
                    job.ready.set()
