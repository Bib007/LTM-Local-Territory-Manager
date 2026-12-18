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


def loopback_certificate(root):
    """Issue a one-run, non-CA certificate only for this loopback origin."""
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LTM fictional localhost")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=12))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([
                x509.DNSName("localhost"), x509.IPAddress(ip_address("127.0.0.1")),
            ]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    certificate, private_key = root / "localhost.pem", root / "localhost.key"
    private_key.touch(mode=0o600, exist_ok=False)
    private_key.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return certificate, private_key, cert.fingerprint(hashes.SHA256()).hex()


def start(profile, *, https=False):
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
        options = {}
        tls = None
        if https:
            tls_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(
                prefix="ltm2-portal-fictional-tls-")))
            cert, key, fingerprint = loopback_certificate(tls_dir)
            options.update(ssl_certfile=str(cert), ssl_keyfile=str(key))
            tls = {"certificate": str(cert), "sha256": fingerprint}
        scheme = "https" if https else "http"
        info = {
            "synthetic_only": True, "desktop": desktop.origin,
            "portal": f"{scheme}://127.0.0.1:{port}", "portal_tls": tls, "desktop_admin": admin,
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
            timeout_graceful_shutdown=5, **options))
        try:
            portal.run(sockets=[listener])
        except KeyboardInterrupt:
            pass
        if not portal.started:
            raise RuntimeError("Den fiktive Portal kunne ikke starte.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--fixture", choices=("small", "load"), default="load")
    parser.add_argument("--https", action="store_true", help="Use ephemeral loopback Portal HTTPS")
    args = parser.parse_args()
    start(args.fixture, https=args.https)
