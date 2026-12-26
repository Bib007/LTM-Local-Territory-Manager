"""One-time, local V2 pairing and revision-one card journal verification.

Card credentials are separate from the running V1 account pair. These helpers
do not enable sync, start listeners, provision the remote witness or read any
existing account/territory store.
"""
from contextlib import closing
from hashlib import sha256
import os
import sqlite3
from uuid import uuid4

from .access_policy import require, uuid
from .assignment_inbox import _clear_pending, _mark, _read_guard, _write_guard
from .card_assignments import _pack
from .contract_version import V2
from .haos_card_provision import read_card_slot
from .haos_deployment import HAOSDeployment, isolated_owned_login_image
from .haos_pair_enrollment import enroll_portal_peer
from .peer_pairing import Binding, PairingRegistry, admin_root_message
from .peer_tls import BoundPortalTLS
from .storage import (DB_NAME, SCHEMA_VERSION, _check_files, _existing_header, _private,
                      _schema, _scripts, _slot_lock, _validate, _validate_unpaired_v2)


def _slot(role, binding):
    from .haos_pair_setup import DESKTOP, PORTAL

    require(not isolated_owned_login_image() and type(binding) is Binding
            and binding.checked().contract_version == V2)
    root = PORTAL if role == "portal" else DESKTOP
    deployment = HAOSDeployment.load(root, role=role)
    require(deployment is not None and deployment.installation == binding.desktop_id)
    folder = root / "card-journal"
    return deployment, folder, read_card_slot(folder, role=role, binding=binding)


def _portal_slot(registry, binding):
    deployment, folder, metadata = _slot("portal", binding)
    require(type(registry) is PairingRegistry and registry.path == folder / DB_NAME)
    _check_files(registry.path, startup=True)
    _existing_header(registry.path)
    return deployment, folder, metadata


def _pointer(state):
    return {"revision": 1, "digest": sha256(_pack(state)).hexdigest()}


def _uninitialized_portal(db, binding, *, paired):
    if paired:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        # An existing sealed v26 slot retains its original schema and guard.
        # Only a fresh v27 slot admits the new group receipt path.
        require(version in (26, SCHEMA_VERSION))
        _validate(db, _scripts(V2), version)
    else:
        _validate_unpaired_v2(db)
    require(db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
            == [(binding.portal_id,binding.epoch_id,0)])
    # After validating the schema, prove this is an unused card slot. A
    # seeded publisher, login, account or prior domain event blocks setup.
    allowed = {"schema_migrations", "instance", "a05_v2_fixture"}
    if paired:
        allowed.update(("d19_admin_root", "d19_admin_commands", "d19_clock",
                        "d19_peer", "d19_credentials", "d19_challenges"))
    for kind, name, *_ in _schema(db):
        if kind == "table" and name not in allowed and not name.startswith("sqlite_"):
            identifier = '"' + name.replace('"', '""') + '"'
            require(db.execute("SELECT 1 FROM " + identifier + " LIMIT 1").fetchone() is None)


def pair_empty_portal_card_slot(*, registry, binding, desktop_settings, desktop_certificate,
                                portal_certificate, approve_locally, prove_on_desktop, portal_key_file):
    """Sign the unused V2 registry through explicit local operator approval."""
    deployment, folder, _ = _portal_slot(registry, binding)
    deployment.require_match(desktop_settings)
    require(callable(approve_locally) and callable(prove_on_desktop))
    with _slot_lock(folder), closing(sqlite3.connect(registry.path.as_uri()+"?mode=ro", uri=True)) as db:
        _uninitialized_portal(db, binding, paired=False)
        require(not any(os.path.lexists(folder / n) for n in (".d21-guard.json", ".d21-pending.json")))
    # Never hold a SQLite or slot lock while waiting for the local signers.
    nonce, deadline = registry.prepare_admin()
    signature = approve_locally(admin_root_message(binding.portal_id,binding.epoch_id,
                                                    nonce,deadline,registry.admin))
    registry.provision_admin(binding.portal_id,binding.epoch_id,nonce=nonce,deadline=deadline,
                             signature=signature)
    return enroll_portal_peer(portal_settings=deployment,desktop_settings=desktop_settings,
        registry=registry,binding=binding,desktop_certificate=desktop_certificate,
        portal_certificate=portal_certificate,approve_locally=approve_locally,
        prove_on_desktop=prove_on_desktop,portal_key_file=portal_key_file)


def _authorize_portal(db, connection, *, tls, registry, binding, credential_id):
    require(type(tls) is BoundPortalTLS and uuid(credential_id) == credential_id)
    try:
        local_pin = tls.local_pin(connection,binding=binding,credential_id=credential_id,
                                  registry_now=registry.clock())
        require(registry._transport_binding_locked(db,connection,local_pin=local_pin,binding=binding)
                == credential_id)
    except (ValueError, OSError):
        require(False)


def initialize_portal_card_baseline(connection, *, tls, registry, binding, credential_id, receipt_key):
    """Seal the empty paired journal only on the exact live V2 transport."""
    _, folder, metadata = _portal_slot(registry,binding)
    require(type(tls) is BoundPortalTLS and uuid(credential_id) == credential_id
            and type(receipt_key) is bytes and len(receipt_key) == 32
            and sha256(receipt_key).hexdigest() == metadata["witness_key_sha256"])
    pending, guard = folder / ".d21-pending.json", folder / ".d21-guard.json"

    authority = dict(tls=tls,registry=registry,binding=binding,credential_id=credential_id)
    with _slot_lock(folder):
        _check_files(registry.path,startup=True)
        require(not os.path.lexists(guard) and not os.path.lexists(pending)
                and read_card_slot(folder,role="portal",binding=binding) == metadata)
        with closing(sqlite3.connect(registry.path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
            require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                _uninitialized_portal(db,binding,paired=True)
                _authorize_portal(db,connection,**authority)
                commit = str(uuid4())
                _write_guard(pending,{"status":"pending","next_commit_id":commit})
                _write_guard(guard,{"status":"pending","next_commit_id":commit})
                db.execute("INSERT INTO d21_state VALUES(1,?,?,?,?,?,0,1,?,?,?)",
                    (*binding.identity()[:3],metadata["desktop_stream"],metadata["portal_stream"],
                     commit,"0"*64,metadata["witness_key_sha256"]))
                mark = _mark(db)
                _authorize_portal(db,connection,**authority)
                db.commit()
            finally:
                if db.in_transaction:
                    db.rollback()
            _write_guard(guard,mark)
            require(mark == _mark(db) == _read_guard(guard))
            _clear_pending(pending)
            return _pointer(mark)


def read_portal_card_baseline(connection, *, tls, registry, binding, credential_id):
    """Recover a committed initial pointer, never reset an initialized slot."""
    from .haos_card_journal import _open_portal_card_snapshot

    with _open_portal_card_snapshot(registry,binding) as (db,current):
        _authorize_portal(db,connection,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
        mark = current()
        require(mark["state"]["revision"] == 1 and mark["state"]["watermark"] == 0)
        return _pointer(mark)


def read_desktop_card_baseline(connection, *, peers, binding, credential_id):
    """Read the fixed Desktop baseline without opening a normal or fixture Store."""
    from distrikt.app.desktop_outbox import (delivery_config, domain_hash, guard_path,
                                            read_guard, registry_hash, state, verify_schema)
    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry
    from distrikt.app.store import MODULES

    _, folder, meta = _slot("desktop",binding)
    workspace = folder / "workspace"
    require(type(peers) is HAOSDesktopCardPeerRegistry and peers.deployment.installation == binding.desktop_id
            and uuid(credential_id) == credential_id)

    def authorize():
        bound = peers.authorize_transport(connection,credential_id)
        require(all(getattr(bound,k) == v for k,v in vars(binding).items()))

    authorize()
    with _slot_lock(folder):
        _private(workspace,directory=True)
        files = {key:workspace/(filename+".sqlite3") for key,filename in MODULES.items()}
        for path in files.values():
            _private(path)
            require(not any(os.path.lexists(str(path)+suffix) for suffix in ("-wal","-shm","-journal")))
        with closing(sqlite3.connect(files["settings"].as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
            for module,path in files.items():
                if module != "settings":
                    db.execute("ATTACH DATABASE ? AS "+module,(path.as_uri()+"?mode=ro",))
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            try:
                verify_schema(db)
                current = state(db)
                require(tuple(current[k] for k in ("installation_id","peer_id","security_epoch_id",
                            "contract_version")) == binding.identity()
                        and current["stream_id"] == meta["desktop_stream"]
                        and delivery_config(db) == (meta["portal_stream"],meta["witness_key_sha256"])
                        and current["guard_revision"] == 1
                        and current["stream_sequence"] == current["commit_watermark"] == 0
                        and current["journal_head_sha256"] == current["targeted_tail_sha256"] == "0"*64
                        and current["registry_sha256"] == registry_hash(db)
                        and current["domain_sha256"] == domain_hash(db))
                uuid(current["commit_id"])
                for table in ("main.d20_events","main.d20_cards","main.d20_accounts",
                              "main.d21_delivery","main.d23_inbox","notes.task_images"):
                    require(db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None)
                require(db.execute("SELECT id,deleted_at,batch FROM main.records").fetchall()
                        == [("config",None,None)])
                for module in files.keys() - {"settings"}:
                    require(db.execute("SELECT 1 FROM "+module+".records LIMIT 1").fetchone() is None)
                require(read_guard(guard_path(workspace)) == {"status":"committed","state":current}
                        and read_card_slot(folder,role="desktop",binding=binding) == meta)
                # Revalidate the live role-owned mTLS credential before exporting
                # only this initial revision and digest, not the database state.
                authorize()
                return _pointer(current)
            finally:
                db.rollback()
