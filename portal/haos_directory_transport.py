"""Private normal HAOS D66 projection delivery; one bounded, versioned transaction."""
from hashlib import sha256
from time import monotonic

from . import content_profile as p
from .access_policy import require
from .beta_data_version import _pointer
from .haos_card_delivery_transport import _frame
from .haos_directory_portal import PortalDirectoryProjectionJournal
from .haos_version_gate import VersionPointer
from .peer_pairing import Binding
from .contract_version import V2

_KINDS = frozenset(("group.status.project","congregation.statistics.project"))


def _send(link, tag, body, deadline):
    _frame(link,tag,p.LIMIT,deadline,p.canonical(body))


def _read(link, tag, deadline):
    raw = _frame(link,tag,p.LIMIT,deadline)
    value = p.loads(raw)
    require(type(value) is dict and p.canonical(value) == raw)
    return value


def _position(pair):
    require(type(pair) is dict and pair.keys() == {"desktop","portal"}
            and all(_pointer(value) for value in pair.values()))
    return dict((key,VersionPointer(key,**value)) for key,value in pair.items())


def send_directory_publication(link, *, binding, authorize, capture, compare, deadline):
    """Send only a currently committed Desktop view; no browser can supply it.

    capture returns the exact current Desktop version and projection under
    the owner's directory guard. compare uses the authenticated directory
    version frame, never the existing card marker.
    """
    require(type(binding) is Binding and binding.checked().contract_version == V2
            and all(callable(fn) for fn in (authorize,capture,compare)) and monotonic() < deadline)
    before = _position(compare())
    desktop,kind,payload = capture()
    require(desktop == before["desktop"] and kind in _KINDS and type(payload) is dict
            and authorize() == binding and monotonic() < deadline)
    raw = p.canonical(payload)
    revision = payload["group_revision" if kind == "group.status.project" else "statistics_revision"]
    require(type(revision) is int and revision > 0 and len(raw) <= p.PAYLOAD_LIMIT)
    _send(link,b"D",{"kind":kind,"payload":payload,"desktop":desktop.request_value()},deadline)
    response = _read(link,b"K",deadline)
    require(response == {"kind":kind,"revision":revision,"digest":sha256(raw).hexdigest()})
    after = _position(compare())
    require(after["desktop"] == before["desktop"]
            and after["portal"].revision in (before["portal"].revision,before["portal"].revision+1)
            and (after["portal"].revision != before["portal"].revision or after["portal"] == before["portal"])
            and capture() == (desktop,kind,payload) and authorize() == binding and monotonic() < deadline)
    return response


def receive_directory_publication(link, *, binding, authorize, open_journal, compare,
                                  read_current_scope, verify_disclosure, deadline):
    """Accept on the already authorized Desktop-only link, never on a browser endpoint."""
    require(type(binding) is Binding and binding.checked().contract_version == V2
            and all(callable(fn) for fn in (authorize,open_journal,compare,read_current_scope))
            and monotonic() < deadline)
    before = _position(compare())
    message = _read(link,b"D",deadline)
    require(message.keys() == {"kind","payload","desktop"} and message["kind"] in _KINDS
            and type(message["payload"]) is dict and message["desktop"] == before["desktop"].request_value())
    require(authorize() == binding)
    original_scope = read_current_scope()
    raw = p.canonical(message["payload"])
    journal = open_journal(before["desktop"])
    require(type(journal) is PortalDirectoryProjectionJournal and journal._binding == binding)

    def verify_current(kind,key,revision,candidate,desktop):
        # The authenticated Desktop emitted this exact message only after
        # comparing its committed directory state. Its own guard compares it
        # again before the sender publishes the result.
        return (monotonic() < deadline and authorize() == binding and read_current_scope() == original_scope
                and desktop == before["desktop"] and kind == message["kind"] and candidate == raw
                and revision == message["payload"][
                    "group_revision" if kind == "group.status.project" else "statistics_revision"]
                and key == (original_scope.group_id if kind == "group.status.project" else ""))

    receipt = journal.import_view(message["kind"],raw,read_current_scope=read_current_scope,
                                  verify_desktop_record=verify_current,verify_disclosure=verify_disclosure)
    require(read_current_scope() == original_scope and authorize() == binding)
    _send(link,b"K",receipt,deadline)
    after = _position(compare())
    require(after["desktop"] == before["desktop"]
            and after["portal"].revision in (before["portal"].revision,before["portal"].revision+1)
            and (after["portal"].revision != before["portal"].revision or after["portal"] == before["portal"])
            and read_current_scope() == original_scope and authorize() == binding and monotonic() < deadline)
    return receipt


def portal_proposal_poll(link, *, compare, open_journal, read_current_scope, authorize, deadline):
    """Offer one committed proposal to the paired Desktop; import its exact receipt."""
    before = _position(compare())
    journal = open_journal(before["desktop"])
    scope = read_current_scope()
    require(type(journal) is PortalDirectoryProjectionJournal and authorize() == journal._binding)
    offered = journal.export_for_desktop(read_current_scope=read_current_scope)
    if offered is None:
        _send(link,b"Q",{"proposal":None},deadline)
        return None
    raw,group_sha = offered
    _send(link,b"Q",{"proposal":p.loads(raw),"group_sha256":group_sha},deadline)
    reply = _read(link,b"R",deadline)
    require(reply.keys() == {"receipt","group_sha256","proposal_sha256"}
            and reply["group_sha256"] == group_sha and reply["proposal_sha256"] == sha256(raw).hexdigest())
    middle = _position(compare())
    require(middle["portal"] == before["portal"]
            and middle["desktop"].revision in (before["desktop"].revision,before["desktop"].revision+1)
            and (middle["desktop"].revision != before["desktop"].revision or middle["desktop"] == before["desktop"])
            and read_current_scope() == scope and authorize() == journal._binding)
    result = open_journal(middle["desktop"]).adopt_desktop_receipt(
        raw,reply["receipt"],reviewed_group_sha256=group_sha,read_current_scope=read_current_scope)
    # Portal may spend time durably adopting the receipt. Start the
    # final short marker window only after this side has finished.
    require(read_current_scope() == scope and authorize() == journal._binding)
    _frame(link,b"Y",1,deadline,b"1")
    complete = _position(compare())
    require(complete["desktop"] == middle["desktop"]
            and complete["portal"].revision in (middle["portal"].revision,middle["portal"].revision+1)
            and (complete["portal"].revision != middle["portal"].revision or complete["portal"] == middle["portal"])
            and read_current_scope() == scope and authorize() == journal._binding)
    _send(link,b"A",result,deadline)
    return result


def desktop_proposal_poll(link, *, compare, open_journal, read_current_issuer, authorize, deadline):
    """Receive one Portal item and only acknowledge after verified durable storage."""
    from .haos_directory_receipts import DesktopDirectoryReceipts,_proposal

    before = _position(compare())
    journal = open_journal(before["portal"])
    require(type(journal) is DesktopDirectoryReceipts and authorize() == journal._binding)
    offered = _read(link,b"Q",deadline)
    if offered == {"proposal":None}:
        return None
    require(offered.keys() == {"proposal","group_sha256"} and type(offered["proposal"]) is dict)
    raw = p.canonical(offered["proposal"])
    issuer = read_current_issuer()
    proposal = _proposal(raw,journal._binding,issuer)
    group = journal.read_projection("group.status.project",read_current_issuer=read_current_issuer)
    group_sha = sha256(p.canonical(group)).hexdigest()
    require(group_sha == offered["group_sha256"])
    receipt = journal.receive(raw,read_current_issuer=read_current_issuer)
    require(read_current_issuer() == issuer and authorize() == journal._binding)
    _send(link,b"R",{"receipt":receipt,"group_sha256":group_sha,
                      "proposal_sha256":sha256(raw).hexdigest()},deadline)
    middle = _position(compare())
    require(_frame(link,b"Y",1,deadline) == b"1" and authorize() == journal._binding)
    after = _position(compare())
    require(after["desktop"] == middle["desktop"] and read_current_issuer() == issuer
            and authorize() == journal._binding)
    done = _read(link,b"A",deadline)
    require(done == {"proposal_id":proposal["proposal_id"],"status":receipt["status"]})
    return {**done,"digest":sha256(raw).hexdigest(),
            "name":proposal["name"],"reason":proposal["reason"]}


def portal_ib_poll(link, *, compare, open_journal, read_current_scope, verify_active_anchor, authorize, deadline):
    """Send only an active fictional IB case; record the exact witnessed result."""
    before = _position(compare())
    journal = open_journal(before["desktop"])
    scope = read_current_scope()
    require(type(journal) is PortalDirectoryProjectionJournal and authorize() == journal._binding)
    offered = journal.export_fictional_ib_case(scope,verify_active_anchor=verify_active_anchor)
    if offered is None:
        _send(link,b"Q",{"case":None},deadline)
        return None
    raw,group_sha = offered
    _send(link,b"Q",{"case":p.loads(raw),"group_sha256":group_sha},deadline)
    reply = _read(link,b"R",deadline)
    require(reply.keys() == {"receipt","group_sha256"} and reply["group_sha256"] == group_sha)
    middle = _position(compare())
    require(middle["portal"] == before["portal"]
            and middle["desktop"].revision in (before["desktop"].revision,before["desktop"].revision+1)
            and (middle["desktop"].revision != before["desktop"].revision or middle["desktop"] == before["desktop"])
            and read_current_scope() == scope and authorize() == journal._binding)
    result = open_journal(middle["desktop"]).adopt_fictional_ib_result(raw,reply["receipt"],scope,
        reviewed_group_sha256=group_sha,verify_active_anchor=verify_active_anchor)
    # Portal may spend time durably adopting the receipt. Start the
    # final short marker window only after this side has finished.
    require(read_current_scope() == scope and authorize() == journal._binding)
    _frame(link,b"Y",1,deadline,b"1")
    complete = _position(compare())
    require(complete["desktop"] == middle["desktop"]
            and complete["portal"].revision in (middle["portal"].revision,middle["portal"].revision+1)
            and read_current_scope() == scope and authorize() == journal._binding)
    _send(link,b"A",result,deadline)
    return result


def desktop_ib_poll(link, *, compare, open_journal, verify_active_anchor, review_group, authorize, deadline,
                    decision=None):
    """Store or decide that exact case on Desktop before sending the receipt."""
    from .haos_directory_receipts import DesktopDirectoryReceipts

    before = _position(compare())
    journal = open_journal(before["portal"])
    require(type(journal) is DesktopDirectoryReceipts and authorize() == journal._binding)
    offered = _read(link,b"Q",deadline)
    if offered == {"case":None}:
        require(decision is None)
        return None
    require(offered.keys() == {"case","group_sha256"} and type(offered["case"]) is dict)
    raw = p.canonical(offered["case"])
    require(review_group(offered["group_sha256"]) is True)
    receipt = journal.receive_fictional_ib(raw,verify_active_anchor=verify_active_anchor,decision=decision)
    _send(link,b"R",{"receipt":receipt,"group_sha256":offered["group_sha256"]},deadline)
    middle = _position(compare())
    require(_frame(link,b"Y",1,deadline) == b"1" and authorize() == journal._binding)
    after = _position(compare())
    require(after["desktop"] == middle["desktop"] and authorize() == journal._binding)
    done = _read(link,b"A",deadline)
    require(done == {"case_id":receipt["case_id"],"status":receipt["status"]})
    case=offered["case"]
    kind=case.get("kind","date")
    if kind == "date":
        detail = {"new_date":case["new_date"]}
    elif kind == "delete":
        detail = {"kind":"delete"}
    else:
        from .haos_ib_anchor import REPORT_ADDRESS
        detail = {"kind":kind,"ib_date":case["ib_date"],
                  "label":REPORT_ADDRESS["label"] if kind == "address" else case["note"]}
    return {**done,**detail,"digest":receipt["digest"],"card_number":offered["case"]["anchor"]["card_number"]}
