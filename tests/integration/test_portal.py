"""Synthetic-only storage and real loopback HTTP smoke tests."""
import json
import hashlib
from contextlib import closing
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request
from unittest.mock import patch

from portal.app import create_app
from portal.fixtures import generate, SIZES
from portal.storage import APPLICATION_ID, MIGRATIONS, SCHEMA_VERSION, development_store, initialize_fresh

ROOT = Path(__file__).resolve().parents[2]
OPENER = build_opener(ProxyHandler({}))


class Fixtures(unittest.TestCase):
    def test_sizes_and_determinism(self):
        for profile, sizes in SIZES.items():
            with self.subTest(profile=profile):
                data = generate(profile)
                self.assertEqual(data, generate(profile))
                self.assertIs(data['synthetic_only'], True)
                self.assertIs(data['ib_enabled'], False)
                self.assertEqual(tuple(len(data[k]) for k in ('publishers', 'groups', 'cards')), sizes)
                groups = {r['group_id'] for r in data['groups']}
                self.assertEqual(len(groups), sizes[1])
                self.assertTrue(all(r['group_id'] in groups for r in data['publishers']))
                self.assertEqual(len({r['publisher_id'] for r in data['publishers']}), sizes[0])
                self.assertEqual(len({r['card_id'] for r in data['cards']}), sizes[2])
                for key in ('groups', 'publishers', 'cards'):
                    self.assertTrue(all(r['label'].startswith('TEST-') for r in data[key]))
                self.assertNotIn('ib', data)
                self.assertNotIn('address', json.dumps(data))
                self.assertNotIn('email', json.dumps(data))

    def test_separate_databases_and_desktop_canary(self):
        with tempfile.TemporaryDirectory() as folder:
            desktop = Path(folder)
            canary = desktop / 'kort.sqlite3'
            with closing(sqlite3.connect(canary)) as conn, conn:
                conn.execute('CREATE TABLE canary (value TEXT)')
                conn.execute("INSERT INTO canary VALUES ('SYNTHETIC DESKTOP ONLY')")
            before = canary.read_bytes()
            with patch.dict(os.environ, {'LTM_CHANNEL': 'beta', 'LTM_DATA_DIR': folder,
                                         'DISTRIKT_DATA_DIR': folder, 'TMPDIR': folder}):
                with development_store('small') as a, development_store('load') as b:
                    self.assertNotEqual(a.parent, b.parent)
                    self.assertNotIn(desktop.resolve(), a.resolve().parents)
                    identities = []
                    for path, profile in ((a, 'small'), (b, 'load')):
                        with closing(sqlite3.connect(f'{path.as_uri()}?mode=ro', uri=True)) as conn:
                            self.assertEqual(conn.execute('PRAGMA application_id').fetchone()[0], APPLICATION_ID)
                            self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
                            self.assertEqual(conn.execute('SELECT * FROM schema_migrations ORDER BY version').fetchall(),
                                             [(i, hashlib.sha256(p.read_bytes()).hexdigest()) for i, p in enumerate(MIGRATIONS, 1)])
                            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
                            row = conn.execute('SELECT * FROM instance').fetchone()
                            self.assertEqual(row[2], 0)
                            identities.append(row[:2])
                            self.assertEqual(tuple(conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                                                   for table in ('publishers', 'groups', 'cards')), SIZES[profile])
                    self.assertNotEqual(identities[0][0], identities[1][0])
                    self.assertNotEqual(identities[0][1], identities[1][1])
                self.assertFalse(a.parent.exists())
                self.assertFalse(b.parent.exists())
            self.assertEqual(canary.read_bytes(), before)
            self.assertEqual(list(desktop.iterdir()), [canary])

    def test_schema_rollback_and_no_reinitialization(self):
        # Only a synthetic in-memory connection; never open a Desktop DB.
        data = generate('small')
        data['cards'].append(data['cards'][0])
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                initialize_fresh(conn, data)
            self.assertEqual(conn.execute('SELECT name FROM sqlite_schema').fetchall(), [])
            self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], 0)
            self.assertEqual(conn.execute('PRAGMA application_id').fetchone()[0], 0)
            initialize_fresh(conn, generate('small'))
            before = list(conn.iterdump())
            with self.assertRaises(ValueError):
                initialize_fresh(conn, generate('load'))
            self.assertEqual(list(conn.iterdump()), before)

    def test_configuration_rejected(self):
        for mode, profile in ((None, 'small'), ('production', 'small'), ('test', 'real')):
            with self.assertRaises(ValueError):
                create_app(mode=mode, profile=profile)
        for args in ([], ['--mode', 'production'], ['--mode', 'test', '--host', '0.0.0.0'],
                     ['--mode', 'test', '--data-dir', '/invalid'], ['--mode', 'test', '--port', '8787'],
                     ['--mode', 'test', '--port', '8788'], ['--mode', 'test', '--fixture', 'real']):
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, '-m', 'portal', *args], cwd=ROOT,
                                        capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2, result.stderr.decode())


class HTTP(unittest.TestCase):
    def test_loopback_service_and_no_mutation(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([sys.executable, '-m', 'portal', '--mode', 'test', '--port', str(port)],
                                   cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            base = f'http://127.0.0.1:{port}'
            for _ in range(100):
                if process.poll() is not None:
                    self.fail(process.stderr.read().decode())
                try:
                    with OPENER.open(base + '/health', timeout=1) as response:
                        self.assertEqual(json.load(response), {'status': 'ok', 'synthetic_only': True, 'ib_enabled': False})
                        self.assertEqual(response.headers['Cache-Control'], 'no-store')
                        self.assertIsNone(response.headers['Set-Cookie'])
                    break
                except URLError:
                    time.sleep(.05)
            else:
                self.fail('Portal startup timed out')
            for path, marker in (('/', b'Portalens udviklingsmilj'), ('/portal.css', b'color-scheme'),
                                 ('/portal.js', b"credentials: 'omit'"),
                                 ('/portal-login.mjs', b'export function mountPortalLogin'),
                                 ('/passkey.mjs', b'export async function collectPasskey')):
                with OPENER.open(base + path, timeout=2) as response:
                    self.assertIn(marker, response.read())
                    self.assertIn("default-src 'none'", response.headers['Content-Security-Policy'])
            for path, method, headers, expected in (
                ('/health', 'GET', {'Host': 'external.invalid'}, 400),
                ('/health', 'POST', {}, 405), ('/v1/sync/exchange', 'POST', {}, 404),
                ('/v1/auth/passkeys/options', 'POST', {}, 404), ('/openapi.json', 'GET', {}, 404),
                ('/docs', 'GET', {}, 404), ('/portal.sqlite3', 'GET', {}, 404),
            ):
                with self.subTest(path=path, method=method):
                    with self.assertRaises(HTTPError) as exc:
                        OPENER.open(Request(base + path, method=method, headers=headers), timeout=2)
                    self.assertEqual(exc.exception.code, expected)
            with OPENER.open(Request(base + '/health', headers={'Cookie': 'distrikt_session=FICTIONAL; distrikt_beta_session=FICTIONAL'}), timeout=2) as response:
                self.assertEqual(json.load(response)['status'], 'ok')
                self.assertIsNone(response.headers['Set-Cookie'])
        finally:
            process.terminate()
            try:
                process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()


if __name__ == '__main__':
    unittest.main()
