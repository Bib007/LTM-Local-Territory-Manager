"""Bounded private stdio handoff for distributed fictional HAOS rehearsals.

Do not expose a TCP port or mount the external witness into either app.
This module is a test transport, not a Portal or Desktop API endpoint.
"""
import base64
from contextlib import contextmanager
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


class InstalledPairWitness:
    """Outer-runner adapter; bind each request to the app that sent it."""

    def __init__(self, durable_request, *, desktop, portal):
        self._init_pair(durable_request, desktop=desktop, portal=portal)
        self._apply({"op": "provision", "pair": self._pair})

    @classmethod
    def open_existing(cls, durable_request, *, desktop, portal):
        """Reopen only a verified pair; never create or change a durable marker."""
        witness = cls.__new__(cls)
        witness._init_pair(durable_request, desktop=desktop, portal=portal)
        witness._apply({"op": "verify", "pair": witness._pair})
        return witness

    def _init_pair(self, durable_request, *, desktop, portal):
        from scripts.ltm2_fictional_pair_marker import _pointer

        self._request = durable_request
        self._pointer = _pointer
        self._pair = {"desktop": _pointer("desktop", desktop), "portal": _pointer("portal", portal)}
        self._held = None
        self._frozen = False
        self._failed = False

    def _apply(self, data):
        if self._failed:
            raise ValueError("The test witness is closed")
        self._failed = True
        if self._request(data) is not True:
            raise ValueError("The independent witness denied the request")
        self._failed = False

    @contextmanager
    def desktop_offer(self):
        if self._held is not None or self._frozen or self._failed:
            raise ValueError("The Desktop generation is not available for a frozen offer")
        self._frozen = True
        try:
            yield
        finally:
            self._frozen = False

    def state(self, sender, raw):
        if sender not in ("desktop", "portal") or type(raw) is not bytes or len(raw) > 8192:
            raise ValueError("Invalid fixture marker request")
        data = json.loads(raw)
        if type(data) is not dict or set(data) != {"op", "commit_id", "state"}:
            raise ValueError("Invalid fixture marker fields")
        op, commit, state = data["op"], data["commit_id"], data["state"]
        pair = {**self._pair, sender: self._pointer(sender, state)}
        request = {"op": op, "pair": pair}
        if op in ("prepare", "finish"):
            from uuid import UUID
            request.update(side=sender, ticket=UUID(commit).hex)
        elif commit is not None:
            raise ValueError("Unexpected witness commit identifier")
        return self.pointers(sender, request)

    def pointers(self, sender, request):
        if sender not in ("desktop", "portal") or type(request) is not dict:
            raise ValueError("Invalid fixture marker peer")
        op, pair = request.get("op"), request.get("pair")
        if type(pair) is not dict or set(pair) != {"desktop", "portal"}:
            raise ValueError("Invalid fixture marker pair")
        other = "portal" if sender == "desktop" else "desktop"
        if pair[other] != self._pair[other]:
            raise ValueError("An app cannot change the other app's pointer")
        if self._frozen and sender == "desktop" and op != "verify":
            raise ValueError("The Desktop generation is frozen for the active offer")
        if op == "verify" and set(request) == {"op", "pair"} and self._held is None and pair == self._pair:
            self._apply(request)
        elif op in ("prepare", "finish") and set(request) == {"op", "pair", "side", "ticket"}:
            if request["side"] != sender:
                raise ValueError("Wrong writer for this control channel")
            ticket = request["ticket"]
            if op == "prepare":
                if self._held is not None or pair != self._pair:
                    raise ValueError("Unexpected marker preparation")
                self._apply(request)
                self._held = (sender, ticket)
            else:
                if self._held != (sender, ticket):
                    raise ValueError("The requested marker is not held by this app")
                self._apply(request)
                self._held = None
                self._pair = pair
        else:
            raise ValueError("The app cannot perform this witness operation")
        return b"ok"
