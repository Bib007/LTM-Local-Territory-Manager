"""One-time, OS-local V2 card pairing for the two already paired Beta apps."""
from dataclasses import replace
from hashlib import sha256
import hmac
import os
import re

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .access_policy import require, uuid
from .haos_card_activation import pair_empty_portal_card_slot
from .haos_card_provision import configured_card_binding, read_card_slot
from .haos_deployment import HAOSDeployment
from .haos_pair_cli import certificate, desktop_module
from .peer_pairing import PairingRegistry
from .storage import DB_NAME, _private, _safe_ancestors


def _prepared(role):
    from .haos_pair_setup import DESKTOP, PORTAL

    root = {"desktop": DESKTOP, "portal": PORTAL}[role]
    binding, account_credential = configured_card_binding(role)
    _safe_ancestors(root)
    _private(root, directory=True)
    slot = root / "card-journal"
    metadata = read_card_slot(slot, role=role, binding=binding)
    key_path = root / "card-startup-receipt.key"
    _private(key_path)
    with key_path.open("rb") as source:
        key = source.read(33)
    require(len(key) == 32 and sha256(key).hexdigest() == metadata["witness_key_sha256"])
    return root, slot, binding, account_credential


def pair_card_portal(exchange):
    """Issue a distinct V2 credential; return only its private console receipt."""
    from .haos_pair_setup import _save

    require(callable(exchange))
    root, slot, binding, original = _prepared("portal")
    parent = root / "portal-peer"
    for leaf in ("app.pem", "app.key", "ca.pem"):
        _private(parent / leaf)
    public = root / "portal-card-admin.pub"
    require(not os.path.lexists(public))
    settings = HAOSDeployment.load(root, role="portal")
    require(settings is not None)
    # Account and card transport keep the same approved app certificates,
    # but use different authority roots, registries and credentials.
    desktop_leaf = certificate(parent / "ca.pem", binding.desktop_pin)
    portal_leaf = certificate(parent / "app.pem", binding.portal_pin)
    admin = Ed25519PrivateKey.generate()
    _save(public, admin.public_key().public_bytes(serialization.Encoding.PEM,
                                                serialization.PublicFormat.SubjectPublicKeyInfo))
    registry = PairingRegistry(slot / DB_NAME, admin_public_key=admin.public_key())

    def prove(challenge, code, target):
        require(target == binding)
        result = exchange({"binding": vars(binding), "challenge": challenge, "code": code})
        require(type(result) is dict and result.keys() == {"proof"} and type(result["proof"]) is str
                and re.fullmatch(r"[a-f0-9]{2,512}", result["proof"]) is not None and
                len(result["proof"]) % 2 == 0)
        return bytes.fromhex(result["proof"])

    credential = pair_empty_portal_card_slot(registry=registry, binding=binding,
        desktop_settings=replace(settings, role="desktop"), desktop_certificate=desktop_leaf,
        portal_certificate=portal_leaf, approve_locally=admin.sign, prove_on_desktop=prove,
        portal_key_file=parent / "app.key")
    require(credential != original and _prepared("portal")[2:] == (binding, original))
    return {"binding": vars(binding), "credential": credential}


def prove_card_desktop(challenge):
    """Sign only the expected V2 challenge for this app's existing V1 identity."""
    root, _, binding, _ = _prepared("desktop")
    require(type(challenge) is dict and challenge.keys() == {"binding", "challenge", "code"}
            and challenge["binding"] == vars(binding))
    parent = root / "desktop-peer"
    _private(parent / "app.key")
    certificate(parent / "app.pem", binding.desktop_pin)
    sign = desktop_module("peer_binding").sign_pairing_proof
    return {"proof": sign(key_file=parent / "app.key", challenge_id=uuid(challenge["challenge"]),
                          code=challenge["code"], **vars(binding)).hex()}


def finish_card_desktop(receipt):
    """Store the explicitly handed-off card receipt locally, not the account credential."""
    root, _, binding, original = _prepared("desktop")
    require(type(receipt) is dict and receipt.keys() == {"binding", "credential"}
            and receipt["binding"] == vars(binding) and uuid(receipt["credential"]) != original)
    role = desktop_module("haos_peer_registry").HAOSDesktopCardPeerRegistry
    require(not os.path.lexists(root / role.peer_directory))
    role.initialize_local_admin()
    store = role()
    peer = desktop_module("peer_binding")
    local = peer.LocalBinding(**vars(binding), credential_id=receipt["credential"], port=19447).checked()
    require(_prepared("desktop")[2:] == (binding, original))
    nonce, deadline = store.prepare_admin()
    store.provision(local, nonce=nonce, deadline=deadline,
        signature=hmac.digest(store._key(), peer.admin_message("pair", local, nonce, deadline), "sha256"))
    return store.binding(local.credential_id)
