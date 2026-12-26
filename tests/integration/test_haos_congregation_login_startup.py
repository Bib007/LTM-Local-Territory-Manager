"""Normal paired startup selects one auth owner and a private invitation handoff."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from portal import haos_invitation_handoff as handoff
from portal.access_policy import AccessDenied
from portal.container.haos_preview import _login_launchers, _paired_slot_present
from portal.haos_deployment import BETA_ORIGIN
from portal.haos_publisher_invitation import PublisherInvitation


class CongregationLoginStartupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.account = str(uuid4())
        self.code = "c" * 64
        self.link = f"{BETA_ORIGIN}/#account={self.account}&device-key=" + "a" * 64

    def test_normal_pairing_reuses_beta_switch_without_starting_legacy_login(self):
        flags = dict(paired_candidate=True, congregation_transport=True, rehearsal=False,
                     device_login=False, public_beta=True)
        launcher, legacy = _login_launchers(self.home, **flags)
        self.assertIs(launcher["open_owned_accounts"], handoff.open_paired_group_mail_login)
        self.assertTrue(callable(launcher["open_owned_origin"]))
        self.assertFalse(legacy)
        self.assertEqual(_login_launchers(self.home, **{**flags, "congregation_transport": False}),
                         ({}, True))
        self.assertEqual(_login_launchers(self.home, **{**flags, "public_beta": False}),
                         ({}, False))

    def test_switching_off_pairing_does_not_reopen_the_previous_login(self):
        from portal.haos_deployment import FILE

        slot = self.home / "deployment"
        flags = dict(paired_candidate=True, congregation_transport=False, rehearsal=False,
                     device_login=False, public_beta=True)
        self.assertFalse(_paired_slot_present(slot))
        self.assertEqual(_login_launchers(self.home, **flags), ({}, True))
        slot.mkdir(mode=0o700)
        (slot / FILE).touch()
        self.assertTrue(_paired_slot_present(slot))
        muted = {**flags, "paired_state_present": _paired_slot_present(slot)}
        self.assertEqual(_login_launchers(self.home, **muted), ({}, False))
        with self.assertRaisesRegex(ValueError, "must not reopen"):
            _login_launchers(self.home, **{**muted, "device_login": True, "public_beta": False})
        launchers, legacy = _login_launchers(self.home, **{**muted, "congregation_transport": True})
        self.assertIs(launchers["open_owned_accounts"], handoff.open_paired_group_mail_login)
        self.assertFalse(legacy)
        self.assertTrue((slot / FILE).is_file())

    def test_normal_worker_publishes_to_local_one_time_handoff_only(self):
        ticks = [100]
        box = handoff.InvitationHandoff(self.home / "handoff", clock=lambda: ticks[0])
        invitation = PublisherInvitation(BETA_ORIGIN, self.code, self.account, 200)
        from types import SimpleNamespace
        runtime = SimpleNamespace()
        seen = []

        @contextmanager
        def account_runtime(**options):
            seen.append(options)
            yield runtime

        with patch.object(handoff, "_app_handoff", return_value=box), \
                patch("portal.haos_account_runtime.open_existing_haos_beta_login", account_runtime), \
                patch("portal.haos_browser_login.publisher_start_link", return_value=self.link) as linked:
            with handoff.open_congregation_login() as owner:
                self.assertIs(owner, runtime)
                self.assertEqual(set(seen[0]), {"_normal_sink"})
                seen[0]["_normal_sink"](invitation)
                linked.assert_called_once_with(runtime, invitation)
                self.assertEqual(owner._invitation_handoff(self.account)["code"], self.code)
        self.assertEqual(box.pending(), [self.account])
        self.assertNotIn(self.code, box.take(self.account)["link"])
        with self.assertRaises(FileNotFoundError):
            box.take(self.account)

    def test_stock_paired_group_mail_uses_no_fixture_sink(self):
        box = handoff.InvitationHandoff(self.home / "handoff")
        with patch.object(handoff,"_app_handoff",return_value=box), \
                patch("portal.haos_account_runtime.open_existing_haos_beta_login") as account_runtime:
            with handoff.open_paired_group_mail_login():
                kwargs=account_runtime.call_args.kwargs
                self.assertIs(kwargs["_transfer_mail_handoff"],True)
                self.assertIs(kwargs["_reviewed_transfer_browser"],True)
                self.assertNotIn("_transfer_handoff_sink",kwargs)
                self.assertTrue(callable(kwargs["_normal_sink"]))
            with self.assertRaises(AccessDenied), handoff.open_congregation_login(
                    _transfer_mail_handoff=True,_reviewed_transfer_sink=lambda *_:None):
                self.fail("A fixture sink and stock mail must not coexist")

    def test_repeated_handoff_does_not_replace_code_and_expiry_removes_pending_copy(self):
        ticks = [100]
        box = handoff.InvitationHandoff(self.home / "handoff", clock=lambda: ticks[0])
        invite = PublisherInvitation(BETA_ORIGIN, self.code, self.account, 200)
        box.put(invite, self.link)
        with self.assertRaises(FileExistsError):
            box.put(PublisherInvitation(BETA_ORIGIN, "d" * 64, self.account, 220), self.link)
        self.assertEqual(box.take(self.account)["code"], self.code)
        box.put(invite, self.link)
        ticks[0] = 200
        self.assertEqual(box.pending(), [])
        with self.assertRaises(AccessDenied):
            box.put(invite, self.link)

    def test_committed_reissue_replaces_expired_but_not_live_handoff(self):
        ticks = [100]
        box = handoff.InvitationHandoff(self.home / "handoff", clock=lambda: ticks[0])
        box.put(PublisherInvitation(BETA_ORIGIN, self.code, self.account, 200), self.link)
        renewal = PublisherInvitation(BETA_ORIGIN, "d" * 64, self.account, 220, reissued=True)
        with self.assertRaises(AccessDenied):
            box.put(renewal, self.link)
        self.assertEqual(box.read_for_new_enrollment(self.account)["code"], self.code)
        ticks[0] = 200
        box.put(renewal, self.link)
        self.assertEqual(box.take(self.account)["code"], renewal.code)

    def test_committed_reset_replaces_live_handoff_without_changing_account(self):
        box = handoff.InvitationHandoff(self.home / "handoff", clock=lambda: 100)
        box.put(PublisherInvitation(BETA_ORIGIN, self.code, self.account, 200), self.link)
        reset = PublisherInvitation(BETA_ORIGIN, "d" * 64, self.account, 220, reissued=True, reset=True)
        box.put(reset, self.link)
        self.assertEqual(box.take(self.account)["code"], reset.code)

    def test_rejects_mismatched_account_or_code_in_url(self):
        box = handoff.InvitationHandoff(self.home / "handoff", clock=lambda: 100)
        invite = PublisherInvitation(BETA_ORIGIN, self.code, self.account, 200)
        for link in (self.link.replace(self.account, str(uuid4())), self.link + "&code=" + self.code):
            with self.assertRaises(AccessDenied):
                box.put(invite, link)
        self.assertEqual(box.pending(), [])


if __name__ == "__main__":
    unittest.main()
