"""One owner for the HAOS account slot, shared by browser and private peer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from threading import Lock
from time import monotonic

from .access_policy import require
from .content_transport import Reply
from .haos_account_version import _pointer
from .haos_first_publisher import guarded_publisher_receiver
from .haos_login import open_haos_login


class HAOSAccountRuntime:
    """A local runtime handle; its trusted dependencies are not browser inputs."""
    def __init__(self, executor, login, receiver):
        self._executor = executor
        self._login = login
        self._receiver = receiver
        self._descriptor = login.descriptor()
        self._slot = Lock()
        self._closed = False

    def _invoke(self, operation, *args, **kwargs):
        require(self._slot.acquire(blocking=False))
        try:
            require(not self._closed)
            return self._executor.submit(operation, *args, **kwargs).result()
        finally:
            self._slot.release()

    def descriptor(self):
        return deepcopy(self._descriptor)

    def pointer(self):
        return self._invoke(_pointer, self._login._db)

    def exchange(self, origin, token, body, *, peer=None):
        try:
            return self._invoke(self._login.exchange, origin, token, body, peer=peer)
        except PermissionError:
            return Reply(503, "UNAVAILABLE")

    def receive(self, enrollment, desktop_pointer, recheck, deadline):
        require(monotonic() < deadline)
        return self._invoke(self._receiver, enrollment, desktop_pointer, recheck, deadline)

    def _close(self, stack):
        with self._slot:
            self._closed = True
            self._executor.submit(stack.close).result()


@contextmanager
def open_haos_account_runtime(store, gate, *, read_desktop, verify_desktop_decision,
                              freshness_for, on_committed, clock=None):
    """Keep TEMP sessions and durable account writes on the same owned connection.

    Missing authority is not replaced with the enrollment message, the TLS
    connection, or cached credentials. The caller supplies the approved live
    Desktop providers and exclusively owns the publication of local invitations.
    """
    require(callable(on_committed))
    stack = ExitStack()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="ltm-haos-accounts") as executor:
        def start():
            login, _ = stack.enter_context(open_haos_login(store, gate=gate, read_desktop=read_desktop,
                verify_desktop_decision=verify_desktop_decision, freshness_for=freshness_for, clock=clock))
            receiver = guarded_publisher_receiver(store, gate, freshness_for=freshness_for,
                on_committed=on_committed, clock=clock, _owned_db=login._db)
            return HAOSAccountRuntime(executor, login, receiver)

        runtime = None
        try:
            runtime = executor.submit(start).result()
            yield runtime
        finally:
            if runtime is None:
                executor.submit(stack.close).result()
            else:
                runtime._close(stack)
