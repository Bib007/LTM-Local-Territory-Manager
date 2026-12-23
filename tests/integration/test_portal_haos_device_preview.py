"""Existing HAOS preview identity, process opt-in, and clean fixture shutdown."""
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portal.container import haos_preview


class DevicePreviewTests(unittest.TestCase):
    def test_device_login_is_an_explicit_supervisor_boolean(self):
        with TemporaryDirectory() as work:
            options = Path(work) / "options.json"
            self.assertFalse(haos_preview.device_login_requested(options))
            for value, expected in ((None, False), (False, False), ("true", False), (True, True)):
                options.write_text(json.dumps({"private_device_login": value}))
                self.assertEqual(haos_preview.device_login_requested(options), expected)

    def test_ingress_lifespan_stops_the_separate_opt_in_child(self):
        @contextmanager
        def store(*args):
            yield Path("/fictional-db")

        async def exercise(opted):
            app = haos_preview.create_preview_app(store=store, device_login=opted)
            async with app.router.lifespan_context(app):
                self.assertEqual(app.state.path, Path("/fictional-db"))
            self.assertIsNone(app.state.path)

        with (patch.object(haos_preview, "database_ready", return_value=True),
              patch.object(haos_preview.subprocess, "Popen") as popen):
            asyncio.run(exercise(False))
            popen.assert_not_called()
            popen.return_value.poll.return_value = None
            asyncio.run(exercise(True))
            self.assertEqual(popen.call_args.args[0][-2:], ["-m", "portal.container.haos_device_preview"])
            popen.return_value.terminate.assert_called_once()
            popen.return_value.wait.assert_called_once_with(timeout=8)


    def test_paired_probe_never_replaces_public_passkey_child(self):
        @contextmanager
        def store(*args):
            yield Path("/fictional-db")

        async def exercise(opted):
            app = haos_preview.create_preview_app(store=store, public_beta=True, paired_connection=opted)
            async with app.router.lifespan_context(app):
                pass

        for is_ci, peer_home in (
            (False, Path("/config/fictional-peer")),
            (True, Path("/data/ltm2-private-home/ci-fictional-peer")),
        ):
            with self.subTest(is_ci=is_ci):
                def capsule_exists(path):
                    if path.name == "ci-local-peer":
                        return is_ci
                    return path == peer_home / "peer.json"

                with (patch.object(haos_preview, "database_ready", return_value=True),
                      patch.object(haos_preview.Path, "is_file", autospec=True, side_effect=capsule_exists),
                      patch.object(haos_preview.subprocess, "Popen") as popen):
                    asyncio.run(exercise(False))
                    self.assertEqual(popen.call_count, 1)
                    self.assertEqual(popen.call_args.args[0][-2:], ["-m", "portal.container.haos_public_beta_tunnel"])
                    popen.reset_mock()
                    asyncio.run(exercise(True))
                    self.assertEqual(popen.call_count, 2)
                    self.assertEqual(popen.call_args_list[0].args[0][-1], "portal.container.haos_public_beta_tunnel")
                    self.assertEqual(popen.call_args_list[1].args[0][-4:],
                                     ["--private-fictional", "--existing-channel", "portal-service", str(peer_home)])
