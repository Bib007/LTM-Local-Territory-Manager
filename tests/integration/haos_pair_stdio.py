"""Bounded private stdio handoff for distributed fictional HAOS rehearsals.

Do not expose a TCP port or mount the external witness into either app.
This module is a test transport, not a Portal or Desktop API endpoint.
"""
import base64
import json
import os
import selectors
from time import monotonic

CHANNELS = frozenset({"marker", "handoff", "phase"})
PAYLOAD_LIMIT = 128 * 1024
FRAME_LIMIT = 4 * ((PAYLOAD_LIMIT + 2) // 3) + 128


class FixtureFrames:
    def __init__(self, source, sink):
        self._source = source
        self._sink = sink
        self._pending = bytearray()

    def send(self, channel, payload, *, timeout=5):
        if channel not in CHANNELS or type(payload) is not bytes or len(payload) > PAYLOAD_LIMIT:
            raise ValueError("Invalid fixture frame")
        line = json.dumps([channel, base64.b64encode(payload).decode("ascii")],
                          separators=(",", ":")).encode("ascii") + b"\n"
        fd = self._sink.fileno()
        blocking = os.get_blocking(fd)
        deadline = monotonic() + timeout
        try:
            os.set_blocking(fd, False)
            with selectors.DefaultSelector() as selector:
                selector.register(fd, selectors.EVENT_WRITE)
                remaining_data = memoryview(line)
                while remaining_data:
                    remaining = deadline - monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise TimeoutError("Fixture write deadline exceeded")
                    try:
                        count = os.write(fd, remaining_data)
                    except BlockingIOError:
                        continue
                    remaining_data = remaining_data[count:]
        finally:
            os.set_blocking(fd, blocking)

    def read(self, *, timeout):
        deadline = monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            selector.register(self._source, selectors.EVENT_READ)
            while b"\n" not in self._pending:
                if len(self._pending) >= FRAME_LIMIT:
                    raise ValueError("Fixture frame exceeded its bound")
                remaining = deadline - monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError("Fixture frame deadline exceeded")
                chunk = os.read(self._source.fileno(), min(FRAME_LIMIT - len(self._pending), 8192))
                if not chunk:
                    raise EOFError("Fixture control stream closed")
                self._pending.extend(chunk)
        line, _, self._pending = self._pending.partition(b"\n")
        value = json.loads(line)
        if (type(value) is not list or len(value) != 2 or type(value[0]) is not str
                or value[0] not in CHANNELS or type(value[1]) is not str):
            raise ValueError("Invalid fixture frame")
        payload = base64.b64decode(value[1], validate=True)
        if len(payload) > PAYLOAD_LIMIT:
            raise ValueError("Fixture payload exceeded its bound")
        return value[0], payload

    def request(self, channel, payload, *, timeout=5):
        deadline = monotonic() + timeout
        self.send(channel, payload, timeout=timeout)
        reply, result = self.read(timeout=max(0, deadline - monotonic()))
        if reply != channel:
            raise ValueError("Unexpected fixture reply channel")
        return result
