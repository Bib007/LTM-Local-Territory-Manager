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
