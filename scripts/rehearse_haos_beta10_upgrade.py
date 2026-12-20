#!/usr/bin/env python3
"""Offline compatibility test from the exact published Beta 10; never imports user data."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BETA10 = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
OLD = "1.16.0-beta.10"
NEW = "2.0.0-beta.1"
ROLLBACK = """
from contextlib import closing
from pathlib import Path
import sys
import server
from portable import Restores, digest
from store import Store

assert server.VERSION == "1.16.0-beta.10", server.VERSION
root = Path(sys.argv[1])
with closing(Store(root / "rollback-1.16")) as s:
    restorer = Restores(s, server.VERSION)
    reviewed = restorer.preview((root / "app-backup.zip").read_bytes())
    restorer.apply(reviewed["token"])
    print(digest(s))
"""
SEED = """
import json
from contextlib import closing
from pathlib import Path
import sys
from portable import digest, snapshot
from store import Store
import server

assert server.VERSION == "1.16.0-beta.10", server.VERSION
root = Path(sys.argv[1])
with closing(Store(root / "distrikt-beta")) as s:
    s.mutate("settings.save", {"congregation": "Fiktiv opgradering"})
    c = s.mutate("card.save", {"number": "TEST-10", "temporary": True})["id"]
    p = s.mutate("publisher.save", {"name": "Fiktiv opgraderingstest"})["id"]
    l = s.mutate("loan.issue", {"card_id": c, "publisher_id": p, "date": "2026-01-01", "initial": True})["id"]
    i = s.mutate("ib.save", {"card_id": c, "road": "Fiktiv vej", "number": "42", "date": "2026-01-01"})["id"]
    (s.root / "access.json").write_text("FICTIONAL-DO-NOT-EXPORT")
    payload = snapshot(s, server.VERSION)
    (root / "app-backup.zip").write_bytes(payload)
    print(json.dumps({"digest": digest(s), "refs": {"cards": c, "publishers": p, "loans": l, "ib": i}}))
"""


def historical_code(folder):
    archive = subprocess.check_output(
        ("git", "archive", BETA10, "distrikt/app", "distrikt/templates", "distrikt/config.yaml",
         "distrikt/run.sh", "repository.yaml"), cwd=ROOT, timeout=30
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as entries:
        entries.extractall(folder, filter="data")
    expected = ("slug: distrikt_beta", 'version: "1.16.0-beta.10"', "backup_exclude:\n  - \"*\"")
    config = (folder / "distrikt/config.yaml").read_text()
    assert all(value in config for value in expected)
    assert "--data-dir /data/distrikt-beta" in (folder / "distrikt/run.sh").read_text()
    assert "Local Territory Manager - Beta" in (folder / "repository.yaml").read_text()
    return folder / "distrikt/app"


def verified_backup(path, expected_sha):
    """Test gate: no absent, wrong, corrupted or unsupported archive is admitted."""
    payload = path.read_bytes()
    if sha256(payload).hexdigest() != expected_sha:
        raise ValueError("Wrong fictional backup digest")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if (manifest["format"], manifest["schema"], manifest["version"]) != ("distrikt-backup", 1, OLD):
            raise ValueError("Unsupported fictional source")
    return payload


def inventory(folder):
    return {f.relative_to(folder).as_posix(): sha256(f.read_bytes()).hexdigest()
            for f in folder.rglob("*") if f.is_file()}


def paths_check(store, refs):
    records = {module: store.require(module, ref) for module, ref in refs.items()}
    assert records["cards"]["number"] == "TEST-10"
    assert records["loans"]["card_id"] == refs["cards"]
    assert records["loans"]["publisher_id"] == refs["publishers"]
    assert not records["loans"].get("returned")
    assert records["ib"]["card_id"] == refs["cards"] and records["ib"]["date"] == "2026-01-01"
    config = store.get("settings", "config")
    assert config["congregation"] == "Fiktiv opgradering"
    assert config.get("portal_opt_in") is not True


def rehearse():
    if not __debug__:
        raise RuntimeError("Run the fictional test with assertions enabled.")
    sys.path.insert(0, str(ROOT / "distrikt/app"))
    from portable import Restores, digest
    from store import Store
    from contextlib import closing

    # No caller-supplied path. Everything here is provisioned out of Git in
    # a temporary location; no source app touches a volume used by the target.
    with tempfile.TemporaryDirectory(prefix="ltm-haos-upgrade-fixture-") as work:
        folder = Path(work)
        old_app = historical_code(folder / "published-code")
        seed = subprocess.check_output(
            (sys.executable, "-B", "-c", SEED, str(folder)), cwd=old_app, text=True, timeout=20
        )
        refs = json.loads(seed)["refs"]
        source = folder / "distrikt-beta"
        original = inventory(source)
        backup = folder / "app-backup.zip"
        checksum = sha256(backup.read_bytes()).hexdigest()
        payload = verified_backup(backup, checksum)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            assert "access.json" not in archive.namelist()
        target, copied = folder / "fresh-restore", folder / "offline-beta-copy"

        with closing(Store(target)) as store:
            start = digest(store)
            restorer = Restores(store, NEW)
            for path, digest_value in ((folder / "missing.zip", checksum), (backup, "0" * 64)):
                try:
                    restorer.preview(verified_backup(path, digest_value))
                except (FileNotFoundError, ValueError):
                    pass
                else:
                    raise AssertionError("Invalid archive was admitted")
            unsupported = folder / "unsupported.zip"
            with zipfile.ZipFile(unsupported, "w") as archive:
                archive.writestr("manifest.json", json.dumps({
                    "format": "distrikt-backup", "schema": 2, "version": OLD,
                }))
            try:
                restorer.preview(verified_backup(unsupported, sha256(unsupported.read_bytes()).hexdigest()))
            except ValueError:
                pass
            else:
                raise AssertionError("Unknown schema was admitted")
            assert digest(store) == start and not restorer.pending
            reviewed = restorer.preview(payload)
            assert all(reviewed["counts"][module] == 1 for module in refs)
            assert (store.root / "backups" / restorer.apply(reviewed["token"])["safety_backup"]).is_file()
            paths_check(store, refs)
        with closing(Store(target)) as store:
            paths_check(store, refs)
        assert not (target / "access.json").exists()

        shutil.copytree(source, copied)
        with closing(Store(copied)) as store:
            paths_check(store, refs)
        with closing(Store(copied)) as store:
            paths_check(store, refs)
        assert (copied / "access.json").read_text() == "FICTIONAL-DO-NOT-EXPORT"
        assert sha256(backup.read_bytes()).hexdigest() == checksum
        recovered = subprocess.check_output(
            (sys.executable, "-B", "-c", ROLLBACK, str(folder)), cwd=old_app, text=True, timeout=20
        )
        assert recovered.strip() == json.loads(seed)["digest"]
        assert inventory(source) == original
    return {"source_revision": BETA10, "source_version": OLD, "fresh_restored": True,
            "offline_copy_opened_and_restarted": True, "old_app_rollback_restore": True, "source_unchanged": True, "portal_active": False,
            "guarded_restore": False, "supervisor_installation": False}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.parse_args()
    print(json.dumps(rehearse(), sort_keys=True))
