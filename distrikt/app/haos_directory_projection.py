"""Desktop-owned roster and whole-congregation projections for normal HAOS Beta."""
from datetime import datetime, timezone
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from portal.access_policy import GROUP_ROLES, day, require
from portal.content_profile import canonical
from portal.haos_directory_receipts import DesktopDirectoryReceipts, DirectoryIssuer
from portal.haos_pair_setup import DESKTOP

from haos_normal_desktop_issue import _fictional_source, _paper_fence
from haos_publisher_approvals import DesktopPublisherApprovals, PublisherAccess
from portal_statistics import select_reviewed_congregation_projection

_CPH = ZoneInfo("Europe/Copenhagen")


def _fictional_label(value, limit):
    require(type(value) is str and value.startswith("TEST-") and len(value)<=limit and value.isprintable())
    return value


def _roster(store, approvals, issuer, stamp, revision):
    """Use Desktop memberships and active physical loans, never Portal visibility."""
    with approvals._open() as db:
        actor = db.execute("SELECT local_id,group_name FROM people WHERE account_id=? AND group_id=?",
                           (issuer.account_id,issuer.group_id)).fetchone()
        require(actor is not None)
        group = _fictional_label(actor[1],160)
        ids = dict(db.execute("SELECT local_id,publisher_id FROM people WHERE group_id=?",(issuer.group_id,)))

    people = [person for person in store.all("publishers") if person.get("group") == group]
    namespace = UUID(issuer.group_id)
    members = {person["id"]:{"publisher_id":ids.get(person["id"]) or
                                         str(uuid5(namespace, "desktop-publisher:"+person["id"])),
                             "display_name":_fictional_label(person["name"],100),"physical_loans":[]}
               for person in people}
    require(len(members) == len(people) <= 150 and actor[0] in members and actor[0] in ids)
    outstanding,cycles = set(),[]
    date = stamp.astimezone(_CPH).date()
    for loan in store.all("loans"):
        member = members.get(loan.get("publisher_id"))
        if member is None or loan.get("returned"):
            continue
        card = store.require("cards",loan["card_id"])
        _fictional_label(card["name"],200)
        # Cards fenced out of paper circulation must not reappear mislabeled
        # as physical. Their status is a separate acknowledged card proof.
        if card.get("haos_portal_hold") is not None or _paper_fence(DESKTOP,card["id"]):
            continue
        when = day(loan["assigned"])
        require(when <= day(loan["cycle_start"]) <= date and card["id"] not in outstanding)
        outstanding.add(card["id"])
        card_id = str(uuid5(namespace, "desktop-paper-card:"+card["id"]))
        member["physical_loans"].append({
            "card_id":card_id,"card_number":str(card["number"]),
            "issued_date":when.isoformat(),"loan_type":"physical",
        })
        cycles.append({"card_id":card_id,"publisher_id":member["publisher_id"],
                       "issued_date":when.isoformat(),"cycle_start":day(loan["cycle_start"]).isoformat()})
    for member in members.values():
        member["physical_loans"].sort(key=lambda row:row["card_id"])
    value = {"projection_version":"1.0.0","group_id":issuer.group_id,"group_revision":revision,
             "as_of":date.isoformat(),"overdue_days":365,
             "members":sorted(members.values(),key=lambda row:row["publisher_id"]),
             "physical_cycles":sorted(cycles,key=lambda row:row["card_id"])}
    configured = store.require("settings","config").get("portal_group_overdue_months",{}).get(group,4)
    require(type(configured) is int and 1 <= configured <= 24)
    if configured != 4:
        # The witnessed envelope binds the rule and cycles to the same group revision.
        value.update(projection_version="1.1.0", overdue_policy={
            "rule":"calendar_months", "months":configured, "group_revision":revision})
        del value["overdue_days"]
    return value


def publish_normal_directory_views(store, approvals, receipts, *, kind, read_access, directory_revision,
                                   verify_disclosure=None):
    """Read the actual approved fictional profile and commit to the witnessed journal.

    Credential, role and membership come from the already authenticated
    Desktop approval adapter. A live role check is required through commit;
    nothing is accepted directly from an incoming Portal request.
    """
    require(_fictional_source(store, DESKTOP) and type(approvals) is DesktopPublisherApprovals
            and approvals.root == DESKTOP and type(receipts) is DesktopDirectoryReceipts
            and callable(read_access) and type(directory_revision) is int and directory_revision > 0)

    def read_current_issuer():
        access = read_access()
        require(type(access) is PublisherAccess and access.enabled and access.role in GROUP_ROLES)
        return DirectoryIssuer(access.account_id, access.revision, access.group_id,
                               directory_revision, access.role)

    with store.lock:
        current = read_current_issuer()
        before = store.revision
        stamp = datetime.now(timezone.utc)

        def project(revision):
            require(store.revision == before and read_current_issuer() == current)
            if kind == "group.status.project":
                return _roster(store,approvals,current,stamp,revision)
            require(kind == "congregation.statistics.project" and callable(verify_disclosure))
            rows,people=store.all("cards"),store.all("publishers")
            require(all(str(card.get("number","")).startswith("TEST-") for card in rows)
                    and all(type(person.get("name")) is str and person["name"].startswith(
                        ("TEST-","TEST ","Fiktiv ")) for person in people))
            known_cards = {card["id"] for card in rows}
            known_people = {person["id"] for person in people}
            require(all(loan.get("card_id") in known_cards and loan.get("publisher_id") in known_people
                        for loan in store.all("loans"))
                    and all(row.get("card_id") in known_cards for row in store.all("completions")))
            return select_reviewed_congregation_projection(store,statistics_revision=revision,
                as_of=stamp.astimezone(_CPH).date(),verify_disclosure=verify_disclosure)

        return receipts.publish_projection(kind,read_current_issuer=read_current_issuer,
                                           project=project,verify_disclosure=verify_disclosure)


def send_committed_directory_view(*, kind, read_access, deadline):
    """Send an already committed normal D66 view over the same private HAOS pair."""
    from time import monotonic

    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_card_startup import _DIRECTORY_DELIVER
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_directory_receipts import current_desktop_directory_pointer
    from portal.haos_directory_transport import send_directory_publication
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer
    from portal.peer_pairing import Binding
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_directory_marker

    require(kind in ("group.status.project","congregation.statistics.project")
            and callable(read_access) and monotonic() < deadline)
    original = read_access()
    require(type(original) is PublisherAccess and original.enabled is True and original.role in GROUP_ROLES)
    gate = HAOSVersionGate.load(DESKTOP,role="desktop",channel="directory")

    def exchange(link, *, peers, credential_id, witness_key, deadline):
        initial = peers.binding(credential_id)
        binding = Binding(*(getattr(initial,key) for key in Binding.__dataclass_fields__)).checked()
        local = DESKTOP/"directory-journal"
        observed = None

        def authorize():
            require(peers.authorize_transport(link,credential_id) == initial
                    and read_access() == original and monotonic() < deadline)
            return binding

        def compare():
            nonlocal observed
            observed = negotiate_congregation_directory_marker("desktop",link,authorize=authorize,
                deadline=deadline,local_pointer=lambda:current_desktop_directory_pointer(
                    local,binding,authorize=authorize))._pair
            return observed

        def capture():
            require(observed is not None and authorize() == binding)
            remote = VersionPointer("portal",**observed["portal"])
            journal = DesktopDirectoryReceipts(gate=gate,binding=binding,read_pair=lambda:remote,
                                              recheck=authorize,deadline=deadline)
            revision = journal.current_group_revision(original.group_id)
            scope = DirectoryIssuer(original.account_id,original.revision,original.group_id,revision,original.role)
            payload = journal.read_projection(kind,read_current_issuer=lambda:scope)
            desktop = VersionPointer("desktop",**current_desktop_directory_pointer(
                local,binding,authorize=authorize))
            require(desktop.request_value() == observed["desktop"])
            return desktop,kind,payload

        authorize()
        link.settimeout(deadline-monotonic())
        link.sendall(_DIRECTORY_DELIVER)
        _frame(link,b"S",36,deadline,original.account_id.encode("ascii"))
        require(_frame(link,b"Y",1,deadline) == b"1")
        return send_directory_publication(link,binding=binding,authorize=authorize,
                                          capture=capture,compare=compare,deadline=deadline)

    return _run_pending_exchange(exchange,deadline=deadline)


def publish_directory_view_from_desktop(store,accounts,token,*,publisher_id,kind,deadline,probe_lock):
    """Normal private Desktop operator action. No fixture state or implicit account."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_card_startup import _DIRECTORY_PUBLISH
    from portal.haos_directory_portal import approved_fictional_disclosure
    from portal.haos_directory_receipts import current_desktop_directory_pointer
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer
    from portal.peer_pairing import Binding
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_directory_marker

    from time import monotonic
    from haos_publisher_selection import verified_selection

    phase = "selection"

    try:
        require(kind in ("group.status.project","congregation.statistics.project")
                and _fictional_source(store,DESKTOP) and monotonic() < deadline)
        approvals = DesktopPublisherApprovals(DESKTOP)
        account_gate = HAOSVersionGate.load(DESKTOP,role="desktop")
        directory_gate = HAOSVersionGate.load(DESKTOP,role="desktop",channel="directory")
        # Read the account pointer before holding any unrelated local writer.
        with probe_lock:
            portal = read_verified_portal_pointer()
        require(type(portal) is VersionPointer and portal.role == "portal")
        rights = frozenset(("reports.view",)) if kind == "congregation.statistics.project" else frozenset()
        with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id},
                                extra_rights=rights) as selected:
            require(selected.portal_role in GROUP_ROLES)
            with approvals._open() as db:
                row = db.execute("SELECT account_id,group_name FROM people WHERE local_id=?",(publisher_id,)).fetchone()
                require(row is not None and row[1] == selected.group)
                account = row[0]

        def read_access():
            result = approvals.read_portal_access(store,account_id=account,gate=account_gate,read_portal=lambda:portal,
                                                  deadline=deadline)
            require(type(result) is PublisherAccess and result.enabled is True and result.role == selected.portal_role)
            return result

        def exchange(link, *, peers, credential_id, witness_key, deadline):
            nonlocal phase
            initial = peers.binding(credential_id)
            binding = Binding(*(getattr(initial,key) for key in Binding.__dataclass_fields__)).checked()
            local = DESKTOP/"directory-journal"

            def authorize():
                require(peers.authorize_transport(link,credential_id) == initial and monotonic() < deadline)
                return binding

            def compare():
                return negotiate_congregation_directory_marker("desktop",link,authorize=authorize,
                    deadline=deadline,local_pointer=lambda:current_desktop_directory_pointer(
                        local,binding,authorize=authorize))._pair

            authorize()
            link.settimeout(deadline-monotonic())
            link.sendall(_DIRECTORY_PUBLISH)
            _frame(link,b"S",36,deadline,account.encode("ascii"))
            require(_frame(link,b"Y",1,deadline) == b"1")
            phase = "initial-witness"
            before = compare()
            remote = VersionPointer("portal",**before["portal"])
            with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id},
                                    extra_rights=rights) as current:
                require(current == selected)
                journal = DesktopDirectoryReceipts(gate=directory_gate,binding=binding,read_pair=lambda:remote,
                                                  recheck=authorize,deadline=deadline)
                phase = "desktop-access"
                access = read_access()
                phase = "read-journal"
                revision = journal.current_group_revision(access.group_id)
                disclosure = (lambda payload:approved_fictional_disclosure(DESKTOP,binding,
                    canonical(payload))) if rights else None
                phase = "commit-projection"
                result = publish_normal_directory_views(store,approvals,journal,kind=kind,read_access=read_access,
                                                        directory_revision=max(1,revision),verify_disclosure=disclosure)
            phase = "publication-ack"
            _frame(link,b"W",1,deadline,b"1")
            after = compare()
            require(after["portal"] == before["portal"] and after["desktop"]["revision"] == before["desktop"]["revision"]+1
                    and _frame(link,b"A",1,deadline) == b"1" and authorize() == binding)
            return result

        result = _run_pending_exchange(exchange,deadline=deadline)
        phase = "deliver-projection"
        sent = send_committed_directory_view(kind=kind,read_access=read_access,deadline=deadline)
        require((sent["kind"],sent["revision"]) == (result["kind"],result["revision"]))
        return {"state":"delivered","kind":sent["kind"],"revision":sent["revision"]}

    except (OSError, ValueError, TypeError, RuntimeError):
        # Fixed unattended-service checkpoint; never log accounts or payloads.
        print(f"LTM-DIRECTORY-DESKTOP {phase}",flush=True)
        raise


def bind_normal_directory_publication(server, deployment_root):
    """Offer the local authenticated administrator action only in normal Beta."""
    from threading import Lock
    from time import monotonic

    from portal.beta_data_version import BetaDataVersion
    from portal.haos_deployment import isolated_owned_login_image

    if (deployment_root != DESKTOP or isolated_owned_login_image()
            or not _fictional_source(server.store,DESKTOP)):
        return
    active = Lock()

    def available():
        try:
            return ((deployment_root/"directory-journal"/"proposals.sqlite3").is_file()
                    and BetaDataVersion.from_haos_file(deployment_root,role="desktop",channel="directory") is not None)
        except (OSError,ValueError,TypeError):
            return False

    def publish(token, request):
        require(type(request) is dict and request.keys() == {"publisher_id","kind"} and available()
                and active.acquire(blocking=False))
        try:
            return publish_directory_view_from_desktop(server.store,server.accounts,token,
                publisher_id=request["publisher_id"],kind=request["kind"],deadline=monotonic()+15,
                probe_lock=server.portal_probe_lock)
        finally:
            active.release()

    def review(token,request):
        require(type(request) is dict and request.keys() in ({"publisher_id"},{"publisher_id","decision"})
                and available() and active.acquire(blocking=False))
        try:
            return review_normal_directory_proposal(server.store,server.accounts,token,
                publisher_id=request["publisher_id"],deadline=monotonic()+15,
                probe_lock=server.portal_probe_lock,decision=request.get("decision"))
        finally:
            active.release()

    def review_ib(token,request):
        require(type(request) is dict and request.keys() in ({"publisher_id"},{"publisher_id","decision"})
                and available() and active.acquire(blocking=False))
        try:
            return review_normal_fictional_ib(server.store,server.accounts,token,
                publisher_id=request["publisher_id"],deadline=monotonic()+15,
                probe_lock=server.portal_probe_lock,decision=request.get("decision"))
        finally:
            active.release()

    server.haos_directory_publish = publish
    server.haos_directory_review = review
    server.haos_fictional_ib_review = review_ib
    server.haos_directory_available = available


def review_normal_directory_proposal(store,accounts,token,*,publisher_id,deadline,probe_lock,decision=None):
    """Fetch or decide one proposal for a live fictional staff account."""
    from time import monotonic

    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_publisher_selection import verified_selection
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_card_startup import _DIRECTORY_PROPOSAL,_DIRECTORY_PUBLISH
    from portal.haos_directory_receipts import current_desktop_directory_pointer
    from portal.haos_directory_transport import desktop_proposal_poll
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate,VersionPointer
    from portal.peer_pairing import Binding
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_directory_marker

    require(_fictional_source(store,DESKTOP) and monotonic() < deadline)
    approvals = DesktopPublisherApprovals(DESKTOP)
    account_gate = HAOSVersionGate.load(DESKTOP,role="desktop")
    directory_gate = HAOSVersionGate.load(DESKTOP,role="desktop",channel="directory")
    with probe_lock:
        portal = read_verified_portal_pointer()
    require(type(portal) is VersionPointer and portal.role == "portal")
    with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id}) as member:
        require(member.portal_role in GROUP_ROLES)
        with approvals._open() as db:
            row = db.execute("SELECT account_id,group_name,group_id FROM people WHERE local_id=?",(publisher_id,)).fetchone()
            require(row is not None and row[1] == member.group)
            account,group = row[0],row[2]

    def access():
        current = approvals.read_portal_access(store,account_id=account,gate=account_gate,read_portal=lambda:portal,
                                              deadline=deadline)
        require(type(current) is PublisherAccess and current.enabled is True
                and (current.group_id,current.role) == (group,member.portal_role))
        return current

    initial_access = access()

    def transfer(*, transaction):
        def exchange(link, *, peers, credential_id, witness_key, deadline):
            initial = peers.binding(credential_id)
            binding = Binding(*(getattr(initial,key) for key in Binding.__dataclass_fields__)).checked()
            local=DESKTOP/"directory-journal"

            def authorize():
                require(peers.authorize_transport(link,credential_id) == initial and monotonic() < deadline)
                return binding

            def compare():
                return negotiate_congregation_directory_marker("desktop",link,authorize=authorize,
                    deadline=deadline,local_pointer=lambda:current_desktop_directory_pointer(
                        local,binding,authorize=authorize))._pair

            def open_journal(pointer):
                return DesktopDirectoryReceipts(gate=directory_gate,binding=binding,read_pair=lambda:pointer,
                                                recheck=authorize,deadline=deadline)

            authorize()
            link.settimeout(deadline-monotonic())
            link.sendall(_DIRECTORY_PUBLISH if transaction else _DIRECTORY_PROPOSAL)
            _frame(link,b"S",36,deadline,account.encode("ascii"))
            require(_frame(link,b"Y",1,deadline) == b"1")
            if transaction:
                before = compare()
                with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id}) as current:
                    require(current == member)
                    journal = open_journal(VersionPointer("portal",**before["portal"]))
                    result = journal.decide(store,accounts,token,proposal_id=decision["proposal_id"],
                        expected_digest=decision["digest"],outcome=decision["outcome"])
                _frame(link,b"W",1,deadline,b"1")
                after = compare()
                require(after["portal"] == before["portal"]
                        and after["desktop"]["revision"] == before["desktop"]["revision"]+1
                        and _frame(link,b"A",1,deadline) == b"1")
                return result

            # Both callbacks are scoped to one current receipt. Avoid
            # repeatedly hitting the account service for every TLS byte.
            with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id}) as current:
                require(current == member and access() == initial_access)
            # The first compare belongs to the receipt exchange. Derive the
            # local D66 revision once from exactly those witnessed pointers.
            observed = compare()
            journal = open_journal(VersionPointer("portal",**observed["portal"]))
            group_revision = journal.current_group_revision(group)
            issuer=DirectoryIssuer(account,initial_access.revision,group,group_revision,initial_access.role)
            primed = True

            def compare_with_initial():
                nonlocal primed
                if primed:
                    primed = False
                    return observed
                return compare()

            result = desktop_proposal_poll(link,compare=compare_with_initial,open_journal=open_journal,
                read_current_issuer=lambda:issuer,authorize=authorize,deadline=deadline)
            require(access() == initial_access)
            return result
        return _run_pending_exchange(exchange,deadline=deadline)

    if decision is not None:
        require(type(decision) is dict and decision.keys() == {"proposal_id","digest","outcome"})
        settled = transfer(transaction=True)
    else:
        settled = None
    reviewed = transfer(transaction=False)
    if settled is not None:
        require(reviewed is not None and (reviewed["proposal_id"],reviewed["status"]) ==
                (settled["proposal_id"],settled["status"]))
    return {"proposal":reviewed}


def review_normal_fictional_ib(store,accounts,token,*,publisher_id,deadline,probe_lock,decision=None):
    """The normal local admin retrieves or decides the exact fictional case."""
    from hashlib import sha256
    import json
    from time import monotonic

    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from haos_publisher_selection import verified_selection
    from portal.card_assignments import _pack
    from portal.haos_card_startup import _DIRECTORY_IB
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_directory_receipts import current_desktop_directory_pointer
    from portal.haos_directory_transport import desktop_ib_poll
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate,VersionPointer
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_directory_marker

    require(_fictional_source(store,DESKTOP) and monotonic() < deadline)
    approvals=DesktopPublisherApprovals(DESKTOP)
    account_gate=HAOSVersionGate.load(DESKTOP,role="desktop")
    directory_gate=HAOSVersionGate.load(DESKTOP,role="desktop",channel="directory")
    with probe_lock:
        portal=read_verified_portal_pointer()
    require(type(portal) is VersionPointer and portal.role == "portal")
    with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id}) as member:
        require(member.portal_role == "publisher")
        with approvals._open() as db:
            row=db.execute("SELECT account_id,publisher_id,group_id,group_name FROM people WHERE local_id=?",
                           (publisher_id,)).fetchone()
            require(row is not None and row[3] == member.group)
            account,holder,group,_=row

    def current_access():
        observed=approvals.read_portal_access(store,account_id=account,gate=account_gate,read_portal=lambda:portal,
                                              deadline=deadline)
        require(type(observed) is PublisherAccess and observed.enabled is True
                and (observed.account_id,observed.publisher_id,observed.group_id,observed.role)
                    == (account,holder,group,"publisher"))
        return observed

    original=current_access()

    def exchange(link, *, peers,credential_id,witness_key,deadline):
        initial=peers.binding(credential_id)
        require(peers.authorize_transport(link,credential_id)==initial and monotonic()<deadline)
        link.settimeout(deadline-monotonic())
        link.sendall(_DIRECTORY_IB)
        _frame(link,b"S",36,deadline,account.encode("ascii"))
        require(_frame(link,b"Y",1,deadline) == b"1")
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as cards:
            _,_,_,authorize,_,card_marker=cards._haos_card_exchange
            binding=authorize()
            local=DESKTOP/"directory-journal"
            observed_pair=None

            def compare():
                nonlocal observed_pair
                observed_pair=negotiate_congregation_directory_marker("desktop",link,authorize=authorize,
                    deadline=deadline,local_pointer=lambda:current_desktop_directory_pointer(
                        local,binding,authorize=authorize))._pair
                return observed_pair

            def open_journal(pointer):
                return DesktopDirectoryReceipts(gate=directory_gate,binding=binding,read_pair=lambda:pointer,
                                                recheck=authorize,deadline=deadline)

            def verify_anchor(anchor):
                require(authorize()==binding and anchor["epoch_id"]==binding.epoch_id
                        and (anchor["account_id"],anchor["publisher_id"],anchor["auth_revision"])
                            ==(account,holder,original.revision))
                state=cards._desktop_outbox.verify()
                require(state["guard_revision"]==card_marker._pair["desktop"]["revision"] and state["stream_sequence"]==4)
                row=cards.db.execute("SELECT body FROM main.d20_events WHERE sequence=3").fetchone()
                require(row is not None)
                event=json.loads(row[0])
                payload=event["payload"]
                require(event["event_type"]=="card.projection.upsert"
                        and sha256(_pack(event)).hexdigest()==anchor["source_sha256"]
                        and all(payload[k]==anchor[k] for k in ("card_id","generation","handover_id",
                                                                "card_revision","projection_revision"))
                        and payload["card"]["base"]["number"]==anchor["card_number"])
                return True

            def review_group(value):
                require(observed_pair is not None)
                journal=open_journal(VersionPointer("portal",**observed_pair["portal"]))
                return journal.verify_group_digest(group,value)

            with verified_selection(store,accounts,token,approvals.settings,{"publisher_id":publisher_id}) as current:
                require(current==member)
            with accounts.authorized_session(token) as admin:
                require(not admin["desk_only"] and {"roles.manage","users.manage"} <= admin["permissions"])
                if decision is not None:
                    require(type(decision) is dict and decision.keys()=={"case_id","digest","status"})
                result=desktop_ib_poll(link,compare=compare,open_journal=open_journal,
                    verify_active_anchor=verify_anchor,review_group=review_group,authorize=authorize,deadline=deadline,
                    decision={**decision,"actor":admin["id"]} if decision is not None else None)
            return result
    result=_run_pending_exchange(exchange,deadline=deadline)
    require(current_access()==original)
    return {"case":result}
