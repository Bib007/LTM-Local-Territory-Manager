"""The supported B08 launcher: loopback, one worker, synthetic only."""
import argparse
import uvicorn

from .app import create_app
from .config import DEFAULT_PORT, PortalConfig


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--fixture", default="small")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--persistent-slot", help="Opt in to a named synthetic storage slot")
    args = parser.parse_args()
    try:
        config = PortalConfig(mode=args.mode, profile=args.fixture, port=args.port,
                              persistent_slot=args.persistent_slot)
    except ValueError as exc:
        parser.error(str(exc))
    uvicorn.run(create_app(config=config), **config.uvicorn_options())


if __name__ == "__main__":
    main()
