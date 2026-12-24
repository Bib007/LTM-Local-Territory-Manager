"""Fresh, closed Desktop and Portal card storage for the isolated owned-account HAOS trial."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

from portal.access_policy import require, uuid
from portal.haos_version_gate import VersionPointer
from portal.contract_version import PILOT_ZONE, V2
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_owned_card_material import OWNED_CARD_NAME, OWNED_CARD_NUMBER
from portal.storage import DB_NAME, _create_file, _private, _safe_ancestors, initialize_fresh
from distrikt.app.desktop_outbox import guard_path, read_guard
from scripts.ltm2_fictional_desktop_store import Store, provision

TEST_GROUP = "TEST-D21-OWNED-GROUP"
_CARD_LOGIN_PEER = {
    "desktop": Path("/data/ltm-deployment/desktop-peer"),
    "portal": Path("/config/ltm-deployment/portal-peer"),
}


def _scope_binding(scope):
    require(type(scope) is VerifiedDesktopScope and scope.enabled is True
            and scope.invitation is None and scope.binding is not None
            and type(scope.revision) is int and scope.revision > 0
            and type(scope.desktop_pointer) is VersionPointer and scope.desktop_pointer.role == "desktop")
    binding = scope.binding.checked()
    require((scope.installation_id,scope.epoch_id) == (binding.portal_id,binding.epoch_id)
            and all(uuid(v) == v for v in (scope.account_id,scope.publisher_id,scope.group_id)))
    return binding


def prepare_portal_card_store(root, *, scope):
    """Create the unopened D21 store for the same fictional pair, no login state."""
    require(isinstance(root,Path) and root.is_absolute() and root.name == "portal"
            and root.parent.name.startswith("ltm-haos-owned-card-"))
    binding = _scope_binding(scope)
    _safe_ancestors(root.parent)
    _private(root.parent,directory=True)
    root.mkdir(mode=0o700)
    path = root / DB_NAME
    _create_file(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
        initialize_fresh(db, {"groups":[{"group_id":scope.group_id,"label":TEST_GROUP}],
            "publishers":[{"publisher_id":scope.publisher_id,"group_id":scope.group_id,
                           "label":"TEST-D21-OWNED-PUBLISHER"}],"cards":[]},
            contract_version=V2,service_timezone=PILOT_ZONE)
        db.execute("BEGIN IMMEDIATE")
        # No account, passkey, or pairing exists in this new file. Give only
        # this disposable card store the published scope's instance identity.
        require(db.execute("UPDATE instance SET installation_id=?,epoch_id=? WHERE ib_enabled=0",
                           (binding.portal_id,binding.epoch_id)).rowcount == 1)
        db.commit()
    return path


def prepare_desktop_card_store(root, *, scope, streams, receipt_key, _test_front=False):
    """Match the live fixture's account, group and pair; leave delivery pending.

    No account or card is published here. The resulting new D20 stream has
    no events and no fake acknowledgments. The installed writer must still
    prove current membership before an independently witnessed transfer.
    """
    require(isinstance(root,Path))
    require(root.is_absolute() and root.name == "workspace"
            and (root.parent.name.startswith("ltm-haos-owned-card-") or
                 (_test_front is True and root.parent.name == "card-journal"
                  and root.parent.parent.name.startswith("ltm-haos-owned-card-"))))
    binding = _scope_binding(scope)
    require(type(streams) is tuple and len(streams) == 2 and streams[0] != streams[1]
            and all(uuid(v) == v for v in streams)
            and type(receipt_key) is bytes and len(receipt_key) == 32)
    _safe_ancestors(root.parent)
    _private(root.parent,directory=True)
    root.mkdir(mode=0o700)  # Refuse any existing installation or copy.
    with closing(Store(root)) as store:
        store.mutate("settings.save", {"external_data_enabled": False})
        card = store.mutate("card.save", {"number": OWNED_CARD_NUMBER,"kind": "By",
            "name": OWNED_CARD_NAME,"temporary": True})["id"]
        if _test_front:
            with store.transaction():
                record = store.require("cards",card)
                record["geo_polygon"] = [[9.75,55.55],[9.752,55.55],[9.752,55.553],[9.75,55.553]]
                record["notes"] = "PRIVATE-NOTES-DO-NOT-SEND"
                store.put("cards",record)
        person = store.mutate("publisher.save", {"name":"TEST-D21-OWNED-PUBLISHER","group":TEST_GROUP})["id"]
        provision(store,[(card,"desktop")],identity=(*binding.identity()[:3],streams[0]),
                  account_mappings={person:(scope.publisher_id,scope.account_id)},
                  delivery=(streams[1],sha256(receipt_key).hexdigest()),targeted=True,
                  inbound=True,reconciliation=True,contract_version=V2,
                  directory_groups=((scope.group_id,TEST_GROUP,365),))
    mark = read_guard(guard_path(root))
    require(mark["status"] == "committed" and mark["state"]["stream_sequence"] == 0)
    return mark["state"],card,person


def pair_portal_card_store(path, *, scope, desktop_certificate, portal_certificate,
                           sign_desktop, sign_portal):
    """Reuse the authorized pins on a separate, unused fictional card slot."""
    from scripts.ltm2_v2_fictional_pair import pair_fresh_fixture_registry

    require(isinstance(path,Path) and path.is_absolute()
            and path.name == DB_NAME and path.parent.name == "portal"
            and path.parent.parent.name.startswith("ltm-haos-owned-card-"))
    binding = replace(_scope_binding(scope),contract_version=V2)
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    _private(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        require(db.execute("SELECT publisher_id,group_id FROM publishers").fetchall()
                == [(scope.publisher_id,scope.group_id)])
    registry,credential = pair_fresh_fixture_registry(path,binding,
        desktop_certificate=desktop_certificate,portal_certificate=portal_certificate,
        sign_desktop=sign_desktop,sign_portal=sign_portal)
    return registry,binding,credential


def initialize_owned_card_account(path, *, registry, binding, credential, scope, read_current_scope):
    """Create one disabled D21 baseline; only a later D66 snapshot can enable it."""
    from portal.account_administration import AccountAdministration, AccountCommand
    from portal.haos_owned_card_revision import first_card_authorization_revision
    from portal.peer_pairing import PairingRegistry
    from scripts.ltm2_fictional_exporter_hello import _paired_registry

    require(isinstance(path,Path) and path.is_absolute()
            and path.name == DB_NAME and path.parent.name == "portal"
            and path.parent.parent.name.startswith("ltm-haos-owned-card-")
            and type(registry) is PairingRegistry and registry.path == path
            and binding == replace(_scope_binding(scope),contract_version=V2)
            and callable(read_current_scope))
    initial_revision = first_card_authorization_revision(scope.revision)-1
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    _private(path)
    require(not os.path.lexists(path.parent/".d21-guard.json")
            and not os.path.lexists(path.parent/".d21-pending.json"))
    require(read_current_scope() == scope)
    _paired_registry(registry,binding,credential)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        require(registry._peer(db) == binding.identity()
                and db.execute("SELECT publisher_id,group_id,label FROM publishers").fetchall()
                    == [(scope.publisher_id,scope.group_id,"TEST-D21-OWNED-PUBLISHER")]
                and all(db.execute("SELECT 1 FROM "+table).fetchone() is None
                        for table in ("accounts","b12_credentials","d21_state","d21_inbox")))
        command = AccountCommand("create",scope.account_id,scope.publisher_id,0,initial_revision)

        def verify(actual,installation,epoch):
            return ((actual,installation,epoch) == (command,binding.portal_id,binding.epoch_id)
                    and read_current_scope() == scope)

        result = AccountAdministration(db,verify_desktop=verify).apply(command)
        require(not result.enabled and result.state == "pending" and result.revision == initial_revision
                and read_current_scope() == scope)
        db.commit()
    return result


def stage_owned_role_capsule(output, *, role, local_peer, scope, credential, streams, receipt_key,
                             marker_token, portal_admin_public=None):
    """Package one role's existing fictional TLS material, never the other key.

    Returns staging files only. The operator must install the closed card
    journals and provision the independent marker before enabling the app.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    from portal.beta_data_version import BetaDataVersion
    from portal.card_assignments import _pack
    from scripts.ltm2_haos_peer_bridge import CHANNEL_PROFILE, _write

    require(role in ("desktop","portal") and isinstance(output,Path) and output.is_absolute()
            and output.name == role+"-capsule" and output.parent.name.startswith("ltm-haos-owned-card-")
            and isinstance(local_peer,Path) and local_peer.is_absolute() and local_peer.name == role+"-peer"
            and uuid(credential) == credential and type(streams) is tuple and len(streams) == 2
            and streams[0] != streams[1] and all(uuid(stream) == stream for stream in streams)
            and type(receipt_key) is bytes and len(receipt_key) == 32)
    binding = replace(_scope_binding(scope),contract_version=V2)
    origin = "https://ltm-beta-cards-version.test"
    BetaDataVersion(origin,role,marker_token)  # Validate the role and token, no network request.
    _safe_ancestors(output.parent)
    _private(output.parent,directory=True)
    _safe_ancestors(local_peer)
    _private(local_peer,directory=True)
    require(not os.path.lexists(output))
    if role == "desktop":
        require(portal_admin_public is None)
    else:
        require(type(portal_admin_public) is bytes and len(portal_admin_public) == 32)
        Ed25519PublicKey.from_public_bytes(portal_admin_public)

    copied = {}
    for name in ("app.key","app.pem","ca.pem"):
        path = local_peer/name
        _private(path)
        with path.open("rb") as source:
            data = source.read(65537)
        require(0 < len(data) <= 65536)
        copied[name] = data
    certificate = x509.load_pem_x509_certificate(copied["app.pem"])
    private = serialization.load_pem_private_key(copied["app.key"],password=None)
    require(certificate.fingerprint(hashes.SHA256()).hex() == getattr(binding,role+"_pin")
            and certificate.public_key().public_bytes(
                serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
            == private.public_key().public_bytes(
                serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo))
    del private
    output.mkdir(mode=0o700)
    for name,data in copied.items():
        _write(output/name,data)
    del copied
    _write(output/"peer.json",_pack(dict(profile=CHANNEL_PROFILE,binding=vars(binding),credential=credential)))
    _write(output/"beta-data-version.json",_pack(dict(origin=origin,role=role,token=marker_token)))
    config = dict(profile="ltm-haos-owned-card-read-1",receipt_key=receipt_key.hex())
    if role == "portal":
        _write(output/"admin.pub",portal_admin_public)
        config.update(desktop_stream=streams[0],portal_stream=streams[1],fictional_ib_display=False)
    _write(output/"haos-sync.json",_pack(config))
    return output


def seal_portal_card_store(path, output, *, scope, registry, binding, credential, streams, receipt_key, capsule):
    """Make the empty witnessed D21 journal using the Portal's own staged keys."""
    import tempfile

    from portal.assignment_inbox import SyntheticInbox, _read_guard
    from portal.card_assignments import _pack
    from portal.peer_deadlines import DeadlineBook
    from portal.peer_pairing import PairingRegistry
    from portal.peer_tls import BoundPortalTLS
    from scripts.ltm2_haos_peer_bridge import _metadata, _write
    from scripts.ltm2_fictional_exporter_hello import _paired_registry
    from cryptography.hazmat.primitives import serialization

    require(isinstance(path,Path) and isinstance(output,Path) and isinstance(capsule,Path)
            and path.is_absolute() and output.is_absolute()
            and path.name == DB_NAME and path.parent.name == "portal"
            and output.parent == capsule.parent == path.parent.parent
            and output.name == "portal-journal" and capsule.name == "portal-capsule"
            and output.parent.name.startswith("ltm-haos-owned-card-")
            and type(registry) is PairingRegistry and registry.path == path
            and binding == replace(_scope_binding(scope),contract_version=V2)
            and type(streams) is tuple and len(streams) == 2 and streams[0] != streams[1]
            and all(uuid(stream) == stream for stream in streams)
            and type(receipt_key) is bytes and len(receipt_key) == 32)
    _safe_ancestors(path.parent)
    _private(path)
    _private(capsule,directory=True)
    require(not os.path.lexists(output) and not os.path.lexists(path.parent/".d21-guard.json")
            and not os.path.lexists(path.parent/".d21-pending.json")
            and _metadata(capsule,channel=True) == (binding,credential))
    config = capsule / "haos-sync.json"
    admin = capsule / "admin.pub"
    for private in (config,admin,capsule/"ca.pem",capsule/"app.pem",capsule/"app.key"):
        _private(private)
    require(config.read_bytes() == _pack(dict(profile="ltm-haos-owned-card-read-1",
        receipt_key=receipt_key.hex(),desktop_stream=streams[0],portal_stream=streams[1],fictional_ib_display=False))
        and admin.read_bytes() == registry.admin.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))
    # Confirm the disabled account and the exact credential before copying.
    _paired_registry(registry,binding,credential)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        require(db.execute("SELECT account_id,publisher_id,auth_revision,enabled FROM accounts").fetchall()
                == [(scope.account_id,scope.publisher_id,1,0)]
                and db.execute("SELECT account_id,state FROM account_authorization").fetchall()
                == [(scope.account_id,"pending")]
                and db.execute("SELECT COUNT(*) FROM b12_credentials").fetchone()[0] == 0)
    with tempfile.TemporaryDirectory(prefix="ltm-portal-b08-",dir="/tmp") as work:
        new = Path(work)/DB_NAME
        _write(new,path.read_bytes())
        copy = PairingRegistry(new,admin_public_key=registry.admin,deadlines=DeadlineBook())
        tls = BoundPortalTLS(ca_file=capsule/"ca.pem",cert_file=capsule/"app.pem",key_file=capsule/"app.key")
        inbox = SyntheticInbox(new,copy,binding,credential,*streams,witness_key=receipt_key,tls=tls)
        inbox.provision()
        mark = _read_guard(inbox.guard)
        require(mark["status"] == "committed" and mark["state"]["watermark"] == 0)
        output.mkdir(mode=0o700)
        _write(output/DB_NAME,new.read_bytes())
        _write(output/inbox.guard.name,inbox.guard.read_bytes())
    return mark


def sign_installed_card_challenge(role, challenge, code, target):
    """Sign inside the installed disposable role, after checking its existing pair."""
    import re
    from portal.haos_deployment import isolated_owned_login_image
    from portal.peer_pairing import Binding, sign_local_proof

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_login_image()
            and role in ("desktop","portal") and type(target) is Binding and target.checked().contract_version == V2
            and uuid(challenge) == challenge and type(code) is str and re.fullmatch(r"[A-Za-z0-9_-]{43}",code))
    pins = (target.desktop_pin,target.portal_pin)
    if role == "desktop":
        from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
        from distrikt.app.peer_binding import sign_pairing_proof

        actual = HAOSDesktopPeerRegistry()
        binding = actual.binding(actual.transport_credential())
        require((binding.desktop_id,binding.portal_id,binding.epoch_id) == target.identity()[:3]
                and (binding.desktop_pin,binding.portal_pin) == pins)
        path = actual.root/"app.key"
        _private(path)
        return sign_pairing_proof(key_file=path,challenge_id=challenge,code=code,
            desktop_id=target.desktop_id,portal_id=target.portal_id,epoch_id=target.epoch_id,
            desktop_pin=target.desktop_pin,portal_pin=target.portal_pin,contract_version=target.contract_version)

    from portal.haos_peer_registry import DEPLOYMENT_ROOT, HAOSPortalPeerRegistry
    from portal.access_policy import emergency_stopped

    actual = HAOSPortalPeerRegistry.from_owned_admin_key()
    with actual._transaction() as db:
        peer = actual._peer(db)
        active = actual._active(db,actual._now())
        require(peer is not None and peer[:3] == target.identity()[:3] and not emergency_stopped(db)
                and len(active) == 1 and active[0][1:3] == pins and active[0][3] is None)
    path = DEPLOYMENT_ROOT/"portal-peer"/"app.key"
    _private(path)
    return sign_local_proof(path,challenge,code,target)


def _closed_file(source, destination, limit):
    from portal.haos_pair_setup import _save

    _private(source)
    with source.open("rb") as file:
        data = file.read(limit + 1)
    require(0 < len(data) <= limit)
    _save(destination, data)


def _closed_capsule(capsule, peer, marker, *, portal):
    """Move role-local certificate material without publishing the enable file."""
    for name in ("app.key", "app.pem", "ca.pem", "peer.json") + (("admin.pub",) if portal else ()):
        _closed_file(capsule / name, peer / name, 65536)
    _closed_file(capsule / "beta-data-version.json", marker / "beta-data-version.json", 1024)
    _closed_file(capsule / "haos-sync.json", peer / ".haos-sync-pending.json", 1024)


def _card_role_layout(role):
    from portal.haos_deployment import isolated_owned_cards_image
    from portal.haos_pair_setup import _OWNED_CARD_DIRS

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
            and isolated_owned_cards_image() and role in _OWNED_CARD_DIRS)
    uid, directories = _OWNED_CARD_DIRS[role]
    require((os.getuid(), os.getgid()) == (uid, uid) and set(os.getgroups()) <= {uid})
    paths = tuple(Path(name) for name in directories)
    for path in paths:
        _safe_ancestors(path)
        _private(path, directory=True)
    return paths


def _must_be_empty(*paths):
    require(all(not any(path.iterdir()) for path in paths))


def install_owned_desktop_store(*, scope, credential, streams, receipt_key, marker_token):
    """Prepare and seal the first installed Desktop card slot as the app user."""
    import fcntl
    from tempfile import TemporaryDirectory
    from scripts.ltm2_fictional_pair_marker import _pointer

    base, marker = _card_role_layout("desktop")
    fd = os.open(base / ".provision.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        _private(base / ".provision.lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require({p.name for p in base.iterdir()} == {".provision.lock"})
        _must_be_empty(marker)
        with TemporaryDirectory(prefix="ltm-haos-owned-card-", dir=base) as folder:
            staging = Path(folder)
            workspace = staging / "workspace"
            state, card, person = prepare_desktop_card_store(workspace, scope=scope,
                                                              streams=streams, receipt_key=receipt_key)
            capsule = stage_owned_role_capsule(staging / "desktop-capsule", role="desktop",
                local_peer=_CARD_LOGIN_PEER["desktop"], scope=scope, credential=credential,
                streams=streams, receipt_key=receipt_key, marker_token=marker_token)
            peer = base / "card-peer"
            peer.mkdir(mode=0o700)
            _closed_capsule(capsule, peer, marker, portal=False)
            destination = base / "workspace"
            require(not os.path.lexists(destination))
            os.rename(workspace, destination)  # Same private volume and held one-shot lock.
            _closed_file(guard_path(workspace), guard_path(destination), 65536)
    finally:
        os.close(fd)
    return _pointer("desktop", state), card, person


def install_owned_portal_store(*, scope, streams, receipt_key, marker_token,
                               desktop_certificate, portal_certificate, sign_desktop, sign_portal,
                               read_current_scope):
    """Pair and seal the separate, disabled Portal account before enabling it."""
    import fcntl
    from tempfile import TemporaryDirectory
    from cryptography.hazmat.primitives import serialization
    from scripts.ltm2_fictional_pair_marker import _pointer

    peer, marker, journal = _card_role_layout("portal")
    fd = os.open(peer / ".provision.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        _private(peer / ".provision.lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require({p.name for p in peer.iterdir()} == {".provision.lock"})
        _must_be_empty(marker, journal)
        require(read_current_scope() == scope)
        with TemporaryDirectory(prefix="ltm-haos-owned-card-", dir="/tmp") as folder:
            staging = Path(folder)
            path = prepare_portal_card_store(staging / "portal", scope=scope)
            registry, binding, credential = pair_portal_card_store(
                path, scope=scope, desktop_certificate=desktop_certificate, portal_certificate=portal_certificate,
                sign_desktop=sign_desktop, sign_portal=sign_portal)
            initialize_owned_card_account(path, registry=registry, binding=binding,
                credential=credential, scope=scope, read_current_scope=read_current_scope)
            capsule = stage_owned_role_capsule(staging / "portal-capsule", role="portal",
                local_peer=_CARD_LOGIN_PEER["portal"], scope=scope, credential=credential,
                streams=streams, receipt_key=receipt_key, marker_token=marker_token,
                portal_admin_public=registry.admin.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))
            closed = staging / "portal-journal"
            mark = seal_portal_card_store(path, closed, scope=scope, registry=registry, binding=binding,
                                         credential=credential, streams=streams, receipt_key=receipt_key, capsule=capsule)
            require(read_current_scope() == scope)
            _closed_file(closed / DB_NAME, journal / DB_NAME, 4_194_304)
            _closed_file(closed / ".d21-guard.json", journal / ".d21-guard.json", 65536)
            _closed_capsule(capsule, peer, marker, portal=True)
    finally:
        os.close(fd)
    return _pointer("portal", mark), credential


def activate_installed_card_store(role, pair):
    """Enable one closed slot only after the independent card witness agrees."""
    import fcntl
    from portal.assignment_inbox import _read_guard
    from portal.beta_data_version import BetaDataVersion, _pointer as valid_pointer
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(pair) is dict and pair.keys() == {"desktop", "portal"}
            and all(valid_pointer(p) and p["revision"] == 1 for p in pair.values()))
    layout = _card_role_layout(role)
    lock = layout[0] / ".provision.lock"
    _private(lock)
    fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if role == "desktop":
            base, marker = layout
            peer = base / "card-peer"
            observed = read_guard(guard_path(base / "workspace"))
            require(observed["status"] == "committed" and observed["state"]["stream_sequence"] == 0)
            local = _pointer("desktop", observed["state"])
        else:
            peer, marker, journal = layout
            observed = _read_guard(journal / ".d21-guard.json")
            require(observed["status"] == "committed" and observed["state"]["watermark"] == 0)
            local = _pointer("portal", observed)
        _safe_ancestors(peer)
        _private(peer, directory=True)
        version = BetaDataVersion.from_haos_file(marker, role=role)
        require(local == pair[role] and version is not None
                and version.origin == "https://ltm-beta-cards-version.test"
                and version(dict(op="verify", pair=pair)))
        pending, active = (peer / name for name in (".haos-sync-pending.json", "haos-sync.json"))
        _private(pending)
        # No overwrite; the source is unlinked before the launcher may reopen.
        os.link(pending, active, follow_symlinks=False)
        pending.unlink()
        dir_fd = os.open(peer, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        os.close(fd)
