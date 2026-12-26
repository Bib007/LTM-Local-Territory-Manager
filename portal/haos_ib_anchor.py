"""Bind a normal fictional IB operation to the existing addressed-card proof.

The independent protected material may augment the test card, but it never
rewrites the previously committed four-event card prefix or uses a real PDF.
"""
from datetime import datetime, timezone
from hashlib import sha256
import re
from time import monotonic

from . import content_profile as p
from .access_policy import Session, day, require
from .card_assignments import DesktopEvidence, _pack
from .content_transport import ProtectedResult, VerifiedEnvelope
from .contract_version import V1
from .haos_deployment import BETA_ORIGIN, isolated_owned_login_image
from .haos_fictional_ib import ADDRESS_LABEL, IB_DATE

# Known fixture material; no arbitrary typed address or note enters these journals.
# Address identifiers are authoritative only in this reviewed private pilot.
from .fixtures import fixture_id

REPORT_ADDRESS = {"address_id":fixture_id("haos-ib-address",2),
                  "address_revision":1,"label":"Fiktiv Testvej 2"}
REPORT_NOTE = "Fiktiv note til test"
_MUTATION_KINDS = {"ib.date.requests":"date","ib.delete.requests":"delete",
                   "ib.address.reports":"address","ib.note.requests":"note"}
IB_MUTATIONS = frozenset(_MUTATION_KINDS)
IB_READS = frozenset(("ib.entries","ib.cases.mine","ib.cases"))
_OPS = IB_READS | IB_MUTATIONS
IB_CASE_KINDS = ("date","delete","address","note")
_BINDING = frozenset(("card_id","generation","loan_id","card_revision","projection_revision",
                      "loan_revision","cycle_revision","auth_revision"))
_FIELDS = {
    "date":{"entry_ref","new_date"}, "delete":{"entry_ref"},
    "address":{"address_id","address_revision","ib_date"}, "note":{"note","ib_date"},
}


def _verify_addition(kind, fields):
    day(fields["ib_date"])
    if kind == "address":
        require(type(fields["address_revision"]) is int and
                all(fields[k] == REPORT_ADDRESS[k] for k in ("address_id","address_revision")))
    else:
        require(kind == "note" and fields["note"] == REPORT_NOTE)


def exact_ib_request(raw, operation):
    require(operation in _OPS and type(raw) is bytes and 0 < len(raw) <= 4096)
    data = p.loads(raw)
    kind = _MUTATION_KINDS.get(operation)
    extra = _FIELDS[kind]|{"idempotency_key"} if kind else {"case_id"} if operation=="ib.cases" else set()
    require(type(data) is dict and data.keys() == _BINDING|extra and p.canonical(data) == raw)
    for field in ("card_id","loan_id"):
        p.uuid(data[field])
    require(all(type(data[key]) is int and 0 < data[key] < 2**53 for key in _BINDING-{"card_id","loan_id"}))
    if kind:
        p.uuid(data["idempotency_key"],random=True)
        if kind in ("date","delete"):
            require(type(data["entry_ref"]) is str and re.fullmatch(r"[0-9]{10}\.[0-9a-f]{64}",data["entry_ref"]))
            if kind == "date":
                require(day(data["new_date"]).isoformat() != IB_DATE)
        else:
            _verify_addition(kind,data)
    elif operation == "ib.cases":
        p.uuid(data["case_id"],random=True)
    return data


def reviewed_ib_anchor(reader, session, evidence, *, deadline):
    """Use current own active digital claim, not an anonymous card ID."""
    from .haos_reviewed_browser_read import _ReviewedBrowserRead

    require(type(reader) is _ReviewedBrowserRead and type(session) is Session and session.kind == "authenticated"
            and not isolated_owned_login_image() and type(evidence) is VerifiedEnvelope
            and evidence.contract_version == V1 and evidence.origin == BETA_ORIGIN
            and evidence.operation in _OPS and monotonic() < deadline)
    requested = exact_ib_request(evidence.body,evidence.operation)
    paired,live = reader._authorize_browser(session,evidence,operations=_OPS)
    first, names = reader._target, reader._front["base"]
    require(type(names["number"]) is str and re.fullmatch(r"TEST-[A-Z0-9-]{1,32}",names["number"])
            and names["name"].startswith("TEST-"))
    cutoff = min(live(),datetime.fromtimestamp(evidence.expires_at,timezone.utc))

    def verify():
        require(monotonic() < deadline and datetime.now(timezone.utc) < cutoff)
        current = reader._inbox.publisher_card_action("mine",connection=reader._connection,
            source=reader._source,session=paired,evidence=None,recheck=live)["assignments"]
        matched = [item for item in current if item.get("loan_type") == "digital"
                   and all((session.auth_revision if field == "auth_revision" else item.get(field))
                           == requested[field] for field in _BINDING)]
        require(len(matched) == 1 and matched[0]["auth_revision"] == paired.auth_revision)
        event, = [e for e in reader._source.snapshot["events"] if e["event_type"] == "card.projection.upsert"]
        raw = _pack(event)
        require(type(reader._source.verify_desktop(raw)) is DesktopEvidence
                and all(event["payload"].get(key) == getattr(first,key) for key in
                        ("card_id","generation","handover_id","card_revision","projection_revision"))
                and event["payload"]["card"]["base"] == names)
        return {"epoch_id":session.epoch_id,"account_id":session.account_id,"publisher_id":session.publisher_id,
                "card_id":first.card_id,"loan_id":requested["loan_id"],"generation":first.generation,
                "handover_id":first.handover_id,"projection_revision":first.projection_revision,
                "card_revision":first.card_revision,"auth_revision":session.auth_revision,
                "source_sha256":sha256(raw).hexdigest(),"card_number":names["number"]}

    anchor = verify()

    def check():
        require(verify() == anchor)
        return min(cutoff,live())

    return anchor,requested,check


def fixed_fictional_back(anchor, *, confirmed_date=IB_DATE):
    require(type(anchor) is dict and isinstance(anchor["card_number"],str)
            and re.fullmatch(r"TEST-[A-Z0-9-]{1,32}",anchor["card_number"]))
    return {"state":"ready","entries":[{"address":ADDRESS_LABEL,"date":day(confirmed_date).isoformat()}]}


def validate_ib_case(raw, anchor):
    """Exact protected date or delete case used only inside the private pilot."""
    require(type(raw) is bytes and 0 < len(raw) <= 4096)
    value = p.loads(raw)
    common = {"anchor","case_id","request_id","operation_id","payload_sha256"}
    require(type(value) is dict and p.canonical(value) == raw and value["anchor"] == anchor)
    kind = value.get("kind","date")
    extras = {"date":{"new_date"}, "delete":{"kind"},
              "address":_FIELDS["address"]|{"kind"}, "note":_FIELDS["note"]|{"kind"}}
    require(type(kind) is str and kind in extras and value.keys() == common|extras[kind])
    for field in ("case_id","request_id","operation_id"):
        p.uuid(value[field],random=True)
    require(value["case_id"] == value["request_id"] and type(value["payload_sha256"]) is str
            and re.fullmatch(r"[a-f0-9]{64}",value["payload_sha256"]))
    if kind == "date":
        require(day(value["new_date"]).isoformat() != IB_DATE)
    elif kind != "delete":
        _verify_addition(kind,value)
    return value


def confirmed_ib_projection(case,status):
    """The exact read model carried back by the authenticated Desktop."""
    kind = case.get("kind","date")
    if status != "approved" or kind not in ("address","note"):
        return None
    _verify_addition(kind,case)
    # This projection is read-only. The pilot has no general IB revision or
    # authority to edit an addition, or to identify it across loan generations.
    return {"address": REPORT_ADDRESS["label"] if kind == "address" else REPORT_NOTE,
            "date":case["ib_date"],"editable":False}


def ib_case_slot(anchor, kind="date"):
    require(kind in IB_CASE_KINDS)
    # Keep the existing date row identity for deployed fictional pilots.
    return sha256(p.canonical(anchor if kind == "date" else [kind,anchor])).hexdigest()


def browser_ib_status(case):
    if case.get("kind") == "address":
        return {"pending_admin":"pending_desktop","approved":"new_in_desktop"}.get(case["status"],case["status"])
    return case["status"]


def normal_ib_journal(scope, *, recheck, deadline):
    """Use only the current authenticated V1 scope and the already witnessed directory pair."""
    from dataclasses import replace
    from .haos_directory_portal import PortalDirectoryProjectionJournal, _read_witnessed_view
    from .haos_pair_setup import PORTAL
    from .haos_version_gate import HAOSVersionGate

    binding = replace(scope.binding,contract_version="2.0.0").checked()
    # Read only the metadata/digest of the already authenticated same-group
    # feed; publisher access never makes the group roster itself visible.
    _,desktop = _read_witnessed_view("group.status.project",scope.group_id,scope,
        recheck=recheck,deadline=deadline,_with_desktop=True)
    gate = HAOSVersionGate.load(PORTAL,role="portal",channel="directory")

    def current():
        require(recheck() == scope)
        return binding

    return PortalDirectoryProjectionJournal(gate=gate,binding=binding,read_desktop=lambda:desktop,
                                            authorize=current,deadline=deadline)


class HAOSFictionalIBRoutes:
    """Normal private pilot: read the back and request an exact date change or deletion."""

    def __init__(self,owner):
        from secrets import token_bytes
        from .haos_login import _VersionedLogin
        from .haos_publisher_proposals import _proposal_admission
        from .content_transport import Route

        require(type(owner) is _VersionedLogin and owner._directory_statistics is not None
                and owner._reviewed_card_lease is not None and not owner._fictional_session
                and not isolated_owned_login_image())
        self.owner,self._entry_key = owner,token_bytes(32)

        def preflight(session,evidence):
            anchor,fields,guard,journal,until = self._context(session,evidence)
            if "entry_ref" in fields:
                self._verify_reference(anchor,evidence,fields["entry_ref"])
            for field in ("new_date","ib_date"):
                if field in fields:
                    require(day(fields[field]) <= owner._checked_utc().date())
            journal.preflight_fictional_ib_admission(anchor,guard=guard,submission=encode_case(anchor,fields,evidence))
            return until

        def encode_case(anchor,fields,evidence):
            kind = _MUTATION_KINDS[evidence.operation]
            case = {"anchor":anchor,"case_id":evidence.request_id,"request_id":evidence.request_id,
                    "operation_id":evidence.operation_id,"payload_sha256":evidence.payload_sha256}
            if kind != "date":
                case["kind"] = kind
            case.update({k:fields[k] for k in _FIELDS[kind]-{"entry_ref"}})
            return p.canonical(case)

        def apply(session,evidence,check_committed):
            anchor,fields,guard,journal,until = self._context(session,evidence)
            if "entry_ref" in fields:
                self._verify_reference(anchor,evidence,fields["entry_ref"])
            raw = encode_case(anchor,fields,evidence)
            case_id = evidence.request_id

            def committed(value):
                return value == raw and check_committed(session,evidence) is True

            receipt = journal.fictional_ib_case(anchor,guard=guard,submission=raw,prove_commit=committed)
            require(receipt["case_id"] == case_id)

            def final():
                require(committed(raw) and guard() == anchor)
                return until

            return ProtectedResult({"accepted":True,"case_id":case_id,"case_revision":1},final)

        self.admissions = {op:_proposal_admission(owner,preflight=preflight,apply_committed=apply,
            operation=op,decode=lambda raw, op=op:exact_ib_request(raw,op)) for op in IB_MUTATIONS}
        self.routes = {operation:route for admission in self.admissions.values()
                       for operation,route in admission.routes().items()}

        def create_read(operation):
            def validate(raw):
                exact_ib_request(raw,operation)
                return True

            def read(policy,session,evidence):
                require(evidence.operation == operation)
                anchor,fields,guard,journal,until = self._context(session,evidence)
                def current():
                    return journal.fictional_ib_snapshot(anchor,guard=guard)
                snapshot = current()
                saved,deletion = (snapshot[k] for k in ("date","delete"))
                if operation == "ib.entries":
                    confirmed = saved["new_date"] if saved is not None and saved["status"] == "approved" else IB_DATE
                    response = fixed_fictional_back(anchor,confirmed_date=confirmed)
                    if deletion is not None and deletion["status"] == "approved":
                        response["entries"] = []
                    else:
                        response["entries"][0]["entry_ref"] = self._reference(anchor,evidence,int(owner._checked_utc().timestamp()))
                    for kind in ("address","note"):
                        case = snapshot[kind]
                        if case is not None:
                            row = confirmed_ib_projection(case,case["status"])
                            if row is not None:
                                response["entries"].append(row)
                elif operation == "ib.cases":
                    cases = [case for case in snapshot.values() if case is not None and case["case_id"]==fields["case_id"]]
                    require(len(cases)==1)
                    case, = cases
                    status = browser_ib_status(case)
                    response = {"case_id":case["case_id"],"case_revision":1 if case["status"]=="pending_admin" else 2}
                    if status == "pending_desktop":
                        response["pending_desktop"] = True
                    else:
                        response["status"] = status
                else:
                    from collections import Counter
                    counts = Counter(browser_ib_status(case) for case in snapshot.values() if case is not None)
                    response = {"statuses":[{"status":status,"count":count} for status,count in sorted(counts.items())]}

                def final():
                    require(guard() == anchor and current() == snapshot)
                    return until

                return ProtectedResult(response,final)

            return Route(validate,read,read)

        for operation in IB_READS:
            self.routes[operation] = create_read(operation)

    def _context(self,session,evidence):
        owner = self.owner
        require(owner._normal_fictional_ib is self and evidence.operation in self.routes)
        anchor,fields,check = reviewed_ib_anchor(owner._reviewed_card_reader,session,evidence,deadline=owner._deadline)
        scope = owner._require_live_scope()[0]
        until = check()

        def check_scope():
            require(owner._require_live_scope()[0] == scope and check() <= until)
            return scope

        journal = normal_ib_journal(scope,recheck=check_scope,deadline=owner._deadline)

        def guard():
            check_scope()
            return anchor

        return anchor,fields,guard,journal,until

    def _reference(self,anchor,evidence,stamp):
        import hmac

        raw = p.canonical(["normal-fictitious-ib/1",anchor,evidence.session_id,stamp])
        return f"{stamp}.{hmac.digest(self._entry_key,raw,'sha256').hex()}"

    def _verify_reference(self,anchor,evidence,value):
        import hmac

        stamp = int(value.split(".",1)[0])
        now = self.owner._checked_utc().timestamp()
        require(stamp <= now < stamp+120 and hmac.compare_digest(value,self._reference(anchor,evidence,stamp)))

    def execute(self,request,operation):
        require(self.owner._normal_fictional_ib is self and operation in self.admissions)
        return self.admissions[operation].execute(request)


def verify_active_portal_anchor(anchor, *, registry,binding,scope,card_marker,authorize):
    """Check the active exact C64 claim against the already compared card journal."""
    from .haos_card_journal import _open_portal_card_snapshot
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(authorize() == binding and scope.role == "publisher" and scope.enabled is True
            and (anchor["epoch_id"],anchor["account_id"],anchor["publisher_id"],anchor["auth_revision"])
                == (scope.epoch_id,scope.account_id,scope.publisher_id,scope.revision))
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        mark = current()
        require(_pointer("portal",mark) == card_marker._pair["portal"] and mark["state"]["watermark"] == 4)
        recipient = db.execute("""SELECT handover_id,card_revision,projection_revision,account_id,publisher_id,group_id,
                                   authorization_revision
                FROM c64_reservation_recipients WHERE card_id=? AND generation=?""",
                (anchor["card_id"],anchor["generation"])).fetchone()
        require(recipient is not None and recipient[:6] ==
                (anchor["handover_id"],anchor["card_revision"],anchor["projection_revision"],
                 anchor["account_id"],anchor["publisher_id"],scope.group_id))
        require(db.execute("""SELECT 1 FROM assignments WHERE loan_id=? AND card_id=? AND account_id=?
                AND publisher_id=? AND scope='digital_reservation' AND generation=? AND card_revision=?
                AND auth_revision=? AND closed_at IS NULL""",
                (anchor["loan_id"],anchor["card_id"],anchor["account_id"],anchor["publisher_id"],
                 anchor["generation"],anchor["card_revision"],recipient[6])).fetchone()==(1,))
        require(db.execute("SELECT envelope_sha256 FROM d21_inbox WHERE sequence=3").fetchone()
                == (anchor["source_sha256"],) and current() == mark)
    # The live pair lookup opens the same card slot. Recheck it only
    # after releasing the read snapshot; do not recurse into its lock.
    require(authorize() == binding)
    return True
