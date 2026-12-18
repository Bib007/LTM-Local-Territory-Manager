"""Start both local LTM 2.0 development surfaces with disposable fictional data."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import socket
import sys
import tempfile
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def listen():
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        return sock
    except BaseException:
        sock.close()
        raise


def seed_desktop(store, data):
    store.mutate("setup.onboarding.save", {
        "answers": {"mode": "desk", "boundary": "later", "cards": "numbers", "ib": "later"},
        "tour_completed": True,
    })
    groups = {g["group_id"]: g["label"] for g in data["groups"]}
    for person in data["publishers"]:
        store.mutate("publisher.save", {
            "name": person["label"], "group": groups[person["group_id"]],
        })
    for card in data["cards"]:
        store.mutate("card.save", {"number": card["number"], "name": card["label"], "temporary": True})


def start(profile):
    import uvicorn
    from portal.app import create_app
    from portal.config import PortalConfig
    from portal.fixtures import generate

    # Desktop's installed layout uses flat imports. Never use the default data
    # directory, a saved Desktop profile, or an external networking option.
    sys.path.insert(0, str(ROOT / "distrikt/app"))
    from server import Server
    from store import Store
    fixture = generate(profile)
    with ExitStack() as stack:
        root = stack.enter_context(tempfile.TemporaryDirectory(prefix="ltm2-desktop-fictional-"))
        store = Store(root)
        stack.callback(store.close)
        seed_desktop(store, fixture)
        desktop = Server(("127.0.0.1", 0), store)
        stack.callback(desktop.server_close)
        desktop.update_checker.fetcher = lambda: []
        admin = "Fiktiv administrator"
        password = secrets.token_urlsafe(24)
        desktop.accounts.bootstrap(admin, password)
        dthread = Thread(target=desktop.serve_forever, kwargs={"poll_interval": .1}, daemon=True)
        dthread.start()
        stack.callback(dthread.join, 5)
        stack.callback(desktop.shutdown)

        # Prebind a loopback socket so another process cannot claim the chosen
        # port between selection and startup. Portal remains a separate store.
        listener = stack.enter_context(listen())
        port = listener.getsockname()[1]
        config = PortalConfig(mode="test", profile=profile, port=port)
        info = {
            "synthetic_only": True, "desktop": desktop.origin,
            "portal": f"http://127.0.0.1:{port}", "desktop_admin": admin,
            "desktop_password": password, "portal_login": False, "sync": False,
            "publishers": len(fixture["publishers"]), "groups": len(fixture["groups"]),
            "cards": len(fixture["cards"]),
        }

        class FixtureServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print(json.dumps(info, ensure_ascii=False), flush=True)

        portal = FixtureServer(uvicorn.Config(
            create_app(config=config), **config.uvicorn_options(), log_level="warning",
            timeout_graceful_shutdown=5))
        try:
            portal.run(sockets=[listener])
        except KeyboardInterrupt:
            pass
        if not portal.started:
            raise RuntimeError("Den fiktive Portal kunne ikke starte.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--fixture", choices=("small", "load"), default="load")
    start(parser.parse_args().fixture)
