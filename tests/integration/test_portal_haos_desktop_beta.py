"""Private Desktop HAOS capsule: live HTTP and separate fictional data."""
import contextlib
from http.client import HTTPConnection, RemoteDisconnected
import importlib.util
import json
import os
import socket
from pathlib import Path
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[2]
STAGED = os.environ.get("LTM_PRIVATE_HAOS_DESKTOP_STAGE")
ENTRY = Path(STAGED).resolve() / "runner.py" if STAGED else ROOT / "scripts/haos_desktop_beta/runner.py"
SPEC = importlib.util.spec_from_file_location("haos_desktop_beta_runner", ENTRY)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)
PREFIX = "/api/hassio_ingress/" + "fictitious-prefix-1234567"


@contextlib.contextmanager
def live(base, *, allowed="127.0.0.1"):
    with runner.boot(base, bind="127.0.0.1", port=0, supervisor_ip=allowed) as gateway:
        worker = threading.Thread(target=gateway.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        worker.start()
        try:
            yield gateway.server_port
        finally:
            gateway.shutdown()
            worker.join(5)


def request(port, path, *, value=None, csrf=None, cookie=None, headers=None, prefix=PREFIX):
    all_headers = {"X-Forwarded-Prefix": prefix}
    if value is not None:
        all_headers.update({"Content-Type": "application/json", "X-LTM-HAOS-Desktop": "1"})
    if csrf:
        all_headers["X-Distrikt-Token"] = csrf
    if cookie:
        all_headers["Cookie"] = cookie
    all_headers.update(headers or {})
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET" if value is None else "POST", path,
                     body=json.dumps(value) if value is not None else None, headers=all_headers)
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


class HaosDesktopCapsuleTests(unittest.TestCase):
    def test_ingress_real_desktop_admin_and_persistence(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            old_beta = folder / "existing-beta-profile"
            old_beta.mkdir()
            canary = old_beta / "do-not-read"
            canary.write_bytes(b"untouched")
            base = folder / "capsule-volume"
            base.mkdir(mode=0o700)
            user = {"name": "Fiktiv HA-testadministrator", "password": "Fictional only password 20!"}

            def result(port, path, *, expected=200, **args):
                status, headers, raw = request(port, path, **args)
                self.assertEqual(status, expected, raw)
                return headers, json.loads(raw)

            def login(port):
                headers, _ = result(port, "/api/login", value=user)
                header = headers["Set-Cookie"]
                self.assertIn(f"Path={PREFIX}/; Secure; HttpOnly; SameSite=Strict", header)
                cookie = header.split(";", 1)[0]
                self.assertTrue(cookie.startswith(runner.COOKIE + "="))
                _, session = result(port, "/api/bootstrap", cookie=cookie)
                self.assertTrue(session["signed_in"])
                return {"cookie": cookie, "csrf": session["csrf"]}

            with live(base) as port:
                self.assertEqual(request(port, "/", prefix="/untrusted")[0], 403)
                self.assertEqual(request(port, "/", headers={"Host": "invalid/authority"})[0], 403)
                result(port, "/api/login", value=user, headers={"X-LTM-HAOS-Desktop": "0"}, expected=403)
                self.assertIn(b'src="operator.js"', request(port, "/")[2])
                self.assertIn(b'api/portal/connection-test', request(port, "/operator.js")[2])
                _, first = result(port, "/api/bootstrap")
                self.assertFalse(first["profiles"])
                result(port, "/api/profiles/activate", value={**user, "confirmation": "AKTIVÉR PROFILER"},
                       csrf=first["csrf"])
                result(port, "/api/state", expected=401)
                session = login(port)
                _, state = result(port, "/api/state", **session)
                self.assertEqual(sorted(x["number"] for x in state["cards"]), ["TEST-1", "TEST-2", "TEST-3"])
                self.assertEqual(state["settings"]["portal_setup"]["state"], "disabled")

                def mutate(action, data):
                    _, prior = result(port, "/api/state", **session)
                    return result(port, "/api/mutate", **session,
                                  value={"action": action, "data": data,
                                         "profile_snapshot": prior["profile"]["snapshot"]})

                mutate("portal.setup.enable", {})
                mutate("portal.setup.address", {"origin": "https://portal.example.test"})
                _, outcome = result(port, "/api/portal/connection-test", value={}, **session)
                self.assertEqual(outcome, {"ok": True, "result": {"transport": "unavailable"}})
                result(port, "/api/update-check", expected=404, **session)
                result(port, "/api/restore/apply", value={}, expected=404, **session)
                result(port, "/api/mutate", value={"action": "card.save", "data": {}},
                       expected=403, **session)
                headers, _ = result(port, "/api/logout", value={}, **session)
                self.assertTrue(headers["Set-Cookie"].endswith("Max-Age=0"))

            with live(base) as port:
                result(port, "/api/state", expected=401, **session)
                _, state = result(port, "/api/state", **login(port))
                self.assertEqual(state["settings"]["portal_setup"]["origin"], "https://portal.example.test")
                self.assertEqual(len(state["cards"]), 3)
            self.assertEqual(canary.read_bytes(), b"untouched")
            self.assertEqual(list(old_beta.iterdir()), [canary])

    def test_operator_connection_reports_authenticated_quarantine_only(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        try:
            from scripts import ltm2_haos_peer_bridge as bridge
        except ModuleNotFoundError as e:
            if e.name not in ("cryptography", "h11"):
                raise
            self.skipTest("Fictional peer runtime dependencies unavailable")
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        base, portal = root / "capsule-volume", root / "portal"
        desktop_peer = root / runner.PEER_FOLDER
        for path in (base, portal, desktop_peer):
            path.mkdir(mode=0o700)
        from scripts.ltm2_haos_portal_app import PEER_PROFILE, serve
        bridge.prepare(portal, desktop_peer)
        bridge.prepare_journal(desktop_peer)
        options = root / "portal-options.json"
        options.write_text(json.dumps({"profile": PEER_PROFILE, "origin": ""}))
        before = (portal / "portal.sqlite3").read_bytes()
        addresses = {bridge.PORTAL: "127.0.0.2", bridge.DESKTOP: "127.0.0.3"}
        with socket.socket() as test_socket:
            test_socket.bind((addresses[bridge.PORTAL], 0))
            peer_port = test_socket.getsockname()[1]
        with live(base) as port:
            def call(path, *, expected=200, **args):
                status, headers, raw = request(port, path, **args)
                self.assertEqual(status, expected, raw)
                return headers, json.loads(raw)

            user = dict(name="Fiktiv HA-testadministrator", password="Fictional only password 20!")
            csrf = call("/api/bootstrap")[1]["csrf"]
            call("/api/profiles/activate", value={**user, "confirmation": "AKTIVÉR PROFILER"}, csrf=csrf)
            endpoint = "/api/portal/connection-test"
            call(endpoint, value={}, expected=401)
            headers, _ = call("/api/login", value=user)
            cookie = headers["Set-Cookie"].split(";", 1)[0]
            session = dict(cookie=cookie, csrf=call("/api/bootstrap", cookie=cookie)[1]["csrf"])

            def mutate(action, data):
                state = call("/api/state", **session)[1]
                call("/api/mutate", **session, value=dict(action=action, data=data,
                     profile_snapshot=state["profile"]["snapshot"]))

            mutate("portal.setup.enable", {})
            mutate("portal.setup.address", {"origin": "https://browser-only.invalid"})
            call(endpoint, value={"target": "other.invalid"}, expected=400, **session)

            ready = threading.Event()
            with patch.object(bridge, "_address", addresses.__getitem__), patch.object(bridge, "PORT", peer_port), \
                    patch.object(bridge, "print", lambda *_a, **_kw: ready.set(), create=True), ThreadPoolExecutor(1) as pool:
                receiver = pool.submit(serve, options_path=options, peer_dir=portal)
                self.assertTrue(ready.wait(5))
                self.assertEqual(call(endpoint, value={}, **session)[1]["result"]["transport"], "fixture_quarantined")
                view = call("/api/state", **session)[1]["settings"]["portal_setup"]
                self.assertEqual(view["last_probe"], "fixture_quarantined")
                self.assertEqual(view["state"], "setup")
                self.assertTrue(view["can_test_connection"])
                self.assertGreater(view["last_probe_remaining_ms"], 0)
                self.assertLessEqual(view["last_probe_remaining_ms"], 300000)

                self.assertEqual(receiver.result(5), "peer_finished")
                self.assertEqual((portal / "portal.sqlite3").read_bytes(), before)
                # Same paired material without an answering peer cannot re-use the old proof.
                self.assertEqual(call(endpoint, value={}, **session)[1]["result"]["transport"], "unverified")
                self.assertEqual(call("/api/state", **session)[1]["settings"]["portal_setup"]["last_probe"],
                                 "unverified")
            state = call("/api/state", **session)[1]["settings"]["portal_setup"]
            self.assertEqual(state["state"], "setup")
            self.assertEqual(state["origin"], "https://browser-only.invalid")
            (desktop_peer / "app.key").chmod(0o644)
            with patch.object(bridge, "desktop_once", side_effect=AssertionError("Unsafe credential was used")):
                self.assertEqual(call(endpoint, value={}, **session)[1]["result"]["transport"], "unverified")

    def test_wrong_socket_cannot_be_authorized_by_forwarding_headers(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            with live(base, allowed=runner.SUPERVISOR_IP) as port:
                with self.assertRaises((RemoteDisconnected, ConnectionResetError)):
                    request(port, "/", headers={"X-Forwarded-For": runner.SUPERVISOR_IP,
                                                "X-Remote-User-Name": "fake-admin"})

    def test_missing_marker_and_symlink_are_not_opened_as_desktop_profiles(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            legacy = base / "legacy"
            legacy.mkdir()
            canary = legacy / "existing.sqlite3"
            canary.write_bytes(b"untouched")
            (base / "profile").symlink_to(legacy, target_is_directory=True)
            with self.assertRaises((OSError, ValueError)):
                runner.open_profile(base)
            self.assertEqual(canary.read_bytes(), b"untouched")
