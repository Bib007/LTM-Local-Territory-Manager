"""C65 synthetic-only IB authority, using C17/C18 and the existing A05 events.

D remains master of confirmed IB entries and administrative decisions. No
production adapter, listener, public admin route, or new A05 wire type.
"""
from datetime import datetime, timezone
import hmac
import re
import secrets
from dataclasses import dataclass
from zoneinfo import ZoneInfo
from uuid import uuid4

from .domain_guard import require_domain

from . import content_profile as profile
from .access_policy import DIGITAL, day, emergency_stopped, require, sequence, string, uuid
from .card_assignments import _load, _pack, _revision
from .card_delivery import ProtectedCardDelivery, REQUEST_KEYS, REVISION_KEYS, _details, _digest
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .reservations import _time_from_evidence

EXTRAS = frozenset(("ib_entries", "ib_count"))
OPS = {
    "ib.address.reports": ("ib.address.report", frozenset(("address_id", "address_revision", "ib_date"))),
    "ib.note.requests": ("ib.note.request", frozenset(("note", "ib_date"))),
    "ib.delete.requests": ("ib.delete.request", frozenset(("ib_id", "expected_ib_revision"))),
    "ib.date.requests": ("ib.date.request", frozenset(("ib_id", "expected_ib_revision", "new_date"))),
}
OPEN = frozenset(("pending_desktop", "pending_admin"))
TERMINAL = frozenset(("approved", "rejected", "conflict", "new_in_desktop"))
SNAPSHOT_BINDING = ("card_id", "generation", "handover_id", "projection_revision", "card_revision")
SNAPSHOT_FIELDS = frozenset(SNAPSHOT_BINDING) | {"snapshot_version","previous_ib_revision","ib_revision",
    "result_event_id","result_envelope_sha256","result_sequence","case_id","ib_entries"}


def _note(value):
    value = string(value, 2000)
    require(bool(value.strip()) and not any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in value))
    return value


@dataclass(frozen=True, repr=False)
class IBResultApproval:
    """Internal D adapter proof of exact result AND durable originating event.

    admin_authorized is an independent verification in D, never a browser
    role, field, or inference from a syntactically valid result event.
    """
    result_sha256: str
    request_event_id: str
    request_payload_sha256: str
    admin_authorized: bool
    freshness: object
    snapshot: bytes | None = None


class IBChanges(ProtectedCardDelivery):
    _event_types = ProtectedCardDelivery._event_types | {"ib.case.result"}

    def __init__(self, db, accounts, *, authority, stream_id, clock=None,
                 synthetic_ib_enabled=False, authoritative_snapshots=False, synthetic_ib_display=False,
                 synthetic_ib_edit=False, synthetic_ib_case_list=False):
        super().__init__(db, accounts, authority=authority, stream_id=stream_id, clock=clock)
        require(type(synthetic_ib_enabled) is bool)
        require(type(authoritative_snapshots) is bool and (not authoritative_snapshots or synthetic_ib_enabled))
        require(type(synthetic_ib_display) is bool and (not synthetic_ib_display or synthetic_ib_enabled))
        require(type(synthetic_ib_edit) is bool and (not synthetic_ib_edit or synthetic_ib_display))
        require(type(synthetic_ib_case_list) is bool and
                (not synthetic_ib_case_list or synthetic_ib_display))
        self._synthetic_ib_case_list = synthetic_ib_case_list
        self._edit_key = secrets.token_bytes(32) if synthetic_ib_edit else None
        self._authoritative_snapshots = authoritative_snapshots
        self._synthetic_ib_display = synthetic_ib_display
        # Keep the existing instance/config/B09/B10/B11 production IB gate
        # closed. This separate trusted service opt-in is for synthetic
        # fixtures ONLY and is never read from a browser or environment.
        self._synthetic_ib_enabled = synthetic_ib_enabled
        self._ib_routes = {
            op: Route(self._validator(op), self.submit, self.retry_submit) for op in OPS
        }
        self._ib_routes["ib.cases"] = Route(self._validator("ib.cases"), self.case_status, self.case_status)
        if synthetic_ib_display:
            self._ib_routes["ib.entries"] = Route(self._validator("ib.entries"),
                                                  self.display_read, self.display_read)

        if synthetic_ib_case_list:
            self._ib_routes["ib.cases.mine"] = Route(self._validator("ib.cases.mine"),
                                                      self.own_case_counts, self.own_case_counts)

    def _ib_gate(self):
        require_domain(self._db)
        require(self._db.in_transaction and self._synthetic_ib_enabled is True
                and not emergency_stopped(self._db))

    def routes(self):
        routes = super().routes()
        if self._synthetic_ib_enabled is True:
            routes.update(self._ib_routes)
        return routes

    def ingest_desktop(self, raw, *, final_checks=None):
        # Before even the exact duplicate path, disable all IB intake.
        with self._atomic():
            obj = _load(raw)
            require(type(obj) is dict and type(obj.get("payload")) is dict)
            data = obj["payload"]
            ib = obj.get("event_type") == "ib.case.result" or bool(
                data.keys() & (EXTRAS | {"s12_ib_back"}))
            if not ib:
                return super().ingest_desktop(raw, final_checks=final_checks)
            self._ib_gate()
            # D66 must retain these guards through its OUTER durable commit.
            require(type(final_checks) is list)
            checks = []
            result = super().ingest_desktop(raw, final_checks=checks)
            def guard():
                self._ib_gate()
                return min(check() for check in checks)
            guard()
            final_checks.append(guard)
            return result

    def _incoming_tables(self, event):
        if event["event_type"] == "ib.case.result":
            self._ib_gate()
            return "c65_events", "c65_inbound_receipts"
        return super()._incoming_tables(event)

    def _outgoing_tables(self, kind):
        if kind in {item[0] for item in OPS.values()}:
            self._ib_gate()
            return "c65_events", "c65_outbox"
        return super()._outgoing_tables(kind)

    def _projection_extras(self, data, *, digital):
        extras = frozenset(data.keys() & EXTRAS)
        if extras:
            self._ib_gate()
            require(digital and "ib_entries" in extras)
        # s12_ib_back is deliberately NOT accepted by this service.
        return extras

    def _validate_entries(self, data, *, require_known_addresses=True):
        addresses = {entry["address_id"] for entry in data["card"]["addresses"]} if require_known_addresses else None
        ids, seen_addresses, entries = set(), set(), []
        for entry in sequence(data["ib_entries"], 10000):
            require(type(entry) is dict and entry.keys() in (
                {"ib_id", "ib_revision", "ib_date", "address_id"},
                {"ib_id", "ib_revision", "ib_date", "approved_note"}))
            iid = uuid(entry["ib_id"])
            require(iid not in ids)
            ids.add(iid)
            _revision(entry["ib_revision"])
            self._date(entry["ib_date"])
            if "address_id" in entry:
                aid = uuid(entry["address_id"])
                require((addresses is None or aid in addresses) and aid not in seen_addresses)
                seen_addresses.add(aid)
            else:
                _note(entry["approved_note"])
            entries.append(entry)
        if "ib_count" in data:
            require(type(data["ib_count"]) is int and data["ib_count"] == len(entries))
        return entries

    def _project(self, data, old, *, digital):
        extras = self._projection_extras(data, digital=digital)
        if extras:
            self._validate_entries(data)
        proofs = super()._project(data, old, digital=digital)
        self._db.execute("DELETE FROM c65_projection_ib WHERE card_id=?", (data["card_id"],))
        if extras:
            self._ib_gate()
            self._db.execute("INSERT INTO c65_projection_ib VALUES (?,?,?,?)",
                (data["card_id"], data["projection_revision"], data["generation"],
                 _pack({k:data[k] for k in extras})))
        return proofs

    def _ib_projection(self, card):
        require_domain(self._db)
        return self._db.execute("SELECT projection_revision,generation,extras FROM c65_projection_ib WHERE card_id=?",
                                (card,)).fetchone()

    def _snapshot(self, session, data, *, material=True):
        before = super()._snapshot(session, data, material=material)
        if not material:
            return before
        # Extend C17's receipt snapshot slot, also checked by its claim guard.
        return (*before[:9], (before[9], self._ib_projection(data["card_id"]), self._refreshed(data)))

    def _refreshed(self, binding):
        if not self._authoritative_snapshots or binding.get("generation") is None:
            return None
        row = self._db.execute("SELECT envelope FROM d66_ib_snapshots WHERE card_id=?",(binding["card_id"],)).fetchone()
        if row is not None:
            data = _load(row[0])
            if all(data[key] == binding[key] for key in ("generation","projection_revision","card_revision")):
                return row[0]
        return None

    def _material(self, data, material):
        extra = self._ib_projection(data["card_id"])
        if extra is not None:
            require(extra[:2] == (data["projection_revision"], data["generation"]))
            extras = _load(extra[2])
            require(type(extras) is dict and "ib_entries" in extras and extras.keys() <= EXTRAS)
            data = dict(data, **extras)
        # C17 reconstructs and verifies the exact ORIGINAL A05 full projection
        # and receipt. Its ordinary detail/S12 response still has no IB fields.
        return super()._material(data, material)

    def _date(self, value):
        # A05's synthetic Danish service-day zone, not a production clock adapter.
        result = day(value)
        require(result <= self._clock().astimezone(ZoneInfo("Europe/Copenhagen")).date())
        return result.isoformat()

    @staticmethod
    def _binding(data):
        require(type(data) is dict and REQUEST_KEYS <= data.keys())
        result = {k:data[k] for k in REQUEST_KEYS}
        for key in ("card_id", "loan_id"):
            uuid(result[key])
        for key in REVISION_KEYS | {"generation"}:
            _revision(result[key])
        return result

    @classmethod
    def _request_body(cls, op, raw):
        data = profile.loads(raw)
        cls._binding(data)
        if op in ("ib.entries", "ib.cases.mine"):
            require(data.keys() == REQUEST_KEYS)
            return data
        if op == "ib.cases":
            require(data.keys() == REQUEST_KEYS | {"case_id"})
            uuid(data["case_id"])
            return data
        if op in ("ib.date.requests","ib.delete.requests") and "entry_ref" in data:
            extra = {"new_date"} if op == "ib.date.requests" else set()
            require(data.keys() == REQUEST_KEYS | extra | {"idempotency_key","entry_ref"})
            require(type(data["entry_ref"]) is str and re.fullmatch(r"[0-9]{10}\.[a-f0-9]{64}",data["entry_ref"]))
        else:
            require(op in OPS and data.keys() == REQUEST_KEYS | OPS[op][1] | {"idempotency_key"})
        profile.uuid(data["idempotency_key"], random=True)
        for key in ("address_id", "ib_id"):
            if key in data:
                uuid(data[key])
        for key in ("address_revision", "expected_ib_revision"):
            if key in data:
                _revision(data[key])
        for key in ("ib_date", "new_date"):
            if key in data:
                day(data[key])
        if "note" in data:
            _note(data["note"])
        return data

    @classmethod
    def _validator(cls, op):
        def validate(raw):
            cls._request_body(op, raw)
            return True
        return validate

    def _evidence(self, session, evidence):
        self._ib_gate()
        require(type(evidence) is VerifiedEnvelope
                and evidence.contract_version == self._contract_version
                and (evidence.installation_id,evidence.epoch_id,evidence.auth_revision) ==
                    (session.installation_id,session.epoch_id,session.auth_revision)
                and _digest(evidence.body) == evidence.payload_sha256
                and type(evidence.issued_at) is int and type(evidence.expires_at) is int
                and 0 < evidence.expires_at-evidence.issued_at <= profile.TTL
                and evidence.issued_at <= self._clock().timestamp() < evidence.expires_at)
        uuid(evidence.request_id)
        uuid(evidence.operation_id)
        body = self._request_body(evidence.operation, evidence.body)
        require(profile.canonical(body) == evidence.body)
        return body

    def _authorized(self, policy, session, binding):
        self._ib_gate()
        self._require_policy(policy)
        require(binding["auth_revision"] == session.auth_revision)
        actor, _ = policy._actor(session)
        # Foreign scope must fail BEFORE reading any IB or material BLOB.
        require(self._db.execute("""SELECT 1 FROM assignments WHERE loan_id=? AND card_id=?
            AND account_id=? AND publisher_id=? AND auth_revision=? AND closed_at IS NULL
            AND card_revision=? AND loan_revision=? AND cycle_revision=? AND generation=? AND scope=?""",
            (binding["loan_id"],binding["card_id"],session.account_id,session.publisher_id,
             session.auth_revision,binding["card_revision"],binding["loan_revision"],
             binding["cycle_revision"],binding["generation"],DIGITAL)).fetchone() is not None)
        before = self._snapshot(session, binding)
        row, data, proofs, expiry = self._authorize(policy, session, binding, before)
        require(row["scope"] == DIGITAL and expiry is None)
        full, _ = self._material(data, before[8])
        # Absence of an authoritative IB projection is not an empty list.
        require("ib_entries" in full)
        current = full
        refreshed = self._refreshed(binding)
        if refreshed is not None:
            snapshot = _load(refreshed)
            require(snapshot["handover_id"] == full["handover_id"])
            current = dict(full,ib_entries=snapshot["ib_entries"],ib_count=len(snapshot["ib_entries"]))
        entries = self._validate_entries(current)
        addresses = _details(full)[1]
        return before, (actor.freshness, *proofs), entries, addresses

    def _cases(self, card):
        require_domain(self._db)
        return (
            self._db.execute("SELECT * FROM c65_cases WHERE card_id=? ORDER BY case_id", (card,)).fetchall(),
            self._db.execute("""SELECT r.* FROM c65_results r JOIN c65_cases c ON r.case_id=c.case_id
                WHERE c.card_id=? ORDER BY r.case_id,r.case_revision""", (card,)).fetchall(),
        )

    def _finish(self, policy, session, binding, before, proofs, result, evidence=None):
        saved_cases = self._cases(binding["card_id"])
        # Preserve BOTH original and later proofs; recheck after all callbacks
        # and the response sealing in B62, under the same writer transaction.
        current, more, _, _ = self._authorized(policy, session, binding)
        require(current == before)
        proofs = (*proofs, *more)
        def guard():
            self._ib_gate()
            require(self._snapshot(session,binding) == before
                    and self._cases(binding["card_id"]) == saved_cases)
            expiry = _time_from_evidence(evidence) if evidence is not None else None
            if evidence is not None and evidence.operation in ("ib.date.requests","ib.delete.requests"):
                ref = profile.loads(evidence.body).get("entry_ref")
                if ref is not None:
                    require(self._synthetic_ib_display and self._edit_key is not None)
                    issued = int(ref.split(".")[0])
                    require(self._clock().timestamp() >= issued)
                    expiry = min(expiry,datetime.fromtimestamp(issued+300,timezone.utc))
            return self._fresh_all(proofs, expiry=expiry)
        require(len(profile.canonical(result)) <= profile.PAYLOAD_LIMIT)
        guard()
        return ProtectedResult(result, guard)

    def _later_approvals(self, binding):
        # Compare actual verified D stream order, not wall-clock timestamps or
        # the originating borrower's generation. A decision after a new
        # projection may affect that new loan; an older decision is already
        # covered by the newer authoritative projection.
        i, epoch = self._instance()
        rows = self._db.execute("""SELECT e.installation_id,e.stream_id,e.stream_sequence
            FROM c17_material m JOIN events e ON e.payload_sha256=m.payload_sha256
            JOIN c16_receipts r ON r.event_id=e.event_id
            WHERE m.card_id=? AND m.projection_revision=? AND e.peer_id=?
            AND e.security_epoch_id=? AND e.event_type='card.projection.upsert'""",
            (binding["card_id"],binding["projection_revision"],i,epoch)).fetchall()
        require(len(rows) == 1)
        peer, stream, seq = rows[0]
        refreshed = self._refreshed(binding)
        if refreshed:
            seq = max(seq,_load(refreshed)["result_sequence"])
        return self._db.execute("""SELECT c.kind,c.ib_id,c.expected_ib_revision,c.address_id,c.note_sha256
            FROM c65_cases c JOIN c65_results r ON r.case_id=c.case_id AND r.case_revision=c.case_revision
            JOIN c65_events e ON e.event_id=r.event_id
            WHERE c.card_id=? AND c.status IN ('approved','new_in_desktop')
            AND e.peer_id=? AND e.security_epoch_id=? AND e.installation_id=? AND e.stream_id=?
            AND e.stream_sequence>?""",(binding["card_id"],i,epoch,peer,stream,seq)).fetchall()

    def _overlay(self, binding, entries, *, later=None):
        """Return only provably current entries, or an unavailable list.

        A05 result does not carry authoritative entry content/revision. Even
        an existing ib_id is not proof that the approved content is already
        present. In particular a free note may become ANY list address.
        Do not present a partial/old list as current or use it for new writes.
        Only an exact, proven deletion can be safely hidden without refresh.
        """
        deleted = set()
        by_id = {entry["ib_id"]:entry["ib_revision"] for entry in entries}
        if later is None:
            later = self._later_approvals(binding)
        for kind, iid, revision, _, _ in later:
            if kind != "ib.delete.request":
                return [], True
            if iid in by_id:
                if by_id[iid] != revision:
                    # An approval against another revision cannot prove what
                    # the current authoritative entry contains.
                    return [], True
                deleted.add((iid,revision))
        return [e for e in entries if (e["ib_id"],e["ib_revision"]) not in deleted], False

    def list_entries(self, policy, session, binding, *, final_checks):
        """Trusted internal read seam. A05 has no standalone list operation.

        The caller must retain final_checks until its authorized encrypted
        response/outer commit. Do not expose this as an unsealed HTTP API.
        requires_refresh=True means the list is unavailable, NOT an
        authoritative empty list. D66 must provide the authoritative refresh.
        """
        require(type(final_checks) is list and type(binding) is dict and binding.keys() == REQUEST_KEYS)
        binding = self._binding(binding)
        with self._atomic():
            before, proofs, entries, _ = self._authorized(policy, session, binding)
            entries, refresh = self._overlay(binding,entries)
            result = self._finish(policy,session,binding,before,proofs,
                                  {"entries":entries,"requires_refresh":refresh})
            final_checks.append(result.final_check)
            return result.result

    def display_entries(self, policy, session, binding, *, final_checks):
        """Minimized E68 read for a future protected synthetic composition.

        This internal seam never changes the production IB gate. Only a
        current own digital assignment can receive this list.
        An unavailable snapshot is not the same as an authoritative empty list.
        """
        require(type(final_checks) is list and type(binding) is dict and binding.keys() == REQUEST_KEYS)
        binding = self._binding(binding)
        with self._atomic():
            result = self._display_locked(policy, session, binding)
            final_checks.append(result.final_check)
            return result.result

    def _edit_ref(self, session, evidence, binding, entry, issued):
        require(self._synthetic_ib_display and self._edit_key is not None)
        material = profile.canonical([issued,session.epoch_id,session.account_id,evidence.session_id,
                                      binding,entry["ib_id"],entry["ib_revision"],entry["address_id"],entry["ib_date"]])
        return str(issued)+"."+hmac.digest(self._edit_key,material,"sha256").hex()

    def _resolve_ref(self, session, evidence, binding, entries, ref):
        issued = int(ref.split(".")[0])
        require(issued <= self._clock().timestamp() < issued+300)
        matches = [entry for entry in entries if "address_id" in entry and
                   hmac.compare_digest(self._edit_ref(session,evidence,binding,entry,issued),ref)]
        require(len(matches)==1)
        return matches[0]["ib_id"],matches[0]["ib_revision"]

    def _display_locked(self, policy, session, binding, evidence=None):
        before, proofs, entries, addresses = self._authorized(policy, session, binding)
        entries, refresh = self._overlay(binding, entries)
        if refresh:
            payload = {"state":"unavailable"}
        else:
            labels = {row["address_id"]:row["label"] for row in addresses}
            rows = []
            issued = int(self._clock().timestamp())
            for entry in entries:
                if "address_id" not in entry:
                    continue
                row = {"address":labels[entry["address_id"]],"date":entry["ib_date"]}
                if evidence is not None and self._edit_key is not None:
                    row["entry_ref"] = self._edit_ref(session,evidence,binding,entry,issued)
                rows.append(row)
            payload = {"state":"ready","entries":rows}
        return self._finish(policy, session, binding, before, proofs, payload, evidence)

    def display_read(self, policy, session, evidence):
        """Explicit synthetic B62 read, never an HTTP endpoint on its own."""
        with self._atomic():
            require(self._synthetic_ib_display is True and evidence.operation == "ib.entries")
            data = self._evidence(session, evidence)
            result = self._display_locked(policy, session, self._binding(data), evidence)
            def guard():
                require(self._synthetic_ib_display is True)
                return result.final_check()
            guard()
            return ProtectedResult(result.result, guard)

    def _ib_receipt(self, session, evidence, data):
        rows = self._db.execute("""SELECT case_id,request_id,operation_id,idempotency_key,payload_sha256
            FROM c65_cases WHERE account_id=? AND epoch_id=? AND
            (request_id=? OR operation_id=? OR idempotency_key=?)""",
            (session.account_id,session.epoch_id,evidence.request_id,evidence.operation_id,data["idempotency_key"])).fetchall()
        if not rows:
            return None
        require(len(rows) == 1 and rows[0][1:] == (evidence.request_id,evidence.operation_id,
                data["idempotency_key"],evidence.payload_sha256))
        return rows[0][0]

    @staticmethod
    def _accepted(case):
        # Durable receipt of submission only; never permanent D approval.
        return {"case_id":case,"case_revision":1,"accepted":True}

    def retry_submit(self, policy, session, evidence):
        return self._submit(policy,session,evidence,retry_only=True)

    def submit(self, policy, session, evidence):
        return self._submit(policy,session,evidence,retry_only=False)

    def _submit(self, policy, session, evidence, *, retry_only):
        with self._atomic():
            data = self._evidence(session,evidence)
            require(evidence.operation in OPS)
            binding = self._binding(data)
            before, proofs, entries, addresses = self._authorized(policy,session,binding)
            if evidence.operation in ("ib.date.requests","ib.delete.requests"):
                require(("entry_ref" in data) == (self._edit_key is not None))
                if "entry_ref" in data:
                    require(self._synthetic_ib_display)
            existing = self._ib_receipt(session,evidence,data)
            if existing is not None:
                return self._finish(policy,session,binding,before,proofs,self._accepted(existing),evidence)
            require(not retry_only)
            from .storage import require_open_d21_admission
            require_open_d21_admission(self._db,session)
            # Exact authorized retries above must still return the original
            # receipt. A new request must never use incomplete IB knowledge
            # for address/note deduplication or an expected IB revision.
            kind = OPS[evidence.operation][0]
            later = self._later_approvals(binding)
            _, refresh = self._overlay(binding,entries,later=later)
            require(not refresh)
            case = str(uuid4())
            card, loan = binding["card_id"],binding["loan_id"]
            payload = {"case_id":case,"case_revision":1}
            iid = aid = expected = notehash = None
            status = "pending_admin"
            if kind == "ib.address.report":
                aid = data["address_id"]
                require(any((a["address_id"],a["address_revision"]) ==
                            (aid,data["address_revision"]) for a in addresses))
                require(not any(e.get("address_id") == aid for e in entries))
                require(not any(k == kind and a == aid for k,_,_,a,_ in later))
                require(not self._db.execute("""SELECT 1 FROM c65_cases WHERE card_id=? AND address_id=?
                    AND status='pending_desktop'""",(card,aid)).fetchone())
                iid = str(uuid4())
                payload.update(card_id=card,loan_id=loan,address_id=aid,address_revision=data["address_revision"],
                               ib_id=iid,ib_date=self._date(data["ib_date"]))
                status = "pending_desktop"  # O03: no admin review; D revalidates.
            elif kind == "ib.note.request":
                note = data["note"]
                require(not any(e.get("approved_note") == note for e in entries))
                notehash = _digest(note.encode("utf-8"))
                require(not any(k == kind and n == notehash for k,_,_,_,n in later))
                require(not self._db.execute("""SELECT 1 FROM c65_cases WHERE card_id=? AND note_sha256=?
                    AND status='pending_admin'""",(card,notehash)).fetchone())
                payload.update(card_id=card,loan_id=loan,note=note,ib_date=self._date(data["ib_date"]))
            else:
                if "entry_ref" in data:
                    iid, expected = self._resolve_ref(session,evidence,binding,entries,data["entry_ref"])
                else:
                    iid, expected = data["ib_id"],data["expected_ib_revision"]
                require(any((e["ib_id"],e["ib_revision"]) == (iid,expected) for e in entries))
                require(not any(k in ("ib.delete.request","ib.date.request") and (j,r) == (iid,expected)
                                for k,j,r,_,_ in later))
                require(not self._db.execute("""SELECT 1 FROM c65_cases WHERE card_id=? AND ib_id=?
                    AND kind IN ('ib.delete.request','ib.date.request') AND status='pending_admin'""",(card,iid)).fetchone())
                payload.update(ib_id=iid,expected_ib_revision=expected)
                if kind == "ib.date.request":
                    payload["new_date"] = self._date(data["new_date"])
                    require(any(e["ib_id"] == iid and e["ib_date"] != payload["new_date"] for e in entries))
            event = self._append(kind,payload,evidence.request_id,evidence.operation_id)
            self._db.execute("""INSERT INTO c65_cases
                (case_id,card_id,loan_id,generation,projection_revision,account_id,epoch_id,auth_revision,
                 request_id,operation_id,idempotency_key,payload_sha256,event_id,kind,ib_id,address_id,
                 expected_ib_revision,note_sha256,case_revision,status)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (case,card,loan,binding["generation"],binding["projection_revision"],session.account_id,
                 session.epoch_id,session.auth_revision,evidence.request_id,evidence.operation_id,
                 data["idempotency_key"],evidence.payload_sha256,event["event_id"],kind,iid,aid,expected,notehash,1,status))
            if self._authoritative_snapshots:
                source = self._db.execute("SELECT last_sequence FROM c16_source WHERE singleton=1").fetchone()
                require(source is not None)
                self._db.execute("INSERT INTO d66_ib_submission_contexts VALUES (?,?)",(case,source[0]))
            return self._finish(policy,session,binding,before,proofs,self._accepted(case),evidence)

    def own_case_counts(self, policy, session, evidence):
        """Synthetic own-card status after fresh login; no receipts, notes or IDs."""
        with self._atomic():
            require(self._synthetic_ib_case_list is True and evidence.operation == "ib.cases.mine")
            binding = self._binding(self._evidence(session, evidence))
            before, proofs, _, _ = self._authorized(policy, session, binding)
            rows = self._db.execute("""SELECT status, COUNT(*) FROM c65_cases
                WHERE card_id=? AND loan_id=? AND generation=? AND projection_revision=?
                  AND account_id=? AND epoch_id=? AND auth_revision=?
                GROUP BY status ORDER BY status""",
                (binding["card_id"],binding["loan_id"],binding["generation"],
                 binding["projection_revision"],session.account_id,session.epoch_id,
                 session.auth_revision)).fetchall()
            result = self._finish(policy, session, binding, before, proofs,
                                  {"statuses": [dict(status=status,count=count) for status,count in rows]},
                                  evidence)
            def guard():
                require(self._synthetic_ib_case_list is True)
                return result.final_check()
            guard()
            return ProtectedResult(result.result, guard)

    def case_status(self, policy, session, evidence):
        with self._atomic():
            data = self._evidence(session,evidence)
            require(evidence.operation == "ib.cases")
            binding = self._binding(data)
            before, proofs, _, _ = self._authorized(policy,session,binding)
            row = self._db.execute("""SELECT case_revision,status,ib_id FROM c65_cases WHERE case_id=?
                AND card_id=? AND loan_id=? AND generation=? AND projection_revision=?
                AND account_id=? AND epoch_id=? AND auth_revision=?""",
                (data["case_id"],binding["card_id"],binding["loan_id"],binding["generation"],
                 binding["projection_revision"],session.account_id,session.epoch_id,session.auth_revision)).fetchone()
            require(row is not None)
            # pending_desktop is INTERNAL: no A05 permanent status before D.
            result = {"case_id":data["case_id"],"case_revision":row[0]}
            if row[1] == "pending_desktop":
                result["pending_desktop"] = True
            else:
                result["status"] = row[1]
                if self._edit_key is None and row[1] in ("approved","new_in_desktop") and row[2] is not None:
                    result["ib_id"] = row[2]
            return self._finish(policy,session,binding,before,proofs,result,evidence)

    def _result_identity(self, event, original):
        """A05 §1: one immutable inbound result per logical identity.

        C16 handles exact envelope retries BEFORE this path. A new event ID
        or sequence cannot recycle a committed request/operation identity,
        even with the same payload. A later case revision is a distinct D
        decision and must have fresh inbound identifiers.

        Request correlation to P is allowed in the reverse direction, but
        only to the exact originating event proven by the D adapter. If D
        echoes P's operation ID, it must echo its request ID as well. A fresh
        D operation may echo the originating request ID for its first result.
        """
        installation, peer, epoch = (event[k] for k in
            ("installation_id","peer_id","security_epoch_id"))
        request, operation = event["request_id"], event["operation_id"]
        for table in self._event_tables():
            # Scope by direction/peer/epoch, not stream or case revision.
            # Also reject collisions with existing D-originated C16/C64
            # events. D66 will own the common inbox's complete dedup policy.
            require(not self._db.execute("SELECT 1 FROM "+table+"""
                WHERE installation_id=? AND peer_id=? AND security_epoch_id=?
                AND (request_id=? OR operation_id=?)""",
                (installation,peer,epoch,request,operation)).fetchone())
            # Reversed direction: an echo is not an inbound identity reuse.
            # But it must not refer to another case or an unrelated P event,
            # including ambiguities across different browser accounts.
            rows = self._db.execute("SELECT event_id FROM "+table+"""
                WHERE installation_id=? AND peer_id=? AND security_epoch_id=?
                AND (request_id=? OR operation_id=?)""",
                (peer,installation,epoch,request,operation)).fetchall()
            require(all(row[0] == original["event_id"] for row in rows))
        if operation == original["operation_id"]:
            require(request == original["request_id"])

    def _extra_event(self, event, evidence):
        if event["event_type"] != "ib.case.result":
            return super()._extra_event(event,evidence)
        self._ib_gate()
        data = event["payload"]
        require(data.keys() in ({"case_id","case_revision","status"},
                                {"case_id","case_revision","status","ib_id"}))
        case = uuid(data["case_id"])
        revision = _revision(data["case_revision"])
        status = data["status"]
        require(type(status) is str and status in TERMINAL | {"pending_admin"})
        iid = uuid(data["ib_id"]) if "ib_id" in data else None
        row = self._db.execute("SELECT kind,ib_id,case_revision,status,event_id FROM c65_cases WHERE case_id=?",(case,)).fetchone()
        require(row is not None and row[3] in OPEN and revision == row[2]+1)
        kind, original_id = row[:2]
        if kind == "ib.address.report":
            require(status in ("new_in_desktop","rejected","conflict"))
        if status == "new_in_desktop":
            require(kind in ("ib.address.report","ib.note.request") and iid is not None)
        if kind != "ib.note.request" and iid is not None:
            require(iid == original_id)
        if kind == "ib.note.request" and iid is not None:
            require(status in ("approved","new_in_desktop"))
        # No client-controlled administrator route. D proof correlates the
        # exact historical submission even after return/revoke/deactivation.
        original = self._proof_event(row[4])
        require(original["event_type"] == kind and original["payload"]["case_id"] == case
                and (original["peer_id"],original["installation_id"],original["security_epoch_id"]) ==
                    (event["installation_id"],event["peer_id"],event["security_epoch_id"]))
        self._result_identity(event,original)
        verify = getattr(self._source,"verify_ib_result",None)
        require(callable(verify))
        proof = verify(_pack(event),_pack(original))
        require(type(proof) is IBResultApproval and proof.result_sha256 == _digest(_pack(event))
                and proof.request_event_id == original["event_id"]
                and proof.request_payload_sha256 == original["payload_sha256"]
                and type(proof.admin_authorized) is bool)
        if kind != "ib.address.report" and (status in ("approved","rejected","new_in_desktop")
                                            or self._authoritative_snapshots and status == "conflict"):
            require(proof.admin_authorized is True)
        fresh = self._fresh(proof.freshness)
        if self._authoritative_snapshots:
            if status in ("approved","new_in_desktop"):
                self._accept_snapshot(event,original,proof.snapshot)
            else:
                require(proof.snapshot is None)
        self._result_identity(event,original)
        require(self._db.execute("SELECT kind,ib_id,case_revision,status,event_id FROM c65_cases WHERE case_id=?",(case,)).fetchone() == row)
        require(self._db.execute("""UPDATE c65_cases SET case_revision=?,status=?,ib_id=?
            WHERE case_id=? AND case_revision=? AND status=?""",
            (revision,status,iid if iid is not None else original_id,case,row[2],row[3])).rowcount == 1)
        self._db.execute("INSERT INTO c65_results VALUES (?,?,?,?,?)",
                         (case,revision,event["event_id"],status,iid))
        self._ib_gate()
        return (fresh,)

    def _accept_snapshot(self, event, original, raw):
        require(type(raw) is bytes and 0 < len(raw) <= 1024*1024)
        snapshot = _load(raw)
        require(type(snapshot) is dict and snapshot.keys() == SNAPSHOT_FIELDS and _pack(snapshot) == raw
                and snapshot["snapshot_version"] == "1.0.0" and snapshot["result_event_id"] == event["event_id"]
                and snapshot["result_envelope_sha256"] == _digest(_pack(event))
                and snapshot["result_sequence"] == event["stream_sequence"]
                and snapshot["case_id"] == event["payload"]["case_id"])
        card = self._db.execute("SELECT card_id FROM c65_cases WHERE case_id=?",(snapshot["case_id"],)).fetchone()
        require(card == (uuid(snapshot["card_id"]),))
        generation, projection, revision = (_revision(snapshot[k]) for k in ("generation","projection_revision","card_revision"))
        handover = uuid(snapshot["handover_id"])
        freeze = self._db.execute("""SELECT generation,handover_id,card_revision,projection_revision,grant_event_id
            FROM d21_freezes WHERE card_id=?""",card).fetchone()
        require(freeze is not None and freeze[:4] == (generation,handover,revision,projection) and freeze[4] is not None)
        prior = self._db.execute("SELECT revision,envelope FROM d66_ib_snapshots WHERE card_id=?",card).fetchone()
        previous = prior[0] if prior else 0
        require(type(snapshot["previous_ib_revision"]) is int and snapshot["previous_ib_revision"] == previous
                and _revision(snapshot["ib_revision"]) == previous+1)
        material = self._db.execute("SELECT detail FROM c17_material WHERE card_id=? AND projection_revision=?",
                                    (card[0],projection)).fetchone()
        subject = dict(snapshot,card=_load(material[0])) if material else snapshot
        entries = self._validate_entries(subject,require_known_addresses=material is not None)
        kind, payload = original["event_type"], original["payload"]
        target = uuid(event["payload"].get("ib_id"))
        # A fresh synthetic catalogue starts empty. Every subsequent change
        # has an independently committed previous complete snapshot.
        before = {entry["ib_id"]:entry for entry in (_load(prior[1])["ib_entries"] if prior else [])}
        after = {entry["ib_id"]:entry for entry in entries}
        old, row = before.pop(target,None), after.pop(target,None)
        require(before == after)
        if kind == "ib.delete.request":
            require(old is not None and row is None and old["ib_revision"] == payload["expected_ib_revision"])
        else:
            require(row is not None)
            if kind == "ib.date.request":
                require(old is not None and old["ib_revision"] == payload["expected_ib_revision"]
                        and row == dict(old,ib_revision=old["ib_revision"]+1,ib_date=payload["new_date"]))
            elif kind == "ib.note.request":
                require(old is None and row["ib_revision"] == 1 and row.get("approved_note") == payload["note"]
                        and row["ib_date"] == payload["ib_date"])
            else:
                require(kind == "ib.address.report" and old is None and row["ib_revision"] == 1
                        and row.get("address_id") == payload["address_id"] and row["ib_date"] == payload["ib_date"])
        self._db.execute("""INSERT INTO d66_ib_snapshots VALUES(?,?,?,?) ON CONFLICT(card_id)
            DO UPDATE SET revision=excluded.revision,event_id=excluded.event_id,envelope=excluded.envelope""",
            (card[0],snapshot["ib_revision"],event["event_id"],raw))
