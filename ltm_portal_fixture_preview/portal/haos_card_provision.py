"""One-time blank storage preparation for the normal HAOS card workspaces."""
from contextlib import closing
from hashlib import sha256
import json
import os
import stat
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from .access_policy import require, uuid
from .contract_version import V2
from .haos_deployment import HAOSDeployment, isolated_owned_login_image
from .peer_pairing import Binding
from .storage import DB_NAME, PILOT_ZONE, _create_file, _private, _safe_ancestors, _slot_lock, initialize_fresh


SLOT_FILE = "card-slot-v1.json"
CATALOG_PAUSE_FILE = ".card-catalog-paused-v1.json"


def _slot_metadata(role, binding, desktop_stream, portal_stream, receipt_key):
    return {"role": role, "desktop_id": binding.desktop_id, "portal_id": binding.portal_id,
            "epoch_id": binding.epoch_id, "desktop_stream": desktop_stream, "portal_stream": portal_stream,
            "witness_key_sha256": sha256(receipt_key).hexdigest()}


def _encode_slot(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _write_slot(folder, value):
    fd = os.open(folder / SLOT_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(_encode_slot(value))
        file.flush()
        os.fsync(file.fileno())


def read_card_slot(folder, *, role, binding):
    """Read nonsecret provisioning metadata, not a pairing or write permit."""
    _safe_ancestors(folder)
    _private(folder, directory=True)
    fd = os.open(folder / SLOT_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)
        raw = file.read(1025)
    require(not os.path.lexists(folder/CATALOG_PAUSE_FILE))
    return _decode_legacy_slot(raw,role=role,binding=binding)


def _decode_legacy_slot(raw, *, role, binding):
    require(0 < len(raw) <= 1024)
    slot = json.loads(raw)
    require(type(slot) is dict and slot.keys() == {"role", "desktop_id", "portal_id", "epoch_id",
            "desktop_stream", "portal_stream", "witness_key_sha256"} and _encode_slot(slot) == raw)
    require(slot["role"] == role and (slot["desktop_id"], slot["portal_id"], slot["epoch_id"])
            == binding.identity()[:3] and uuid(slot["desktop_stream"]) != uuid(slot["portal_stream"]))
    digest = slot["witness_key_sha256"]
    require(type(digest) is str and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest))
    return slot


def _portal_base(folder, binding):
    """Build the empty schema only. The signed peer and D21 guard come later."""
    path = folder / DB_NAME
    _create_file(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)) as db:
        initialize_fresh(db, {"groups": [], "publishers": [], "cards": []},
                         contract_version=V2, service_timezone=PILOT_ZONE)
        db.execute("BEGIN IMMEDIATE")
        require(db.execute("UPDATE instance SET installation_id=?,epoch_id=? WHERE ib_enabled=0",
                           (binding.portal_id, binding.epoch_id)).rowcount == 1)
        db.commit()


def _desktop_base(folder, binding, desktop_stream, portal_stream, receipt_key):
    from distrikt.app.desktop_directory import ADMIN_SCHEMA, SCHEMA as DIRECTORY_SCHEMA
    from distrikt.app.desktop_inbox import D24_SCHEMA
    from distrikt.app.desktop_outbox import (D21_SCHEMA, SCHEMA, TARGETED_SCHEMA, canonical,
                                             durable_replace, guard_path, initial_state)
    from distrikt.app.store import Store

    # Store opens only this brand-new child, never the existing Beta volume.
    with closing(Store(folder)) as store:
        store.db.executescript(SCHEMA + D21_SCHEMA + TARGETED_SCHEMA + D24_SCHEMA + DIRECTORY_SCHEMA + ADMIN_SCHEMA)
        store.db.execute("BEGIN IMMEDIATE")
        try:
            # There are no users, cards, or loans. The sole initial record
            # is this blank Store's own settings, never a copied profile.
            require(all(not store.all(module, deleted=True) and not store.all(module)
                        for module in ("publishers", "cards", "loans")))
            settings = store.all("settings")
            require(len(settings) == 1 and settings[0]["id"] == "config")
            store.db.execute("INSERT INTO main.d20_objects VALUES(?,?,?,?,?)",
                             ("main", "config", str(uuid4()), 1, 0))
            store.db.execute("INSERT INTO main.d21_config VALUES(1,?,?)",
                             (portal_stream, sha256(receipt_key).hexdigest()))
            state = initial_state(store.db, *binding.identity()[:3], desktop_stream, contract_version=V2)
            store.db.execute("INSERT INTO main.d20_state VALUES(1,?)", (canonical(state).decode(),))
            store.db.commit()
        except BaseException:
            if store.db.in_transaction:
                store.db.rollback()
            raise
        durable_replace(guard_path(folder), {"status": "committed", "state": state})


def prepare_empty_card_journal(role, *, binding, desktop_stream, portal_stream, receipt_key):
    """Prepare a fresh role-owned journal; fail if its destination has anything.

    Trusted local setup supplies a previously verified V2 binding and the
    stream choices. This step neither pairs nor provisions the remote version
    witness, and nobody gets card access by creating an empty workspace.
    """
    from .haos_pair_setup import DESKTOP, PORTAL

    roots = {"desktop": DESKTOP, "portal": PORTAL}
    require(type(role) is str and role in roots and not isolated_owned_login_image()
            and type(binding) is Binding and binding.checked().contract_version == V2
            and uuid(desktop_stream) != uuid(portal_stream)
            and type(receipt_key) is bytes and len(receipt_key) == 32)
    root = roots[role]
    settings = HAOSDeployment.load(root, role=role)
    require(settings is not None and settings.installation == binding.desktop_id)
    destination = root / "card-journal"
    _safe_ancestors(root)
    with _slot_lock(root):
        _private(destination, directory=True)
        require(not any(destination.iterdir()))
        with TemporaryDirectory(prefix=".card-journal-stage-", dir=root) as work:
            folder = Path(work) / "card-journal"
            folder.mkdir(mode=0o700)
            if role == "desktop":
                # D20 deliberately keeps its guard beside the database folder.
                # Keep both under the same atomically installed dedicated slot.
                workspace = folder / "workspace"
                workspace.mkdir(mode=0o700)
                _desktop_base(workspace, binding, desktop_stream, portal_stream, receipt_key)
            else:
                _portal_base(folder, binding)
            _write_slot(folder, _slot_metadata(role, binding, desktop_stream, portal_stream, receipt_key))
            for path in folder.rglob("*"):
                require(not path.is_symlink() and (path.is_dir() or path.is_file()))
                if path.is_file():
                    # The 0700 parent protects files during initial SQLite setup.
                    path.chmod(0o600)
                    _private(path)
                    with path.open("rb") as file:
                        os.fsync(file.fileno())
            directories = [folder / "workspace", folder] if role == "desktop" else [folder]
            for directory in directories:
                _private(directory, directory=True)
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            _private(destination, directory=True)
            require(not any(destination.iterdir()))
            # POSIX rename replaces only an empty directory; a concurrent
            # writer adding any entry makes it fail rather than lose data.
            os.rename(folder, destination)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    return destination

def configured_card_binding(role):
    """Derive only the V2 identity from the current signed V1 pair, not its credential."""
    from dataclasses import replace
    from .haos_card_startup import _current_portal_binding
    from .haos_pair_cli import desktop_module
    from .haos_peer_registry import HAOSPortalPeerRegistry

    require(role in ("desktop", "portal") and not isolated_owned_login_image())
    if role == "desktop":
        peers = desktop_module("haos_peer_registry").HAOSDesktopPeerRegistry()
        saved = peers.binding(credential := peers.transport_credential())
        account = Binding(*(getattr(saved, field) for field in Binding.__dataclass_fields__)).checked()
    else:
        account, credential = _current_portal_binding(HAOSPortalPeerRegistry.from_owned_admin_key())
    require(account.contract_version == "1.0.0")
    return replace(account, contract_version=V2), credential


def prepare_configured_card_journal(role, *, desktop_stream, portal_stream, receipt_key):
    """Prepare a fresh V2 slot and receipt key under the already signed V1 pair.

    Run separately as each app's local service user with the same operator
    inputs. An occupied slot or key is never repaired or overwritten here.
    Pairing the V2 slots and provisioning the witness are separate actions.
    """
    from .haos_pair_setup import DESKTOP, PORTAL, _save

    require(role in ("desktop", "portal") and not isolated_owned_login_image()
            and type(receipt_key) is bytes and len(receipt_key) == 32)
    root = DESKTOP if role == "desktop" else PORTAL
    _safe_ancestors(root)
    _private(root, directory=True)
    key_path = root / "card-startup-receipt.key"
    require(not os.path.lexists(key_path))
    binding, _ = configured_card_binding(role)

    folder = prepare_empty_card_journal(role, binding=binding, desktop_stream=desktop_stream,
                                        portal_stream=portal_stream, receipt_key=receipt_key)
    # A failure here leaves an occupied, not-ready slot. Never regenerate the
    # key independently of its journal digest or replace a different key.
    _save(key_path, receipt_key)
    require(read_card_slot(folder, role=role, binding=binding)["witness_key_sha256"]
            == sha256(receipt_key).hexdigest())
    return folder
