"""Start both local LTM 2.0 development surfaces with disposable fictional data."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import socket
import subprocess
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


def browser_bundle():
    # Build only the fixed project entry; npm installation is explicit and
    # never runs from this launcher.
    command = ("const esbuild=require('./node_modules/esbuild');"
               "esbuild.buildSync({entryPoints:['frontend/content_crypto.mjs'],"
               "bundle:true,platform:'browser',format:'esm',write:false})"
               ".outputFiles.forEach(x=>process.stdout.write(x.contents));")
    try:
        result = subprocess.run(["node", "-e", command], cwd=ROOT / "portal",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Portal-login kræver installerede Node-pakker i portal/.") from exc
    return result.stdout


def start(profile, *, https=False, portal_login=False, portal_ib=False, portal_proposals=False, portal_statistics=False, portal_combined=False, portal_proposal_delivery=False):
    import uvicorn
    from portal.app import create_app
    from portal.config import PortalConfig
    from portal.fixtures import generate

    if portal_proposal_delivery and not portal_proposals:
        raise ValueError("Leveringsprøven kræver den eksplicitte fiktive gruppeprøve.")
    if portal_login and not https:
        raise ValueError("Portal-login kræver den eksplicitte HTTPS-prøve.")
    if portal_proposals and (not portal_login or portal_ib):
        raise ValueError("Gruppeprøven kræver login uden kortets IB-prøve.")
    if portal_statistics and (not portal_login or portal_ib or portal_proposals):
        raise ValueError("Statistikprøven kræver login uden kort-, IB- eller gruppeprøven.")
    if portal_combined and (not portal_login or portal_proposals or portal_statistics):
        raise ValueError("Den samlede forkynderprøve kræver login uden særskilt gruppe- eller statistikprøve.")
    bundle = browser_bundle() if portal_login else None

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

        if portal_login:
            from portal import content_profile
            from portal.fixture_login import local_fixture_login
            acknowledged = {}
            def observed(proposal_id):
                return acknowledged["read"](proposal_id)

            login = stack.enter_context(local_fixture_login(config, with_card=not (portal_proposals or portal_statistics),
                                                            with_ib=portal_ib, with_proposals=portal_proposals,
                                                            with_statistics=portal_statistics or portal_combined,
                                                            proposal_receipt=observed if portal_proposal_delivery else None))
            descriptor = login.transport.descriptor()
            info.update(portal_login=True, portal_ib=login.has_ib, portal_invitation=login.invitation,
                        portal_statistics=login.has_statistics,
                        portal_role='Fiktiv gruppeassistent' if login.has_proposals else 'Fiktiv forkynder',
                        portal=descriptor["origin"] + "/#fixture-key=" + content_profile.digest(descriptor))
            if portal_proposal_delivery:
                from portal.fixture_proposal_delivery import VERSION, local_proposal_delivery
                delivery = stack.enter_context(local_proposal_delivery(
                    login, Path(root), desktop=desktop, profile=profile))
                desktop.fixture_proposal_inbox = delivery.inbox
                desktop.fixture_proposal_decisions = delivery.decisions
                acknowledged["read"] = delivery.status
                info["proposal_delivery"] = VERSION
            app = create_app(config=config, synthetic_login=login, synthetic_bundle=bundle,
                             synthetic_proposal_delivery=portal_proposal_delivery)
        else:
            app = create_app(config=config)

        class FixtureServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print(json.dumps(info, ensure_ascii=False), flush=True)

        portal = FixtureServer(uvicorn.Config(
            app, **config.uvicorn_options(), log_level="warning",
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
    parser.add_argument("--portal-login", action="store_true", help="Enable only the fictional publisher's passkey flow")
    parser.add_argument("--portal-ib", action="store_true", help="Enable protected fictional IB on the test card")
    parser.add_argument("--portal-proposal-delivery", action="store_true",
                        help="Deliver fictional proposals to the private Desktop test inbox")
    parser.add_argument('--portal-proposals', action='store_true', help='Enable the fictional group assistant instead of card/IB')
    parser.add_argument("--portal-statistics", action="store_true", help="Enable only fictional congregation totals")
    parser.add_argument("--portal-combined", action="store_true", help="Combine fictional cards and totals in one signed-in test")
    args = parser.parse_args()
    if args.portal_proposal_delivery and not args.portal_proposals:
        parser.error("--portal-proposal-delivery requires --portal-proposals")
    if args.portal_ib and not args.portal_login:
        parser.error("--portal-ib requires --portal-login")
    if args.portal_login and not args.https:
        parser.error("--portal-login requires --https")
    if args.portal_proposals and (not args.portal_login or args.portal_ib):
        parser.error('--portal-proposals requires --portal-login without --portal-ib')
    if args.portal_statistics and (not args.portal_login or args.portal_ib or args.portal_proposals):
        parser.error("--portal-statistics requires --portal-login without --portal-ib or --portal-proposals")
    if args.portal_combined and (not args.portal_login or args.portal_proposals or args.portal_statistics):
        parser.error("--portal-combined requires --portal-login without --portal-proposals or --portal-statistics")
    start(args.fixture, https=args.https, portal_login=args.portal_login, portal_ib=args.portal_ib,
          portal_proposals=args.portal_proposals, portal_statistics=args.portal_statistics,
          portal_combined=args.portal_combined, portal_proposal_delivery=args.portal_proposal_delivery)
