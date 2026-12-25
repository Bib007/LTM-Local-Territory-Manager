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


def _persist_paper_fence(root, card_id, handoff_id):
    """Keep the one-card fence outside the profile that Beta backup restores."""
    from desktop_outbox import canonical
    from portal.storage import _private, _safe_ancestors
    import os

    _safe_ancestors(root)
    _private(root,directory=True)
    path = root/"paper-handoff.json"
    payload = canonical({"card_id":card_id,"handoff_id":handoff_id})
    fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as target:
        target.write(payload)
        target.flush()
        os.fsync(target.fileno())
    fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _paper_fence(root, card_id):
    from desktop_outbox import canonical, checked_uuid
    from portal.storage import _private, _safe_ancestors
    import os

    path = root/"paper-handoff.json"
    _safe_ancestors(root)
    if not os.path.lexists(path):
        return False
    _private(path)
    with path.open("rb") as source:
        raw = source.read(1025)
    require(0 < len(raw) <= 1024)
    parsed = json.loads(raw)
    require(type(parsed) is dict and parsed.keys()=={"card_id","handoff_id"} and canonical(parsed)==raw
            and type(parsed["card_id"]) is str and 0 < len(parsed["card_id"]) <= 64
            and checked_uuid(parsed["handoff_id"])==parsed["handoff_id"])
    return parsed["card_id"] == card_id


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

    require(type(request) is dict and request.keys() == {"card_id","planned"}
            and type(request["card_id"]) is str and len(request["card_id"]) in (32,36)
            and type(request["planned"]) is bool and _fictional_source(store,root)
            and store._desktop_outbox is None)
    card_id, planned = request["card_id"],request["planned"]
    with accounts.authorized_session(token) as operator, store.transaction():
        require(not operator["desk_only"] and set(_CARD_PLAN_RIGHTS) <= operator["permissions"])
        config = store.require("settings","config")
        require(config.get("portal_opt_in") is True and config.get("portal_browser_origin") == BETA_ORIGIN)
        current = _planned_portal_cards(config)
        if planned:
            _eligible_card(store,card_id)
            card = store.require("cards",card_id)
            require(card.get("geo_polygon") and not card.get("haos_portal_hold") and not _paper_fence(root,card_id))
            require(card_id in current or len(current) < _CARD_PLAN_LIMIT)
        next_ids = sorted({*current,card_id} if planned else set(current)-{card_id})
        if next_ids != current:
            store.put("settings",dict(config,**{_CARD_PLAN_KEY:next_ids}))
    return {"status":"planned_locally" if planned else "removed"}


def bind_fictional_card_issue(server, deployment_root):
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

    def available():
        import os
        return not os.path.lexists(deployment_root/"paper-handoff.json")

    def prepare(token, request):
        require(available() and type(request) is dict and request.keys() in (
            {"card_id","publisher_id"},{"card_id","publisher_id","second_publisher_id"}))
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
        with mutex:
            time = monotonic()
            for stale in [key for key,entry in pending.items() if entry[-1] <= time]:
                pending.pop(stale)
            require(len(pending) < 16)
            permit = token_urlsafe(24)
            pending[permit] = (token,request["publisher_id"],target,second,time+60)
        return {"confirmation":permit,"card":str(card["number"]),
                **({"group":recipient["group"]} if shared else {"publisher":recipient["name"]})}

    def send(token, request):
        require(type(request) is dict and request.keys() == {"confirmation","paper_removed"}
                and type(request["confirmation"]) is str and request["paper_removed"] is True)
        with mutex:
            item = pending.get(request["confirmation"])
            require(item is not None and item[0] == token and monotonic() < item[-1])
            pending.pop(request["confirmation"])
        _,publisher_id,target,second,_ = item
        require(active.acquire(blocking=False))
        phase = "availability"
        try:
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
            except (OSError,ValueError,TypeError):
                held = True
            return {"status":"receipt_unknown" if held else "not_sent"}
        finally:
            active.release()

    server.haos_card_plan_save = lambda token, data: _save_portal_card_plan(
        store,accounts,deployment_root,token,data)
    server.haos_card_plan_ids = lambda: _planned_portal_cards(store.require("settings","config"))
    server.haos_card_offer_preview,server.haos_card_offer_issue = prepare,send
    server.haos_card_offer_available = available
