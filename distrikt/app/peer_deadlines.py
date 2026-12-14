"""Process-local evidence for original D19 time bounds.

UTC remains a separate durable high-water in the registry. A monotonic
window is issued before signing, cannot be refreshed by a received command,
and is not reconstructed from a restored database or after process restart.
No service key, pairing code, or signature is stored here.
"""
from dataclasses import dataclass
import math
import os
import threading
import time
from uuid import uuid4


class DeadlineError(ValueError):
    def __init__(self):
        super().__init__("Peer deadline unavailable")


def _elapsed():
    # Linux CLOCK_BOOTTIME includes suspend. Other platforms require separate
    # physical clock/power-state validation before operational deployment.
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


@dataclass(frozen=True)
class Window:
    wall_from: float
    wall_until: int
    mono_from: float
    mono_until: float
    owner: object
    context: tuple = ()


class DeadlineBook:
    MAX_WINDOWS = 4096

    def __init__(self, *, monotonic=_elapsed):
        self._monotonic = monotonic
        self._pid = os.getpid()
        self._lock = threading.RLock()
        self._windows = {}
        self._owner = object()
        self._high = None
        self._failed = False

    def _sample(self, wall):
        if self._pid != os.getpid():
            # A fork must not inherit the parent's short-lived authorizations.
            self._pid = os.getpid()
            self._windows.clear()
            self._owner = object()
            self._high = None
            self._failed = False
        mono = self._monotonic()
        if (self._failed or type(wall) not in (int, float)
                or type(mono) not in (int, float)
                or not math.isfinite(wall) or not math.isfinite(mono)
                or wall < 0 or mono < 0
                or (self._high is not None and mono < self._high)):
            self._failed = True
            raise DeadlineError()
        self._high = mono
        return float(wall), float(mono)

    def observe(self, wall):
        with self._lock:
            self._sample(wall)

    def _live(self, window, wall, mono):
        return (window.owner is self._owner and window.wall_from <= wall < window.wall_until
                and window.mono_from <= mono < window.mono_until)

    def capture(self, wall, deadline, *, context=()):
        with self._lock:
            wall, mono = self._sample(wall)
            if type(deadline) is not int or deadline <= wall:
                raise DeadlineError()
            return Window(wall, deadline, mono, mono + deadline - wall, self._owner, context)

    def narrow(self, window, wall, deadline, *, context=()):
        """Only shorten; preserve the original monotonic origin."""
        with self._lock:
            wall, mono = self._sample(wall)
            if not self._live(window, wall, mono) or type(deadline) is not int:
                raise DeadlineError()
            deadline = min(window.wall_until, deadline)
            narrowed = Window(window.wall_from, deadline, window.mono_from,
                              min(window.mono_until, window.mono_from + deadline - window.wall_from,
                                  mono + deadline - wall), self._owner, context)
            if not self._live(narrowed, wall, mono):
                raise DeadlineError()
            return narrowed

    def check(self, window, wall):
        with self._lock:
            wall, mono = self._sample(wall)
            if not self._live(window, wall, mono):
                raise DeadlineError()
            return window

    def remember(self, scope, kind, identifier, window, wall):
        with self._lock:
            wall, mono = self._sample(wall)
            if not self._live(window, wall, mono):
                raise DeadlineError()
            # Bound memory without ever reconstructing an expired window.
            self._windows = {key: value for key, value in self._windows.items()
                             if value.mono_until > mono}
            key = (scope, kind, identifier)
            if key in self._windows or len(self._windows) >= self.MAX_WINDOWS:
                raise DeadlineError()
            self._windows[key] = window

    def replace_shorter(self, scope, kind, identifier, window, wall, *, previous_deadline, context):
        with self._lock:
            wall, mono = self._sample(wall)
            key = (scope, kind, identifier)
            old = self._windows.get(key)
            if (old is None or not self._live(old, wall, mono)
                    or old.wall_until != previous_deadline or old.context != context
                    or not self._live(window, wall, mono) or window.context != context
                    or window.wall_until > old.wall_until or window.mono_until > old.mono_until
                    or window.mono_from != old.mono_from or window.wall_from != old.wall_from):
                raise DeadlineError()
            self._windows[key] = window

    def prepare(self, scope, kind, wall, seconds, *, context=()):
        with self._lock:
            deadline = int(wall) + seconds
            window = self.capture(wall, deadline, context=context)
            identifier = str(uuid4())
            self.remember(scope, kind, identifier, window, wall)
            return identifier, deadline

    def find(self, scope, kind, identifier, wall, *, deadline=None, context=None,
             consume=False):
        with self._lock:
            wall, mono = self._sample(wall)
            key = (scope, kind, identifier)
            window = self._windows.get(key)
            if window is None:
                return None
            if not self._live(window, wall, mono):
                self._windows.pop(key, None)
                return None
            if ((deadline is not None and deadline != window.wall_until)
                    or (context is not None and context != window.context)):
                return None
            if consume:
                self._windows.pop(key)
            return window

    def take(self, scope, kind, identifier, wall, *, deadline=None, context=None):
        window = self.find(scope, kind, identifier, wall, deadline=deadline,
                           context=context, consume=True)
        if window is None:
            raise DeadlineError()
        return window


# Shared by trusted local adapters in one process. A new process starts empty.
PROCESS_DEADLINES = DeadlineBook()
