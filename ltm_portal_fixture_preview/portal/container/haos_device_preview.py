"""Private HAOS child process: direct device login, separate from HA Ingress."""
from pathlib import Path
import socket
import sys

from scripts import ltm2_private_device_login as login

CONFIG = Path("/config/private-device")
PLAN = CONFIG / "plan.json"


def main():
    try:
        # Docker supplies this implementation address. The browser continues to
        # use the approved edge/RP; never use this address as a browser identity.
        address = socket.gethostbyname(socket.gethostname())
        with login.BUNDLE.open("rb") as source:
            bundle = source.read(login.MAX_BUNDLE + 1)
        login.run(
            login.read_plan(PLAN), enabled=True, bundle=bundle,
            certificate=CONFIG / "certificate.pem", key=CONFIG / "key.pem",
            ca_bundle=CONFIG / "trusted-ca.pem", handoff_directory=CONFIG,
            container_address=address,
        )
    except (ValueError, OSError):
        print("Private Portal login unavailable: check the app config, TLS and LAN address.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
