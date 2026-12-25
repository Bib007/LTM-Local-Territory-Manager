from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from haos_origin_admin import bind_origin_admin, RIGHTS
from portal.haos_deployment import BETA_ORIGIN


class DesktopOriginAdministrationTest(unittest.TestCase):
    def setUp(self):
        self.permissions = RIGHTS
        self.desk_only = False
        self.opt_in = True

        @contextmanager
        def authorized_session(token):
            self.assertEqual(token, "fictional-administrator")
            yield {"desk_only":self.desk_only,"permissions":self.permissions}

        def settings(*_):
            return {"portal_opt_in":self.opt_in,"portal_browser_origin":BETA_ORIGIN}

        self.server = SimpleNamespace(accounts=SimpleNamespace(authorized_session=authorized_session),
                                      store=SimpleNamespace(require=settings,lock=nullcontext()),
                                      portal_probe_lock=None)
        bind_origin_admin(self.server)

    def call(self, body):
        with patch("haos_origin_admin._available_portal_lock"), \
             patch("haos_origin_admin._reviewed_fictional_workspace",return_value=True):
            return self.server.haos_origin_admin("fictional-administrator",body)

    def test_disconnect_or_revocation_on_recheck_prevents_portal_commit(self):
        commits = []

        def exchange(wire,revalidate):
            self.assertEqual(wire["intent"]["mode"],"off")
            self.assertEqual(wire["intent"]["generation"],4)
            self.permissions = RIGHTS - {"roles.manage"}
            if revalidate():
                commits.append(wire)
            self.fail("revoked administrator was allowed to commit")

        with patch("haos_origin_admin.configure_paired_origin",side_effect=exchange):
            with self.assertRaises(PermissionError):
                self.call({"action":"configure","mode":"off","generation":4})
        self.assertFalse(commits)

    def test_disabled_desktop_or_invalid_request_does_not_contact_portal(self):
        with patch("haos_origin_admin.configure_paired_origin") as remote:
            with self.assertRaises(PermissionError):
                self.call({"action":"configure","mode":"off","generation":0,"path":"/config"})
            self.opt_in = False
            with self.assertRaises(PermissionError):
                self.call({"action":"status"})
            remote.assert_not_called()
