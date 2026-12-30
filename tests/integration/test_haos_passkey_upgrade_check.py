"""Portal upgrade preflight never copies old fixture credentials."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from portal.account_administration import AccountAdministration, AccountCommand
from portal.fixtures import fixture_id
from portal.haos_account_store import APPLICATION_ID, FILE, SCHEMA_VERSION, _schema_for
from portal.haos_deployment import BETA_ORIGIN
from portal.haos_login import BETA_RP
from portal.haos_login_keys import KEYS
from portal.haos_passkey_upgrade_check import check_fictional_portal_upgrade
from portal.public_beta_state import KEYS_NAME, STATE_NAME, public_beta_state
from portal.storage import LOCK_NAME, _journal, _scripts


def _add_fictional_passkey(db, account, publisher, group):
    installation,epoch=db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN")
    admin=AccountAdministration(db,verify_desktop=lambda c,i,e: (i,e)==(installation,epoch))
    admin.apply(AccountCommand("create",account,publisher,0,1))
    admin.apply(AccountCommand("snapshot",account,publisher,1,1,role="publisher",group_id=group,enabled=True))
    db.execute("INSERT INTO b12_credentials VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
        (b"example-credential",b"example-public-key",7,account,publisher,installation,epoch,1,BETA_ORIGIN,BETA_RP,"a"*64))
    db.commit()


class PortalPasskeyUpgradeCheck(unittest.TestCase):
    def test_only_legacy_key_is_not_a_paired_login_and_both_profiles_are_untouched(self):
        with TemporaryDirectory() as work:
            root=Path(work)
            config=root/"public-beta"
            config.mkdir(mode=0o700)
            with public_beta_state(config) as (source,_):
                with closing(sqlite3.connect(source)) as db:
                    _add_fictional_passkey(db,*(fixture_id(k,1) for k in ("account","publisher","group")))
                with self.assertRaises(ValueError):
                    check_fictional_portal_upgrade(root)  # Do not inspect a live private slot.
            legacy_key=config/STATE_NAME/KEYS_NAME
            before=tuple(sha256(p.read_bytes()).digest() for p in (source,legacy_key))
            self.assertEqual(check_fictional_portal_upgrade(root)["status"],"legacy_key_not_paired")
            normal=root/"ltm-deployment"/"portal-accounts"
            normal.parent.mkdir(mode=0o700)
            normal.mkdir(mode=0o700)
            for name in (FILE,KEYS,LOCK_NAME):
                (normal/name).touch(mode=0o600)
            with closing(sqlite3.connect(normal/FILE,isolation_level=None)) as db:
                scripts=_scripts()
                _schema_for(db,scripts)
                db.executemany("INSERT INTO schema_migrations VALUES (?,?)",_journal(scripts,SCHEMA_VERSION))
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                installation,epoch,account,publisher,group=(str(uuid4()) for _ in range(5))
                db.execute("INSERT INTO instance VALUES (?,?,0)",(installation,epoch))
                db.execute("INSERT INTO groups VALUES (?,?)",(group,"Example"))
                db.execute("INSERT INTO publishers VALUES (?,?,?)",(publisher,group,"Example"))
                _add_fictional_passkey(db,account,publisher,group)
            (normal/KEYS).write_bytes(b"opaque owned service-key input; the diagnostic must not load it")
            normal_before=tuple(sha256(p.read_bytes()).digest() for p in (normal/FILE,normal/KEYS))
            verdict=check_fictional_portal_upgrade(root)
            self.assertEqual(verdict["status"],"existing_paired_key_present")
            self.assertFalse(verdict["previous_start_link_verified"])
            self.assertEqual(tuple(sha256(p.read_bytes()).digest() for p in (source,legacy_key)),before)
            self.assertEqual(tuple(sha256(p.read_bytes()).digest() for p in (normal/FILE,normal/KEYS)),normal_before)
