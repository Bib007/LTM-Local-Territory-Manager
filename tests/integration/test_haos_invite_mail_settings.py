from pathlib import Path
from tempfile import TemporaryDirectory
import stat
import unittest

from portal.haos_invite_mail import BetaInviteMail
from portal.haos_invite_mail_settings import InviteMailSettings
from test_haos_invite_mail import Connection, KEY, RECIPIENT


class InviteMailSettingsTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "invite-mail"
        self.connection = Connection()
        self.legacy = BetaInviteMail(self.path,recipients=(RECIPIENT,),key=KEY,connect=lambda _:self.connection)

    def test_existing_config_is_left_in_place_until_explicit_save(self):
        manager = InviteMailSettings(self.path,legacy_mailer=self.legacy)
        self.assertEqual(manager.state(),{"mode":"legacy"})
        self.assertIs(manager.mailer(),self.legacy)
        self.assertEqual(manager.pause(),{"mode":"paused","can_resume":True,"can_adopt_legacy":True})
        reopened = InviteMailSettings(self.path,legacy_mailer=self.legacy)
        self.assertEqual(reopened.state(),{"mode":"paused","can_resume":True,"can_adopt_legacy":True})
        self.assertIsNone(reopened.mailer())
        self.assertEqual(reopened.resume(),{"mode":"legacy"})
        self.assertIs(reopened.mailer(),self.legacy)
        self.assertFalse(reopened.mailer().reviewed_address)
        self.assertEqual(self.connection.posts,[])

    def test_adopt_is_write_only_and_survives_restart(self):
        manager = InviteMailSettings(self.path,legacy_mailer=self.legacy)
        self.assertEqual(manager.adopt_legacy(),{"mode":"reviewed"})
        reopened = InviteMailSettings(self.path,legacy_mailer=self.legacy)
        self.assertEqual(reopened.state(),{"mode":"reviewed"})
        self.assertTrue(reopened.mailer().reviewed_address)
        self.assertEqual(stat.S_IMODE((self.path/"mail-settings.json").stat().st_mode),0o600)
        with self.assertRaises(PermissionError):
            reopened.adopt_legacy()
        self.assertEqual(reopened.pause(),{"mode":"paused","can_resume":True})
        # The adopted key stays private; Home Assistant may no longer be
        # supplying the old configuration at this point.
        without_legacy = InviteMailSettings(self.path)
        self.assertIsNone(without_legacy.mailer())
        self.assertNotIn(KEY,repr(without_legacy.state()))
        self.assertEqual(without_legacy.resume(),{"mode":"reviewed"})
        self.assertTrue(without_legacy.mailer().reviewed_address)
        self.assertEqual(stat.S_IMODE((self.path/"mail-settings.json").stat().st_mode),0o600)
        self.assertEqual(self.connection.posts,[])

    def test_adopt_paused_legacy_without_enabling_mail_then_skip_legacy_options(self):
        old = InviteMailSettings(self.path,legacy_mailer=self.legacy)
        old.pause()
        self.assertIsNone(old.mailer())
        self.assertEqual(old.adopt_legacy(),{"mode":"paused","can_resume":True})
        self.assertIsNone(old.mailer())
        # Skip the intermediate release; no old options remain on restart.
        current = InviteMailSettings(self.path)
        self.assertEqual(current.state(),{"mode":"paused","can_resume":True})
        self.assertIsNone(current.mailer())
        self.assertNotIn(KEY,repr(current.state()))
        with self.assertRaises(PermissionError):
            current.adopt_legacy()
        self.assertEqual(current.resume(),{"mode":"reviewed"})
        self.assertTrue(current.mailer().reviewed_address)
        self.assertEqual(current.mailer()._key,KEY)
        self.assertEqual(self.connection.posts,[])

    def test_configure_from_scratch_and_rotate_without_resuming_or_sending(self):
        manager = InviteMailSettings(self.path)
        self.assertEqual(manager.state(), {"mode":"unconfigured"})
        self.assertEqual(manager.configure(KEY), {"mode":"reviewed"})
        reopened = InviteMailSettings(self.path)
        self.assertEqual(reopened.mailer()._key,KEY)
        self.assertEqual(reopened.pause(), {"mode":"paused","can_resume":True})
        replacement = "replacement-key-only-for-tests"
        self.assertEqual(reopened.configure(replacement), {"mode":"paused","can_resume":True})
        with self.assertRaises(PermissionError):
            reopened.configure("invalid")
        after_rotation = InviteMailSettings(self.path)
        self.assertIsNone(after_rotation.mailer())
        self.assertNotIn(replacement, repr(after_rotation.state()))
        self.assertEqual(after_rotation.resume(), {"mode":"reviewed"})
        self.assertEqual(after_rotation.mailer()._key,replacement)
        self.assertEqual(self.connection.posts,[])

    def test_unsafe_local_override_fails_closed_instead_of_using_legacy_sender(self):
        manager = InviteMailSettings(self.path,legacy_mailer=self.legacy)
        manager.state()
        (self.path/"mail-settings.json").symlink_to(self.path/"missing")
        with self.assertRaises(ValueError):
            manager.mailer()
