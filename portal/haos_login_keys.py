"""Portal's own persistent B62 service keys, separate from user passkeys."""
import json
import os

from . import content_profile as p
from .access_policy import require
from .content_transport import ServerKeys
from .haos_account_store import HAOSAccountStore
from .storage import _private

KEYS = "beta-service-keys.json"


def initialize_keys(store):
    """Explicit local setup; never silently replace an existing key pair."""
    require(type(store) is HAOSAccountStore)
    with store.open():
        path = store.folder / KEYS
        if os.path.lexists(path):
            raise FileExistsError(path)
        keys = ServerKeys(p.ECKey.generate_key("P-256"), p.ECKey.generate_key("P-256"))
        keys.public()
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump([k.as_dict(private=True) for k in (keys.signing, keys.encryption)], file)
            file.flush()
            os.fsync(file.fileno())
        directory = os.open(store.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def load_keys(store):
    """Read only the new slot's protected file; missing is not regeneration."""
    require(type(store) is HAOSAccountStore)
    path = store.folder / KEYS
    _private(path)
    with path.open("rb") as file:
        raw = file.read(4097)
    require(0 < len(raw) <= 4096)
    parts = p.loads(raw)
    require(type(parts) is list and len(parts) == 2)
    result = ServerKeys(*(p.ECKey.import_key(part) for part in parts))
    result.public()
    return result
