"""Install-free, CI-only virtual passkey journey from the fixed peer container."""
import argparse
import json
from pathlib import Path
import re
import sys

from portal_private_rp_hop import CA, HOST, PORT, PORTAL
from scripts.ltm2_haos_private_browser_login import _browser_journey
from scripts.ltm2_haos_portal_app import PROFILE
from scripts.ltm2_v2_fictional_chromium import chromium_profile

EXACT_ORIGIN = f"https://{HOST}:{PORT}"
MAX_HANDOFF = 4096


def parse_handoff(raw):
    if not 0 < len(raw) <= MAX_HANDOFF:
        raise ValueError("Invalid fictional browser handoff size")
    info = json.loads(raw)
    if type(info) is not dict or set(info) != {"profile", "url", "invitation"}:
        raise ValueError("Invalid fictional browser handoff fields")
    if info["profile"] != PROFILE:
        raise ValueError("Expected private fictional profile")
    url, invitation = info["url"], info["invitation"]
    prefix = EXACT_ORIGIN + "/#fixture-key="
    if not isinstance(url, str) or not url.startswith(prefix) or not re.fullmatch(r"[a-f0-9]{64}", url[len(prefix):]):
        raise ValueError("Expected exact fixed private test origin and descriptor pin")
    if not isinstance(invitation, str) or not 1 <= len(invitation) <= 1024:
        raise ValueError("Missing or invalid fictional invitation")
    return url, invitation


def browser_journey(raw):
    from playwright.sync_api import sync_playwright

    url, invitation = parse_handoff(raw)
    with chromium_profile(Path(CA)) as (env, args), sync_playwright() as pw:
        route = f"--host-resolver-rules=MAP {HOST} {PORTAL}, MAP * ~NOTFOUND"
        args = [a for a in args if not a.startswith(("--user-data-dir=", "--host-resolver-rules="))]
        env = {k: v for k, v in env.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        browser = pw.chromium.launch(env=env, args=[*args, route])
        try:
            context = browser.new_context(locale="en-US", viewport={"width": 390, "height": 780},
                                          has_touch=True, ignore_https_errors=False)
            _browser_journey(context, url, invitation)
        finally:
            browser.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.parse_args()
    try:
        browser_journey(sys.stdin.buffer.read(MAX_HANDOFF + 1))
    except Exception as error:
        # Never disclose the one-shot handoff, even in a browser assertion.
        cli.exit(1, f"Separate fictional browser passkey journey failed ({type(error).__name__}).\n")
    print("Separate isolated Chromium registered, signed out and signed in again with a virtual passkey.")
