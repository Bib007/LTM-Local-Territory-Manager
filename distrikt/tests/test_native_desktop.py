"""Offline tests for native LTM app entry and static asset paths."""
import sys
import os
import tempfile
import unittest
import ssl
import urllib.request
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(APP))
import desktop_entry
import resource_paths


class NativeDesktopTests(unittest.TestCase):
    def test_source_asset_paths(self):
        self.assertEqual(resource_paths.app_dir(), APP)
        self.assertEqual(resource_paths.templates_dir(), APP.parent / 'templates')
        self.assertEqual(resource_paths.vendor_dir(), APP / 'vendor_py')

    def test_build_identity_changes_when_sharing_or_server_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'territory-helper-ui.js').write_text('same')
            (root/'sharing.py').write_text('old implementation')
            (root/'server.py').write_text('old server')
            first=resource_paths.desktop_build_id(root)
            self.assertEqual(resource_paths.desktop_build_id(root),first)
            (root/'sharing.py').write_text('new implementation')
            second=resource_paths.desktop_build_id(root)
            self.assertNotEqual(second,first)
            (root/'server.py').write_text('new server')
            self.assertNotEqual(resource_paths.desktop_build_id(root),second)
            before=resource_paths.desktop_build_id(root)
            (root/'drive-auth.json').write_text('fictional private data')
            self.assertEqual(resource_paths.desktop_build_id(root),before)

    def test_frozen_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(sys, 'frozen', True, create=True), patch.object(sys, '_MEIPASS', directory, create=True):
                self.assertEqual(resource_paths.app_dir(), Path(directory) / 'app')
                self.assertEqual(resource_paths.templates_dir(), Path(directory) / 'templates')
                self.assertEqual(resource_paths.vendor_dir(), Path(directory) / 'app' / 'vendor_py')

    def test_frozen_publication_dates_read_bundled_glyphs(self):
        from publication_dates import date_font
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)/'app'/'vendor_fonts'
            folder.mkdir(parents=True)
            (folder/'date-glyphs.json').write_bytes((APP/'vendor_fonts'/'date-glyphs.json').read_bytes())
            date_font.cache_clear()
            try:
                with patch.object(sys,'frozen',True,create=True), patch.object(sys,'_MEIPASS',directory,create=True):
                    self.assertEqual(set(date_font()),set('0123456789.-'))
                    date_font.cache_clear()
                    (folder/'date-glyphs.json').unlink()
                    with self.assertRaises(FileNotFoundError):date_font()
            finally:date_font.cache_clear()

    def test_frozen_macos_dar_uses_packaged_certificate_roots(self):
        from address_source import datafordeler_opener
        runtime_context = ssl.create_default_context()
        bundle = '/fictional/certifi/cacert.pem'
        with patch.object(sys, 'frozen', True, create=True), patch.object(sys, 'platform', 'darwin'), \
                patch.dict(sys.modules, {'certifi': SimpleNamespace(where=lambda: bundle)}), \
                patch('ssl.create_default_context', return_value=runtime_context), \
                patch.object(runtime_context, 'load_verify_locations') as load:
            opener = datafordeler_opener()
        load.assert_called_once_with(cafile=bundle)
        handler = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPSHandler))
        self.assertTrue(handler._context.check_hostname)
        self.assertEqual(handler._context.verify_mode, ssl.CERT_REQUIRED)

    def test_frozen_macos_google_uses_packaged_certificate_roots(self):
        from sharing import google_opener
        context = ssl.create_default_context()
        bundle = '/fictional/certifi/cacert.pem'
        with patch.object(sys,'frozen',True,create=True), patch.object(sys,'platform','darwin'), \
                patch.dict(sys.modules,{'certifi':SimpleNamespace(where=lambda:bundle)}), \
                patch('ssl.create_default_context',return_value=context), \
                patch.object(context,'load_verify_locations') as load:
            opener=google_opener()
        load.assert_called_once_with(cafile=bundle)
        handler=next(h for h in opener.handlers if isinstance(h,urllib.request.HTTPSHandler))
        self.assertTrue(handler._context.check_hostname)
        self.assertEqual(handler._context.verify_mode,ssl.CERT_REQUIRED)

    def test_local_start(self):
        with patch.object(desktop_entry.server, 'main') as start:
            desktop_entry.main(['--data-dir', '/tmp/fictional', '--no-browser'])
        start.assert_called_once_with(['--data-dir', '/tmp/fictional', '--no-browser'])

    def test_installer_language_is_used_only_as_first_browser_hint(self):
        import server
        with tempfile.TemporaryDirectory() as folder:
            already_running = {'url': 'http://127.0.0.1:8787', 'version': server.VERSION, 'import_build': server.IMPORT_BUILD}
            with patch.object(server, 'running', return_value=already_running), patch.object(server.webbrowser, 'open') as browser:
                server.main(['--data-dir', folder, '--language', 'da'])
                browser.assert_called_with('http://127.0.0.1:8787?ltm_start_language=da')
                server.main(['--data-dir', folder, '--language', 'en'])
                browser.assert_called_with('http://127.0.0.1:8787?ltm_start_language=en')
                server.main(['--data-dir', folder])
                browser.assert_called_with('http://127.0.0.1:8787')

    def test_local_preview_restarts_server_with_older_import_build(self):
        import server
        url = 'http://127.0.0.1:8787'
        old = {'version': server.VERSION, 'url': url}
        new = {**old, 'import_build': 'current-import-build'}
        with tempfile.TemporaryDirectory() as folder, patch.object(server, 'IMPORT_BUILD', new['import_build']), \
                patch.object(server, 'running', side_effect=[old, None, new]), \
                patch.object(server, 'stop_running') as stop, \
                patch.object(server.subprocess, 'Popen') as start, \
                patch.object(server.webbrowser, 'open') as browser:
            server.main(['--data-dir', folder])
            stop.assert_called_once_with(Path(folder).resolve())
            start.assert_called_once()
            browser.assert_called_once_with(url)

    def test_beta_installation_identity_stays_separate_and_stable_id_is_preserved(self):
        setup=(APP.parents[1]/'scripts/LTM.iss').read_text()
        self.assertIn('"{{B7195427-A9D7-4BE6-8BC6-5D629688DD97}"',setup)
        self.assertIn('"{{B7195427-A9D7-4BE6-8BC6-5D629688DD98}"',setup)
        self.assertIn('DefaultDirName={localappdata}\\Programs\\{#InstallFolder}',setup)
        self.assertIn('#define InstallFolder "LTM-Beta"',setup)
        self.assertIn('VersionInfoVersion={#NumericVersion}',setup)

    def test_beta_channel_is_inherited_by_children_without_import_side_effects(self):
        import server
        with patch.dict(os.environ,{},clear=True),patch.object(server,'VERSION','1.12.19-beta.1'),patch.object(server,'_main',side_effect=lambda argv:os.environ.get('LTM_CHANNEL')):
            self.assertEqual(server.main([]),'beta')
            self.assertNotIn('LTM_CHANNEL',os.environ)

    def test_isolated_pdf_worker(self):
        with patch.object(desktop_entry.runpy, 'run_module') as worker, patch.object(desktop_entry.server, 'main') as start:
            desktop_entry.main(['--ltm-read-s13'])
        worker.assert_called_once_with('s13_reader', run_name='__main__')
        start.assert_not_called()
