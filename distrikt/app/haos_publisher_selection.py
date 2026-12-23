"""One local, administrator-selected candidate for a Portal invitation."""
from contextlib import contextmanager
from dataclasses import dataclass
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

    def preview(self):
        # The browser only sees what is necessary to confirm the selection.
        return {"publisher_id": self.publisher_id, "name": self.name, "group": self.group,
                "origin": BETA_ORIGIN, "status": "preview_only"}


@contextmanager
def verified_selection(store, accounts, token, settings, request):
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
        if admin["desk_only"] or not RIGHTS <= admin["permissions"]:
            raise PermissionError()
        config = store.get("settings", "config") or {}
        if config.get("portal_opt_in") is not True or config.get("portal_browser_origin") != BETA_ORIGIN:
            raise PermissionError()
        row = store.get("publishers", selected)
        if row is None or row.get("id") != selected or not row.get("name") or not row.get("group"):
            raise ValueError("Forkynderen skal være aktiv og høre til en tjenestegruppe.")
        yield PublisherSelection(settings.installation, admin["id"], admin["revision"],
                                  selected, row["name"], row["group"])


def select_publisher(store, accounts, token, settings, request):
    with verified_selection(store, accounts, token, settings, request) as selection:
        return selection


class SelectionConfirmation:
    """One-use preview bound to the same current local administrator session."""

    def __init__(self, *, approve=None, monotonic=time.monotonic):
        self._approve = approve
        self._tick = monotonic
        self._lock = RLock()
        self._pending = {}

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
        return dict(result, confirmation=permit)

    def commit(self, session, request):
        if (self._approve is None or type(request) is not dict or set(request) != {"confirmation"}
                or type(request["confirmation"]) is not str):
            raise PermissionError()
        permit = request["confirmation"]
        with self._lock:
            item = self._pending.get(permit)
            if item is None or item[0] != session or item[2] <= self._tick():
                raise PermissionError()
            self._pending.pop(permit)
        self._approve(session, item[1])
        return {"status":"saved_locally"}
