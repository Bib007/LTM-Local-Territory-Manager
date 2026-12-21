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
    if (db.execute("PRAGMA main.quick_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA main.foreign_key_check").fetchone() is not None):
        raise ValueError("Invalid synthetic snapshot")
    # Compare every durable table, row and index definition, not just the
    # counters returned to CI. Never print the logical dump or its contents.
    digest = sha256()
    for line in db.iterdump():
        digest.update((line + "\n").encode("utf-8"))
    return (
        db.execute("PRAGMA main.application_id").fetchone()[0],
        db.execute("PRAGMA main.user_version").fetchone()[0],
        digest.digest(),
    )


def run():
    from secrets import token_bytes

    key = AESGCM.generate_key(bit_length=256)
    with development_store("load") as path, closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        canary = token_bytes(32)
        source.execute("PRAGMA temp_store=MEMORY")
        source.execute("CREATE TEMP TABLE fixture_runtime_canary (value BLOB NOT NULL)")
        source.execute("INSERT INTO temp.fixture_runtime_canary VALUES (?)", (canary,))
        before = _fingerprint(source)
        with closing(sqlite3.connect(":memory:")) as snapshot:
            source.backup(snapshot, name="main")
            serialized = snapshot.serialize()
    if canary in serialized:
        raise ValueError("Synthetic snapshot contains temporary state")
    envelope = _seal(serialized, key=key, nonce=token_bytes(NONCE_SIZE))
    with closing(sqlite3.connect(":memory:")) as recovered:
        recovered.deserialize(_open(envelope, key=key))
        if _fingerprint(recovered) != before:
            raise ValueError("Synthetic snapshot mismatch")
        if recovered.execute("SELECT 1 FROM main.sqlite_schema WHERE name='fixture_runtime_canary'").fetchone():
            raise ValueError("Synthetic snapshot contains temporary schema")
        counts = {name: recovered.execute(f"SELECT count(*) FROM main.{name}").fetchone()[0]
                  for name in ("groups", "publishers", "cards")}
    return {"synthetic_only": True, "counts": counts, "envelope_sha256": sha256(envelope).hexdigest()}


if __name__ == "__main__":
    import argparse
    import json

    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    print(json.dumps(run(), sort_keys=True))
