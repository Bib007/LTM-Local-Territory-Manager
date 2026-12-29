"""Private operator handoff for first HAOS pairing, not an app network route."""
from importlib import import_module, util
import json
import os
from pathlib import Path
import re
import select
import sys
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from .access_policy import require, uuid
from .haos_deployment import _unique
from .haos_peer_registry import HAOSPortalPeerRegistry
from .peer_pairing import Binding, admin_message, pin, sign_local_proof
from .storage import _private

FIELDS = {"desktop_id", "portal_id", "epoch_id", "desktop_pin", "portal_pin", "contract_version"}


def desktop_module(name):
    """Reuse the single installed Desktop layout or repository layout."""
    expected = frozenset(("haos_peer_registry", "peer_binding", "haos_publisher_approvals"))
    require(name in expected)
    prefix = "distrikt.app." if util.find_spec("distrikt") is not None else ""
    return import_module(prefix + name)


def line_input(source, deadline):
    raw = bytearray()
    fd = source.fileno()
    while len(raw) < 4096:
        remaining = deadline - time.time()
        require(remaining > 0 and bool(select.select([fd], [], [], remaining)[0]))
        value = os.read(fd, 1)
        require(value)
        if value == b"\n":
            break
        raw.extend(value)
    else:
        require(False)
    frame = json.loads(raw, object_pairs_hook=_unique)
    require(type(frame) is dict)
    return frame


def certificate(path, expected):
    with Path(path).open("rb") as source:
        pem = source.read(65537)
    require(len(pem) <= 65536)
    leaf = x509.load_pem_x509_certificate(pem)
    require(leaf.fingerprint(hashes.SHA256()).hex() == pin(expected))
    return leaf.public_bytes(serialization.Encoding.DER)


def pair_portal(*, registry, approval_key, desktop_certificate, desktop_pin, portal_pin,
                exchange):
    """The operator compares the two expected fingerprints before invoking."""
    require(type(registry) is HAOSPortalPeerRegistry
            and approval_key.public_key().public_bytes_raw() == registry.admin.public_bytes_raw())
    portal_id, epoch_id = registry.installation_identity()
    binding = Binding(registry.deployment.installation, portal_id, epoch_id,
                      desktop_pin, portal_pin).checked()
    folder = registry.path.parent
    _private(folder / "app.pem")
    certs = dict(desktop_certificate=certificate(desktop_certificate, desktop_pin),
                 portal_certificate=certificate(folder / "app.pem", portal_pin))
    nonce, deadline = registry.prepare_admin()
    challenge, code = registry.issue(binding, nonce=nonce, deadline=deadline,
        signature=approval_key.sign(admin_message("pair", nonce, deadline, binding)), **certs)
    packet = dict(binding=vars(binding), challenge=challenge, code=code, deadline=deadline)
    reply = exchange(packet, deadline)
    require(type(reply) is dict and reply.keys() == {"proof"} and type(reply["proof"]) is str
            and re.fullmatch(r"[a-f0-9]{2,512}", reply["proof"]) and len(reply["proof"]) % 2 == 0)
    credential = registry.redeem(challenge, code, binding, **certs,
        desktop_proof=bytes.fromhex(reply["proof"]),
        portal_proof=sign_local_proof(folder / "app.key", challenge, code, binding))
    return dict(binding=vars(binding), credential=credential)


def prove_desktop(packet, *, desktop_pin, portal_pin):
    """Read the exact approved challenge via the local Desktop console."""
    HAOSDesktopPeerRegistry = desktop_module("haos_peer_registry").HAOSDesktopPeerRegistry
    sign_pairing_proof = desktop_module("peer_binding").sign_pairing_proof
    deployment = HAOSDesktopPeerRegistry._settings()
    require(type(packet) is dict and packet.keys() == {"binding", "challenge", "code", "deadline"}
            and type(packet["binding"]) is dict and packet["binding"].keys() == FIELDS)
    binding = Binding(**packet["binding"]).checked()
    require(binding.desktop_id == deployment.installation and binding.desktop_pin == pin(desktop_pin)
            and binding.portal_pin == pin(portal_pin) and type(packet["deadline"]) is int
            and time.time() < packet["deadline"] <= time.time()+120)
    folder = HAOSDesktopPeerRegistry().root
    _private(folder / "app.pem")
    certificate(folder / "app.pem", desktop_pin)
    proof = sign_pairing_proof(key_file=folder / "app.key", challenge_id=uuid(packet["challenge"]),
         code=packet["code"], **vars(binding))
    return {"proof": proof.hex()}


def finish_desktop(packet, *, desktop_pin, portal_pin, port):
    """Store the Portal receipt handed directly to the local operator."""
    import hmac
    store = desktop_module("haos_peer_registry").HAOSDesktopPeerRegistry()
    binding_module = desktop_module("peer_binding")
    LocalBinding, desktop_admin_message = binding_module.LocalBinding, binding_module.admin_message
    require(type(packet) is dict and packet.keys() == {"binding", "credential"}
            and type(packet["binding"]) is dict and packet["binding"].keys() == FIELDS)
    binding = Binding(**packet["binding"]).checked()
    require(binding.desktop_id == store.deployment.installation and binding.desktop_pin == pin(desktop_pin)
            and binding.portal_pin == pin(portal_pin))
    local = LocalBinding(**vars(binding), credential_id=uuid(packet["credential"]), port=port).checked()
    nonce, deadline = store.prepare_admin()
    store.provision(local, nonce=nonce, deadline=deadline,
        signature=hmac.digest(store._key(), desktop_admin_message("pair", local, nonce, deadline), "sha256"))
    return store.binding(local.credential_id)


def console_exchange(packet, deadline):
    print(json.dumps(packet, separators=(",", ":")), flush=True)
    return line_input(sys.stdin, deadline)
