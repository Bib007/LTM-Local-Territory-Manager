"""Real-clock D19 pairing for a fresh, disposable V2 trial database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from hashlib import sha256
import hmac
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import tempfile
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from distrikt.app.peer_binding import (
    DesktopPeerStore, LocalBinding, admin_message as desktop_admin_message, sign_pairing_proof,
)
from distrikt.app.peer_deadlines import DeadlineBook as DesktopDeadlineBook
from portal.peer_deadlines import DeadlineBook
from portal.peer_pairing import Binding, PairingRegistry, admin_message, admin_root_message, sign_local_proof
from portal.peer_tls import BoundPortalTLS
from portal.storage import development_store


def pair_fresh_fixture_registry(path, binding, *, desktop_certificate, portal_certificate,
                                sign_desktop, sign_portal):
    """Use the ordinary signed ceremony on a caller-owned fresh fixture slot.

    Each signer receives the same challenge and signs in its own role. No
    private peer key is moved to the registry or shared with the other role.
    """
    from portal.access_policy import require
    from portal.peer_pairing import _certificates
    from portal.storage import _validate_unpaired_v2

    require(binding.checked().contract_version == "2.0.0" and callable(sign_desktop) and callable(sign_portal))
    certificates = dict(desktop_certificate=desktop_certificate, portal_certificate=portal_certificate)
    admin = Ed25519PrivateKey.generate()
    public = admin.public_key()
    registry = PairingRegistry(path, admin_public_key=public, deadlines=DeadlineBook())
    registry._check_registry_file()
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        _validate_unpaired_v2(db)
        registry._instance(db,binding)
        _certificates(binding,desktop_certificate,portal_certificate,registry._now())
    portal_id, epoch_id = binding.portal_id,binding.epoch_id
    nonce, deadline = registry.prepare_admin()
    registry.provision_admin(
        portal_id, epoch_id, nonce=nonce, deadline=deadline,
        signature=admin.sign(admin_root_message(portal_id, epoch_id, nonce, deadline, public)),
    )
    nonce, deadline = registry.prepare_admin()
    challenge, code = registry.issue(
        binding, nonce=nonce, deadline=deadline,
        signature=admin.sign(admin_message("pair", nonce, deadline, binding)), **certificates,
    )
    credential = registry.redeem(
        challenge, code, binding, **certificates,
        desktop_proof=sign_desktop(challenge,code,binding),
        portal_proof=sign_portal(challenge,code,binding),
    )
    return registry,credential


@contextmanager
def pair_trial(*, desktop_cert, desktop_key, portal_cert, portal_key):
    """Use a new fixture DB and the existing signed ceremony, not a bypass."""
    desktop_der = ssl.PEM_cert_to_DER_cert(desktop_cert.read_text(encoding="ascii"))
    portal_der = ssl.PEM_cert_to_DER_cert(portal_cert.read_text(encoding="ascii"))
    with development_store("small", contract_version="2.0.0", service_timezone="Europe/Copenhagen") as path:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            portal_id, epoch_id = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
        binding = Binding(str(uuid4()), portal_id, epoch_id, sha256(desktop_der).hexdigest(),
                          sha256(portal_der).hexdigest(), "2.0.0").checked()

        def desktop_proof(challenge,code,current):
            return sign_pairing_proof(
                key_file=desktop_key, challenge_id=challenge, code=code,
                desktop_id=current.desktop_id, portal_id=current.portal_id, epoch_id=current.epoch_id,
                desktop_pin=current.desktop_pin, portal_pin=current.portal_pin,
                contract_version=current.contract_version)

        registry,credential = pair_fresh_fixture_registry(path,binding,desktop_certificate=desktop_der,
            portal_certificate=portal_der,sign_desktop=desktop_proof,
            sign_portal=lambda challenge,code,current: sign_local_proof(portal_key,challenge,code,current))
        yield path, registry, binding, credential

@contextmanager
def pair_trial_link(*, peer_ca, desktop_cert, desktop_key, portal_cert, portal_key):
    """Open actual mutual TLS over IPv4 loopback; all trust/state is trial-local."""
    with pair_trial(desktop_cert=desktop_cert,desktop_key=desktop_key,
                    portal_cert=portal_cert,portal_key=portal_key) as (path,registry,binding,credential):
        with paired_fixture_link(binding,credential,peer_ca=peer_ca,desktop_cert=desktop_cert,
                desktop_key=desktop_key,portal_cert=portal_cert,portal_key=portal_key) as transport:
            yield path,registry,binding,credential,*transport


@contextmanager
def paired_fixture_link(binding, credential, *, peer_ca, desktop_cert, desktop_key, portal_cert, portal_key):
    """Loopback transport using the exact certified pair in a disposable registry."""
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="d19-synthetic-v2-trial-")))
        admin_file = folder / "admin.key"
        secret = secrets.token_bytes(32)
        admin_file.touch(mode=0o600)
        admin_file.write_bytes(secret)
        desktop = DesktopPeerStore(folder, admin_key_file=admin_file, deadlines=DesktopDeadlineBook())
        listener = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        bound = LocalBinding(
            binding.desktop_id, binding.portal_id, binding.epoch_id, credential,
            binding.desktop_pin, binding.portal_pin, listener.getsockname()[1],
            contract_version=binding.contract_version,
        )
        nonce, deadline = desktop.prepare_admin()
        proof = hmac.digest(secret, desktop_admin_message("pair", bound, nonce, deadline, None, None, None),
                            "sha256")
        desktop.provision(bound, nonce=nonce, deadline=deadline, signature=proof)
        del secret, proof
        tls = BoundPortalTLS(ca_file=peer_ca, cert_file=portal_cert, key_file=portal_key)

        def accept():
            raw, _ = listener.accept()
            with raw:
                raw.settimeout(5)
                return tls.wrap(raw, binding=binding, credential_id=credential)

        with ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(accept)
            client = stack.enter_context(desktop.open_transport(
                credential, ca_file=peer_ca, cert_file=desktop_cert, key_file=desktop_key,
            ))
            server = stack.enter_context(other.result(timeout=6))
        listener.close()
        client.settimeout(5)
        yield desktop,tls,client,server
