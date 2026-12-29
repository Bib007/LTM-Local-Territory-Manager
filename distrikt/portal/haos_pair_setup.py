"""Pair fresh HAOS apps after separate operator approval of both public pins."""
from contextlib import ExitStack, contextmanager
from threading import Event, Lock, Thread
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import stat
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .access_policy import require
from .beta_data_version import BetaDataVersion, _pointer, _TOKEN
from .haos_deployment import HAOSDeployment, BETA_ORIGIN, FILE, _unique, isolated_owned_login_image
from .haos_pair_cli import desktop_module, finish_desktop, pair_portal, prove_desktop
from .haos_peer_transport import _addresses, _read
from .peer_pairing import pin
from .storage import _private, _safe_ancestors

SETUP_PORT = 9246


def _version_host():
    from .beta_data_version import LOCAL_TEST_WITNESS
    from .haos_deployment import local_beta_store_identity

    return LOCAL_TEST_WITNESS if isolated_owned_login_image() or local_beta_store_identity() else "betaversion.localterritorymanager.com"
DESKTOP = Path("/data/ltm-deployment")
PORTAL = Path("/config/ltm-deployment")


def prepare_directory(root, uid):
    """Called before dropping privileges. Never adopt an existing directory."""
    require(root in (DESKTOP, PORTAL))
    _safe_ancestors(root.parent)
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        os.chown(root, uid, uid, follow_symlinks=False)


_OWNED_CARD_DIRS = {
    "desktop": (10002, ("/data/ltm-haos-owned-card-desktop", "/data/ltm2-data-version-desktop")),
    "portal": (10001, ("/config/fictional-peer", "/config/ltm2-data-version-portal",
                        "/data/ltm2-private-home/paired-fictional-beta")),
}


def _prepare_owned_card_directory(path, uid):
    _safe_ancestors(path.parent)
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        os.chown(path, uid, uid, follow_symlinks=False)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
            and (info.st_uid, info.st_gid) == (uid, uid))


def prepare_owned_card_dirs(role):
    """Prepare fixed empty destinations, never activate a card store."""
    from .haos_deployment import isolated_owned_cards_image

    if not isolated_owned_cards_image():
        return
    require(os.geteuid() == 0 and role in _OWNED_CARD_DIRS)
    uid, directories = _OWNED_CARD_DIRS[role]
    for path in directories:
        _prepare_owned_card_directory(Path(path), uid)


def prepare_card_workspace(role):
    """Prepare a separate normal-beta journal directory, never import or open a store."""
    roots = {"desktop": (DESKTOP, 10002), "portal": (PORTAL, 10001)}
    require(os.geteuid() == 0 and role in roots)
    if isolated_owned_login_image():
        return None  # The fixture has its own existing independent layout.
    root, uid = roots[role]
    # The parent was created by the pairing launcher, not a caller path.
    _safe_ancestors(root)
    info = root.lstat()
    require(stat.S_IMODE(info.st_mode) == 0o700 and (info.st_uid, info.st_gid) == (uid, uid))
    journal = root / "card-journal"
    _prepare_owned_card_directory(journal, uid)
    return journal


def _save(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _identity(root, role):
    """Create one leaf and keep its private key in this app only."""
    _safe_ancestors(root)
    _private(root, directory=True)
    folder = root / "pairing-identity"
    if not os.path.lexists(folder):
        require(not os.path.lexists(root / FILE) and not os.path.lexists(root / (role + "-peer")))
        folder.mkdir(mode=0o700)
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LTM beta " + role)])
        now = datetime.now(timezone.utc)
        usage = ExtendedKeyUsageOID.SERVER_AUTH if role == "portal" else ExtendedKeyUsageOID.CLIENT_AUTH
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .serial_number(x509.random_serial_number()).public_key(key.public_key())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
                .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), critical=False)
                .sign(key, hashes.SHA256()))
        _save(folder / "app.key", key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
        _save(folder / "app.pem", cert.public_bytes(ser.Encoding.PEM))
    _private(folder, directory=True)
    for name in ("app.pem", "app.key"):
        _private(folder / name)
    cert = x509.load_pem_x509_certificate((folder / "app.pem").read_bytes())
    return folder, cert.public_bytes(ser.Encoding.DER)


def _setup_fingerprint(root, role):
    """Read an initial public identity without creating or changing pairing."""
    try:
        _safe_ancestors(root)
        _private(root, directory=True)
        if os.path.lexists(root / FILE) or os.path.lexists(root / (role + "-peer")):
            return None
        folder = root / "pairing-identity"
        _private(folder, directory=True)
        public = folder / "app.pem"
        _private(public)
        cert = x509.load_pem_x509_certificate(public.read_bytes())
        return cert.fingerprint(hashes.SHA256()).hex()
    except (OSError, ValueError):
        return None


def desktop_setup_fingerprint():
    return _setup_fingerprint(DESKTOP, "desktop")


def portal_setup_fingerprint():
    return _setup_fingerprint(PORTAL, "portal")


DESKTOP_PAIR_DRAFT = "portal_setup_staged_pair"
_DESKTOP_WITNESS_DRAFT = "first-pairing-witness.json"
_WITNESS_TOKEN_FIELDS = frozenset({
    "version_token", "version_setup_key", "card_version_token", "directory_version_token",
})


def _witness_values(value):
    require(type(value) is dict and value.keys() == _WITNESS_TOKEN_FIELDS)
    require(all(type(token) is str and _TOKEN.fullmatch(token) for token in value.values())
            and len(set(value.values())) == len(_WITNESS_TOKEN_FIELDS))
    return dict(value)


_PORTAL_WITNESS_FIELDS = _WITNESS_TOKEN_FIELDS - {"version_setup_key"}
_PORTAL_WITNESS_RECEIPT = "portal-desktop-witness-setup.json"



def _portal_witness_values(value):
    """Only Portal's own runtime slots; never the Desktop setup authority."""
    require(type(value) is dict and value.keys() == _PORTAL_WITNESS_FIELDS)
    require(all(type(token) is str and _TOKEN.fullmatch(token) for token in value.values())
            and len(set(value.values())) == len(_PORTAL_WITNESS_FIELDS))
    return dict(value)


def _portal_first_pair_input(desktop_tokens, portal_pin, review):
    """Check that the two role inputs stay disjoint and match public review.

    The result is only for the existing mutually pinned setup transport. It
    cannot establish a trusted peer or enable a browser origin.
    """
    require(type(review) is dict and review.keys() == {"portal_pin", "tokens"})
    require(type(portal_pin) is str and pin(portal_pin) == portal_pin
            and review["portal_pin"] == portal_pin)
    local = _witness_values(desktop_tokens)
    portal = _portal_witness_values(review["tokens"])
    require(set(local.values()).isdisjoint(portal.values()))
    return portal


def _portal_bootstrap_frame(config, tokens):
    """Frame for an already authenticated first-pairing link; not a new auth mode."""
    require(type(config) is HAOSDeployment and config.role == "desktop"
            and config.data_version_origin == "https://" + _version_host())
    return {"setup_mode":"portal-witness-v1", "deployment":vars(config),
            "portal_witness":_portal_witness_values(tokens)}


def _parse_portal_bootstrap(frame, *, allow_witness=False):
    """Keep the original ceremony shape unless Portal explicitly expects new inputs."""
    require(type(frame) is dict and type(allow_witness) is bool)
    if not allow_witness:
        require(frame.keys() == {"installation", "role", "browser_origin", "data_version_origin"})
        return HAOSDeployment(**frame), None
    require(frame.keys() == {"setup_mode", "deployment", "portal_witness"}
            and frame["setup_mode"] == "portal-witness-v1" and type(frame["deployment"]) is dict
            and frame["deployment"].keys() == {"installation", "role", "browser_origin", "data_version_origin"})
    config = HAOSDeployment(**frame["deployment"])
    require(config.role == "desktop" and config.data_version_origin == "https://" + _version_host())
    return config, _portal_witness_values(frame["portal_witness"])


def _portal_witness_receipt(root, config):
    """Record only installed identity; the approved input values stay in role slots."""
    require(config.role == "portal" and config.data_version_origin == "https://" + _version_host())
    record = {"schema":1,"installation":config.installation}
    _save(root / _PORTAL_WITNESS_RECEIPT,json.dumps(record,separators=(",",":")).encode("ascii"))


def _portal_received_witness(options):
    """Read the durable first-setup receipt without opening a browser origin."""
    from .haos_invite_mail import _open_private

    target = PORTAL / _PORTAL_WITNESS_RECEIPT
    if not os.path.lexists(target) or isolated_owned_login_image():
        return False
    _safe_ancestors(PORTAL)
    _private(PORTAL,directory=True)
    require(options.get("congregation_peer_transport") is True
            and options.get("private_device_login") is not True)
    config = HAOSDeployment.load(PORTAL,role="portal")
    require(config is not None and config.data_version_origin == "https://" + _version_host())
    with os.fdopen(_open_private(target),"rb") as stream:
        raw = stream.read(257)
    require(0 < len(raw) <= 256)
    value = json.loads(raw,object_pairs_hook=_unique)
    require(type(value) is dict and type(value.get("schema")) is int
            and value == {"schema":1,"installation":config.installation})
    return True


def _portal_first_pair_eligible(options):
    """Only a blank, private Portal that explicitly opted into first transfer."""
    return (not isolated_owned_login_image()
            and options.get("congregation_peer_transport") is True
            and options.get("accept_desktop_witness_setup") is True
            and options.get("private_device_login") is not True
            and options.get("public_beta_login") is not True
            and options.get("paired_local_origin") is not True
            and not options.get("version_origin")
            and not any(options.get(key) for key in _WITNESS_TOKEN_FIELDS))


def _can_stage_witness(options):
    return (options.get("congregation_peer_transport") is True
            and not options.get("peer_fingerprint")
            and options.get("version_origin", "") in ("", "https://" + _version_host())
            and not any(options.get(key) for key in _WITNESS_TOKEN_FIELDS))


def can_stage_desktop_witness(options):
    return not isolated_owned_login_image() and _can_stage_witness(options)


def desktop_witness_ready(options):
    try:
        return load_desktop_witness(options) is not options
    except (OSError, ValueError):
        return False


def stage_desktop_witness(options, request):
    """Stage reviewed first-pairing inputs outside the editable Desktop profile.

    Only the local authenticated administrator adapter may call this boundary.
    No token appears in its result, and staging never contacts a service.
    Existing Supervisor setup, including a partially existing one, takes precedence.
    """
    from .storage import _slot_lock

    require(not isolated_owned_login_image() and _can_stage_witness(options))
    fields = _WITNESS_TOKEN_FIELDS | {"confirmed"}
    require(type(request) is dict and request.keys() in (fields,fields | {"portal_review"})
            and request["confirmed"] is True)
    tokens = _witness_values({key: request[key] for key in _WITNESS_TOKEN_FIELDS})
    portal_review = request.get("portal_review")
    if "portal_review" in request:
        require(type(portal_review) is dict)
        portal_pin = portal_review.get("portal_pin")
        portal_review = {"portal_pin":portal_pin,
                         "tokens":_portal_first_pair_input(tokens,portal_pin,portal_review)}
    _safe_ancestors(DESKTOP)
    _private(DESKTOP, directory=True)
    with _slot_lock(DESKTOP):
        own = desktop_setup_fingerprint()
        require(type(own) is str and pin(own) == own)
        expiry = int(time.time()) + 3600
        data = {"desktop_pin":own,"version_origin":"https://" + _version_host(),
                "expires_at":expiry,"tokens":tokens}
        if portal_review is not None:
            require(portal_review["portal_pin"] != own)
            data["portal_review"] = portal_review
        _save(DESKTOP / _DESKTOP_WITNESS_DRAFT,
              json.dumps(data,sort_keys=True,separators=(",",":")).encode("ascii"))
    return {"state":"staged"}


def _read_desktop_witness(options):
    """Read one bounded snapshot of the private draft for this local identity."""
    from .haos_invite_mail import _open_private
    from .storage import _slot_lock

    if not can_stage_desktop_witness(options):
        return None
    target = DESKTOP / _DESKTOP_WITNESS_DRAFT
    if not os.path.lexists(target):
        return None
    _safe_ancestors(DESKTOP)
    _private(DESKTOP, directory=True)
    with _slot_lock(DESKTOP):
        own = desktop_setup_fingerprint()
        if own is None:
            return None
        try:
            fd = _open_private(target)
        except FileNotFoundError:
            return None
        with os.fdopen(fd,"rb") as stream:
            raw = stream.read(1025)
        require(0 < len(raw) <= 1024)
        value = json.loads(raw,object_pairs_hook=_unique)
        fields = {"desktop_pin", "version_origin", "expires_at", "tokens"}
        require(type(value) is dict and value.keys() in (fields,fields | {"portal_review"}))
        now = int(time.time())
        if (value["desktop_pin"] != own or value["version_origin"] != "https://" + _version_host()
                or type(value["expires_at"]) is not int or not now < value["expires_at"] <= now + 3600):
            return None
        value["tokens"] = _witness_values(value["tokens"])
        if "portal_review" in value:
            review = value["portal_review"]
            require(type(review) is dict and review.get("portal_pin") != own)
            _portal_first_pair_input(value["tokens"],review.get("portal_pin"),review)
        return value


def load_desktop_witness(options):
    """Merge only Desktop-owned inputs into the same, unpaired bootstrap."""
    value = _read_desktop_witness(options)
    return (dict(options,version_origin=value["version_origin"],**value["tokens"])
            if value is not None else options)


def _remove_desktop_witness_draft():
    """Remove only the private staging file; caller holds the role lock."""
    from .haos_invite_mail import _open_private

    target = DESKTOP / _DESKTOP_WITNESS_DRAFT
    try:
        fd = _open_private(target)
    except FileNotFoundError:
        return
    try:
        info = os.fstat(fd)
        selected = target.lstat()
        require((info.st_dev, info.st_ino) == (selected.st_dev, selected.st_ino)
                and stat.S_IMODE(info.st_mode) == 0o600)
        target.unlink()
    finally:
        os.close(fd)
    fd = os.open(DESKTOP, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def discard_desktop_witness(options, request):
    """Allow a new review after expiry without ever returning a credential."""
    from .storage import _slot_lock

    require(not isolated_owned_login_image() and _can_stage_witness(options)
            and type(request) is dict and request.keys() == {"confirmed"}
            and request["confirmed"] is True)
    _safe_ancestors(DESKTOP)
    _private(DESKTOP, directory=True)
    with _slot_lock(DESKTOP):
        require(desktop_setup_fingerprint() is not None)
        _remove_desktop_witness_draft()
    return {"state":"not_staged"}


def retire_desktop_witness(options):
    """On successful paired startup, retire the first-pairing-only input."""
    from .storage import _slot_lock

    if (isolated_owned_login_image() or not _can_stage_witness(options)
            or not os.path.lexists(DESKTOP / _DESKTOP_WITNESS_DRAFT)):
        return
    _safe_ancestors(DESKTOP)
    _private(DESKTOP, directory=True)
    with _slot_lock(DESKTOP):
        current = HAOSDeployment.load(DESKTOP, role="desktop")
        require(current is not None and current.data_version_origin == "https://" + _version_host())
        _remove_desktop_witness_draft()


def can_stage_desktop_pairing(options):
    """Reuse the approved witness credentials; never replace a legacy peer pin."""
    token = options.get("version_token")
    return (options.get("congregation_peer_transport") is True
            and not options.get("peer_fingerprint")
            and options.get("version_origin", "") in ("", "https://" + _version_host())
            and type(token) is str and _TOKEN.fullmatch(token) is not None)


def desktop_pairing_draft(options, request):
    """Validate an explicit first-pairing review without making network calls."""
    require(can_stage_desktop_pairing(options))
    own = desktop_setup_fingerprint()
    require(own is not None and type(request) is dict
            and set(request) == {"portal_pin", "confirmed"} and request["confirmed"] is True)
    peer = pin(request["portal_pin"])
    require(peer != own)
    return {"desktop_pin": own, "portal_pin": peer, "version_origin": "https://" + _version_host()}


def save_desktop_pairing_draft(store, options, request):
    """Persist only public, bind-to-installation setup metadata after review."""
    with store.lock, store.transaction():
        config = dict(store.require("settings", "config"))
        require(config.get("portal_opt_in") is True)
        config[DESKTOP_PAIR_DRAFT] = desktop_pairing_draft(options, request)
        store.put("settings", config)
    return {"state": "staged"}


def load_desktop_pairing_draft(options, config):
    """Apply the local review only on a later startup of the exact Desktop identity."""
    saved = config.get(DESKTOP_PAIR_DRAFT)
    if (config.get("portal_opt_in") is not True or not can_stage_desktop_pairing(options)
            or type(saved) is not dict
            or set(saved) != {"desktop_pin", "portal_pin", "version_origin"}):
        return options
    try:
        current = desktop_pairing_draft(options, {"portal_pin": saved["portal_pin"], "confirmed": True})
        require(current == saved)
    except (ValueError, PermissionError):
        return options
    return dict(options, peer_fingerprint=current["portal_pin"], version_origin=current["version_origin"])


def save_desktop_first_peer_review(store, options, request):
    stage = _read_desktop_witness(options)
    if stage is None:
        return save_desktop_pairing_draft(store,options,request)
    local = dict(options,version_origin=stage["version_origin"],**stage["tokens"])
    review = stage.get("portal_review")
    if review is not None:
        candidate = desktop_pairing_draft(local,request)
        _portal_first_pair_input(stage["tokens"],candidate["portal_pin"],review)
    return save_desktop_pairing_draft(store,local,request)


def desktop_startup_pairing_options(options, config):
    """Use private reviewed inputs only on an opted-in normal Desktop start."""
    if config.get("portal_opt_in") is not True:
        return options
    return load_desktop_pairing_draft(load_desktop_witness(options), config)


def desktop_startup_pairing_input(options, config):
    """Return Portal's sealed-scope input only for the separately reviewed pin."""
    if config.get("portal_opt_in") is not True:
        return options,None
    stage = _read_desktop_witness(options)
    if stage is None:
        return load_desktop_pairing_draft(options,config),None
    local = dict(options,version_origin=stage["version_origin"],**stage["tokens"])
    checked = load_desktop_pairing_draft(local,config)
    review = stage.get("portal_review")
    if review is None or checked is local:
        return checked,None
    _portal_first_pair_input(stage["tokens"],checked.get("peer_fingerprint"),review)
    return checked,review


def _send(sock, data):
    require(0 < len(data) <= 4096)
    sock.sendall(len(data).to_bytes(2, "big") + data)


def _receive(sock, deadline):
    size = int.from_bytes(_read(sock, 2, deadline), "big")
    require(0 < size <= 4096)
    return bytes(_read(sock, size, deadline))


def _install_marker(root, config, token):
    if not token:
        return
    marker = BetaDataVersion(config.data_version_origin, config.role, token)
    existing = BetaDataVersion.from_haos_file(root, role=config.role)
    if existing is None:
        _save(root / "beta-data-version.json", json.dumps({
            "role":config.role, "origin":marker.origin, "token":token}).encode())
    else:
        require(existing == marker)


def _install_card_marker(root, config, token):
    """Prepare a separate card credential; never provision or reuse login's."""
    require(not isolated_owned_login_image() and config.data_version_origin == "https://" + _version_host())
    account = BetaDataVersion.from_haos_file(root, role=config.role)
    require(account is not None and account.origin == config.data_version_origin)
    marker = BetaDataVersion(config.data_version_origin, config.role, token, channel="cards")
    require(marker._token != account._token)
    existing = BetaDataVersion.from_haos_file(root, role=config.role, channel="cards")
    if existing is None:
        _save(root / "beta-card-data-version.json", json.dumps({
            "role": config.role, "origin": marker.origin, "token": token,
        }).encode())
    else:
        require(existing == marker)


def _prepare_card_marker_option(root, config, options):
    token = options.get("card_version_token")
    if not token:
        return
    try:
        # A bad card setting does not take down the independent login route.
        _install_card_marker(root, config, token)
    except (OSError, ValueError, TypeError):
        print("Kortversion er ikke klargjort: kontrollér den separate beta-nøgle.", flush=True)
    else:
        print("Kortversionens lokale nøgle er klargjort. Kortlagerets versioner skal stadig verificeres.", flush=True)


def _install_directory_marker(root, config, token):
    require(not isolated_owned_login_image() and config.data_version_origin == "https://" + _version_host())
    account = BetaDataVersion.from_haos_file(root, role=config.role)
    cards = BetaDataVersion.from_haos_file(root, role=config.role, channel="cards")
    directory = BetaDataVersion(config.data_version_origin, config.role, token, channel="directory")
    require(account is not None and cards is not None
            and account.origin == cards.origin == directory.origin
            and len({account._token,cards._token,directory._token}) == 3)
    existing = BetaDataVersion.from_haos_file(root, role=config.role, channel="directory")
    if existing is None:
        _save(root / "beta-directory-data-version.json", json.dumps({
            "role":config.role, "origin":directory.origin, "token":token,
        }).encode())
    else:
        require(existing == directory)


def _prepare_directory_marker_option(root, config, options):
    """Store one separate directory credential, without provisioning or enabling a route."""
    token = options.get("directory_version_token")
    if not token:
        return
    try:
        _install_directory_marker(root, config, token)
    except (OSError, ValueError, TypeError):
        print("Gruppeversion er ikke klargjort: kontrollér den separate beta-nøgle.", flush=True)
    else:
        print("Gruppeversionens lokale nøgle er klargjort; ingen gruppefunktion er aktiveret.", flush=True)


def _provision_once(config, setup_key, desktop, portal):
    """First pairing only. No overwrite, recovery, release or retry."""
    from http.client import HTTPSConnection
    require(config.role == "desktop" and config.data_version_origin == "https://" + _version_host()
            and _TOKEN.fullmatch(setup_key) and all(_pointer(p) and p["revision"] == 1 for p in (desktop, portal)))
    from .beta_data_version import marker_tls
    connection = HTTPSConnection(_version_host(), timeout=5,
                                 context=marker_tls(DESKTOP,_version_host()))
    try:
        body = json.dumps({"op":"provision", "pair":{"desktop":desktop, "portal":portal}},
                          separators=(",", ":")).encode()
        connection.request("POST", "/v1/marker", body=body, headers={
            "Content-Type":"application/json", "Authorization":"Bearer " + setup_key})
        with connection.getresponse() as result:
            require(result.status == 201 and result.getheader("Content-Type") == "application/json"
                    and json.loads(result.read(129)) == {"state":"provisioned"})
    finally:
        connection.close()


def _connect(raw, role, folder, own, expected, version, *, token=None, setup_key=None,
             portal_witness=None, accept_portal_witness=False):
    # Only public certificates precede TLS. Trust is the exact SHA-256 pin
    # entered locally in Supervisor, never a value learned from this link.
    server = role == "portal"
    raw.settimeout(5)
    _send(raw, own)
    peer = _receive(raw, time.monotonic() + 5)
    require(sha256(peer).hexdigest() == pin(expected) and peer != own)
    trust = x509.load_der_x509_certificate(peer).public_bytes(ser.Encoding.PEM)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=trust.decode("ascii"))
    ctx.load_cert_chain(folder / "app.pem", folder / "app.key", password=lambda:"")
    with ctx.wrap_socket(raw, server_side=server, server_hostname=None if server else "127.0.0.1") as link:
        require(link.getpeercert(binary_form=True) == peer)
        link.settimeout(10)
        _ceremony(link, role, folder, trust, sha256(own).hexdigest(), expected, version, token, setup_key,
                  portal_witness=portal_witness, accept_portal_witness=accept_portal_witness)


def _ceremony(link, role, folder, trust, local_pin, peer_pin, version, token, setup_key,
              *, portal_witness=None, accept_portal_witness=False):
    root = folder.parent
    server = role == "portal"
    pins = dict(desktop_pin=peer_pin if server else local_pin, portal_pin=local_pin if server else peer_pin)

    def send(frame):
        _send(link, json.dumps(frame, separators=(",", ":")).encode())

    def read():
        return json.loads(_receive(link, time.monotonic()+10), object_pairs_hook=_unique)

    received = None
    if server:
        require(portal_witness is None and (not accept_portal_witness or not token and not setup_key))
        remote, received = _parse_portal_bootstrap(read(), allow_witness=accept_portal_witness)
        config = HAOSDeployment(remote.installation, role, BETA_ORIGIN, version)
        config.require_match(remote)
        if received is not None:
            token = received["version_token"]
        send(vars(config))
    else:
        require(not accept_portal_witness and (portal_witness is None or token and setup_key))
        config = HAOSDeployment(str(uuid4()), role, BETA_ORIGIN, version)
        send(vars(config) if portal_witness is None else _portal_bootstrap_frame(config,portal_witness))
        config.require_match(HAOSDeployment(**read()))
    config.write_new(root)
    _install_marker(root, config, token)
    if received is not None:
        # Only the role-owned backend has this frame; it is never sent back.
        _install_card_marker(root, config, received["card_version_token"])
        _install_directory_marker(root, config, received["directory_version_token"])
    dest = root / (role + "-peer")
    if server:
        dest.mkdir(mode=0o700)
    else:
        desktop_module("haos_peer_registry").HAOSDesktopPeerRegistry.initialize_local_admin()
    for name in ("app.pem", "app.key"):
        _save(dest / name, (folder / name).read_bytes())
    _save(dest / "ca.pem", trust)
    if server:
        from .haos_account_store import HAOSAccountStore
        from .haos_login_keys import prepare_first_login
        from .haos_peer_registry import HAOSPortalPeerRegistry
        from .haos_setup import initialize_peer
        key = ed25519.Ed25519PrivateKey.generate()
        _save(dest / "admin.pub", key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
        # Keep the independent administrator key in the private app slot.
        operator = dest / "operator.pem"
        _save(operator, key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
        registry = HAOSPortalPeerRegistry.from_owned_admin_key()
        initialize_peer(registry, operator)

        def exchange(packet, deadline):
            send(packet)
            return read()

        receipt = pair_portal(registry=registry, approval_key=key, desktop_certificate=dest / "ca.pem",
                              exchange=exchange, **pins)
        from .haos_account_version import portal_account_pointer
        accounts = HAOSAccountStore(registry)
        prepare_first_login(accounts)
        send(receipt)
        require(read() == {"stored":receipt["credential"]})
        if received is not None:
            _portal_witness_receipt(root,config)
        send({"configured":bool(token), "portal":portal_account_pointer(accounts).request_value()})
    else:
        challenge = read()
        send(prove_desktop(challenge, **pins))
        receipt = read()
        require(receipt["binding"] == challenge["binding"])
        finish_desktop(receipt, port=19443, **pins)
        journal = desktop_module("haos_publisher_approvals").DesktopPublisherApprovals(root)
        journal.initialize()
        send({"stored":receipt["credential"]})
        remote = read()
        require(remote.keys() == {"configured", "portal"} and _pointer(remote["portal"]))
        if setup_key:
            require(token and remote["configured"] is True)
            _provision_once(config, setup_key, journal.pointer().request_value(), remote["portal"])
            print("Første dataversion er gemt. Fjern version_setup_key fra HAOS-indstillingerne.", flush=True)


def pair_from_options(role, options, *, listening=lambda: None, reviewed_portal_witness=None):
    require(role in ("desktop", "portal") and options.get("congregation_peer_transport") is True)
    root = DESKTOP if role == "desktop" else PORTAL
    version = options.get("version_origin", "")
    peer = options.get("peer_fingerprint", "")
    token, setup_key = options.get("version_token"), options.get("version_setup_key")
    existing = os.path.lexists(root / FILE)
    current = HAOSDeployment.load(root, role=role) if existing else None
    if existing:
        require(reviewed_portal_witness is None and current is not None
                and (not version or current.data_version_origin == version))
    if existing and setup_key and role == "desktop":
        # A first-pairing setup key must not affect a restart once the normal
        # Desktop credential has already been installed. Do not ignore it on
        # an incomplete store or accept replacement credentials.
        marker = BetaDataVersion.from_haos_file(root, role=role)
        if marker is not None and marker.origin == current.data_version_origin:
            setup_key = None
    if existing and version == "" and token and not setup_key:
        # Legacy upgrades may retain the account credential while removing the
        # duplicated host. Only accept an exact already-installed role slot:
        # never create or change a credential from an address inferred here.
        marker = BetaDataVersion.from_haos_file(root, role=role)
        require(marker is not None and marker.origin == current.data_version_origin
                and marker == BetaDataVersion(current.data_version_origin, role, token))
        version = current.data_version_origin
    if token or setup_key:
        require(version == "https://" + _version_host()
                and type(token) is str and _TOKEN.fullmatch(token))
        if setup_key:
            require(role == "desktop" and type(setup_key) is str and _TOKEN.fullmatch(setup_key)
                    and setup_key != token)
    if existing:
        if peer:
            trusted = root / (role + "-peer") / "ca.pem"
            _private(trusted)
            require(x509.load_pem_x509_certificate(trusted.read_bytes()).fingerprint(
                hashes.SHA256()).hex() == pin(peer))
        _install_marker(root, current, token)
        _prepare_card_marker_option(root, current, options)
        _prepare_directory_marker_option(root, current, options)
        return "existing"
    accept_portal_witness = role == "portal" and _portal_first_pair_eligible(options)
    if accept_portal_witness:
        version = "https://" + _version_host()
    portal_witness = None
    if reviewed_portal_witness is not None:
        require(role == "desktop" and not isolated_owned_login_image()
                and version == "https://" + _version_host())
        desktop_tokens = {key:options.get(key) for key in _WITNESS_TOKEN_FIELDS}
        portal_witness = _portal_first_pair_input(desktop_tokens,peer,reviewed_portal_witness)
    folder, own = _identity(root, role)
    print("LTM " + role + " · offentligt fingeraftryk: " + sha256(own).hexdigest(), flush=True)
    if not version or not peer:
        print("Angiv den anden apps fingeraftryk og den separate versionstjenestes HTTPS-adresse. "
              "Genstart Portal først og derefter Desktop.", flush=True)
        return "setup"
    pin(peer)
    HAOSDeployment(str(uuid4()), role, BETA_ORIGIN, version)
    desktop, portal = _addresses()
    with socket.socket() as sock:
        sock.settimeout(5)
        if role == "portal":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((portal, SETUP_PORT))
            sock.listen(1)
            sock.settimeout(90)
            listening()
            raw, address = sock.accept()
            with raw:
                require(address[0] == desktop)
                _connect(raw, role, folder, own, peer, version, token=token,
                         accept_portal_witness=accept_portal_witness)
        else:
            sock.bind((desktop, 0))
            sock.connect((portal, SETUP_PORT))
            _connect(sock, role, folder, own, peer, version, token=token, setup_key=setup_key,
                     portal_witness=portal_witness)
    if options.get("card_version_token") or options.get("directory_version_token"):
        config = HAOSDeployment.load(root, role=role)
        require(config is not None)
        _prepare_card_marker_option(root, config, options)
        _prepare_directory_marker_option(root, config, options)
    return "paired"

def _managed_local_after_pair(options):
    """Restore only a reviewed private listener capability on the matching paired Portal."""
    if (os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1" or isolated_owned_login_image()
            or options.get("congregation_peer_transport") is not True
            or options.get("private_device_login") is True or options.get("public_beta_login") is True):
        return False
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .haos_origin_policy import PortalOriginPolicy

    installation, epoch = HAOSPortalPeerRegistry.from_owned_admin_key().installation_identity()
    slot = PORTAL / "origin-policy"
    identity = {"installation":installation,"epoch":epoch}
    policy = PortalOriginPolicy(slot, **identity, eligible=frozenset({"off","local"}), initial="off")
    if not policy.desktop_owns_local():
        return False
    if "paired_local_origin" in options and options["paired_local_origin"] is not True:
        # Explicit old operator-off wins and cancels adoption, even if the
        # current desired mode is already off. Removing the option later
        # must not silently restore that revoked capability.
        PortalOriginPolicy(slot, **identity, eligible=frozenset({"off"}), initial="off").status()
        return False
    # A leftover legacy "on" must not override a reviewed Desktop mode.
    return True


class FirstPortalReview:
    """One Ingress approval for a blank Portal. Never store or infer a peer pin."""
    def __init__(self, local, tunnel=None):
        self.tunnel = tunnel
        self.approved_tunnel = None
        self.local = local
        self.lock = Lock()
        self.ready = Event()
        self.deadline = 0
        self.nonce = None
        self.peer = None

    def challenge(self, local):
        with self.lock:
            if self.ready.is_set() or local != self.local:
                return None
            if time.monotonic() >= self.deadline:
                self.nonce = secrets.token_hex(32)
                self.deadline = time.monotonic() + 300
            return self.nonce

    def approve(self, nonce, peer, *, tunnel=None):
        with self.lock:
            if (self.ready.is_set() or time.monotonic() >= self.deadline
                    or not self.nonce or not nonce.isascii() or not secrets.compare_digest(nonce, self.nonce)
                    or len(peer) != 64 or any(c not in "0123456789abcdef" for c in peer)
                    or peer == self.local or portal_setup_fingerprint() != self.local):
                return False
            if tunnel is not None and (not self.tunnel or self.tunnel != tunnel):
                return False
            self.approved_tunnel = tunnel
            self.peer = peer
            self.ready.set()
            return True


def _blank_portal_review(options):
    if (options.get("congregation_peer_transport") is not True or isolated_owned_login_image()
            or set(options) - {"congregation_peer_transport", "fictional_catalog_followup",
                               "private_device_login", "public_beta_login"}
            or options.get("private_device_login", False) is not False
            or options.get("public_beta_login", False) is not False
            or os.path.lexists(PORTAL / _PORTAL_WITNESS_RECEIPT)):
        return None
    local = portal_setup_fingerprint()
    if not local:
        return None
    tunnel = None
    if "public_beta_login" not in options:
        from .container.haos_public_beta_tunnel import provisioned_beta_tunnel
        tunnel = provisioned_beta_tunnel()
    return FirstPortalReview(local, tunnel)


def _reviewed_connector(installation, epoch, *, approval=None):
    """Bind the operator's separate opt-in to this pairing and provisioned connector."""
    from .container.haos_public_beta_tunnel import provisioned_beta_tunnel
    from .haos_invite_mail import _open_private

    path = PORTAL / "reviewed-beta-connector.json"
    try:
        tunnel = provisioned_beta_tunnel()
        if not tunnel:
            return None
        record = {"installation": installation, "epoch": epoch, "tunnel": tunnel}
        if approval is not None:
            if approval != tunnel:
                return None
            _save(path, json.dumps(record).encode("ascii"))
        with os.fdopen(_open_private(path), "rb") as stream:
            raw = stream.read(513)
        if len(raw) <= 512 and json.loads(raw, object_pairs_hook=_unique) == record:
            return tunnel
    except (OSError, ValueError, TypeError):
        pass
    return None


@contextmanager
def serve_portal_pairing(options,state,*,open_owned_accounts=None,open_owned_origin=None,review_only=False):
    """Start the paired listener after pairing; keep Ingress responsive.

    Only the installed application composition can provide the account
    runtime. A Supervisor option cannot activate enrollment. If a
    configured runtime fails to start, do not report the listener as ready.
    """
    from subprocess import SubprocessError
    from .haos_peer_transport import portal_transport_service

    require(open_owned_accounts is None or callable(open_owned_accounts))
    require(open_owned_origin is None or (callable(open_owned_accounts) and callable(open_owned_origin)))
    stopped = Event()

    state.first_review = None

    def work():
        active_options = options
        approved_tunnel = None
        received_witness = False
        paired = False
        try:
            def waiting():
                state.pair_help = "Portal venter i 90 sekunder. Start Desktop med Portalens fingeraftryk nu."

            if review_only:
                # The default package restores only an already reviewed setup.
                require(open_owned_accounts is None and not isolated_owned_login_image()
                        and options.get("private_device_login") is False
                        and set(options) <= {"private_device_login", "fictional_catalog_followup"})
                if os.path.lexists(PORTAL / FILE):
                    active_options = dict(options, congregation_peer_transport=True)
                    require(_portal_received_witness(active_options) or _managed_local_after_pair(active_options))
                    result = pair_from_options("portal", active_options, listening=waiting)
                    require(result == "existing")
                else:
                    require(not os.path.lexists(PORTAL / _PORTAL_WITNESS_RECEIPT))
                    _identity(PORTAL, "portal")
                    result = "setup"
            else:
                result = pair_from_options("portal", options, listening=waiting)
            if result == "setup" and open_owned_accounts is None:
                review = _blank_portal_review(dict(options, congregation_peer_transport=True) if review_only else options)
                if review is not None:
                    state.first_review = review
                    try:
                        while not review.ready.wait(0.5):
                            if stopped.is_set():
                                return
                        if stopped.is_set() or portal_setup_fingerprint() != review.local:
                            return
                        active_options = dict(options, congregation_peer_transport=True, peer_fingerprint=review.peer,
                                              accept_desktop_witness_setup=True)
                        require(_portal_first_pair_eligible(active_options))
                        result = pair_from_options("portal", active_options, listening=waiting)
                        require(result == "paired")
                        approved_tunnel = review.approved_tunnel
                    finally:
                        state.first_review = None
            if result == "setup":
                state.pair_help = ("Se Portalens offentlige fingeraftryk i appens log i Home Assistant. "
                                   "Indtast Desktopens fingeraftryk og den separate versionsadresse i Portal.")
                return
            paired = True
            accounts_factory, origin_factory = open_owned_accounts, open_owned_origin
            managed_local = False
            if accounts_factory is not None and options.get("paired_local_origin") is True and not stopped.is_set():
                from .container.haos_public_beta_tunnel import serve_local_congregation_origin
                if origin_factory is serve_local_congregation_origin:
                    managed_local = _managed_local_after_pair(active_options)
            if accounts_factory is None and not stopped.is_set():
                received_witness = _portal_received_witness(active_options)
                require(not _portal_first_pair_eligible(active_options) or received_witness)
                managed_local = _managed_local_after_pair(active_options)
                if received_witness or managed_local:
                    from .haos_invitation_handoff import open_paired_group_mail_login

                    accounts_factory = open_paired_group_mail_login
                    if managed_local or (received_witness and options.get("paired_local_origin") is not False):
                        from .container.haos_public_beta_tunnel import serve_local_congregation_origin

                        # First import permits a later, separately approved local
                        # browser mode, but never opens it by itself.
                        managed_local = True
                        origin_factory = serve_local_congregation_origin
            with ExitStack() as lifetime:
                if stopped.is_set():
                    return
                runtime = None
                if accounts_factory is None:
                    lifetime.enter_context(portal_transport_service())
                else:
                    from .haos_account_runtime import serve_owned_peer_transport

                    runtime = lifetime.enter_context(accounts_factory())
                    if stopped.is_set():
                        return
                    controller = None
                    if origin_factory is not None and not isolated_owned_login_image():
                        from .haos_peer_registry import HAOSPortalPeerRegistry
                        from .haos_origin_policy import PortalOriginController, PortalOriginPolicy
                        from .container.haos_public_beta_tunnel import (serve_congregation_beta,
                                                                        serve_local_congregation_origin)
                        if origin_factory in (serve_congregation_beta,serve_local_congregation_origin):
                            initial = "public" if origin_factory is serve_congregation_beta else "local"
                            launchers = {"local":lambda:serve_local_congregation_origin(runtime,manage=True)}
                            if initial == "public":
                                launchers["public"] = lambda:serve_congregation_beta(runtime,manage=True)
                            owner = HAOSPortalPeerRegistry.from_owned_admin_key()
                            installation, epoch = owner.installation_identity()
                            if (managed_local and received_witness and "public_beta_login" not in options
                                    and "paired_local_origin" not in options):
                                reviewed = _reviewed_connector(installation, epoch, approval=approved_tunnel)
                                if reviewed:
                                    launchers["public"] = lambda:serve_congregation_beta(
                                        runtime, manage=True, reviewed_tunnel=reviewed)
                            policy = PortalOriginPolicy(PORTAL / "origin-policy",installation=installation,epoch=epoch,
                                eligible=frozenset({"off",*launchers}),initial="off" if managed_local else initial)
                            controller = PortalOriginController(policy,launchers)
                    if controller is not None:
                        lifetime.enter_context(serve_owned_peer_transport(runtime,
                            origin_policy_control=controller.request))
                        lifetime.enter_context(controller.run())
                    else:
                        lifetime.enter_context(serve_owned_peer_transport(runtime))
                        if origin_factory is not None:
                            lifetime.enter_context(origin_factory(runtime))
                state.peer_listener_started = True
                state.pair_help = None
                # A missing card slot or witness must not stop the established
                # account listener or the guarded Portal login.
                if not isolated_owned_login_image():
                    from sqlite3 import Error as SQLiteError
                    from .haos_card_startup import serve_portal_card_startup

                    try:
                        from .haos_offer_publish_config import (catalog_followup_requested,
                                                                     congregation_card_rehearsal_requested)

                        followup = catalog_followup_requested(options,paired_fictional=(
                            os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE")=="1" and runtime is not None))
                        state.card_startup = lifetime.enter_context(serve_portal_card_startup(
                            runtime=runtime,catalog_followup_opt_in=followup,
                            congregation_card_rehearsal=congregation_card_rehearsal_requested(
                                options,paired_fictional=runtime is not None),
                            catalog_v3_rehearsal=(followup and
                                os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1" and
                                os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1")))
                    except (ValueError, OSError, TypeError, RuntimeError, SQLiteError):
                        state.card_startup = "unverified"
                    card_status_message = {
                        "listening": "Portalens interne kortmodtager lytter. Kortlisterne er ikke testet.",
                        "not_configured": "Portalens interne kortmodtager er ikke konfigureret. Login kan stadig virke.",
                        "unverified": "Portalens interne kortmodtager kunne ikke startes. Login kan stadig virke.",
                    }.get(state.card_startup)
                    if card_status_message:
                        print(card_status_message, flush=True)
                stopped.wait()
        except (ValueError, OSError, TypeError, RuntimeError, SubprocessError):
            if paired and open_owned_accounts is not None:
                state.pair_help = ("Parringen er gemt, men Portalens login eller invitationsmodtager kunne ikke starte. "
                                   "Ingen invitationer er åbnet.")
            else:
                state.pair_help = ("Parring ikke bekræftet. Kontrollér begge fingeraftryk, versionsadressen "
                                   "og appenes status. En eksisterende parring skal bevares.")
            print(state.pair_help, flush=True)
        finally:
            state.peer_listener_started = False

    thread = Thread(target=work, daemon=True, name="haos-portal-pair")
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join(timeout=1)
