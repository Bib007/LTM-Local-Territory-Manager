"""Private F71/1 rehearsal: no A05 change, live peer, account or publisher write."""
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from threading import Event, Lock, Thread
from typing import TYPE_CHECKING

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import content_profile as p
from .domain_guard import marked

if TYPE_CHECKING:
    from .fixture_proposal_decisions import FixtureProposalDecisions

VERSION = "f71-fixture/1"
STATUS_OPERATION = "groups.publisher.fixture.receipt"


def receipt_route(db, observed, expires):
    """Encrypted, exact current owner status; never expose intake content."""
    from .content_transport import ProtectedResult, Route, VerifiedEnvelope

    def request(raw):
        body = p.loads(raw)
        p.require(type(body) is dict and p.canonical(body) == raw)
        if body.keys() == {"latest"}:
            p.require(body["latest"] is True)
            return None
        p.require(body.keys() == {"proposal_id"})
        return p.uuid(body["proposal_id"], random=True)

    def validate(raw):
        request(raw)
        return True

    def handle(policy, session, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.operation == STATUS_OPERATION)
        requested = request(evidence.body)

        def own_scope():
            p.require(db.in_transaction and not marked(db))
            auth, instance = policy._actor(session)
            proof = policy._authority.group(auth.group_id)
            _, _, group = policy._group_scope(auth, instance, proof=proof)
            binding = (evidence.epoch_id, auth.account_id, auth.revision,
                       auth.group_id, group["group_revision"])
            return binding, min(expires, auth.freshness.expires_at, proof.freshness.expires_at)

        def selected(binding):
            scope = ("epoch_id=? AND actor_account_id=? AND auth_revision=? AND group_id=? AND group_revision=?")
            if requested is None:
                row = db.execute(
                    "SELECT proposal_id FROM e69_publisher_proposals WHERE " + scope +
                    " ORDER BY rowid DESC LIMIT 1", binding).fetchone()
                return p.uuid(row[0], random=True) if row is not None else None
            p.require(db.execute(
                "SELECT 1 FROM e69_publisher_proposals WHERE " + scope + " AND proposal_id=?",
                (*binding, requested)).fetchone() == (1,))
            return requested

        binding, _ = own_scope()
        proposal_id = selected(binding)

        def recheck():
            current, until = own_scope()
            p.require(current == binding and selected(current) == proposal_id)
            return until

        if proposal_id is None:
            return ProtectedResult({"proposal_id": None, "status": "no_proposal"}, recheck)
        receipt = observed(proposal_id)
        if type(receipt) is bool:  # Existing receipt-only test fixture.
            status = "stored_in_fixture_desktop" if receipt else "pending_desktop"
        else:
            p.require(receipt in ("pending_desktop", "stored_in_fixture_desktop",
                                  "processed_in_fixture_desktop", "rejected_in_fixture_desktop"))
            status = receipt
        return ProtectedResult({"proposal_id": proposal_id, "status": status}, recheck)

    return Route(validate, handle, handle)


class _Receiver:
    def __init__(self, path, sender, signer, scope):
        self.path, self.sender, self.signer, self.scope = path, sender, signer, scope
        path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE inbox (proposal_id TEXT PRIMARY KEY, digest TEXT NOT NULL, "
                       "group_id TEXT NOT NULL, name TEXT NOT NULL, reason TEXT NOT NULL, "
                       "request TEXT UNIQUE NOT NULL, operation TEXT UNIQUE NOT NULL)")

    def deliver(self, raw, signature):
        if type(raw) is not bytes or len(raw) > 4096:
            raise ValueError("Invalid fixture envelope")
        self.sender.verify(signature, raw)
        row = p.loads(raw)
        if type(row) is not dict or p.canonical(row) != raw or row.keys() != {
            "version", "installation", "epoch", "actor", "auth_revision", "group",
            "group_revision", "proposal", "request", "operation", "payload_sha256", "name", "reason",
        }:
            raise ValueError("Invalid fixture envelope")
        bindings = ("installation", "epoch", "actor", "auth_revision", "group", "group_revision")
        if row["version"] != VERSION or tuple(row[k] for k in bindings) != self.scope:
            raise ValueError("Wrong fixture scope")
        for key in ("proposal", "request", "operation"):
            p.uuid(row[key], random=True)
        for key, limit in (("name", 100), ("reason", 240)):
            value = row[key]
            if type(value) is not str or not 1 <= len(value) <= limit or value.strip() != value or not value.isprintable():
                raise ValueError("Invalid fictional proposal")
        payload_hash = row["payload_sha256"]
        if type(payload_hash) is not str or len(payload_hash) != 64 or any(c not in "0123456789abcdef" for c in payload_hash):
            raise ValueError("Invalid fixture payload digest")
        digest = p.digest(row)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT digest FROM inbox WHERE proposal_id=?", (row["proposal"],)).fetchone()
            if existing is None:
                db.execute("INSERT INTO inbox VALUES (?,?,?,?,?,?,?)",
                           (row["proposal"], digest, row["group"], row["name"], row["reason"],
                            row["request"], row["operation"]))
            elif existing != (digest,):
                raise ValueError("Conflicting fixture retry")
            db.execute("COMMIT")
        ack = p.canonical(dict(version=VERSION, proposal=row["proposal"], digest=digest,
                               state="stored_in_fixture_desktop"))
        return ack, self.signer.sign(ack)

    def signed_decision(self, proposal):
        """Read a committed decision; only a terminal state crosses the bridge."""
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT d.digest,d.action FROM fixture_decisions d JOIN inbox i "
                "ON i.proposal_id=d.proposal_id AND i.digest=d.digest "
                "AND i.group_id=d.group_id WHERE d.proposal_id=?", (proposal,)).fetchone()
        if row is None:
            return None
        digest, action = row
        state = "rejected_in_fixture_desktop" if action == "reject" else "processed_in_fixture_desktop"
        raw = p.canonical(dict(version=VERSION, proposal=proposal, digest=digest, state=state))
        return raw, self.signer.sign(raw)

    def inbox(self):
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True)) as db:
            return [dict(name=name, reason=reason) for name, reason in
                    db.execute("SELECT name,reason FROM inbox ORDER BY rowid LIMIT 100")]


@dataclass(frozen=True)
class LocalProposalDelivery:
    inbox: Callable[[], list[dict[str, str]]]
    observed: Callable[[str], bool]
    decisions: "FixtureProposalDecisions | None" = None
    status: "Callable[[str], str] | None" = None
    restart_fixture_worker: "Callable[[], None] | None" = None


@contextmanager
def local_proposal_delivery(login, desktop_fixture_root, *, desktop=None, profile=None):
    """Bridge committed proposals only; both stores are owned disposable fixtures."""
    from .fixture_login import FixtureLogin
    if type(login) is not FixtureLogin or not login.has_proposals or login.has_card:
        raise ValueError("Only the isolated proposal login may use the bridge")
    if not isinstance(desktop_fixture_root, Path):
        raise ValueError("Expected a disposable Desktop fixture directory")
    if not desktop_fixture_root.name.startswith("ltm2-desktop-fictional-"):
        raise ValueError("Expected a disposable Desktop fixture directory")
    source = login.path.as_uri()+"?mode=ro"
    state_query = ("SELECT a.auth_revision,x.group_id FROM accounts a "
                   "JOIN account_authorization x ON x.account_id=a.account_id "
                   "JOIN publishers p ON p.publisher_id=a.publisher_id AND p.group_id=x.group_id "
                   "WHERE a.account_id=? AND a.enabled=1 AND x.state='active' "
                   "AND x.local_deny=0 AND x.role IN ('group_assistant','group_overseer')")
    with closing(sqlite3.connect(source, uri=True, timeout=1)) as db:
        if marked(db) or db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
            raise ValueError("A paired store may not use this fixture")
        installation, epoch = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
        revision, group = db.execute(state_query, (login.account_id,)).fetchone()
    sender, desktop_signer = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    desktop_public = desktop_signer.public_key()
    scope = installation, epoch, login.account_id, revision, group, 1
    receiver = _Receiver(desktop_fixture_root/"f71-fictional-inbox.sqlite",
                         sender.public_key(), desktop_signer, scope)
    decisions = None
    if desktop is not None:
        from .fixture_proposal_decisions import FixtureProposalDecisions

        decisions = FixtureProposalDecisions(receiver, desktop.accounts, desktop.store, profile)
    elif profile is not None:
        raise ValueError("A Desktop fixture is required for decisions")
    deadline = datetime.now(timezone.utc) + timedelta(hours=12)
    acknowledged = {}
    lock, lifecycle = Lock(), Lock()
    worker = signal = None
    closed = False

    def current_scope(db):
        return (not marked(db) and datetime.now(timezone.utc) < deadline and
                db.execute(state_query, (login.account_id,)).fetchone() == (revision, group) and
                db.execute("SELECT installation_id,epoch_id FROM instance").fetchone() == (installation, epoch))


    def observed(proposal_id):
        with lock:
            return proposal_id in acknowledged

    def status(proposal):
        with lock:
            digest = acknowledged.get(proposal)
        if digest is None:
            return "pending_desktop"
        outcome = receiver.signed_decision(proposal) if decisions is not None else None
        if outcome is None:
            return "stored_in_fixture_desktop"
        raw, sig = outcome
        desktop_public.verify(sig, raw)
        row = p.loads(raw)
        allowed = ("processed_in_fixture_desktop", "rejected_in_fixture_desktop")
        p.require(type(row) is dict and row.get("state") in allowed and
                  raw == p.canonical(dict(version=VERSION, proposal=proposal, digest=digest, state=row["state"])))
        return row["state"]

    def pump(stop):
        with closing(sqlite3.connect(source, uri=True, isolation_level=None, timeout=1)) as db:
            while not stop.wait(.20):
                try:
                    db.execute("BEGIN")
                    if not current_scope(db):
                        return
                    rows = db.execute(
                        "SELECT proposal_id,request_id,operation_id,name,reason,payload_sha256 "
                        "FROM e69_publisher_proposals WHERE epoch_id=? AND actor_account_id=? "
                        "AND auth_revision=? AND group_id=? AND group_revision=1",
                        (epoch, login.account_id, revision, group)).fetchall()
                    for proposal, request, operation, name, reason, digest in rows:
                        if observed(proposal):
                            continue
                        row = dict(version=VERSION, installation=installation, epoch=epoch,
                                   actor=login.account_id, auth_revision=revision, group=group, group_revision=1,
                                   proposal=proposal, request=request, operation=operation, payload_sha256=digest,
                                   name=name, reason=reason)
                        raw = p.canonical(row)
                        ack, signature = receiver.deliver(raw, sender.sign(raw))
                        desktop_public.verify(signature, ack)
                        if ack == p.canonical(dict(version=VERSION, proposal=proposal, digest=p.digest(row),
                                                    state="stored_in_fixture_desktop")):
                            with lock:
                                acknowledged[proposal] = p.digest(row)
                except sqlite3.OperationalError:
                    # Fixture writes can briefly hold the source lock. Only committed rows are eligible.
                    pass
                finally:
                    if db.in_transaction:
                        db.rollback()

    def stop_worker():
        nonlocal worker, signal
        if worker is not None:
            signal.set()
            worker.join(timeout=10)
            if worker.is_alive():
                raise RuntimeError("The fictional delivery worker did not stop")
            worker = signal = None

    def start_worker():
        nonlocal worker, signal
        signal = Event()
        worker = Thread(target=pump, args=(signal,), name="fictional-f71", daemon=True)
        worker.start()

    def restart():
        # This is an in-process rehearsal, not persistence of keys or trust.
        # Nothing calls it from HTTP. Replay clears all in-memory receipts;
        # new receipts are accepted only from the same existing inbox.
        with lifecycle:
            if closed:
                raise RuntimeError("The fictional delivery fixture is closed")
            stop_worker()
            with lock:
                acknowledged.clear()
            with closing(sqlite3.connect(source, uri=True, timeout=1)) as db:
                if not current_scope(db):
                    raise ValueError("The original fictional proposal scope is no longer active")
            start_worker()

    with lifecycle:
        start_worker()
    try:
        yield LocalProposalDelivery(receiver.inbox, observed, decisions, status, restart)
    finally:
        with lifecycle:
            closed = True
            stop_worker()
            with lock:
                acknowledged.clear()
