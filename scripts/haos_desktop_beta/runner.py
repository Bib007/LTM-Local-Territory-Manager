"""Supervisor-only UI over the real, loopback-only Desktop Server."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import threading

HERE = Path(__file__).resolve().parent
APP = HERE / "distrikt" / "app"
if not APP.is_dir():
    APP = HERE.parents[1] / "distrikt" / "app"
sys.path.insert(0, str(APP))
import server
from access import write_private
from desktop_outbox import OutboxQuarantined as LocalOutboxQuarantined
from store import Store

VERSION = "2.0.0-beta.1"
SUPERVISOR_IP = "172.30.32.2"
PREFIX = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]{20,128}")
HOST = re.compile(r"(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?")
COOKIE = "ltm_haos_desktop_beta1"
SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,128}")
CSRF_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,128}")
MARK = {"profile": "ltm-desktop-beta1-fictional", "schema": 1}
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/operator.js": ("operator.js", "text/javascript; charset=utf-8"),
          "/operator.css": ("operator.css", "text/css; charset=utf-8")}
POST = {"/api/login", "/api/logout", "/api/profiles/activate", "/api/portal/connection-test", "/api/mutate"}
PEER_FOLDER = "ltm-desktop-peer-fictional-beta1"
MUTATIONS = {"portal.setup.enable", "portal.setup.disable", "portal.setup.address"}


def _private(path, *, folder=False):
    st = path.lstat()
    correct_kind = stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    if not correct_kind or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("Den fiktive Desktop-mappe er ikke sikker.")


def peer_probe(capsule):
    """Report only a fresh authenticated Hello rejection from the fixed app peer."""
    def probe():
        try:
            # Provisioning belongs to the isolated runner. Never read a path,
            # browser origin, CA, or credential supplied by an HTTP client.
            _private(capsule, folder=True)
            for name in ("peer.json", "ca.pem", "app.pem", "app.key"):
                _private(capsule / name)
            from scripts.ltm2_haos_peer_bridge import desktop_once, PROFILE
            from distrikt.app.desktop_outbox import OutboxQuarantined
            try:
                observation = desktop_once(capsule, "hello", durable=True, bound=True)
            except (LocalOutboxQuarantined, OutboxQuarantined):
                return "unverified"
            if observation["profile"] == PROFILE and observation["status"] == 503:
                return "fixture_quarantined"
        except (OSError, ValueError, ImportError, KeyError, TypeError):
            pass
        return "unverified"
    return probe


def open_profile(base):
    """Provision only in the dedicated app-owned directory, never adopt an old profile."""
    _private(base, folder=True)
    data = base / "profile"
    marker = base / "profile.json"
    if not os.path.lexists(data) and not os.path.lexists(marker):
        if any(base.iterdir()):
            raise ValueError("Modelmappen indeholder ukendte data.")
        data.mkdir(mode=0o700)
        store = Store(data)
        try:
            store.mutate("settings.save", {"external_data_enabled": False})
            store.mutate("setup.onboarding.save", {
                "answers": {"mode": "desk", "boundary": "later", "cards": "numbers", "ib": "later"},
                "tour_completed": True,
            })
            for number in range(1, 4):
                store.mutate("card.save", {"number": f"TEST-{number}", "name": f"Fiktivt distrikt {number}",
                                           "temporary": True})
                store.mutate("publisher.save", {"name": f"Fiktiv forkynder {number}", "group": "Fiktiv gruppe"})
            write_private(marker, MARK)
            return store
        except BaseException:
            store.close()
            raise
    _private(marker)
    if json.loads(marker.read_text(encoding="utf-8")) != MARK:
        raise ValueError("Den eksisterende mappe er ikke Desktop Beta 1-prøven.")
    _private(data, folder=True)
    for folder, directories, files in os.walk(data, followlinks=False):
        for name in directories:
            current = Path(folder) / name
            status = current.lstat()
            if not stat.S_ISDIR(status.st_mode) or status.st_uid != os.getuid():
                raise ValueError("Testprofilen indeholder en sti, der ikke kan bruges sikkert.")
        for name in files:
            status = (Path(folder) / name).lstat()
            if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1 or status.st_uid != os.getuid():
                raise ValueError("Testprofilen indeholder en fil, der ikke kan bruges sikkert.")
    return Store(data)


class Ingress(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, desktop, *, supervisor_ip=SUPERVISOR_IP):
        self.desktop, self.supervisor_ip = desktop, supervisor_ip
        super().__init__(address, Handler)

    def verify_request(self, request, client_address):
        return client_address[0] == self.supervisor_ip


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # No session ID, Supervisor prefix, credentials or application data.
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def reply(self, status, value, *, media="application/json", cookie=None):
        data = json.dumps(value, ensure_ascii=False).encode() if media == "application/json" else value
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def check(self):
        host = self.headers.get_all("Host") or []
        prefix = self.headers.get_all("X-Forwarded-Prefix") or []
        if (self.client_address[0] != self.server.supervisor_ip or len(host) != 1 or not HOST.fullmatch(host[0])
                or len(prefix) != 1 or not PREFIX.fullmatch(prefix[0])):
            self.reply(403, {"error": "Kun via Home Assistant Ingress."})
            return None
        return prefix[0]

    def _session(self):
        headers = self.headers.get_all("Cookie") or []
        if len(headers) != 1:
            return ""
        try:
            cookies = SimpleCookie(headers[0])
            token = cookies[COOKIE].value if COOKIE in cookies else ""
        except CookieError:
            return ""
        return token if SESSION_TOKEN.fullmatch(token) else ""

    def do_GET(self):
        prefix = self.check()
        if prefix is None:
            return
        if self.path in ASSETS:
            name, media = ASSETS[self.path]
            return self.reply(200, (HERE / name).read_bytes(), media=media)
        if self.path == "/api/bootstrap":
            runtime = self.server.desktop.profiles
            token = self._session()
            active = bool(token) and runtime.valid(f"{runtime.cookie}={token}")
            csrf = runtime.csrf(token) if active else self.server.desktop.token if not runtime.enabled else None
            return self.reply(200, {"profiles": runtime.enabled, "signed_in": active, "csrf": csrf})
        if self.path == "/api/state":
            return self.forward(prefix, None)
        return self.reply(404, {"error": "Ikke en del af denne fiktive prøve."})

    def do_POST(self):
        prefix = self.check()
        if prefix is None:
            return
        if self.path not in POST:
            return self.reply(404, {"error": "Ikke en del af denne fiktive prøve."})
        if (self.headers.get_all("X-LTM-HAOS-Desktop") != ["1"]
                or self.headers.get_all("Content-Type") != ["application/json"]
                or self.headers.get_all("Transfer-Encoding")):
            return self.reply(403, {"error": "Brug den lokale fiktive Desktop-side."})
        try:
            lengths = self.headers.get_all("Content-Length") or []
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0]):
                raise ValueError
            length = int(lengths[0])
            if not 0 < length <= 8192:
                raise ValueError
            raw = self.rfile.read(length)
            data = json.loads(raw)
            if len(raw) != length or type(data) is not dict:
                raise ValueError
            if self.path == "/api/mutate" and data.get("action") not in MUTATIONS:
                return self.reply(403, {"error": "Kun Portal-opsætningen kan ændres i denne prøve."})
        except (OSError, ValueError, UnicodeError, TypeError):
            return self.reply(400, {"error": "Ugyldig anmodning."})
        return self.forward(prefix, raw)

    def forward(self, prefix, body):
        # Build every upstream authority header from known local values.
        # HA identity/proxy headers never authenticate a Desktop user.
        desktop = self.server.desktop
        headers = {"Host": f"127.0.0.1:{desktop.server_port}", "Origin": desktop.origin}
        access_token = self._session()
        if access_token:
            headers["Cookie"] = f"{desktop.profiles.cookie}={access_token}"
        csrf = self.headers.get_all("X-Distrikt-Token") or []
        if len(csrf) == 1 and CSRF_TOKEN.fullmatch(csrf[0]):
            headers["X-Distrikt-Token"] = csrf[0]
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection = HTTPConnection("127.0.0.1", desktop.server_port, timeout=20 if self.path == "/api/portal/connection-test" else 8)
        try:
            connection.request(self.command, self.path, body, headers)
            response = connection.getresponse()
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000 or response.getheader("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError
            decoded = json.loads(raw)
            cookie = None
            if self.path in ("/api/login", "/api/logout") and response.status == 200:
                values = SimpleCookie(response.getheader("Set-Cookie", ""))
                token = values[desktop.profiles.cookie].value
                if token and not SESSION_TOKEN.fullmatch(token):
                    raise ValueError
                max_age = "43200" if token else "0"
                cookie = f"{COOKIE}={token}; Path={prefix}/; Secure; HttpOnly; SameSite=Strict; Max-Age={max_age}"
        except (OSError, HTTPException, ValueError, CookieError, KeyError):
            return self.reply(502, {"error": "Desktop har ikke bekræftet anmodningen."})
        finally:
            connection.close()
        return self.reply(response.status, decoded, cookie=cookie)


@contextmanager
def boot(base, *, bind="0.0.0.0", port=8099, supervisor_ip=SUPERVISOR_IP):
    """Run the actual Desktop HTTP implementation, not a Portal emulator."""
    store = open_profile(base)
    previous = server.VERSION
    server.VERSION = VERSION
    desktop = gateway = thread = None
    try:
        desktop = server.Server(("127.0.0.1", 0), store)
        # No worker or route can check the public feed in this capsule.
        desktop.update_checker.fetcher = lambda: []
        private_peer = base.parent / PEER_FOLDER
        if os.path.lexists(private_peer):
            desktop.portal_transport_probe = peer_probe(private_peer)
        gateway = Ingress((bind, port), desktop, supervisor_ip=supervisor_ip)
        thread = threading.Thread(target=desktop.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        yield gateway
    finally:
        if gateway is not None:
            gateway.server_close()
        if thread is not None:
            desktop.shutdown()
            thread.join(5)
        if desktop is not None:
            desktop.server_close()
        store.close()
        server.VERSION = previous


def run_peer_fixture(capsule, action, **data):
    """Explicit local trial entry; no web/Ingress action can invoke it."""
    if Path(capsule).name != PEER_FOLDER:
        raise ValueError("A dedicated fictional Desktop peer capsule is required.")
    _private(capsule, folder=True)
    from scripts.ltm2_haos_peer_bridge import desktop_first_offer, desktop_return_poll
    operations = {"offer": desktop_first_offer, "return": desktop_return_poll}
    if action not in operations:
        raise ValueError("Unsupported Desktop fixture action.")
    return operations[action](capsule, **data)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Den fiktive Desktop-app accepterer ingen sti- eller netværksoverstyring.")
    with boot(Path("/data/ltm-desktop-fictional-beta1")) as gateway:
        def stop(*_):
            threading.Thread(target=gateway.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        gateway.serve_forever(poll_interval=.1)
