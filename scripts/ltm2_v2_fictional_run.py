"""Start the opt-in paired fictional V2 browser trial on this computer only."""
import argparse
import json
from pathlib import Path
import socket
import sys
import threading
import time

from portal import content_profile
from portal.card_assignments import _pack
from portal.config import PRIVATE_FIXTURE_RP
from portal.fixture_v2_channel import _FixtureV2AuthTransport, _open_fixture_v2_channel
from scripts.ltm2_v2_fictional_workspace import fictional_workspace
from scripts.ltm2_v2_loopback import prepare_listener, trial_server


def run_trial(*, certificate, key, ca_bundle, bundle, on_ready, **peer_material):
    """Use only the original proof window; the test's temporary state is discarded."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(64)
        origin = f"https://{PRIVATE_FIXTURE_RP}:{listener.getsockname()[1]}"
        verified = prepare_listener(origin, listener, certificate=certificate, key=key, ca_bundle=ca_bundle)
        with fictional_workspace(**peer_material) as (inbox, peer, source, account):
            with _open_fixture_v2_channel(inbox, connection=peer, source=source, origin=origin) as channel:
                wire = _FixtureV2AuthTransport(channel, synthetic_ib_display=True)
                invitation = wire._issue_committed_desktop_invitation(_pack(source.snapshot["events"][-1]))
                descriptor = wire.descriptor()
                server = trial_server(wire, verified=verified, account_id=account, bundle=bundle)
                seconds = min(source.window.mono_until - time.monotonic(),
                              source.window.wall_until - time.time())
                if seconds <= 0:
                    raise RuntimeError("The fictional trial proof window expired during setup")
                shutdown = threading.Timer(seconds, server.stop)
                shutdown.daemon = True
                shutdown.start()
                try:
                    on_ready(server, origin + "/#fixture-key=" + content_profile.digest(descriptor), invitation)
                    server.run()
                finally:
                    shutdown.cancel()
                    shutdown.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    for name in ("certificate", "key", "ca-bundle", "bundle", "peer-ca",
                 "desktop-cert", "desktop-key", "portal-cert", "portal-key"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = vars(parser.parse_args())
    del args["private_fictional"]
    if not sys.stdout.isatty():
        parser.error("Use a private local terminal. Invitation codes are never written to redirected output.")
    bundle = args.pop("bundle")
    with bundle.open("rb") as source:
        content = source.read(2_000_001)

    def announce(_server, url, invitation):
        print(json.dumps({"private_fictional": True, "url": url, "invitation": invitation}), flush=True)

    run_trial(bundle=content, on_ready=announce, **args)


if __name__ == "__main__":
    main()
