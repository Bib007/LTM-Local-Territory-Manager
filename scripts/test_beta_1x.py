"""Focused checks for independent 1.x beta packages and versioning."""
import hashlib
import unittest
from unittest.mock import patch

import build_beta
import build_beta_1x
import version_policy


class IndependentBetaTests(unittest.TestCase):
    def test_build_keeps_channels_and_checksums_separate(self):
        fixtures = {
            'distrikt/translations/en.yaml': (b'network:\n  8788/tcp: Private page\n', 0o644),
            'distrikt/config.yaml': (b'name: Local Territory Manager Beta\nslug: distrikt_beta\n8788/tcp: 8788\n', 0o644),
            'distrikt/run.sh': (b'--port 8788 --data-dir /data/distrikt-beta\n', 0o755),
            'distrikt/app/access.py': (b"cookie='distrikt_beta_session'\n", 0o644),
            'distrikt/app/profile_routes.py': (b"cookie='ltm_profiles_beta' if beta else 'ltm_profiles'\n", 0o644),
            'repository.yaml': (b'name: Local Territory Manager - Beta\nurl: repo#beta\n', 0o644),
        }
        with patch.object(build_beta.release, 'version', return_value='1.16.1-beta.1'), \
             patch.object(build_beta, 'entries', return_value=fixtures.copy()):
            result = build_beta_1x.entries()
        config = result['distrikt/config.yaml'][0]
        self.assertIn(b'name: Local Territory Manager 1.x Beta', config)
        self.assertIn(b'8789/tcp: Private page', result['distrikt/translations/en.yaml'][0])
        self.assertIn(b'(CHANGELOG.da.md)', result['distrikt/DOCS.md'][0])
        self.assertIn(b'slug: distrikt_beta_1x', config)
        self.assertIn(b'8789/tcp: 8789', config)
        self.assertIn(b'--port 8789 --data-dir /data/distrikt-beta-1x', result['distrikt/run.sh'][0])
        for path, shared, separate in (
            ('distrikt/app/access.py', b"'distrikt_beta_session'", b"'distrikt_beta_1x_session'"),
            ('distrikt/app/profile_routes.py', b"'ltm_profiles_beta'", b"'ltm_profiles_beta_1x'"),
        ):
            self.assertIn(shared, fixtures[path][0])
            self.assertNotIn(shared, result[path][0])
            self.assertIn(separate, result[path][0])
        self.assertIn(b'#beta-1x', result['repository.yaml'][0])
        self.assertIn(hashlib.sha256(config).hexdigest().encode(), result['SHA256SUMS.txt'][0])

    def test_1x_rejects_2x_source(self):
        with patch.object(build_beta.release, 'version', return_value='2.0.0-beta.1'):
            with self.assertRaises(ValueError):
                build_beta_1x.entries()

    def test_version_policy_keeps_tags_and_main_ancestry(self):
        tags = ['v1.16.0', 'v2.0.0-beta.6']
        args = ('beta-1x', '1.16.1-beta.1', '1.16.0', tags, {}, 'head')
        self.assertEqual(str(version_policy.validate(*args)), '1.16.1-beta.1')
        with self.assertRaises(ValueError):
            version_policy.validate(*args, main_synced=False)
        with self.assertRaises(ValueError):
            version_policy.validate('beta-1x', '1.16.1-beta.1', '1.16.0',
                                    tags + ['v1.16.1-beta.1'], {'v1.16.1-beta.1': 'other'}, 'head')
        with self.assertRaises(ValueError):
            version_policy.validate('beta-1x', '1.16.1-beta.2', '1.16.0', tags, {}, 'head')


if __name__ == '__main__':
    unittest.main()
