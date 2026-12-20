"""One-sided independent Desktop rollback rehearsal; never runtime authority."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat
import threading

from desktop_outbox import DesktopOutbox, _Ticket, durable_replace, read_guard, require
from profile_accounts import ProfileAccounts


@contextmanager
def _lock_file(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


class FictionalDesktopAnchor:
    """Compare one guarded Desktop with a separately provisioned local marker.

    The caller must be the current local fixture administrator. Observing the
    original D20 ticket before BEGIN and after its committed guard is written
    is safe only while that same writer acquisition is still live. The
    independent record is not an ACK and cannot recover ambiguous commits.
    """

    def __init__(self, path, store, accounts, token):
        directory = Path(path)
        root = Path("/tmp").resolve()
        owner = store._desktop_outbox
        require(type(owner) is DesktopOutbox and owner.contracts.version == "2.0.0"
                and owner.root.parent.name.startswith(("d21-desktop-", "ltm-v2-trial-data-"))
                and type(accounts) is ProfileAccounts and accounts.root.resolve() == owner.root
                and directory.parent == root and directory.name.startswith("ltm-g41-fictional-desktop-")
                and directory not in owner.root.parents)
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                and info.st_mode & 0o077 == 0)
        self.owner, self.accounts, self.token = owner, accounts, token
        self.record = directory / "desktop-anchor.json"
        self._lock = directory / ".anchor.lock"
        self._actor_thread = self._armed = None

    @contextmanager
    def authorized(self):
        # Acquire profile authority before acquiring the Store lock, as D20
        # and the normal Desktop administrator commands already require.
        with self.accounts.authorized_session(self.token) as actor:
            require(self._actor_thread is None
                    and {"users.manage", "roles.manage", "ib.edit"} <= actor["permissions"])
            self._actor_thread = threading.get_ident()
            try:
                yield
            finally:
                self._actor_thread = None
                self._armed = None

    def _actor(self):
        require(self._actor_thread == threading.get_ident())

    @contextmanager
    def _outside_writer(self):
        self._actor()
        with self.owner.lock:
            require(self.owner.active is None)
            with _lock_file(str(self.owner.path) + ".lock"), _lock_file(self._lock):
                yield self.owner.verify()

    def provision(self):
        """Create the marker only on a fresh fixture, never after an old copy."""
        with self._outside_writer() as current:
            require(not os.path.lexists(self.record) and current["guard_revision"] == 1
                    and current["commit_watermark"] == current["stream_sequence"] == 0
                    and current["journal_head_sha256"] == "0" * 64)
            durable_replace(self.record, {"status": "committed", "state": current})

    def verify(self):
        with self._outside_writer() as current:
            require(read_guard(self.record) == {"status": "committed", "state": current})

    def _ticket(self, ticket):
        self._actor()
        require(type(ticket) is _Ticket and ticket is self.owner.active
                and ticket.owner is self.owner and ticket.thread_id == self._actor_thread)

    def prepare(self, ticket):
        self._ticket(ticket)
        require(self._armed is None and ticket.phase == "pending" and not ticket.db.in_transaction)
        with _lock_file(self._lock):
            prior = {"status": "committed", "state": ticket.previous}
            require(read_guard(self.record) == prior and read_guard(self.owner.path) == {
                    "status": "pending", "state": ticket.previous, "next_commit_id": ticket.commit_id})
            durable_replace(self.record, {"status": "pending", "previous": prior,
                                          "next_commit_id": ticket.commit_id})
            self._armed = ticket

    def finish(self, ticket):
        self._ticket(ticket)
        require(ticket is self._armed and ticket.finished and ticket.phase == "finished")
        self._armed = None
        with _lock_file(self._lock):
            prior = ticket.previous
            require(read_guard(self.record) == {"status": "pending",
                    "previous": {"status": "committed", "state": prior},
                    "next_commit_id": ticket.commit_id})
            current = self.owner.verify()
            require(current == ticket.next and current["commit_id"] == ticket.commit_id
                    and current["guard_revision"] == prior["guard_revision"] + 1
                    and current["commit_watermark"] == prior["commit_watermark"] + 1
                    and current["stream_sequence"] >= prior["stream_sequence"]
                    and all(current[k] == prior[k] for k in ("installation_id",
                        "peer_id", "security_epoch_id", "stream_id", "contract_version")))
            durable_replace(self.record, {"status": "committed", "state": current})
