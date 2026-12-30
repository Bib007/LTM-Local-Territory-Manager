"""Keep a normal directory role check inside a read-only account snapshot."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from time import monotonic
from types import SimpleNamespace
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.account_administration import AccountAdministration, AccountCommand
from portal.haos_account_runtime import HAOSAccountRuntime
from portal.haos_account_store import _schema_for, _scripts
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer


class HAOSDirectorySubjectTests(unittest.TestCase):
    def test_staff_is_rechecked_in_a_closed_read_transaction(self):
        installation, epoch, account, publisher, group = (str(uuid4()) for _ in range(5))
        scope = VerifiedDesktopScope(account, publisher, group, 1, True, installation, epoch,
                                     VersionPointer("desktop", 1, "b" * 64), role="group_overseer")
        with ThreadPoolExecutor(max_workers=1) as executor:
            def setup():
                db = sqlite3.connect(":memory:", isolation_level=None)
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN")
                _schema_for(db, _scripts())
                db.execute("INSERT INTO instance VALUES (?,?,0)", (installation, epoch))
                db.execute("INSERT INTO groups(group_id,label) VALUES (?,?)", (group, "TEST NORD"))
                db.execute("INSERT INTO publishers(publisher_id,group_id,label) VALUES (?,?,?)",
                           (publisher, group, "TEST Leder"))
                db.execute("INSERT INTO haos_account_version VALUES (1,1,?)", (b"\x00" * 32,))
                admin = AccountAdministration(db, verify_desktop=lambda *_: True)
                admin.apply(AccountCommand("create", account, publisher, 0, 1))
                admin.apply(AccountCommand("snapshot", account, publisher, 1, 1, role=scope.role,
                                           group_id=group, enabled=True))
                db.commit()
                return db

            db = executor.submit(setup).result()
            try:
                fake_login = SimpleNamespace(_db=db, _fictional_session=False, descriptor=lambda: {})
                broker = SimpleNamespace(request=lambda *_args, **_kwargs: scope)
                runtime = HAOSAccountRuntime(executor, fake_login, None, broker)
                current = runtime.normal_directory_subject(account, deadline=monotonic() + 5)
                self.assertEqual(current(), scope)
                self.assertFalse(executor.submit(lambda: db.in_transaction).result())
                executor.submit(db.execute, "UPDATE account_authorization SET local_deny=1").result()
                with self.assertRaises(AccessDenied):
                    current()
                self.assertFalse(executor.submit(lambda: db.in_transaction).result())
            finally:
                executor.submit(db.close).result()
