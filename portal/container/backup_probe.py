"""Private G40 probe: encrypt and recover only a database generated here.

It never accepts a path or opens an existing Portal installation. This
exercises the snapshot and envelope, not operational backup or restore.
"""
from contextlib import closing
from hashlib import sha256
import sqlite3

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..storage import development_store

HEADER = b"LTM portal G40 synthetic snapshot\x00\x01"
NONCE_SIZE = 12


def _seal(snapshot, *, key, nonce):
    if len(key) != 32 or len(nonce) != NONCE_SIZE:
        raise ValueError("Invalid probe key or nonce")
    return HEADER + nonce + AESGCM(key).encrypt(nonce, snapshot, HEADER)


def _open(envelope, *, key):
    start = len(HEADER)
    if len(key) != 32 or not envelope.startswith(HEADER) or len(envelope) < start + NONCE_SIZE + 16:
        raise ValueError("Invalid probe envelope")
    return AESGCM(key).decrypt(envelope[start:start + NONCE_SIZE],
                               envelope[start + NONCE_SIZE:], HEADER)


def _fingerprint(db):
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise ValueError("Invalid synthetic snapshot")
    return {
        "identity": db.execute("SELECT installation_id,epoch_id FROM instance").fetchone(),
        "schema": db.execute("PRAGMA user_version").fetchone()[0],
        "rows": tuple((name, db.execute(query).fetchall()) for name, query in (
            ("groups", "SELECT * FROM groups ORDER BY group_id"),
            ("publishers", "SELECT * FROM publishers ORDER BY publisher_id"),
            ("cards", "SELECT * FROM cards ORDER BY card_id"),
        )),
    }


def run():
    from secrets import token_bytes

    key = AESGCM.generate_key(bit_length=256)
    with development_store("load") as path, closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(":memory:")) as snapshot:
            source.backup(snapshot)
            before = _fingerprint(snapshot)
            serialized = snapshot.serialize()
    envelope = _seal(serialized, key=key, nonce=token_bytes(NONCE_SIZE))
    with closing(sqlite3.connect(":memory:")) as recovered:
        recovered.deserialize(_open(envelope, key=key))
        after = _fingerprint(recovered)
    if before != after:
        raise ValueError("Synthetic snapshot mismatch")
    return {"synthetic_only": True, "counts": {name: len(rows) for name, rows in after["rows"]},
            "envelope_sha256": sha256(envelope).hexdigest()}


if __name__ == "__main__":
    import argparse
    import json

    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    print(json.dumps(run(), sort_keys=True))
