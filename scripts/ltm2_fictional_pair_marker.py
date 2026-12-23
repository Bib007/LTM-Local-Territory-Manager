"""Private, explicitly provisioned workerd marker for the guided V2 runtime."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import subprocess
from threading import RLock
from uuid import UUID

from portal.access_policy import require
from portal.card_assignments import _pack
from portal.storage import _private, _safe_ancestors

BRIDGE = Path(__file__).with_name("g41-fictional-marker") / "fixture-bridge.mjs"
OUTCOMES = {"provision": (201, "provisioned"), "verify": (200, "verified"),
            "prepare": (200, "held"), "finish": (200, "committed")}


def _pointer(side, state):
    revision = state["guard_revision"] if side == "desktop" else state["state"]["revision"]
    return {"revision": revision, "digest": sha256(_pack(state)).hexdigest()}


@contextmanager
def _open_pair_marker_rpc(directory, *, independent_of):
    """Start a local process against a separate, app-unmounted witness directory."""
    directory = Path(directory).absolute()
    _safe_ancestors(directory.parent)
    _private(directory, directory=True)
    require(not directory.is_symlink())
    directory = directory.resolve(strict=True)
    for path in independent_of:
        path = Path(path).resolve()
        require(not directory.is_relative_to(path) and not path.is_relative_to(directory))

    lock = os.open(directory / ".ltm-marker.lock",
                   os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        _private(directory / ".ltm-marker.lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with subprocess.Popen(["node", str(BRIDGE), "--persist", str(directory)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as process, selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)

            def rpc(request):
                process.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
                process.stdin.flush()
                if not selector.select(7 if request["op"] in ("provision", "verify") else 2):
                    return False
                reply = process.stdout.readline(256)
                if not reply.endswith("\n"):
                    return False
                status, state = OUTCOMES[request["op"]]
                return json.loads(reply) == {"status": status, "state": state}

            try:
                yield rpc
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
    finally:
        os.close(lock)


@contextmanager
def open_pair_marker(directory, *, independent_of):
    with _open_pair_marker_rpc(directory, independent_of=independent_of) as rpc:
        yield PairMarker(rpc)


def resume_haos_beta_marker(client, *, desktop, portal):
    """Use the role's fixed HTTPS client after acquiring both observed journals.

    The caller must obtain the peer state through the existing authenticated
    exchange and hold its writer guard. This only reopens a current marker;
    it cannot provision a pair or turn contact into pairing authority.
    """
    from portal.beta_data_version import BetaDataVersion

    require(type(client) is BetaDataVersion)
    marker = PairMarker(client)
    marker.resume(desktop, portal)
    return marker


class DesktopPipeMarker:
    """Desktop-only participant using an inherited fictional supervisor pipe."""
    def __init__(self, channel):
        from multiprocessing.connection import Connection
        require(type(channel) is Connection and channel.readable and channel.writable)
        self._channel = channel

    def participant(self, side):
        require(side == "desktop")
        def call(op, commit_id, state):
            require(op in ("verify", "prepare", "finish"))
            raw = _pack({"op": op, "commit_id": commit_id, "state": state})
            require(len(raw) <= 8192)
            self._channel.send_bytes(raw)
            require(self._channel.poll(5) and self._channel.recv_bytes(2) == b"ok")
            return True

        return call


class PairMarker:
    def __init__(self, send):
        self._send = send
        self._lock = RLock()
        self._pair = None
        self._held = None
        self._desktop_offer = None
        self._denied = False
        self._participants = {side: self._participant(side) for side in ("desktop", "portal")}

    def _checked(self, operation, pair, **fields):
        # A lost or ambiguous response closes this coordinator permanently.
        self._denied = True
        require(self._send({"op": operation, "pair": pair, **fields}) is True)
        self._denied = False

    def _bind(self, operation, desktop, portal):
        with self._lock:
            require(self._pair is None and not self._denied)
            pair = {"desktop": _pointer("desktop", desktop), "portal": _pointer("portal", portal)}
            self._checked(operation, pair)
            self._pair = pair

    def provision(self, desktop, portal):
        self._bind("provision", desktop, portal)

    def resume(self, desktop, portal):
        """Reopen only a witnessed exact pair. Never reset or recover a held write."""
        self._bind("verify", desktop, portal)

    @contextmanager
    def desktop_offer(self, state):
        """Freeze Desktop writes, without trapping the Portal HTTP worker on our lock."""
        with self._lock:
            require(self._desktop_offer is None)
            self.participant("desktop")("verify", None, state)
            offer = self._pair["desktop"]
            self._desktop_offer = offer
        try:
            yield
        finally:
            with self._lock:
                require(self._desktop_offer is offer and self._pair["desktop"] == offer)
                self._desktop_offer = None

    def participant(self, side):
        require(side in self._participants)
        return self._participants[side]

    def _participant(self, side):
        def call(op, commit_id, state):
            with self._lock:
                require(self._pair is not None and not self._denied)
                # The offer owns the Desktop generation until the browser /
                # Portal worker is finished. Only that side's mutations are barred.
                require(self._desktop_offer is None or side != "desktop" or op == "verify")
                pointer = _pointer(side, state)
                pair = {**self._pair, side: pointer}
                if op == "verify":
                    require(commit_id is None and self._held is None and pair == self._pair)
                    self._checked(op, pair)
                elif op == "prepare":
                    require(self._held is None and pair == self._pair)
                    ticket = UUID(commit_id).hex
                    self._checked(op, pair, side=side, ticket=ticket)
                    self._held = (side, ticket)
                elif op == "finish":
                    ticket = UUID(commit_id).hex
                    require(self._held == (side, ticket))
                    self._checked(op, pair, side=side, ticket=ticket)
                    self._pair = pair
                    self._held = None
                else:
                    require(False)
                return True

        return call
