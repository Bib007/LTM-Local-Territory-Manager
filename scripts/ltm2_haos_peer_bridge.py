"""HAOS-shaped two-app private candidate peer transport; never a sync writer."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from ipaddress import ip_address, ip_network
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
from time import monotonic
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.x509.oid import ExtendedKeyUsageOID
import h11

from distrikt.app.desktop_outbox import delivery_config, journal_batch
from portal.access_policy import require
from portal.card_assignments import _pack
from portal.contract_version import V2
from portal.peer_deadlines import DeadlineBook
from portal.peer_listener import _reply, _validator
from portal.peer_pairing import Binding, PairingRegistry
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_fictional_exporter_hello import HELLO, _check_envelope, _frame, _paired_registry
from scripts.ltm2_v2_peer_process_probe import _message
from scripts.ltm2_fictional_tls_exporter import _channel, require_same
from scripts.ltm2_v2_fictional_certificates import _authority, _leaf
from scripts.ltm2_v2_fictional_pair import pair_trial

PORTAL = "local-ltm-portal-fixture-beta1"
DESKTOP = "local-ltm-desktop-fixture-beta1"
PORT = 9243
NETWORK = ip_network("172.30.32.0/23")
PROFILE = "ltm-2.0-fictional-haos-peer-1"
_RESERVED = ("172.30.32.1", "172.30.32.2", "172.30.32.3")


def _address(host, lookup=socket.getaddrinfo):
    require(host in (PORTAL, DESKTOP))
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


def _metadata(folder):
    folder = _paths(folder)
    path = folder / "peer.json"
    _private(path)
    data = json.loads(path.read_bytes())
    require(set(data) == {"profile", "binding", "credential"} and data["profile"] == PROFILE)
    return Binding(**data["binding"]).checked(), data["credential"]


def _write(path, raw):
    with path.open("xb") as file:
        path.chmod(0o600)
        file.write(raw)


def prepare(portal, desktop):
    """Provision exclusively fictional offline CI artifacts, one key per app."""
    portal, desktop = _paths(portal), _paths(desktop)
    require(portal != desktop and not any(portal.iterdir()) and not any(desktop.iterdir()))
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        now = datetime.now(timezone.utc)
        ca, signer, bundle = _authority(folder, "haos-peer", now)
        dcert, dkey = _leaf(folder, "desktop", ca, signer, now, x509.DNSName(DESKTOP),
                             ExtendedKeyUsageOID.CLIENT_AUTH)
        pcert, pkey = _leaf(folder, "portal", ca, signer, now, x509.DNSName(PORTAL),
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
                _write(target / "peer.json", _pack(dict(profile=PROFILE, binding=vars(binding),
                                                        credential=credential)))


def _tls(raw, server, folder, binding, local, remote, deadline):
    local_pin, peer_pin = ((binding.portal_pin, binding.desktop_pin) if server
                          else (binding.desktop_pin, binding.portal_pin))
    return _channel(raw, server=server, ca_file=folder / "ca.pem", cert_file=folder / "app.pem",
                    key_file=folder / "app.key", expected_pin=bytes.fromhex(peer_pin),
                    local_pin=bytes.fromhex(local_pin), deadline=deadline,
                    _fixture_addresses=(local, remote, PORTAL))


def portal_once(folder, *, idle_timeout=12):
    """Listen only on the resolved local app address, never wildcard/Ingress."""
    folder = _paths(folder)
    binding, credential = _metadata(folder)
    local, remote = _address(PORTAL), _address(DESKTOP)
    require(local != remote)
    # This is intentionally a disposable copy, not a persistent HAOS data
    # adapter. The shipped Portal runtime cannot adopt it as an active slot.
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="ltm-portal-b08-") as work, socket.socket() as listener:
        path = Path(work) / "portal.sqlite3"
        _private(folder / "portal.sqlite3")
        _write(path, (folder / "portal.sqlite3").read_bytes())
        key = Ed25519PublicKey.from_public_bytes((folder / "admin.pub").read_bytes())
        registry = PairingRegistry(path, admin_public_key=key, deadlines=DeadlineBook())
        _paired_registry(registry, binding, credential)
        listener.bind((local, PORT))
        listener.listen(2)
        listener.settimeout(idle_timeout)
        print("peer_listening", flush=True)
        raw, _ = listener.accept()
        start = registry.clock()
        window = registry.deadlines.capture(start, int(start) + 8)
        with _tls(raw, True, folder, binding, local, remote, monotonic() + 8) as link:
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
            _reply(http, link, status, response)
            checksum = sha256(request).hexdigest()
            exporter = link.binding
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            require(not any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                            for table in ("d21_state", "assignments", "d21_inbox", "events")))
        return dict(profile=PROFILE, status=status, digest=checksum, exporter=sha256(exporter).hexdigest(),
                    portal_domain_writes=False)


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


def prepare_journal(folder):
    """Prepare a fresh durable Desktop journal offline; never repair or adopt data."""
    folder = _paths(folder)
    binding, _ = _metadata(folder)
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


def durable_hello(folder):
    """Build a HELLO from the same sealed app journal across process restarts."""
    folder = _paths(folder)
    binding, _ = _metadata(folder)
    root = folder / "journal"
    _private(root, directory=True)
    return _journal_request(root, binding, "hello")


def desktop_once(folder, mode, *, scratch_parent=None, durable=False):
    folder = _paths(folder)
    binding, _ = _metadata(folder)
    local, remote = _address(DESKTOP), _address(PORTAL)
    require(local != remote)
    endpoint = HELLO if mode == "hello" else "/v1/sync/exchange"
    if durable:
        require(mode == "hello")
        message = durable_hello(folder)
    else:
        # Legacy, disposable protocol probe only; the HAOS app uses the sealed journal.
        with tempfile.TemporaryDirectory(dir=scratch_parent) as work:
            root = Path(work) / "data"
            _seed_desktop_journal(root, binding)
            message = _journal_request(root, binding, mode)
    request = _pack(message)
    _check_envelope(request)
    deadline = monotonic() + 8
    raw = socket.create_connection((remote, PORT), timeout=8, source_address=(local, 0))
    with _tls(raw, False, folder, binding, local, remote, deadline) as link:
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
        return dict(profile=PROFILE, status=response.status_code, digest=sha256(request).hexdigest(),
                    exporter=sha256(link.binding).hexdigest())


def check(a, b, status):
    require(a["profile"] == b["profile"] == PROFILE and a["status"] == b["status"] == status
            and a["digest"] == b["digest"] and a["portal_domain_writes"] is False)
    require_same(bytes.fromhex(a["exporter"]), bytes.fromhex(b["exporter"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("role", choices=("prepare", "prepare-journal", "portal", "desktop", "check"))
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--mode", choices=("hello", "write"), default="hello")
    args = parser.parse_args()
    if args.role == "prepare":
        prepare(*args.paths)
    elif args.role == "prepare-journal":
        prepare_journal(*args.paths)
    elif args.role == "check":
        check(*(json.loads(path.read_text().splitlines()[-1]) for path in args.paths),
              status=503 if args.mode == "hello" else 404)
    else:
        print(json.dumps(portal_once(*args.paths) if args.role == "portal" else
                         desktop_once(*args.paths, mode=args.mode), sort_keys=True))
