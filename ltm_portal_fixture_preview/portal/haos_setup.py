"""OS-local setup commands for the dedicated HAOS beta. Not a browser API."""
import argparse
import json
import time
from pathlib import Path
import sqlite3
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .access_policy import require
from .haos_account_store import HAOSAccountStore
from .haos_peer_registry import HAOSPortalPeerRegistry
from .haos_pair_cli import console_exchange, desktop_module, finish_desktop, line_input, pair_portal, prove_desktop
from .peer_pairing import admin_root_message
from .peer_tls import private_key_path


def _operator_key(registry, admin_key):
    with open(private_key_path(admin_key), "rb") as source:
        raw = source.read(2049)
    require(len(raw) <= 2048)
    key = serialization.load_pem_private_key(raw, password=None)
    require(isinstance(key, Ed25519PrivateKey)
            and key.public_key().public_bytes_raw() == registry.admin.public_bytes_raw())
    return key


def initialize_peer(registry, admin_key):
    """Provision the documented initial D19 root, not a peer or a login."""
    key = _operator_key(registry, admin_key)
    portal_id, epoch_id = registry.initialize()
    nonce, expires = registry.prepare_admin()
    registry.provision_admin(
        portal_id, epoch_id, nonce=nonce, deadline=expires,
        signature=key.sign(admin_root_message(portal_id, epoch_id, nonce, expires, registry.admin)))
    return registry.installation_identity()


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="command", required=True)
    actions.add_parser("initialize-accounts")
    actions.add_parser("initialize-login-keys")
    actions.add_parser("prepare-first-login")
    actions.add_parser("initialize-desktop")
    actions.add_parser("initialize-desktop-approvals")
    card = actions.add_parser("prepare-card-journal", allow_abbrev=False)
    card.add_argument("--role", choices=("desktop", "portal"), required=True)
    card.add_argument("--desktop-stream", required=True)
    card.add_argument("--portal-stream", required=True)
    card.add_argument("--receipt-key-file", required=True, type=Path)
    for command in ("pair-card-portal", "prove-card-desktop", "finish-card-desktop"):
        actions.add_parser(command, allow_abbrev=False)
    actions.add_parser("card-witness-pointers", allow_abbrev=False)
    directory = actions.add_parser("prepare-directory-journal", allow_abbrev=False)
    directory.add_argument("--role", choices=("desktop","portal"),required=True)
    directory.add_argument("--fictional-beta-only", action="store_true",required=True)
    actions.add_parser("directory-witness-pointers", allow_abbrev=False)
    receipt = actions.add_parser("card-return-receipt", allow_abbrev=False)
    receipt.add_argument("--card-number", required=True)
    receipt.add_argument("--retained",action="store_true")
    peer = actions.add_parser("initialize-peer")
    peer.add_argument("--admin-key", required=True, type=Path)
    portal_pair = actions.add_parser("pair-portal")
    portal_pair.add_argument("--admin-key", required=True, type=Path)
    portal_pair.add_argument("--desktop-cert", required=True, type=Path)
    for action in (portal_pair, actions.add_parser("prove-desktop"), actions.add_parser("finish-desktop")):
        action.add_argument("--desktop-pin", required=True)
        action.add_argument("--portal-pin", required=True)
    request = parser.parse_args(args)
    try:
        if request.command == "prepare-card-journal":
            from .haos_card_provision import prepare_configured_card_journal

            with open(private_key_path(request.receipt_key_file), "rb") as source:
                key = source.read(33)
            prepare_configured_card_journal(request.role, desktop_stream=request.desktop_stream,
                portal_stream=request.portal_stream, receipt_key=key)
            print("Det tomme kortlager og kvitteringsnøglen er gemt. V2-parring er ikke udført.")
            return 0
        if request.command in ("pair-card-portal", "prove-card-desktop", "finish-card-desktop"):
            from .haos_card_operator import finish_card_desktop, pair_card_portal, prove_card_desktop

            def exchange(packet):
                return console_exchange(packet, time.time()+60)

            if request.command == "pair-card-portal":
                print(json.dumps(pair_card_portal(exchange), separators=(",", ":")), flush=True)
            elif request.command == "prove-card-desktop":
                print(json.dumps(prove_card_desktop(line_input(sys.stdin, time.time()+60)),
                                 separators=(",", ":")), flush=True)
            else:
                finish_card_desktop(line_input(sys.stdin, time.time()+60))
                print("Kortparringen er gemt; den skal stadig bekræftes over den private forbindelse.")
            return 0
        if request.command == "card-witness-pointers":
            from .haos_card_startup import collect_initial_card_pointers

            print(json.dumps(collect_initial_card_pointers(), separators=(",", ":")))
            return 0
        if request.command == "prepare-directory-journal":
            from .haos_directory_operator import prepare_directory_slot

            prepare_directory_slot(request.role,approve_fictional=request.fictional_beta_only)
            print("Fiktivt gruppelager er klargjort; ingen gruppefunktion er aktiveret.")
            return 0
        if request.command == "directory-witness-pointers":
            from .haos_directory_operator import collect_directory_baselines

            print(json.dumps(collect_directory_baselines(),separators=(",",":")))
            return 0
        if request.command == "card-return-receipt":
            from distrikt.app.haos_card_receipt_status import read_fictional_card_receipt

            print(json.dumps(read_fictional_card_receipt(request.card_number,retained=request.retained), separators=(",", ":")))
            return 0
        if request.command == "initialize-desktop-approvals":
            from haos_publisher_approvals import DesktopPublisherApprovals
            from haos_peer_registry import DEPLOYMENT_ROOT
            DesktopPublisherApprovals(DEPLOYMENT_ROOT).initialize()
            print("Desktopens lokale godkendelsesjournal er klar. Ingen invitation er sendt.")
            return 0
        if request.command == "initialize-desktop":
            desktop_module("haos_peer_registry").HAOSDesktopPeerRegistry.initialize_local_admin()
            print("Desktopens lokale administrator er klar. Ingen parring er udført endnu.")
            return 0
        if request.command in ("prove-desktop", "finish-desktop"):
            packet = line_input(sys.stdin, time.time()+120)
            pins = dict(desktop_pin=request.desktop_pin, portal_pin=request.portal_pin)
            if request.command == "prove-desktop":
                print(json.dumps(prove_desktop(packet, **pins), separators=(",", ":")))
            else:
                finish_desktop(packet, **pins, port=19443)
                print("Desktop-parringen er gemt. Kort synkroniseres ikke automatisk.")
            return 0
        registry = HAOSPortalPeerRegistry.from_owned_admin_key()
        if request.command == "pair-portal":
            receipt = pair_portal(registry=registry, approval_key=_operator_key(registry, request.admin_key),
                desktop_certificate=request.desktop_cert, desktop_pin=request.desktop_pin,
                portal_pin=request.portal_pin, exchange=console_exchange)
            print(json.dumps(receipt, separators=(",", ":")))
            return 0
        if request.command == "initialize-peer":
            initialize_peer(registry, request.admin_key)
        else:
            accounts = HAOSAccountStore(registry)
            if request.command == "prepare-first-login":
                from .haos_login_keys import prepare_first_login
                prepare_first_login(accounts)
                print("Kontolager og servicenøgler er klar. Ingen forkynderkonto eller adgangsnøgle er oprettet.")
                return 0
            if request.command == "initialize-login-keys":
                from .haos_login_keys import initialize_keys
                initialize_keys(accounts)
                print("Portalens lokale servicenøgler er gemt. Ingen adgangsnøgle er oprettet.")
                return 0
            accounts.initialize()
            with accounts.open():
                pass
    except FileExistsError:
        print("Lageret findes allerede. Ingen nulstilling er udført.", file=sys.stderr)
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print("Opsætningen stoppede. Kontrollér det lokale parregister og kontolager. "
              "Intet er nulstillet.", file=sys.stderr)
        return 2
    if request.command == "initialize-peer":
        print("Portalens lokale administrator er bekræftet. Der er endnu ikke parret en Desktop.")
    else:
        print("Portalens tomme kontolager er klart. Der er endnu ingen konto eller adgangsnøgle.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
