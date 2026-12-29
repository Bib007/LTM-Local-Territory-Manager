"""Desktop-local decision journal for f71-fixture/1, never a publisher writer."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import unicodedata

from . import content_profile as p
from .fixtures import generate

_REQUIRED = frozenset(("settings.manage", "users.manage", "roles.manage"))


def _name_key(name):
    if (type(name) is not str or not 1 <= len(name) <= 100
            or name.strip() != name or not name.isprintable()):
        raise ValueError("Invalid fictional name")
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


class FixtureProposalDecisions:
    """Trusted in-process admin composition; no public route or data import."""

    def __init__(self, receiver, accounts, store, profile):
        # The Desktop fixture uses the same flat imports as its local server.
        from profile_accounts import ProfileAccounts
        from store import Store
        from .fixture_proposal_delivery import _Receiver

        if (type(receiver) is not _Receiver or type(accounts) is not ProfileAccounts
                or type(store) is not Store):
            raise ValueError("The isolated Desktop fixture is required")
        root = Path(store.root).resolve(strict=True)
        if (not root.name.startswith("ltm2-desktop-fictional-")
                or receiver.path.parent.resolve(strict=True) != root
                or Path(accounts.root).resolve(strict=True) != root):
            raise ValueError("The isolated Desktop fixture is required")
        self._receiver, self._accounts, self._store = receiver, accounts, store
        self._groups = {g["label"]: g["group_id"] for g in generate(profile)["groups"]}
        with self._connection(write=True) as db:
            db.execute("""
                CREATE TABLE fixture_decisions (
                    proposal_id TEXT PRIMARY KEY REFERENCES inbox(proposal_id),
                    digest TEXT NOT NULL, group_id TEXT NOT NULL, admin_id TEXT NOT NULL,
                    action TEXT NOT NULL CHECK(action IN ('reject','existing','new_name')),
                    publisher_id TEXT, new_name TEXT, name_key TEXT UNIQUE,
                    CHECK (
                        (action='reject' AND publisher_id IS NULL AND new_name IS NULL AND name_key IS NULL) OR
                        (action='existing' AND publisher_id IS NOT NULL AND new_name IS NULL AND name_key IS NULL) OR
                        (action='new_name' AND publisher_id IS NULL AND new_name IS NOT NULL AND name_key IS NOT NULL)
                    )
                )
            """)

    @contextmanager
    def _connection(self, *, write=False):
        suffix = "?mode=rw" if write else "?mode=ro"
        uri = self._receiver.path.as_uri() + suffix
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                if write:
                    db.commit()
            finally:
                if db.in_transaction:
                    db.rollback()

    @contextmanager
    def _admin(self, token):
        with self._accounts.authorized_session(token) as user:
            if user["desk_only"] or not _REQUIRED <= user["permissions"]:
                raise PermissionError("An active fixture administrator is required")
            yield user["id"]

    def list(self, token):
        """Show receipt and decisions only to the same Desktop admin scope."""
        with self._admin(token), self._store.lock, self._connection() as db:
            rows = [dict(row) for row in db.execute("""
                SELECT i.proposal_id, i.digest, i.group_id, i.name, i.reason,
                       d.action, d.publisher_id, d.new_name
                FROM inbox i LEFT JOIN fixture_decisions d USING (proposal_id)
                ORDER BY i.rowid LIMIT 100
            """)]
            matching = {}
            for person in self._store.all("publishers"):
                group = self._groups.get(person["group"])
                if group is not None:
                    key = (group, _name_key(person["name"]))
                    matching.setdefault(key, []).append({"id": person["id"], "name": person["name"]})
            for row in rows:
                row["matches"] = (matching.get((row["group_id"], _name_key(row["name"])), [])
                                  if row["action"] is None else [])
            return rows

    def decide(self, token, *, proposal_id, digest, action, publisher_id=None, new_name=None):
        """Commit one exact terminal decision; never apply it to the Desktop roster."""
        with self._admin(token) as admin, self._store.lock, self._connection(write=True) as db:
            p.uuid(proposal_id, random=True)
            row = db.execute("SELECT digest,group_id,name FROM inbox WHERE proposal_id=?",
                             (proposal_id,)).fetchone()
            if row is None or row["digest"] != digest or row["group_id"] not in self._groups.values():
                raise ValueError("The exact fictional proposal is required")
            key = None
            if action == "new_name" and publisher_id is None:
                key = _name_key(new_name)
            elif not ((action == "reject" and publisher_id is None and new_name is None)
                      or (action == "existing" and type(publisher_id) is str and new_name is None)):
                raise ValueError("Invalid fictional decision")
            decision = (digest, row["group_id"], admin, action, publisher_id, new_name, key)
            previous = db.execute("""
                SELECT digest,group_id,admin_id,action,publisher_id,new_name,name_key
                FROM fixture_decisions WHERE proposal_id=?
            """, (proposal_id,)).fetchone()
            if previous is not None:
                if tuple(previous) != decision:
                    raise ValueError("Conflicting fictional decision")
            else:
                roster = self._store.all("publishers")
                if action == "existing":
                    match = next((person for person in roster if person["id"] == publisher_id), None)
                    if (match is None or self._groups.get(match["group"]) != row["group_id"]
                            or _name_key(match["name"]) != _name_key(row["name"])):
                        raise ValueError("An exact name match in the same fictional group is required")
                if action == "new_name" and (
                    any(_name_key(person["name"]) == key for person in roster)
                    or db.execute("SELECT 1 FROM fixture_decisions WHERE name_key=?", (key,)).fetchone()
                ):
                    raise ValueError("Choose a unique fictional name")
                db.execute("INSERT INTO fixture_decisions VALUES (?,?,?,?,?,?,?,?)", (proposal_id, *decision))
            return {"proposal_id": proposal_id, "action": action,
                    "publisher_id": publisher_id, "new_name": new_name}
