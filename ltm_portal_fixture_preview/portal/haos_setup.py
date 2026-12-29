"""OS-local setup commands for the dedicated HAOS beta. Not a browser API."""
import argparse
import json
import os
import time
from contextlib import contextmanager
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


LOCAL_SERVICE_STOP = "portal-service-stop"


def local_service_stop_requested(deployment_root):
    """Anything at the private stop path, including an incomplete marker, denies startup."""
    try:
        (deployment_root / "portal-accounts" / LOCAL_SERVICE_STOP).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def apply_local_service_stop(server, deployment_root):
    """Request normal Supervisor-process shutdown; never acknowledge completion here."""
    if local_service_stop_requested(deployment_root):
        server.should_exit = True
        return True
    return False


@contextmanager
def _reviewed_stop_actor(registry, admin_key, account_id, revision):
    from .access_policy import emergency_stopped, positive, uuid
    from .account_administration import AccountAdministration

    _operator_key(registry, admin_key)
    uuid(account_id)
    positive(revision)
    store = HAOSAccountStore(registry)
    with store._local_stop_snapshot() as db:
        actor = AccountAdministration(db).state(account_id)
        require(actor is not None and actor.enabled and not actor.local_deny
                and actor.role == "administrator" and actor.revision == revision)
        yield store.folder, emergency_stopped(db), db


def review_emergency_stop(registry, admin_key, *, account_id, revision):
    """Review the local operator and exact Portal administrator without a write."""
    with _reviewed_stop_actor(registry, admin_key, account_id, revision) as (folder, stopped, _db):
        if local_service_stop_requested(folder.parent):
            return "service_stop_requested"
        return "already_stopped" if stopped else "reviewed"


def request_local_service_stop(registry, admin_key, *, account_id, revision):
    """Persist only a service stop. Do not write to the account store or its witness."""
    from .storage import _private

    with _reviewed_stop_actor(registry, admin_key, account_id, revision) as (folder, _stopped, _db):
        # The read-only snapshot still reserves SQLite's writer; a concurrent
        # role change cannot interleave with the stop request.
        marker = folder / LOCAL_SERVICE_STOP
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            _private(marker)
            fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            _private(marker)
            require(os.fstat(fd).st_size == 0)
            os.fsync(fd)
        finally:
            os.close(fd)
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def prepare_closed_recovery(registry, admin_key, *, account_id, revision):
    """Turn off the saved browser origin; leave the durable service stop intact."""
    from .haos_origin_policy import MODES, PortalOriginPolicy
    from .storage import _private

    installation, epoch = registry.installation_identity()
    with _reviewed_stop_actor(registry, admin_key, account_id, revision) as (folder, _stopped, _db):
        marker = folder / LOCAL_SERVICE_STOP
        def verify_stopped():
            _private(marker)
            return marker.lstat().st_size == 0
        require(verify_stopped() is True)
        target = PortalOriginPolicy(folder.parent / "origin-policy", installation=installation,
            epoch=epoch, eligible=frozenset(MODES), initial="off")
        target._keep_closed_for_local_recovery(verify_stopped=verify_stopped)


def inventory_closed_access(registry, admin_key, *, account_id, revision):
    """Count surviving local access records; never test a login or prove revocation."""
    from .haos_account_store import group_recovery_ticket_table
    from .invitations import device_invitation_table
    from .storage import _private

    with _reviewed_stop_actor(registry, admin_key, account_id, revision) as (folder, stopped, db):
        marker = folder / LOCAL_SERVICE_STOP
        _private(marker)
        require(marker.lstat().st_size == 0)
        now = int(time.time())
        accounts = db.execute("SELECT COUNT(*) FROM accounts WHERE enabled=1").fetchone()[0]
        passkeys = db.execute("SELECT COUNT(*) FROM b12_credentials WHERE revoked=0").fetchone()[0]
        # Count conservatively: these are unexpired records, not evidence that
        # any token, redemption, account revision or session would be accepted.
        invitations = db.execute("SELECT COUNT(*) FROM c13_invitations WHERE expires>?",
                                 (now,)).fetchone()[0]
        devices = db.execute("SELECT COUNT(*) FROM device_invitations WHERE expires>? AND consumed=0",
                             (now,)).fetchone()[0] if device_invitation_table(db) else 0
        group_tickets = db.execute("SELECT COUNT(*) FROM haos_group_recovery_ticket WHERE expires>?",
                                   (now,)).fetchone()[0] if group_recovery_ticket_table(db) else 0
        return {"portal_service_stop_recorded":True, "account_deny_latch_recorded":stopped,
                "enabled_accounts":accounts, "unrevoked_stored_keys":passkeys,
                "unexpired_invitation_records":invitations, "unexpired_extra_device_records":devices,
                "unexpired_group_recovery_records":group_tickets, "reopening_verified":False}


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
    for name in ("review-emergency-stop", "request-local-service-stop", "prepare-closed-recovery", "inventory-closed-access"):
        stop = actions.add_parser(name, allow_abbrev=False)
        stop.add_argument("--admin-key", required=True, type=Path)
        stop.add_argument("--account-id", required=True)
        stop.add_argument("--revision", required=True, type=int)
        if name == "request-local-service-stop":
            stop.add_argument("--confirm-keep-paper-holds", action="store_true", required=True)
        if name == "prepare-closed-recovery":
            stop.add_argument("--confirm-browser-stays-closed", action="store_true", required=True)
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
        if request.command == "request-local-service-stop":
            request_local_service_stop(registry, request.admin_key,
                account_id=request.account_id, revision=request.revision)
            print("Lokal afbrydelse er registreret. Kontrollér i Home Assistant, at Portal-appen er stoppet. "
                  "Ingen kort er frigivet.")
            return 0
        if request.command == "prepare-closed-recovery":
            prepare_closed_recovery(registry, request.admin_key,
                account_id=request.account_id, revision=request.revision)
            print("Portalens gemte browseradgang er slået fra. Afbrydelsen og kortspærringerne er bevaret.")
            return 0
        if request.command == "inventory-closed-access":
            inventory = inventory_closed_access(registry, request.admin_key,
                account_id=request.account_id, revision=request.revision)
            print(json.dumps(inventory, ensure_ascii=True))
            return 0
        if request.command == "review-emergency-stop":
            result = review_emergency_stop(registry, request.admin_key,
                account_id=request.account_id, revision=request.revision)
            print({
                "service_stop_requested": "En lokal afbrydelse er registreret. Se appens faktiske status i Home Assistant.",
                "already_stopped": "En lokal nødspærring er registreret. Intet er ændret.",
                "reviewed": "Lokal operator og Portal-administrator er bekræftet. Kontrollen har ikke stoppet Portal.",
            }[result])
            return 0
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
        if request.command == "inventory-closed-access":
            print("Den lokale adgangsoversigt kunne ikke læses. Hold Portal lukket.", file=sys.stderr)
            return 2
        if request.command == "prepare-closed-recovery":
            print("Klargøringen kunne ikke bekræftes. Hold Portal lukket.", file=sys.stderr)
            return 2
        if request.command == "request-local-service-stop":
            print("Afbrydelsen kunne ikke bekræftes. Kontrollér appens status i Home Assistant og stop den om nødvendigt.",
                  file=sys.stderr)
            return 2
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
