"""Offline fictional D20/D21 consistency check, not a G41 remote authorizer."""
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3

from distrikt.app.desktop_outbox import guard_path
from portal.access_policy import require, uuid
from portal.assignment_inbox import _mark, _read_guard, _write_guard
from portal.contract_version import V2, fixture_contract
from portal.storage import (DB_NAME, SCHEMA_VERSION, _check_files, _private, _safe_ancestors,
                            _scripts, _slot_lock, _validate)
from scripts.ltm2_fictional_desktop_store import open_fixture

_TMP = Path("/tmp").resolve()
_ID_FIELDS = ("installation", "peer", "epoch", "stream", "commit")


def _desktop(root):
    require(root.name == "data" and root.parent.name.startswith("d21-desktop-"))
    _safe_ancestors(root)
    _private(root, directory=True)
    _private(guard_path(root))
    with closing(open_fixture(root, contract_version=V2)) as store:
        outbox = store._desktop_outbox
        with outbox.lock:
            state = outbox.verify()
    return dict(installation=state["installation_id"], peer=state["peer_id"],
                epoch=state["security_epoch_id"], stream=state["stream_id"],
                commit=state["commit_id"], high_water=state["commit_watermark"],
                journal=state["journal_head_sha256"])


def _portal(path):
    require(path.parent.parent == _TMP and path.parent.name.startswith("ltm-portal-b08-")
            and path.name == DB_NAME)
    _safe_ancestors(path.parent)
    _private(path.parent, directory=True)
    with _slot_lock(path.parent):
        _check_files(path, startup=True)
        require(not os.path.lexists(path.with_name(".d21-pending.json")))
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            require(fixture_contract(db) == V2)
            version = db.execute("PRAGMA user_version").fetchone()[0]
            require(21 <= version <= SCHEMA_VERSION)
            _validate(db, _scripts(V2), version)
            mark = _mark(db)
            require(mark == _read_guard(path.with_name(".d21-guard.json")))
    state = mark["state"]
    return dict(installation=state["portal_id"], peer=state["desktop_id"], epoch=state["epoch_id"],
                stream=state["portal_stream"], commit=state["commit_id"], high_water=state["revision"] - 1,
                journal=state["journal_head"], desktop_stream=state["desktop_stream"])


def _worker(send, role, path):
    with send:
        mark = (_desktop if role == "desktop" else _portal)(path)
        send.send_bytes(json.dumps(mark, separators=(",", ":"), sort_keys=True).encode())


def _checked_mark(mark, role):
    keys = {*_ID_FIELDS, "high_water", "journal"}
    if role == "portal":
        keys.add("desktop_stream")
    require(type(mark) is dict and set(mark) == keys)
    for key in (*_ID_FIELDS, *(("desktop_stream",) if role == "portal" else ())):
        uuid(mark[key])
    seq = mark["high_water"]
    journal = mark["journal"]
    require(type(seq) is int and 0 <= seq < 2**53 and type(journal) is str and len(journal) == 64
            and all(c in "0123456789abcdef" for c in journal))
    return mark


def _observe(desktop, portal):
    context = multiprocessing.get_context("spawn")
    roles = {"desktop": desktop, "portal": portal}
    peers = []
    try:
        # Inherited, one-use pipes are not a network attestation format.
        for role, path in roles.items():
            receive, send = context.Pipe(duplex=False)
            proc = context.Process(target=_worker, args=(send, role, path), name=f"ltm-anchor-{role}")
            peers.append((role, proc, receive, send))
            proc.start()
            send.close()
        result = {}
        for role, proc, receive, _ in peers:
            require(receive.poll(15))
            try:
                result[role] = _checked_mark(json.loads(receive.recv_bytes(2048)), role)
            except (EOFError, OSError, ValueError):
                require(False)
            proc.join(3)
            require(proc.exitcode == 0 and proc.pid != os.getpid())
        d, p = result["desktop"], result["portal"]
        require(d["installation"] == p["peer"] and d["peer"] == p["installation"]
                and d["epoch"] == p["epoch"] and d["stream"] == p["desktop_stream"]
                and d["stream"] != p["stream"])
        return {"format": "fictional-pair-high-water-1", **result}
    finally:
        for _, proc, receive, send in peers:
            receive.close()
            send.close()
            if proc.pid and proc.is_alive():
                proc.terminate()
                proc.join(3)


class FictionalPairAnchor:
    """Provision once offline for a paired fixture, then compare without writing.

    Both peers must be quiescent for the entire check. Each observer validates
    only its own store; separate locks do not span processes or grant authority.
    Never restore the controlled directory together with either store.
    """

    def __init__(self, directory, desktop, portal):
        self.directory, self.desktop, self.portal = map(Path, (directory, desktop, portal))
        require(self.directory.parent == _TMP and self.directory.name.startswith("ltm-g41-fictional-")
                and not self.desktop.is_relative_to(self.directory) and not self.portal.is_relative_to(self.directory))
        _safe_ancestors(self.directory)
        _private(self.directory, directory=True)
        self.record = self.directory / "fixture-pair.json"

    def provision(self):
        # Deliberate enrollment of an offline fictional checkpoint. There is
        # no missing-record recovery, automatic repair, or promotion API.
        with _slot_lock(self.directory):
            require(not os.path.lexists(self.record))
            _write_guard(self.record, _observe(self.desktop, self.portal))

    def verify(self):
        with _slot_lock(self.directory):
            require(_read_guard(self.record) == _observe(self.desktop, self.portal))
