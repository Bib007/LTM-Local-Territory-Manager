"""C16 internal projection intake and own-active assignment reads.

No HTTP intake, Desktop synchronizer, claim, return, retain or file delivery.
Adapters are trusted server code, never objects deserialized from a client.
All adapter callbacks are read-only and run under the caller's writer lock.
"""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Protocol

import rfc8785

from .domain_guard import require_domain

from .access_policy import (
    AccessDenied, AccessPolicy, DIGITAL, PHYSICAL, DigitalLoanStatus, Freshness,
    Projection, day, positive, require, uuid,
)
from .account_administration import MAX_REVISION
from .sync_identity import journal_peer, bound_stream
from .contract_version import fixture_contract

LIMIT = 8 * 1024 * 1024
# O06 synthetic development maximum, not a production approval.
MAX_OFFLINE_FRESHNESS = timedelta(hours=8)
MAX_CLOCK_SKEW_SECONDS = 60
ENVELOPE = frozenset("""contract_version installation_id peer_id security_epoch_id
    operation_id request_id occurred_at event_id stream_id stream_sequence
    event_type payload_sha256 payload""".split())
REVISIONS = frozenset(("generation", "card_revision", "loan_revision",
                       "cycle_revision", "auth_revision"))
PROJECTION = frozenset(("projection_version", "card_id", "projection_revision",
                        "card_revision", "scope", "card"))
PHYSICAL_KEYS = frozenset("""loan_id publisher_id account_id auth_revision
    loan_revision cycle_revision issued_date cycle_start expires_at""".split())
GRANT_KEYS = frozenset(("card_id", "card_revision", "projection_revision",
                        "generation", "handover_id"))
TYPES = frozenset(("card.projection.upsert", "physical.loan.project",
                   "reservation.grant", "projection.invalidate"))


@dataclass(frozen=True)
class DesktopEvidence:
    """Result of authenticating the EXACT A05 bytes, not a wire field.

    The adapter validates A05 schema/hash, direction, pinned pairing/stream,
    complete applied prefix, anti-rollback guard and current source freshness.
    handover_confirmed additionally proves D freeze/exclusive transfer for the
    exact grant. This module does not implement any of those later sync tasks.
    """
    freshness: Freshness
    handover_confirmed: bool = False


class AssignmentAuthority(Protocol):
    def verify_desktop(self, event: bytes) -> DesktopEvidence | None: ...
    def projection_freshness(self, payload: bytes) -> Freshness | None: ...
    def digital_loan_status(self, loan_id: str) -> DigitalLoanStatus | None: ...


def _pairs(items):
    result = {}
    for key, value in items:
        require(key not in result)
        result[key] = value
    return result


def _load(raw):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                      parse_constant=lambda _: require(False))


def _pack(value):
    raw = rfc8785.dumps(value)
    require(len(raw) <= LIMIT)
    return raw


def _revision(value):
    require(positive(value) <= MAX_REVISION)
    return value


def _time(value):
    require(type(value) is str and value.endswith("Z"))
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.tzinfo is timezone.utc)
    return result


class CardAssignments:
    """B09 authority composition plus an internal, transaction-bound C16 API.

    accounts is the B10 provider on the same connection. No default trusted
    assignment adapter exists. Missing proof always denies. No API accepts a
    client-supplied authoritative account, publisher, role or loan snapshot.
    """
    def __init__(self, db, accounts, *, authority=None, clock=None):
        require(accounts._db is db)
        self._db, self._accounts, self._source = db, accounts, authority
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._contract_version = fixture_contract(db)

    @contextmanager
    def _atomic(self):
        db = self._db
        require_domain(db)
        require(db.in_transaction and db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        db.execute("SAVEPOINT c16_operation")
        try:
            # Upgrade a deferred transaction before reading any authority. Busy
            # or stale snapshots must retry the entire outer transaction.
            from .domain_guard import _catalog_query_only

            if not _catalog_query_only(db):
                db.execute("UPDATE instance SET ib_enabled=ib_enabled")
            else:
                # The isolated reader owns the exact slot lock and opened
                # mode=ro; it cannot upgrade to a C16 writer here.
                require(db.execute("PRAGMA query_only").fetchone()==(1,))
            journal_peer(db)
            yield
            db.execute("RELEASE c16_operation")
        except BaseException as exc:
            db.execute("ROLLBACK TO c16_operation")
            db.execute("RELEASE c16_operation")
            if isinstance(exc, (sqlite3.IntegrityError, ValueError, TypeError, KeyError,
                                UnicodeError, OverflowError)):
                raise AccessDenied() from None
            raise

    def _policy(self):
        return AccessPolicy(self._db, self, clock=self._clock)

    def _instance(self):
        return self._accounts._instance()

    @staticmethod
    def _deadline(proof):
        require(type(proof) is Freshness and isinstance(proof.issued_at, datetime)
                and isinstance(proof.expires_at, datetime)
                and proof.issued_at.tzinfo is timezone.utc and proof.expires_at.tzinfo is timezone.utc
                and type(proof.clock_skew_seconds) in (int, float)
                and abs(proof.clock_skew_seconds) <= MAX_CLOCK_SKEW_SECONDS)
        return min(proof.expires_at, proof.issued_at + MAX_OFFLINE_FRESHNESS)

    def _fresh(self, proof):
        i, e = self._instance()
        # Never stretch a verified proof; B11 receives the same bounded deadline.
        bounded = replace(proof, expires_at=self._deadline(proof))
        self._policy()._fresh(bounded, {"installation_id": i, "epoch_id": e})
        return bounded

    def _fresh_all(self, proofs, *, expiry=None):
        """Check each original proof and their joint deadline at one last sample."""
        proofs = tuple(proofs)
        for proof in proofs:
            self._fresh(proof)
        now = self._clock()
        deadlines = [self._deadline(p) for p in proofs]
        if expiry is not None:
            deadlines.append(expiry)
        require(now.tzinfo is timezone.utc and all(p.issued_at <= now for p in proofs)
                and all(now < deadline for deadline in deadlines))
        return min(deadlines) if deadlines else None

    def authorization(self, account_id):
        auth = self._accounts.authorization(account_id)
        if auth is None:
            return None
        return replace(auth, freshness=self._fresh(auth.freshness))

    def _record(self, card_id):
        require_domain(self._db)
        require(self._db.in_transaction)
        return self._db.execute("""SELECT projection_revision,scope,active,
            generation_high_water,payload,grant_payload FROM c16_projections
            WHERE card_id=?""", (uuid(card_id),)).fetchone()

    def card(self, card_id):
        journal_peer(self._db)
        row = self._record(card_id)
        require(row is not None and row[2] == 1 and self._source is not None)
        # Freshness is re-read from the exact current source binding; a stored
        # expiry or the presence of assignments alone is never evidence.
        fresh = self._fresh(self._source.projection_freshness(row[4]))
        data = _load(row[4])
        require(data["scope"] == row[1] and data["projection_revision"] == row[0])
        return Projection(data, row[0], fresh, True,
                          None if row[5] is None else _load(row[5]))

    def digital_loan_status(self, loan_id):
        require_domain(self._db)
        require(self._db.in_transaction and self._source is not None)
        status = self._source.digital_loan_status(uuid(loan_id))
        if status is None:
            return None
        require(type(status) is DigitalLoanStatus)
        return replace(status, freshness=self._fresh(status.freshness))

    def _account(self, account, publisher, revision):
        i, e = self._instance()
        from .access_policy import Session
        auth, _ = self._policy()._actor(Session(uuid(account), uuid(publisher), i, e,
                                              _revision(revision), "authenticated"))
        return auth.freshness

    # C64 extends verified intake, not the public/browser route surface.
    _event_types = TYPES

    def _extra_event(self, event, evidence):
        raise AccessDenied()

    def _envelope(self, raw):
        event = _load(raw)
        require(type(event) is dict and ENVELOPE <= event.keys()
                and event.keys() <= ENVELOPE | REVISIONS
                and event["contract_version"] == self._contract_version and event["event_type"] in self._event_types)
        for key in ("installation_id", "peer_id", "security_epoch_id", "event_id",
                    "operation_id", "request_id", "stream_id"):
            uuid(event[key])
        require((event["peer_id"], event["security_epoch_id"]) == self._instance()
                and event["installation_id"] != event["peer_id"])
        remote = journal_peer(self._db)
        require(remote is None or remote == event["installation_id"])
        stream = bound_stream(self._db,"desktop")
        require(stream is None or stream == event["stream_id"])
        _time(event["occurred_at"])
        _revision(event["stream_sequence"])
        payload = event["payload"]
        require(type(payload) is dict and event["payload_sha256"] ==
                hashlib.sha256(_pack(payload)).hexdigest())
        for key in REVISIONS & event.keys():
            require(_revision(event[key]) == payload.get(key))
        require(self._source is not None)
        evidence = self._source.verify_desktop(raw)
        require(type(evidence) is DesktopEvidence)
        self._fresh(evidence.freshness)
        return event, evidence

    def _event_tables(self):
        # 002 deliberately excludes IB. 017 adds a separate event table
        # without rewriting any previously accepted journal or its FKs.
        return ("events", "c65_events") if self._db.execute("PRAGMA user_version").fetchone()[0] >= 17 else ("events",)

    def _event_exists(self, event_id):
        return any(self._db.execute("SELECT 1 FROM "+table+" WHERE event_id=?",(event_id,)).fetchone()
                   is not None for table in self._event_tables())

    def _incoming_receipt(self, event_id):
        tables = ("c16_receipts","c65_inbound_receipts") if len(self._event_tables()) == 2 else ("c16_receipts",)
        rows = [row for table in tables
                if (row := self._db.execute("SELECT envelope_sha256 FROM "+table+" WHERE event_id=?",(event_id,)).fetchone()) is not None]
        require(len(rows) <= 1)
        return rows[0] if rows else None

    def _incoming_tables(self, event):
        return "events", "c16_receipts"

    def _record_incoming(self, event, digest):
        require_domain(self._db)
        require(not self._event_exists(event["event_id"]))
        table, receipts = self._incoming_tables(event)
        columns = tuple(k for k in ENVELOPE if k != "payload")
        self._db.execute("INSERT INTO "+table+"(" + ",".join(columns) + ") VALUES (" +
                         ",".join("?" for _ in columns) + ")", tuple(event[k] for k in columns))
        self._db.execute("INSERT INTO "+receipts+" VALUES (?,?)", (event["event_id"], digest))

    def ingest_desktop(self, raw, *, final_checks=None):
        """Apply one verified A05 D event. Caller owns durable commit and ACK.

        A batching caller must collect final_checks, run them and compare
        their minimum returned deadline with one final trusted UTC sample
        immediately before its outer COMMIT. Roll back the whole transaction
        on failure; no ACK may precede commit.
        No sync/ACK adapter is installed by this seam.

        Exact duplicates return False without restoring state or extending TTL.
        Other event families belong to the later common inbox, not this seam.
        """
        with self._atomic():
            event, evidence = self._envelope(raw)
            digest = hashlib.sha256(_pack(event)).hexdigest()
            previous = self._incoming_receipt(event["event_id"])
            if previous is not None:
                require(previous == (digest,))
                def check_duplicate():
                    require(self._db.in_transaction)
                    return self._fresh_all((evidence.freshness,))
                check_duplicate()
                if final_checks is not None:
                    final_checks.append(check_duplicate)
                return False
            source = self._db.execute("SELECT peer_id,stream_id,last_sequence FROM c16_source").fetchone()
            if source is not None:
                require(source[:2] == (event["installation_id"], event["stream_id"])
                        and event["stream_sequence"] > source[2])
            payload = event["payload"]
            kind = event["event_type"]
            # C65 case results have no card_id in their closed A05 payload.
            # Only the explicitly opted-in C65 adapter accepts that type.
            old = None if kind == "ib.case.result" else self._record(uuid(payload["card_id"]))
            if kind in ("card.projection.upsert", "physical.loan.project"):
                proofs = self._project(payload, old, digital=kind == "card.projection.upsert")
            elif kind == "reservation.grant":
                proofs = self._grant(payload, old, evidence)
            elif kind == "projection.invalidate":
                self._invalidate(payload, old)
                proofs = ()
            else:
                proofs = self._extra_event(event, evidence)
            require(type(proofs) is tuple)
            proofs = (evidence.freshness, *proofs)
            expiry = _time(payload["expires_at"]) if kind == "physical.loan.project" else None
            self._fresh_all(proofs, expiry=expiry)
            self._record_incoming(event,digest)
            self._db.execute("""INSERT INTO c16_source VALUES(1,?,?,?) ON CONFLICT(singleton)
                DO UPDATE SET last_sequence=excluded.last_sequence""",
                (event["installation_id"], event["stream_id"], event["stream_sequence"]))
            def check():
                require(self._db.in_transaction)
                return self._fresh_all(proofs, expiry=expiry)
            check()
            if final_checks is not None:
                final_checks.append(check)
            return True

    def _allow_physical_projection(self, old, data):
        return old is None or old[1] == PHYSICAL

    def _allow_inactive_invalidation(self, old, data):
        return False

    def _projection_extras(self, data, *, digital):
        # Only a separate, explicitly opted-in synthetic C65 service may
        # recognize additional A05 IB fields. The C16 base stays unchanged.
        return frozenset()

    def _project(self, data, old, *, digital):
        require_domain(self._db)
        expected = PROJECTION | ({"generation", "handover_id"} if digital else PHYSICAL_KEYS)
        extras = self._projection_extras(data, digital=digital)
        require(data.keys() == expected | extras and data["projection_version"] == "1.0.0"
                and data["scope"] == (DIGITAL if digital else PHYSICAL))
        rev, cr = _revision(data["projection_revision"]), _revision(data["card_revision"])
        require(old is None or rev > old[0])
        cardrow = self._db.execute("SELECT card_revision,number FROM cards WHERE card_id=?",
                                  (data["card_id"],)).fetchone()
        require(cardrow is None or cr >= cardrow[0])
        detail = data["card"]
        require(type(detail) is dict and detail.keys() ==
                {"base", "addresses", "street_lines", "s12_front"})
        base = self._policy()._base(data)
        require(detail["base"].keys() == set(base) - {"card_id"})
        require(cardrow is None or cr > cardrow[0] or base["number"] == cardrow[1])
        if old is not None:
            previous = _load(old[4])
            if cr == previous["card_revision"]:
                require(_pack(detail["base"]) == _pack(previous["card"]["base"]))
        if cardrow is None:
            self._db.execute("INSERT INTO cards(card_id,number,label,card_revision) VALUES (?,?,?,?)",
                (data["card_id"], base["number"], "TEST-C16-" + data["card_id"], cr))
        active = self._db.execute("SELECT loan_id,scope FROM assignments WHERE card_id=? AND closed_at IS NULL",
                                  (data["card_id"],)).fetchone()
        high = old[3] if old else 0
        if digital:
            generation = _revision(data["generation"])
            uuid(data["handover_id"])
            # No re-projection of a digital generation, even after invalidation.
            require(generation > high and active is None)
            require(old is None or old[2] == 0)
            high = generation
        else:
            require(self._allow_physical_projection(old, data))
            original_account = self._account(data["account_id"], data["publisher_id"], data["auth_revision"])
            _revision(data["loan_revision"])
            _revision(data["cycle_revision"])
            require(day(data["issued_date"]) <= day(data["cycle_start"]))
            require(self._clock() < _time(data["expires_at"]))
            require(active is None or active == (data["loan_id"], PHYSICAL))
            self._assignment(data, generation=None)
        minimal = {k: v for k, v in data.items() if k != "card" and k not in extras}
        minimal["card"] = {"base": detail["base"]}
        self._db.execute("UPDATE cards SET card_revision=?,number=? WHERE card_id=?",
                         (cr, base["number"], data["card_id"]))
        self._db.execute("""INSERT INTO c16_projections VALUES (?,?,?,1,?,?,NULL)
            ON CONFLICT(card_id) DO UPDATE SET projection_revision=excluded.projection_revision,
            scope=excluded.scope,active=1,generation_high_water=excluded.generation_high_water,
            payload=excluded.payload,grant_payload=NULL""",
            (data["card_id"], rev, data["scope"], high, _pack(minimal)))
        if not digital:
            # Account callback may have advanced the clock since initial validation.
            final_account = self._account(data["account_id"], data["publisher_id"], data["auth_revision"])
            self._fresh(original_account)
            self._fresh(final_account)
            require(self._clock() < _time(data["expires_at"]))
            return (original_account, final_account)
        return ()

    def _grant(self, data, old, evidence):
        require_domain(self._db)
        require(data.keys() == GRANT_KEYS and old is not None and old[2] == 1
                and old[1] == DIGITAL and old[5] is None
                and evidence.handover_confirmed is True)
        projection = _load(old[4])
        require(all(data[k] == projection[k] for k in GRANT_KEYS))
        original = self._fresh(self._source.projection_freshness(old[4]))
        self._db.execute("UPDATE c16_projections SET grant_payload=? WHERE card_id=?",
                         (_pack(data), data["card_id"]))
        self._fresh(original)
        # A grant creates NO assignment. Only authoritative P loan state can.
        return (original,)

    def _invalidate(self, data, old):
        require_domain(self._db)
        require(old is not None and (old[2] == 1 or self._allow_inactive_invalidation(old, data)))
        keys = {"projection_version", "card_id", "previous_projection_revision",
                "projection_revision", "scope", "reason"}
        digital = old[1] == DIGITAL
        keys |= {"generation", "handover_id"} if digital else {"loan_id", "account_id"}
        require(data.keys() == keys and data["projection_version"] == "1.0.0"
                and data["scope"] == old[1] and data["previous_projection_revision"] == old[0]
                and _revision(data["projection_revision"]) > old[0])
        projection = _load(old[4])
        targets = ("generation", "handover_id") if digital else ("loan_id", "account_id")
        require(all(data[k] == projection[k] for k in targets))
        reasons = {"card_changed", "fenced", "returned", "auth_changed"} if digital else {
            "physical_return", "reissued", "card_changed", "auth_changed"}
        require(data["reason"] in reasons)
        self._db.execute("UPDATE c16_projections SET active=0,projection_revision=? WHERE card_id=?",
                         (data["projection_revision"], data["card_id"]))
        if not digital and data["reason"] in ("physical_return", "reissued"):
            self._db.execute("UPDATE assignments SET closed_at=? WHERE loan_id=? AND closed_at IS NULL",
                             (self._clock().isoformat(), data["loan_id"]))
        # Digital invalidation never releases/closes/reassigns an authoritative loan.

    def _assignment(self, data, *, generation):
        require_domain(self._db)
        keys = ("loan_id", "card_id", "publisher_id", "account_id", "card_revision",
                "loan_revision", "cycle_revision", "auth_revision", "issued_date", "cycle_start")
        for key in keys[:4]:
            uuid(data[key])
        previous = self._db.execute("SELECT * FROM assignments WHERE loan_id=?", (data["loan_id"],))
        names = [col[0] for col in previous.description]
        row = previous.fetchone()
        if row is not None:
            row = dict(zip(names, row))
            require(row["closed_at"] is None and all(row[k] == data[k] for k in (
                "card_id", "publisher_id", "account_id", "scope", "issued_date"))
                and row["generation"] == generation)
            for key in ("card_revision", "loan_revision", "cycle_revision", "auth_revision"):
                require(data[key] >= row[key])
            if data["cycle_revision"] > row["cycle_revision"]:
                require(data["loan_revision"] > row["loan_revision"])
            if data["cycle_start"] != row["cycle_start"]:
                require(data["loan_revision"] > row["loan_revision"]
                        and data["cycle_revision"] > row["cycle_revision"]
                        and day(data["cycle_start"]) > day(row["cycle_start"]))
            self._db.execute("""UPDATE assignments SET card_revision=?,loan_revision=?,
                cycle_revision=?,auth_revision=?,cycle_start=? WHERE loan_id=?""",
                tuple(data[k] for k in ("card_revision", "loan_revision", "cycle_revision",
                                       "auth_revision", "cycle_start", "loan_id")))
        else:
            columns = keys + ("scope", "generation")
            self._db.execute("INSERT INTO assignments(" + ",".join(columns) + ") VALUES (" +
                             ",".join("?" for _ in columns) + ")",
                             tuple(data[k] for k in keys) + (data["scope"], generation))

    def index_digital_loan(self, loan_id):
        """Trusted P ledger -> read index, NOT a claim or Desktop assignment.

        Later C64 composes this with its authoritative loan commit. This method
        takes only a lookup ID and re-reads independent P proof under the lock.
        """
        with self._atomic():
            status = self.digital_loan_status(loan_id)
            require(type(status) is DigitalLoanStatus and status.active is True
                    and status.fenced is False and status.loan_id == loan_id)
            self._fresh(status.freshness)
            account_freshness = self._account(status.account_id, status.publisher_id, status.auth_revision)
            proof = self.card(status.card_id)
            data = proof.payload
            self._policy()._grant(proof, data)
            require(all(getattr(status, k) == data[k] for k in GRANT_KEYS - {"card_id"})
                    and status.card_id == data["card_id"])
            for key in ("card_revision", "loan_revision", "cycle_revision", "auth_revision"):
                _revision(getattr(status, key))
            require(day(status.issued_date) <= day(status.cycle_start))
            assignment = {k: getattr(status, k) for k in (
                "loan_id", "card_id", "publisher_id", "account_id", "card_revision",
                "loan_revision", "cycle_revision", "auth_revision", "issued_date", "cycle_start")}
            assignment["scope"] = DIGITAL
            self._assignment(assignment, generation=status.generation)
            final_account = self._account(status.account_id, status.publisher_id, status.auth_revision)
            # Last potentially delaying authority callback has returned. Keep
            # every original proof: a refreshed account/projection cannot extend
            # the deadline that authorized this operation's tentative mutation.
            proofs = (status.freshness, proof.freshness, account_freshness, final_account)
            for freshness in proofs:
                self._fresh(freshness)
            return proofs

    def mine(self, policy, session, *, loan_id=None, final_checks=None):
        """Minimal summaries. IDs are lookups; identity comes solely from B11.

        Revalidate all selected records under the same writer lock. Invalid
        own rows fail closed, never return a partially authorized response.
        No card details, addresses, IB, assets or URLs leave this API.
        """
        require(type(policy) is AccessPolicy and policy._db is self._db
                and policy._authority is self)
        with self._atomic():
            actor, instance = policy._actor(session)
            if loan_id is None:
                ids = [row[0] for row in self._db.execute("""SELECT loan_id FROM assignments
                    WHERE account_id=? AND publisher_id=? AND closed_at IS NULL ORDER BY loan_id""",
                    (actor.account_id, actor.publisher_id))]
            else:
                ids = [uuid(loan_id)]
            result, deadlines, proofs, snapshots = [], [], [actor.freshness], []
            account = self._accounts._binding(session.account_id)
            for lid in ids:
                row, proof, data = policy._loan(session, lid, proofs=proofs)
                snapshots.append((lid, self._record(row["card_id"]), self._db.execute(
                    "SELECT * FROM assignments WHERE loan_id=?", (lid,)).fetchone(), row["card_id"]))
                if row["scope"] == PHYSICAL:
                    deadlines.append(_time(data["expires_at"]))
                if row["scope"] == DIGITAL:
                    # B09 own_card predates the independent P ledger seam.
                    # Reuse its stronger digital status check, never the row alone.
                    proofs.extend(policy._group_digital(row, instance))
                    status = self.digital_loan_status(lid)
                    require(type(status) is DigitalLoanStatus)
                    proofs.append(self._fresh(status.freshness))
                base = policy._base(data)
                result.append({k: base[k] for k in (
                    "card_id", "number", "name", "area", "visit_count", "last_completed_date")})
                result[-1].update({k: row[k] for k in (
                    "loan_id", "card_revision", "loan_revision", "cycle_revision",
                    "issued_date", "cycle_start")})
                result[-1].update(projection_revision=data["projection_revision"], status="active",
                                  loan_type="digital" if row["scope"] == DIGITAL else "physical")
            # Read linearizes here, after processing and all proof callbacks.
            # Repeat checks against the final clock to catch expiry mid-list.
            final, _ = policy._actor(session)
            proofs.append(final.freshness)
            for lid in ids:
                row, _, _ = policy._loan(session, lid, proofs=proofs)
                if row["scope"] == DIGITAL:
                    proofs.extend(policy._group_digital(row, instance))
            def check():
                require(self._db.in_transaction and self._accounts._binding(session.account_id) == account)
                for lid, record, assignment, card in snapshots:
                    require(self._record(card) == record and self._db.execute(
                        "SELECT * FROM assignments WHERE loan_id=?", (lid,)).fetchone() == assignment)
                return self._fresh_all(proofs, expiry=min(deadlines) if deadlines else None)
            check()
            if final_checks is not None:
                final_checks.append(check)
            return {"assignments": result}

    def routes(self):
        """Explicit B62 opt-in; no default/public endpoint or new wire fields."""
        from .content_profile import loads
        from .content_transport import Route, ProtectedResult

        def validate(body):
            return loads(body) == {}

        def read(policy, session, evidence):
            require(validate(evidence.body))
            checks = []
            result = self.mine(policy, session, final_checks=checks)
            def check():
                return min(verify() for verify in checks)
            return ProtectedResult(result, check)

        return {"cards.mine": Route(validate, read, read)}
