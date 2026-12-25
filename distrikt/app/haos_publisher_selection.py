"""One local, administrator-selected candidate for a Portal invitation."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
import secrets
from threading import RLock
import time

from profile_accounts import ProfileAccounts
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment

RIGHTS = frozenset(("settings.manage", "users.manage", "roles.manage", "publishers.view"))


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


class SelectionConfirmation:
    """One-use preview bound to the same current local administrator session."""

    def __init__(self, *, approve=None, deliver=None, mail=None, monotonic=time.monotonic):
        if deliver is not None and not callable(approve):
            raise ValueError("Delivery requires an approval provider")
        self._approve = approve
        self._deliver = deliver
        self._mail = mail
        self._tick = monotonic
        self._lock = RLock()
        self._pending = {}

    @classmethod
    def for_peer(cls, journal, store, accounts, *, mailer=None):
        """Compose the Desktop confirmation with its guarded peer adapter."""
        def mail(token, selected, recipient):
            approval = journal.approve_peer(store, accounts, token, expected=selected, for_mail=True)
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
            status = mailer.send(handoff, account, recipient)
            with verified_selection(store, accounts, token, journal.settings,
                                    {"publisher_id": selected.publisher_id}) as current:
                if current != selected:
                    raise PermissionError()
            # The mailer sends only to its configured test inbox. This response
            # is for the authenticated admin, not logs, local storage or URLs.
            return {"status": status, "code": handoff["code"], "expires_at": handoff["expires_at"]}

        return cls(
            mail=(mailer, mail) if mailer is not None else None,
            approve=lambda token, selected: journal.approve_peer(
                store, accounts, token, expected=selected),
            deliver=lambda token, selected, approval: journal.deliver_peer(
                store, accounts, token, expected=selected, approval=approval),
        )

    def prepare(self, session, selection):
        result = selection.preview()
        if self._approve is None:
            return result
        with self._lock:
            now = self._tick()
            self._pending = {key: value for key, value in self._pending.items() if value[2] > now}
            if len(self._pending) >= 32:
                raise ValueError("For mange åbne forhåndsvisninger. Prøv igen.")
            permit = secrets.token_urlsafe(24)
            self._pending[permit] = (session, selection, now+60)
        if self._test_mail_target(selection):
            result["mail_recipients"] = self._mail[0].choices() if self._mail is not None else []
        return dict(result, confirmation=permit, delivery=True) if self._deliver else dict(result, confirmation=permit)

    @staticmethod
    def _test_mail_target(selection):
        # Do not expose or store contact records from the publisher register.
        return selection.mail_eligible

    def commit(self, session, request):
        if (self._approve is None or type(request) is not dict or set(request) not in ({"confirmation"}, {"confirmation","recipient"})
                or type(request["confirmation"]) is not str):
            raise PermissionError()
        permit = request["confirmation"]
        with self._lock:
            item = self._pending.get(permit)
            if item is None or item[0] != session or item[2] <= self._tick():
                raise PermissionError()
            self._pending.pop(permit)
        if "recipient" in request:
            if self._mail is None or not self._test_mail_target(item[1]):
                raise PermissionError()
            self._mail[0].authorize(request["recipient"])
            return self._mail[1](session, item[1], request["recipient"])
        approval = self._approve(session, item[1])
        if self._deliver is None:
            return {"status":"saved_locally"}
        from portal.haos_peer_transport import EnrollmentDelivery

        # No retry: a lost response may follow a committed Portal write.
        outcome = self._deliver(session, item[1], approval)
        if type(outcome) is not EnrollmentDelivery:
            outcome = EnrollmentDelivery.RECEIPT_UNKNOWN
        return {"status": outcome.value}



def guarded_publisher_access(journal, store, accounts, token, request, *, lock):
    """A distinct, explicit administrator action; an invitation never enables login."""
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    if (type(request) is not dict or set(request) != {"publisher_id","enabled"}
            or type(request["enabled"]) is not bool):
        raise ValueError("Vælg én forkynder og en adgangshandling.")
    expected = select_publisher(store,accounts,token,journal.settings,
                                {"publisher_id":request["publisher_id"]})
    with lock:
        gate = HAOSVersionGate.load(journal.root,role="desktop")
        pointer = read_verified_portal_pointer()
        if type(pointer) is not VersionPointer or pointer.role != "portal":
            raise ValueError("Portal kunne ikke bekræfte den aktuelle version. Adgangen er ikke ændret.")
        changed = journal.record_portal_access(store,accounts,token,expected=expected,
            enable=request["enabled"],gate=gate,read_portal=lambda:pointer,deadline=time.monotonic()+6)
    return {"status":"enabled" if changed.enabled else "disabled"}

def bind_haos_publisher_selection(server, deployment_root):
    """Connect the existing administrator UI only for the paired HAOS launcher."""
    from haos_publisher_approvals import DesktopPublisherApprovals

    store, accounts = server.store, server.accounts
    version_file = deployment_root / "beta-data-version.json"
    guarded = os.path.lexists(version_file)

    def save_only(token, *, expected):
        # If a version gate is configured after startup, do not silently
        # create unguarded approvals; restart to enable the proper route.
        if os.path.lexists(version_file):
            raise PermissionError()
        return DesktopPublisherApprovals(deployment_root).approve(store, accounts, token, expected=expected)

    confirm = SelectionConfirmation()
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
                confirm = SelectionConfirmation.for_peer(journal, store, accounts,
                    mailer=getattr(server, "haos_beta_invitation_mailer", None))
                access = lambda token, request: guarded_publisher_access(
                    journal,store,accounts,token,request,lock=server.portal_probe_lock)
        else:
            confirm = SelectionConfirmation(approve=save_only)

    def preview(token, request):
        settings = HAOSDeployment.load(deployment_root, role="desktop")
        selected = select_publisher(store, accounts, token, settings, request)
        result = confirm.prepare(token, selected)
        if access is not None:
            result["access_action"] = True
        ready = getattr(server,"haos_directory_available",None)
        if callable(ready) and ready():
            if selected.portal_role in ("group_assistant","group_overseer"):
                result["directory_action"] = True
            elif callable(getattr(server,"haos_fictional_ib_review",None)):
                result["fictional_ib_action"] = True
        return result

    def commit(token,request):
        with server.portal_probe_lock:
            return confirm.commit(token,request)

    server.haos_publisher_preview = preview
    server.haos_publisher_confirm = commit
    server.haos_publisher_access = access
