"""Run only the staged Desktop's private peer path in a separate process."""
import json
from multiprocessing.connection import Connection
from pathlib import Path
import sys
from unittest.mock import patch

from portal.card_assignments import _pack
from scripts import ltm2_haos_peer_bridge as bridge
from scripts.ltm2_fictional_pair_marker import DesktopPipeMarker


def _exercise(capsule, marker_pipe, handoff, *, expected, launch, addresses=None, port=None):
    from contextlib import ExitStack

    def read(timeout):
        if not handoff.poll(timeout):
            raise TimeoutError("Missing out-of-band Portal handoff")
        return json.loads(handoff.recv_bytes(8192))

    with marker_pipe, handoff, ExitStack() as stack:
        config = read(5)
        if config["operation"] not in expected:
            raise ValueError("Unexpected trial sequence")
        if addresses is not None:
            stack.enter_context(patch.object(bridge, "_address", addresses.__getitem__))
            stack.enter_context(patch.object(bridge, "PORT", port))
        result = launch(capsule, config["operation"], marker=DesktopPipeMarker(marker_pipe),
            receipt_key=bytes.fromhex(config["receipt_key"]), give_offer=handoff.send_bytes,
            read_receipt=lambda: read(5))
        handoff.send_bytes(_pack({"result": result}))


def _container_rounds(launch):
    import socket
    from time import monotonic, sleep

    def connect(path, deadline):
        while monotonic() < deadline:
            with socket.socket(socket.AF_UNIX) as link:
                try:
                    link.connect(path)
                except (FileNotFoundError, ConnectionRefusedError):
                    sleep(.1)
                else:
                    return Connection(link.detach())
        raise TimeoutError("Isolated Portal control socket unavailable")

    for action in ("offer", "return"):
        deadline = monotonic() + 35
        marker_pipe = connect(f"/pair-control/marker-{action}.sock", deadline)
        with marker_pipe:
            handoff = connect(f"/pair-control/handoff-{action}.sock", deadline)
            _exercise(Path("/pair-data/ltm-desktop-peer-fictional-beta1"), marker_pipe, handoff, expected=(action,), launch=launch)


def main():
    from os import environ
    existing = environ.get("LTM_HAOS_PEER_EXISTING") == "1"
    if existing:
        import upgrade_entry as app
        launch = app.run_existing_channel_fixture
        addresses = {bridge.CHANNEL_PORTAL: "127.0.0.2", bridge.CHANNEL_DESKTOP: "127.0.0.3"}
    else:
        import runner as app
        launch = app.run_peer_fixture
        addresses = {bridge.PORTAL: "127.0.0.2", bridge.DESKTOP: "127.0.0.3"}
    container = sys.argv[1:] == ["--internal-container"]
    package = Path("/opt/distrikt" if existing else "/opt/ltm") if container else Path(sys.argv[1])
    package = package.resolve(strict=True)
    for module in (app, bridge, sys.modules[DesktopPipeMarker.__module__]):
        Path(module.__file__).resolve().relative_to(package)
    if container:
        _container_rounds(launch)
    else:
        _, capsule, port, marker_fd, handoff_fd = sys.argv[1:]
        _exercise(Path(capsule), Connection(int(marker_fd)), Connection(int(handoff_fd)),
                  expected=("offer", "return"), launch=launch, addresses=addresses, port=int(port))


if __name__ == "__main__":
    main()
