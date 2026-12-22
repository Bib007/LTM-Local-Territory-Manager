"""Start only the disposable Portal beta auth origin for a local tunnel."""
import argparse
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import socket
import sys

import uvicorn

from portal.device_access import PlanError
from portal.public_beta_login import BETA_ORIGIN, public_beta_login
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_private_device_login import BUNDLE, MAX_BUNDLE, _DeviceServer, _handoff
from scripts.preflight_ltm2_private_https import verified_server_context

SOCKET_NAME = "beta-origin.sock"


@contextmanager
def _origin_socket(directory):
    _safe_ancestors(directory)
    _private(directory, directory=True)
    path = directory / SOCKET_NAME
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        try:
            path.chmod(0o600)
            yield listener
        finally:
            path.unlink(missing_ok=True)


@contextmanager
def _owned_origin(*, enabled=False, bundle, certificate, key, ca_bundle, runtime_directory, beta_config=None,
                  paired_read=None, paired_actions=False):
    """App-owned socket factory; no CLI, option or HTTP field selects a paired view."""
    if enabled is not True:
        raise PlanError("Public fictional beta sign-in requires explicit opt-in")
    _safe_ancestors(runtime_directory)
    _private(runtime_directory, directory=True)
    if beta_config is not None and (beta_config != runtime_directory.parent or
                                    not runtime_directory.name.startswith("run-")):
        raise PlanError("Persistent fictional login belongs beside its owned run directory")
    if os.path.lexists(runtime_directory / "portal-device-login.json"):
        raise PlanError("Private handoff file already exists")
    _safe_ancestors(key.parent)
    _private(key)
    tls = verified_server_context(BETA_ORIGIN, certificate, key, ca_bundle)
    with ExitStack() as stack:
        app, handoff = stack.enter_context(public_beta_login(enabled=True, bundle=bundle, beta_config=beta_config,
                                                              paired_read=paired_read, paired_actions=paired_actions))
        listener = stack.enter_context(_origin_socket(runtime_directory))
        config = uvicorn.Config(
            app, uds=str(runtime_directory / SOCKET_NAME),
            ssl_context_factory=lambda *_: tls,
            http="h11", ws="none", proxy_headers=False, access_log=False,
            server_header=False, workers=1, timeout_graceful_shutdown=5)
        server = _DeviceServer(config,
            lambda: stack.enter_context(_handoff(runtime_directory, handoff)), stack)
        yield server, listener


def run(*, enabled=False, bundle, certificate, key, ca_bundle, runtime_directory, beta_config=None):
    # The normal beta launcher never activates the private bridge.
    with _owned_origin(enabled=enabled, bundle=bundle, certificate=certificate, key=key,
                       ca_bundle=ca_bundle, runtime_directory=runtime_directory, beta_config=beta_config) as (server, listener):
        server.run(sockets=[listener])
        if not server.started:
            raise OSError("Fictional beta listener did not start")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--public-beta-fictional", action="store_true", required=True)
    for option in ("certificate", "key", "ca-bundle", "runtime-directory"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=BUNDLE)
    parser.add_argument("--beta-config", type=Path)
    args = parser.parse_args()
    try:
        with args.bundle.open("rb") as source:
            bundle = source.read(MAX_BUNDLE + 1)
        run(enabled=args.public_beta_fictional, bundle=bundle,
            certificate=args.certificate, key=args.key, ca_bundle=args.ca_bundle,
            runtime_directory=args.runtime_directory, beta_config=args.beta_config)
    except (ValueError, OSError):
        print("Fictional beta origin did not start. Check its private directory and TLS inputs.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
