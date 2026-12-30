"""One fictional Desktop card, moved out of paper before using Portal."""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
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


def _paper_return_name(handoff_id):
    from desktop_outbox import checked_uuid

    return "paper-return-"+checked_uuid(handoff_id)+".json"


def _confirmed_paper_return(root, fence):
    """Match the retained hold to an exact final, committed Desktop guard."""
    from desktop_outbox import digest, guard_path, read_guard
    from portal.storage import _safe_ancestors

    name = _paper_return_name(fence["handoff_id"])
    keys = {*fence,"guard_sha256","release_event_id","portal_commit_id"}
    receipt = _read_card_sidecar(root,name,keys)
    if receipt is None:
        return False
    path = guard_path(root/"card-journal"/"workspace")
    _safe_ancestors(path.parent)
    mark = read_guard(path)
    return (all(receipt[k]==fence[k] for k in fence)
            and mark.get("status")=="committed" and mark["state"]["stream_sequence"]==6
            and receipt["guard_sha256"]==digest(mark["state"]))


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
        # Preserve the original hold for historical reports and downgrades.
        # Without the exact durable completion, keep the paper card blocked.
        try:
            if not _confirmed_paper_return(root,legacy):
                return True
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,PermissionError):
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



def _hold_common_append_paper(store,root,card_id,*,predecessor,handoff_id,expires):
    """Add a second paper fence without migrating or replacing the first."""
    import os
    from portal.storage import _private, _safe_ancestors

    keys = {"card_id","handoff_id"}
    first = _read_card_sidecar(root,"paper-handoff.json",keys)
    require(first is not None and first["card_id"] == predecessor and card_id != predecessor
            and first["handoff_id"] != handoff_id and not _paper_fence(root,card_id))
    folder = root/_PAPER_HOLDS_V1
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        pass
    _safe_ancestors(folder)
    _private(folder,directory=True)
    require(all(p.name == _card_hold_name(predecessor) for p in folder.iterdir()))
    with store.transaction():
        original,reviewed = _snapshot(store,card_id)
        require(datetime.now(timezone.utc) < expires)
        store.put("cards",dict(original,haos_portal_hold=handoff_id))
        _write_card_sidecar(folder,_card_hold_name(card_id),dict(card_id=card_id,handoff_id=handoff_id))
        fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        require(_read_card_sidecar(root,"paper-handoff.json",keys) == first)
    return reviewed

def _remember_confirmed_publication(root, card_id, *, group, congregation=False):
    """Record the UI receipt after the transport has durably checked its ack.

    This sidecar is display evidence only. Its absence, corruption or loss
    never affects (or releases) the independently committed paper fence.
    """
    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    require(fence is not None and fence["card_id"] == card_id and type(group) is type(congregation) is bool
            and not (group and congregation))
    _write_card_sidecar(root,"portal-card-publication.json",
                        dict(fence,audience="congregation" if congregation else "group" if group else "personal"))


def _common_card_publication(root, card_id, *, record=False):
    """Display-only acknowledgment keyed to the exact second paper hold."""
    held = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(card_id),{"card_id","handoff_id"})
    if held is None or held["card_id"]!=card_id:
        require(not record)
        return None
    name = "common-publication-"+_card_hold_name(card_id)
    receipt = dict(held,audience="congregation")
    if record:
        try:
            _write_card_sidecar(root,name,receipt)
        except FileExistsError:
            require(_read_card_sidecar(root,name,set(receipt))==receipt)
    return "congregation" if _read_card_sidecar(root,name,set(receipt))==receipt else None


def _portal_publication_state(root):
    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    if fence is None or not _paper_fence(root,fence["card_id"]):
        return None
    try:
        receipt = _read_card_sidecar(root,"portal-card-publication.json",{"card_id","handoff_id","audience"})
    except (OSError,ValueError,TypeError,RuntimeError):
        receipt = None
    audience = (receipt and receipt["card_id"] == fence["card_id"]
                and receipt["handoff_id"] == fence["handoff_id"] and receipt.get("audience"))
    return fence["card_id"], audience if audience in ("group","personal","congregation") else "unconfirmed"


def _record_adopted_card_progress(store, root, *, common_claim=False, common_card=None):
    """Project a verified receipt to the normal Desktop card view, never paper ownership."""
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT

    require(common_card is None or common_claim is True)
    fence = (_read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
             if common_card is None else _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(common_card),
                                                            {"card_id","handoff_id"}))
    require(common_card is None or (fence is not None and fence["card_id"] == common_card))
    if fence is None:
        return
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        rows = outbox.db.execute("""SELECT i.sequence,i.envelope,i.local_loan_id
            FROM main.d23_inbox i JOIN main.d20_cards c
              ON c.card_id=json_extract(i.envelope,'$.payload.card_id')
            WHERE c.local_id=? AND (json_extract(i.envelope,'$.event_type') IN ('digital.retain','digital.return')
                OR (?=1 AND json_extract(i.envelope,'$.event_type')='digital.claim'))
            ORDER BY i.sequence DESC LIMIT 1""",(fence["card_id"],int(common_claim))).fetchall()
        if not rows:
            return
        sequence,raw,loan_id = rows[0]
        event = json.loads(raw)
        claimed = event["event_type"] == "digital.claim"
        require(1 <= sequence <= NORMAL_CARD_HISTORY_LIMIT and claimed == (sequence == (1 if common_card is None else 2))
                and (not claimed or common_claim is True))
        retained = event["event_type"] == "digital.retain"
        loan = store.require("loans",loan_id)
        require(loan["card_id"] == fence["card_id"] and bool(loan["returned"]) != (retained or claimed)
                and outbox.verify() == current)
        previous_completed = store.require("cards",fence["card_id"]).get("last_completed")
        date = loan["cycle_start"] if retained or claimed else loan["returned"]
        from datetime import date as calendar_day
        require(calendar_day.fromisoformat(date).isoformat() == date)
        require(not previous_completed or calendar_day.fromisoformat(previous_completed).isoformat()==previous_completed)
        status = dict(fence,sequence=sequence,state="claimed" if claimed else "retained" if retained else "returned",
                      date=date,completed=previous_completed or None)
        progress_file = (f"portal-card-progress-{sequence}.json" if common_card is None
                         else "common-progress-"+_card_hold_name(common_card))
        try:
            _write_card_sidecar(root,progress_file,status)
        except FileExistsError:
            require(_read_card_sidecar(root,progress_file,set(status))==status)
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
        file = (f"portal-card-report-{sequence}.json" if common_card is None
                else "common-report-"+_card_hold_name(common_card))
        try:
            _write_card_sidecar(root,file,report)
        except FileExistsError:
            require(_read_card_sidecar(root,file,set(report),limit=32768)==report)


def _portal_progress_state(root, card_id):
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT
    from datetime import date

    fence = _read_card_sidecar(root,"paper-handoff.json",{"card_id","handoff_id"})
    if fence is None or fence["card_id"] != card_id:
        held = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(card_id),{"card_id","handoff_id"})
        progress = _read_card_sidecar(root,"common-progress-"+_card_hold_name(card_id),
                                      {"card_id","handoff_id","sequence","state","date","completed"})
        if progress is None:
            return None
        require(held is not None and (progress["card_id"],progress["handoff_id"]) ==
                (card_id,held["handoff_id"]) and held["card_id"] == card_id
                and progress["sequence"] == 2 and progress["state"] == "claimed"
                and date.fromisoformat(progress["date"]).isoformat() == progress["date"]
                and (progress["completed"] is None or
                     date.fromisoformat(progress["completed"]).isoformat() == progress["completed"]))
        return {key:progress[key] for key in ("state","date","completed")}
    keys = {"card_id","handoff_id","sequence","state","date","completed"}
    for sequence in range(NORMAL_CARD_HISTORY_LIMIT,0,-1):
        progress = _read_card_sidecar(root,f"portal-card-progress-{sequence}.json",keys)
        if progress is None:
            continue
        required_date = progress["date"]
        completed = progress["completed"]
        require(progress["card_id"] == card_id and progress["handoff_id"] == fence["handoff_id"]
                and progress["sequence"] == sequence and (progress["state"] == "claimed" if sequence == 1 else progress["state"] in ("retained","returned"))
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

    for sequence in range(NORMAL_CARD_HISTORY_LIMIT, 0, -1):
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


def _portal_card_outline(card, *, planning=False):
    """Use the same boundary validation before confirmation and before fencing."""
    polygon = card.get("geo_polygon")
    if not polygon:
        raise ValueError(
            "Tegn og gem kortets distriktsgrænse, før det lægges klar til Portal." if planning else
            "Tegn og gem kortets distriktsgrænse, før det udleveres digitalt.")
    if type(polygon) is list and polygon[0] == polygon[-1]:
        polygon = polygon[:-1]
    return valid_polygon(polygon,limit=5000)


def _check_first_card_content(store, card, *, common_publication=False):
    # The first-card transfer cannot carry existing DNC entries. Check this
    # before creating the short-lived account journal event, not after.
    if store.db.execute("""SELECT 1 FROM ib.records WHERE deleted_at IS NULL
        AND json_extract(payload,'$.card_id')=? LIMIT 1""",(card["id"],)).fetchone() is not None:
        if common_publication:
            raise ValueError("Kortet har IB-oplysninger og kan ikke gøres ledigt i Portal med denne beta. Behold papirkortet i omløb.")
        raise ValueError("Kortet har IB-oplysninger, som denne beta ikke kan overføre ved digital udlevering. Behold papirkortet i omløb.")
    if common_publication:
        try:
            return _portal_card_outline(card)
        except (ValueError, PermissionError, TypeError) as error:
            raise ValueError("Tegn og gem en gyldig distriktsgrænse, før kortet gøres ledigt i Portal.") from error
    return _portal_card_outline(card)


def _snapshot(store, card_id):
    require(store.db.in_transaction and store._desktop_outbox is None)
    card = store.require("cards",card_id)
    _eligible_card(store,card_id)
    require(card.get("haos_portal_hold") is None)
    outline = _check_first_card_content(store,card)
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
                                  expected, paper_removed, gate, portal_pointer, deadline, shared_group=None, congregation=False, append_legacy=False,
                                  direct_common=False, opening_renewal=None):
    """Fence original paper record, then stage the same minimized card.

    A cross-store interruption leaves the original unavailable to paper;
    never automatically unlock when the outcome is uncertain.
    """
    import os
    from desktop_directory import read_delivered_account_scope
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_pair_setup import DESKTOP

    require(_fictional_source(store,DESKTOP)
            and store._desktop_outbox is None and card_store.root == DESKTOP/"card-journal"/"workspace"
            and getattr(card_store,"_haos_card_exchange",None) is not None
            and type(journal) is DesktopPublisherApprovals and journal.root == DESKTOP
            and type(expected) is CardOfferCandidate and paper_removed is True and monotonic() < deadline
            and type(append_legacy) is type(congregation) is type(direct_common) is bool
            and (not (append_legacy or direct_common) or congregation)
            and (not congregation or shared_group is None
                and os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"))
    authorize = card_store._haos_card_exchange[3]
    require(authorize().desktop_id == journal.settings.installation)
    renewed_personal=opening_renewal is not None and not congregation
    renewed_common=opening_renewal is not None and congregation
    if opening_renewal is not None:
        from haos_opening_renewal_review import confirmed_opening_renewal
        require(not append_legacy and shared_group is None
                and type(opening_renewal) is tuple and len(opening_renewal)==3)
    with journal.checked_live_card_target(store,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,verify):
        require(expected == CardOfferCandidate(expected.card_id,access.account_id,access.publisher_id,
                                               access.group_id,store.revision))
        if shared_group is not None:
            require(shared_group == access.group_id
                    and expected.card_id in _planned_portal_cards(store.require("settings","config")))
        if congregation and not direct_common:
            require(expected.card_id in _planned_portal_cards(store.require("settings","config")))
        outbox = card_store._desktop_outbox
        if opening_renewal is not None:
            confirmed_opening_renewal(card_store,journal,expected,access,opening_renewal,congregation=congregation)
        if append_legacy:
            from desktop_outbox import _common_append_predecessor, delivery_high

            with outbox.lock:
                state = outbox.verify()
                require(state["stream_sequence"] == delivery_high(outbox.db) == 4)
                target,old,_ = _common_append_predecessor(outbox.db,state)
                require((target.account_id,target.publisher_id,target.group_id) ==
                        (access.account_id,access.publisher_id,access.group_id)
                        and state == outbox.verify() and old != expected.card_id)
                grant = {"auth_revision":target.authorization_revision}
        else:
            evidence = read_delivered_account_scope(card_store,account_id=access.account_id,
                publisher_id=access.publisher_id,group_id=access.group_id,role="publisher",_normal_haos=True,
                _current_review=verify if congregation and not renewed_common else None)
            grant = json.loads(evidence.event)["payload"]
        expires = (datetime.now(timezone.utc)+timedelta(seconds=max(0,min(5,deadline-monotonic())))
                   if congregation else datetime.fromisoformat(grant["expires_at"].replace("Z","+00:00")))
        verify()
        handoff_id = str(uuid4())
        if append_legacy:
            reviewed = _hold_common_append_paper(store,DESKTOP,expected.card_id,predecessor=old,
                                                handoff_id=handoff_id,expires=expires)
        else:
            reviewed = _hold_paper_source(store,DESKTOP,expected.card_id,handoff_id=handoff_id,expires=expires)

        def recheck():
            if congregation or renewed_personal:
                verify()
            require(monotonic() < deadline and datetime.now(timezone.utc) < expires
                    and store.require("cards",expected.card_id).get("haos_portal_hold") == handoff_id
                    and store.active_loan(expected.card_id) is None and _paper_fence(DESKTOP,expected.card_id))

        proof = _HeldFictionalCard(reviewed,handoff_id,recheck)
        outbox = card_store._desktop_outbox
        with card_store.transaction():
            outbox._stage_held_haos_card(expected.card_id,handoff_id,proof,common_append=append_legacy,
                                         renewed_personal=renewed_personal,renewed_common=renewed_common)
            card_store.put("cards",reviewed)
        card_revision = _eligible_card(card_store,expected.card_id)
        require(type(card_revision) is int)
        with card_store.transaction():
            recheck()
            reviewed_candidate = replace(expected,workspace_revision=card_store.revision)
            outbox.stage_reviewed_haos_assignment(card_store,reviewed_candidate,expected_revision=card_revision,
                paper_removed=True,authorization_revision=grant["auth_revision"],shared_group=shared_group,
                congregation=congregation,renewed_personal=renewed_personal,renewed_common=renewed_common)
        return "awaiting_card_receipt"


def issue_one_fictional_card(store, accounts, journal, token, *, publisher_id, expected, paper_removed,
                             gate, portal_pointer, deadline):
    """Stage approval, receive its receipt, then fence and send one selected card."""
    require(type(expected) is CardOfferCandidate and paper_removed is True and monotonic() < deadline)
    with store.lock:
        require(expected.workspace_revision == store.revision)
        _check_first_card_content(store,store.require("cards",expected.card_id))

    from distrikt.app.haos_card_account_sender import send_committed_first_card_account
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange, send_committed_reviewed_card
    from haos_card_authorization import stage_normal_first_card_account

    args = dict(publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer)

    def verify_account(link, **wire):
        return send_committed_first_card_account(link,**wire,_prepare=lambda checked:stage_normal_first_card_account(
            checked,store,accounts,journal,token,deadline=wire["deadline"],**args))

    def issue(link, **wire):
        return send_committed_reviewed_card(link,**wire,_prepare=lambda checked:freeze_fictional_desktop_card(
            checked,store,accounts,journal,token,expected=expected,paper_removed=True,deadline=wire["deadline"],**args))

    from portal.card_diagnostics import observe_desktop_card_failure

    import os
    from haos_card_authorization import ExpiredFirstCardApproval
    try:
        with observe_desktop_card_failure("LTM-CARD-311"):
            _run_pending_exchange(verify_account,deadline=deadline)
    except ExpiredFirstCardApproval:
        if os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")!="1":
            raise
        from haos_opening_renewal_review import issue_renewed_opening_personal

        return issue_renewed_opening_personal(store,accounts,journal,token,expected=expected,
            publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,deadline=deadline)
    with observe_desktop_card_failure("LTM-CARD-312"):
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
    from portal.card_diagnostics import observe_desktop_card_failure

    with observe_desktop_card_failure("LTM-CARD-311"):
        require(_run_pending_exchange(first,deadline=deadline)["contiguous_sequence"] == 1)
    with observe_desktop_card_failure("LTM-CARD-312"):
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
    store._haos_common_card_publication = lambda card_id: _common_card_publication(deployment_root,card_id)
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
    from portal.access_policy import AccessDenied, require
    from portal.haos_deployment import BETA_ORIGIN

    require(_fictional_source(store,root) and store._desktop_outbox is None)
    if type(request) is not dict:
        raise ValueError("Vælg et distriktskort til klargøring.")
    if request.keys() == {"card_id","planned"}:
        ids = [request["card_id"]]
    elif request.keys() == {"card_ids","planned"} and request["planned"] is True:
        ids = request["card_ids"]
    else:
        raise ValueError("Vælg et distriktskort til klargøring.")
    planned = request["planned"]
    if (type(planned) is not bool or type(ids) is not list or not 1 <= len(ids) <= _CARD_PLAN_LIMIT
            or any(type(card_id) is not str or len(card_id) not in (32,36) for card_id in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Vælg et distriktskort til klargøring.")
    with accounts.authorized_session(token) as operator, store.transaction():
        require(not operator["desk_only"] and set(_CARD_PLAN_RIGHTS) <= operator["permissions"])
        config = store.require("settings","config")
        if config.get("portal_opt_in") is not True or config.get("portal_browser_origin") != BETA_ORIGIN:
            raise ValueError("Portal er ikke klargjort i Desktop. Kontrollér Portalstatus.")
        current = _planned_portal_cards(config)
        if planned:
            if len(set(current).union(ids)) > _CARD_PLAN_LIMIT:
                raise ValueError("Der er ikke plads til flere kort. Fjern først kort fra klargøring.")
            for card_id in ids:
                try:
                    _eligible_card(store,card_id)
                except AccessDenied:
                    raise ValueError("Kortet skal være aktivt og ledigt i kassen.") from None
                card = store.require("cards",card_id)
                _portal_card_outline(card, planning=True)
                if card.get("haos_portal_hold") or _paper_fence(root,card_id):
                    raise ValueError("Kortet har allerede en digital spærring. Kontrollér kortkvitteringen.")
        next_ids = sorted(set(current).union(ids) if planned else set(current).difference(ids))
        if next_ids != current:
            store.put("settings",dict(config,**{_CARD_PLAN_KEY:next_ids}))
    return {"status":"planned_locally" if planned else "removed"}


def bind_fictional_card_issue(server, deployment_root, *, catalog_followup_opt_in=False,
                               common_rehearsal=False):
    """Offer the first Beta handoff only in the distinct fictional profile."""
    from secrets import token_urlsafe
    from threading import Lock

    from haos_card_offer import inspect_card_offer
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    store,accounts = server.store,server.accounts
    require(type(common_rehearsal) is bool and not (common_rehearsal and catalog_followup_opt_in))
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

    def first_available():
        import os
        return not os.path.lexists(deployment_root/"paper-handoff.json")

    def append_predecessor():
        if not common_rehearsal or first_available():
            return None
        # The sidecar only chooses which read-only preflight to run.
        # It never authorizes or reserves a card by itself.
        from portal.storage import _private, _safe_ancestors

        try:
            selected = _portal_publication_state(deployment_root)
            if selected is None or selected[1]!="personal":
                return None
            folder = deployment_root/_PAPER_HOLDS_V1
            if folder.exists() or folder.is_symlink():
                _safe_ancestors(folder)
                _private(folder,directory=True)
                if any(p.name!=_card_hold_name(selected[0]) for p in folder.iterdir()):
                    return None
            return selected[0]
        except (OSError,ValueError,TypeError,RuntimeError):
            return None

    def available():
        return first_available() or append_predecessor() is not None

    from dataclasses import dataclass

    @dataclass(frozen=True)
    class CommonPublication:
        predecessor: str | None
        direct: bool
        renewal: tuple | None = None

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

        import os
        replacement=False
        opening_review=None
        direct = type(request) is dict and request.keys()=={"card_id","publish_common"}
        if direct:
            from functools import partial
            from distrikt.app.haos_congregation_card_sender import (
                CommonPublicationAnchorUnavailable,choose_congregation_publication_member)
            from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
            from haos_card_offer import _eligible_card

            from portal.card_diagnostics import observe_common_preflight

            with store.lock:
                with observe_common_preflight("desktop","LTM-CARD-332"):
                    require(request["publish_common"] is True and common_rehearsal)
                    if not available():
                        raise ValueError("Den eksisterende kortudlevering skal afklares, før et nyt kort kan gøres ledigt. Intet kort er reserveret.")
                    _eligible_card(store,request["card_id"])
                    require(not _paper_fence(deployment_root,request["card_id"]))
                with observe_common_preflight("desktop","LTM-CARD-335"):
                    _check_first_card_content(store,store.require("cards",request["card_id"]),common_publication=True)
            with observe_common_preflight("desktop","LTM-CARD-333"):
                approved = journal.approved_common_card_members(store,accounts,token)
                if not approved:
                    raise ValueError("Ingen eksisterende Portal-adgang kunne bruges til at gøre kortet ledigt.")
            require(active.acquire(blocking=False))
            try:
                with observe_common_preflight("desktop","LTM-CARD-334"):
                    publisher_id = _run_pending_exchange(partial(choose_congregation_publication_member,
                        approved=approved,appending=append_predecessor() is not None),deadline=monotonic()+7)
            except CommonPublicationAnchorUnavailable:
                if (os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")!="1"
                        or append_predecessor() is not None or not first_available()):
                    raise
                publisher_id=approved[0]
                replacement=True
            except (OSError,ValueError,TypeError,RuntimeError) as error:
                raise ValueError("Portal kunne ikke bekræfte den fælles kortliste. Intet kort er reserveret.") from error
            finally:
                active.release()
            require(publisher_id in approved)
            request = {"card_id":request["card_id"],"publisher_id":publisher_id}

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
                or expand or (not catalog and (first_available() or
                    (direct and append_predecessor() is not None))))
        shared = "second_publisher_id" in request
        second = request.get("second_publisher_id")
        common = direct
        predecessor = append_predecessor() if common else None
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
                require(target.card_id in _planned_portal_cards(store.require("settings","config")))
            require(not _paper_fence(deployment_root,target.card_id))
            if shared:
                if (alternate.group_id != target.group_id or alternate.workspace_revision != store.revision
                        or alternate.account_id == target.account_id):
                    raise ValueError("Vælg to forskellige brugere fra samme gruppe.")
                if target.card_id not in _planned_portal_cards(store.require("settings","config")):
                    raise ValueError("Klargør kortet i Desktop først.")
            require(target.workspace_revision == store.revision and card.get("haos_portal_hold") is None)
            if not (catalog or expand):
                _check_first_card_content(store,card)
            else:
                _portal_card_outline(card)
        if shared or common:
            from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
            from distrikt.app.haos_shared_group_sender import check_empty_shared_group_pair

            # Do not ask the operator to remove the paper card before the
            # paired Portal has proved readiness. Sending checks it again.
            if common:
                from distrikt.app.haos_congregation_card_sender import (
                    check_congregation_append_pair,check_congregation_first_offer_pair)

            unavailable = ("Portal er ikke klar til det fælles kort. Behold papirkortet i omløb."
                           if common else "Portal er ikke klar til gruppekort. Behold papirkortet i omløb.")
            if not active.acquire(blocking=False):
                raise ValueError(unavailable)
            try:
                if common:
                    from portal.card_diagnostics import observe_common_preflight

                    with observe_common_preflight("desktop","LTM-CARD-320"):
                        gate = HAOSVersionGate.load(deployment_root,role="desktop")
                    with observe_common_preflight("desktop","LTM-CARD-321"), server.portal_probe_lock:
                        pointer = read_verified_portal_pointer()

                    def check_common(link,**wire):
                        with observe_common_preflight("desktop","LTM-CARD-322"), journal.checked_live_card_target(
                                store,accounts,token,publisher_id=request["publisher_id"],gate=gate,portal_pointer=pointer,
                                deadline=wire["deadline"]) as (access,verify):
                            require((access.account_id,access.publisher_id,access.group_id,store.revision) ==
                                    (target.account_id,target.publisher_id,target.group_id,target.workspace_revision))
                            if predecessor is not None:
                                return check_congregation_append_pair(link,**wire,expected=target,
                                                                      predecessor=predecessor,recheck=verify)
                            return check_congregation_first_offer_pair(link,**wire,
                                reviewed_actor=(access.account_id,access.publisher_id,access.group_id,verify))

                    with observe_common_preflight("desktop","LTM-CARD-323"):
                        if replacement:
                            from haos_opening_renewal_review import review_replacement_common_sponsor

                            require(predecessor is None and direct)
                            opening_review=review_replacement_common_sponsor(store,accounts,journal,token,
                                expected=target,publisher_id=request["publisher_id"],gate=gate,
                                portal_pointer=pointer,deadline=monotonic()+7)
                        else:
                            observed = _run_pending_exchange(check_common,deadline=monotonic()+7)
                            require(observed is True if predecessor is not None else
                                    observed in ("empty","account_acknowledged","account_receipt_pending"))
                else:
                    require(_run_pending_exchange(check_empty_shared_group_pair,deadline=monotonic()+7) is True)
            except (OSError,ValueError,TypeError,RuntimeError) as error:
                from haos_card_authorization import ExpiredFirstCardApproval

                if isinstance(error,ExpiredFirstCardApproval):
                    raise ValueError("Den ventende kortgodkendelse er udløbet. Der er ikke reserveret et kort.") from error
                raise ValueError(unavailable) from error
            finally:
                active.release()
        preview = CommonPublication(predecessor,direct,opening_review) if predecessor is not None or direct else None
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
                **({"audience":"congregation"} if common else {}),
                **({} if direct else
                   {"group":recipient["group"]} if shared or catalog or expand else {"publisher":recipient["name"]})}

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
            common_preview = type(preview) is CommonPublication
            appending = common_preview and preview.predecessor is not None
            if preview is not None and not common_preview:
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
            require((appending and append_predecessor()==preview.predecessor) or (not appending and first_available()))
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
            common = common_preview
            if appending:
                from distrikt.app.haos_congregation_card_sender import rehearse_append_congregation_offer

                require(common and second is None)
                result = rehearse_append_congregation_offer(store,accounts,journal,token,
                    deadline=monotonic()+29,predecessor=preview.predecessor,direct_common=preview.direct,**args)
                require(result["contiguous_sequence"]==7)
                # Never replace the earlier personal card's display receipt.
                require(_paper_fence(deployment_root,target.card_id))
                if preview.direct:
                    _common_card_publication(deployment_root,target.card_id,record=True)
                return {"status":"received","members_pending":True}
            if common and preview.renewal is not None:
                from haos_opening_renewal_review import publish_with_replacement_common_sponsor

                require(preview.direct)
                result=publish_with_replacement_common_sponsor(store,accounts,journal,token,
                    publisher_id=publisher_id,expected=target,gate=gate,portal_pointer=pointer,
                    review=preview.renewal,deadline=monotonic()+22)
                require(result["contiguous_sequence"]==5)
            elif common:
                from distrikt.app.haos_congregation_card_sender import rehearse_first_congregation_offer

                result = rehearse_first_congregation_offer(store,accounts,journal,token,
                                                           deadline=monotonic()+14,direct_common=common_preview and preview.direct,**args)
                require(result["contiguous_sequence"] == 4)
            elif second is None:
                result = issue_one_fictional_card(store,accounts,journal,token,deadline=monotonic()+22,**args)
                import os
                require(result["contiguous_sequence"] in ((4,5) if
                    os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1" else (4,)))
            else:
                result = issue_one_fictional_group_card(store,accounts,journal,token,second_id=second,
                                                       deadline=monotonic()+27,**args)
                require(result["contiguous_sequence"] == 5)
            _remember_confirmed_publication(deployment_root,target.card_id,group=second is not None,
                                            congregation=common)
            if common:
                from distrikt.app.haos_congregation_card_sender import rehearse_sync_congregation_members

                try:
                    members = rehearse_sync_congregation_members(store,accounts,journal,token,gate=gate,
                                  portal_pointer=pointer,deadline=monotonic()+12)
                except (OSError,ValueError,TypeError,RuntimeError):
                    # An acknowledged publication stays acknowledged. Retry
                    # membership separately, never send the held card twice.
                    members = {"up_to_date":False}
                return {"status":"received","members_pending":not members["up_to_date"]}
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
            from haos_card_authorization import ExpiredFirstCardApproval

            if not held and isinstance(exc, ExpiredFirstCardApproval):
                return {"status":"not_sent","reason":"first_account_expired"}
            return {"status":"receipt_unknown" if held else "not_sent"}
        finally:
            active.release()

    server.haos_card_plan_save = lambda token, data: _save_portal_card_plan(
        store,accounts,deployment_root,token,data)
    server.haos_card_plan_ids = lambda: _planned_portal_cards(store.require("settings","config"))
    server.haos_card_offer_preview,server.haos_card_offer_issue = prepare,send
    server.haos_card_offer_available = first_available
    server.haos_common_publication_available = lambda: common_rehearsal and available()
    server.haos_catalog_issue_available = lambda:catalog_ready() is not None
    if catalog_followup_opt_in:
        server.haos_catalog_owner_paired_admin = True
        from haos_card_offer import probe_normal_catalog_setup_preview

        server.haos_catalog_setup_review_probe = lambda token,**picked: probe_normal_catalog_setup_preview(
            server,journal,token,**picked)
    store._haos_catalog_publication_state = lambda card_id:catalog_publication_state(deployment_root,card_id)
