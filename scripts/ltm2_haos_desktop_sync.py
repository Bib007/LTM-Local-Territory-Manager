"""One pre-provisioned fictional card in the ordinary HAOS Desktop beta app."""
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import stat
from contextlib import contextmanager
from threading import Event, Lock, Thread

from distrikt.app.desktop_inbox import high as inbox_high
from distrikt.app.desktop_outbox import delivery_config, delivery_high
from portal.access_policy import require
from portal.beta_data_version import BetaDataVersion
from portal.card_assignments import _pack
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_fictional_desktop_store import open_fixture
from scripts.ltm2_fictional_pair_marker import _HAOS_ROLE_PRIVATE_CONFIG
from scripts.ltm2_fictional_a05_exchange import capture_first_offer
from scripts.ltm2_haos_peer_bridge import (
    _desktop_exchange_store, _desktop_marker_round, _local_evidence_frame,
    desktop_app_tls, desktop_first_offer, desktop_return_poll,
)

CAPSULE = Path("/data/ltm-desktop-peer-fictional-beta1")
WORKSPACE = Path("/data/ltm-2.0-beta-fictional/workspace")
PROVISIONED = CAPSULE / "haos-sync.json"


def _configuration():
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")
    _safe_ancestors(CAPSULE)
    _private(CAPSULE, directory=True)
    fd = os.open(PROVISIONED, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)
        raw = source.read(1025)
    require(0 < len(raw) <= 1024)
    config = json.loads(raw)
    require(type(config) is dict and _pack(config) == raw and config.keys() == {"profile", "receipt_key"}
            and config["profile"] == "ltm-haos-paired-fictional-1"
            and type(config["receipt_key"]) is str
            and re.fullmatch(r"[a-f0-9]{64}", config["receipt_key"]) is not None)
    for name in ("app.key", "app.pem", "ca.pem", "peer.json"):
        _private(CAPSULE / name)
    require(BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG["desktop"], role="desktop") is not None)
    return bytes.fromhex(config["receipt_key"])


def _require_live_operation(*_):
    # The bridge temporarily installs the role-owned verified marker. No
    # ordinary settings/cards route may commit on a mere local sidecar.
    return False


def open_paired_workspace(path):
    require(path == WORKSPACE)
    _configuration()
    _safe_ancestors(WORKSPACE)
    _private(WORKSPACE, directory=True)
    # This opening does not migrate, stage or provision a pair. It exposes
    # only a locally consistent fictional workspace; remote writes require
    # the fresh independent checks at the bounded exchange entry point.
    store = open_fixture(WORKSPACE, contract_version="2.0.0")
    try:
        config = store.get("settings", "config")
        require(type(config) is dict and config.get("external_data_enabled") is False)
        store._desktop_outbox._fixture_marker = _require_live_operation
    except BaseException:
        store.close()
        raise
    return store


class DesktopFictionalSync:
    def __init__(self, store):
        require(store.root == WORKSPACE and store._desktop_outbox is not None
                and store._desktop_outbox._fixture_marker is _require_live_operation)
        self.store = store
        self.lock = Lock()
        self._receipt_key = _configuration()
        self.status()

    def status(self):
        outbox = self.store._desktop_outbox
        with self.store.lock, outbox.lock:
            current = outbox.verify()
            _, bound_key = delivery_config(outbox.db)
            require(hmac.compare_digest(sha256(self._receipt_key).hexdigest(), bound_key))
            require(current["stream_sequence"] == 3)
            offered, received = delivery_high(outbox.db), inbox_high(outbox.db)
            require((offered, received) in ((0, 0), (3, 0), (3, 2)))
            return "ready" if offered == 0 else "returned" if received == 2 else "sent"

    def public_status(self):
        try:
            return self.status()
        except (PermissionError, ValueError, OSError, RuntimeError):
            return "paused"

    def run(self, action):
        require(action in ("offer", "return"))
        if not self.lock.acquire(blocking=False):
            return "busy"
        try:
            current = self.status()
            require((action, current) in (("offer", "ready"), ("return", "sent")))
            operation = desktop_first_offer if action == "offer" else desktop_return_poll
            operation(CAPSULE, marker=None, receipt_key=self._receipt_key,
                      channel=True, negotiated_version=True, owned_store=self.store,
                      give_offer=None, read_receipt=None)
            return self.status()
        finally:
            self.lock.release()


    def _offer_browser_lease(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.status() != "sent":
                return
            with _desktop_exchange_store(None, None, owned_store=self.store, versioned=True) as store:
                with desktop_app_tls(CAPSULE, channel=True, owned_sync=True) as (desktop, link, credential):
                    desktop.authorize_transport(link, credential)
                    link.settimeout(2)
                    link.sendall(b"P")
                    response = link.recv(1)
                    if response == b"0":
                        return
                    require(response == b"1")
                    _desktop_marker_round(store, desktop, link, credential)
                    offered = capture_first_offer(store, desktop, link, credential,
                                                 beta_receipt_key=self._receipt_key)
                    _local_evidence_frame(link, b"O", offered)
                    # Keep this guarded prefix alive only through one browser
                    # operation, no token or "always-on" authorization.
                    link.settimeout(5)
                    require(link.recv(1) == b"1")
                    desktop.authorize_transport(link, credential)
        finally:
            self.lock.release()

    @contextmanager
    def browser_lease_worker(self):
        stopped = Event()

        def run():
            while not stopped.wait(1):
                try:
                    self._offer_browser_lease()
                except (PermissionError, ValueError, OSError, RuntimeError):
                    if stopped.wait(1):
                        return

        worker = Thread(target=run, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stopped.set()
            worker.join(timeout=12)
            require(not worker.is_alive())
