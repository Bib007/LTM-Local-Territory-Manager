"""Create fresh, offline, role-separated LTM HAOS fixture inputs. Never installs."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import secrets
import sys
import tempfile
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from distrikt.app.desktop_outbox import guard_path, read_guard
from portal.access_policy import AccessDenied, require
from portal.account_administration import AccountAdministration, AccountCommand
from portal.assignment_inbox import SyntheticInbox, _read_guard
from portal.beta_data_version import BetaDataVersion
from portal.card_assignments import _pack
from portal.contract_version import V2
from portal.fixtures import fixture_id
from portal.haos_fictional_ib import ADDRESS_ID, ADDRESS_LABEL, FRONT, IB_DATE
from portal.peer_deadlines import DeadlineBook
from portal.peer_pairing import PairingRegistry
from portal.peer_tls import BoundPortalTLS
from portal.storage import DB_NAME, _safe_ancestors
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_fictional_pair_marker import _pointer
from scripts.ltm2_haos_peer_bridge import _metadata, _write, prepare

PROFILE = "ltm-haos-paired-fictional-1"
TARGETED_PROFILE = "ltm-haos-paired-fictional-targeted-1"
MAPPED_ACTOR = (fixture_id("account", 1), fixture_id("publisher", 1))


@contextmanager
def _private_umask():
    previous = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(previous)


def _desktop(root,binding,streams,receipt_key,*,target_group=None):
    account, publisher = MAPPED_ACTOR
    with closing(Store(root)) as store:
        store.mutate("settings.save", {"external_data_enabled": False})
        card = store.mutate("card.save", {"number": "TEST-BRIDGE", "kind": "By",
            "name": "TEST-D21-HAOS-BRIDGE", "temporary": True})["id"]
        person = store.mutate("publisher.save", {"name": "TEST-D21-PUBLISHER"})["id"]
        provision(store, [(card, "desktop")], identity=(*binding.identity()[:3], streams[0]),
                  account_mappings={person: (publisher, account)}, inbound=True, reconciliation=True,
                  delivery=(streams[1], sha256(receipt_key).hexdigest()), contract_version=V2,
                  ib_front=FRONT, ib_addresses=[(card, ADDRESS_ID, 1, ADDRESS_LABEL)],
                  ib_entries=[(card, ADDRESS_ID, IB_DATE)],targeted=target_group is not None)
    initial = read_guard(guard_path(root))
    require(initial["status"] == "committed" and initial["state"]["guard_revision"] == 1)
    # This is deliberately the initial reservation in a brand-new unopened
    # fixture. No previously enrolled or running app may use this provisioner.
    with closing(open_fixture(root, contract_version=V2)) as store:
        with store.transaction():
            if target_group is None:
                store._desktop_outbox.stage_assignment(card,expected_revision=1,
                                                       paper_removed=True,auth_revision=None)
            else:
                from haos_card_offer import CardOfferCandidate

                selected = CardOfferCandidate(card,account,publisher,target_group,store.revision)
                store._desktop_outbox.stage_targeted_assignment(store,selected,expected_revision=1,
                    paper_removed=True,authorization_revision=1)
    state = read_guard(guard_path(root))
    require(state["status"] == "committed" and state["state"]["stream_sequence"] == 3)
    require(state["state"]["guard_revision"] == initial["state"]["guard_revision"] + 1)
    return initial["state"], state["state"]


def _portal(destination, capsule, binding, credential, streams, receipt_key):
    account, publisher = MAPPED_ACTOR
    # Reuse the explicit offline B08 fixture creation path. Only the closed
    # + sealed journal is copied; never use the installed login database.
    with tempfile.TemporaryDirectory(prefix="ltm-portal-b08-", dir="/tmp") as work:
        source = Path(work).resolve() / DB_NAME
        _write(source, (capsule / DB_NAME).read_bytes())
        admin_key = Ed25519PublicKey.from_public_bytes((capsule / "admin.pub").read_bytes())
        registry = PairingRegistry(source, admin_public_key=admin_key, deadlines=DeadlineBook())
        tls = BoundPortalTLS(ca_file=capsule/"ca.pem", cert_file=capsule/"app.pem", key_file=capsule/"app.key")
        inbox = SyntheticInbox(source, registry, binding, credential, *streams, witness_key=receipt_key, tls=tls, synthetic_ib_enabled=True)
        with inbox._db() as db:
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?", (publisher,)).fetchone()
            db.execute("BEGIN IMMEDIATE")
            admin = AccountAdministration(db, verify_desktop=lambda c, i, e:
                (c.account_id,c.publisher_id,i,e) == (account,publisher,binding.portal_id,binding.epoch_id))
            admin.apply(AccountCommand("create", account, publisher, 0, 1))
            admin.apply(AccountCommand("snapshot", account, publisher, 1, 1, role="publisher", group_id=group,
                                       enabled=True))
            db.commit()
        inbox.provision()
        state = _read_guard(inbox.guard)
        require(state["status"] == "committed" and state["state"]["watermark"] == 0)
        _write(destination / source.name, source.read_bytes())
        _write(destination / inbox.guard.name, inbox.guard.read_bytes())
        return state,group


def prepare_bundle(output,marker_origin,*,targeted=False):
    require(type(targeted) is bool and isinstance(output, Path) and output.is_absolute()
            and output.name.startswith("ltm-haos-fictional-"))
    _safe_ancestors(output.parent)
    roles = ("desktop", "portal", "provisioner")
    tokens = {role: secrets.token_urlsafe(32) for role in roles}
    for role in ("desktop", "portal"):
        BetaDataVersion(marker_origin, role, tokens[role])  # Validate; no HTTP.
    with _private_umask():
        output.mkdir(mode=0o700)  # Existing output is refused, never reused.
        desktop = output / "desktop-data"
        portal_data = output / "portal-data"
        portal_config = output / "portal-config"
        desktop_capsule = desktop / "ltm-desktop-peer-fictional-beta1"
        desktop_profile = desktop / "ltm-2.0-beta-fictional"
        portal_capsule = portal_config / "fictional-peer"
        inbox = portal_data / "ltm2-private-home" / "paired-fictional-beta"
        operator = output / "operator-only"
        for directory in (desktop_capsule, desktop_profile, portal_capsule, inbox, operator):
            directory.mkdir(mode=0o700, parents=True)
        prepare(portal_capsule, desktop_capsule, channel=True)
        binding, credential = _metadata(portal_capsule, channel=True)
        require(_metadata(desktop_capsule, channel=True) == (binding, credential))
        streams = tuple(str(uuid4()) for _ in range(2))
        receipt_key = secrets.token_bytes(32)
        pstate,group = _portal(inbox,portal_capsule,binding,credential,streams,receipt_key)
        dinitial,dstate = _desktop(desktop_profile/"workspace",binding,streams,receipt_key,
                                  target_group=group if targeted else None)
        profile = TARGETED_PROFILE if targeted else PROFILE
        _write(desktop_profile/"profile.json", _pack({"profile": "ltm-2.0-beta-fictional", "schema": 1}))
        for role, base in (("desktop", desktop), ("portal", portal_config)):
            folder = base / f"ltm2-data-version-{role}"
            folder.mkdir(mode=0o700)
            _write(folder/"beta-data-version.json",
                   _pack({"origin": marker_origin, "role": role, "token": tokens[role]}))
        _write(desktop_capsule/"haos-sync.json", _pack({"profile": profile, "receipt_key": receipt_key.hex()}))
        _write(portal_capsule/"haos-sync.json", _pack({"profile": profile, "desktop_stream": streams[0],
                   "portal_stream": streams[1], "receipt_key": receipt_key.hex(), "fictional_ib_display": True}))
        first = {"desktop": _pointer("desktop", dinitial), "portal": _pointer("portal", pstate)}
        newest = dict(first, desktop=_pointer("desktop", dstate))
        move = {"side": "desktop", "ticket": secrets.token_hex(16)}
        _write(operator/"marker-provision.json", _pack({"op": "provision", "pair": first}))
        _write(operator/"marker-desktop-bootstrap.json", _pack([
            dict(move, op="prepare", pair=first), dict(move, op="finish", pair=newest),
            {"op": "verify", "pair": newest}]))
        _write(operator/"marker-role-digests.json", _pack({
            f"LTM_{role.upper()}_TOKEN_SHA256": sha256(tokens[role].encode("ascii")).hexdigest()
            for role in roles}))
        _write(operator/"marker-provisioner.json", _pack({"origin": marker_origin, "token": tokens["provisioner"]}))
        _write(output/"READY-TO-STAGE.txt", b"Fictional input only; no marker activation or installation has been performed.\n")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional-haos", action="store_true", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--marker-origin", required=True)
    parser.add_argument("--targeted-first-card",action="store_true",
                        help="Use one explicitly addressed fictional card instead of the shared pool")
    args = parser.parse_args()
    try:
        result = prepare_bundle(args.output,args.marker_origin,targeted=args.targeted_first_card)
    except (OSError, ValueError, TypeError, KeyError, AccessDenied) as exc:
        # Never log operator payloads, private keys or provisioning credentials.
        print(f"Fictional HAOS preparation stopped: {type(exc).__name__}.", file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
