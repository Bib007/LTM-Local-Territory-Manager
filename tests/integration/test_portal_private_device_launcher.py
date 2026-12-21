"""Private host launcher configuration and operator handoff, without LAN exposure."""
from contextlib import contextmanager
import json
from pathlib import Path
import ssl
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portal.device_access import PlanError
from portal.device_login import DeviceLoginHandoff
from scripts import ltm2_private_device_login as launcher
from test_portal_private_device_login import ORIGIN, plan


class PrivateDeviceLauncherTests(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(TemporaryDirectory())
        self.directory = Path(work)
        key = self.directory / "fixture.key"
        key.touch(mode=0o600)
        self.args = dict(bundle=b"// bundle", certificate=self.directory / "cert.pem",
                         key=key, ca_bundle=self.directory / "ca.pem",
                         handoff_directory=self.directory)
        self.path = self.directory / "portal-device-login.json"

    def test_default_off_and_existing_handoff_fail_before_listen(self):
        with patch.object(launcher, "verified_server_context") as tls:
            with self.assertRaises(PlanError):
                launcher.run(plan(), **self.args)
            self.path.write_text("existing", encoding="utf-8")
            with self.assertRaises(PlanError):
                launcher.run(plan(), enabled=True, **self.args)
            self.assertEqual(self.path.read_text(), "existing")
            tls.assert_not_called()

    def test_exact_listener_and_private_ephemeral_handoff(self):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        handoff = DeviceLoginHandoff(ORIGIN + "/#device-key=example", "fictional-code")
        closed = []

        @contextmanager
        def composition(*args, **kwargs):
            try:
                yield (self.assertTrue, handoff)
            finally:
                closed.append(True)

        def run(server):
            config = server.config
            self.assertEqual((config.host, config.port), ("192.168.10.2", 443))
            self.assertIs(config.ssl_context_factory(config, None), tls)
            self.assertFalse(config.proxy_headers or config.access_log)
            self.assertEqual(config.ws, "none")
            self.assertFalse(self.path.exists())
            with server.capture_signals():
                server.started = True
                server._handoff_file()
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
                self.assertEqual(json.loads(self.path.read_text()),
                                 {"url": handoff.url, "invitation": handoff.invitation})
            self.assertFalse(self.path.exists())
            self.assertEqual(closed, [True])

        with (patch.object(launcher, "verified_server_context", return_value=tls) as preflight,
              patch.object(launcher, "private_device_login", composition),
              patch.object(launcher._DeviceServer, "run", run)):
            launcher.run(plan(), enabled=True, **self.args)
        preflight.assert_called_once_with(ORIGIN, self.args["certificate"],
                                          self.args["key"], self.args["ca_bundle"])

    def test_handoff_does_not_replace_a_concurrent_file(self):
        data = DeviceLoginHandoff(ORIGIN, "fictional")
        with launcher._handoff(self.directory, data):
            with self.assertRaises(FileExistsError), launcher._handoff(self.directory, data):
                self.fail("exclusive creation required")
            self.assertTrue(self.path.exists())
        self.assertFalse(self.path.exists())
