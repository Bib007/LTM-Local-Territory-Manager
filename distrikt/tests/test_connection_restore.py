"""Restore real temporary stores and fictional connection files without network access."""
import io
from pathlib import Path
import sys
import tempfile
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from access import write_private
from address_source import Datafordeler
import connection_backup
from portable import Restores, snapshot
from profile_accounts import ProfileAccounts
from profile_recovery import export_accounts, restore_accounts
from server import VERSION
from sharing import Drive
from store import Store


CONFIRM = 'GENDAN FORBINDELSER'
CONNECTIONS = {
    'schema': 1,
    'connections': {
        'google_drive': {
            'client_id': 'fictional.apps.googleusercontent.com',
            'client_secret': 'fictional-drive-secret',
            'refresh_token': 'fictional-drive-refresh',
        },
        'datafordeler': {'api_key': 'fictional-datafordeler-key', 'checked_at': '2026-01-01'},
        'adressevaelger': {'token': 'fictional-picker-token'},
    },
}


class ConnectionRestoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.installation('target')
        self.drive = self.target.sharing.drive
        self.drive.access = 'fictional-existing-access'
        self.drive.expires = 100

    def installation(self, name):
        root = self.root / name
        store = Store(root)
        self.addCleanup(store.close)
        return SimpleNamespace(
            store=store,
            accounts=ProfileAccounts(root),
            sharing=SimpleNamespace(lock=RLock(), drive=Drive(root)),
            address_source=Datafordeler(root),
        )

    def test_second_file_failure_restores_old_drive_bytes_or_removes_new_file(self):
        def fail_second(path, value):
            if path == self.target.address_source.path:
                raise OSError('fictional disk error')
            write_private(path, value)

        for original in (None, b'fictional damaged connection file'):
            with self.subTest(had_drive_file=original is not None):
                if original is not None:
                    self.drive.path.write_bytes(original)
                with patch.object(connection_backup, 'write_private', side_effect=fail_second):
                    with self.assertRaisesRegex(OSError, 'fictional disk error'):
                        connection_backup.restore(self.target, CONNECTIONS, CONFIRM)
                self.assertEqual(self.drive.path.exists(), original is not None)
                if original is not None:
                    self.assertEqual(self.drive.path.read_bytes(), original)
                self.assertEqual(self.drive.access, 'fictional-existing-access')
                self.assertEqual(self.drive.expires, 100)
                self.assertIsNone(self.target.store.get('geo', 'config'))

    def test_database_failure_restores_both_files_and_existing_address_picker(self):
        for path, data in [
            (self.drive.path, {'test': 'fictional old Drive'}),
            (self.target.address_source.path, {'test': 'fictional old Datafordeler'}),
        ]:
            write_private(path, data)
        originals = {path: path.read_bytes() for path in (self.drive.path, self.target.address_source.path)}
        store = self.target.store
        old_picker = {'id': 'config', 'token': 'fictional-existing-picker'}
        put = store.put
        with store.transaction():
            put('geo', old_picker)

        def fail_transaction(module, value):
            put(module, value)
            raise OSError('fictional database error')

        with patch.object(store, 'put', side_effect=fail_transaction):
            with self.assertRaisesRegex(OSError, 'fictional database error'):
                connection_backup.restore(self.target, CONNECTIONS, CONFIRM)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        self.assertEqual(store.get('geo', 'config'), old_picker)
        self.assertEqual(self.drive.access, 'fictional-existing-access')

    def test_separate_record_account_and_connection_backups_restore_one_installation(self):
        source = self.installation('source')
        store = source.store
        store.mutate('settings.save', {'congregation': 'Fiktiv menighed'})
        card = store.mutate('card.save', {'number': '1301', 'temporary': True})['id']
        person = store.mutate('publisher.save', {'name': 'Fiktiv forkynder'})['id']
        loan = store.mutate('loan.issue', {
            'card_id': card, 'publisher_id': person, 'initial': True, 'date': '2026-01-01',
        })['id']
        store.mutate('loan.finish', {'id': loan, 'date': '2026-01-02', 'complete': True})
        store.mutate('ib.save', {'card_id': card, 'road': 'Fiktivvej', 'number': '1', 'date': '2026-01-01'})
        source.accounts.bootstrap('Fiktiv admin', 'Fiktiv-password-123')
        admin = source.accounts.login('Fiktiv admin', 'Fiktiv-password-123', 'fictional-admin')
        role = source.accounts.save_role(admin, 'Fiktiv læser', ['cards.view'])
        reader = source.accounts.save_user(admin, 'Fiktiv læser', [role], password='Fiktiv-password-456')
        connection_backup.restore(source, CONNECTIONS, CONFIRM)

        territory_bytes = snapshot(store, VERSION)
        with zipfile.ZipFile(io.BytesIO(territory_bytes)) as archive:
            for name in archive.namelist():
                raw = archive.read(name)
                for secret in (b'fictional-drive-refresh', b'fictional-datafordeler-key',
                               b'fictional-picker-token', b'Fiktiv-password-456'):
                    self.assertNotIn(secret, raw)
        account_path = export_accounts(source.accounts, self.root / 'fictional-accounts.json')
        self.assertNotIn('fictional-drive-refresh', account_path.read_text())
        connections = connection_backup.export(source)

        target_store = self.target.store
        restore = Restores(target_store, VERSION)
        receipt = restore.apply(restore.preview(territory_bytes)['token'])
        self.assertTrue((target_store.root / 'backups' / receipt['safety_backup']).is_file())
        for module in ('cards', 'publishers', 'loans', 'completions', 'ib', 'settings'):
            self.assertEqual(target_store.all(module), store.all(module))
        self.assertFalse(self.drive.path.exists())
        restore_accounts(self.target.accounts, account_path)
        self.assertEqual(self.target.accounts.data['users'][reader]['roles'], [role])
        self.assertEqual(self.target.accounts.data['roles'][role]['permissions'], ['cards.view'])
        self.assertTrue(self.target.accounts.login('Fiktiv læser', 'Fiktiv-password-456', 'fictional-reader'))
        result = connection_backup.restore(self.target, connections, CONFIRM)
        self.assertEqual(result['restored'], ['adressevaelger', 'datafordeler', 'google_drive'])
        self.assertEqual(connection_backup.export(self.target), connections)
        self.assertEqual(self.drive.access, '')
        self.assertEqual(self.drive.expires, 0)
