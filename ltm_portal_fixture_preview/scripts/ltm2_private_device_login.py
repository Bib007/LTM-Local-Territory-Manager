"""Run disposable Portal sign-in on an explicitly configured private HTTPS IP."""
import argparse
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import sys

import uvicorn

from portal.device_access import PlanError, _private_ipv4, approved_device_scope
from portal.device_login import private_device_login
from portal.storage import _private, _safe_ancestors
from scripts.preflight_ltm2_private_https import verified_server_context

BUNDLE = Path("/opt/ltm/content.mjs")
MAX_BUNDLE = 2_000_000
HAOS_DEVICE_PORT = 8443


@contextmanager
def _handoff(directory, data):
    # The operator retrieves this on the host. It must not be a shared volume,
    # an HTTP route, a process argument or part of the application logs.
    _safe_ancestors(directory)
    _private(directory, directory=True)
    path = directory / "portal-device-login.json"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"url": data.url, "invitation": data.invitation}, file)
            file.write("\n")
        yield
    finally:
        path.unlink(missing_ok=True)


class _DeviceServer(uvicorn.Server):
    def __init__(self, config, handoff, stack):
        super().__init__(config)
        self._handoff_file = handoff
        self._launch_stack = stack

    @contextmanager
    def capture_signals(self):
        with super().capture_signals():
            try:
                yield
            finally:
                # Uvicorn replays SIGTERM after shutdown. Remove private inputs first.
                self._launch_stack.close()

    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            self._handoff_file()


def run(plan, *, enabled=False, bundle, certificate, key, ca_bundle, handoff_directory,
        container_address=None):
    """Bind directly on the host, or on HAOS's separate container interface.

    In container mode Supervisor must already map the private edge to this
    socket without rewriting client addresses. The HTTP boundary is unchanged.
    """
    if enabled is not True:
        raise PlanError("Private device sign-in requires explicit opt-in")
    scope = approved_device_scope(plan)
    host, port = scope.address, 443
    if container_address is not None:
        host = str(_private_ipv4(container_address))
        if host == scope.address or host in scope.clients:
            raise PlanError("Use the distinct HAOS container address, not a LAN address")
        port = HAOS_DEVICE_PORT
    _safe_ancestors(handoff_directory)
    _private(handoff_directory, directory=True)
    if os.path.lexists(handoff_directory / "portal-device-login.json"):
        raise PlanError("Private handoff file already exists")
    _safe_ancestors(key.parent)
    _private(key)
    tls = verified_server_context(scope.origin, certificate, key, ca_bundle)
    with ExitStack() as stack:
        app, handoff = stack.enter_context(private_device_login(plan, enabled=True, bundle=bundle))
        config = uvicorn.Config(
            app, host=host, port=port, ssl_context_factory=lambda *_: tls,
            http="h11", ws="none", proxy_headers=False, access_log=False,
            server_header=False, workers=1, timeout_graceful_shutdown=5)
        server = _DeviceServer(config,
            lambda: stack.enter_context(_handoff(handoff_directory, handoff)), stack)
        server.run()
        if not server.started:
            raise OSError("Private Portal listener did not start")


def read_plan(path):
    def pairs(fields):
        value = dict(fields)
        if len(value) != len(fields):
            raise PlanError("Duplicate private device plan field")
        return value

    with path.open("rb") as source:
        raw = source.read(8_193)
    if len(raw) > 8_192:
        raise PlanError("Private device plan is too large")
    return json.loads(raw, object_pairs_hook=pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    for name in ("plan", "certificate", "key", "ca-bundle", "handoff-directory"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=BUNDLE)
    args = parser.parse_args()
    try:
        plan = read_plan(args.plan)
        with args.bundle.open("rb") as source:
            bundle = source.read(MAX_BUNDLE + 1)
        run(plan, enabled=args.private_fictional, bundle=bundle,
            certificate=args.certificate, key=args.key, ca_bundle=args.ca_bundle,
            handoff_directory=args.handoff_directory)
    except (ValueError, OSError):
        # Do not log paths, invite codes, URLs with pins, or key input.
        print("Private Portal did not start. Check the plan, TLS inputs, private folder and bind address.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
