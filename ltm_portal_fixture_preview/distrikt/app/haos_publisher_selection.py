"""One local, administrator-selected candidate for a Portal invitation."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
import secrets
from sqlite3 import Error as SQLiteError
from threading import RLock
import time

from profile_accounts import ProfileAccounts
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment

RIGHTS = frozenset(("settings.manage", "users.manage", "roles.manage", "publishers.view"))


def is_invitation_mail_submit(request):
    if type(request) is not dict:
        return False
    return request.keys()-{"presentation"} in ({"confirmation","recipient"},
                                               {"confirmation","recipient","activate"})


@dataclass(frozen=True)
class PublisherSelection:
    installation: str
    actor: str
    actor_revision: int
    publisher_id: str
    name: str
    group: str
    portal_role: str = "publisher"
    fictional_workspace: bool = False

    @property
    def mail_eligible(self):
        # Ordinary labels are permitted only on a server-recognized Beta profile.
        # Keep the older explicitly fictional fixture lane working unchanged.
        return self.portal_role == "publisher" and (self.fictional_workspace is True
                or (self.name.startswith("TEST-") and self.group.startswith("TEST-")))

    @property
    def reset_mail_eligible(self):
        # Staff can only replace an already approved account. The separate
        # reviewed staff lane retains its existing labels and role checks.
        return self.fictional_workspace is True and (self.mail_eligible or (
            self.portal_role in ("group_assistant","group_overseer")
            and self.name.startswith("TEST-") and self.group.startswith("TEST-")))

    def preview(self):
        # The browser only sees what is necessary to confirm the selection.
        result = {"publisher_id": self.publisher_id, "name": self.name, "group": self.group,
                  "origin": BETA_ORIGIN, "status": "preview_only"}
        if self.portal_role in ("group_assistant", "group_overseer"):
            result["portal_role"] = self.portal_role
        return result


def _reviewed_fictional_workspace(store):
    from haos_normal_desktop_issue import _fictional_source
    from portal.haos_deployment import isolated_owned_login_image
    from portal.haos_pair_setup import DESKTOP

    return not isolated_owned_login_image() and _fictional_source(store, DESKTOP)


def reviewed_portal_role(store, row):
    """Only the normal, explicitly approved fictional workspace can assign staff."""
    if (row is None or not _reviewed_fictional_workspace(store)
            or not row.get("name", "").startswith("TEST-") or not row.get("group", "").startswith("TEST-")):
        return "publisher"
    return {"assistant": "group_assistant", "overseer": "group_overseer"}.get(
        row.get("group_role"), "publisher")


@contextmanager
def verified_selection(store, accounts, token, settings, request, *, extra_rights=frozenset()):
    """Use current local records and rights. Never grant a Portal account."""
    if (type(accounts) is not ProfileAccounts or accounts.root.resolve() != store.root.resolve()
            or type(settings) is not HAOSDeployment or settings.role != "desktop"):
        raise PermissionError()
    if type(request) is not dict or set(request) != {"publisher_id"}:
        raise ValueError("Vælg præcis én forkynder.")
    selected = request["publisher_id"]
    if type(selected) is not str or not selected or len(selected) > 100:
        raise ValueError("Vælg en eksisterende forkynder.")
    with accounts.authorized_session(token) as admin, store.lock:
        if admin["desk_only"] or not (RIGHTS | extra_rights) <= admin["permissions"]:
            raise PermissionError()
        config = store.get("settings", "config") or {}
        if config.get("portal_opt_in") is not True or config.get("portal_browser_origin") != BETA_ORIGIN:
            raise PermissionError()
        row = store.get("publishers", selected)
        if row is None or row.get("id") != selected or not row.get("name") or not row.get("group"):
            raise ValueError("Forkynderen skal være aktiv og høre til en tjenestegruppe.")
        yield PublisherSelection(settings.installation, admin["id"], admin["revision"],
                                  selected, row["name"], row["group"], reviewed_portal_role(store, row),
                                  fictional_workspace=_reviewed_fictional_workspace(store))


def select_publisher(store, accounts, token, settings, request):
    with verified_selection(store, accounts, token, settings, request) as selection:
        return selection


def _invite_mail_context(store, selection):
    """Use only the selected group's approved contact roles, not recipient data."""
    from portal.haos_invite_mail import InviteContact, InviteMailContext
    from publisher_data import normalize_contact_phone

    if not selection.fictional_workspace:
        return InviteMailContext()

    def contact(row):
        phone = row.get("contact_phone") or ""
        try:
            phone = normalize_contact_phone(phone)
        except ValueError:
            phone = ""
        return InviteContact(row.get("name") or "",phone)

    rows = store.all("publishers")
    same_group = [row for row in rows if row.get("group") == selection.group and row.get("group_role") == "overseer"]
    territory = [row for row in rows if row.get("group_role") == "territory_servant"]
    # Don't guess who to list if the group's contact assignment is ambiguous.
    overseer = contact(same_group[0]) if len(same_group) == 1 else None
    servants = tuple(map(contact,territory)) if 0 < len(territory) <= 2 else ()
    return InviteMailContext(store.require("settings","config").get("congregation") or "",overseer,servants)


def _remember_invitation_contact(store, accounts, token, settings, selected, previous, recipient):
    """Save a reviewed recipient locally without overwriting a newer edit."""
    from publisher_data import normalize_contact_email

    try:
        address = normalize_contact_email(recipient)
        with verified_selection(store, accounts, token, settings, {"publisher_id": selected.publisher_id},
                                extra_rights=frozenset(("publishers.manage", "publishers.phone"))) as current:
            if current != selected:
                return False
            row = store.require("publishers", selected.publisher_id)
            saved = row.get("contact_email", "")
            if saved == address:
                return True
            if saved != previous:
                return False
            store.mutate("publisher.save", {"id": row["id"], "name": row["name"], "contact_email": address})
            return True
    except (OSError, ValueError, RuntimeError, SQLiteError):
        # The provider may already have accepted the email. Never retry a send
        # on a local write failure or disclose the address in its error.
        return False


def send_reviewed_device_invitation(journal, store, accounts, session, selection, recipient, *, mailer):
    """Send only for an already reviewed recipient and committed paired handoff."""
    from portal.access_policy import require
    from portal.haos_peer_transport import EnrollmentDelivery, read_verified_device_invitation_receiver
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer
    from time import monotonic

    require(type(selection) is PublisherSelection and selection.fictional_workspace is True
            and selection.mail_eligible and mailer.reviewed_address is True)
    mailer.authorize(recipient)
    peer=read_verified_device_invitation_receiver()
    if peer is None:
        return {"status":EnrollmentDelivery.NOT_SENT.value}
    require(type(peer) is tuple and len(peer)==2 and type(peer[1]) is VersionPointer and peer[1].role=="portal")
    identity,pointer=peer
    gate=HAOSVersionGate.load(journal.root,role="desktop")
    decision=journal.approve_device_invitation(store,accounts,session,expected=selection,
        portal_identity=identity,gate=gate,read_portal=lambda:pointer,deadline=monotonic()+6)
    result=journal.deliver_device_invitation(store,accounts,session,expected=selection,decision=decision)
    if type(result) is not tuple:
        return {"status":(result if type(result) is EnrollmentDelivery else EnrollmentDelivery.RECEIPT_UNKNOWN).value}
    account,handoff=result
    require(account==decision.account_id)
    with verified_selection(store,accounts,session,journal.settings,{"publisher_id":selection.publisher_id}) as current:
        require(current==selection)
        context=_invite_mail_context(store,current)
    status=mailer.send(handoff,account,recipient,context=context,extra_device=True)
    return {"status":status}


class SelectionConfirmation:
    """One-use preview bound to the same current local administrator session."""

    def __init__(self, *, approve=None, deliver=None, mail=None, mail_activation=False, device_mail=None, monotonic=time.monotonic):
        if deliver is not None and not callable(approve):
            raise ValueError("Delivery requires an approval provider")
        self._approve = approve
        self._deliver = deliver
        self._mail = mail
        self._device_mail = device_mail
        self.mail_activation = mail is not None and mail_activation
        self._tick = monotonic
        self._lock = RLock()
        self._pending = {}

    @classmethod
    def for_peer(cls, journal, store, accounts, *, mailer=None, mail_activation=False, device_mail=False):
        """Compose the Desktop confirmation with its guarded peer adapter."""
        def mail(token, selected, recipient, *, reset=False, activate=False, presentation=None):
            if activate and journal.local_access_stage(
                    store, accounts, token, expected=selected) not in ("ready","unapproved"):
                raise PermissionError()
            approval = journal.approve_peer(store, accounts, token, expected=selected, for_mail=True,
                                            **({"reset":True} if reset else {}))
            # The pinned paired endpoint releases a handoff only after a new
            # enrollment commit, never via an account ID supplied by the UI.
            result = journal.deliver_peer(store, accounts, token, expected=selected,
                                          approval=approval, mail_handoff=True)
            if type(result) is not tuple:
                return {"status": result.value}
            account, handoff = result
            with verified_selection(store, accounts, token, journal.settings,
                                    {"publisher_id": selected.publisher_id}) as current:
                if current != selected:
                    raise PermissionError()
                mail_context = _invite_mail_context(store,current)
                remember_contact = mailer.reviewed_address and not reset
                if remember_contact:
                    previous_contact = (store.get("publishers", selected.publisher_id) or {}).get("contact_email", "")
            status = mailer.send(handoff, account, recipient, context=mail_context,
                                 **({"presentation":presentation} if presentation is not None else {}))
            with verified_selection(store, accounts, token, journal.settings,
                                    {"publisher_id": selected.publisher_id}) as current:
                if current != selected:
                    raise PermissionError()
            # The mailer sends only to its configured test inbox. This response
            # is for the authenticated admin, not logs, local storage or URLs.
            receipt = {"status": status, "code": handoff["code"], "expires_at": handoff["expires_at"]}
            if remember_contact and status == "mail_accepted":
                receipt["contact_saved"] = _remember_invitation_contact(
                    store, accounts, token, journal.settings, selected, previous_contact, recipient)
            if activate and status == "mail_accepted":
                # No retry: the guarded write or its independent witness may
                # already have committed. Report only positively acknowledged access.
                try:
                    changed = _record_checked_publisher_access(journal, store, accounts, token,
                                                               expected=selected, enable=True)
                    receipt["activation"] = "enabled" if changed.enabled else "unconfirmed"
                except (OSError, ValueError, RuntimeError, SQLiteError):
                    receipt["activation"] = "unconfirmed"
            return receipt

        def extra_mail(token, selected, recipient):
            return send_reviewed_device_invitation(journal,store,accounts,token,selected,recipient,mailer=mailer)

        return cls(
            device_mail=extra_mail if device_mail is True and mailer is not None and mailer.reviewed_address else None,
            mail=(mailer, mail) if mailer is not None else None,
            mail_activation=mail_activation,
            approve=lambda token, selected: journal.approve_peer(
                store, accounts, token, expected=selected),
            deliver=lambda token, selected, approval: journal.deliver_peer(
                store, accounts, token, expected=selected, approval=approval),
        )

    def can_reset(self, selection):
        return bool(self._mail is not None and selection.reset_mail_eligible
                    and self._mail[0].reviewed_address)

    def can_add_device(self, selection):
        return bool(self._device_mail is not None and self._mail is not None and self._mail[0].reviewed_address
                    and selection.fictional_workspace is True and selection.mail_eligible)

    def prepare(self, session, selection, *, reset=False, extra_device=False):
        if extra_device and (reset or not self.can_add_device(selection)):
            raise PermissionError()
        if reset and not self.can_reset(selection):
            raise PermissionError()
        result = selection.preview()
        if reset:
            result["reset"] = True
        if extra_device:
            result["extra_device"] = True
        if self._approve is None:
            return result
        with self._lock:
            now = self._tick()
            self._pending = {key: value for key, value in self._pending.items() if value[2] > now}
            if len(self._pending) >= 32:
                raise ValueError("For mange åbne forhåndsvisninger. Prøv igen.")
            permit = secrets.token_urlsafe(24)
            self._pending[permit] = (session, selection, now+60, None, reset, extra_device)
        if reset or self._test_mail_target(selection):
            mailer = self._mail[0] if self._mail is not None else None
            if mailer is None or not mailer.reviewed_address:
                result["mail_recipients"] = mailer.choices() if mailer is not None else []
            elif selection.fictional_workspace is True:
                result["review_mail_address"] = True
        return dict(result, confirmation=permit, delivery=True) if self._deliver else dict(result, confirmation=permit)

    @staticmethod
    def _test_mail_target(selection):
        # Do not expose or store contact records from the publisher register.
        return selection.mail_eligible

    def commit(self, session, request):
        if (self._approve is None or type(request) is not dict
                or (not is_invitation_mail_submit(request) and request.keys() not in
                    ({"confirmation"}, {"confirmation","review_recipient"}))
                or type(request["confirmation"]) is not str):
            raise PermissionError()
        permit = request["confirmation"]
        with self._lock:
            item = self._pending.get(permit)
            if item is None or item[0] != session or item[2] <= self._tick():
                raise PermissionError()
            if "presentation" in request:
                from portal.haos_invite_mail import invitation_presentation
                if item[4] or item[5]:
                    raise PermissionError()
                invitation_presentation(request["presentation"])
            if "activate" in request and (request["activate"] is not True
                    or not self.mail_activation or item[4] or item[5]):
                raise PermissionError()
            if "review_recipient" in request:
                if (self._mail is None or not (self.can_reset(item[1]) if item[4] else self._test_mail_target(item[1]))
                        or not self._mail[0].reviewed_address or item[1].fictional_workspace is not True
                        or item[3] is not None or (item[5] and not self.can_add_device(item[1]))):
                    raise PermissionError()
                recipient = request["review_recipient"]
                self._mail[0].authorize(recipient)
                reviewed = secrets.token_urlsafe(24)
                self._pending.pop(permit)
                self._pending[reviewed] = (*item[:3], recipient, *item[4:])
                return {"status": "recipient_reviewed", "confirmation": reviewed, "recipient": recipient}
            self._pending.pop(permit)
        if "recipient" in request:
            if self._mail is None or not (self.can_reset(item[1]) if item[4] else self._test_mail_target(item[1])):
                raise PermissionError()
            recipient = request["recipient"]
            self._mail[0].authorize(recipient)
            if self._mail[0].reviewed_address and item[3] != recipient:
                raise PermissionError()
            if item[5]:
                if item[3] != recipient or not self.can_add_device(item[1]):
                    raise PermissionError()
                return self._device_mail(session,item[1],recipient)
            if item[4]:
                if item[3] != recipient or not self.can_reset(item[1]):
                    raise PermissionError()
                return self._mail[1](session, item[1], recipient, reset=True)
            kwargs = {key:request[key] for key in ("activate","presentation") if key in request}
            return self._mail[1](session, item[1], recipient, **kwargs)
        if item[3] is not None or item[4] or item[5]:
            raise PermissionError()
        approval = self._approve(session, item[1])
        if self._deliver is None:
            return {"status":"saved_locally"}
        from portal.haos_peer_transport import EnrollmentDelivery

        # No retry: a lost response may follow a committed Portal write.
        outcome = self._deliver(session, item[1], approval)
        if type(outcome) is not EnrollmentDelivery:
            outcome = EnrollmentDelivery.RECEIPT_UNKNOWN
        return {"status": outcome.value}



class ReviewedGroupMailConfirmation:
    """One-use address review for a specific already-reviewed group move.

    The caller must obtain the selection and wake from the current authenticated
    Desktop and witnessed group journal, never from browser-provided IDs.
    This object only approves an address; it cannot issue or send a code.
    """

    def __init__(self, *, monotonic=time.monotonic):
        self._tick = monotonic
        self._pending = {}
        self._lock = RLock()

    @staticmethod
    def _checked(session, selection, wake, mailer, recipient):
        from portal.haos_invite_mail import BetaInviteMail
        from portal.haos_peer_transport import ReviewedGroupWake

        if (type(session) is not str or not session
                or type(selection) is not PublisherSelection or not selection.mail_eligible
                or selection.fictional_workspace is not True
                or type(wake) is not ReviewedGroupWake or type(mailer) is not BetaInviteMail):
            raise PermissionError()
        wake.body()
        mailer.authorize(recipient)
        return (session,selection,wake,mailer,recipient)

    def prepare(self, session, selection, wake, mailer, recipient):
        reviewed = self._checked(session,selection,wake,mailer,recipient)
        with self._lock:
            now = self._tick()
            self._pending = {key: item for key,item in self._pending.items() if item[0] > now}
            if len(self._pending) >= 32:
                raise ValueError("For mange åbne mailgodkendelser. Prøv igen.")
            confirmation = secrets.token_urlsafe(24)
            self._pending[confirmation] = (now+60,reviewed)
        return {"status":"group_transfer_recipient_reviewed","confirmation":confirmation,
                "recipient":recipient}

    def consume(self, session, selection, wake, mailer, recipient, confirmation):
        reviewed = self._checked(session,selection,wake,mailer,recipient)
        if type(confirmation) is not str or len(confirmation) != 32:
            raise PermissionError()
        with self._lock:
            item = self._pending.get(confirmation)
            if item is None or item[0] <= self._tick() or item[1] != reviewed:
                raise PermissionError()
            self._pending.pop(confirmation)
        return recipient


@contextmanager
def _available_portal_lock(lock):
    # HTTP already holds the account lock. A background probe may need it.
    if not lock.acquire(blocking=False):
        raise ValueError("En forbindelsestest kører allerede.")
    try:
        yield
    finally:
        lock.release()


def _record_checked_publisher_access(journal, store, accounts, token, *, expected, enable):
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    gate = HAOSVersionGate.load(journal.root,role="desktop")
    pointer = read_verified_portal_pointer()
    if type(pointer) is not VersionPointer or pointer.role != "portal":
        raise ValueError("Portal kunne ikke bekræfte den aktuelle version. Adgangen er ikke ændret.")
    return journal.record_portal_access(store,accounts,token,expected=expected,
        enable=enable,gate=gate,read_portal=lambda:pointer,deadline=time.monotonic()+6)


def check_publisher_withdrawal(journal,store,accounts,token,*,expected,lock):
    """Recheck the saved Desktop deny against the current independently verified pair."""
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer
    from portal.access_policy import AccessDenied
    from sqlite3 import Error as SQLiteError

    with _available_portal_lock(lock):
        saved=journal.local_withdrawal_evidence(store,accounts,token,expected=expected)
        if saved is None:
            return {"status":"withdrawal_not_recorded"}
        try:
            gate=HAOSVersionGate.load(journal.root,role="desktop")
            pointer=read_verified_portal_pointer()
            if type(pointer) is not VersionPointer or pointer.role!="portal":
                return {"status":"withdrawal_unconfirmed"}
            observed=journal.read_portal_access(store,account_id=saved[0],gate=gate,
                                             read_portal=lambda:pointer,deadline=time.monotonic()+6)
        except (AccessDenied,OSError,ValueError,TypeError,RuntimeError,SQLiteError):
            return {"status":"withdrawal_unconfirmed"}
        current=journal.local_withdrawal_evidence(store,accounts,token,expected=expected)
        if (current!=saved or observed is None or observed.enabled is not False
                or (observed.account_id,observed.publisher_id,observed.group_id,observed.revision)!=saved):
            return {"status":"withdrawal_unconfirmed"}
        return {"status":"withdrawal_witnessed"}


def guarded_publisher_access(journal, store, accounts, token, request, *, lock):
    """Manual access decision or a separate, read-only recheck of a saved withdrawal."""
    if (type(request) is dict and request.keys()=={"publisher_id","check_withdrawal"}
            and request["check_withdrawal"] is True):
        selected=select_publisher(store,accounts,token,journal.settings,{"publisher_id":request["publisher_id"]})
        return check_publisher_withdrawal(journal,store,accounts,token,expected=selected,lock=lock)
    if (type(request) is not dict or set(request) != {"publisher_id","enabled"}
            or type(request["enabled"]) is not bool):
        raise ValueError("Vælg én forkynder og en adgangshandling.")
    expected = select_publisher(store,accounts,token,journal.settings,
                                {"publisher_id":request["publisher_id"]})
    with _available_portal_lock(lock):
        changed = _record_checked_publisher_access(journal, store, accounts, token,
                                                   expected=expected, enable=request["enabled"])
    return {"status":"enabled" if changed.enabled else "disabled"}


def _handle_reviewed_transfer_mail(store, token, request, actual, wake, *,
                                   journal, portal, revalidate, permits, mailer, request_handoff):
    """Review or send exactly one code, never expose the handoff to the browser."""
    from portal.haos_version_gate import VersionPointer

    desktop=journal.pointer()
    if revalidate(desktop,portal,time.monotonic()+3) is not True:
        raise PermissionError()
    recipient=request["recipient"]
    if request.get("review_transfer_mail") is True:
        return permits.prepare(token,actual,wake,mailer,recipient)
    recipient=permits.consume(token,actual,wake,mailer,recipient,request["confirmation"])
    receipt=request_handoff(store,wake,stage="issue_mail_handoff",revalidate=revalidate)
    if (type(receipt) is not dict or receipt.keys()!={"status","portal","private_handoff"}
            or receipt["status"]!="reviewed_transfer_mail_handoff_issued"):
        print("LTM-GROUP-MAIL-CHECKPOINT desktop private-handoff-unconfirmed",flush=True)
        return {"status":"group_transfer_mail_unconfirmed"}
    after=VersionPointer("portal",**receipt["portal"])
    if after.revision!=portal.revision+1 or revalidate(desktop,after,time.monotonic()+3) is not True:
        print("LTM-GROUP-MAIL-CHECKPOINT desktop owner-recheck-unconfirmed",flush=True)
        return {"status":"group_transfer_mail_unconfirmed"}
    result=mailer.send(receipt["private_handoff"],wake.account,recipient,
                       context=_invite_mail_context(store,actual),group_transfer=True)
    return {"status":result}


def guarded_group_intent(journal, store, accounts, token, request, *, lock, mail_state=None):
    from portal.haos_peer_transport import (GroupIntentQuery,ReviewedGroupWake,
        read_verified_portal_pointer,wake_reviewed_group_intent,request_reviewed_group_ib_fence,_request_reviewed_retired_stage)
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    intent_shape=({"publisher_id","target_group"},{"publisher_id","target_group","review"})
    target_shape=({"publisher_id","target_review"},{"publisher_id","target_review","review"})
    post_fields={"stage_adopt_retirement":"adopt_retirement","stage_prepare_target":"prepare_target",
                 "stage_issue_handoff":"issue_handoff","stage_key_offer":"key_offer","stage_key_ack":"key_ack",
                 "send_transfer_mail":"issue_mail_handoff","review_transfer_mail":"issue_mail_handoff"}
    phases=frozenset(("stage_wake","stage_ib_fence","stage_prepare_first_card_account","stage_card_fence","stage_joined_drain","stage_retire_old","stage_prospective_sides","stage_disabled_target","stage_active_target_cards","stage_publish_target",*post_fields))
    mail_actions={"review_transfer_mail","send_transfer_mail"}
    phase_shapes=tuple({"publisher_id",phase} for phase in phases-mail_actions)
    mail_shapes=({"publisher_id","review_transfer_mail","recipient"},
                 {"publisher_id","send_transfer_mail","recipient","confirmation"})
    if (type(request) is not dict or set(request) not in (*intent_shape,*target_shape,*phase_shapes,*mail_shapes)
            or ("review" in request and type(request["review"]) is not dict)
            or any(request[key] is not True for key in request.keys() & (phases|{"target_review"}))):
        raise PermissionError()
    with verified_selection(store,accounts,token,journal.settings,{"publisher_id":request["publisher_id"]},
                            extra_rights=frozenset(("publishers.manage",))) as actual:
        if not actual.fictional_workspace or actual.portal_role != "publisher":
            raise PermissionError()
    with ExitStack() as probe:
        probe.enter_context(_available_portal_lock(lock))
        if request.keys() & mail_actions:
            from portal.haos_invite_mail import BetaInviteMail

            if not callable(mail_state):
                raise PermissionError()
            mail_permits,mailer=mail_state()
            if type(mail_permits) is not ReviewedGroupMailConfirmation or type(mailer) is not BetaInviteMail:
                raise PermissionError()
            mailer.authorize(request["recipient"])
        gate = HAOSVersionGate.load(journal.root,role="desktop")
        portal = read_verified_portal_pointer()
        if type(portal) is not VersionPointer or portal.role != "portal":
            raise PermissionError()
        fields=dict(local_id=request["publisher_id"],review=request.get("review"),
                    gate=gate,read_portal=lambda:portal,deadline=time.monotonic()+6)
        if request.keys() & phases:
            saved=journal.read_publisher_group_intent(local_id=fields["local_id"],gate=gate,
                                                      read_portal=fields["read_portal"],deadline=fields["deadline"])
            if saved is None:
                raise PermissionError()
            query=GroupIntentQuery(saved.publisher_id,saved.old_group_id,saved.access_revision,saved.target_group).checked()
            wake=ReviewedGroupWake(saved.account_id,query,saved.desktop_revision+1)
            post=next((stage for field,stage in post_fields.items() if request.get(field) is True),None)
            prospective=bool(request.keys() & {"stage_prospective_sides","stage_disabled_target","stage_active_target_cards","stage_publish_target"})

            def revalidate(current,remote,deadline):
                with verified_selection(store,accounts,token,journal.settings,{"publisher_id":saved.local_id},
                                        extra_rights=frozenset(("publishers.manage",))) as owner:
                    if owner!=actual or journal.pointer()!=current:
                        raise PermissionError()
                    member=journal.read_portal_access(store,account_id=saved.account_id,gate=gate,
                                                    read_portal=lambda:remote,deadline=deadline)
                    if post is None and not prospective:
                        return journal.verified_group_intent_revision(store,account=saved.account_id,query=query,
                            member=member,current=current)==wake.intent_revision
                    retired=journal.verified_group_retirement(account=saved.account_id,query=query,member=member,current=current)
                    if post!="adopt_retirement":
                        target=journal.verified_reviewed_group_target(store,account=saved.account_id,query=query,
                                                                    member=member,current=current)
                        if post=="key_ack" or prospective:
                            journal.verified_pending_group_remap(account=saved.account_id,target=target,
                                                                revision=member.revision,current=current)
                    return retired>=wake.intent_revision
            if prospective:
                from distrikt.app.haos_reviewed_card_sender import stage_reviewed_transfer_sides

                return stage_reviewed_transfer_sides(store,owner=journal,wake=wake,desktop=journal.pointer(),
                    portal=portal,gate=gate,revalidate=revalidate,deadline=fields["deadline"],
                    disabled_owner=(accounts,token,saved.local_id) if request.get("stage_disabled_target") is True else None,
                    active_owner=(accounts,token,saved.local_id) if request.keys() & {"stage_active_target_cards","stage_publish_target"} else None,
                    terminal=request.get("stage_publish_target") is True)
            if post=="issue_mail_handoff":
                return _handle_reviewed_transfer_mail(store,token,request,actual,wake,
                    journal=journal,portal=portal,revalidate=revalidate,permits=mail_permits,mailer=mailer,
                    request_handoff=_request_reviewed_retired_stage)
            if post is not None:
                receipt=_request_reviewed_retired_stage(store,wake,stage=post,revalidate=revalidate)
                return {"status":receipt["status"] if receipt is not None else "retired_stage_unconfirmed"}
            if request.get("stage_joined_drain") is True or request.get("stage_retire_old") is True:
                from distrikt.app.haos_reviewed_card_sender import prepare_or_retire_reviewed_group

                desktop=journal.pointer()
                retire=request.get("stage_retire_old") is True
                def drain(deadline):
                    return prepare_or_retire_reviewed_group(store,accounts,token,owner=journal,local_id=saved.local_id,
                        wake=wake,desktop=desktop,portal=portal,revalidate=revalidate,gate=gate,
                        deadline=deadline,retire=retire)

                result=drain(fields["deadline"])
                if retire or result!={"status":"old_group_obligations_pending","cards_pending":True,"ib_pending":False}:
                    return result
                from distrikt.app.haos_reviewed_card_return import reconcile_return_for_group

                # The live V1 scope broker must be free while the stock V2
                # closure validates the old publisher on the paired link.
                probe.close()
                end=time.monotonic()+12
                def check_owner():
                    if not revalidate(desktop,portal,end):
                        raise PermissionError()

                if not reconcile_return_for_group(wake=wake,root=journal.root,recheck=check_owner,deadline=end):
                    return result
                with _available_portal_lock(lock):
                    check_owner()
                    return drain(time.monotonic()+6)
            if request.get("stage_prepare_first_card_account") is True:
                from distrikt.app.haos_reviewed_card_sender import prepare_first_reviewed_card_account

                desktop=journal.pointer()
                # As in stock card issue, Portal will independently ask the
                # normal account worker to read live v1 membership twice.
                # That worker cannot perform its approved query under this lock.
                probe.close()
                return prepare_first_reviewed_card_account(store,accounts,token,journal=journal,local_id=saved.local_id,
                    wake=wake,desktop=desktop,portal=portal,gate=gate,revalidate=revalidate,deadline=fields["deadline"])
            if request.get("stage_card_fence") is True:
                from distrikt.app.haos_reviewed_card_sender import fence_reviewed_group_cards

                receipt=fence_reviewed_group_cards(store,wake=wake,desktop=journal.pointer(),portal=portal,
                                                   revalidate=revalidate,deadline=fields["deadline"])
                return {"status":"old_card_admissions_fenced","obligations_pending":
                    receipt["cards_pending"] or receipt["card_ib_pending"]}
            if request.get("stage_ib_fence") is True:
                receipt=request_reviewed_group_ib_fence(store,wake,revalidate=revalidate)
                return {"status":"pilot_ib_admission_fenced" if receipt is not None else "pilot_ib_fence_unconfirmed"}
            ready=wake_reviewed_group_intent(store,wake,revalidate=revalidate)
            return {"status":"intent_scope_exchanged" if ready else "intent_scope_unconfirmed"}

        if request.get("target_review") is True:
            return journal.review_quarantined_group_target(store,accounts,token,**fields)
        return journal.publisher_group_intent(store,accounts,token,target_group=request["target_group"],**fields)


def guarded_last_sign_in(journal, store, accounts, token, expected, *, lock):
    """Fetch exact current Portal metadata only for the existing admin preview."""
    from portal.haos_peer_transport import read_portal_last_sign_in
    from portal.haos_version_gate import HAOSVersionGate

    with _available_portal_lock(lock):
        member = journal.admin_activity_target(store,accounts,token,expected=expected)
        if member is None:
            return None
        gate = HAOSVersionGate.load(journal.root,role="desktop")

        def recheck(portal_pointer, deadline):
            current = journal.admin_activity_target(store,accounts,token,expected=expected)
            if current != member:
                return None
            return journal.read_portal_access(store,account_id=member.account_id,gate=gate,
                                             read_portal=lambda:portal_pointer,deadline=deadline)
        return read_portal_last_sign_in(member,recheck)


def bind_haos_publisher_selection(server, deployment_root):
    """Connect the existing administrator UI only for the paired HAOS launcher."""
    from haos_publisher_approvals import DesktopPublisherApprovals

    store, accounts = server.store, server.accounts
    version_file = deployment_root / "beta-data-version.json"
    guarded = os.path.lexists(version_file)

    def save_only(token, expected):
        # If a version gate is configured after startup, do not silently
        # create unguarded approvals; restart to enable the proper route.
        if os.path.lexists(version_file):
            raise PermissionError()
        return DesktopPublisherApprovals(deployment_root).approve(store, accounts, token, expected=expected)

    confirm = SelectionConfirmation()
    transfer_mail_permits = ReviewedGroupMailConfirmation()
    mail_settings = getattr(server,"haos_beta_invitation_settings",None)
    mail_admin = None
    group_intent = None
    access = None
    path = deployment_root / "desktop-approvals" / "approvals.sqlite3"
    if path.is_file():
        if guarded:
            from portal.haos_version_gate import HAOSVersionGate

            try:
                HAOSVersionGate.load(deployment_root, role="desktop")
                journal = DesktopPublisherApprovals(deployment_root)
            except (OSError, ValueError):
                # Desktop remains usable, with no confirmation action offered.
                pass
            else:
                def current_confirmation():
                    mailer = getattr(server,"haos_beta_invitation_mailer",None)
                    if mail_settings is not None:
                        try:
                            mailer = mail_settings.mailer()
                        except (OSError,ValueError,TypeError):
                            mailer = None
                    return SelectionConfirmation.for_peer(journal,store,accounts,mailer=mailer,mail_activation=True,
                        device_mail=getattr(server,"haos_beta_extra_device_invitations",False) is True)

                confirm = current_confirmation()

                def manage_mail(token, request):
                    nonlocal confirm, transfer_mail_permits
                    if type(request) is not dict:
                        raise PermissionError()
                    action = request.get("action")
                    if (type(action) is not str
                            or set(request) != ({"action","key"} if action == "configure" else {"action"})):
                        raise PermissionError()
                    with _available_portal_lock(server.portal_probe_lock):
                        with accounts.authorized_session(token) as admin,store.lock:
                            cfg = store.require("settings","config")
                            if (admin["desk_only"] or not RIGHTS <= admin["permissions"]
                                    or cfg.get("portal_opt_in") is not True
                                    or cfg.get("portal_browser_origin") != BETA_ORIGIN
                                    or not _reviewed_fictional_workspace(store)):
                                raise PermissionError()
                            if action == "status":
                                return mail_settings.state()
                            if action not in ("use_existing","pause","resume","configure"):
                                raise PermissionError()
                            # Invalidate every existing confirmation before a storage write.
                            confirm = SelectionConfirmation.for_peer(journal,store,accounts)
                            transfer_mail_permits = ReviewedGroupMailConfirmation()
                            handlers = {"use_existing":mail_settings.adopt_legacy,
                                        "pause":mail_settings.pause,"resume":mail_settings.resume,
                                        "configure":lambda:mail_settings.configure(request["key"])}
                            try:
                                result = handlers[action]()
                            finally:
                                confirm = current_confirmation()
                            return result

                if mail_settings is not None:
                    mail_admin = manage_mail
                def group_intent(token, request):
                    return guarded_group_intent(journal,store,accounts,token,request,lock=server.portal_probe_lock,
                        mail_state=lambda:(transfer_mail_permits,confirm._mail[0] if confirm._mail else None))
                access = lambda token, request: guarded_publisher_access(
                    journal,store,accounts,token,request,lock=server.portal_probe_lock)
        else:
            confirm = SelectionConfirmation(approve=save_only)

    def preview(token, request):
        settings = HAOSDeployment.load(deployment_root, role="desktop")
        reset = type(request) is dict and set(request) == {"publisher_id","reset"} and request["reset"] is True
        extra_device = type(request) is dict and set(request)=={"publisher_id","extra_device"} and request["extra_device"] is True
        selected = select_publisher(store, accounts, token, settings,
                                    {"publisher_id":request["publisher_id"]} if reset or extra_device else request)
        stage,last_approval = (journal.local_access_summary(store,accounts,token,expected=selected)
                               if access is not None else (None,None))
        # A normal invitation cannot undo a deny. Only an expressly
        # reviewed mail reset advances the witnessed membership revision.
        can_reset = stage in ("enabled","disabled") and confirm.can_reset(selected)
        can_add_device=stage=="enabled" and confirm.can_add_device(selected)
        if (reset and not can_reset) or (extra_device and not can_add_device):
            raise PermissionError()
        result = selected.preview() if stage == "disabled" and not reset else confirm.prepare(
            token,selected,reset=reset,extra_device=extra_device)
        if can_add_device and not (reset or extra_device):
            result["extra_device_action"]=True
        if (not (reset or extra_device) and stage in ("ready","unapproved") and confirm.mail_activation
                and selected.mail_eligible
                and (result.get("review_mail_address") is True or result.get("mail_recipients"))):
            result["mail_send_activate"] = True
        if can_reset:
            result["reset_action"] = True
        elif (stage == "disabled" and mail_admin is not None and selected.reset_mail_eligible
                and confirm._mail is not None and not confirm._mail[0].reviewed_address):
            # Report only the actionable legacy setup state to the existing
            # authenticated administrator. This does not start a reset.
            result["reset_mail_setup_required"] = True
        if stage is not None:
            result["access_stage"] = stage
            result["access_action"] = stage != "disabled"
            if last_approval is not None:
                result["last_desktop_approval_at"] = last_approval
        if stage == "enabled" and not reset and selected.fictional_workspace is True:
            if callable(group_intent) and selected.portal_role == "publisher":
                from portal.haos_peer_transport import _group_transfer_label

                try:
                    with verified_selection(store,accounts,token,settings,{"publisher_id":selected.publisher_id},
                                            extra_rights=frozenset(("publishers.manage",))) as owner:
                        if owner==selected:
                            pending = journal.pending_group_intent_label(store,accounts,token,
                                                                         local_id=owner.publisher_id)
                            if pending is not None:
                                result["group_transfer_pending_target"] = pending
                            result["group_transfer_intent_targets"]=sorted({row["group"] for row in store.all("publishers")
                                if _group_transfer_label(row.get("group")) and row["group"]!=owner.group
                                and row.get("name")})[:64]
                except PermissionError:
                    pass
            try:
                stamp = guarded_last_sign_in(journal,store,accounts,token,selected,
                                             lock=server.portal_probe_lock)
            except (OSError,ValueError,TypeError):
                stamp = None
            if stamp is not None:
                result["last_portal_sign_in_at"] = stamp
        if stage == "disabled":
            if callable(group_intent) and not reset:
                try:
                    target=journal.quarantined_target_review_label(store,accounts,token,local_id=selected.publisher_id)
                    resumed=(journal.reviewed_target_resume_label(store,accounts,token,local_id=selected.publisher_id)
                             if target is None else None)
                    if target is not None:
                        result["group_transfer_target_review"]=target
                    if resumed is not None:
                        result["group_transfer_resume_target"]=resumed
                    if (target is not None or resumed is not None) and confirm._mail is not None:
                        mailer=confirm._mail[0]
                        result["group_transfer_mail"]={"reviewed_address":mailer.reviewed_address,
                                                        "recipients":mailer.choices()}
                except PermissionError:
                    pass
            return result
        ready = getattr(server,"haos_directory_available",None)
        if callable(ready) and ready():
            if selected.portal_role in ("group_assistant","group_overseer"):
                # This preference is omitted from /api/state. Return only the
                # authorized selected group's limit, not the full group map.
                with verified_selection(store,accounts,token,settings,
                        {"publisher_id":selected.publisher_id}) as current:
                    if current != selected:
                        raise PermissionError()
                    cutoffs = store.require("settings","config").get("portal_group_overdue_months",{})
                    cutoff = cutoffs.get(current.group,4) if type(cutoffs) is dict else None
                    if type(cutoff) is int and 1 <= cutoff <= 24:
                        result["group_overdue_months"] = cutoff
                    result["directory_action"] = True
            elif callable(getattr(server,"haos_fictional_ib_review",None)):
                result["fictional_ib_action"] = True
        return result

    def commit(token,request):
        if type(request) is dict and set(request) == {"confirmation","review_recipient"}:
            # Exact address review only rotates the authenticated session's
            # in-memory permit under SelectionConfirmation's own lock.
            # No Desktop journal write, Portal call or mail send happens here.
            return confirm.commit(token,request)
        with _available_portal_lock(server.portal_probe_lock):
            return confirm.commit(token,request)

    def commit_queued_mail(token,request):
        # The HTTP queue holds the original shared probe lock. Revalidate
        # and consume the current one-use permit; no nested lock or retry.
        if not is_invitation_mail_submit(request):
            raise PermissionError()
        return confirm.commit(token,request)

    server.haos_publisher_confirm_queued = commit_queued_mail
    server.haos_publisher_group_intent = group_intent
    server.haos_publisher_preview = preview
    server.haos_publisher_confirm = commit
    server.haos_publisher_access = access
    server.haos_invite_mail_settings = mail_admin
