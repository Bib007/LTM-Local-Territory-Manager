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

from playwright.sync_api import sync_playwright

HOST = "betaportal.localterritorymanager.com"
ORIGIN = "https://" + HOST
APP = r"(?:app|addon)_local_ltm_portal_fixture_preview"
CONFIG = "/config/ci-passkey"
LAUNCH = r"""
from pathlib import Path
import sys
from portal.container.haos_public_beta_tunnel import _ephemeral_origin_identity
from scripts.ltm2_public_beta_login import run
config = Path(sys.argv[1])
runtime = config / ("run-" + sys.argv[2])
runtime.mkdir(mode=0o700)
cert, key, roots = _ephemeral_origin_identity(runtime)
run(enabled=True, bundle=Path('/opt/ltm/content.mjs').read_bytes(), runtime_directory=runtime,
    beta_config=config, certificate=cert, key=key, ca_bundle=roots)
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


def cycle(outer, initial, work, *, verify_restart=False):
    require(bool(re.fullmatch(r"ltm-supervisor-\d+-\d+", outer)), "fixture supervisor name")
    require(bool(re.fullmatch(APP, initial)), "fixture app name")

    def inner(app, *args, root=False, detached=False, payload=None):
        require(bool(re.fullmatch(APP, app)), "fixture app name")
        flags = ["-d"] if detached else ["-i"]
        uid = "0:0" if root else "10001:10001"
        command = ["docker", "exec", "-i", outer, "docker", "exec", *flags, "--user", uid, app, *args]
        return subprocess.run(command, input=payload, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=16, check=True).stdout

    def start(app, phase):
        if phase == "before":
            inner(app, "install", "-d", "-m", "0700", "-o", "10001", "-g", "10001", CONFIG, root=True)
        else:
            inner(app, "test", "-d", CONFIG + "/run-before")
        runtime = CONFIG + "/run-" + phase
        inner(app, "python", "-c", LAUNCH, CONFIG, phase, detached=True)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                profile = json.loads(inner(app, "cat", runtime + "/portal-device-login.json"))
                require(profile["url"].startswith(ORIGIN + "/#device-key="), "fixture login origin")
                inner(app, "test", "-S", runtime + "/beta-origin.sock")
                return runtime, profile
            except (subprocess.CalledProcessError, json.JSONDecodeError):
                time.sleep(.25)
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
        page.get_by_role("button", name="Load available territories").click()
        page.get_by_role("button", name="Take territory · Territory TEST-001", exact=True).click()
        page.get_by_role("button", name="Confirm assignment", exact=True).click()
        page.get_by_text("Test card saved here. Nothing was sent to Desktop.", exact=True).wait_for()
        page.goto("about:blank")
        context.clear_cookies()
        (work / "passkey-before").touch(exist_ok=False)
        def reopen(phase, timeout):
            nonlocal app, runtime
            signal = work / ("start-" + phase)
            deadline = time.monotonic() + timeout
            while not signal.exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Supervisor did not signal the " + phase + " app")
                time.sleep(.4)
            app = signal.read_text().strip()
            runtime, after = start(app, phase)
            require(after["url"] == before["url"] and after["invitation"] is None,
                    "preserved start link without invitation")
            page.goto(after["url"])
            page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
            page.get_by_role("button", name="Continue on this device", exact=True).click()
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
    if ((len(sys.argv) != 4 and sys.argv[4:] != ["--fresh-profile"]) or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("GITHUB_EVENT_NAME") != "pull_request" or
            os.environ.get("GITHUB_HEAD_REF") != "feature/ltm2-g41-fictional-pair-marker"):
        raise SystemExit(64)
    work = Path(sys.argv[3])
    try:
        cycle(sys.argv[1], sys.argv[2], work, verify_restart=len(sys.argv) == 5)
    except Exception as error:
        phase = "after-upgrade" if (work / "passkey-before").exists() else "before-upgrade"
        raise SystemExit(f"Fictional Supervisor passkey test failed in {phase}: {type(error).__name__}.") from None
