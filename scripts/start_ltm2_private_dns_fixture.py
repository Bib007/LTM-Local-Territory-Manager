"""Start a disposable Portal on loopback with an exact, dedicated .test RP."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from preflight_ltm2_private_https import verified_server_context
from start_ltm2_fixture import browser_bundle, listen
from portal import content_profile
from portal.app import create_app
from portal.config import PortalConfig
from portal.fixture_login import local_fixture_login
import uvicorn


def run(certificate, key, ca_bundle):
    with ExitStack() as stack:
        listener = stack.enter_context(listen())
        config = PortalConfig(mode="test", port=listener.getsockname()[1],
                              private_fixture_dns=True)
        tls = verified_server_context(config.fixture_origin, certificate, key, ca_bundle)
        bundle = browser_bundle()
        login = stack.enter_context(local_fixture_login(config))
        app = create_app(config=config, synthetic_login=login, synthetic_bundle=bundle)
        url = config.fixture_origin + "/#fixture-key=" + content_profile.digest(login.transport.descriptor())

        class FixtureServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print(json.dumps({"synthetic_only": True, "portal": url,
                                      "rp_id": config.fixture_rp, "bind": config.host,
                                      "portal_invitation": login.invitation,
                                      "haos_passkey_ready": False}), flush=True)

        options = uvicorn.Config(app, **config.uvicorn_options(), log_level="warning",
                                 timeout_graceful_shutdown=5)
        options.load()
        # This is the exact SSL context proven in preflight, not a second
        # certificate/key file read with a possible change in between.
        options.ssl = tls
        service = FixtureServer(options)
        service.run(sockets=[listener])
        return 0 if service.started else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--certificate", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--ca-bundle", required=True)
    args = parser.parse_args()
    try:
        return run(args.certificate, args.key, args.ca_bundle)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Private fixture startup failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
