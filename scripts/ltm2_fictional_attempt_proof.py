"""Exact D20/D21 commit corroboration for the same-machine V2 fixture only."""
from dataclasses import dataclass
import json
import os

from distrikt.app.assignment_sync import prepare_synthetic_exchange
from portal.access_policy import require
from portal.assignment_inbox import SyntheticInbox, _mark, _read_guard
from portal.config import LOOPBACK
from portal.contract_version import V2
from portal.storage import _slot_lock


def _desktop_mark(s):
    return {"installation": s["installation_id"], "peer": s["peer_id"],
            "epoch": s["security_epoch_id"], "stream": s["stream_id"], "commit": s["commit_id"],
            "high_water": s["commit_watermark"], "journal": s["journal_head_sha256"]}


def _portal_mark(s):
    return {"installation": s["portal_id"], "peer": s["desktop_id"], "epoch": s["epoch_id"],
            "stream": s["portal_stream"], "desktop_stream": s["desktop_stream"], "commit": s["commit_id"],
            "high_water": s["revision"] - 1, "journal": s["journal_head"]}


@dataclass(frozen=True, repr=False)
class _Attempt:
    local: object
    desktop_tip: tuple


def begin(store, peers, desktop_socket, credential, request, *, witness_key):
    """Capture a genuine exact committed Desktop prefix before synthetic send."""
    outbox = store._desktop_outbox
    require(outbox is not None)
    with outbox.lock:
        current = outbox.verify()
        require(current["contract_version"] == V2)
        attempt = prepare_synthetic_exchange(store, peers, desktop_socket, credential, request,
                                             witness_key=witness_key)
        require(current == outbox.verify())
        return _Attempt(attempt, tuple(_desktop_mark(current).items()))


def _same_local_connection(client, server):
    """An OS observation for this local fixture, NOT a remote exporter."""
    a, b = client.getsockname(), client.getpeername()
    require(len(a) == len(b) == 2 and a[0] == b[0] == LOOPBACK
            and a == server.getpeername() and b == server.getsockname())


def observe(attempt, inbox, portal_socket, response):
    """Directly corroborate both actual local stores; never trust a wire tip."""
    require(type(attempt) is _Attempt and type(inbox) is SyntheticInbox)
    d = attempt.local
    _same_local_connection(d.connection, portal_socket)
    require(inbox.binding.identity()[:3] == d.binding.identity()[:3]
            and inbox.binding.contract_version == d.binding.contract_version == V2
            and inbox.credential_id == d.binding.credential_id
            and (inbox.binding.desktop_pin, inbox.binding.portal_pin)
            == (d.binding.desktop_pin, d.binding.portal_pin))
    d.peer_store.deadlines.check(d.window, d.peer_store.clock())
    require(d.peer_store.authorize_transport(d.connection, inbox.credential_id) == d.binding)
    receipt = inbox.committed_receipt(d.request, response, connection=portal_socket)["proof"]
    # Re-read the exact same guarded DB image directly, not the response's tip.
    with _slot_lock(inbox.path.parent), inbox._db() as db:
        mark = _mark(db)
        require(not os.path.lexists(inbox.pending) and _read_guard(inbox.guard) == mark)
        state = mark["state"]
        inbox._identity(db, state)
        require(receipt["guard_db_sha256"] == mark["db_sha256"]
                and receipt["guard_revision"] == state["revision"]
                and receipt["ack"]["commit_id"] == state["commit_id"])
        portal_tip = _portal_mark(state)
    outbox = d.store._desktop_outbox
    with outbox.lock:
        desktop_tip = _desktop_mark(outbox.verify())
        require(tuple(desktop_tip.items()) == attempt.desktop_tip)
    inbox._live_transport(portal_socket)
    require(d.peer_store.authorize_transport(d.connection, inbox.credential_id) == d.binding)
    d.peer_store.deadlines.check(d.window, d.peer_store.clock())
    _same_local_connection(d.connection, portal_socket)
    request = json.loads(d.request)
    return {"profile": "ltm-2.0-fictional-local-corrob-1", "authorization": False,
            "credential": inbox.credential_id, "request": request["request_id"],
            "operation": request["operation_id"], "envelope_sha256": receipt["request_sha256"],
            "response_sha256": receipt["response_sha256"], "desktop": desktop_tip, "portal": portal_tip}


def require_claim(attempt, inbox, socket, response, advertised):
    """Refuse a claimed next tip if its exact local proof is not present."""
    require(type(advertised) is dict and advertised == observe(attempt, inbox, socket, response))
