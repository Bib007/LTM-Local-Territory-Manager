"""One-sided G41 storage experiment; never application or remote authority."""

from pathlib import Path
import os

from portal.access_policy import require, uuid
from portal.assignment_inbox import SyntheticInbox, _mark, _read_guard, _write_guard
from portal.contract_version import V2
from portal.storage import _private, _safe_ancestors, _slot_lock, _slot_token


class FictionalPortalAnchor:
    """Explicitly provisioned outside the app directory restored by this test.

    Script/fixture owner only. Hold the original slot writer lock throughout
    prepare, app write and finish. The independent record is deliberately not
    recoverable automatically; all ambiguous stops require operator review.
    """

    def __init__(self, path, inbox):
        path = Path(path)
        root = Path("/tmp").resolve()
        require(type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2
                and path.parent == root and path.name.startswith("ltm-g41-fictional-")
                and path != inbox.path.parent)
        _safe_ancestors(path)
        _private(path, directory=True)
        self.directory, self.inbox = path, inbox
        self.record = path / "portal-anchor.json"
        self._armed = None

    def _local(self):
        require(_slot_token(self.inbox.path.parent) is not None and not os.path.lexists(self.inbox.pending))
        with self.inbox._db() as db:
            mark = _mark(db)
            self.inbox._identity(db, mark["state"], domain=True)
            require(_read_guard(self.inbox.guard) == mark)
        return mark

    def provision(self):
        """A missing record is never an invitation to re-enrol a used slot."""
        with _slot_lock(self.directory):
            require(not os.path.lexists(self.record))
            mark = self._local()
            state = mark["state"]
            require(state["revision"] == 1 and state["watermark"] == 0
                    and state["journal_head"] == "0" * 64)
            _write_guard(self.record, mark)

    def verify(self):
        with _slot_lock(self.directory):
            require(self._local() == _read_guard(self.record))

    def inspect_receipt(self, *, expected_commit, expected_epoch, request_sha256):
        """Versioned local evidence only; not an authenticated wire receipt."""
        commit, epoch = uuid(expected_commit), uuid(expected_epoch)
        require(type(request_sha256) is str and len(request_sha256) == 64
                and all(c in "0123456789abcdef" for c in request_sha256))
        with _slot_lock(self.directory):
            mark = self._local()
            require(mark == _read_guard(self.record))
            state = mark["state"]
            require((state["commit_id"], state["epoch_id"]) == (commit, epoch))
            return {"profile": "ltm-g41-fictional-local-checkpoint-1",
                    "authority": "verify_only", "contract_version": V2,
                    "portal_id": state["portal_id"], "desktop_id": state["desktop_id"],
                    "epoch": epoch, "stream": state["portal_stream"],
                    "commit": commit, "high_water": state["revision"] - 1,
                    "request_sha256": request_sha256}

    def prepare(self, commit_id):
        """Durable pending is recorded before the D21 writer's pending mark."""
        commit_id = uuid(commit_id)
        with _slot_lock(self.directory):
            prior = self._local()
            require(prior == _read_guard(self.record) and commit_id != prior["state"]["commit_id"])
            _write_guard(self.record, {"status": "pending", "previous": prior, "next_commit_id": commit_id})
            self._armed = (_slot_token(self.inbox.path.parent), commit_id)

    def finish(self, commit_id):
        """Advance only to the exact, still-locked, independently pre-armed commit."""
        commit_id = uuid(commit_id)
        with _slot_lock(self.directory):
            token = _slot_token(self.inbox.path.parent)
            require(token is not None and self._armed == (token, commit_id))
            self._armed = None
            pending = _read_guard(self.record)
            require(pending.get("status") == "pending" and pending.get("next_commit_id") == commit_id)
            before, mark = pending["previous"]["state"], self._local()
            current = mark["state"]
            require(current["commit_id"] == commit_id and current["revision"] == before["revision"] + 1
                    and current["watermark"] >= before["watermark"]
                    and all(current[k] == before[k] for k in ("desktop_id", "portal_id", "epoch_id",
                        "desktop_stream", "portal_stream", "witness_key_sha256")))
            _write_guard(self.record, mark)
