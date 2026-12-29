"""Start the opt-in paired fictional V2 browser trial on this computer only."""
import argparse
import json
from pathlib import Path
import socket
import sys
import threading
import time

from portal import content_profile
from portal.access_policy import AccessDenied
from portal.card_assignments import _pack
from portal.config import PRIVATE_FIXTURE_RP
from portal.fixture_v2_channel import _FixtureV2AuthTransport, _open_fixture_v2_channel
from scripts.ltm2_v2_fictional_workspace import fictional_workspace
from scripts.ltm2_v2_loopback import prepare_listener, trial_server
from scripts.preflight_ltm2_private_https import origin_identity


def run_trial(*, certificate, key, ca_bundle, bundle, on_ready, finish_in=None,
              on_desktop_sync=None, auth_only=False, declared_origin=None, marker_dir=None, **peer_material):
    """Use only the original proof window; the test's temporary state is discarded."""
    if type(auth_only) is not bool or (auth_only and marker_dir is not None):
        raise ValueError("Invalid fictional runtime mode")
    if finish_in is not None and (type(finish_in) is not int or not 1 <= finish_in <= 50):
        raise ValueError("Choose a trial duration between 1 and 50 seconds")
    port = 0
    if declared_origin is not None:
        host, _, port = origin_identity(declared_origin)
        if not auth_only or host != PRIVATE_FIXTURE_RP or port is None or port in (8787, 8788):
            raise ValueError("An exact, fixed login-only fixture origin is required")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", port))
        listener.listen(64)
        origin = f"https://{PRIVATE_FIXTURE_RP}:{listener.getsockname()[1]}"
        if declared_origin is not None and declared_origin != origin:
            raise ValueError("Configured HTTPS origin disagrees with the verified loopback listener")
        verified = prepare_listener(origin, listener, certificate=certificate, key=key, ca_bundle=ca_bundle)
        with fictional_workspace(on_desktop_sync=on_desktop_sync, marker_dir=marker_dir, **peer_material) as (inbox, peer, source, account, reconcile):
            with _open_fixture_v2_channel(inbox, connection=peer, source=source, origin=origin) as channel:
                wire = _FixtureV2AuthTransport(channel, synthetic_ib_display=not auth_only, auth_only=auth_only)
                invitation = wire._issue_committed_desktop_invitation(_pack(source.snapshot["events"][-1]))
                descriptor = wire.descriptor()
                server = trial_server(wire, verified=verified, account_id=account, bundle=bundle)
                seconds = min(source.window.mono_until - time.monotonic(),
                              source.window.wall_until - time.time())
                if seconds <= 0:
                    raise RuntimeError("The fictional trial proof window expired during setup")
                # A planned end leaves part of the existing proof for the Desktop poll.
                shutdown = threading.Timer(seconds if finish_in is None else min(finish_in, seconds),
                                           server.stop)
                shutdown.daemon = True
                shutdown.start()
                try:
                    on_ready(server, origin + "/#fixture-key=" + content_profile.digest(descriptor), invitation)
                    server.run()
                finally:
                    shutdown.cancel()
                    shutdown.join()
            try:
                receipt = reconcile()
            except AccessDenied:
                return {"desktop_confirmed": False, "reason": "unconfirmed"}
            return {"desktop_confirmed": receipt is not None,
                    "desktop_committed_through": receipt["contiguous_sequence"] if receipt else 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    for name in ("certificate", "key", "ca-bundle", "peer-ca",
                 "desktop-cert", "desktop-key", "portal-cert", "portal-key"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--guided-chromium", type=Path, metavar="LINUX_CHROMIUM",
                        help="Generate isolated certificates and open a disposable Chromium profile")
    parser.add_argument("--marker-dir", type=Path, help="Use a fresh private workerd marker directory")
    parser.add_argument("--finish-in", type=int, default=45, metavar="SECONDS",
                        help="Stop the browser trial and check Desktop within the original proof window")
    args = vars(parser.parse_args())
    del args["private_fictional"]
    chromium = args.pop("guided_chromium")
    cert_options = [name for name in args if name not in ("bundle", "finish_in", "marker_dir")]
    if chromium is not None and any(args[key] is not None for key in cert_options):
        parser.error("Choose either isolated guided Chromium or the complete set of manual TLS files")
    if chromium is None and any(args[key] is None for key in cert_options):
        parser.error("Provide all TLS files, or use --guided-chromium")
    if not sys.stdout.isatty():
        parser.error("Use a private local terminal. Invitation codes are never written to redirected output.")
    bundle = args.pop("bundle")
    with bundle.open("rb") as source:
        content = source.read(2_000_001)

    def announce(_server, url, invitation):
        print(json.dumps({"private_fictional": True, "url": url, "invitation": invitation}), flush=True)

    desktop_reports = []
    if chromium is None:
        result = run_trial(bundle=content, on_ready=announce, on_desktop_sync=desktop_reports.append, **args)
    else:
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates
        from scripts.ltm2_v2_fictional_chromium import launch_private_chromium

        with disposable_certificates() as credentials, launch_private_chromium(chromium, credentials["ca_bundle"]) as browser:
            if browser.poll() is not None:
                raise RuntimeError("The isolated Chromium window did not open")
            result = run_trial(bundle=content, on_ready=announce, finish_in=args["finish_in"],
                               on_desktop_sync=desktop_reports.append, marker_dir=args["marker_dir"], **credentials)
    evidence = desktop_reports[0] if desktop_reports else {"state": "unconfirmed"}
    print(json.dumps({**result, "desktop_sync": evidence}), flush=True)


if __name__ == "__main__":
    main()
