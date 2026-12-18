"""CI-only restore rehearsal between two freshly generated, stopped preview volumes."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SLOT = Path("ltm2-private-home/.ltm-portal-synthetic/haos-preview/portal.sqlite3")
LABEL = b"LTM H45 disposable restore rehearsal v1"
COUNTS = {"groups": 6, "publishers": 126, "cards": 180, "accounts": 0, "assignments": 0}


def load_fixture(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Expected bounded fictional preview store")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(":memory:")) as snap:
            src.backup(snap)
            check_fixture(snap)
            identity = snap.execute("SELECT installation_id FROM instance").fetchone()[0]
            return identity, snap.serialize()


def check_fixture(db):
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise ValueError("Preview store is not readable")
    if db.execute("SELECT ib_enabled FROM instance").fetchall() != [(0,)]:
        raise ValueError("Expected preview with no IB")
    for table, count in COUNTS.items():
        if db.execute(f"SELECT COUNT(*) FROM {table}").fetchall() != [(count,)]:
            raise ValueError("Expected untouched preview fixture")


def restore(source, target):
    # Both volumes are created and stopped by the CI workflow. Their starting
    # identities must differ to establish a restore, not a second start.
    source_id, snapshot = load_fixture(source)
    target_id, _ = load_fixture(target)
    if not source_id or not target_id or source_id == target_id or source.samefile(target):
        raise ValueError("Expected a second independent preview volume")
    cipher = AESGCM(AESGCM.generate_key(bit_length=256))
    nonce = os.urandom(12)
    envelope = cipher.encrypt(nonce, snapshot, LABEL)
    with closing(sqlite3.connect(":memory:")) as recovered:
        recovered.deserialize(cipher.decrypt(nonce, envelope, LABEL))
        check_fixture(recovered)
        restored_id = recovered.execute("SELECT installation_id FROM instance").fetchone()[0]
        if restored_id != source_id:
            raise ValueError("Restored preview identity did not match")
        # No restore file is exposed outside the disposable target. The test
        # key and encrypted bytes are ephemeral and intentionally not exported.
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".restore-", delete=False) as handle:
            staged = Path(handle.name)
            try:
                handle.close()
                with closing(sqlite3.connect(staged)) as output:
                    recovered.backup(output)
                os.replace(staged, target)
            finally:
                staged.unlink(missing_ok=True)
    return restored_id


if __name__ == "__main__":
    print(restore(Path("/source") / SLOT, Path("/restored") / SLOT))
