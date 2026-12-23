"""Portal's app-owned private receiver for the provisioned fictional HAOS beta."""
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import stat
import sys
from threading import Event

import h11
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from portal.access_policy import AccessDenied, require, uuid
from portal.assignment_inbox import HAOS_PAIRED_FICTIONAL_SLOT, SyntheticInbox
from portal.beta_data_version import BetaDataVersion
from portal.card_assignments import _pack
from portal.haos_browser_lease import HAOSBrowserLease
from portal.paired_beta_read import PairedBetaRead
from portal.peer_deadlines import DeadlineBook
from portal.peer_pairing import PairingRegistry
from portal.storage import DB_NAME, _private, _safe_ancestors
from scripts.ltm2_fictional_a05_exchange import _decode_offer, receive_exchange
from scripts.ltm2_fictional_pair_marker import _HAOS_ROLE_PRIVATE_CONFIG
from scripts.ltm2_haos_peer_bridge import (
    CHANNEL_PORTAL, OWNED_SYNC_PORT, _address, _local_evidence_frame,
    _portal_listener, _portal_marker_round, portal_app_tls,
)

CAPSULE = Path("/config/fictional-peer")
ENABLE_FILE = CAPSULE / "haos-sync.json"


def _configuration():
    _safe_ancestors(CAPSULE)
    _private(CAPSULE, directory=True)
    fd = os.open(ENABLE_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)
        raw = source.read(2049)
    require(0 < len(raw) <= 2048)
    config = json.loads(raw)
    require(_pack(config) == raw and type(config) is dict and config.keys() ==
            {"profile", "desktop_stream", "portal_stream", "receipt_key", "fictional_ib_display"}
            and config["fictional_ib_display"] is True
            and config["profile"] == "ltm-haos-paired-fictional-1"
            and uuid(config["desktop_stream"]) != uuid(config["portal_stream"])
            and type(config["receipt_key"]) is str
            and re.fullmatch(r"[a-f0-9]{64}", config["receipt_key"]) is not None)
    return config["desktop_stream"], config["portal_stream"], bytes.fromhex(config["receipt_key"])


def _browser_operation(inbox, link, leases):
    require(type(leases) is HAOSBrowserLease)
    with leases.claim() as serve_view:
        link.settimeout(2)
        link.sendall(b"0" if serve_view is None else b"1")
        if serve_view is None:
            return
        marker = _portal_marker_round(inbox, link)
        committed = _local_evidence_frame(link, b"O")
        start = inbox.registry.clock()
        window = inbox.registry.deadlines.capture(start, int(start) + 5)
        source = _decode_offer(committed, inbox, window, allow_beta_actor=True)
        with marker.desktop_offer(source.snapshot["state"]):
            inbox._live_transport(link)
            serve_view(PairedBetaRead(inbox, link, source))
        inbox._live_transport(link)
        link.settimeout(2)
        link.sendall(b"1")


def _receive(inbox, link, *, leases=None):
    inbox._live_transport(link)
    link.settimeout(2)
    mode = link.recv(1)
    if mode == b"P":
        return _browser_operation(inbox, link, leases)
    require(mode in (b"O", b"R"))
    marker = _portal_marker_round(inbox, link)
    request, response = receive_exchange(
        link, inbox, committed_offer=_local_evidence_frame(link, b"O"),
        marker=marker, authority=CHANNEL_PORTAL.encode(), allow_beta_actor=True,
        resume_terminal_return=mode == b"R",
    )
    require(_local_evidence_frame(link, b"C") == b"1")
    _portal_marker_round(inbox, link)
    prove = inbox.committed_receipt if mode == b"O" else inbox.committed_poll_receipt
    receipt = prove(request, response, connection=link)
    inbox._live_transport(link)
    _local_evidence_frame(link, b"R", _pack(receipt))


def serve(stop, *, leases=None):
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")
    desktop_stream, portal_stream, receipt_key = _configuration()
    require(BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG["portal"], role="portal") is not None)
    _private(CAPSULE / "admin.pub")
    admin_key = Ed25519PublicKey.from_public_bytes((CAPSULE / "admin.pub").read_bytes())
    path = HAOS_PAIRED_FICTIONAL_SLOT / DB_NAME
    _safe_ancestors(path.parent)
    _private(path.parent, directory=True)
    _private(path)
    _private(path.with_name(".d21-guard.json"))
    require(not os.path.lexists(path.with_name(".d21-pending.json")))
    deadlines = DeadlineBook()
    local = _address(CHANNEL_PORTAL)
    # No published ports and no effect on the existing read-only HELLO port.
    with _portal_listener(local, 1, port=OWNED_SYNC_PORT) as listener:
        print("Fictional Portal private receiver ready.", flush=True)
        while not stop.is_set():
            try:
                with portal_app_tls(CAPSULE, channel=True, _listener=listener,
                                    owned_sync=True) as (tls, link, binding, credential):
                    registry = PairingRegistry(path, admin_public_key=admin_key, deadlines=deadlines)
                    inbox = SyntheticInbox(path, registry, binding, credential, desktop_stream,
                        portal_stream, witness_key=receipt_key, tls=tls, haos_fictional_slot=True, synthetic_ib_enabled=True)
                    _receive(inbox, link, leases=leases)
            except (TimeoutError, AccessDenied, OSError, ValueError, TypeError, KeyError,
                    sqlite3.Error, h11.ProtocolError):
                if stop.wait(.25):
                    break


def main():
    if len(sys.argv) != 1:
        return 64
    stop = Event()

    def end(*_):
        stop.set()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    try:
        serve(stop)
    except (OSError, ValueError, TypeError, KeyError, AccessDenied):
        print("Fictional Portal receiver disabled: check its private provisioning.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
