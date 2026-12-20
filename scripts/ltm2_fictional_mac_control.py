"""Loopback-only Mac witness control rehearsal. Never authorizes application sync."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import ssl
from threading import BoundedSemaphore
from uuid import uuid4

import rfc8785

from distrikt.app.peer_tls import connect_local_peer
from portal.access_policy import AccessDenied, require, uuid
from portal.assignment_inbox import _read_guard, _write_guard
from portal.peer_tls import presented_client_fingerprint, server_context
from portal.storage import _private, _safe_ancestors, _slot_lock
from scripts.ltm2_fictional_pair_anchor import _checked_mark

PROFILE = "ltm-2.0-fictional-mac-control-1"
ROLES = ("desktop", "portal")
LOOPBACK = "127.0.0.1"
LIMIT = 4096
MAX_ATTEMPTS = 32


def leaf_pin(cert):
    return sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text(encoding="ascii"))).hexdigest()


def _hex(value):
    require(type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value))
    return value


def _read(stream):
    data = stream.readline(LIMIT + 1)
    if not data:
        return None
    require(len(data) <= LIMIT and data.endswith(b"\n"))
    body = json.loads(data[:-1])
    require(type(body) is dict and data == rfc8785.dumps(body) + b"\n")
    return body


def _send(peer, body):
    data = rfc8785.dumps(body) + b"\n"
    require(len(data) <= LIMIT)
    peer.sendall(data)


def _paths(directory):
    path = Path(directory)
    require(path.parent == Path("/tmp").resolve() and path.name.startswith("ltm-g41-fictional-"))
    _safe_ancestors(path)
    _private(path, directory=True)
    return path, path / "mac-control.json"


def provision(directory, *, marks, credential, pins):
    """Explicit test enrollment, never implicit when a witness record is missing."""
    path, record = _paths(directory)
    require(type(marks) is dict and set(marks) == set(ROLES))
    d, p = (_checked_mark(marks[role], role) for role in ROLES)
    require(d["installation"] == p["peer"] and d["peer"] == p["installation"] and
            d["epoch"] == p["epoch"] and d["stream"] == p["desktop_stream"] and
            d["stream"] != p["stream"])
    require(type(pins) is dict and set(pins) == {*ROLES, "witness"}
            and len({_hex(v) for v in pins.values()}) == 3)
    with _slot_lock(path):
        require(not os.path.lexists(record))
        _write_guard(record, {"profile": PROFILE, "marks": marks, "credential": uuid(credential),
                              "pins": pins, "pending": None, "spent": []})


def _operate(path, record, role, owner_attempt, body):
    base = {"profile", "op", "epoch", "credential", "request", "operation", "body_sha256", "previous"}
    require(body.get("profile") == PROFILE and body.get("op") in ("verify", "prepare", "commit"))
    op = body["op"]
    required = base if op == "verify" else base | {"next_commit"}
    if op == "commit":
        required |= {"attempt", "next_journal"}
    require(set(body) == required)
    correlation = {k: uuid(body[k]) for k in ("epoch", "credential", "request", "operation")}
    correlation["body_sha256"] = _hex(body["body_sha256"])
    require(type(body["previous"]) is dict and set(body["previous"]) == set(ROLES))
    for peer_role in ROLES:
        _checked_mark(body["previous"][peer_role], peer_role)
    with _slot_lock(path):
        state = _read_guard(record)
        require(state["profile"] == PROFILE and correlation["credential"] == state["credential"]
                and correlation["epoch"] == state["marks"][role]["epoch"]
                and body["previous"] == state["marks"])
        pending = state["pending"]
        if op == "verify":
            require(pending is None)
            return owner_attempt, {"profile": PROFILE, "state": "matched", "authorization": False}
        next_commit = uuid(body["next_commit"])
        current = state["marks"][role]
        require(next_commit not in {mark["commit"] for mark in state["marks"].values()}
                and all(previous_commit != next_commit for _, _, previous_commit in state["spent"]))
        if op == "prepare":
            require(pending is None and len(state["spent"]) < MAX_ATTEMPTS
                    and all(not ({request, operation} & {correlation["request"], correlation["operation"]})
                            for request, operation, _ in state["spent"]))
            attempt = str(uuid4())
            state["pending"] = {**correlation, "role": role, "attempt": attempt, "next_commit": next_commit}
            _write_guard(record, state)
            return attempt, {"profile": PROFILE, "state": "pending", "attempt": attempt, "authorization": False}

        attempt = uuid(body["attempt"])
        require(owner_attempt == attempt and pending == {
            **correlation, "role": role, "attempt": attempt, "next_commit": next_commit})
        state["marks"][role] = {**current, "commit": next_commit, "journal": _hex(body["next_journal"]),
                                "high_water": current["high_water"] + 1}
        state["spent"].append([correlation["request"], correlation["operation"], current["commit"]])
        state["pending"] = None
        _write_guard(record, state)
        return None, {"profile": PROFILE, "state": "recorded", "attempt": attempt, "authorization": False}


def serve(directory, *, cert_file, key_file, ca_file, control):
    """Run in the fixture witness process; no app DB or system trust access."""
    path, record = _paths(directory)
    with _slot_lock(path):
        state = _read_guard(record)
        require(state["profile"] == PROFILE and state["pins"]["witness"] == leaf_pin(cert_file))
        pins = {state["pins"][role]: role for role in ROLES}
    context = server_context(ca_file=ca_file, cert_file=cert_file, key_file=key_file)
    slots = BoundedSemaphore(4)

    def serve_connection(raw):
        try:
            with raw:
                raw.settimeout(4)
                with context.wrap_socket(raw, server_side=True) as peer, peer.makefile("rb") as stream:
                    role = pins.get(presented_client_fingerprint(peer))
                    require(role in ROLES)  # No role claim in the body.
                    attempt = None
                    for _ in range(4):
                        body = _read(stream)
                        if body is None:
                            break
                        try:
                            attempt, reply = _operate(path, record, role, attempt, body)
                        except (AccessDenied, ValueError, OSError):
                            reply = {"profile": PROFILE, "state": "quarantined", "authorization": False}
                        _send(peer, reply)
        except (AccessDenied, ValueError, OSError):
            pass
        finally:
            slots.release()

    with control, socket.socket() as listener, ThreadPoolExecutor(max_workers=4) as handlers:
        listener.bind((LOOPBACK, 0))
        listener.listen(4)
        listener.settimeout(.2)
        control.send(listener.getsockname()[1])
        while not control.poll():
            try:
                raw, _ = listener.accept()
            except TimeoutError:
                continue
            if slots.acquire(blocking=False):
                handlers.submit(serve_connection, raw)
            else:
                raw.close()


def connect(*, port, witness_pin, ca_file, cert_file, key_file):
    return connect_local_peer(port=port, endpoint=LOOPBACK, expected_fingerprint=witness_pin,
                              ca_file=ca_file, cert_file=cert_file, key_file=key_file)


def request(peer, body):
    _send(peer, body)
    with peer.makefile("rb", buffering=0) as stream:
        return _read(stream)
