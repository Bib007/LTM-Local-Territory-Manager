"""One fictional Desktop card, moved out of paper before using Portal."""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
from time import monotonic
from uuid import uuid4

from desktop_outbox import require
from geography import valid_polygon
from haos_card_offer import CardOfferCandidate, _eligible_card


@dataclass(frozen=True)
class _HeldFictionalCard:
    card: dict
    handoff_id: str
    recheck: object


def _write_card_sidecar(root, name, payload):
    """The same owned, append-once policy used by the independent paper fence."""
    from desktop_outbox import canonical
    from portal.storage import _private, _safe_ancestors
    import os

    _safe_ancestors(root)
    _private(root,directory=True)
    fd = os.open(root/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as target:
        target.write(canonical(payload))
        target.flush()
        os.fsync(target.fileno())
    fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _persist_paper_fence(root, card_id, handoff_id):
    """Keep the one-card fence outside the profile that Beta backup restores."""
    _write_card_sidecar(root,"paper-handoff.json",{"card_id":card_id,"handoff_id":handoff_id})


def _read_card_sidecar(root, name, keys, *, limit=1024):
    from desktop_outbox import canonical, checked_uuid
    from portal.storage import _private, _safe_ancestors
    import os

    path = root/name
    _safe_ancestors(root)
    if not os.path.lexists(path):
        return None
    _private(path)
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as source:
        raw = source.read(limit+1)
    require(0 < len(raw) <= limit)
    parsed = json.loads(raw)
    require(type(parsed) is dict and parsed.keys()==keys and canonical(parsed)==raw
            and type(parsed["card_id"]) is str and 0 < len(parsed["card_id"]) <= 64
            and checked_uuid(parsed["handoff_id"])==parsed["handoff_id"])
    return parsed


_PAPER_HOLDS_V1 = "paper-holds-v1"


def _card_hold_name(card_id):
    from hashlib import sha256

    require(type(card_id) is str and 0 < len(card_id) <= 64)
    return sha256(card_id.encode("utf-8")).hexdigest()+".json"


def _paper_fence(root, card_id):
    import os
    from portal.haos_card_provision import CATALOG_PAUSE_FILE
    from portal.storage import _private, _safe_ancestors

    # No normal paper operation may continue through a half-cutover, even
    # when it concerns a card that was not held before the paired transition.
    require(not os.path.lexists(root/"card-journal"/CATALOG_PAUSE_FILE))
    keys = {"card_id","handoff_id"}
    legacy = _read_card_sidecar(root,"paper-handoff.json",keys)
    if legacy is not None and legacy["card_id"] == card_id:
        # Even unreadable new metadata must not release the older paper hold.
        return True
    folder = root/_PAPER_HOLDS_V1
    if not os.path.lexists(folder):
        return False
    _safe_ancestors(folder)
    _private(folder,directory=True)
    parsed = _read_card_sidecar(folder,_card_hold_name(card_id),keys)
    require(parsed is None or parsed["card_id"] == card_id)
    return parsed is not None


def _mirror_legacy_paper_fence(root, *, opt_in):
    """Add only the existing hold; never move, overwrite or release the legacy file.

    This migration is not called by current startup or card-issue routes.
    Older binaries continue to enforce the exact legacy file. It is not
    authorization to create a second hold or to roll back a multi-card pair.
    """
    import os
    from portal.storage import _private, _safe_ancestors

    require(type(opt_in) is str and opt_in == _PAPER_HOLDS_V1)
    _safe_ancestors(root)
    _private(root,directory=True)
    keys = {"card_id","handoff_id"}
    legacy = _read_card_sidecar(root,"paper-handoff.json",keys)
    require(legacy is not None)
    folder = root/_PAPER_HOLDS_V1
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        pass
    _safe_ancestors(folder)
    _private(folder,directory=True)
    name = _card_hold_name(legacy["card_id"])
    # Another per-card hold may belong to a newer version; never infer or import it.
    require(all(path.name == name for path in folder.iterdir()))
    try:
        _write_card_sidecar(folder,name,legacy)
    except FileExistsError:
        pass
    require(_read_card_sidecar(folder,name,keys)==legacy
            and _read_card_sidecar(root,"paper-handoff.json",keys)==legacy)
    fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return legacy["card_id"]


def _remember_confirmed_publication(root, card_id, *, group):
    """Record the UI receipt after the transport has durably checked its ack.

    This sidecar is display evidence only. Its absence, corruption or loss
    never affects (or releases) the independently committed paper fence.
    """
    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    require(fence is not None and fence["card_id"] == card_id and type(group) is bool)
    _write_card_sidecar(root,"portal-card-publication.json",
                        dict(fence,audience="group" if group else "personal"))


def _portal_publication_state(root):
    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    if fence is None:
        return None
    try:
        receipt = _read_card_sidecar(root,"portal-card-publication.json",{"card_id","handoff_id","audience"})
    except (OSError,ValueError,TypeError,RuntimeError):
        receipt = None
    audience = (receipt and receipt["card_id"] == fence["card_id"]
                and receipt["handoff_id"] == fence["handoff_id"] and receipt.get("audience"))
    return fence["card_id"], audience if audience in ("group","personal") else "unconfirmed"


def _record_adopted_card_progress(store, root):
    """Project a verified receipt to the normal Desktop card view, never paper ownership."""
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT

    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    if fence is None:
        return
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        rows = outbox.db.execute("""SELECT i.sequence,i.envelope,i.local_loan_id
            FROM main.d23_inbox i JOIN main.d20_cards c
              ON c.card_id=json_extract(i.envelope,'$.payload.card_id')
            WHERE c.local_id=? AND json_extract(i.envelope,'$.event_type') IN ('digital.retain','digital.return')
            ORDER BY i.sequence DESC LIMIT 1""",(fence["card_id"],)).fetchall()
        if not rows:
            return
        sequence,raw,loan_id = rows[0]
        require(2 <= sequence <= NORMAL_CARD_HISTORY_LIMIT)
        event = json.loads(raw)
        retained = event["event_type"] == "digital.retain"
        loan = store.require("loans",loan_id)
        require(loan["card_id"] == fence["card_id"] and bool(loan["returned"]) != retained
                and outbox.verify() == current)
        previous_completed = store.require("cards",fence["card_id"]).get("last_completed")
        date = loan["cycle_start"] if retained else loan["returned"]
        from datetime import date as calendar_day
        require(calendar_day.fromisoformat(date).isoformat() == date)
        require(not previous_completed or calendar_day.fromisoformat(previous_completed).isoformat()==previous_completed)
        status = dict(fence,sequence=sequence,state="retained" if retained else "returned",
                      date=date,completed=previous_completed or None)
        try:
            _write_card_sidecar(root,f"portal-card-progress-{sequence}.json",status)
        except FileExistsError:
            require(_read_card_sidecar(root,f"portal-card-progress-{sequence}.json",set(status))==status)
        # Report data is another minimized read model, not an ordinary loan
        # in the paper workspace. Include only completions from exact adopted receipts.
        completions = outbox.db.execute("""SELECT c.local_id FROM main.d23_inbox i
            LEFT JOIN main.d20_objects c ON c.module='completions' AND c.object_id=i.completion_id
            WHERE i.local_loan_id=? AND i.completion_id IS NOT NULL AND i.sequence<=?
            AND json_extract(i.envelope,'$.event_type') IN ('digital.retain','digital.return')
            ORDER BY i.sequence""",(loan_id,sequence)).fetchall()
        require(all(ident for (ident,) in completions))
        allowed_loan = ("id","card_id","publisher_id","assigned","cycle_start","returned","return_completion_id")
        allowed_completion = ("id","card_id","loan_id","date","assigned","previous_completed")
        report = dict(fence,sequence=sequence,loan={k:loan[k] for k in allowed_loan if k in loan},
                      completions=[{k:entry[k] for k in allowed_completion if k in entry}
                                   for (ident,) in completions
                                   for entry in [store.require("completions",ident)]])
        require(outbox.verify() == current)
        file = f"portal-card-report-{sequence}.json"
        try:
            _write_card_sidecar(root,file,report)
        except FileExistsError:
            require(_read_card_sidecar(root,file,set(report),limit=32768)==report)


def _portal_progress_state(root, card_id):
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT
    from datetime import date

    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    if fence is None or fence["card_id"] != card_id:
        return None
    keys = {"card_id","handoff_id","sequence","state","date","completed"}
    for sequence in range(NORMAL_CARD_HISTORY_LIMIT,1,-1):
        progress = _read_card_sidecar(root,f"portal-card-progress-{sequence}.json",keys)
        if progress is None:
            continue
        required_date = progress["date"]
        completed = progress["completed"]
        require(progress["card_id"] == card_id and progress["handoff_id"] == fence["handoff_id"]
                and progress["sequence"] == sequence and progress["state"] in ("retained","returned")
                and date.fromisoformat(required_date).isoformat() == required_date
                and (completed is None or date.fromisoformat(completed).isoformat() == completed))
        return {key:progress[key] for key in ("state","date","completed")}
    return None


def _portal_report_state(root, state):
    """Overlay only a confirmed historical read model for authorized S-13 views."""
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT
    from datetime import date

    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    result = {"loans":[],"completions":[]}
    if not fence or not any(c["id"] == fence["card_id"] for c in state["cards"] + state.get("archived_cards",[])):
        return result

    def valid_day(value):
        return type(value) is str and date.fromisoformat(value).isoformat() == value

    for sequence in range(NORMAL_CARD_HISTORY_LIMIT, 1, -1):
        report = _read_card_sidecar(root,f"portal-card-report-{sequence}.json",
            {"card_id","handoff_id","sequence","loan","completions"},limit=32768)
        if report is None:
            continue
        loan, completions = report["loan"], report["completions"]
        require(report["sequence"] == sequence and
                (report["card_id"],report["handoff_id"]) == (fence["card_id"],fence["handoff_id"])
                and type(loan) is dict and loan.get("card_id") == fence["card_id"]
                and type(completions) is list and len(completions) <= sequence
                and all(valid_day(loan[k]) for k in ("assigned","cycle_start"))
                and (not loan.get("returned") or valid_day(loan["returned"])))
        # Do not export old credentials, names, notes or identifiable records
        # for a user absent from the entitled local view.
        if (not any(p["id"] == loan.get("publisher_id") for p in state["publishers"])
                or any(row["id"] == loan["id"] or (row["card_id"] == loan["card_id"] and not row.get("returned"))
                       for row in state["loans"])):
            return result
        ids = {e["id"] for e in state["completions"]}
        for entry in completions:
            require(type(entry) is dict and entry.get("card_id") == loan["card_id"]
                    and entry.get("loan_id") == loan["id"] and entry.get("id") not in ids
                    and valid_day(entry["date"])
                    and all(not entry.get(k) or valid_day(entry[k]) for k in ("assigned","previous_completed")))
            ids.add(entry["id"])
        return {"loans":[loan],"completions":completions}
    return result


def portal_report_rows(store, state):
    read = getattr(store,"_haos_portal_report_state",None)
    if callable(read):
        try:
            return read(state)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,PermissionError):
            pass
    return {"loans":[],"completions":[]}


def _snapshot(store, card_id):
    require(store.db.in_transaction and store._desktop_outbox is None)
    card = store.require("cards",card_id)
    _eligible_card(store,card_id)
    require(card.get("haos_portal_hold") is None)
    require(store.db.execute("""SELECT 1 FROM ib.records WHERE deleted_at IS NULL
        AND json_extract(payload,'$.card_id')=? LIMIT 1""",(card_id,)).fetchone() is None)
    polygon = card.get("geo_polygon")
    require(type(polygon) is list)
    if polygon and polygon[0] == polygon[-1]:
        polygon = polygon[:-1]
    outline = valid_polygon(polygon,limit=5000)
    return card, {"id":card_id,"name":card.get("name") or "","number":card["number"],
                  "geo_polygon":outline,"last_completed":card.get("last_completed") or None,
                  "in_folder":False,"archived":False,"planned":False}



def _hold_paper_source(store, root, card_id, *, handoff_id, expires):
    """Fence the source before committing the change to its restorable profile."""
    with store.transaction():
        original,reviewed = _snapshot(store,card_id)
        require(datetime.now(timezone.utc) < expires)
        store.put("cards",dict(original,haos_portal_hold=handoff_id))
        # Commit the independent fence before SQLite lets another operator
        # acquire the write lock. If the profile commit is interrupted, the
        # surviving fence deliberately keeps paper closed, never the reverse.
        _persist_paper_fence(root,card_id,handoff_id)
    return reviewed


def _fictional_source(store, deployment):
    volume = deployment.parent
    # The normal launcher marks the migrated shadow only after checking the
    # explicit same-app operator import and its protected backup proof.
    return (store.root == volume/"ltm-2.0-beta-fictional"/"workspace"
            or (getattr(store,"_haos_approved_existing_profile",False) is True
                and store.root in (volume/"distrikt-beta", volume/"ltm-operator-beta10"/"workspace")))

def freeze_fictional_desktop_card(card_store, store, accounts, journal, token, *, publisher_id,
                                  expected, paper_removed, gate, portal_pointer, deadline, shared_group=None):
    """Fence original paper record, then stage the same minimized card.

    A cross-store interruption leaves the original unavailable to paper;
    never automatically unlock when the outcome is uncertain.
    """
    from desktop_directory import read_delivered_account_scope
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_pair_setup import DESKTOP

    require(_fictional_source(store,DESKTOP)
            and store._desktop_outbox is None and card_store.root == DESKTOP/"card-journal"/"workspace"
            and getattr(card_store,"_haos_card_exchange",None) is not None
            and type(journal) is DesktopPublisherApprovals and journal.root == DESKTOP
            and type(expected) is CardOfferCandidate and paper_removed is True and monotonic() < deadline)
    authorize = card_store._haos_card_exchange[3]
    require(authorize().desktop_id == journal.settings.installation)
    with journal.checked_live_card_target(store,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,verify):
        require(expected == CardOfferCandidate(expected.card_id,access.account_id,access.publisher_id,
                                               access.group_id,store.revision))
        if shared_group is not None:
            require(shared_group == access.group_id
                    and expected.card_id in _planned_portal_cards(store.require("settings","config")))
        evidence = read_delivered_account_scope(card_store,account_id=access.account_id,
            publisher_id=access.publisher_id,group_id=access.group_id,role="publisher",_normal_haos=True)
        grant = json.loads(evidence.event)["payload"]
        expires = datetime.fromisoformat(grant["expires_at"].replace("Z","+00:00"))
        verify()
        handoff_id = str(uuid4())
        reviewed = _hold_paper_source(store,DESKTOP,expected.card_id,handoff_id=handoff_id,expires=expires)

        def recheck():
            require(monotonic() < deadline and datetime.now(timezone.utc) < expires
                    and store.require("cards",expected.card_id).get("haos_portal_hold") == handoff_id
                    and store.active_loan(expected.card_id) is None and _paper_fence(DESKTOP,expected.card_id))

        proof = _HeldFictionalCard(reviewed,handoff_id,recheck)
        outbox = card_store._desktop_outbox
        with card_store.transaction():
            outbox._stage_held_haos_card(expected.card_id,handoff_id,proof)
            card_store.put("cards",reviewed)
        card_revision = _eligible_card(card_store,expected.card_id)
        require(type(card_revision) is int)
        with card_store.transaction():
            recheck()
            reviewed_candidate = replace(expected,workspace_revision=card_store.revision)
            outbox.stage_reviewed_haos_assignment(card_store,reviewed_candidate,expected_revision=card_revision,
                paper_removed=True,authorization_revision=grant["auth_revision"],shared_group=shared_group)
        return "awaiting_card_receipt"


def issue_one_fictional_card(store, accounts, journal, token, *, publisher_id, expected, paper_removed,
                             gate, portal_pointer, deadline):
    """Stage approval, receive its receipt, then fence and send one selected card."""
    from distrikt.app.haos_card_account_sender import send_committed_first_card_account
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange, send_committed_reviewed_card
    from haos_card_authorization import stage_normal_first_card_account

    require(type(expected) is CardOfferCandidate and paper_removed is True and monotonic() < deadline)
    args = dict(publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer)

    def verify_account(link, **wire):
        return send_committed_first_card_account(link,**wire,_prepare=lambda checked:stage_normal_first_card_account(
            checked,store,accounts,journal,token,deadline=wire["deadline"],**args))

    def issue(link, **wire):
        return send_committed_reviewed_card(link,**wire,_prepare=lambda checked:freeze_fictional_desktop_card(
            checked,store,accounts,journal,token,expected=expected,paper_removed=True,deadline=wire["deadline"],**args))

    _run_pending_exchange(verify_account,deadline=deadline)
    return _run_pending_exchange(issue,deadline=deadline)


def issue_one_fictional_group_card(store, accounts, journal, token, *, publisher_id, second_id, expected,
                                   paper_removed, gate, portal_pointer, deadline):
    """Offer one prepared card to two individually approved group members."""
    from distrikt.app.haos_card_account_sender import send_committed_first_card_account
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from distrikt.app.haos_shared_group_sender import check_empty_shared_group_pair, send_committed_shared_group
    from distrikt.app.haos_shared_member_sender import send_committed_shared_member
    from haos_card_authorization import stage_normal_first_card_account

    require(type(expected) is CardOfferCandidate and paper_removed is True and publisher_id != second_id
            and type(second_id) is str and monotonic() < deadline)
    args = dict(gate=gate,portal_pointer=portal_pointer)
    for local_id in (publisher_id,second_id):
        with journal.checked_live_card_target(store,accounts,token,publisher_id=local_id,
                 deadline=deadline,**args) as (access,verify):
            require(access.group_id == expected.group_id and access.enabled is True
                    and store.revision == expected.workspace_revision
                    and expected.card_id in _planned_portal_cards(store.require("settings","config")))
            if local_id == publisher_id:
                require((access.account_id,access.publisher_id) == (expected.account_id,expected.publisher_id))
            verify()

    def first(link, **wire):
        return send_committed_first_card_account(link,**wire,_prepare=lambda checked:stage_normal_first_card_account(
            checked,store,accounts,journal,token,publisher_id=publisher_id,deadline=wire["deadline"],**args))

    def issue(link, **wire):
        return send_committed_shared_group(link,**wire,_prepare=lambda checked:freeze_fictional_desktop_card(
            checked,store,accounts,journal,token,publisher_id=publisher_id,expected=expected,paper_removed=True,
            shared_group=expected.group_id,deadline=wire["deadline"],**args))

    def second(link, **wire):
        return send_committed_shared_member(link,**wire,_prepare=lambda checked:stage_normal_first_card_account(
            checked,store,accounts,journal,token,publisher_id=second_id,shared_member=True,deadline=wire["deadline"],**args))

    require(_run_pending_exchange(check_empty_shared_group_pair,deadline=deadline) is True)
    require(_run_pending_exchange(first,deadline=deadline)["contiguous_sequence"] == 1)
    require(_run_pending_exchange(issue,deadline=deadline)["contiguous_sequence"] == 4)
    return _run_pending_exchange(second,deadline=deadline)


def bind_fictional_paper_fence(store, deployment_root):
    """Preserve the paper hold even if pairing or the version witness is offline."""
    from portal.haos_deployment import isolated_owned_login_image

    if isolated_owned_login_image() or not _fictional_source(store, deployment_root):
        return False

    def paper_is_held(card_id):
        # A fresh workspace may not have opted into pairing yet. In that case
        # there is no deployment directory and no possible recorded handoff.
        # If it exists, the normal reader refuses malformed or foreign evidence.
        from portal.storage import _safe_ancestors

        _safe_ancestors(deployment_root.parent)
        try:
            deployment_root.lstat()
        except FileNotFoundError:
            return False
        return _paper_fence(deployment_root, card_id)

    store._haos_paper_fence = paper_is_held
    store._haos_portal_publication_state = lambda: _portal_publication_state(deployment_root)
    store._haos_portal_progress_state = lambda card_id: _portal_progress_state(deployment_root,card_id)
    store._haos_portal_report_state = lambda scoped: _portal_report_state(deployment_root,scoped)
    return True


_CARD_PLAN_KEY = "haos_portal_card_plan"
_CARD_PLAN_RIGHTS = ("settings.manage","users.manage","roles.manage","cards.view","loans.view","loans.issue")
_CARD_PLAN_LIMIT = 20


def _planned_portal_cards(config):
    ids = config.get(_CARD_PLAN_KEY,[])
    if (type(ids) is not list or len(ids) > _CARD_PLAN_LIMIT
            or any(type(card_id) is not str or len(card_id) not in (32,36) for card_id in ids)
            or len(set(ids)) != len(ids)):
        return []
    return ids


def _save_portal_card_plan(store, accounts, root, token, request):
    """Only save Desktop preselection; never reserve, publish or transfer a card."""
    from portal.access_policy import require
    from portal.haos_deployment import BETA_ORIGIN

    require(type(request) is dict and _fictional_source(store,root)
            and store._desktop_outbox is None)
    if request.keys() == {"card_id","planned"}:
        ids = [request["card_id"]]
    else:
        require(request.keys() == {"card_ids","planned"} and request["planned"] is True)
        ids = request["card_ids"]
    planned = request["planned"]
    require(type(planned) is bool and type(ids) is list and 1 <= len(ids) <= _CARD_PLAN_LIMIT
            and all(type(card_id) is str and len(card_id) in (32,36) for card_id in ids)
            and len(set(ids)) == len(ids))
    with accounts.authorized_session(token) as operator, store.transaction():
        require(not operator["desk_only"] and set(_CARD_PLAN_RIGHTS) <= operator["permissions"])
        config = store.require("settings","config")
        require(config.get("portal_opt_in") is True and config.get("portal_browser_origin") == BETA_ORIGIN)
        current = _planned_portal_cards(config)
        if planned:
            require(len(set(current).union(ids)) <= _CARD_PLAN_LIMIT)
            for card_id in ids:
                _eligible_card(store,card_id)
                card = store.require("cards",card_id)
                require(card.get("geo_polygon") and not card.get("haos_portal_hold")
                        and not _paper_fence(root,card_id))
        next_ids = sorted(set(current).union(ids) if planned else set(current).difference(ids))
        if next_ids != current:
            store.put("settings",dict(config,**{_CARD_PLAN_KEY:next_ids}))
    return {"status":"planned_locally" if planned else "removed"}


def bind_fictional_card_issue(server, deployment_root, *, catalog_followup_opt_in=False):
    """Offer the first Beta handoff only in the distinct fictional profile."""
    from secrets import token_urlsafe
    from threading import Lock

    from haos_card_offer import inspect_card_offer
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    store,accounts = server.store,server.accounts
    if not bind_fictional_paper_fence(store, deployment_root):
        return
    if (not (deployment_root/"beta-card-data-version.json").is_file()
            or not (deployment_root/"card-startup-receipt.key").is_file()):
        return
    journal = DesktopPublisherApprovals(deployment_root)
    mutex, active = Lock(), Lock()
    pending = {}
    from haos_normal_catalog_issue import (DesktopCatalogIssueArm, DesktopReviewedCatalogIssueWorker,
                                           bind_provisioned_catalog_issue_arm,
                                           catalog_publication_state,record_catalog_publication)

    if getattr(server,"haos_catalog_issue_arm",None) is None:
        bind_provisioned_catalog_issue_arm(server,deployment_root,opted_in=catalog_followup_opt_in)

    def catalog_ready():
        arm = getattr(server,"haos_catalog_issue_arm",None)
        if type(arm) is not DesktopCatalogIssueArm:
            return None
        try:
            return arm,arm.ready()
        except (OSError,ValueError,TypeError,RuntimeError):
            return None

    def available():
        import os
        return not os.path.lexists(deployment_root/"paper-handoff.json")

    setup_pending = {}

    shared_reviews = {}

    def checked_shared_review(token, card_id, publishers):
        from haos_card_offer import bind_shared_catalog_group_review,catalog_setup_preview_for_operator

        require(catalog_followup_opt_in and len(set(publishers))==2)
        captures,labels = [],[]
        for publisher_id in publishers:
            labels.append(catalog_setup_preview_for_operator(server,journal,token,
                dict(card_id=card_id,publisher_id=publisher_id,catalog_review=True),
                _capture=lambda preview,actor:captures.append((preview,actor))))
        require(captures[0][1]==captures[1][1])
        return bind_shared_catalog_group_review(tuple(row[0] for row in captures)),captures[0][1],labels

    def prepare(token, request):
        if type(request) is dict and "catalog_shared_group_review" in request:
            require(request.keys()=={"catalog_shared_group_review","card_id","publisher_id","second_publisher_id"}
                    and request["catalog_shared_group_review"] is True
                    and all(type(request[k]) is str for k in ("card_id","publisher_id","second_publisher_id")))
            publishers = (request["publisher_id"],request["second_publisher_id"])
            proof,actor,labels = checked_shared_review(token,request["card_id"],publishers)
            with mutex:
                now = monotonic()
                for stale in [key for key,row in shared_reviews.items() if row[-1]<=now]:
                    shared_reviews.pop(stale)
                require(len(shared_reviews)<16)
                permit = token_urlsafe(24)
                shared_reviews[permit]=(token,actor,publishers,proof,now+60)
            return dict(status="shared_group_review_only",card=labels[0]["card"],group=labels[0]["group"],
                        members=[item["publisher"] for item in labels],
                        portal_admin_fingerprint=proof["portal_admin_sha256"],shared_review_confirmation=permit)
        if type(request) is dict and "confirm_shared_group_review" in request:
            require(request.keys()=={"confirm_shared_group_review","acknowledge_review_only"}
                    and type(request["confirm_shared_group_review"]) is str
                    and request["acknowledge_review_only"] is True)
            with mutex:
                permit = request["confirm_shared_group_review"]
                pending_review = shared_reviews.get(permit)
                require(pending_review is not None and pending_review[0]==token and monotonic()<pending_review[-1])
                shared_reviews.pop(permit)
            _,actor,publishers,old,_ = pending_review
            proof,observed_actor,_ = checked_shared_review(token,old["card_id"],publishers)
            with accounts.authorized_session(token) as user, store.lock:
                require(proof==old and observed_actor==actor==user["id"] and not user["desk_only"]
                        and set(_CARD_PLAN_RIGHTS)<=user["permissions"] and store.revision==proof["workspace_revision"]
                        and not _paper_fence(deployment_root,proof["card_id"]))
                _write_card_sidecar(deployment_root,"catalog-shared-group-review-v1.json",
                                    dict(proof,role="desktop",operator_id=actor))
            if not getattr(server,"haos_catalog_owner_paired_admin",False):
                return dict(status="desktop_shared_group_review_recorded")
            from haos_card_offer import verify_paired_shared_catalog_group_review
            from haos_publisher_selection import _available_portal_lock
            from portal.haos_peer_transport import confirm_paired_catalog_owner

            def current_owner():
                with accounts.authorized_session(token) as user, store.lock:
                    require(user["id"]==actor and not user["desk_only"]
                            and set(_CARD_PLAN_RIGHTS)<=user["permissions"]
                            and store.revision==proof["workspace_revision"]
                            and not _paper_fence(deployment_root,proof["card_id"]))
                return True

            with _available_portal_lock(server.portal_probe_lock):
                current_owner()
                result = confirm_paired_catalog_owner(proof,revalidate=current_owner)
            confirmed = verify_paired_shared_catalog_group_review(proof,result)
            current_owner()
            _write_card_sidecar(deployment_root,"catalog-shared-group-paired-review-v1.json",confirmed)
            return dict(status="paired_shared_group_review_recorded")

        if type(request) is dict and ("catalog_review" in request or "confirm_catalog_review" in request):
            from haos_card_offer import catalog_setup_preview_for_operator

            if "confirm_catalog_review" in request:
                require(request.keys()=={"confirm_catalog_review","acknowledge_review_only"}
                        and type(request["confirm_catalog_review"]) is str
                        and request["acknowledge_review_only"] is True)
                with mutex:
                    pending_review = setup_pending.get(request["confirm_catalog_review"])
                    require(pending_review is not None and pending_review[0]==token
                            and monotonic()<pending_review[-1])
                    setup_pending.pop(request["confirm_catalog_review"])
                _,selection,old,actor,_ = pending_review

                checked_review = []

                def confirm(fresh,current_actor):
                    require(current_actor==actor and fresh.candidate==old.candidate
                            and fresh.proposal==old.proposal and fresh.fingerprint==old.fingerprint)
                    proposal = json.loads(fresh.proposal)
                    _write_card_sidecar(deployment_root,"catalog-issuance-local-consent-v1.json",
                        dict(kind="haos-desktop-catalog-local-consent-v1",role="desktop",
                             phase="local-review-only",operator_id=actor,proposal=proposal))
                    checked_review.append(fresh)

                result = catalog_setup_preview_for_operator(server,journal,token,selection,_capture=confirm)
                if not getattr(server,"haos_catalog_owner_paired_admin",False):
                    return dict(status="desktop_review_recorded",proposal_sha256=result["proposal_sha256"])
                from portal.haos_peer_transport import confirm_paired_catalog_owner
                from haos_publisher_selection import _available_portal_lock

                def check():
                    with accounts.authorized_session(token) as user, store.lock:
                        require(user["id"]==actor and not user["desk_only"]
                                and set(_CARD_PLAN_RIGHTS)<=user["permissions"]
                                and store.revision==old.candidate.workspace_revision
                                and not _paper_fence(deployment_root,old.candidate.card_id))
                        return True

                with _available_portal_lock(server.portal_probe_lock):
                    check()
                    paired = confirm_paired_catalog_owner(json.loads(old.proposal),revalidate=check)
                require(paired==dict(status="recorded",proposal_sha256=result["proposal_sha256"]))
                if catalog_followup_opt_in:
                    from haos_card_offer import adopt_normal_catalog_setup_review

                    adopt_normal_catalog_setup_review(server,journal,token,selection=selection,
                                                     preview=checked_review[0],actor=actor)
                return dict(status="paired_review_recorded",proposal_sha256=result["proposal_sha256"])

            if "prepare_local_review" not in request:
                return catalog_setup_preview_for_operator(server,journal,token,request)
            require(request.keys()=={"card_id","publisher_id","catalog_review","prepare_local_review"}
                    and request["prepare_local_review"] is True and request["catalog_review"] is True)
            selection = dict(request)
            del selection["prepare_local_review"]
            captured = []
            result = catalog_setup_preview_for_operator(server,journal,token,selection,
                _capture=lambda preview,actor:captured.append((preview,actor)))
            with mutex:
                now = monotonic()
                for stale in [k for k,item in setup_pending.items() if item[-1]<=now]:
                    setup_pending.pop(stale)
                require(len(setup_pending)<16)
                review_token = token_urlsafe(24)
                preview,actor = captured[0]
                setup_pending[review_token]=(token,selection,preview,actor,now+60)
            return dict(result,review_confirmation=review_token)
        if type(request) is dict and "catalog_shared_reviewed_issue" in request:
            from haos_card_offer import ReviewedCatalogSelection

            require(request.keys()=={"card_id","publisher_id","second_publisher_id","catalog_shared_reviewed_issue"}
                    and request["catalog_shared_reviewed_issue"] is True
                    and all(type(request[k]) is str for k in ("card_id","publisher_id","second_publisher_id")))
            publishers = (request["publisher_id"],request["second_publisher_id"])
            worker = getattr(server,"haos_reviewed_catalog_issue_worker",None)
            require(type(worker) is DesktopReviewedCatalogIssueWorker and worker.server is server
                    and worker.root==deployment_root and active.acquire(blocking=False))
            try:
                reviewed = worker.run_shared(token,card_id=request["card_id"],local_publishers=publishers)
            finally:
                active.release()
            require(type(reviewed) is ReviewedCatalogSelection and reviewed.candidate.card_id==request["card_id"])
            with store.lock:
                require(reviewed.candidate.workspace_revision==store.revision
                        and not _paper_fence(deployment_root,reviewed.candidate.card_id))
                card = store.require("cards",reviewed.candidate.card_id)
                group = store.require("publishers",publishers[0])["group"]
            with mutex:
                now = monotonic()
                for stale in [key for key,value in pending.items() if value[-1]<=now]:
                    pending.pop(stale)
                require(len(pending)<16)
                permit = token_urlsafe(24)
                pending[permit]=(token,publishers[0],reviewed.candidate,None,None,(worker,reviewed,publishers),now+30)
            return dict(confirmation=permit,card=str(card["number"]),group=group)

        if type(request) is dict and "catalog_owned_reviewed_issue" in request:
            from haos_card_offer import ReviewedCatalogSelection

            require(request.keys()=={"card_id","publisher_id","catalog_owned_reviewed_issue"}
                    and request["catalog_owned_reviewed_issue"] is True)
            worker = getattr(server,"haos_reviewed_catalog_issue_worker",None)
            require(type(worker) is DesktopReviewedCatalogIssueWorker and worker.server is server
                    and worker.root==deployment_root and active.acquire(blocking=False))
            try:
                reviewed = worker.run(token,card_id=request["card_id"],publisher_id=request["publisher_id"])
            finally:
                active.release()
            require(type(reviewed) is ReviewedCatalogSelection and reviewed.candidate.card_id==request["card_id"])
            with store.lock:
                require(reviewed.candidate.workspace_revision==store.revision
                        and not _paper_fence(deployment_root,reviewed.candidate.card_id))
                card = store.require("cards",reviewed.candidate.card_id)
                group = store.require("publishers",request["publisher_id"])["group"]
            with mutex:
                now = monotonic()
                for stale in [key for key,value in pending.items() if value[-1]<=now]:
                    pending.pop(stale)
                require(len(pending)<16)
                permit = token_urlsafe(24)
                pending[permit]=(token,request["publisher_id"],reviewed.candidate,None,None,(worker,reviewed),now+30)
            return dict(confirmation=permit,card=str(card["number"]),group=group)

        require(type(request) is dict and request.keys() in (
            {"card_id","publisher_id"},{"card_id","publisher_id","second_publisher_id"},
            {"card_id","publisher_id","catalog_followup"},{"card_id","publisher_id","catalog_expansion"}))
        import os
        from haos_normal_catalog_issue import DesktopV3ReceiptHandoff,issue_provisioned_v3_catalog

        expand = "catalog_expansion" in request
        if expand:
            require(request["catalog_expansion"] is True
                    and os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                    and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
                    and type(getattr(server,"haos_v3_read_handoff",None)) is DesktopV3ReceiptHandoff)
        catalog = "catalog_followup" in request
        prepared_catalog = catalog_ready() if catalog else None
        require((catalog and request["catalog_followup"] is True and prepared_catalog is not None)
                or expand or (not catalog and available()))
        shared = "second_publisher_id" in request
        second = request.get("second_publisher_id")
        if shared and (type(second) is not str or second == request["publisher_id"]):
            raise ValueError("Vælg to forskellige brugere fra samme gruppe.")
        target = inspect_card_offer(store,accounts,journal,token,card_id=request["card_id"],
                                    publisher_id=request["publisher_id"])
        alternate = inspect_card_offer(store,accounts,journal,token,card_id=request["card_id"],
                                       publisher_id=second) if shared else None
        with store.lock:
            card = store.require("cards",target.card_id)
            recipient = store.require("publishers",request["publisher_id"])
            if catalog:
                require(prepared_catalog[1].group==target.group_id and
                        target.card_id in _planned_portal_cards(store.require("settings","config"))
                        and not _paper_fence(deployment_root,target.card_id))
            if expand:
                require(target.card_id in _planned_portal_cards(store.require("settings","config"))
                        and not _paper_fence(deployment_root,target.card_id))
            if shared:
                if (alternate.group_id != target.group_id or alternate.workspace_revision != store.revision
                        or alternate.account_id == target.account_id):
                    raise ValueError("Vælg to forskellige brugere fra samme gruppe.")
                if target.card_id not in _planned_portal_cards(store.require("settings","config")):
                    raise ValueError("Klargør kortet i Desktop først.")
            require(target.workspace_revision == store.revision and card.get("haos_portal_hold") is None
                    and card.get("geo_polygon"))
        if shared:
            from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
            from distrikt.app.haos_shared_group_sender import check_empty_shared_group_pair

            # Do not ask the operator to remove the paper card before the
            # paired Portal has proved readiness. Sending checks it again.
            unavailable = "Portal er ikke klar til gruppekort. Behold papirkortet i omløb."
            if not active.acquire(blocking=False):
                raise ValueError(unavailable)
            try:
                require(_run_pending_exchange(check_empty_shared_group_pair,deadline=monotonic()+7) is True)
            except (OSError,ValueError,TypeError,RuntimeError) as error:
                raise ValueError(unavailable) from error
            finally:
                active.release()
        preview = None
        if expand:
            require(active.acquire(blocking=False))
            try:
                preview = issue_provisioned_v3_catalog(server,deployment_root,token,
                    publisher_id=request["publisher_id"],expected=target,paper_removed=False)
            finally:
                active.release()
        with mutex:
            time = monotonic()
            for stale in [key for key,entry in pending.items() if entry[-1] <= time]:
                pending.pop(stale)
            require(len(pending) < 16)
            permit = token_urlsafe(24)
            pending[permit] = (token,request["publisher_id"],target,second,prepared_catalog,preview,time+(30 if expand else 60))
        return {"confirmation":permit,"card":str(card["number"]),
                **({"group":recipient["group"]} if shared or catalog or expand else {"publisher":recipient["name"]})}

    def send(token, request):
        require(type(request) is dict and request.keys() == {"confirmation","paper_removed"}
                and type(request["confirmation"]) is str and request["paper_removed"] is True)
        with mutex:
            item = pending.get(request["confirmation"])
            require(item is not None and item[0] == token and monotonic() < item[-1])
            pending.pop(request["confirmation"])
        _,publisher_id,target,second,prepared_catalog,preview,_ = item
        require(active.acquire(blocking=False))
        phase = "availability"
        try:
            if type(preview) is tuple and len(preview)==3:
                worker,reviewed,publishers = preview
                phase = "shared-reviewed-issue"
                require(type(worker) is DesktopReviewedCatalogIssueWorker
                        and worker is getattr(server,"haos_reviewed_catalog_issue_worker",None)
                        and worker.server is server and worker.root==deployment_root)
                delivered = worker.run_shared(token,card_id=target.card_id,local_publishers=publishers,
                                              selection=reviewed,paper_removed=True)
                require(delivered=={"status":"desktop-adopted","acknowledged":11})
                record_catalog_publication(deployment_root,target.card_id)
                return {"status":"received"}
            if type(preview) is tuple:
                worker,reviewed = preview
                phase = "owned-reviewed-issue"
                require(type(worker) is DesktopReviewedCatalogIssueWorker
                        and worker is getattr(server,"haos_reviewed_catalog_issue_worker",None)
                        and worker.server is server and worker.root==deployment_root)
                delivered = worker.run(token,card_id=target.card_id,publisher_id=publisher_id,
                                       selected=reviewed,paper_removed=True)
                require(delivered=={"status":"desktop-adopted","acknowledged":11})
                record_catalog_publication(deployment_root,target.card_id)
                return {"status":"received"}
            if preview is not None:
                from haos_normal_catalog_issue import issue_provisioned_v3_catalog

                phase = "catalog-expansion"
                delivered = issue_provisioned_v3_catalog(server,deployment_root,token,publisher_id=publisher_id,
                    expected=target,paper_removed=True,preview=preview)
                require(delivered=={"status":"desktop-adopted","acknowledged":11})
                record_catalog_publication(deployment_root,target.card_id)
                return {"status":"received"}
            if prepared_catalog is not None:
                phase = "catalog-followup"
                arm,ready = prepared_catalog
                require(catalog_ready()==(arm,ready))
                arm.issue(ready,token=token,publisher_id=publisher_id,expected=target)
                record_catalog_publication(deployment_root,target.card_id)
                return {"status":"received"}
            require(available())
            phase = "version-settings"
            gate = HAOSVersionGate.load(deployment_root,role="desktop")
            phase = "account-pointer"
            # Match the other operator actions: only the V1 pointer probe
            # shares the worker's socket lock. Release it before V2 asks
            # that worker to revalidate the publisher.
            with server.portal_probe_lock:
                pointer = read_verified_portal_pointer()
            require(type(pointer) is VersionPointer and pointer.role == "portal")
            phase = "card-delivery"
            args = dict(publisher_id=publisher_id,expected=target,paper_removed=True,gate=gate,portal_pointer=pointer)
            if second is None:
                result = issue_one_fictional_card(store,accounts,journal,token,deadline=monotonic()+14,**args)
                require(result["contiguous_sequence"] == 4)
            else:
                result = issue_one_fictional_group_card(store,accounts,journal,token,second_id=second,
                                                       deadline=monotonic()+27,**args)
                require(result["contiguous_sequence"] == 5)
            _remember_confirmed_publication(deployment_root,target.card_id,group=second is not None)
            prepare_catalog = getattr(server,"haos_catalog_prepare",None)
            if second is not None and callable(prepare_catalog):
                from threading import Thread

                Thread(target=prepare_catalog,name="haos-catalog-first-ack",daemon=True).start()
            return {"status":"received"}
        except (OSError,ValueError,TypeError,RuntimeError) as exc:
            # Log source coordinates only; nothing from the card or wire.
            from pathlib import Path
            from traceback import extract_tb

            sites = [f"{Path(entry.filename).name}:{entry.lineno}"
                     for entry in extract_tb(exc.__traceback__)
                     if Path(entry.filename).name.startswith(("haos_", "desktop_", "ltm2_"))]
            print(f"LTM-NORMAL-CARD-CHECKPOINT desktop {phase} {' '.join(sites[-3:])}",flush=True)
            current = store.get("cards",target.card_id)
            held = current and current.get("haos_portal_hold")
            try:
                held = held or _paper_fence(deployment_root,target.card_id)
            except (OSError,ValueError,TypeError,RuntimeError):
                held = True
            return {"status":"receipt_unknown" if held else "not_sent"}
        finally:
            active.release()

    server.haos_card_plan_save = lambda token, data: _save_portal_card_plan(
        store,accounts,deployment_root,token,data)
    server.haos_card_plan_ids = lambda: _planned_portal_cards(store.require("settings","config"))
    server.haos_card_offer_preview,server.haos_card_offer_issue = prepare,send
    server.haos_card_offer_available = available
    server.haos_catalog_issue_available = lambda:catalog_ready() is not None
    if catalog_followup_opt_in:
        server.haos_catalog_owner_paired_admin = True
        from haos_card_offer import probe_normal_catalog_setup_preview

        server.haos_catalog_setup_review_probe = lambda token,**picked: probe_normal_catalog_setup_preview(
            server,journal,token,**picked)
    store._haos_catalog_publication_state = lambda card_id:catalog_publication_state(deployment_root,card_id)
