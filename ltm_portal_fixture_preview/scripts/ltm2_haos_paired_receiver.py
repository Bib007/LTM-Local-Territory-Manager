"""Portal's app-owned private receiver for the provisioned fictional HAOS beta."""
from contextlib import contextmanager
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
from portal.assignment_inbox import HAOS_PAIRED_FICTIONAL_SLOT, SyntheticInbox, _mark, _read_guard
from portal.beta_data_version import BetaDataVersion
from portal.card_assignments import _pack
from portal.haos_browser_lease import HAOSBrowserLease
from portal.paired_beta_read import PairedBetaRead
from portal.peer_deadlines import DeadlineBook
from portal.peer_pairing import PairingRegistry
from portal.storage import DB_NAME, _private, _safe_ancestors, _slot_lock
from scripts.ltm2_fictional_a05_exchange import (
    _decode_offer, receive_exchange, verified_first_targeted_source, verified_owned_targeted_source,
)
from portal.targeted_card_delivery import verified_reservation_recipient
from scripts.ltm2_fictional_pair_marker import _HAOS_ROLE_PRIVATE_CONFIG
from scripts.ltm2_haos_peer_bridge import (
    CHANNEL_PORTAL, OWNED_SYNC_PORT, _address, _local_evidence_frame,
    _portal_listener, _portal_marker_round, _receive_account_scope, portal_app_tls,
)

CAPSULE = Path("/config/fictional-peer")
ENABLE_FILE = CAPSULE / "haos-sync.json"


def _configuration(*, owned=False):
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
            and config["fictional_ib_display"] is (not owned)
            and config["profile"] in (("ltm-haos-owned-card-read-1",) if owned else
                ("ltm-haos-paired-fictional-1","ltm-haos-paired-fictional-targeted-1"))
            and uuid(config["desktop_stream"]) != uuid(config["portal_stream"])
            and type(config["receipt_key"]) is str
            and re.fullmatch(r"[a-f0-9]{64}", config["receipt_key"]) is not None)
    return (config["desktop_stream"],config["portal_stream"],bytes.fromhex(config["receipt_key"]),
            owned or config["profile"] == "ltm-haos-paired-fictional-targeted-1")


@contextmanager
def _targeted_operation(inbox,link,marker,scope,*,browser=False):
    """Keep the one sealed, fictional recipient active for this operation only."""
    require(type(scope) is dict and not scope and callable(inbox._trusted_recipient))
    offer = _local_evidence_frame(link,b"T")
    source_proof = _local_evidence_frame(link,b"O")
    source,recipient,grant = verified_first_targeted_source(source_proof,offer,inbox,browser=browser)
    with marker.desktop_offer(source.snapshot["state"]):
        scoped = verified_reservation_recipient(recipient,grant=grant,
            desktop_id=inbox.binding.desktop_id,installation_id=inbox.binding.portal_id,
            epoch_id=inbox.binding.epoch_id,freshness=source.freshness)
        scope.update(source=source,recipient=scoped)
        try:
            yield offer,source
        finally:
            scope.clear()


def _browser_operation(inbox, link, leases, *, targeted_scope=None):
    require(type(leases) is HAOSBrowserLease)
    with leases.claim() as serve_view:
        link.settimeout(2)
        link.sendall(b"0" if serve_view is None else b"1")
        if serve_view is None:
            return
        marker = _portal_marker_round(inbox, link)
        if targeted_scope is None:
            committed = _local_evidence_frame(link,b"O")
            start = inbox.registry.clock()
            window = inbox.registry.deadlines.capture(start,int(start)+5)
            source = _decode_offer(committed,inbox,window,allow_beta_actor=True)
            with marker.desktop_offer(source.snapshot["state"]):
                inbox._live_transport(link)
                serve_view(PairedBetaRead(inbox,link,source))
        else:
            with _targeted_operation(inbox,link,marker,targeted_scope,browser=True) as (_,source):
                inbox._live_transport(link)
                serve_view(PairedBetaRead(inbox,link,source))
        inbox._live_transport(link)
        link.settimeout(2)
        link.sendall(b"1")




def _owned_delivery(inbox, link, scope, *, targeted, read_current_scope):
    """Apply one owned test event set with the separate live login authority."""
    from scripts.ltm2_fictional_a05_exchange import verified_first_owned_account_source

    require(inbox._haos_fictional_slot and not inbox._synthetic_ib_enabled
            and type(targeted) is bool and type(scope) is dict and not scope and callable(read_current_scope))
    inbox._live_transport(link)
    # The application selects its one provisioned account, never the sender.
    with _slot_lock(inbox.path.parent), inbox._db() as db:
        mark = _read_guard(inbox.guard)
        require(not os.path.lexists(inbox.pending) and mark == _mark(db)
                and mark["state"]["watermark"] == (1 if targeted else 0))
        rows = db.execute("SELECT account_id,publisher_id,auth_revision,enabled FROM accounts LIMIT 2").fetchall()
        require(len(rows) == 1 and rows[0][2:] == ((2,1) if targeted else (1,0)))
        account_id,publisher = rows[0][:2]
        group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(publisher,)).fetchone()

    marker = _portal_marker_round(inbox,link)
    offer = _local_evidence_frame(link,b"T") if targeted else None
    raw = _local_evidence_frame(link,b"O")
    account = read_current_scope(account_id)
    require(account is not None and (account.account_id,account.publisher_id,account.group_id)
            == (account_id,publisher,group))
    if targeted:
        source,recipient,grant,event = verified_owned_targeted_source(
            raw,offer,inbox,account_scope=account,pending_delivery=True)
    else:
        source,event = verified_first_owned_account_source(raw,inbox,account_scope=account)

    with marker.desktop_offer(source.snapshot["state"]):
        if targeted:
            require(inbox.verify_committed_account_scope(_pack(event),stream_id=inbox.desktop_stream,watermark=1,
                delivery_commit=source.snapshot["directory_delivery_commit"],connection=link))
            scoped = verified_reservation_recipient(recipient,grant=grant,
                desktop_id=inbox.binding.desktop_id,installation_id=inbox.binding.portal_id,
                epoch_id=inbox.binding.epoch_id,freshness=source.freshness)
            scope.update(source=source,recipient=scoped)
        try:
            request,response = receive_exchange(link,inbox,source=source,authority=CHANNEL_PORTAL.encode(),
                targeted_offer=offer,first_owned_account=None if targeted else event)
        finally:
            scope.clear()
    require(_local_evidence_frame(link,b"C") == b"1")
    _portal_marker_round(inbox,link)
    # A lost or changed membership leaves the durable result for explicit
    # reconciliation, not a second application and not a delivery receipt.
    require(read_current_scope(account_id) == account)
    receipt = (inbox.committed_targeted_receipt(request,response,offer,connection=link)
               if targeted else inbox.committed_receipt(request,response,connection=link))
    inbox._live_transport(link)
    _local_evidence_frame(link,b"R",_pack(receipt))


def _owned_return(inbox, link, scoped, read_current_scope):
    """Read only the two exact durable return-flow events for the approved account."""
    from portal.haos_deployment import isolated_owned_cards_image

    require(isolated_owned_cards_image() and callable(read_current_scope) and not scoped)
    marker = _portal_marker_round(inbox,link)
    offer,raw = _local_evidence_frame(link,b"T"),_local_evidence_frame(link,b"O")
    with _slot_lock(inbox.path.parent), inbox._db() as db:
        rows = db.execute("SELECT account_id,publisher_id FROM accounts WHERE enabled=1 LIMIT 2").fetchall()
        require(len(rows) == 1)
        account_id,publisher_id = rows[0]
    account = read_current_scope(account_id)
    require(account is not None and (account.account_id,account.publisher_id) == (account_id,publisher_id))
    source,recipient,grant,event = verified_owned_targeted_source(raw,offer,inbox,account_scope=account)
    with marker.desktop_offer(source.snapshot["state"]):
        require(inbox.verify_committed_account_scope(_pack(event),stream_id=inbox.desktop_stream,watermark=4,
            delivery_commit=source.snapshot["directory_delivery_commit"],connection=link))
        bound = verified_reservation_recipient(recipient,grant=grant,
            desktop_id=inbox.binding.desktop_id,installation_id=inbox.binding.portal_id,
            epoch_id=inbox.binding.epoch_id,freshness=source.freshness)
        scoped.update(source=source,recipient=bound)
        try:
            request,response = receive_exchange(link,inbox,source=source,targeted_return=True,
                                               authority=CHANNEL_PORTAL.encode(),owned_return_scope=account)
        finally:
            scoped.clear()
    require(_local_evidence_frame(link,b"C") == b"1")
    _portal_marker_round(inbox,link)
    require(read_current_scope(account_id) == account)
    receipt = inbox.committed_poll_receipt(request,response,connection=link)
    inbox._live_transport(link)
    _local_evidence_frame(link,b"R",_pack(receipt))

def _owned_browser_operation(inbox, link, leases, scope):
    """Serve one signed-in operation from the actual witnessed D21 source."""
    require(type(leases) is HAOSBrowserLease and type(scope) is dict and not scope)
    inbox._live_transport(link)
    link.settimeout(2)
    with leases.claim(owned=True,include_operation=True) as claimed:
        link.sendall(b"0" if claimed is None else b"1")
        if claimed is None:
            return
        account,serve_view,operation = claimed
        write = operation in ("cards.claim","loans.return")
        if write:
            from portal.haos_deployment import isolated_owned_cards_image

            require(isolated_owned_cards_image())
        marker = _portal_marker_round(inbox,link)
        offer,raw = _local_evidence_frame(link,b"T"),_local_evidence_frame(link,b"O")
        source,recipient,grant,event = verified_owned_targeted_source(raw,offer,inbox,account_scope=account)
        with marker.desktop_offer(source.snapshot["state"]):
            require(inbox.verify_committed_account_scope(_pack(event),stream_id=inbox.desktop_stream,watermark=4,
                delivery_commit=source.snapshot["directory_delivery_commit"],connection=link))
            scoped = verified_reservation_recipient(recipient,grant=grant,
                desktop_id=inbox.binding.desktop_id,installation_id=inbox.binding.portal_id,
                epoch_id=inbox.binding.epoch_id,freshness=source.freshness)
            scope.update(source=source,recipient=scoped)
            try:
                inbox._live_transport(link)
                serve_view(PairedBetaRead(inbox,link,source))
            finally:
                scope.clear()
        inbox._live_transport(link)
        link.settimeout(2)
        if write:
            # The browser may have committed a new Portal pointer while the
            # old Desktop offer was frozen. Both sides must read it afresh.
            link.sendall(b"M")
            _portal_marker_round(inbox,link)
            link.settimeout(2)
        link.sendall(b"1")

def _receive_targeted(inbox, link, marker, targeted_scope, *, returning=False):
    with _targeted_operation(inbox,link,marker,targeted_scope) as (offer,source):
        request,response = receive_exchange(link,inbox,source=source,
            targeted_offer=None if returning else offer,targeted_return=returning,
            authority=CHANNEL_PORTAL.encode())
    require(_local_evidence_frame(link,b"C") == b"1")
    _portal_marker_round(inbox,link)
    if returning:
        receipt = inbox.committed_poll_receipt(request,response,connection=link)
    else:
        receipt = inbox.committed_targeted_receipt(request,response,offer,connection=link)
    inbox._live_transport(link)
    _local_evidence_frame(link,b"R",_pack(receipt))

def _receive(inbox, link, *, leases=None, targeted_scope=None):
    inbox._live_transport(link)
    link.settimeout(2)
    mode = link.recv(1)
    if mode == b"P":
        return _browser_operation(inbox,link,leases,targeted_scope=targeted_scope)
    require(mode in (b"O", b"R", b"A", b"T"))
    if mode == b"T":
        require(type(targeted_scope) is dict and callable(inbox._trusted_recipient))
    marker = _portal_marker_round(inbox, link)
    if mode == b"T" or (mode == b"R" and targeted_scope is not None):
        return _receive_targeted(inbox,link,marker,targeted_scope,returning=mode == b"R")
    if mode == b"A":
        return _receive_account_scope(inbox, link)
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


def serve(stop, *, leases=None, owned=False, on_ready=None, read_current_scope=None):
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")
    require(type(owned) is bool and (on_ready is None or callable(on_ready))
            and (read_current_scope is None or owned and callable(read_current_scope)))
    desktop_stream, portal_stream, receipt_key, targeted = _configuration(owned=owned)
    marker = BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG["portal"], role="portal")
    require(marker is not None)
    if owned:
        from portal.haos_deployment import isolated_owned_login_image
        from portal.haos_peer_registry import DEPLOYMENT_ROOT

        accounts = BetaDataVersion.from_haos_file(DEPLOYMENT_ROOT,role="portal")
        require(isolated_owned_login_image() and type(leases) is HAOSBrowserLease and accounts is not None
                and (accounts.origin,marker.origin) == ("https://ltm-beta-version.test","https://ltm-beta-cards-version.test"))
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
        if on_ready is not None:
            on_ready()
        while not stop.is_set():
            try:
                with portal_app_tls(CAPSULE, channel=True, _listener=listener,
                                    owned_sync=True) as (tls, link, binding, credential):
                    registry = PairingRegistry(path, admin_public_key=admin_key, deadlines=deadlines)
                    scope = {} if targeted else None

                    def trusted_recipient(source,*_):
                        if source is scope.get("source"):
                            return scope.get("recipient")

                    inbox = SyntheticInbox(path, registry, binding, credential, desktop_stream,
                        portal_stream, witness_key=receipt_key, tls=tls, haos_fictional_slot=True,
                        synthetic_ib_enabled=not owned,trusted_recipient=trusted_recipient if targeted else None)
                    if owned:
                        inbox._live_transport(link)
                        link.settimeout(2)
                        mode = link.recv(1)
                        if mode == b"P":
                            _owned_browser_operation(inbox,link,leases,scope)
                        elif mode == b"R":
                            _owned_return(inbox,link,scope,read_current_scope)
                        elif mode == b"S":
                            # This isolated bootstrap operation carries only version
                            # pointers and neither reads nor applies domain messages.
                            from portal.haos_deployment import isolated_owned_cards_image

                            require(isolated_owned_cards_image())
                            _portal_marker_round(inbox,link)
                            link.sendall(b"1")
                        else:
                            require(mode in (b"U",b"T") and callable(read_current_scope))
                            _owned_delivery(inbox,link,scope,targeted=mode == b"T",
                                            read_current_scope=read_current_scope)
                    else:
                        _receive(inbox,link,leases=leases,targeted_scope=scope)
            except (TimeoutError, AccessDenied, OSError, ValueError, TypeError, KeyError,
                    sqlite3.Error, h11.ProtocolError):
                if stop.wait(.25):
                    break



@contextmanager
def serve_owned_card_leases(*, read_current_scope=None):
    """Start this isolated reader beside the account owner, in the same process."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    leases,stop,ready = HAOSBrowserLease(),Event(),Event()
    with ThreadPoolExecutor(max_workers=1,thread_name_prefix="ltm-owned-d21") as worker:
        task = worker.submit(serve,stop,leases=leases,owned=True,on_ready=ready.set,
                             read_current_scope=read_current_scope)
        try:
            until = monotonic()+5
            while not ready.wait(.025):
                if task.done():
                    task.result()
                require(monotonic() < until)
            yield leases
        finally:
            stop.set()
            task.result(timeout=12)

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
