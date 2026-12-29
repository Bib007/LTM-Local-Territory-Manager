"""One fictional cross-process A05 request on the actual RFC 9266 socket."""
from contextlib import closing
from hashlib import sha256
import hmac
import json
import multiprocessing
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import tempfile
from time import monotonic
from uuid import uuid4

import h11
from distrikt.app.desktop_outbox import journal_batch
from distrikt.app.peer_binding import DesktopPeerStore, LocalBinding, admin_message
from distrikt.app.peer_deadlines import DeadlineBook
from portal.access_policy import emergency_stopped, require
from portal.card_assignments import _pack
from portal.config import LOOPBACK
from portal.contract_version import V2
from portal.peer_listener import _reply, _validator
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_fictional_tls_exporter import _channel, require_same
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import pair_trial
from scripts.ltm2_v2_peer_process_probe import HELLO, _message

_LIMIT, _SECONDS = 4096, 8


def _frame(connection, http, expected):
    header = None
    data = bytearray()
    while True:
        event = http.next_event()
        if event is h11.NEED_DATA:
            part = connection.recv(4096)
            require(part)
            http.receive_data(part)
        elif isinstance(event, expected) and header is None:
            header = event
        elif isinstance(event, h11.Data) and header is not None:
            data.extend(event.data)
            require(len(data) <= _LIMIT)
        elif isinstance(event, h11.EndOfMessage) and header is not None:
            return header, bytes(data)
        else:
            require(False)


def _check_envelope(raw):
    message = json.loads(raw)
    require(_pack(message) == raw and _validator(V2).is_valid(message)
            and sha256(_pack(message["body"])).hexdigest() == message["payload_sha256"])
    return message


def _clock_window(book, clock):
    start = clock()
    return book.capture(start, int(start) + _SECONDS)


def _paired_registry(registry, binding, credential):
    # This fictional registry check never registers a pyOpenSSL socket
    # with the existing stdlib D19 transport or grants authority.
    with registry._transaction() as db:
        registry._require_root(db)
        registry._instance(db, binding)
        now = registry._now()
        require(now >= registry._time(db) and not emergency_stopped(db)
                and registry._peer(db) == binding.identity()
                and [row[0] for row in registry._active(db, now)
                     if row[1:3] == (binding.desktop_pin, binding.portal_pin)] == [credential])


def _portal(raw, registry, binding, credential, creds):
    cutoff = monotonic() + _SECONDS
    window = _clock_window(registry.deadlines, registry.clock)
    args = dict(ca_file=creds["peer_ca"], cert_file=creds["portal_cert"], key_file=creds["portal_key"])
    with _channel(raw, server=True, expected_pin=bytes.fromhex(binding.desktop_pin),
                  local_pin=bytes.fromhex(binding.portal_pin), deadline=cutoff, **args) as link:
        http = h11.Connection(h11.SERVER, max_incomplete_event_size=_LIMIT)
        headers, request_raw = _frame(link, http, h11.Request)
        registry.deadlines.check(window, registry.clock())
        _paired_registry(registry, binding, credential)
        require(headers.method == b"POST")
        message = _check_envelope(request_raw)
        require((message["endpoint"], message["installation_id"], message["peer_id"],
                 message["security_epoch_id"]) == (headers.target.decode(), *binding.identity()[:3]))
        if headers.target != HELLO.encode():
            registry.deadlines.check(window, registry.clock())
            # No exchange/ack/reconcile writer can be reached.
            _reply(http, link, 404)
            return link.binding, 404, sha256(request_raw).hexdigest()
        response = dict(contract_version=V2, request_id=message["request_id"],
                        operation_id=message["operation_id"], endpoint=HELLO, status="rejected",
                        error=dict(code="QUARANTINED", message="Peer request denied",
                                   retryable=False, correlation_id=str(uuid4())))
        _validator(V2, definition="syncResponse").validate(response)
        registry.deadlines.check(window, registry.clock())
        _reply(http, link, 503, response)
        registry.deadlines.check(window, registry.clock())
        return link.binding, 503, sha256(request_raw).hexdigest()


def _client(send, bound, creds, mode):
    with send, tempfile.TemporaryDirectory(prefix="d19-synthetic-desktop-child-") as work:
        folder = Path(work)
        admin = folder / "admin.key"
        key = secrets.token_bytes(32)
        with os.fdopen(os.open(admin, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
            file.write(key)
        desktop = DesktopPeerStore(folder, admin_key_file=admin, deadlines=DeadlineBook())
        nonce, deadline = desktop.prepare_admin()
        signature = hmac.digest(key, admin_message("pair", bound, nonce, deadline, None, None, None), "sha256")
        desktop.provision(bound, nonce=nonce, deadline=deadline, signature=signature)
        del key, signature
        root = folder / "data"
        stream, portal_stream = str(uuid4()), str(uuid4())
        with closing(Store(root)) as unguarded:
            card = unguarded.mutate("card.save", {"number": "TEST-EXPORTER",
                "name": "TEST-D21-A05-EXPORTER", "temporary": True, "kind": "By"})["id"]
            provision(unguarded, [(card, "desktop")], identity=(*bound.identity()[:3], stream),
                      delivery=(portal_stream, sha256(secrets.token_bytes(32)).hexdigest()), contract_version=V2)
        with closing(open_fixture(root, contract_version=V2)) as store:
            with store.transaction():
                store._desktop_outbox.stage_assignment(card, expected_revision=1,
                                                       paper_removed=True, auth_revision=None)
            cutoff = monotonic() + _SECONDS
            window = _clock_window(desktop.deadlines, desktop.clock)
            require(desktop.binding(bound.credential_id) == bound)
            raw = socket.create_connection((LOOPBACK, bound.port), timeout=_SECONDS)
            args = dict(ca_file=creds["peer_ca"], cert_file=creds["desktop_cert"], key_file=creds["desktop_key"])
            with _channel(raw, server=False, expected_pin=bytes.fromhex(bound.portal_pin),
                          local_pin=bytes.fromhex(bound.desktop_pin), deadline=cutoff, **args) as link:
                with store._desktop_outbox.lock:
                    outbox = store._desktop_outbox
                    verified = outbox.verify()
                    batch = journal_batch(outbox.db, verified, 1, 3) if mode == "write" else None
                require(verified["stream_sequence"] == 3)
                message = _message(bound, {"state": verified, "inbound": ()}, portal_stream)
                endpoint = HELLO if mode == "hello" else "/v1/sync/exchange"
                if mode == "write":
                    message = {**message, "endpoint": endpoint,
                        "body": {"receive_after": {"stream_id": portal_stream, "sequence": 0}, "max_events": 1, "batch": batch}}
                    message["payload_sha256"] = sha256(_pack(message["body"])).hexdigest()
                request_raw = _pack(message)
                _check_envelope(request_raw)
                http = h11.Connection(h11.CLIENT)
                desktop.deadlines.check(window, desktop.clock())
                for event in (h11.Request(method=b"POST", target=endpoint.encode(), headers=[
                                (b"host", LOOPBACK.encode()), (b"content-length", str(len(request_raw)).encode()),
                                (b"content-type", b"application/json")]), h11.Data(data=request_raw), h11.EndOfMessage()):
                    link.sendall(http.send(event))
                response, body = _frame(link, http, h11.Response)
                require(desktop.binding(bound.credential_id) == bound)
                desktop.deadlines.check(window, desktop.clock())
                if mode == "hello":
                    reply = json.loads(body)
                    require(response.status_code == 503 and _validator(V2, definition="syncResponse").is_valid(reply)
                            and reply["status"] == "rejected" and reply["error"]["code"] == "QUARANTINED"
                            and all(reply[k] == message[k] for k in ("request_id", "operation_id", "endpoint")))
                else:
                    require(response.status_code == 404 and not body)
                send.send((link.binding, response.status_code, sha256(request_raw).hexdigest(), os.getpid()))


def run(*, mode="hello"):
    require(mode in ("hello", "write"))
    with disposable_certificates() as creds, pair_trial(**{
        key: creds[key] for key in ("desktop_cert", "desktop_key", "portal_cert", "portal_key")
    }) as (path, registry, binding, credential), socket.socket() as listener:
        listener.bind((LOOPBACK, 0))
        listener.listen(1)
        listener.settimeout(8)
        port = listener.getsockname()[1]
        bound = LocalBinding(binding.desktop_id, binding.portal_id, binding.epoch_id, credential,
                             binding.desktop_pin, binding.portal_pin, port, contract_version=V2).checked()
        ctx = multiprocessing.get_context("spawn")
        receive, send = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_client, args=(send, bound, {k: creds[k] for k in (
            "desktop_cert", "desktop_key", "peer_ca")}, mode))
        try:
            proc.start()
            send.close()
            raw, _ = listener.accept()
            exporter, status, digest = _portal(raw, registry, binding, credential, creds)
            require(receive.poll(9))
            remote_exporter, remote_status, remote_digest, pid = receive.recv()
            require_same(exporter, remote_exporter)
            proc.join(3)
            require(proc.exitcode == 0 and pid == proc.pid and pid != os.getpid()
                    and remote_digest == digest and remote_status == status)
        finally:
            receive.close()
            send.close()
            if proc.pid and proc.is_alive():
                proc.terminate()
                proc.join(3)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            require(not any(db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                            for table in ("d21_state", "assignments", "d21_inbox", "events")))
        return {"peer_processes": True, "binding_match": True, "status": status, "authorization": False}
