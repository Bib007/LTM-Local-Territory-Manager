"""Check real existing package manifests without publishing or building installers."""
from pathlib import Path, PurePosixPath
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_release
import build_beta
import build_tracks


class PackageIsolation(unittest.TestCase):
    def test_actual_release_manifests(self):
        sources = [('program', build_release.files()), ('HA beta', build_beta.entries())]
        sources.extend((track, build_tracks.entries(track)) for track in build_tracks.TRACKS)
        for name, entries in sources:
            with self.subTest(package=name):
                self.assertTrue(entries)
                for entry in entries:
                    parts = PurePosixPath(entry).parts
                    self.assertFalse(set(parts) & {'portal', 'ltm_portal'}, entry)
                    self.assertNotIn(('shared', 'contracts'), list(zip(parts, parts[1:])), entry)
                    self.assertNotIn(('tests', 'integration'), list(zip(parts, parts[1:])), entry)
                    self.assertFalse(entry.endswith('portal.sqlite3'), entry)

    def test_native_ha_contexts(self):
        native = (ROOT / 'scripts/build_native_desktop.py').read_text()
        self.assertIn('APP = ROOT / "distrikt" / "app"', native)
        self.assertIn('TEMPLATES = ROOT / "distrikt" / "templates"', native)
        docker = (ROOT / 'distrikt/Dockerfile').read_text()
        copies = [line.strip() for line in docker.splitlines() if line.strip().startswith('COPY ')]
        self.assertEqual(copies, ['COPY app ./app', 'COPY templates ./templates', 'COPY run.sh /run.sh'])
        self.assertFalse((ROOT / 'ltm_portal/config.yaml').exists())
        self.assertFalse((ROOT / 'ltm_portal/Dockerfile').exists())


if __name__ == '__main__':
    unittest.main()
