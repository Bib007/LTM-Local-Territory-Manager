"""One fictional Chromium credential across an actual test Supervisor update.

The browser stays on the runner. Every request goes through private stdio to
the app's verified Unix TLS socket; no Tunnel, DNS, ports or real accounts.
"""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

HOST = "betaportal.localterritorymanager.com"
ORIGIN = "https://" + HOST
APP = r"(?:app|addon)_local_ltm_portal_fixture_preview"
DESKTOP = r"(?:app|addon)_local_distrikt_beta"
DESKTOP_REQUEST = r"""
from http.cookiejar import CookieJar
import json, re, sys, time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

phase = sys.argv[1]
assert phase in ('offer', 'restart', 'return')
host = 'http://127.0.0.1:8788'
client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

def call(path, data=None, token=None):
    headers = {} if data is None else {'Content-Type': 'application/json', 'Origin': host}
    if token:
        headers['X-Distrikt-Token'] = token
    req = Request(host + path, headers=headers,
                  data=None if data is None else json.dumps(data).encode('ascii'))
    with client.open(req, timeout=14) as reply:
        assert reply.status == 200 and reply.url == host + path
        return reply.read(2_000_001)

for attempt in range(10):
    try:
        assert json.loads(call('/api/ping'))['version'] == '2.0.0-beta.1'
        break
    except OSError:
        if attempt == 9:
            raise
        time.sleep(1)

assert json.loads(call('/api/login', {'password': 'ci-fictional-beta10-only'})) == {'ok': True}
html = call('/').decode('utf-8')
token = re.search(r'<meta name="app-token" content="([a-zA-Z0-9_-]+)">', html)
assert token
state = json.loads(call('/api/state', token=token[1]))
cards = [card['id'] for card in state['cards'] if card['number'] == 'TEST-BRIDGE']
assert len(cards) == 1
assert state['fictional_haos_sync'] == ('ready' if phase == 'offer' else 'sent')
if phase != 'restart':
    expected = 'sent' if phase == 'offer' else 'returned'
    for attempt in range(5):
        result = json.loads(call('/api/portal/fictional-haos-transfer', {'action': phase}, token[1]))
        if result.get('state') != 'busy':
            break
        time.sleep(.25)  # Only retry a known no-write 'busy'; no ambiguous retries.
    assert result == {'ok': True, 'state': expected}
    assert json.loads(call('/api/state', token=token[1]))['fictional_haos_sync'] == expected
print(json.dumps(cards[0]))
"""

LAUNCH = r"""
from pathlib import Path
import sys
import traceback
config = Path(sys.argv[1])
phase = sys.argv[2]
assert phase in ("before", "after", "restart")
runtime = config / ("run-" + phase)
try:
    from portal.container.haos_public_beta_tunnel import _ephemeral_origin_identity
    from scripts.ltm2_public_beta_login import run
    if phase != "before" and config == Path("/config/public-beta"):
        import scripts.ltm2_haos_paired_receiver as receiver
        original_serve = receiver.serve
        def diagnostic_serve(*args, **kwargs):
            try:
                return original_serve(*args, **kwargs)
            except Exception as error:
                frames = [(Path(frame.filename).name, frame.lineno)
                          for frame in traceback.extract_tb(error.__traceback__)]
                details = " ".join(f"{name}:{line}" for name, line in frames[-5:])
                (config / ("ci-receiver-error-" + phase)).write_text(type(error).__name__ + " " + details)
                raise
        receiver.serve = diagnostic_serve
    runtime.mkdir(mode=0o700)
    cert, key, roots = _ephemeral_origin_identity(runtime)
    run(enabled=True, bundle=Path('/opt/ltm/content.mjs').read_bytes(), runtime_directory=runtime,
        beta_config=config, certificate=cert, key=key, ca_bundle=roots)
except Exception as error:
    # Preserve only code locations, never arguments or the exception contents.
    frames = [(Path(frame.filename).name, frame.lineno) for frame in traceback.extract_tb(error.__traceback__)]
    details = " ".join(f"{name}:{line}" for name, line in frames[-5:])
    (config / ("ci-origin-error-" + phase)).write_text(type(error).__name__ + " " + details)
    raise SystemExit(1)

"""
REQUEST = r"""
import base64, json, socket, ssl, sys
from http.client import HTTPResponse
from pathlib import Path
from scripts.ltm2_public_beta_login import SOCKET_NAME
runtime = Path(sys.argv[1])
host = sys.argv[2]
method, path, headers, body = json.load(sys.stdin)
assert method in ('GET', 'POST') and path.startswith('/') and '\r' not in path and '\n' not in path
body = base64.b64decode(body, validate=True)
fields = [('host', host), ('connection', 'close')]
fields.extend((name, value) for name, value in headers if name.lower() not in
              {'host', 'connection', 'content-length', 'transfer-encoding', 'accept-encoding'})
if method == 'POST':
    fields.append(('content-length', str(len(body))))
tls = ssl.create_default_context(cafile=str(runtime / 'origin-ca.pem'))
with socket.socket(socket.AF_UNIX) as raw:
    raw.settimeout(8)
    raw.connect(str(runtime / SOCKET_NAME))
    with tls.wrap_socket(raw, server_hostname=host) as stream:
        request = f'{method} {path} HTTP/1.1\r\n'
        request += ''.join(f'{name}: {value}\r\n' for name, value in fields) + '\r\n'
        stream.sendall(request.encode('ascii') + body)
        with HTTPResponse(stream) as reply:
            reply.begin()
            print(json.dumps([reply.status, dict((name, value) for name, value in reply.getheaders()
                 if name.lower() not in {'transfer-encoding', 'content-length', 'connection'}),
                 base64.b64encode(reply.read()).decode()]))
"""


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def cycle(outer, initial, work, *, verify_restart=False, paired=False, legacy_only=False):
    from playwright.sync_api import sync_playwright

    require(bool(re.fullmatch(r"ltm-supervisor-\d+-\d+", outer)), "fixture supervisor name")
    require(bool(re.fullmatch(APP, initial)), "fixture app name")

    config = "/config/public-beta" if paired or legacy_only else "/config/ci-passkey"

    def inner(app, *args, root=False, detached=False, payload=None):
        require(bool(re.fullmatch(APP, app)), "fixture app name")
        flags = ["-d"] if detached else ["-i"]
        uid = "0:0" if root else "10001:10001"
        command = ["docker", "exec", "-i", outer, "docker", "exec", *flags, "--user", uid, app, *args]
        return subprocess.run(command, input=payload, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=16, check=True).stdout

    def start(app, phase):
        if phase == "before":
            inner(app, "install", "-d", "-m", "0700", "-o", "10001", "-g", "10001", config, root=True)
        else:
            inner(app, "test", "-d", config + "/run-before")
        runtime = config + "/run-" + phase
        inner(app, "python", "-c", LAUNCH, config, phase, detached=True)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                profile = json.loads(inner(app, "cat", runtime + "/portal-device-login.json"))
                require(profile["url"].startswith(ORIGIN + "/#device-key="), "fixture login origin")
                inner(app, "test", "-S", runtime + "/beta-origin.sock")
                return runtime, profile
            except (subprocess.CalledProcessError, json.JSONDecodeError):
                try:
                    details = inner(app, "cat", config + "/ci-origin-error-" + phase).decode()
                except subprocess.CalledProcessError:
                    time.sleep(.25)
                else:
                    if re.fullmatch(r"[a-zA-Z]+(?: [a-zA-Z0-9._<>-]{1,60}:[0-9]+){1,5}", details):
                        print(f"Portal origin startup failed ({phase}): {details}", flush=True)
                    raise RuntimeError("private app login exited during startup") from None
        raise RuntimeError("private app login did not become ready")

    app = initial
    runtime, before = start(app, "before")
    require(bool(before["invitation"]), "fixture signup available")

    def route_request(route):
        req = route.request
        address = urlsplit(req.url)
        if (address.scheme, address.netloc) != ("https", HOST) or req.method not in {"GET", "POST"}:
            route.abort()
            return
        target = address.path or "/"
        if address.query:
            target += "?" + address.query
        payload = json.dumps([req.method, target, list(req.all_headers().items()),
                              base64.b64encode(req.post_data_buffer or b"").decode()]).encode()
        response = inner(app, "python", "-c", REQUEST, runtime, HOST, payload=payload)
        status, headers, body = json.loads(response)
        route.fulfill(status=status, headers=headers, body=base64.b64decode(body))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"),
                                     args=["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"])
        context = browser.new_context(locale="en-US", service_workers="block")
        page = context.new_page()
        page.set_default_timeout(15_000)
        page.route("**/*", route_request)
        cdp = context.new_cdp_session(page)
        cdp.send("WebAuthn.enable")
        cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
            "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
            "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
        }})
        page.goto(before["url"])
        page.get_by_role("button", name="I have an invitation").click()
        page.get_by_label("Invitation code").fill(before["invitation"])
        page.get_by_role("button", name="Verify invitation").click()
        page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
        page.get_by_role("button", name="Continue on this device").click()
        if legacy_only:
            page.get_by_role("button", name="Sign out of the test", exact=True).wait_for()
            print("Fictional passkey registered on installed Portal 0.1.4.", flush=True)
            return
        page.get_by_role("button", name="Load available territories").click()
        page.get_by_role("button", name="Take territory · Territory TEST-001", exact=True).click()
        page.get_by_role("button", name="Confirm assignment", exact=True).click()
        page.get_by_text("Test card saved here. Nothing was sent to Desktop.", exact=True).wait_for()
        page.goto("about:blank")
        context.clear_cookies()
        (work / "passkey-before").touch(exist_ok=False)
        def wait_signal(phase, timeout):
            signal = work / ("start-" + phase)
            deadline = time.monotonic() + timeout
            while not signal.exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Supervisor did not signal the " + phase + " app")
                time.sleep(.4)
            return signal.read_text().splitlines()

        def sign_in(restored):
            page.goto(restored["url"])
            page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
            page.get_by_role("button", name="Continue on this device", exact=True).click()
            page.get_by_role("button", name="Sign out of the test", exact=True).wait_for()

        def desktop(app_name, phase):
            require(bool(re.fullmatch(DESKTOP, app_name)), "fixture Desktop name")
            result = subprocess.run(
                ["docker", "exec", outer, "docker", "exec", "--user", "10002:10002",
                 app_name, "python3", "-c", DESKTOP_REQUEST, phase],
                capture_output=True, timeout=35)
            if result.returncode:
                # The fixture contains synthetic data, but log only traceback
                # locations and exception class, never response bodies or tokens.
                print(f"Desktop fixture exit: {result.returncode}; stdout bytes: {len(result.stdout)}; stderr bytes: {len(result.stderr)}", flush=True)
                output = (result.stdout + b"\n" + result.stderr).decode("utf-8", errors="replace")
                for marker in ("No such container", "is not running", "OCI runtime exec failed",
                               "executable file not found", "permission denied", "Traceback"):
                    if marker.lower() in output.lower():
                        print("Desktop fixture diagnostic: " + marker, flush=True)
                for line in output.splitlines():
                    frame = re.fullmatch(r'\s*File "([^"/]{1,60})", line ([0-9]+)(?:, in [a-zA-Z0-9_<>]+)?', line)
                    kind = re.fullmatch(r'([A-Za-z][A-Za-z0-9_.]*(?:Error|Exception))(?::.*)?', line)
                    if frame:
                        print("Desktop fixture frame: " + frame.group(1) + ":" + frame.group(2), flush=True)
                    elif kind:
                        print("Desktop fixture exception: " + kind.group(1), flush=True)
            require(result.returncode == 0, "Desktop " + phase + " did not complete")
            return json.loads(result.stdout)

        def wait_paired_listener(app_name, phase):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                # Read only socket state. A TCP readiness probe would take
                # a slot on the application listener's mTLS accept queue.
                ready = inner(app_name, "python", "-c",
                    "from scripts.ltm2_haos_peer_bridge import OWNED_SYNC_PORT; "
                    "port=f':{OWNED_SYNC_PORT:04X}'; "
                    "print(any(line.split()[1].endswith(port) and line.split()[3] == '0A' "
                    "for line in open('/proc/net/tcp').read().splitlines()[1:]))")
                if ready.strip() == b"True":
                    return
                time.sleep(.25)
            try:
                details = inner(app_name, "cat", config + "/ci-receiver-error-" + phase).decode()
                if re.fullmatch(r"[a-zA-Z]+(?: [a-zA-Z0-9._<>-]{1,60}:[0-9]+){1,5}", details):
                    print("Paired receiver startup failed: " + details, flush=True)
            except subprocess.CalledProcessError:
                print("Paired receiver exited without a captured exception.", flush=True)
            raise RuntimeError("paired listener unavailable")

        def open_ib():
            page.get_by_role("button", name="View map · Territory TEST-BRIDGE", exact=True).click()
            page.get_by_role("heading", name="Territory map · TEST-BRIDGE", exact=True).wait_for()
            page.locator("[data-map-outline][d^='M']").wait_for(state="attached")
            page.get_by_role("button", name="Show approved addresses", exact=True).click()
            page.get_by_text("Fiktiv Testvej 1", exact=True).wait_for()
            page.locator('time[datetime="2026-12-01"]').wait_for()
            require(page.get_by_role("button", name="Show S-12 back", exact=True).count() == 0
                    or not page.get_by_role("button", name="Show S-12 back", exact=True).is_visible(),
                    "protected S-12 back is not available")

        if paired:
            app, desktop_app = wait_signal("after", 720)
            runtime, updated = start(app, "after")
            require(updated["url"] == before["url"] and updated["invitation"] is None,
                    "same start link, no new invitation")
            wait_paired_listener(app, "after")
            identifier = desktop(desktop_app, "offer")
            sign_in(updated)
            page.get_by_role("button", name="Load available territories", exact=True).click()
            page.get_by_role("button", name="Take territory · Territory TEST-BRIDGE", exact=True).click()
            page.get_by_role("button", name="Confirm assignment", exact=True).click()
            page.get_by_text("The territory is saved in Portal. Desktop syncs separately.", exact=True).wait_for()
            open_ib()
            page.goto("about:blank")
            context.clear_cookies()
            (work / "pair-claimed").touch(exist_ok=False)
            print("Fictional Desktop offered the card; Portal claimed it and read the map and approved IB.", flush=True)

            app, desktop_app = wait_signal("restart", 140)
            require(desktop(desktop_app, "restart") == identifier, "same Desktop card after restart")
            runtime, restarted = start(app, "restart")
            require(restarted["url"] == before["url"] and restarted["invitation"] is None,
                    "same start link after restart without invitation")
            wait_paired_listener(app, "restart")
            sign_in(restarted)
            open_ib()
            page.get_by_role("button", name="Back to My territories", exact=True).click()
            page.get_by_role("button", name="Return territory · Territory TEST-BRIDGE", exact=True).click()
            page.get_by_role("button", name="Confirm return", exact=True).click()
            page.get_by_text("The return is saved in Portal. Desktop sync happens separately.", exact=True).wait_for()
            page.get_by_text("You have no active territories.", exact=True).wait_for()
            require(desktop(desktop_app, "return") == identifier, "same Desktop card returned")
            page.get_by_role("button", name="Sign out of the test", exact=True).click()
            page.unroute_all(behavior="wait")
            print("Same fictional Portal passkey and active card survived restart; Desktop durably received the return.", flush=True)
            return

        def reopen(phase, timeout):
            nonlocal app, runtime
            app, = wait_signal(phase, timeout)
            runtime, after = start(app, phase)
            require(after["url"] == before["url"] and after["invitation"] is None,
                    "preserved start link without invitation")
            sign_in(after)
            page.get_by_role("button", name="View map · Territory TEST-001", exact=True).click()
            page.get_by_role("heading", name="Territory map · TEST-001", exact=True).wait_for()
            print("Chromium used the same fictional Portal passkey and retained card: " + phase, flush=True)

        reopen("after", 540)
        if verify_restart:
            page.goto("about:blank")
            context.clear_cookies()
            (work / "passkey-updated").touch(exist_ok=False)
            reopen("restart", 90)


if __name__ == "__main__":
    flags = sys.argv[4:]
    legacy_only = flags == ["--existing-portal"]
    branch = "feature/ltm2-haos-congregation-beta" if legacy_only else "feature/ltm2-g41-fictional-pair-marker"
    if (len(sys.argv) < 4 or flags not in ([], ["--fresh-profile"], ["--paired-full"], ["--existing-portal"])
            or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("GITHUB_EVENT_NAME") != "pull_request"
            or os.environ.get("GITHUB_HEAD_REF") != branch):
        raise SystemExit(64)
    work = Path(sys.argv[3])
    try:
        cycle(sys.argv[1], sys.argv[2], work, verify_restart=bool(flags) and not legacy_only,
              paired=flags == ["--paired-full"], legacy_only=legacy_only)
    except Exception as error:
        phase = "after-upgrade" if (work / "passkey-before").exists() else "before-upgrade"
        reason = str(error) if isinstance(error, RuntimeError) and str(error) in {
            "private app login did not become ready", "private app login exited during startup",
            "same start link, no new invitation", "same start link after restart without invitation",
            "paired listener unavailable", "fixture login origin", "fixture app name",
            "Desktop offer did not complete", "Desktop restart did not complete", "Desktop return did not complete",
            "preserved start link without invitation",
        } else type(error).__name__
        raise SystemExit(f"Fictional Supervisor passkey test failed in {phase}: {reason}.") from None
