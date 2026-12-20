"""Private 2.0 Desktop launch, including a real temporary local service."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "distrikt" / "app"
ENTRY = APP / "desktop_beta_entry.py"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(APP))
import build_native_desktop as native
import desktop_beta_entry as entry


class PrivateDesktopBetaTests(unittest.TestCase):
    def test_build_uses_same_beta_identity_and_separate_entry(self):
        with patch.object(native.sys, "platform", "darwin"), patch.object(native, "version",
                return_value="1.16.0-beta.2"):
            candidate = native.command("/tmp/unwritten-build", private_portal_beta=True)
            normal = native.command("/tmp/unwritten-build")
        identity = lambda command: command[command.index("--osx-bundle-identifier") + 1]
        self.assertEqual(identity(candidate), identity(normal))
        self.assertEqual(identity(candidate), "org.localterritorymanager.ltm.beta")
        self.assertEqual(Path(candidate[-1]), ENTRY)
        self.assertEqual(Path(normal[-1]), APP / "desktop_entry.py")
        self.assertTrue(any("candidate.json" in item for item in candidate))
        self.assertFalse(any("candidate.json" in item for item in normal))
        with patch.object(native.sys, "platform", "darwin"), patch.object(native, "version",
                return_value="1.16.0"):
            self.assertEqual(identity(native.command("/tmp/unwritten-build")), "org.localterritorymanager.ltm")
            with self.assertRaises(RuntimeError):
                native.command("/tmp/unwritten-build", private_portal_beta=True)

    def test_missing_frozen_candidate_config_fails_before_profile_lookup(self):
        with tempfile.TemporaryDirectory() as work, patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "_MEIPASS", work, create=True), patch.object(entry, "_paths") as profile:
            with self.assertRaises(ValueError):
                entry.main([])
            profile.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "private candidate currently uses the macOS profile layout")
    def test_real_candidate_uses_only_marked_profile_and_restarts(self):
        with tempfile.TemporaryDirectory() as work:
            home = Path(work)
            support = home / "Library" / "Application Support"
            support.mkdir(parents=True)
            canaries = {}
            for name in ("Distrikt", "Distrikt-beta"):
                folder = support / name
                folder.mkdir()
                old = folder / "existing-data"
                old.write_bytes(b"fictional old profile untouched")
                canaries[old] = old.read_bytes()
            data = support / entry.PROFILE
            env = dict(os.environ, HOME=work, DISTRIKT_DATA_DIR=str(support / "Distrikt-beta"),
                       DISTRIKT_HOME_ASSISTANT="1", PYTHONDONTWRITEBYTECODE="1")

            native_executable = os.environ.get("LTM_PRIVATE_NATIVE_EXECUTABLE")
            command = [str(Path(native_executable).resolve())] if native_executable else [sys.executable, str(ENTRY)]

            def execute(*args, check=True):
                return subprocess.run([*command, *args], env=env, check=check,
                                      capture_output=True, timeout=30, text=True)

            def at(path, body=None, token=None):
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["X-Distrikt-Token"] = token
                request = Request(info["url"] + path, headers=headers,
                                  data=json.dumps(body).encode() if body is not None else None)
                with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
                    return json.load(response)

            self.assertNotEqual(execute("--data-dir", str(support / "Distrikt-beta"), check=False).returncode, 0)
            data.symlink_to(support / "Distrikt-beta", target_is_directory=True)
            self.assertNotEqual(execute("--no-browser", check=False).returncode, 0)
            data.unlink()
            data.mkdir(mode=0o700)
            unrelated = data / "unknown"
            unrelated.write_text("untouched")
            self.assertNotEqual(execute("--no-browser", check=False).returncode, 0)
            self.assertEqual(unrelated.read_text(), "untouched")
            unrelated.unlink()
            data.rmdir()
            try:
                execute("--no-browser")
                info = json.loads((data / "run.json").read_text())
                self.assertTrue(info["url"].startswith("http://127.0.0.1:"))
                self.assertEqual(at("/api/ping")["version"], "2.0.0-beta.1")
                self.assertTrue(at("/api/ping")["private_portal_beta"])
                self.assertIsNone(at("/api/update-check", token=info["token"]))
                with self.assertRaises(HTTPError) as caught:
                    at("/api/restore/apply", {"token": "fictional"}, info["token"])
                self.assertEqual(caught.exception.code, 403)
                first = at("/api/state", token=info["token"])
                self.assertEqual(len([c for c in first["cards"] if c["number"].startswith("TEST-")]), 3)
                card = at("/api/mutate", {"action": "card.save", "data": {"number": "TEST-99", "temporary": True}},
                          info["token"])["result"]
                execute("--stop")
                # The existing Store lock can still be releasing after /shutdown.
                for _ in range(100):
                    if not (data / "run.json").exists():
                        break
                    time.sleep(.025)
                execute("--no-browser")
                info = json.loads((data / "run.json").read_text())
                self.assertIn(card["id"], {c["id"] for c in at("/api/state", token=info["token"])["cards"]})
                profile = {"name": "Fiktiv administrator", "password": "Fictional candidate password 20!"}
                self.assertTrue(at("/api/profiles/activate", {"confirmation": "AKTIVÉR PROFILER", **profile},
                                   info["token"])["ok"])
                opener = build_opener(ProxyHandler({}))
                with opener.open(Request(info["url"] + "/api/login",
                                         data=json.dumps(profile).encode(), headers={"Content-Type": "application/json"}),
                                 timeout=3) as response:
                    self.assertTrue(json.load(response)["ok"])
                    cookie = response.headers["Set-Cookie"].split(";", 1)[0]
                with opener.open(Request(info["url"] + "/", headers={"Cookie": cookie}), timeout=3) as response:
                    html = response.read().decode()
                csrf = re.search(r'<meta name="app-token" content="([^"]+)"', html).group(1)
                headers = {"Cookie": cookie, "X-Distrikt-Token": csrf, "Content-Type": "application/json"}
                with opener.open(Request(info["url"] + "/api/portal/connection-test", headers=headers, data=b'{}'),
                                 timeout=3) as response:
                    self.assertEqual(json.load(response), {"ok": True, "result": {"transport": "unavailable"}})
            finally:
                execute("--stop", check=False)
            for old, content in canaries.items():
                self.assertEqual(old.read_bytes(), content)
                self.assertEqual(list(old.parent.iterdir()), [old])
