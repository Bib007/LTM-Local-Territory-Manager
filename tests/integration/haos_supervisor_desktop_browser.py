"""Chromium talks to the real Supervisor-started, unmapped Desktop listener."""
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

ORIGIN = "http://127.0.0.1:8788"
FETCH = r"""
import base64, json, sys
from http.client import HTTPConnection

method, path, headers, raw = json.load(sys.stdin)
assert method in ('GET', 'POST') and path.startswith('/') and '\r' not in path and '\n' not in path
body = base64.b64decode(raw, validate=True)
allowed = {'content-type', 'origin', 'referer', 'cookie', 'sec-fetch-site', 'x-distrikt-token'}
request_headers = {name: value for name, value in headers if name.lower() in allowed}
conn = HTTPConnection('127.0.0.1', 8788, timeout=5)
try:
    conn.request(method, path, body=body if method == 'POST' else None, headers=request_headers)
    with conn.getresponse() as reply:
        headers = {name: value for name, value in reply.getheaders() if name.lower() not in
                   {'transfer-encoding', 'content-length', 'connection'}}
        print(json.dumps([reply.status, headers, base64.b64encode(reply.read()).decode()]))
finally:
    conn.close()
"""


def check(outer, app, phase, work):
    assert re.fullmatch(r"ltm-supervisor-\d+-\d+", outer)
    assert re.fullmatch(r"(?:app|addon)_local_distrikt_beta", app)
    assert phase in {"upgraded", "restarted"}
    proxy = ["docker", "exec", "-i", outer, "docker", "exec", "-i",
             "--user", "10002:10002", app, "python3", "-c", FETCH]

    def forward(request, target):
        sent = json.dumps([request.method, target, list(request.all_headers().items()),
                           base64.b64encode(request.post_data_buffer or b"").decode()]).encode()
        response = subprocess.run(proxy, input=sent, capture_output=True, timeout=10, check=True).stdout
        return json.loads(response)

    def serve(route):
        req = route.request
        address = urlsplit(req.url)
        if f"{address.scheme}://{address.netloc}" != ORIGIN or req.method not in {"GET", "POST"}:
            route.abort()
            return
        path = address.path or "/"
        if address.query:
            path += "?" + address.query
        status, headers, body = forward(req, path)
        route.fulfill(status=status, headers=headers, body=base64.b64decode(body))

    # Supervisor marks the app started before its HTTP listener is ready.
    deadline = time.monotonic() + 30
    while True:
        probe = subprocess.run(proxy, input=b'["GET","/api/ping",[],""]',
                               capture_output=True, timeout=10)
        if probe.returncode == 0 and json.loads(probe.stdout)[0] == 200:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("Desktop loopback was not available")
        time.sleep(1)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-background-networking"])
        page = browser.new_context(service_workers="block").new_page()
        page.set_default_timeout(30_000)
        page.route("**/*", serve)
        page.goto(ORIGIN, wait_until="domcontentloaded")
        page.locator("#loginPassword").fill("ci-fictional-beta10-only")
        print("Desktop browser loaded the packaged login form: " + phase, flush=True)
        with page.expect_response(lambda response: response.url == ORIGIN + "/api/login") as login:
            page.locator("#loginForm button[type=submit]").click()
        # Successful login immediately replaces the document. Chromium may
        # discard the old response body by the time the test asks for it.
        # Assert status and the authenticated workspace that the app itself loads.
        assert login.value.status == 200, "Desktop login returned HTTP " + str(login.value.status)
        print("Desktop browser received HTTP 200 on login: " + phase, flush=True)
        page.wait_for_function("!document.querySelector('#loginPassword') && typeof state === 'object' && state?.cards?.length === 3")
        cards = page.evaluate("state.cards.map(({id, number}) => [number, id])")
        assert {number for number, _ in cards} == {"TEST-1", "TEST-2", "TEST-3"}
        assert len({card_id for _, card_id in cards}) == 3
        card_ids = work / "desktop-browser-cards"
        if phase == "upgraded":
            with card_ids.open("x") as stream:
                json.dump(sorted(cards), stream)
        else:
            assert json.loads(card_ids.read_text()) == sorted(cards)
        page.unroute_all(behavior="wait")
        browser.close()
    print("Chromium signed into Supervisor Desktop and read the same three seeded cards: " + phase)


if __name__ == "__main__":
    if (len(sys.argv) != 5 or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or
            os.environ.get("GITHUB_EVENT_NAME") != "pull_request" or
            os.environ.get("GITHUB_HEAD_REF") != "feature/ltm2-g41-fictional-pair-marker"):
        raise SystemExit(64)
    try:
        check(sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4]))
    except Exception as error:
        raise SystemExit(f"Fictional Supervisor Desktop browser failed in {sys.argv[3]}: {type(error).__name__}.") from None
