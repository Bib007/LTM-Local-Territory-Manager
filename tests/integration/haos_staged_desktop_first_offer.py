"""Run only the staged Desktop's private peer path in a separate process."""
import json
from multiprocessing.connection import Connection
from pathlib import Path
import sys
from unittest.mock import patch

from portal.card_assignments import _pack
from scripts import ltm2_haos_peer_bridge as bridge
import runner
from scripts.ltm2_fictional_pair_marker import DesktopPipeMarker


def main():
    package_arg, capsule, port, marker_fd, handoff_fd = sys.argv[1:]
    package = Path(package_arg).resolve(strict=True)
    Path(runner.__file__).resolve().relative_to(package)
    Path(bridge.__file__).resolve().relative_to(package)
    Path(sys.modules[DesktopPipeMarker.__module__].__file__).resolve().relative_to(package)

    with Connection(int(marker_fd)) as marker_pipe, Connection(int(handoff_fd)) as handoff:
        def read(timeout):
            if not handoff.poll(timeout):
                raise TimeoutError("Missing out-of-band Portal handoff")
            return json.loads(handoff.recv_bytes(8192))

        config = read(5)
        addresses = config["addresses"]
        if addresses != {bridge.PORTAL: "127.0.0.2", bridge.DESKTOP: "127.0.0.3"}:
            raise ValueError("An isolated loopback fixture is required")
        with patch.object(bridge, "_address", addresses.__getitem__), patch.object(bridge, "PORT", int(port)):
            result = runner.run_peer_fixture(Path(capsule), config["operation"], marker=DesktopPipeMarker(marker_pipe),
                receipt_key=bytes.fromhex(config["receipt_key"]), give_offer=handoff.send_bytes,
                read_receipt=lambda: read(5))
            handoff.send_bytes(_pack({"result": result}))


if __name__ == "__main__":
    main()
