"""HAOS-shaped fictional browser login on the isolated Portal RP, not Ingress."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import queue
import time
from urllib.parse import urlsplit

from portal.config import PRIVATE_FIXTURE_RP
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_haos_private_runtime_probe import BUNDLE, MAX_ASSET
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_chromium import chromium_profile
from scripts.ltm2_v2_fictional_run import run_trial

_INPUTS = ("certificate", "key", "ca_bundle", "peer_ca",
           "desktop_cert", "desktop_key", "portal_cert", "portal_key")


def _credentials(directory):
    directory = Path(directory)
    _safe_ancestors(directory)
    _private(directory, directory=True)
    return {name: directory / (name + (".key" if name.endswith("key") else ".pem")) for name in _INPUTS}


def provision(directory):
    """Prepare a separate temporary fictional trust capsule, once."""
    paths = _credentials(directory)
    if any(Path(directory).iterdir()):
        raise ValueError("The test input folder must be empty")
    with disposable_certificates() as identities:
        for name, path in paths.items():
            with path.open("xb") as file:
                path.chmod(0o600)
                file.write(identities[name].read_bytes())


def _browser_journey(context, url, invitation):
    target = urlsplit(url)
    if (target.scheme, target.hostname, target.path, target.query) != ("https", PRIVATE_FIXTURE_RP, "/", ""):
        raise RuntimeError("Not the dedicated fictional browser origin")
    page = context.new_page()
    page.set_default_timeout(8_000)
    origin = f"https://{target.netloc}"
    # A browser must not mount the login form from an unverified descriptor.
    page.goto(origin + "/#fixture-key=" + "0"*64)
    page.wait_for_load_state("networkidle")
    if page.get_by_role("button", name="I have an invitation").is_visible():
        raise RuntimeError("Portal rendered login using a wrong descriptor pin")
    page.close()
    page = context.new_page()
    page.set_default_timeout(8_000)
    page.goto(url)
    if page.evaluate("window.isSecureContext && location.origin") != origin:
        raise RuntimeError("Missing authenticated HTTPS browser origin")
    metadata = page.evaluate("""async () => {
      const reply = await fetch('/fixture-v2-sign-in', {redirect:'error'});
      return [reply.ok, await reply.json(), (await fetch('/v1/sync/exchange')).status];
    }""")
    if (not metadata[0] or metadata[1].get("auth_only") is not True
            or metadata[1].get("synthetic_ib_display") is not False or metadata[2] != 404):
        raise RuntimeError("Login-only Portal unexpectedly exposes a sync or domain route")
    cdp = context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    page.get_by_role("button", name="I have an invitation").click()
    page.get_by_label("Invitation code").fill(invitation)
    page.get_by_role("button", name="Verify invitation").click()
    page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
    page.get_by_role("button", name="Continue on this device").click()
    confirmed = page.get_by_text("Sign-in confirmed", exact=False)
    confirmed.wait_for()
    page.get_by_role("button", name="Sign out of the test").click()
    page.get_by_text("Test sign-in ended.").wait_for()
    page.get_by_role("button", name="Sign in with a passkey").click()
    page.get_by_role("button", name="Continue on this device").click()
    confirmed.wait_for()
    if page.get_by_role("button", name="Load available territories").is_visible():
        raise RuntimeError("Login-only mode advertised a card action")
    page.get_by_role("button", name="Sign out of the test").click()
    page.get_by_text("Test sign-in ended.").wait_for()


def probe(bundle, directory, *, browser_path=None):
    from playwright.sync_api import sync_playwright

    if type(bundle) is not bytes or not 1 <= len(bundle) <= MAX_ASSET:
        raise ValueError("An exact locally staged browser bundle is required")
    certificates = _credentials(directory)
    for path in certificates.values():
        _private(path)
    launch = queue.Queue(maxsize=1)

    with chromium_profile(certificates["ca_bundle"]) as (env, args), sync_playwright() as pw:
        # No inherited external proxy for the dedicated private browser; its
        # resolver rules constrain all page requests to the fictional RP.
        browser_env = {k: v for k, v in env.items()
                       if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        browser = pw.chromium.launch(executable_path=browser_path, env=browser_env,
                                     args=[a for a in args if not a.startswith("--user-data-dir=")])
        try:
            context = browser.new_context(locale="en-US", viewport={"width": 390, "height": 780},
                                          has_touch=True, ignore_https_errors=False)
            with ThreadPoolExecutor(max_workers=1) as pool:
                work = pool.submit(run_trial, bundle=bundle, auth_only=True, finish_in=45,
                    on_ready=lambda *values: launch.put_nowait(values), **certificates)
                deadline = time.monotonic() + 15
                while launch.empty():
                    if work.done():
                        work.result()
                        raise RuntimeError("Portal did not deliver an isolated launch context")
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Portal launch was not ready")
                    time.sleep(.025)
                server, url, invitation = launch.get_nowait()
                try:
                    while not server.started and time.monotonic() < deadline:
                        time.sleep(.025)
                    if not server.started:
                        raise RuntimeError("Portal did not bind the verified browser origin")
                    _browser_journey(context, url, invitation)
                finally:
                    server.stop()
                if work.result(timeout=8) != {"desktop_confirmed": False, "desktop_committed_through": 0}:
                    raise RuntimeError("The isolated sign-in path unexpectedly changed Desktop")
        finally:
            browser.close()
    return {"portal_https": True, "virtual_passkey_signup": True, "virtual_passkey_relogin": True,
            "logout": True, "sync_route": False, "physical_device": False, "persistent_haos_login": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("action", choices=("provision", "test"))
    parser.add_argument("--certificate-directory", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=BUNDLE)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    if args.action == "provision":
        provision(args.certificate_directory)
    else:
        try:
            with args.bundle.open("rb") as source:
                result = probe(source.read(MAX_ASSET + 1), args.certificate_directory,
                               browser_path=args.chromium)
        except Exception as error:
            # Browser exceptions can include fill() arguments and the launch
            # path. Never expose the temporary invitation in CI output.
            parser.exit(1, f"Private browser login did not complete ({type(error).__name__}).\n")
        print(json.dumps(result, sort_keys=True))
