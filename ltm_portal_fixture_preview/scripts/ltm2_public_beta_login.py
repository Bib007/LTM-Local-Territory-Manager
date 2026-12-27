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


@contextmanager
def owned_guarded_origin(runtime, *, bundle, certificate, key, ca_bundle, runtime_directory):
    """Prepare the installed Beta origin from the already-owned account worker.

    This Python-only composition deliberately does not choose an authority
    provider, mount HA Ingress, publish a connector, or issue a handoff code.
    The same runtime can receive private Desktop approvals and answer login.
    """
    from portal.haos_account_runtime import HAOSAccountRuntime
    from portal.haos_browser_login import create_haos_browser_login

    if type(runtime) is not HAOSAccountRuntime:
        raise TypeError("The guarded Beta origin requires the owned HAOS account runtime")
    _safe_ancestors(runtime_directory)
    _private(runtime_directory,directory=True)
    if os.path.lexists(runtime_directory / "portal-device-login.json"):
        raise PlanError("A fictional handoff cannot share the guarded account origin")
    _safe_ancestors(key.parent)
    _private(key)
    tls = verified_server_context(BETA_ORIGIN,certificate,key,ca_bundle)
    runtime.pointer()
    app = create_haos_browser_login(runtime,bundle=bundle,primary_sign_in=True)
    with _origin_socket(runtime_directory) as listener:
        config = uvicorn.Config(
            app,uds=str(runtime_directory / SOCKET_NAME),ssl_context_factory=lambda *_: tls,
            http="h11",ws="none",proxy_headers=False,access_log=False,
            server_header=False,workers=1,timeout_graceful_shutdown=5)
        yield uvicorn.Server(config),listener


@contextmanager
def serve_guarded_origin(runtime, **configuration):
    """Own the private origin for a paired launch; exit before its account worker."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic,sleep

    with owned_guarded_origin(runtime,**configuration) as (server,listener):
        with ThreadPoolExecutor(max_workers=1,thread_name_prefix="ltm-guarded-origin") as worker:
            run = worker.submit(server.run,sockets=[listener])
            try:
                deadline = monotonic()+5
                while not server.started and not run.done() and monotonic() < deadline:
                    sleep(.02)
                if run.done():
                    run.result()
                if not server.started or run.done():
                    raise OSError("Guarded Beta origin did not start")
                yield configuration["runtime_directory"] / SOCKET_NAME
            finally:
                server.should_exit = True
                run.result(timeout=8)



@contextmanager
def serve_isolated_paired_origin(runtime):
    """Use the package's bundle and a private throwaway TLS origin in CI only."""
    from tempfile import TemporaryDirectory
    from portal.container.haos_public_beta_tunnel import _ephemeral_origin_identity

    with BUNDLE.open("rb") as source:
        bundle = source.read(MAX_BUNDLE+1)
    if not 1 <= len(bundle) <= MAX_BUNDLE:
        raise ValueError("Invalid staged login bundle")
    with TemporaryDirectory(prefix="ltm-paired-login-",dir="/tmp") as path:
        root = Path(path)
        cert,key,ca = _ephemeral_origin_identity(root)
        with serve_guarded_origin(runtime,bundle=bundle,certificate=cert,key=key,ca_bundle=ca,
                                  runtime_directory=root) as endpoint:
            yield endpoint

def run(*, enabled=False, bundle, certificate, key, ca_bundle, runtime_directory, beta_config=None):
    # Normal beta launch keeps its existing behavior. Only the exact HAOS
    # candidate and its operator-owned files can mount live fictional views.
    leases = view = None
    if (enabled is True and beta_config == Path("/config/public-beta")
            and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
            and os.path.lexists("/config/fictional-peer/haos-sync.json")):
        from portal.haos_browser_lease import HAOSBrowserLease
        from portal.paired_beta_read import PairedBetaRequestView

        leases = HAOSBrowserLease()
        view = PairedBetaRequestView(leases.provide, fictional_ib_display=True)
    with _owned_origin(enabled=enabled, bundle=bundle, certificate=certificate, key=key,
                       ca_bundle=ca_bundle, runtime_directory=runtime_directory, beta_config=beta_config,
                       paired_read=view, paired_actions=view is not None) as (server, listener):
        with ExitStack() as lifetime:
            if leases is not None:
                from threading import Event, Thread
                from portal.access_policy import AccessDenied
                from scripts.ltm2_haos_paired_receiver import serve

                stop = Event()

                def receiver():
                    try:
                        serve(stop, leases=leases)
                    except (AccessDenied, OSError, ValueError, TypeError, KeyError):
                        print("Fictional paired Portal admission is unavailable.", file=sys.stderr)

                worker = Thread(target=receiver, daemon=True)
                worker.start()

                def finish():
                    stop.set()
                    worker.join(timeout=12)

                lifetime.callback(finish)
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
