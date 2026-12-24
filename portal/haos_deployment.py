"""Private, durable settings contract for the first single-installation HAOS beta.

This file identifies the intended route. It does not pair credentials and is
never evidence that a peer is trusted, authenticated, or allowed to sync.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit
from uuid import UUID

from .storage import _private, _safe_ancestors

# Repo-scoped Supervisor names for the existing HAOS beta tracks. Do not
# derive them from a browser host, DNS reply, or another add-on's input.
DESKTOP_APP = "9e5a50d1_distrikt_beta"
PORTAL_APP = "a688c396_ltm_portal_fixture_preview"
BETA_ORIGIN = "https://betaportal.localterritorymanager.com"
FILE = "haos-deployment-v1.json"
FIELDS = {"schema", "installation", "role", "browser_origin", "data_version_origin"}


def _exact_https(value):
    if (type(value) is not str or len(value) > 253 or not value.isascii()
            or any(ord(char) <= 32 or ord(char) >= 127 for char in value)):
        raise ValueError("An exact HTTPS origin is required")
    parts = urlsplit(value)
    host = parts.hostname
    if not host or value != "https://" + host or "." not in host:
        raise ValueError("An exact HTTPS origin is required")
    if any(not label or len(label) > 63 or not label[0].isalnum()
           or not label[-1].isalnum() or any(not (c.isalnum() or c == "-") for c in label)
           for label in host.split(".")):
        raise ValueError("Invalid origin hostname")
    return value


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate HAOS deployment setting")
        result[key] = value
    return result


def isolated_owned_login_image():
    """Only immutable CI staging copies this exact marker into the image."""
    marker = Path(__file__).resolve().parents[1] / "ci-owned-login"
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return False
    expected = b"isolated owned login only\n"
    if not stat.S_ISREG(info.st_mode) or info.st_size != len(expected) or marker.read_bytes() != expected:
        raise ValueError("Invalid isolated owned login image")
    return True


def isolated_owned_cards_image():
    """Only the card-specific immutable CI image may stage owned card data."""
    marker = Path(__file__).resolve().parents[1] / "ci-owned-cards"
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return False
    expected = b"isolated owned cards only\n"
    if (not isolated_owned_login_image() or not stat.S_ISREG(info.st_mode)
            or info.st_size != len(expected) or marker.read_bytes() != expected):
        raise ValueError("Invalid isolated owned cards image")
    return True


def local_beta_store_identity():
    """Recognize only this process's documented Supervisor local app names."""
    from socket import gethostname

    return os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and gethostname().replace("_", "-") in (
        "local-distrikt-beta", "local-ltm-portal-fixture-preview")


def beta_app_ids():
    """Keep the fixed names of this Store. TLS pins still authenticate both peers."""
    if isolated_owned_login_image() or local_beta_store_identity():
        return "local_distrikt_beta","local_ltm_portal_fixture_preview"
    return DESKTOP_APP,PORTAL_APP


@dataclass(frozen=True)
class HAOSDeployment:
    installation: str
    role: str
    browser_origin: str
    data_version_origin: str

    def __post_init__(self):
        if (type(self.installation) is not str
                or str(UUID(self.installation)) != self.installation
                or UUID(self.installation).version != 4):
            raise ValueError("The deployment needs its own installation identity")
        if self.role not in ("desktop", "portal") or self.browser_origin != BETA_ORIGIN:
            raise ValueError("Unexpected HAOS beta role or browser address")
        if _exact_https(self.data_version_origin) == self.browser_origin:
            raise ValueError("The data-version service must use a separate HTTPS origin")

    @property
    def peer_alias(self):
        desktop,portal = beta_app_ids()
        peer = portal if self.role == "desktop" else desktop
        return peer.replace("_", "-")

    @property
    def own_alias(self):
        desktop,portal = beta_app_ids()
        own = desktop if self.role == "desktop" else portal
        return own.replace("_", "-")

    @classmethod
    def load(cls, root, *, role):
        """Read a role-owned file, with no network I/O or implicit creation."""
        if role not in ("desktop", "portal"):
            raise ValueError("Invalid HAOS role")
        root = Path(root)
        _safe_ancestors(root)
        _private(root, directory=True)
        try:
            fd = os.open(root / FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise ValueError("Unsafe HAOS deployment settings")
            raw = source.read(2049)
        if len(raw) > 2048:
            raise ValueError("Invalid HAOS deployment settings")
        data = json.loads(raw, object_pairs_hook=_unique)
        if (type(data) is not dict or data.keys() != FIELDS
                or type(data["schema"]) is not int or data["schema"] != 1 or data["role"] != role):
            raise ValueError("Unexpected HAOS deployment settings")
        return cls(**{key: data[key] for key in FIELDS - {"schema"}})

    def write_new(self, root):
        """Create only in the private operator-selected directory; never replace."""
        root = Path(root)
        _safe_ancestors(root)
        _private(root, directory=True)
        encoded = (json.dumps({"schema": 1, **vars(self)}, sort_keys=True) + "\n").encode("ascii")
        fd = os.open(root / FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as target:
            target.write(encoded)
            target.flush()
            os.fsync(target.fileno())
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def require_match(self, peer):
        if (type(peer) is not HAOSDeployment or peer.role == self.role
                or peer.installation != self.installation
                or peer.browser_origin != self.browser_origin
                or peer.data_version_origin != self.data_version_origin):
            raise ValueError("Desktop and Portal have different deployment settings")


def preparation_state(root, *, role):
    """Report only local preparation; never advertise this as pairing."""
    root = Path(root)
    if not os.path.lexists(root):
        return "not_configured"
    try:
        deployment = HAOSDeployment.load(root, role=role)
    except (OSError, ValueError, TypeError):
        return "invalid"
    return "configured" if deployment is not None else "not_configured"
