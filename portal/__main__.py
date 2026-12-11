"""The only supported A06 launcher: loopback, one worker, synthetic only."""
import argparse
import uvicorn
from .app import create_app
from .fixtures import SIZES


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--mode", choices=("development", "test"), required=True)
    parser.add_argument("--fixture", choices=tuple(SIZES), default="small")
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535 or args.port in (8787, 8788):
        parser.error("Choose a non-Desktop port between 1024 and 65535")
    uvicorn.run(create_app(mode=args.mode, profile=args.fixture), host="127.0.0.1",
                port=args.port, workers=1, reload=False, proxy_headers=False,
                access_log=False, ws="none", lifespan="on", loop="asyncio", http="h11")


if __name__ == "__main__":
    main()
