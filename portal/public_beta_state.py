"""Private state for the explicitly fictional public Beta only."""
from contextlib import closing, contextmanager
import json
import os
import sqlite3

from . import content_profile as p
from .content_transport import ServerKeys
from .fixtures import generate
from .storage import (DB_NAME, LOCK_NAME, _check_files, _create_file,
                      _existing_header, _migrate, _private, _private_directory,
                      _slot_lock, initialize_fresh)

STATE_NAME = "fictional-login-v1"
KEYS_NAME = "server-keys.json"


@contextmanager
def public_beta_state(config, *, existing_only=False):
    """Use a single owned slot, with no fall back to a newly generated login."""
    _private(config, directory=True)
    folder = config / STATE_NAME
    if existing_only:
        _private(folder, directory=True)
    else:
        _private_directory(folder)
    with _slot_lock(folder):
        path, key_file = folder / DB_NAME, folder / KEYS_NAME
        if {p.name for p in folder.iterdir()} - {DB_NAME, LOCK_NAME, KEYS_NAME}:
            raise ValueError("Unrecognized beta state; no reset was attempted")
        fresh = not os.path.lexists(path) and not os.path.lexists(key_file)
        if fresh:
            if existing_only:
                raise ValueError("An existing fictional Beta login is required")
            keys = ServerKeys(p.ECKey.generate_key("P-256"), p.ECKey.generate_key("P-256"))
            fd = os.open(key_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump([k.as_dict(private=True) for k in (keys.signing, keys.encryption)], file)
                file.flush()
                os.fsync(file.fileno())
            _create_file(path)
        else:
            _private(key_file)
            _check_files(path, startup=True)
            _existing_header(path)
            with key_file.open("rb") as file:
                raw = file.read(4097)
            if len(raw) > 4096:
                raise ValueError("Unrecognized beta login keys")
            parts = json.loads(raw)
            if not isinstance(parts, list) or len(parts) != 2:
                raise ValueError("Unrecognized beta login keys")
            keys = ServerKeys(*(p.ECKey.import_key(part) for part in parts))
        _check_files(path, startup=True)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)) as db:
            if fresh:
                initialize_fresh(db, generate("small"))
            else:
                _migrate(db, fresh=False)
        keys.public()
        yield path, keys
