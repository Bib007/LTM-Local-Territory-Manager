"""Private Supervisor entry point: explicit fictional login or peer trial."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from portal.config import PRIVATE_FIXTURE_RP
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_haos_private_browser_login import _credentials
from scripts.ltm2_haos_private_runtime_probe import BUNDLE, MAX_ASSET
from scripts.ltm2_v2_fictional_run import run_trial
from scripts.preflight_ltm2_private_https import origin_identity

OPTIONS = Path("/data/options.json")
TRUST = Path("/config/fictional-trust")
PEER_TRUST = Path("/config/fictional-peer")
HANDOFF_PARENT = Path("/tmp/ltm-portal-beta1-control")
WINDOW = 45
PROFILE = "fictional_auth_loopback"
PEER_PROFILE = "fictional_peer_only"


def strict_options(path):
    with Path(path).open("rb") as file:
        raw = file.read(4097)
    if len(raw) > 4096:
        raise ValueError("Invalid Portal test options")
    def fields(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Duplicate Portal test options")
        return values
    options = json.loads(raw, object_pairs_hook=fields)
    if type(options) is not dict or set(options) != {"origin", "profile"}:
        raise ValueError("Invalid Portal test options")
    if options["profile"] == "disabled" and options["origin"] == "":
        return None
    if options["profile"] == PEER_PROFILE and options["origin"] == "":
        return PEER_PROFILE
    if options["profile"] != PROFILE or type(options["origin"]) is not str:
        raise ValueError("Invalid Portal test profile")
    host, _, port = origin_identity(options["origin"])
    if host != PRIVATE_FIXTURE_RP or port is None or port in (8787, 8788, 8099, 9243):
        raise ValueError("An explicit isolated Portal HTTPS origin is required")
    return options["origin"]


def _write_handoff(folder, server, url, invitation):
    # No Ingress, environment variable, public URL or log receives the
    # temporary invite. The caller must be in the local fixture boundary.
    target = folder / "launch.json"
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump({"profile": PROFILE, "url": url, "invitation": invitation}, file)


def serve_peer_fixture(options_path, peer_dir, action, **data):
    """Run the paired test from Portal startup, never from Supervisor ingress.

    This Python-only entry is for an isolated launcher carrying the marker
    and handoff. Options by themselves never open a write path.
    """
    if strict_options(options_path) != PEER_PROFILE:
        raise ValueError("An explicit isolated peer profile is required")
    from scripts.ltm2_haos_peer_bridge import portal_first_offer, portal_return_poll
    operations = {"offer": portal_first_offer, "return": portal_return_poll}
    if action not in operations:
        raise ValueError("Unsupported Portal fixture action")
    return operations[action](peer_dir, **data)


def serve(*, options_path=OPTIONS, trust_dir=TRUST, bundle_path=BUNDLE, handoff=HANDOFF_PARENT,
          on_ready=None, peer_dir=PEER_TRUST):
    """Boot the existing real sign-in flow without exposing the listener."""
    origin = strict_options(options_path)
    if origin is None:
        return "disabled"
    if origin == PEER_PROFILE:
        from scripts.ltm2_haos_peer_bridge import portal_once
        portal_once(peer_dir, idle_timeout=30, bound=True)
        return "peer_finished"
    credentials = _credentials(trust_dir)
    for path in credentials.values():
        _private(path)
    with Path(bundle_path).open("rb") as file:
        bundle = file.read(MAX_ASSET + 1)
    if not 1 <= len(bundle) <= MAX_ASSET:
        raise ValueError("An exact staged browser bundle is required")
    folder = Path(handoff)
    _safe_ancestors(folder.parent)
    folder.mkdir(mode=0o700, exist_ok=True)
    _private(folder, directory=True)
    launch_file = folder / "launch.json"
    if os.path.lexists(launch_file):
        raise ValueError("Stale trial handoff")
    def announce(server, url, invitation):
        target = urlsplit(url)
        if f"{target.scheme}://{target.netloc}" != origin:
            raise ValueError("Unexpected trial browser origin")
        _write_handoff(folder, server, url, invitation)
        if on_ready is not None:
            on_ready(server, url, invitation)
    try:
        result = run_trial(bundle=bundle, auth_only=True, declared_origin=origin, finish_in=WINDOW,
                           on_ready=announce, **credentials)
        if result != {"desktop_confirmed": False, "desktop_committed_through": 0}:
            raise RuntimeError("Unexpected Portal test result")
        return "finished"
    finally:
        launch_file.unlink(missing_ok=True)


def main():
    try:
        state = serve()
    except Exception:
        print("Private Portal trial did not start or complete; review explicit fictional trust and origin.")
        return 78
    if state == "disabled":
        print("Private Portal trial is disabled; no listener was opened.")
        return 0
    if state == "peer_finished":
        print("Private Portal peer trial ended. Synchronization remains disabled.")
        return 0
    print("Private Portal trial ended. Container-local fictional data and launch credentials were discarded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
