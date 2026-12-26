#!/usr/bin/env python3
"""Verify an operator's Beta-only cold archive without accepting it into Beta 2.0.

Run offline where the archive already lives. Never point either LTM binary at an
installed profile. This command never writes admission markers or exports data.
"""
import argparse
from contextlib import closing
from hashlib import file_digest
from pathlib import Path, PurePosixPath
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
LEGACY = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
PROFILE = "distrikt-beta"
ARCHIVE_LIMIT = 1024 ** 3
EXPANDED_LIMIT = 2 * ARCHIVE_LIMIT
MAX_MEMBERS = 30_000


def recover_profile(archive, target, expected):
    target.mkdir(mode=0o700)
    found = set()
    total = 0
    info = archive.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > ARCHIVE_LIMIT:
        raise ValueError("Expected a bounded, ordinary cold archive")
    with archive.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Cold archive does not match the recorded SHA-256")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r|gz") as packed:
            for index, member in enumerate(packed, start=1):
                name = PurePosixPath(member.name)
                if (index > MAX_MEMBERS or name.is_absolute() or "\\" in member.name
                        or ".." in name.parts or member.size < 0):
                    raise ValueError("Unexpected archive path or size")
                total += member.size
                if total > EXPANDED_LIMIT:
                    raise ValueError("Expanded archive is too large")
                if not name.parts or name.parts[0] != PROFILE:
                    continue
                relative = name.parts[1:]
                if relative in found or not (member.isdir() or member.isfile()):
                    raise ValueError("Duplicate or linked entry in Beta profile")
                found.add(relative)
                # Retain the WAL; SQLite rebuilds the disposable shared-memory index.
                if member.isfile() and name.name.endswith(".sqlite3-shm"):
                    continue
                dest = target.joinpath(*relative)
                if member.isdir():
                    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with packed.extractfile(member) as data, dest.open("xb") as out:
                        shutil.copyfileobj(data, out, length=1024 * 1024)
                    dest.chmod(0o600)
        # Reject modified source files even if tar parsing happened to succeed.
        stream.seek(0)
        if file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Cold archive changed during verification")
    if not (target / "access.json").is_file() or not (target / "indstillinger.sqlite3").is_file():
        raise ValueError("Expected an existing Beta profile, not a new database")


def recover_sqlite_journals(disposable_copy):
    for db in sorted(disposable_copy.glob("*.sqlite3")):
        with closing(sqlite3.connect(str(db), timeout=10)) as conn:
            status = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if status is None or status[0] != 0:
                raise ValueError("A copied SQLite write-ahead log could not be replayed")
            if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("A copied SQLite database failed its integrity check")


READ_RECORDS = """
from contextlib import closing
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from portable import Restores, digest, snapshot
from store import Store
import server
if server.VERSION != '1.16.0-beta.10':
    raise ValueError('Historical build does not match')
root = Path(sys.argv[2])
with closing(Store(root / 'working')) as original:
    expected = digest(original)
    payload = snapshot(original, server.VERSION)
with closing(Store(root / 'restored')) as target:
    restore = Restores(target, server.VERSION)
    reviewed = restore.preview(payload)
    restore.apply(reviewed['token'])
    if digest(target) != expected:
        raise ValueError('Portable record restore changed the historical digest')
with closing(Store(root / 'reopened')) as copy:
    if digest(copy) != expected:
        raise ValueError('Second cold copy cannot be reopened intact')
"""


READ_DIGEST = """
from contextlib import closing
from pathlib import Path
import sys
sys.path.insert(0,sys.argv[1])
import server
from portable import digest
from store import Store
if server.VERSION != sys.argv[3]:
    raise RuntimeError("Unexpected application version")
with closing(Store(Path(sys.argv[2]))) as store:
    print(digest(store))
"""


def exported_app(revision, work):
    source = work / "application.tar"
    work.mkdir(mode=0o700)
    with source.open("xb") as out:
        subprocess.run(["git", "archive", revision, "distrikt/app"],
                       stdout=out, cwd=ROOT, timeout=60, check=True)
    with tarfile.open(source) as clean:
        clean.extractall(work, filter="data")
    return work / "distrikt/app"


def compare_candidate(work, historical, normalized, candidate, env):
    # This is deliberately a data-layer check, not an invocation of the app
    # startup gate, not a credential transfer, and not approval to release.
    reference, trial = work / "reference-records", work / "candidate-records"
    for isolated in (reference, trial):
        isolated.mkdir(mode=0o700)
        for db in normalized.glob("*.sqlite3"):
            shutil.copyfile(db, isolated / db.name)
    candidate_app = exported_app(candidate, work / "candidate-source")
    hashes = []
    for app, records, version in ((historical, reference, "1.16.0-beta.10"),
                                  (candidate_app, trial, "2.0.0-beta.1")):
        hashes.append(subprocess.check_output(
            [sys.executable, "-IB", "-c", READ_DIGEST, str(app), str(records), version],
            cwd=work, env=env, stderr=subprocess.DEVNULL, timeout=120).strip())
    if not re.fullmatch(rb"[a-f0-9]{64}", hashes[0]) or hashes[0] != hashes[1]:
        raise ValueError("The candidate did not preserve the exact legacy record digest")


def verify(archive, expected, scratch, *, candidate=None):
    # Only immutable source is executed; the operator's archive supplies data,
    # never code or the installed live volume.
    with tempfile.TemporaryDirectory(prefix="ltm-beta10-check-", dir=scratch) as name:
        work = Path(name)
        historical = exported_app(LEGACY, work / "legacy-source")
        original = work / "cold"
        recover_profile(archive, original, expected)
        for folder in ("working", "reopened"):
            clone = work / folder
            shutil.copytree(original, clone)
            recover_sqlite_journals(clone)
        env = dict(os.environ, SQLITE_TMPDIR=str(work), TMPDIR=str(work))
        if candidate:
            compare_candidate(work, historical, work / "reopened", candidate, env)
        subprocess.run(
            [sys.executable, "-IB", "-c", READ_RECORDS, str(historical), str(work)],
            cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=300, check=True,
        )
        with archive.open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError("Cold archive changed during compatibility verification")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--candidate-source-revision",
                        help="Also compare records in this exact 2.0.0-beta.1 source")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{64}", args.sha256):
        parser.error("Use the recorded SHA-256 from the cold copy")
    if args.candidate_source_revision and not re.fullmatch(r"[a-f0-9]{40}", args.candidate_source_revision):
        parser.error("Use an exact 40-character candidate source revision")
    try:
        verify(args.archive, args.sha256, args.scratch, candidate=args.candidate_source_revision)
    except subprocess.SubprocessError:
        parser.exit(1, "Restore proof failed or historical source was not available; no migration performed.\n")
    except (ValueError, OSError, tarfile.TarError):
        parser.exit(1, "Cold archive rejected; no migration performed.\n")
    print("Beta 10 cold copy and portable restore verified offline; no migration performed.")
    if args.candidate_source_revision:
        print("Exact Beta 1 source preserves the Beta 10 record digest on a separate copy; startup not tested.")


if __name__ == "__main__":
    main()
