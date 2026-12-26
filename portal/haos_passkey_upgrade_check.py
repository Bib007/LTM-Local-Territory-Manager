"""Offline passkey continuity preflight for an approved fictional HAOS upgrade."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import sqlite3

from .access_policy import require
from .haos_account_store import APPLICATION_ID, FILE, SCHEMA_VERSION, _schema_for
from .haos_deployment import BETA_ORIGIN
from .haos_login import BETA_RP
from .storage import DB_NAME, LOCK_NAME, _check_files, _journal, _private, _safe_ancestors, _schema, _scripts, _validate


@contextmanager
def _offline_read(path):
    """Observe only a stopped owned slot. Never create its lock, DB or keys."""
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    lock = path.parent/LOCK_NAME
    _private(lock)
    fd = os.open(lock,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Stop the fictional Portal app before the continuity check") from None
        _check_files(path,startup=True)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
            db.execute("PRAGMA query_only=ON")
            require(db.execute("PRAGMA journal_mode").fetchone()[0]=="delete")
            db.execute("BEGIN")
            yield db
    finally:
        os.close(fd)


def _active_passkeys(db):
    """Count only current, enabled publisher bindings on the exact Beta RP."""
    return db.execute("""SELECT count(*) FROM b12_credentials c
        JOIN accounts a ON a.account_id=c.account_id AND a.publisher_id=c.publisher_id
                          AND a.auth_revision=c.revision
        JOIN account_authorization x ON x.account_id=a.account_id
        JOIN instance i ON i.installation_id=c.installation_id AND i.epoch_id=c.epoch_id
        WHERE c.revoked=0 AND a.enabled=1 AND x.role='publisher' AND x.state='active' AND x.local_deny=0
              AND c.origin=? AND c.rp_id=?""",(BETA_ORIGIN,BETA_RP)).fetchone()[0]


def check_fictional_portal_upgrade(volume):
    """Read counts only. Preview credentials cannot prove paired membership."""
    from .fixtures import fixture_id
    from .haos_login_keys import KEYS
    from .public_beta_state import KEYS_NAME, STATE_NAME

    volume = Path(volume)
    require(volume.is_absolute())
    _safe_ancestors(volume)
    predecessor = volume/"public-beta"/STATE_NAME
    owned = volume/"ltm-deployment"/"portal-accounts"
    verdict = {"legacy_key_present":False,"paired_key_present":False,
               "beta_origin":BETA_ORIGIN,"previous_start_link_verified":False,
               "paired_profile_present":False}
    scripts = _scripts()
    if os.path.lexists(predecessor):
        _private(predecessor/KEYS_NAME)
        with _offline_read(predecessor/DB_NAME) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            _validate(db,scripts,version)
            expected = (fixture_id("account",1),fixture_id("publisher",1),1)
            require(all(tuple(row)==expected for row in db.execute(
                "SELECT account_id,publisher_id,auth_revision FROM accounts")))
            verdict["legacy_key_present"] = _active_passkeys(db)>0
    if os.path.lexists(owned):
        _private(owned/KEYS)
        with _offline_read(owned/FILE) as db,closing(sqlite3.connect(":memory:")) as expected:
            _schema_for(expected,scripts)
            require(db.execute("PRAGMA application_id").fetchone()[0]==APPLICATION_ID
                    and db.execute("PRAGMA user_version").fetchone()[0]==SCHEMA_VERSION
                    and db.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall()
                        == _journal(scripts,SCHEMA_VERSION) and _schema(db)==_schema(expected))
            verdict["paired_profile_present"] = True
            verdict["paired_key_present"] = _active_passkeys(db)>0
    if verdict["legacy_key_present"] and not verdict["paired_key_present"]:
        verdict["status"] = "legacy_key_not_paired"
    elif verdict["paired_key_present"]:
        verdict["status"] = "existing_paired_key_present"
    else:
        verdict["status"] = "no_existing_paired_key"
    return verdict


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--stopped-fictional-beta",action="store_true",required=True)
    parser.parse_args()
    try:
        # Docker/HAOS operator invocation; no path parameter and no browser route.
        print(json.dumps(check_fictional_portal_upgrade(Path("/config")),sort_keys=True))
    except (OSError,ValueError,TypeError,sqlite3.Error):
        raise SystemExit("Passkey continuity could not be verified; no data was changed.") from None


if __name__ == "__main__":
    main()
