"""HAOS-shaped two-app private candidate peer transport; no production sync."""
import argparse
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from ipaddress import ip_address, ip_network
import json
import hmac
import os
import secrets
from select import select
from pathlib import Path
import socket
import sqlite3
import tempfile
from threading import Event
from time import monotonic
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.x509.oid import ExtendedKeyUsageOID
import h11

from distrikt.app.peer_binding import DesktopPeerStore, LocalBinding, admin_message
from distrikt.app.peer_deadlines import DeadlineBook as DesktopDeadlineBook
from distrikt.app.desktop_outbox import delivery_config, journal_batch
from portal.access_policy import require
from portal.card_assignments import _pack
from portal.contract_version import V2
from portal.haos_deployment import DESKTOP_APP, PORTAL_APP
from portal.peer_deadlines import DeadlineBook
from portal.peer_listener import _reply, _validator
from portal.peer_pairing import Binding, PairingRegistry
from portal.peer_tls import BoundPortalTLS
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_fictional_exporter_hello import HELLO, _check_envelope, _frame, _paired_registry
from scripts.ltm2_v2_peer_process_probe import _message
from scripts.ltm2_fictional_tls_exporter import _channel, require_same
from scripts.ltm2_v2_fictional_certificates import _authority, _leaf
from scripts.ltm2_v2_fictional_pair import pair_trial

PORTAL = "local-ltm-portal-fixture-beta1"
DESKTOP = "local-ltm-desktop-fixture-beta1"
from portal.haos_deployment import beta_app_ids
_channel_desktop,_channel_portal = beta_app_ids()
CHANNEL_PORTAL = _channel_portal.replace("_", "-")
CHANNEL_DESKTOP = _channel_desktop.replace("_", "-")
# This can only be placed in the immutable source tree by the hosted
# Supervisor rehearsal stagers, not by Supervisor options or /data.
if (os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
        and (Path(__file__).resolve().parents[1] / "ci-local-peer").is_file()):
    CHANNEL_PORTAL = "local-ltm-portal-fixture-preview"
    CHANNEL_DESKTOP = "local-distrikt-beta"

PORT = 9243
OWNED_SYNC_PORT = 9244
NETWORK = ip_network("172.30.32.0/23")
PROFILE = "ltm-2.0-fictional-haos-peer-1"
CHANNEL_PROFILE = "ltm-2.0-fictional-existing-channel-peer-1"
_RESERVED = ("172.30.32.1", "172.30.32.2", "172.30.32.3")


def _address(host, lookup=socket.getaddrinfo):
    require(host in (PORTAL, DESKTOP, CHANNEL_PORTAL, CHANNEL_DESKTOP))
    values = {row[4][0] for row in lookup(host, PORT, socket.AF_INET, socket.SOCK_STREAM)}
    require(len(values) == 1)
    addr = ip_address(values.pop())
    require(addr.version == 4 and addr in NETWORK and str(addr) not in _RESERVED
            and addr not in (NETWORK.network_address, NETWORK.broadcast_address))
    return str(addr)


def _paths(folder):
    folder = Path(folder)
    _safe_ancestors(folder)
    _private(folder, directory=True)
    return folder


def _metadata(folder, *, channel=False):
    folder = _paths(folder)
    path = folder / "peer.json"
    _private(path)
    data = json.loads(path.read_bytes())
    require(set(data) == {"profile", "binding", "credential"} and data["profile"] == (CHANNEL_PROFILE if channel else PROFILE))
    return Binding(**data["binding"]).checked(), data["credential"]


def _write(path, raw):
    with path.open("xb") as file:
        path.chmod(0o600)
        file.write(raw)


def prepare(portal, desktop, *, channel=False):
    """Provision exclusively fictional offline CI artifacts, one key per app."""
    portal, desktop = _paths(portal), _paths(desktop)
    require(portal != desktop and not any(portal.iterdir()) and not any(desktop.iterdir()))
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        now = datetime.now(timezone.utc)
        ca, signer, bundle = _authority(folder, "haos-peer", now)
        portal_alias, desktop_alias = (CHANNEL_PORTAL, CHANNEL_DESKTOP) if channel else (PORTAL, DESKTOP)
        dcert, dkey = _leaf(folder, "desktop", ca, signer, now, x509.DNSName(desktop_alias),
                             ExtendedKeyUsageOID.CLIENT_AUTH)
        pcert, pkey = _leaf(folder, "portal", ca, signer, now, (x509.DNSName(portal_alias), x509.IPAddress(ip_address("127.0.0.1"))),
                             ExtendedKeyUsageOID.SERVER_AUTH)
        with pair_trial(desktop_cert=dcert, desktop_key=dkey, portal_cert=pcert, portal_key=pkey) as (
                store, registry, binding, credential):
            _write(portal / "portal.sqlite3", store.read_bytes())
            key = registry.admin.public_bytes(serialization.Encoding.Raw,
                                                         serialization.PublicFormat.Raw)
            _write(portal / "admin.pub", key)
            for target, cert, private in ((portal, pcert, pkey), (desktop, dcert, dkey)):
                for name, origin in (("app.pem", cert), ("app.key", private), ("ca.pem", bundle)):
                    _write(target / name, origin.read_bytes())
                _write(target / "peer.json", _pack(dict(profile=CHANNEL_PROFILE if channel else PROFILE, binding=vars(binding),
                                                        credential=credential)))


def _tls(raw, server, folder, binding, local, remote, deadline):
    local_pin, peer_pin = ((binding.portal_pin, binding.desktop_pin) if server
                          else (binding.desktop_pin, binding.portal_pin))
    return _channel(raw, server=server, ca_file=folder / "ca.pem", cert_file=folder / "app.pem",
                    key_file=folder / "app.key", expected_pin=bytes.fromhex(peer_pin),
                    local_pin=bytes.fromhex(local_pin), deadline=deadline,
                    _fixture_addresses=(local, remote, PORTAL))


def _relay(listener, local, remote, deadline, *, port=PORT):
    """Relay opaque TLS bytes for the one pinned Desktop transport."""
    listener.settimeout(max(0.001, deadline - monotonic()))
    desktop, address = listener.accept()
    with desktop:
        require(address[0] == "127.0.0.1" and monotonic() < deadline)
        with socket.create_connection((remote, port), timeout=deadline - monotonic(),
                                      source_address=(local, 0)) as portal:
            peers = {desktop: portal, portal: desktop}
            remaining_bytes = 512 * 1024
            while peers:
                remaining = deadline - monotonic()
                require(remaining > 0)
                ready, _, _ = select(list(peers), [], [], remaining)
                require(ready)
                for source in ready:
                    target = peers[source]
                    chunk = source.recv(16384)
                    if not chunk:
                        target.shutdown(socket.SHUT_WR)
                        del peers[source]
                        continue
                    remaining_bytes -= len(chunk)
                    require(remaining_bytes >= 0 and deadline > monotonic())
                    target.settimeout(deadline - monotonic())
                    target.sendall(chunk)


@contextmanager
def desktop_app_tls(folder, *, channel=False, owned_sync=False):
    """Use Desktop's existing TLS authorization over the fixed HAOS app link."""
    folder = _paths(folder)
    binding, credential = _metadata(folder, channel=channel)
    require(type(owned_sync) is bool and (not owned_sync or (channel is True
            and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")))
    port = OWNED_SYNC_PORT if owned_sync else PORT
    local, remote = _address(CHANNEL_DESKTOP if channel else DESKTOP), _address(CHANNEL_PORTAL if channel else PORTAL)
    require(local != remote)
    for name in ("app.key", "app.pem", "ca.pem"):
        _private(folder / name)
    # Ephemeral port pin for this connection only. Never opens a new trust
    # boundary: the relay cannot see plaintext or mint either certificate.
    with tempfile.TemporaryDirectory(prefix="d19-synthetic-haos-") as work, socket.socket() as listener:
        base = Path(work)
        path = base / "admin.key"
        secret = secrets.token_bytes(32)
        _write(path, secret)
        desktop = DesktopPeerStore(base, admin_key_file=path, deadlines=DesktopDeadlineBook())
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        local_binding = LocalBinding(binding.desktop_id, binding.portal_id, binding.epoch_id,
            credential, binding.desktop_pin, binding.portal_pin, listener.getsockname()[1],
            contract_version=V2)
        nonce, expiry = desktop.prepare_admin()
        proof = hmac.digest(secret, admin_message("pair", local_binding, nonce, expiry, None, None, None), "sha256")
        desktop.provision(local_binding, nonce=nonce, deadline=expiry, signature=proof)
        del proof, secret
        deadline = monotonic() + 10
        with ThreadPoolExecutor(max_workers=1) as pool:
            pump = pool.submit(_relay, listener, local, remote, deadline, port=port)
            with desktop.open_transport(credential, ca_file=folder / "ca.pem",
                    cert_file=folder / "app.pem", key_file=folder / "app.key") as link:
                yield desktop, link, credential
            pump.result(timeout=max(0.01, deadline - monotonic()))


@contextmanager
def _portal_listener(local, idle_timeout, *, port=PORT):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((local, port))
        listener.listen(1)
        listener.settimeout(idle_timeout)
        yield listener


@contextmanager
def portal_app_tls(folder, *, on_ready=None, idle_timeout=8, channel=False, _listener=None, owned_sync=False):
    """Portal's bound TLS accepts only its paired peer on its internal app IP."""
    folder = _paths(folder)
    binding, credential = _metadata(folder, channel=channel)
    require(type(owned_sync) is bool and (not owned_sync or (channel is True
            and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")))
    port = OWNED_SYNC_PORT if owned_sync else PORT
    local, remote = _address(CHANNEL_PORTAL if channel else PORTAL), _address(CHANNEL_DESKTOP if channel else DESKTOP)
    require(local != remote)
    for name in ("app.key", "app.pem", "ca.pem"):
        _private(folder / name)
    tls = BoundPortalTLS(ca_file=folder / "ca.pem", cert_file=folder / "app.pem",
                         key_file=folder / "app.key")
    with ExitStack() as stack:
        if _listener is None:
            listener = stack.enter_context(_portal_listener(local, idle_timeout, port=port))
        else:
            require(channel and type(_listener) is socket.socket and _listener.getsockname() == (local, port)
                    and _listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1)
            listener = _listener
        if on_ready is not None:
            on_ready()
        raw, address = listener.accept()
        with raw:
            require(address[0] == remote)
            raw.settimeout(6)
            with tls.wrap(raw, binding=binding, credential_id=credential) as link:
                yield tls, link, binding, credential


def _versioned_mode(channel, marker, negotiated_version):
    """The role-owned version check is opt-in only on the private V2 channel."""
    require(type(negotiated_version) is bool)
    if negotiated_version:
        require(channel is True and marker is None
                and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")
    return negotiated_version


def _desktop_marker_round(store, desktop, link, credential):
    from scripts.ltm2_fictional_pair_marker import negotiate_haos_beta_marker

    outbox = store._desktop_outbox
    with store.lock, outbox.lock:
        def observed():
            require(outbox.active is None and not outbox.db.in_transaction)
            return outbox.verify()

        marker = negotiate_haos_beta_marker("desktop", link, local_journal=observed,
                    authorize=lambda: desktop.authorize_transport(link, credential))
        outbox._fixture_marker = marker.participant("desktop")
    return marker


def _portal_marker_round(inbox, link):
    from portal.assignment_inbox import _mark, _read_guard
    from portal.storage import _slot_lock
    from scripts.ltm2_fictional_pair_marker import negotiate_haos_beta_marker

    # The outer transport check records the clock high-water mark. Inside
    # the slot lock, reuse the locked check instead of opening a nested writer.
    inbox._live_transport(link)
    with _slot_lock(inbox.path.parent), inbox._db() as db:
        db.execute("BEGIN")
        try:
            def observed():
                require(not os.path.lexists(inbox.pending))
                mark = _read_guard(inbox.guard)
                require(mark == _mark(db) and mark["status"] == "committed")
                inbox._identity(db, mark["state"])
                return mark

            marker = negotiate_haos_beta_marker("portal", link, local_journal=observed,
                        authorize=lambda: inbox._transport(db, link))
            inbox._fixture_marker = marker.participant("portal")
        finally:
            db.rollback()
    return marker


_LOCAL_EVIDENCE_MAGIC = b"LTMEVID\x01"
_LOCAL_EVIDENCE_LIMIT = {b"O": 128 * 1024, b"R": 16 * 1024, b"C": 1,
                         b"Q": 32, b"A": 16 * 1024, b"T": 128 * 1024}


def _local_evidence_frame(link, kind, payload=None):
    """Private fixture envelope, separate from the strict A05 HTTP exchange.

    Only used after live pairing and independent version verification. No
    browser or Supervisor input can select this path. Frame bounds are
    distinct for the journal offer, committed receipt, and stream turn.
    """
    cap = _LOCAL_EVIDENCE_LIMIT[kind]
    head = _LOCAL_EVIDENCE_MAGIC + kind
    deadline = monotonic() + 2
    if payload is not None:
        require(type(payload) is bytes and 0 < len(payload) <= cap)
        link.settimeout(2)
        link.sendall(head + len(payload).to_bytes(4, "big") + payload)
        return None

    def read_exact(size):
        data = bytearray()
        while len(data) < size:
            remaining = deadline - monotonic()
            require(remaining > 0)
            link.settimeout(remaining)
            part = link.recv(size - len(data))
            require(part)
            data.extend(part)
        return bytes(data)

    require(read_exact(len(head)) == head)
    length = int.from_bytes(read_exact(4), "big")
    require(0 < length <= cap)
    return read_exact(length)


def _send_account_scope(link, *, read_scope, authorize):
    """Send only the current acknowledged account material over the live link."""
    authorize()
    challenge = _local_evidence_frame(link, b"Q")
    require(len(challenge) == 32)
    scope = read_scope()
    message = _pack({
        "challenge":challenge.hex(), "event":scope.event.decode("utf-8"),
        "stream":scope.stream_id, "watermark":scope.delivered_sequence,
        "commit":scope.delivered_commit_id,
    })
    authorize()
    _local_evidence_frame(link, b"A", message)
    require(_local_evidence_frame(link, b"Q") == challenge)
    authorize()
    require(read_scope() == scope)
    return True


def _receive_account_scope(inbox, link):
    """Prove correlation once. Do not start a session, renew expiry or mutate data."""
    inbox._live_transport(link)
    challenge = secrets.token_bytes(32)
    _local_evidence_frame(link, b"Q", challenge)
    raw = _local_evidence_frame(link, b"A")
    data = json.loads(raw)
    require(type(data) is dict and data.keys() == {"challenge","event","stream","watermark","commit"}
            and _pack(data) == raw and data["challenge"] == challenge.hex()
            and type(data["event"]) is str)
    require(inbox.verify_committed_account_scope(data["event"].encode("utf-8"),stream_id=data["stream"],
                watermark=data["watermark"],delivery_commit=data["commit"],connection=link))
    inbox._live_transport(link)
    _local_evidence_frame(link, b"Q", challenge)


def desktop_check_delivered_account_scope(folder, *, owned_store, account_id, publisher_id, group_id,
                                          role, revision):
    """Use only the separately provisioned HAOS candidate and its private socket."""
    from desktop_directory import read_delivered_account_scope

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and owned_store is not None)
    folder = _paths(folder)
    _, expected = _metadata(folder, channel=True)
    with _desktop_exchange_store(None, None, owned_store=owned_store, versioned=True) as store:
        with desktop_app_tls(folder, channel=True, owned_sync=True) as (desktop, link, credential):
            require(credential == expected)

            def authorize():
                return desktop.authorize_transport(link, credential)

            def read_scope():
                return read_delivered_account_scope(store,account_id=account_id,publisher_id=publisher_id,
                    group_id=group_id,role=role,revision=revision)

            authorize()
            link.settimeout(2)
            link.sendall(b"A")
            _desktop_marker_round(store, desktop, link, credential)
            return _send_account_scope(link,read_scope=read_scope,authorize=authorize)


def _require_evidence_mode(first, second, *, owned):
    direct = first is None and second is None
    require((direct and owned) or (callable(first) and callable(second)))
    return direct


def portal_first_offer(folder, db_path, *, marker, desktop_stream, portal_stream,
                       receipt_key, read_offer, give_receipt, on_ready=None, on_issued=None, channel=False,
                       negotiated_version=False):
    """Adopt one reserved fictional card in the isolated app-owned D21 slot.

    The caller owns an independent marker and private handoff. Neither can
    be provided by the wire request or by the Supervisor's user options.
    """
    from portal.assignment_inbox import HAOS_PAIRED_FICTIONAL_SLOT, SyntheticInbox
    from scripts.ltm2_fictional_a05_exchange import receive_exchange
    from scripts.ltm2_fictional_pair_marker import PairMarker

    folder = _paths(folder)
    path = Path(db_path)
    versioned = _versioned_mode(channel, marker, negotiated_version)
    require((versioned or type(marker) is PairMarker) and not path.is_relative_to(folder))
    # Browser work and any user interaction are outside this bounded connection.
    require(not versioned or on_issued is None)
    _safe_ancestors(path.parent)
    _private(path)
    _private(folder / "admin.pub")
    key = Ed25519PublicKey.from_public_bytes((folder / "admin.pub").read_bytes())
    registry = PairingRegistry(path, admin_public_key=key, deadlines=DeadlineBook())
    direct = _require_evidence_mode(read_offer, give_receipt,
                    owned=versioned and path.parent == HAOS_PAIRED_FICTIONAL_SLOT)
    with portal_app_tls(folder, on_ready=on_ready, channel=channel) as (tls, link, binding, credential):
        inbox = SyntheticInbox(path, registry, binding, credential, desktop_stream, portal_stream,
                               witness_key=receipt_key, tls=tls,
                               fixture_marker=None if versioned else marker.participant("portal"),
                               haos_fictional_slot=versioned and path.parent == HAOS_PAIRED_FICTIONAL_SLOT)
        inbox._live_transport(link)
        if versioned:
            marker = _portal_marker_round(inbox, link)
        offers = []
        request, response = receive_exchange(link, inbox, committed_offer=_local_evidence_frame(link, b"O") if direct else read_offer(),
                                            marker=marker, offer_observer=offers.append, authority=(CHANNEL_PORTAL if channel else PORTAL).encode(),
                                            allow_beta_actor=channel)
        if on_issued is not None:
            with marker.desktop_offer(offers[0].snapshot["state"]):
                on_issued(inbox, link, offers[0])
        if direct:
            # Do not let the next frame enter A05's HTTP response reader.
            require(_local_evidence_frame(link, b"C") == b"1")
        if versioned:
            # The Portal journal may have advanced. Verify fresh exact
            # pointers before Desktop is allowed to adopt the receipt.
            _portal_marker_round(inbox, link)
        receipt = inbox.committed_receipt(request, response, connection=link)
        if direct:
            inbox._live_transport(link)
            _local_evidence_frame(link, b"R", _pack(receipt))
        else:
            give_receipt(receipt)
        return offers[0]


def portal_return_poll(folder, *, original, marker, receipt_key, read_offer, give_receipt, on_ready=None, channel=False):
    """Serve the return poll without extending the original card proof lifetime."""
    from portal.assignment_inbox import SyntheticInbox
    from scripts.ltm2_fictional_a05_exchange import receive_exchange
    from scripts.ltm2_fictional_pair_marker import PairMarker
    from scripts.ltm2_fictional_sync_witness import CommittedSource

    require(type(original) is CommittedSource and type(marker) is PairMarker)
    original.check()
    with portal_app_tls(folder, on_ready=on_ready, channel=channel) as (tls, link, binding, credential):
        require((binding, credential) == (original.binding, original.credential_id))
        inbox = SyntheticInbox(original._registry.path, original._registry, binding, credential,
            original.desktop_stream, original.portal_stream, witness_key=receipt_key, tls=tls,
            fixture_marker=marker.participant("portal"))
        inbox._live_transport(link)
        request, response = receive_exchange(link, inbox, committed_offer=read_offer(),
            original_offer=original, marker=marker, authority=(CHANNEL_PORTAL if channel else PORTAL).encode(),
            allow_beta_actor=channel)
        give_receipt(inbox.committed_poll_receipt(request, response, connection=link))


def portal_resume_pending_return(folder, *, db_path, marker, desktop_stream, portal_stream,
                                 receipt_key, read_offer, give_receipt, on_ready=None, channel=False,
                                 negotiated_version=False):
    """Poll a previously committed fictional return after reopening the Portal app."""
    from portal.assignment_inbox import HAOS_PAIRED_FICTIONAL_SLOT, SyntheticInbox
    from scripts.ltm2_fictional_a05_exchange import receive_exchange
    from scripts.ltm2_fictional_pair_marker import PairMarker

    versioned = _versioned_mode(channel, marker, negotiated_version)
    require(channel is True and (versioned or type(marker) is PairMarker))
    folder, path = _paths(folder), Path(db_path)
    require(not path.is_relative_to(folder))
    _safe_ancestors(path.parent)
    _private(path)
    _private(folder / "admin.pub")
    key = Ed25519PublicKey.from_public_bytes((folder / "admin.pub").read_bytes())
    registry = PairingRegistry(path, admin_public_key=key, deadlines=DeadlineBook())
    direct = _require_evidence_mode(read_offer, give_receipt,
                    owned=versioned and path.parent == HAOS_PAIRED_FICTIONAL_SLOT)
    with portal_app_tls(folder, on_ready=on_ready, channel=True) as (tls, link, binding, credential):
        inbox = SyntheticInbox(path, registry, binding, credential, desktop_stream, portal_stream,
                               witness_key=receipt_key, tls=tls,
                               fixture_marker=None if versioned else marker.participant("portal"),
                               haos_fictional_slot=versioned and path.parent == HAOS_PAIRED_FICTIONAL_SLOT)
        if versioned:
            marker = _portal_marker_round(inbox, link)
        request, response = receive_exchange(link, inbox, committed_offer=_local_evidence_frame(link, b"O") if direct else read_offer(), marker=marker,
            authority=CHANNEL_PORTAL.encode(), allow_beta_actor=True, resume_terminal_return=True)
        if direct:
            require(_local_evidence_frame(link, b"C") == b"1")
        if versioned:
            _portal_marker_round(inbox, link)
        receipt = inbox.committed_poll_receipt(request, response, connection=link)
        if direct:
            inbox._live_transport(link)
            _local_evidence_frame(link, b"R", _pack(receipt))
        else:
            give_receipt(receipt)


_HAOS_ACTIVE_FICTIONAL_DESKTOP = Path("/data/ltm-2.0-beta-fictional/workspace")
_HAOS_OWNED_CARD_DESKTOP = Path("/data/ltm-haos-owned-card-desktop/workspace")


@contextmanager
def _desktop_exchange_store(root, participant, *, owned_store, versioned, owned_card_profile=False):
    require(type(owned_card_profile) is bool and (not owned_card_profile or owned_store is not None))
    if owned_store is None:
        with closing(open_fixture(root, contract_version=V2, fixture_marker=participant)) as store:
            yield store
        return
    # Bind an existing app-owned guard, not a second Store or a path received
    # from a caller. Bind the live marker for this operation only; an expired
    # socket's marker must not escape into the app's general workspace.
    if owned_card_profile:
        from portal.haos_deployment import isolated_owned_login_image

        require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_login_image())
    expected_root = _HAOS_OWNED_CARD_DESKTOP if owned_card_profile else _HAOS_ACTIVE_FICTIONAL_DESKTOP
    require(versioned and type(owned_store) is Store
            and owned_store.root == expected_root
            and owned_store._desktop_outbox is not None
            and owned_store._desktop_outbox.contracts.version == V2)
    _private(owned_store.root, directory=True)
    outbox = owned_store._desktop_outbox
    with owned_store.lock, outbox.lock:
        previous = outbox._fixture_marker
        require(callable(previous))
        try:
            yield owned_store
        finally:
            outbox._fixture_marker = previous


def desktop_first_offer(folder, *, marker, receipt_key, give_offer, read_receipt, channel=False,
                        negotiated_version=False, owned_store=None):
    """Send and durably acknowledge the first card in the opted-in journal."""
    from distrikt.app.assignment_sync import accept_synthetic_ack, prepare_synthetic_exchange
    from scripts.ltm2_fictional_a05_exchange import capture_first_offer, send_exchange
    from scripts.ltm2_fictional_pair_marker import DesktopPipeMarker, PairMarker

    folder = _paths(folder)
    versioned = _versioned_mode(channel, marker, negotiated_version)
    require(versioned or type(marker) in (PairMarker, DesktopPipeMarker))
    direct = _require_evidence_mode(give_offer, read_receipt,
                    owned=versioned and owned_store is not None)
    binding, expected = _metadata(folder, channel=channel)
    root = folder / "journal"
    if owned_store is None:
        _private(root, directory=True)
    participant = None if versioned else marker.participant("desktop")
    with _desktop_exchange_store(root, participant, owned_store=owned_store, versioned=versioned) as store:
        with desktop_app_tls(folder, channel=channel, owned_sync=direct) as (desktop, link, credential):
            require(credential == expected)
            if direct:
                desktop.authorize_transport(link, credential)
                link.settimeout(2)
                link.sendall(b"O")
            if versioned:
                _desktop_marker_round(store, desktop, link, credential)
            raw = capture_first_offer(store, desktop, link, credential,
                                      beta_receipt_key=receipt_key if channel else None)
            offer = json.loads(raw)
            state = offer["state"]
            outbox = store._desktop_outbox
            with outbox.lock:
                require(outbox.verify() == state)
                portal_stream, _ = delivery_config(outbox.db)
                batch = journal_batch(outbox.db, state, 1, 3)
            message = _message(binding, {"state": state, "inbound": ()}, portal_stream)
            body = {"receive_after": {"stream_id": portal_stream, "sequence": 0},
                    "max_events": 3, "batch": batch}
            request = _pack(dict(message, endpoint="/v1/sync/exchange", body=body,
                                 payload_sha256=sha256(_pack(body)).hexdigest()))
            attempt = prepare_synthetic_exchange(store, desktop, link, credential, request,
                                                 witness_key=receipt_key)
            if direct:
                desktop.authorize_transport(link, credential)
                _local_evidence_frame(link, b"O", raw)
            else:
                give_offer(raw)
            response = send_exchange(link, request, authority=(CHANNEL_PORTAL if channel else PORTAL).encode())
            if direct:
                _local_evidence_frame(link, b"C", b"1")
            if versioned:
                _desktop_marker_round(store, desktop, link, credential)
            if direct:
                evidence = _local_evidence_frame(link, b"R")
                receipt = json.loads(evidence)
                require(type(receipt) is dict and _pack(receipt) == evidence)
            else:
                receipt = read_receipt()
            accept_synthetic_ack(attempt, response, receipt)
            return json.loads(response)["result"]["ack"]["commit_id"]


def desktop_send_targeted_card(folder, *, owned_store, receipt_key):
    """Send an already reserved, recipient-bound card on the private beta link.

    There is no automatic resend: an ambiguous response leaves the existing
    reservation in its current state. Only the exact guard-backed receipt
    advances Desktop's delivery watermark.
    """
    from distrikt.app.assignment_sync import (accept_synthetic_ack,
        prepare_targeted_synthetic_exchange, read_targeted_synthetic_offer)
    from portal.haos_targeted_reservation import decode_targeted_offer
    from scripts.ltm2_fictional_a05_exchange import capture_first_targeted_source, send_exchange

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and owned_store is not None)
    folder = _paths(folder)
    binding, expected = _metadata(folder, channel=True)
    with _desktop_exchange_store(None, None, owned_store=owned_store, versioned=True) as store:
        with desktop_app_tls(folder, channel=True, owned_sync=True) as (desktop, link, credential):
            require(credential == expected)
            desktop.authorize_transport(link, credential)
            link.settimeout(2)
            link.sendall(b"T")
            _desktop_marker_round(store, desktop, link, credential)
            offer = read_targeted_synthetic_offer(store,desktop,link,credential)
            _, batch = decode_targeted_offer(offer)
            source = capture_first_targeted_source(store,desktop,link,credential,offer,receipt_key=receipt_key)
            outbox = store._desktop_outbox
            with outbox.lock:
                state = outbox.verify()
                portal_stream, _ = delivery_config(outbox.db)
            message = _message(binding, {"state":state,"inbound":()}, portal_stream)
            body = {"receive_after":{"stream_id":portal_stream,"sequence":0},"max_events":3,"batch":batch}
            request = _pack(dict(message,endpoint="/v1/sync/exchange",body=body,
                                 payload_sha256=sha256(_pack(body)).hexdigest()))
            attempt = prepare_targeted_synthetic_exchange(store,desktop,link,credential,request,offer,
                                                          witness_key=receipt_key)
            desktop.authorize_transport(link, credential)
            _local_evidence_frame(link, b"T", offer)
            _local_evidence_frame(link, b"O", source)
            response = send_exchange(link,request,authority=CHANNEL_PORTAL.encode())
            _local_evidence_frame(link, b"C", b"1")
            _desktop_marker_round(store,desktop,link,credential)
            raw = _local_evidence_frame(link, b"R")
            receipt = json.loads(raw)
            require(type(receipt) is dict and _pack(receipt) == raw)
            return accept_synthetic_ack(attempt,response,receipt)


def desktop_return_poll(folder, *, marker, receipt_key, give_offer, read_receipt, channel=False,
                        negotiated_version=False, owned_store=None, targeted=False, owned_card_profile=False):
    """Adopt Portal's witnessed return in the isolated Desktop journal."""
    from distrikt.app.desktop_inbox import adopt_portal_poll, prepare_portal_poll
    from scripts.ltm2_fictional_a05_exchange import capture_first_offer, send_exchange
    from scripts.ltm2_fictional_pair_marker import DesktopPipeMarker, PairMarker

    folder = _paths(folder)
    versioned = _versioned_mode(channel, marker, negotiated_version)
    require(versioned or type(marker) in (PairMarker, DesktopPipeMarker))
    direct = _require_evidence_mode(give_offer, read_receipt,
                    owned=versioned and owned_store is not None)
    require(type(targeted) is bool and (not targeted or direct and versioned)
            and type(owned_card_profile) is bool)
    if owned_card_profile:
        from portal.haos_deployment import isolated_owned_cards_image

        require(isolated_owned_cards_image() and targeted and owned_store is not None)
    binding, expected = _metadata(folder, channel=channel)
    root = folder / "journal"
    if owned_store is None:
        _private(root, directory=True)
    participant = None if versioned else marker.participant("desktop")
    with _desktop_exchange_store(root, participant, owned_store=owned_store, versioned=versioned,
                                 owned_card_profile=owned_card_profile) as store:
        with desktop_app_tls(folder, channel=channel, owned_sync=direct) as (desktop, link, credential):
            require(credential == expected)
            if direct:
                desktop.authorize_transport(link, credential)
                link.settimeout(2)
                link.sendall(b"R")
            if versioned:
                _desktop_marker_round(store, desktop, link, credential)
            offer = None
            if owned_card_profile:
                from distrikt.app.assignment_sync import read_acknowledged_owned_card_fixture,capture_synthetic_snapshot

                offer = read_acknowledged_owned_card_fixture(store,desktop,link,credential)
                raw = _pack(capture_synthetic_snapshot(store,desktop,link,credential,
                                                      targeted=offer,owned_card_profile=True))
            elif targeted:
                from distrikt.app.assignment_sync import read_acknowledged_targeted_fixture
                from scripts.ltm2_fictional_a05_exchange import capture_first_targeted_source

                offer = read_acknowledged_targeted_fixture(store,desktop,link,credential)
                raw = capture_first_targeted_source(store,desktop,link,credential,offer,receipt_key=receipt_key)
            else:
                raw = capture_first_offer(store,desktop,link,credential,
                                          beta_receipt_key=receipt_key if channel else None)
            state = json.loads(raw)["state"]
            outbox = store._desktop_outbox
            with outbox.lock:
                require(outbox.verify() == state)
                portal_stream, _ = delivery_config(outbox.db)
            message = _message(binding, {"state": state, "inbound": ()}, portal_stream)
            body = {"receive_after": {"stream_id": portal_stream, "sequence": 0}, "max_events": 3}
            request = _pack(dict(message, endpoint="/v1/sync/exchange", body=body,
                                 payload_sha256=sha256(_pack(body)).hexdigest()))
            poll = prepare_portal_poll(store, desktop, link, credential, request, witness_key=receipt_key)
            if direct:
                desktop.authorize_transport(link, credential)
                if offer is not None:
                    _local_evidence_frame(link,b"T",offer)
                _local_evidence_frame(link, b"O", raw)
            else:
                give_offer(raw)
            response = send_exchange(link, request, authority=(CHANNEL_PORTAL if channel else PORTAL).encode())
            if direct:
                _local_evidence_frame(link, b"C", b"1")
            if versioned:
                _desktop_marker_round(store, desktop, link, credential)
            if direct:
                evidence = _local_evidence_frame(link, b"R")
                receipt = json.loads(evidence)
                require(type(receipt) is dict and _pack(receipt) == evidence)
            else:
                receipt = read_receipt()
            return adopt_portal_poll(poll, response, receipt)


def portal_once(folder, *, idle_timeout=12, bound=False, channel=False, on_ready=None, _listener=None):
    """Listen only on the resolved local app address, never wildcard/Ingress."""
    folder = _paths(folder)
    require((not channel or bound) and (_listener is None or channel))
    binding, credential = _metadata(folder, channel=channel)
    # This is intentionally a disposable copy, not a persistent HAOS data
    # adapter. The shipped Portal runtime cannot adopt it as an active slot.
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="ltm-portal-b08-") as work, ExitStack() as stack:
        path = Path(work) / "portal.sqlite3"
        _private(folder / "portal.sqlite3")
        _write(path, (folder / "portal.sqlite3").read_bytes())
        key = Ed25519PublicKey.from_public_bytes((folder / "admin.pub").read_bytes())
        registry = PairingRegistry(path, admin_public_key=key, deadlines=DeadlineBook())
        _paired_registry(registry, binding, credential)
        if bound:
            tls, link, peer_binding, peer_credential = stack.enter_context(portal_app_tls(folder,
                on_ready=on_ready if on_ready is not None else lambda: print("peer_listening", flush=True),
                idle_timeout=idle_timeout, channel=channel, _listener=_listener))
            require((peer_binding, peer_credential) == (binding, credential))
            def authorized():
                return registry.transport_binding(link,
                    local_pin=tls.local_pin(link, binding=binding, credential_id=credential,
                                            registry_now=registry.clock()), binding=binding) == credential
            require(authorized())
        else:
            local, remote = _address(PORTAL), _address(DESKTOP)
            require(local != remote)
            listener = stack.enter_context(socket.socket())
            listener.bind((local, PORT))
            listener.listen(2)
            listener.settimeout(idle_timeout)
            print("peer_listening", flush=True)
            raw, _ = listener.accept()
            link = stack.enter_context(_tls(raw, True, folder, binding, local, remote, monotonic() + 8))
        start = registry.clock()
        window = registry.deadlines.capture(start, int(start) + 8)
        http = h11.Connection(h11.SERVER, max_incomplete_event_size=4096)
        headers, request = _frame(link, http, h11.Request)
        message = _check_envelope(request)
        _paired_registry(registry, binding, credential)
        require(headers.method == b"POST" and (message["endpoint"], message["installation_id"],
                message["peer_id"], message["security_epoch_id"]) ==
                (headers.target.decode(), *binding.identity()[:3]))
        registry.deadlines.check(window, registry.clock())
        if message["endpoint"] == HELLO:
            status = 503
            response = dict(contract_version=V2, request_id=message["request_id"],
                operation_id=message["operation_id"], endpoint=HELLO, status="rejected",
                error=dict(code="QUARANTINED", retryable=False, message="Peer request denied",
                           correlation_id=str(uuid4())))
            _validator(V2, definition="syncResponse").validate(response)
        else:
            status, response = 404, None
        if bound:
            require(authorized())
        _reply(http, link, status, response)
        checksum = sha256(request).hexdigest()
        exporter = None if bound else sha256(link.binding).hexdigest()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            require(not any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                            for table in ("d21_state", "assignments", "d21_inbox", "events")))
        return dict(profile=CHANNEL_PROFILE if channel else PROFILE, status=status, digest=checksum, exporter=exporter,
                    portal_domain_writes=False)


def serve_existing_channel(folder, *, stop=None, on_ready=None):
    """Keep the existing private HAOS peer contact available across restarts.

    Each accepted connection reopens the existing isolated certificate/capsule
    and performs a new bound HELLO. This does not open a write path or latch
    a successful contact as authorization.
    """
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")
    folder = _paths(folder)
    _metadata(folder, channel=True)
    for name in ("app.key", "app.pem", "ca.pem", "admin.pub", "portal.sqlite3"):
        _private(folder / name)
    stop = Event() if stop is None else stop
    ready = on_ready if on_ready is not None else lambda: None
    local, remote = _address(CHANNEL_PORTAL), _address(CHANNEL_DESKTOP)
    require(local != remote)
    with _portal_listener(local, 2, port=PORT) as listener:
        while not stop.is_set():
            try:
                portal_once(folder, bound=True, channel=True, on_ready=ready, _listener=listener)
            except (OSError, ValueError, h11.ProtocolError):
                # An idle or interrupted connection is not authority.
                # Preserve the listener, but rebuild the session every time.
                if stop.wait(.25):
                    break


def _seed_desktop_journal(root, binding):
    """Cold provision once, from the explicit fictional pairing capsule."""
    stream, portal_stream = str(uuid4()), str(uuid4())
    with closing(Store(root)) as unguarded:
        card = unguarded.mutate("card.save", {"number": "TEST-BRIDGE", "kind": "By",
            "name": "TEST-D21-HAOS-BRIDGE", "temporary": True})["id"]
        provision(unguarded, [(card, "desktop")], identity=(*binding.identity()[:3], stream),
                  delivery=(portal_stream, sha256(uuid4().bytes).hexdigest()), contract_version=V2)
    with closing(open_fixture(root, contract_version=V2)) as store:
        with store.transaction():
            store._desktop_outbox.stage_assignment(card, expected_revision=1,
                                                   paper_removed=True, auth_revision=None)


def prepare_journal(folder, *, channel=False):
    """Prepare a fresh durable Desktop journal offline; never repair or adopt data."""
    folder = _paths(folder)
    binding, _ = _metadata(folder, channel=channel)
    root = folder / "journal"
    require(not root.exists() and not root.is_symlink())
    _seed_desktop_journal(root, binding)


def _journal_request(root, binding, mode):
    with closing(open_fixture(root, contract_version=V2)) as store:
        outbox = store._desktop_outbox
        with outbox.lock:
            state = outbox.verify()
            require(state["stream_sequence"] == 3 and
                    (state["installation_id"], state["peer_id"], state["security_epoch_id"]) ==
                    binding.identity()[:3])
            portal_stream, _ = delivery_config(outbox.db)
            message = _message(binding, {"state": state, "inbound": ()}, portal_stream)
            if mode == "write":
                body = {"receive_after": {"stream_id": portal_stream, "sequence": 0},
                        "max_events": 1, "batch": journal_batch(outbox.db, state, 1, 3)}
                message = dict(message, endpoint="/v1/sync/exchange", body=body,
                               payload_sha256=sha256(_pack(body)).hexdigest())
            return message


def durable_hello(folder, *, channel=False):
    """Build a HELLO from the same sealed app journal across process restarts."""
    folder = _paths(folder)
    binding, _ = _metadata(folder, channel=channel)
    root = folder / "journal"
    _private(root, directory=True)
    return _journal_request(root, binding, "hello")


def desktop_once(folder, mode, *, scratch_parent=None, durable=False, bound=False, channel=False):
    folder = _paths(folder)
    require(not channel or bound)
    binding, _ = _metadata(folder, channel=channel)
    endpoint = HELLO if mode == "hello" else "/v1/sync/exchange"
    require(not bound or (durable and mode == "hello"))
    if durable:
        require(mode == "hello")
        message = durable_hello(folder, channel=channel)
    else:
        # Legacy, disposable protocol probe only; the HAOS app uses the sealed journal.
        with tempfile.TemporaryDirectory(dir=scratch_parent) as work:
            root = Path(work) / "data"
            _seed_desktop_journal(root, binding)
            message = _journal_request(root, binding, mode)
    request = _pack(message)
    _check_envelope(request)
    deadline = monotonic() + 8
    with ExitStack() as stack:
        if bound:
            desktop, link, credential = stack.enter_context(desktop_app_tls(folder, channel=channel))
            desktop.authorize_transport(link, credential)
        else:
            local, remote = _address(DESKTOP), _address(PORTAL)
            require(local != remote)
            raw = socket.create_connection((remote, PORT), timeout=8, source_address=(local, 0))
            link = stack.enter_context(_tls(raw, False, folder, binding, local, remote, deadline))
        http = h11.Connection(h11.CLIENT)
        for event in (h11.Request(method=b"POST", target=endpoint.encode(), headers=[
                        (b"host", PORTAL.encode()), (b"content-length", str(len(request)).encode())]),
                      h11.Data(data=request), h11.EndOfMessage()):
            link.sendall(http.send(event))
        response, payload = _frame(link, http, h11.Response)
        if mode == "hello":
            data = json.loads(payload)
            require(response.status_code == 503 and _validator(V2, definition="syncResponse").is_valid(data)
                    and data["status"] == "rejected" and data["error"]["code"] == "QUARANTINED"
                    and all(data[k] == message[k] for k in ("request_id", "operation_id", "endpoint")))
        else:
            require(response.status_code == 404 and not payload)
        if bound:
            desktop.authorize_transport(link, credential)
        return dict(profile=CHANNEL_PROFILE if channel else PROFILE, status=response.status_code, digest=sha256(request).hexdigest(),
                    exporter=None if bound else sha256(link.binding).hexdigest())


def channel_probe(capsule):
    """F31 can distinguish its authenticated peer from mere reachability."""
    try:
        observation = desktop_once(capsule, "hello", durable=True, bound=True, channel=True)
        if observation.get("profile") == CHANNEL_PROFILE and observation.get("status") == 503:
            return "fixture_quarantined"
    except (OSError, ValueError, ImportError, KeyError, TypeError):
        pass
    return "unverified"


def check(a, b, status):
    require(a["profile"] == b["profile"] == PROFILE and a["status"] == b["status"] == status
            and a["digest"] == b["digest"] and a["portal_domain_writes"] is False)
    require_same(bytes.fromhex(a["exporter"]), bytes.fromhex(b["exporter"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--existing-channel", action="store_true")
    parser.add_argument("role", choices=("prepare", "prepare-journal", "portal", "portal-service", "desktop", "check"))
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--mode", choices=("hello", "write"), default="hello")
    args = parser.parse_args()
    if args.role == "prepare":
        prepare(*args.paths, channel=args.existing_channel)
    elif args.role == "prepare-journal":
        prepare_journal(*args.paths, channel=args.existing_channel)
    elif args.role == "portal-service":
        require(args.existing_channel and len(args.paths) == 1 and args.mode == "hello")
        serve_existing_channel(args.paths[0])
    elif args.role == "check":
        check(*(json.loads(path.read_text().splitlines()[-1]) for path in args.paths),
              status=503 if args.mode == "hello" else 404)
    else:
        print(json.dumps(portal_once(*args.paths, bound=args.existing_channel, channel=args.existing_channel) if args.role == "portal" else
                         desktop_once(*args.paths, mode=args.mode, durable=args.existing_channel,
                                      bound=args.existing_channel, channel=args.existing_channel), sort_keys=True))
