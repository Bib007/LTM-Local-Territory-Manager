"""Private V2 Desktop-to-Portal hello across processes; no sync authority."""
import argparse


def _require_fictional_cli():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.parse_args()


# Reject a missing opt-in even when fixture-only imports are unavailable.
# Spawned peers load definitions as __mp_main__ and do not parse CLI flags.
if __name__ == "__main__":
    _require_fictional_cli()


from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from http.client import HTTPResponse
import json
import multiprocessing
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import tempfile
import threading
from uuid import uuid4

from cryptography import x509

from distrikt.app.assignment_sync import capture_synthetic_snapshot
from distrikt.app.peer_binding import DesktopPeerStore, LocalBinding, admin_message
from distrikt.app.peer_deadlines import DeadlineBook
from distrikt.app.peer_tls import connect_local_peer
from portal.card_assignments import _pack
from portal.config import LOOPBACK
from portal.contract_version import V2, fixture_contract
from portal.peer_listener import _Handler, _Server, _validator
from portal.peer_pairing import PairingRegistry
from portal.peer_tls import server_context
from portal.storage import DB_NAME, _check_files
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import pair_trial

HELLO = "/v1/sync/hello"


class _FixtureV2HelloHandler(_Handler):
    # This separate listener can only reject a V2 hello. It never mounts a
    # V2 handler in Portal and has no access to a D21 source or provider.
    contract_version = V2
    post_routes = frozenset({HELLO.encode("ascii")})
    get_routes = frozenset()


@contextmanager
def _listener(portal_path, registry, *, peer_ca, portal_cert, portal_key):
    path = Path(portal_path)
    if (type(registry) is not PairingRegistry or registry.path != path
            or path.name != DB_NAME or path.parent.parent != Path("/tmp").resolve()
            or not path.parent.name.startswith("ltm-portal-b08-")):
        raise ValueError("Only a disposable paired synthetic V2 Portal may be probed")
    _check_files(path, startup=True)
    with registry._transaction() as db:
        peer = registry._peer(db)
        if (fixture_contract(db) != V2 or peer is None or peer[3] != V2
                or not registry._active(db, registry._now())):
            raise ValueError("Expected the explicitly paired V2 fixture contract")
    context = server_context(ca_file=peer_ca, cert_file=portal_cert, key_file=portal_key)
    leaf = x509.load_pem_x509_certificate(portal_cert.read_bytes())
    # Port and host are not caller-configurable. Do not mount any socket here
    # when the existing synthetic pairing ceremony has not completed.
    with _Server((LOOPBACK, 0), _FixtureV2HelloHandler) as server:
        server.context, server.leaf, server.registry = context, leaf, registry
        server.validator = _validator(V2)
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()


def _message(bound, snapshot, portal_stream):
    state = snapshot["state"]
    head = state["stream_sequence"]
    body = {"state": {"guard": {"state": "intact", "guard_revision": state["guard_revision"],
                                "commit_watermark": state["commit_watermark"],
                                "journal_head_sha256": state["journal_head_sha256"]},
                      "outbound": {"stream_id": state["stream_id"], "sequence": head},
                      "inbound": {"stream_id": portal_stream, "sequence": len(snapshot["inbound"])}}}
    return {"contract_version": V2, "installation_id": bound.desktop_id, "peer_id": bound.portal_id,
            "security_epoch_id": bound.epoch_id, "request_id": str(uuid4()), "operation_id": str(uuid4()),
            "idempotency_key": str(uuid4()), "endpoint": HELLO,
            "occurred_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "body": body, "payload_sha256": sha256(_pack(body)).hexdigest()}


def _request(peer, message, *, endpoint=HELLO):
    raw = _pack(message)
    frame = (f"POST {endpoint} HTTP/1.1\r\nHost: {LOOPBACK}\r\nContent-Type: application/json\r\n"
             f"Content-Length: {len(raw)}\r\n\r\n").encode("ascii")
    peer.sendall(frame + raw)
    with HTTPResponse(peer) as response:
        response.begin()
        raw = response.read(4097)
        if len(raw) > 4096:
            raise RuntimeError("The transport probe exceeded its response budget")
        return response.status, json.loads(raw) if raw else None


def _desktop_worker(send, bound, *, peer_ca, desktop_cert, desktop_key, alternate_cert, alternate_key):
    """What goes over TLS is just A05 hello, never a writer or witness object."""
    try:
        with tempfile.TemporaryDirectory(prefix="d19-synthetic-desktop-child-") as work:
            folder = Path(work)
            admin = folder / "admin.key"
            key = secrets.token_bytes(32)
            with os.fdopen(os.open(admin, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
                file.write(key)
            desktop = DesktopPeerStore(folder, admin_key_file=admin, deadlines=DeadlineBook())
            nonce, deadline = desktop.prepare_admin()
            signed = hmac.digest(key, admin_message("pair", bound, nonce, deadline, None, None, None), "sha256")
            desktop.provision(bound, nonce=nonce, deadline=deadline, signature=signed)
            del key, signed
            args = dict(ca_file=peer_ca, cert_file=desktop_cert, key_file=desktop_key)
            wrong_pin = "0"*64 if bound.portal_pin != "0"*64 else "1"*64
            try:
                with connect_local_peer(port=bound.port, endpoint=LOOPBACK,
                                        expected_fingerprint=wrong_pin, **args):
                    raise RuntimeError("Desktop accepted the wrong Portal fingerprint")
            except ValueError:
                pass

            root = folder / "data"
            dstream, pstream = str(uuid4()), str(uuid4())
            with closing(Store(root)) as unguarded:
                card = unguarded.mutate("card.save", {"number": "TEST-D19-PROCESS",
                    "name": "TEST-D21-PROCESS", "temporary": True, "kind": "By"})["id"]
                provision(unguarded, [(card, "desktop")],
                          identity=(*bound.identity()[:3], dstream),
                          delivery=(pstream, sha256(secrets.token_bytes(32)).hexdigest()),
                          contract_version=V2)
            with closing(open_fixture(root, contract_version=V2)) as store:
                with store.transaction():
                    store._desktop_outbox.stage_assignment(card, expected_revision=1,
                                                            paper_removed=True, auth_revision=None)
                with desktop.open_transport(bound.credential_id, **args) as peer:
                    snapshot = capture_synthetic_snapshot(store, desktop, peer, bound.credential_id)
                    if len(snapshot["events"]) != 3 or peer.version() != "TLSv1.3":
                        raise RuntimeError("Expected a verified committed Desktop prefix")
                    message = _message(bound, snapshot, pstream)
                    _validator(V2).validate(message)
                    status, reply = _request(peer, message)
                    _validator(V2, definition="syncResponse").validate(reply)
                    if (status != 503 or reply["status"] != "rejected" or reply["error"]["code"] != "QUARANTINED"
                            or any(reply[k] != message[k] for k in ("request_id", "operation_id", "endpoint"))):
                        raise RuntimeError("Peer transport was not quarantined at independent authority")
                    if _request(peer, {**message, "payload_sha256": "0"*64}) != (400, None):
                        raise RuntimeError("Unexpected result for an invalid A05 body digest")
                    if _request(peer, {**message, "contract_version": "1.0.0"}) != (400, None):
                        raise RuntimeError("A V2 hello probe must reject a V1 contract")
                    code, rejected = _request(peer, {**message, "security_epoch_id": str(uuid4())})
                    if code != 403 or rejected["error"]["code"] != "FORBIDDEN":
                        raise RuntimeError("Unexpected result for another peer epoch")
                    if _request(peer, message, endpoint="/v1/sync/exchange") != (404, None):
                        raise RuntimeError("The hello-only probe accepted an exchange route")

            # A different valid certificate from the same isolated CA is
            # enough for TLS, but it does not match the durable D19 pair.
            with connect_local_peer(port=bound.port, endpoint=LOOPBACK,
                                    expected_fingerprint=bound.portal_pin, ca_file=peer_ca,
                                    cert_file=alternate_cert, key_file=alternate_key) as peer:
                code, rejected = _request(peer, message)
                if code != 403 or rejected["error"]["code"] != "FORBIDDEN":
                    raise RuntimeError("Portal accepted an unpaired Desktop certificate")

            anonymous = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            anonymous.minimum_version = ssl.TLSVersion.TLSv1_3
            anonymous.load_verify_locations(cafile=str(peer_ca))
            try:
                with socket.create_connection((LOOPBACK, bound.port), timeout=3) as raw:
                    with anonymous.wrap_socket(raw, server_hostname=LOOPBACK) as peer:
                        _request(peer, message)
            except (OSError, EOFError):
                # TLS may report refusal as an alert, reset or EOF.
                pass
            else:
                raise RuntimeError("Portal accepted a client without a TLS credential")
        send.send({"desktop_pid": os.getpid(), "committed_local_events": 3,
                   "portal_pin_checked": True, "portal_client_pin_checked": True,
                   "portal_required_client_certificate": True,
                   "paired_hello_received": True, "sync_authorized": False, "result": "QUARANTINED"})
    finally:
        send.close()


def run():
    with disposable_certificates(alternate_desktop=True) as credentials, pair_trial(**{
        key: credentials[key] for key in ("desktop_cert", "desktop_key", "portal_cert", "portal_key")
    }) as (path, registry, binding, credential):
        with _listener(path, registry, **{
            key: credentials[key] for key in ("peer_ca", "portal_cert", "portal_key")
        }) as port:
            bound = LocalBinding(binding.desktop_id, binding.portal_id, binding.epoch_id, credential,
                                 binding.desktop_pin, binding.portal_pin, port, contract_version=V2).checked()
            context = multiprocessing.get_context("spawn")
            receive, send = context.Pipe(duplex=False)
            proc = context.Process(target=_desktop_worker, args=(send, bound), kwargs={
                key: credentials[key] for key in ("peer_ca", "desktop_cert", "desktop_key",
                                                   "alternate_cert", "alternate_key")
            }, name="ltm-fixture-desktop")
            try:
                proc.start()
                send.close()
                if not receive.poll(20):
                    raise RuntimeError("Synthetic Desktop process timed out")
                try:
                    result = receive.recv()
                except EOFError:
                    proc.join(3)
                    raise RuntimeError("The synthetic Desktop process returned no result") from None
                proc.join(3)
                if proc.exitcode != 0 or result.pop("desktop_pid") != proc.pid or proc.pid == os.getpid():
                    raise RuntimeError("The peer exchange must use a separate Desktop process")
            finally:
                send.close()
                receive.close()
                if proc.pid and proc.is_alive():
                    proc.terminate()
                    proc.join(3)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                   for table in ("d21_state", "assignments", "d21_inbox", "events")):
                raise RuntimeError("Transport validation must never enable sync effects")
        return {**result, "separate_process": True, "portal_domain_writes": False}


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
