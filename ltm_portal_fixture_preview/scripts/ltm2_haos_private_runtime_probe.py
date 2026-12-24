"""Boot real Portal V2 and Desktop mTLS privately under the container's loopback.

No Supervisor API, permanent trust, Ingress, published ports, paired /data
or production adapters are used. A successful probe is not a mobile login.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import HTTPResponse
import json
from pathlib import Path
import socket
import ssl
import time
from urllib.parse import urlsplit

from portal import content_profile
from portal.config import LOOPBACK, PRIVATE_FIXTURE_RP
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_run import run_trial

BUNDLE = Path("/opt/ltm/content.mjs")
MAX_ASSET = 2_000_000


def _get(context, port, authority, path):
    with socket.create_connection((LOOPBACK, port), timeout=3) as raw:
        with context.wrap_socket(raw, server_hostname=PRIVATE_FIXTURE_RP) as peer:
            request = f"GET {path} HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n\r\n"
            peer.sendall(request.encode("ascii"))
            with HTTPResponse(peer) as response:
                response.begin()
                body = response.read(MAX_ASSET + 1)
                if len(body) > MAX_ASSET or response.getheader("Set-Cookie") is not None:
                    raise RuntimeError("Unexpected private Portal response")
                return response.status, body


def probe(bundle):
    if type(bundle) is not bytes or not 1 <= len(bundle) <= MAX_ASSET:
        raise ValueError("An exact locally staged browser bundle is required")
    with disposable_certificates() as credentials, ThreadPoolExecutor(max_workers=1) as pool:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.hostname_checks_common_name = False
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        context.load_verify_locations(cafile=str(credentials["ca_bundle"]))
        jobs, desktop = [], []

        def observe(server, url, invitation):
            try:
                for _ in range(120):
                    if server.started:
                        break
                    time.sleep(.025)
                if not server.started:
                    raise RuntimeError("Private Portal did not start")
                target = urlsplit(url)
                pin = target.fragment.removeprefix("fixture-key=")
                if (target.scheme, target.hostname, target.path, target.query) != (
                        "https", PRIVATE_FIXTURE_RP, "/", "") or not target.port or not invitation:
                    raise RuntimeError("Unexpected private launcher context")
                def get(path):
                    code, body = _get(context, target.port, target.netloc, path)
                    if code != 200 or invitation.encode() in body or pin.encode() in body:
                        raise RuntimeError("Private Portal route unexpectedly absent or sensitive")
                    return body

                if b'"/fixture-v2-start.mjs"' not in get("/"):
                    raise RuntimeError("Authenticated Portal shell was not staged")
                if get("/crypto.mjs") != bundle or not get("/portal.css"):
                    raise RuntimeError("Private Portal browser bundle was not served unchanged")
                metadata = json.loads(get("/fixture-v2-sign-in"))
                if (set(metadata) != {"descriptor", "account_id", "synthetic_ib_display"} or
                        metadata["descriptor"]["origin"] != f"https://{target.netloc}" or
                        metadata["synthetic_ib_display"] is not True or
                        content_profile.digest(metadata["descriptor"]) != pin):
                    raise RuntimeError("Portal descriptor does not match the out-of-band launch pin")
                if _get(context, target.port, "wrong-fixture.test", "/")[0] == 200:
                    raise RuntimeError("Portal accepted a foreign HTTPS authority")
                if _get(context, target.port, target.netloc, "/v1/sync/exchange")[0] == 200:
                    raise RuntimeError("Peer sync must not be a browser endpoint")
            finally:
                server.stop()

        result = run_trial(bundle=bundle, finish_in=20, **credentials,
                           on_ready=lambda *values: jobs.append(pool.submit(observe, *values)),
                           on_desktop_sync=desktop.append)
        if len(jobs) != 1:
            raise RuntimeError("Private runtime is not ready")
        jobs[0].result(timeout=5)
        expected = {"state": "no_receipt", "actions": {"claims": 0, "reviews_kept": 0, "returns": 0}}
        if (result != {"desktop_confirmed": False, "desktop_committed_through": 0}
                or desktop != [expected]):
            raise RuntimeError("A startup-only probe must not claim committed Desktop actions")
        return {"portal_https": True, "desktop_invitation": True, "mode": "private-fictional-loopback",
                "desktop_actions": "not_exercised", "haos_installable": False,
                "passkey_sign_in_exercised": False, "paired_restart_exercised": False}


def main():
    with BUNDLE.open("rb") as source:
        bundle = source.read(MAX_ASSET + 1)
    print(json.dumps(probe(bundle), sort_keys=True))


if __name__ == "__main__":
    main()
